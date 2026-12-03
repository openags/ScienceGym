"""Export a sensed held-sample state after reproducing its command prefix.

Reads public sensor packets, source policy, RGB-D and recorded motor commands
only. The private qpos/qvel arrays in the recording are never opened. A passed
prefix does not qualify source physics, release, or preceding continuity.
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
from extract_active_sample_state import plain


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--time',type=float,required=True);p.add_argument('--wait',action='store_true')
    a=p.parse_args();run=a.run.resolve()
    if a.wait:
        while not (run/'review.json').exists():time.sleep(5.)
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['sensors_sha256']==sha(run/'sensors.npz')
    assert c['public_model_sha256']==sha(c['public_model']) and c['inputs_sha256']==sha(run/'inputs.json')
    assert r['trace_sha256']==sha(run/'trace.npz')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    sys.path.insert(0,str(run));module=lambda name:importlib.import_module(name)
    transition=module('lift_period_transition').read(run,c,r) if c.get('lift_period_refinement') is not None else None
    inputs=json.loads((run/'inputs.json').read_text());assert inputs==c['controller_inputs']
    m=mujoco.MjModel.from_xml_path(c['public_model']);own=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    own.qpos[:]=inputs['initial_own_qpos'];own.qvel[:]=inputs['initial_own_qvel'];mujoco.mj_forward(m,own)
    actor=module('settled_grasp_gate').SettledGraspGatedRimReturn(m,own,np.asarray(inputs['initial_torque']),inputs['prior'],inputs['memory'],None,**inputs['arguments'])
    actor.grip_feedback=module('gravity_balanced_grip').GravityBalancedGrip.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'])
    if c.get('wrench_balance'):
        actor.grip_feedback=module('wrench_balanced_grip').WrenchBalancedGrip.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'],inputs['prior']['known_tool_com_in_wrist_m'],mean_squeeze=c.get('mean_squeeze_request_n'))
    if c.get('centering_request') is not None:actor=module('centered_grip_cycle').CenteredGripCycle.inherit(actor,c['centering_request'])
    if c.get('adaptive_completion'):actor=module('adaptive_cycle_completion').enable(actor)
    if c.get('require_observed_lift'):actor=module('observed_sample_lift_gate').enable(actor)
    with np.load(run/'sensors.npz') as z:sensors={key:z[key] for key in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;count=0;maximum=0.;state=None;selected=None
    motor_ids=c['laboratory_actuation']['robot_motor_ids'];last_image=None
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,now in enumerate(sensors['time_s']):
                if now>a.time+1e-8:break
                packet={key:sensors[key][i] for key in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(float(now)-frames[fi]['time_s'])<1e-8:
                    frame=run/'camera_frames'/frames[fi]['file'];assert sha(frame)==frames[fi]['sha256']
                    with np.load(frame) as z:
                        packet['depth']=z['head_depth'].copy()
                        if 'sample_head_depth' in z:
                            images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                            last_image=dict(file=str(frame),sha256=sha(frame),time_s=float(now))
                    fi+=1
                command=actor.torque(packet)
                if images is not None:actor.observe_sample(float(now),images)
                step=(module('lift_period_transition').command_step(float(now),c['physics_timestep_s'],transition)
                    if transition is not None else round(float(now)/c['physics_timestep_s']))
                if not cursor<=step<shape[0]:raise ValueError('No recorded command at the requested public sensor time')
                stream.read((step-cursor)*stride);recorded=np.frombuffer(stream.read(stride),dtype=dtype)[motor_ids];cursor=step+1
                maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1
                if i%10000==0:print(json.dumps(dict(time_s=float(now),maximum_command_error_nm=maximum)),flush=True)
                if abs(float(now)-a.time)<1e-8:
                    selected=next((x for x in reversed(actor.observation_events) if x.get('accepted') and x.get('phase')=='level'),None)
                    if selected is None or abs(selected['time_s']-float(now))>1e-8 or last_image is None or abs(last_image['time_s']-float(now))>1e-8:
                        raise ValueError('Request the exact newly observed lift packet')
                    state=dict(qpos=actor.d.qpos.copy(),qvel=actor.d.qvel.copy(),torque=command.copy())
                    fields=['command','reference','initial_force','force_proxy','filtered','previous_velocity','previous_torque',
                        'closed_force_target','balance_reference','moment_reference','mean_closing_squeeze','release_start_s']
                    grip={key:plain(getattr(actor.grip_feedback,key)) for key in fields}
                    hand_controller={key:plain(getattr(actor,key)) for key in ['hand_target','hand_residual']}
                    break
        if state is None or maximum>1e-8:raise ValueError('Public command prefix did not reproduce')
    finally:actor.close()
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(a.output/'own_state.npz',**state)
    exported=dict(source_time_s=float(now),prior=inputs['prior'],observed_memory=inputs['memory'],
        current_observation=selected['observation'],current_observation_event=selected,latest_sample_image=last_image,
        grip_observer=grip,hand_controller=hand_controller,source_cycle_request=c.get('policy_override'),
        source_public_cycle_inputs=inputs,source_mean_squeeze_request_n=c.get('mean_squeeze_request_n'))
    (a.output/'inputs.json').write_text(json.dumps(plain(exported),indent=2)+'\n')
    report=dict(scope=__doc__,passed=True,replayed_commands=count,maximum_command_error_nm=maximum,
        source_time_s=float(now),public_model=c['public_model'],public_model_sha256=c['public_model_sha256'],
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_sensors_sha256=r['sensors_sha256'],source_trace_sha256=r['trace_sha256'],
        source_camera_index_sha256=sha(run/'camera_frames/index.json'),source_modules_sha256=c['source_sha256'],
        inputs_sha256=sha(a.output/'inputs.json'),own_state_sha256=sha(a.output/'own_state.npz'),
        extractor_sha256=sha(a.output/Path(__file__).name),source_runtime_passed=r['passed_runtime_diagnostic'],
        physical_world_or_object_states_loaded=False,physical_sample_hold_qualified=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
