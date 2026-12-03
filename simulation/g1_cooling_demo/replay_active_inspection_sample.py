"""Replay the active inspection/sample controller from recorded public inputs.

Only the robot/static-map model, sensor packets, camera frames and public
shape/request enter the controller. The plant model and physical object poses
are never loaded. Failed initialized trials can be diagnosed without success
or preceding-continuity credit.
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
    for name in ['run','output']:p.add_argument(name,type=Path)
    p.add_argument('--wait',action='store_true');p.add_argument('--upstream',type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    if a.wait:
        print('Waiting for the declared initialized runtime recording',flush=True)
        while not (run/'review.json').exists():
            if a.upstream and (a.upstream/'pipeline.json').exists():
                upstream=json.loads((a.upstream/'pipeline.json').read_text())
                if upstream['status']=='failed':raise RuntimeError('Upstream stopped without a runtime review')
            time.sleep(5.)
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert c['sample_request'] and r['trace_sha256']==sha(run/'trace.npz')
    assert r['contract_sha256']==sha(run/'contract.json')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    source=Path(c['source_run']);robot=source/'controller_model/world.xml'
    assert sha(robot)==c['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    # Import the source bytes captured by this exact diagnostic. Other
    # dependencies retain the unchanged development environment of the run.
    sys.path.insert(0,str(run))
    HeldArmApproach=importlib.import_module('held_arm_approach').HeldArmApproach
    Adapter=importlib.import_module('active_inspection_sample_suffix').ActiveInspectionSampleSuffix
    m=mujoco.MjModel.from_xml_path(str(robot))
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    with np.load(run/'paths.npz') as z:path=z['path']
    initial=HeldArmApproach(m,np.asarray(c['initial_controller_qpos']),np.asarray(c['initial_controller_qvel']),
        np.asarray(c['initial_robot_torque']),None,None,prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
        motion_seconds=c['request']['motion_seconds'],authored_path=path,visual_map_feedback=True)
    actor=Adapter(m,initial,prior,shape,c['sample_request'])
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0
    transitions=json.loads((run/'physics_period_transitions.json').read_text())
    assert len(transitions)<=1
    source_contract=json.loads((source/'contract.json').read_text())
    motor_ids=np.asarray(source_contract['laboratory_actuation']['robot_motor_ids'])
    commands=[];events=[];maximum_error=0.;first_mismatch=None;failure=None
    reproduced_rejection=None;consumed_packets=0;expected_commands=None
    original=json.loads((run/'events.json').read_text())
    started=time.monotonic();next_progress=0.;out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive:
            # Read each control row in chronological order; avoid loading the
            # complete high-rate native control array into memory repeatedly.
            with archive.open('motor_controls.npy') as stream:
                version=np.lib.format.read_magic(stream)
                if version==(1,0):shape_u,fortran,dtype=np.lib.format.read_array_header_1_0(stream)
                elif version==(2,0):shape_u,fortran,dtype=np.lib.format.read_array_header_2_0(stream)
                else:raise ValueError('Unsupported recorded NPY header version: '+str(version))
                assert not fortran and len(shape_u)==2
                if transitions:
                    change=transitions[0]
                    expected_commands=round(change['time_s']/.001)+int(np.ceil(
                        (shape_u[0]-change['native_step'])*change['selected_s']/.001-1e-8))
                else:expected_commands=int(np.ceil(shape_u[0]*c['physics_timestep_s']/.001-1e-8))
                offset=0;stride=dtype.itemsize*shape_u[1]
                for i,now in enumerate(sensors['time_s']):
                    consumed_packets=i+1
                    packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
                    if fi<len(frames) and abs(float(now)-frames[fi]['time_s'])<1e-8:
                        f=frames[fi];frame=run/'camera_frames'/f['file'];assert sha(frame)==f['sha256']
                        with np.load(frame) as z:
                            packet['depth']=z['head_depth'].copy()
                            if 'sample_head_depth' in z:
                                images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                        fi+=1
                    if transitions and now>=transitions[0]['time_s']-1e-8:
                        t=transitions[0];step=t['native_step']+round((float(now)-t['time_s'])/t['selected_s'])
                    else:step=round(float(now)/c['physics_timestep_s'])
                    try:command=actor.torque(packet,images)
                    except (ValueError,RuntimeError) as error:
                        # An attempted terminal packet is recorded before the
                        # controller runs. Reproducing its rejection can verify
                        # a failed execution, never turn it into task success.
                        if (not r['passed_runtime_diagnostic'] and str(error)==r['failure']
                                and i==len(sensors['time_s'])-1 and step==shape_u[0]
                                and abs(float(now)-r['simulated_seconds'])<1e-8):
                            reproduced_rejection=dict(time_s=float(now),type=type(error).__name__,
                                message=str(error),no_motor_command_applied=True)
                            break
                        raise
                    if step<shape_u[0]:
                        assert step>=offset
                        stream.read((step-offset)*stride)
                        recorded=np.frombuffer(stream.read(stride),dtype=dtype)
                        offset=step+1;error=float(np.max(abs(command-recorded[motor_ids])))
                        maximum_error=max(maximum_error,error);commands.append([float(now),error])
                        if error>1e-8 and first_mismatch is None:first_mismatch=dict(time_s=float(now),maximum_command_error_nm=error)
                    if now>=next_progress-1e-8:
                        print(json.dumps(dict(time_s=float(now),phase=actor.stage,maximum_command_error_nm=maximum_error)),flush=True)
                        next_progress+=5.
                events=actor.events
    except Exception as error:failure=type(error).__name__+': '+str(error)
    finally:actor.close()
    if actor.cycle is not None and actor.cycle.grip_feedback is not None:
        feedback=actor.cycle.grip_feedback
        np.savez_compressed(out/'grip_observer.npz',history=np.asarray(feedback.history))
    (out/'events.json').write_text(json.dumps(events,indent=2)+'\n')
    np.savez_compressed(out/'command_errors.npz',time_and_maximum_error=np.asarray(commands))
    checks=dict(no_unexpected_replay_exception=failure is None,commands_reproduced=maximum_error<=1e-8 and len(commands)>0,
        all_recorded_commands_compared=len(commands)==expected_commands,
        all_sensor_packets_consumed=consumed_packets==len(sensors['time_s']),
        source_failure_boundary_verified=bool(r['passed_runtime_diagnostic'] or r.get('violation') is not None
            or reproduced_rejection is not None or r.get('failure_stage') in {'native_physics','completion'}),
        all_camera_frames_consumed=fi==len(frames),event_record_reproduced=events==original,
        public_robot_only=True)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        first_command_mismatch=first_mismatch,maximum_command_error_nm=maximum_error,
        expected_commands=expected_commands,consumed_sensor_packets=consumed_packets,
        reproduced_terminal_controller_rejection=reproduced_rejection,
        compared_commands=len(commands),camera_frames_consumed=fi,wall_seconds=time.monotonic()-started,
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_trace_sha256=sha(run/'trace.npz'),source_sensors_sha256=sha(run/'sensors.npz'),
        source_camera_index_sha256=sha(run/'camera_frames/index.json'),source_events_sha256=sha(run/'events.json'),
        controller_source_sha256=c['source_sha256'],public_model_sha256=sha(robot),
        replayer_sha256=sha(out/Path(__file__).name),
        grip_observer_columns=['time_s','thumb_proxy_n','index_proxy_n','middle_proxy_n',
            'thumb_target_n','index_target_n','middle_target_n','seven_hand_joint_targets_rad'],
        initialized_runtime_passed=r['passed_runtime_diagnostic'],physical_plant_loaded=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
