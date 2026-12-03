"""Replay an initialized sample cycle and its declared visual lift rejection.

A reproduced terminal rejection verifies a failed controller boundary; it
never establishes physical sample manipulation or source continuity.
"""
import argparse
import importlib
import json
from pathlib import Path
import sys
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','output']:p.add_argument(key,type=Path)
    p.add_argument('--wait',action='store_true');a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    if a.wait:
        while not (run/'review.json').exists():time.sleep(5.)
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['sensors_sha256']==sha(run/'sensors.npz')
    assert c['public_model_sha256']==sha(c['public_model']) and c['inputs_sha256']==sha(run/'inputs.json')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    transition=None
    if c.get('lift_period_refinement') is not None:
        from lift_period_transition import read
        assert sha(Path(__file__).with_name('lift_period_transition.py'))==c['source_sha256']['lift_period_transition.py']
        transition=read(run,c,r)
    sys.path.insert(0,str(run))
    Cycle=importlib.import_module('settled_grasp_gate').SettledGraspGatedRimReturn
    Grip=importlib.import_module('gravity_balanced_grip').GravityBalancedGrip
    Centered=importlib.import_module('centered_grip_cycle').CenteredGripCycle
    inputs=json.loads((run/'inputs.json').read_text());assert inputs==c['controller_inputs']
    if c.get('policy_override') is not None:
        original=Path(c['source_inputs_path']);assert sha(original)==c['source_inputs_sha256']
        assert inputs==importlib.import_module('sample_cycle_policy_request').apply(json.loads(original.read_text()),c['policy_override'])
    m=mujoco.MjModel.from_xml_path(c['public_model']);d=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    d.qpos[:]=inputs['initial_own_qpos'];d.qvel[:]=inputs['initial_own_qvel'];mujoco.mj_forward(m,d)
    actor=Cycle(m,d,np.asarray(inputs['initial_torque']),inputs['prior'],inputs['memory'],None,**inputs['arguments'])
    actor.grip_feedback=Grip.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'])
    if c.get('wrench_balance'):
        Wrench=importlib.import_module('wrench_balanced_grip').WrenchBalancedGrip
        options={} if c.get('mean_squeeze_request_n') is None else dict(mean_squeeze=c['mean_squeeze_request_n'])
        actor.grip_feedback=Wrench.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'],inputs['prior']['known_tool_com_in_wrist_m'],**options)
    if c['centering_request'] is not None:actor=Centered.inherit(actor,c['centering_request'])
    if c.get('adaptive_completion'):actor=importlib.import_module('adaptive_cycle_completion').enable(actor)
    if c.get('require_observed_lift'):actor=importlib.import_module('observed_sample_lift_gate').enable(actor)
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;errors=[];failure=None;maximum=0.;next_progress=0.
    reproduced_rejection=None;consumed=0;expected_commands=None
    motor_ids=c['laboratory_actuation']['robot_motor_ids'];out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes());started=time.monotonic()
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive:
            with archive.open('motor_controls.npy') as stream:
                version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
                assert not fortran;offset=0;stride=dtype.itemsize*shape[1]
                seconds=shape[0]*c['physics_timestep_s'] if transition is None else transition['time_s']+(shape[0]-transition['native_step'])*transition['selected_s']
                expected_commands=int(np.ceil(seconds/.001-1e-8))
                for i,now in enumerate(sensors['time_s']):
                    consumed=i+1
                    packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
                    if fi<len(frames) and abs(float(now)-frames[fi]['time_s'])<1e-8:
                        path=run/'camera_frames'/frames[fi]['file'];assert sha(path)==frames[fi]['sha256']
                        with np.load(path) as z:
                            packet['depth']=z['head_depth'].copy()
                            if 'sample_head_depth' in z:images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                        fi+=1
                    if transition is not None:
                        from lift_period_transition import command_step
                        step=command_step(float(now),c['physics_timestep_s'],transition)
                    else:step=round(float(now)/c['physics_timestep_s'])
                    try:
                        command=actor.torque(packet)
                        if images is not None:actor.observe_sample(float(now),images)
                    except (ValueError,RuntimeError) as error:
                        if (not r['passed_runtime_diagnostic'] and str(error)==r['failure']
                                and i==len(sensors['time_s'])-1 and step==shape[0]
                                and abs(float(now)-r['simulated_seconds'])<1e-8):
                            reproduced_rejection=dict(time_s=float(now),message=str(error),no_motor_command_applied=True)
                            break
                        raise
                    if step<shape[0]:
                        assert step>=offset;stream.read((step-offset)*stride)
                        recorded=np.frombuffer(stream.read(stride),dtype=dtype)[motor_ids];offset=step+1
                        delta=float(np.max(abs(command-recorded)));maximum=max(maximum,delta);errors.append([float(now),delta])
                    if now>=next_progress-1e-8:
                        print(json.dumps(dict(time_s=float(now),maximum_command_error_nm=maximum)),flush=True);next_progress+=5.
    except Exception as exception:failure=type(exception).__name__+': '+str(exception)
    finally:actor.close()
    events=dict(grasp=actor.grasp_events,release=actor.release_events,sample_observations=actor.observation_events,balance_reference=actor.grip_feedback.balance_reference)
    checks=dict(no_unexpected_replay_exception=failure is None,commands_reproduced=maximum<=1e-8 and len(errors)>0,
        all_recorded_commands_compared=len(errors)==expected_commands,all_sensor_packets_consumed=consumed==len(sensors['time_s']),
        source_failure_boundary_verified=bool(r['failure'] is None or r.get('violation') is not None or reproduced_rejection is not None),
        controller_completion_state_reproduced=actor.finished==r['controller_finished'],
        all_camera_frames_consumed=fi==len(frames),events_reproduced=events==json.loads((run/'events.json').read_text()),public_robot_only=True)
    np.savez_compressed(out/'command_errors.npz',time_and_maximum_error=np.asarray(errors))
    (out/'events.json').write_text(json.dumps(events,indent=2)+'\n')
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        maximum_command_error_nm=maximum,compared_commands=len(errors),camera_frames_consumed=fi,
        source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),source_review_sha256=sha(run/'review.json'),
        source_sensors_sha256=sha(run/'sensors.npz'),source_events_sha256=sha(run/'events.json'),
        public_model_sha256=sha(c['public_model']),source_sha256=sha(Path(__file__)),controller_source_sha256=c['source_sha256'],
        physical_plant_loaded=False,wall_seconds=time.monotonic()-started,initialized_runtime_passed=r['passed_runtime_diagnostic'],
        native_period_transition=transition,reproduced_terminal_controller_rejection=reproduced_rejection,
        expected_commands=expected_commands,consumed_sensor_packets=consumed,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
