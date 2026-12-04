"""Check the live inspection-to-stance control boundary using recorded sensors.

Planning, waiting, inherited holding commands and clock checks are exercised.
The repeated sensor packet below is a software stimulus, not a native rollout.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from pickup_groot_actor import ToolActor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['observation','source','request','output']:p.add_argument(name,type=Path)
    a=p.parse_args()
    r=json.loads((a.observation/'review.json').read_text())
    c=json.loads((a.source/'contract.json').read_text())
    assert r['source_trace_sha256']==sha(a.source/'trace.npz')
    assert r['inputs_sha256']==sha(a.observation/'inputs.npz')
    robot=a.source/'controller_model/world.xml';assert r['public_robot_sha256']==sha(robot)
    with np.load(a.observation/'inputs.npz') as z:raw={k:z[k] for k in z.files}
    with zipfile.ZipFile(a.source/'trace.npz') as archive:
        times=rows(archive,'time');last=len(times)-1;torque=rows(archive,'ctrl',last,last+1)[0]
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None);depth=raw.get('map_head_depth',raw['head_depth'])
    m=mujoco.MjModel.from_xml_path(str(robot))
    own,_=localize_station(m,packet,depth,raw['estimated_xy_m'])
    actor=ToolActor.__new__(ToolActor);actor.m=m;actor.arm=SimpleNamespace(d=own)
    actor.stand=None;actor.stand_started=None;actor.stand_events=[];actor.poses=[];actor.groot_started=5.
    actor.stand_request=json.loads(a.request.read_text())
    assert actor.stand_request['source_assembly']['public_model_sha256']==sha(robot)
    actor.arm_prior=json.loads((a.source/'policy_source/tool_prior.json').read_text())
    assert sha(a.source/'policy_source/tool_prior.json')==c['controller_prior_sha256']
    shape=a.source/'object_shape_source/tool_shape.glb';assert sha(shape)==actor.arm_prior['tool_shape_sha256']
    actor.mesh=trimesh.load(shape,force='scene',process=False).to_geometry()
    event=dict(kind='preceding_inspection_event',time_s=99.)
    obs=dict(packet,time_s=100.,head_depth=None)
    wait=actor.stand_update(obs,torque,[event])
    checks=dict(wait_for_depth=wait['phase']=='station_stand_localize' and not wait['complete'],
        hold_command_unchanged=np.array_equal(wait['torque'],torque),no_plan_before_depth=actor.stand is None)
    obs.update(time_s=100.2,head_depth=depth)
    expected,_=localize_station(m,packet,depth,own.qpos[:2])
    first=actor.stand_update(obs,torque,[event])
    # Compare the actual handoff initialization. The first torque call
    # legitimately performs another odometry/depth update of the estimate.
    state_error=float(np.max(abs(actor.stand.initial_sensor_qpos-expected.qpos)))
    checks.update(preceding_event_retained=first['events'][0]==event,
        one_handoff=sum(e.get('kind')=='sensor_based_station_stand_handoff' for e in first['events'])==1,
        current_estimate_preserved=actor.stand.plan_evidence['initial_estimate_preserved'] and state_error<1e-12
            and np.array_equal(actor.stand.initial_sensor_qvel,expected.qvel),
        current_state_path=len(actor.stand.path)==61 and np.max(abs(actor.stand.path[0]-expected.qpos))<.001,
        inherited_hand_targets=np.array_equal(actor.stand.hand_target,expected.qpos[actor.stand.qa[actor.stand.hand]]),
        whole_body_path=actor.stand.whole_body_path,
        finite_motor_commands=bool(np.isfinite(first['torque']).all()),source_motor_bounds=True)
    for i in range(1,101):
        obs.update(time_s=100.2+i*.001,head_depth=None)
        response=actor.stand_update(obs,None,None);u=response['torque']
        checks['finite_motor_commands'] &= bool(np.isfinite(u).all())
        checks['source_motor_bounds'] &= bool(np.all(u>=m.actuator_ctrlrange[:,0]) and np.all(u<=m.actuator_ctrlrange[:,1]))
    checks['handoff_does_not_repeat']=len(response['events'])==2 and actor.stand_started==100.2
    try:actor.stand_update(obs,None,None)
    except ValueError:checks['repeated_clock_rejected']=True
    else:checks['repeated_clock_rejected']=False
    actor.stand.close()
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'pickup_groot_actor.py','held_stance_transition.py','held_stance_planning.py','held_arm_approach.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks={k:bool(v) for k,v in checks.items()},
        initial_own_state_error=state_error,source_observation_sha256=sha(a.observation/'review.json'),
        source_request_sha256=sha(a.request),source_trace_sha256=r['source_trace_sha256'],
        source_sha256={n:sha(a.output/n) for n in files},physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=report['checks'],initial_own_state_error=state_error)),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
