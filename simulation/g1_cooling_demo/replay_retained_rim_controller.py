"""Replay retained rim motor commands from recorded RGB-D/proprioception only.

The comparator reads recorded commands. The controller gets only the public
robot, retained visual memory, inherited effort and native sensor packets.
This is controller equivalence, not a new physical execution or isolation test.
"""
import argparse
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from carry_station_localization import localize_station
from device_contact_scope import sha
from retained_rim_controller import RimCycle


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','robot','grasp','memory','observation','output']:p.add_argument(name,type=Path)
    p.add_argument('--wait',action='store_true')
    a=p.parse_args()
    if a.wait:
        while not (a.run/'review.json').exists():time.sleep(5.)
    c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'review.json').read_text())
    assert r['contract_sha256']==sha(a.run/'contract.json')
    assert r['sensors_sha256']==sha(a.run/'sensors.npz') and r['trace_sha256']==sha(a.run/'trace.npz')
    assert c['initial_observation_sha256']==sha(a.run/'initial_observation.npz')
    assert c['memory_sha256']==sha(a.memory/'review.json') and c['observation_sha256']==sha(a.observation/'review.json')
    observed=json.loads((a.observation/'review.json').read_text())
    assert sha(a.robot)==observed['public_robot_sha256']
    assert sha(a.grasp/'policy_source/tool_prior.json')==observed['source_grasp_prior_sha256']
    # Strip offline evaluator fields before constructing the controller memory.
    raw_memory=json.loads((a.memory/'review.json').read_text())
    memory={k:raw_memory[k] for k in ['observed_tip_positions_in_wrist_m','observed_specimen_center_m','source_radius_m']}
    memory['observed_specimen_normal']=observed['specimen_observation']['candidate']['normal_toward_camera']
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    m=mujoco.MjModel.from_xml_path(str(a.robot))
    assert all(m.body(b).name not in {'tweezer','optical_witness_white'} for b in range(m.nbody))
    with np.load(a.run/'initial_observation.npz') as z:raw={k:z[k] for k in z.files}
    packet={k:raw[k] for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']};packet['depth']=None
    own,_=localize_station(m,packet,raw['head_depth'],np.asarray(c['localization']['initial_estimated_position_m'])[:2])
    with np.load(a.run/'trace.npz') as z:commands=z['motor_controls']
    with np.load(a.run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    assert c['hand_control'].startswith('Encoder/motor')
    # The first command includes the standing update. Initialization needs the
    # previous source command, which is independently bound by the source run.
    source=Path(c['source_run']);source_contract=json.loads((source/'contract.json').read_text())
    assert sha(source/'trace.npz')==c['source_trace_sha256']
    with np.load(source/'trace.npz') as z:
        old=z['motor_controls'];j=round(c['retained_state_time_s']/source_contract['physics_timestep_s'])-1
        inherited=old[j].copy()
    actor_type=RimCycle;extra={}
    if c.get('observed_return'):
        from observed_rim_return import ObservedRimReturn
        actor_type=ObservedRimReturn
        if c['observed_return'].get('release_load_gate'):
            from load_gated_rim_return import LoadGatedRimReturn
            actor_type=LoadGatedRimReturn
            assert sha(a.run/'release_feedback.json')==r['release_feedback_sha256']
        if c['observed_return'].get('grasp_load_gate'):
            from grasp_gated_rim_return import GraspGatedRimReturn
            actor_type=GraspGatedRimReturn
            assert sha(a.run/'grasp_feedback.json')==r['grasp_feedback_sha256']
        extra=dict(worktop_geom=c['observed_return']['worktop_geom'],return_clearance_m=c['observed_return']['inferred_release_clearance_m'])
        assert sha(a.run/'sample_observations.json')==r['sample_observations_sha256']
    actor=actor_type(m,own,inherited,prior,memory,None,grip_feedback=True,
        rim_inset_m=c['declared_rim_inset_m'],lift_start_s=c['schedule_s']['lift'][0],
        closure_wrist_rise_m=c['inferred_closure_wrist_rise_m'],
        grip_gain=c['closing_load_feedback_gain_m_per_n_s'],
        closed_thumb_target_n=c.get('closed_thumb_target_n',3.3),
        closure_wrist_advance_m=c.get('inferred_late_closure_wrist_advance_m',0.),
        plane_alignment=c.get('observed_plane_alignment'),**extra)
    index=json.loads((a.run/'camera_frames/index.json').read_text())
    assert sha(a.run/'camera_frames/index.json')==r['camera_index_sha256']
    frames={round(row['time_s']/.001):row for row in index}
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'retained_rim_controller.py','retained_grip_feedback.py','held_arm_approach.py',
        'carry_station_localization.py','map_localization.py','rolling_foot_odometry.py','balance.py','conic_balance.py','robot_separation.py']
    if c.get('observed_return'):files.extend(['observed_rim_return.py','coupon_camera_observation.py','optical_coupon_observation.py'])
    if (c.get('observed_return') or {}).get('release_load_gate'):files.append('load_gated_rim_return.py')
    if (c.get('observed_return') or {}).get('grasp_load_gate'):files.append('grasp_gated_rim_return.py')
    for name in files:
        path=Path(__file__).with_name(name)
        if name in c['source_sha256']:assert sha(path)==c['source_sha256'][name],f'Controller source changed: {name}'
        (a.output/name).write_bytes(path.read_bytes())
    maximum=0.;count=0;camera_count=0;failure=None
    try:
        for i,t in enumerate(sensors['time_s']):
            packet={k:v[i] for k,v in sensors.items()};packet['depth']=None;sample_images=None
            if i in frames:
                frame=a.run/'camera_frames'/frames[i]['file'];assert sha(frame)==frames[i]['sha256']
                with np.load(frame) as z:
                    packet['depth']=z['head_depth'].copy()
                    if 'sample_head_depth' in z:
                        sample_images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                camera_count+=1
            command=actor.torque(packet);native=round(float(t)/c['physics_timestep_s'])
            if sample_images is not None:actor.observe_sample(float(t),sample_images)
            maximum=max(maximum,float(np.max(abs(command-commands[native]))));count+=1
            if maximum>1e-10:failure='Motor commands differ';break
            if i%5000==0:print(json.dumps(dict(sensor_packets=count,max_motor_error=maximum)),flush=True)
    finally:actor.close()
    checks=dict(all_sensor_packets=count==len(sensors['time_s']),all_camera_packets=camera_count==len(index),
        exact_motor_commands=maximum<=1e-10,no_failure=failure is None)
    if c.get('observed_return'):
        checks['exact_sample_observation_plans']=json.dumps(actor.observation_events,sort_keys=True)==json.dumps(json.loads((a.run/'sample_observations.json').read_text()),sort_keys=True)
        if c['observed_return'].get('release_load_gate'):
            checks['exact_release_feedback_events']=actor.release_events==json.loads((a.run/'release_feedback.json').read_text())
        if c['observed_return'].get('grasp_load_gate'):
            checks['exact_grasp_feedback_events']=actor.grasp_events==json.loads((a.run/'grasp_feedback.json').read_text())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        compared_packets=count,compared_camera_frames=camera_count,maximum_motor_error=maximum,
        source_contract_sha256=sha(a.run/'contract.json'),source_trace_sha256=r['trace_sha256'],
        source_sensors_sha256=r['sensors_sha256'],public_robot_sha256=sha(a.robot),
        source_sha256={n:sha(a.output/n) for n in files},controller_isolated=False,
        native_object_state_input=False,physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
