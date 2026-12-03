"""Exercise the arrival/arm boundary against retained native sensors.

Checks waiting for raw depth, retained holding torque, newly screened own-state
paths, sensor clock continuity and motor limits. This does not integrate a
physical plant or credit a continuous experiment.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from pickup_groot_actor import ToolActor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['inspection','arrival','grasp','request','output']:p.add_argument(name,type=Path)
    a=p.parse_args()
    c=json.loads((a.inspection/'contract.json').read_text())
    with np.load(a.inspection/'station_localization_inputs.npz') as z:raw={k:z[k] for k in z.files}
    with np.load(a.inspection/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with np.load(a.arrival/'trace.npz') as z:torque=z['motor_controls'][-1].copy()
    model=mujoco.MjModel.from_xml_path(str(a.grasp/'controller_model/world.xml'))
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    own,_=localize_station(model,packet,raw['head_depth'],raw['initial_estimated_xy_m'])
    actor=ToolActor.__new__(ToolActor)
    actor.m=model;actor.arrival=SimpleNamespace(d=own)
    actor.arm=None;actor.arm_started=None;actor.arm_events=[];actor.poses=[];actor.groot_started=5.
    actor.arm_request=json.loads(a.request.read_text())
    actor.arm_prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    actor.mesh=trimesh.load(a.grasp/'object_shape_source/tool_shape.glb',force='scene',process=False).to_geometry()
    actor.tool_mass=c['station_localization']['public_tool_mass_kg']
    actor.tool_com=np.asarray(c['station_localization']['public_tool_com_in_wrist_m'])
    event=dict(kind='preceding_station_event',time_s=99.)
    obs=dict(packet,time_s=100.,head_depth=None)
    wait=actor.arm_update(obs,torque,[event])
    checks=dict(wait_for_depth=wait['phase']=='station_arm_localize' and not wait['complete'],
        hold_command_unchanged=np.array_equal(wait['torque'],torque),no_plan_before_depth=actor.arm is None)
    obs.update(time_s=100.2,head_depth=raw['head_depth'])
    # The boundary deliberately re-localizes from the preceding estimate.
    # Compare against that sensor calculation, not the earlier map estimate.
    expected,_=localize_station(model,packet,raw['head_depth'],own.qpos[:2])
    first=actor.arm_update(obs,torque,[event]);initial_error=float(np.max(abs(actor.arm.d.qpos-expected.qpos)))
    checks.update(preceding_event_retained=first['events'][0]==event,
        one_handoff=sum(e.get('kind')=='sensor_based_station_arm_handoff' for e in first['events'])==1,
        observed_start_preserved=initial_error<1e-12,
        holding_targets_inherited=np.array_equal(actor.arm.hand_target,own.qpos[actor.arm.qa[actor.arm.hand]]),
        screened_path_from_observation=np.max(abs(actor.arm.path[0]-own.qpos))<.001,
        finite_native_motor_command=np.isfinite(first['torque']).all(),
        motor_limits=np.all(first['torque']>=model.actuator_ctrlrange[:,0]) and np.all(first['torque']<=model.actuator_ctrlrange[:,1]))
    for i in range(1,101):
        obs={k:sensors[k][i] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        obs.update(time_s=100.2+i*.001,head_depth=None)
        response=actor.arm_update(obs,None,None)
        checks['finite_native_motor_command'] &= np.isfinite(response['torque']).all()
        checks['motor_limits'] &= np.all(response['torque']>=model.actuator_ctrlrange[:,0]) and np.all(response['torque']<=model.actuator_ctrlrange[:,1])
    checks['handoff_does_not_repeat']=len(response['events'])==2 and actor.arm_started==100.2
    try:actor.arm_update(obs,None,None)
    except ValueError:checks['repeated_sensor_clock_rejected']=True
    else:checks['repeated_sensor_clock_rejected']=False
    a.output.mkdir(parents=True,exist_ok=False)
    files=['check_station_arm_handoff.py','pickup_groot_actor.py','held_arm_planning.py','held_arm_approach.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        initial_own_state_error=initial_error,source_sensor_inputs_sha256=sha(a.inspection/'station_localization_inputs.npz'),
        source_request_sha256=sha(a.request),source_sha256={n:sha(a.output/n) for n in files},
        physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
