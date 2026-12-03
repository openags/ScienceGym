"""Exercise the depth-arrival software boundary using retained native inputs.

The completed walking stage is stubbed. This check does not execute or credit
pickup, walking, physical station arrival, or a complete experiment.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np

from device_contact_scope import sha
from pickup_groot_actor import ToolActor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','observation','robot','prior','goal','output']:p.add_argument(name,type=Path)
    a=p.parse_args();out=a.output
    model=mujoco.MjModel.from_xml_path(str(a.robot));actor=object.__new__(ToolActor)
    prior=json.loads(a.prior.read_text());review=json.loads((a.run/'review.json').read_text())
    actor.m=model;actor.tool_mass=prior['known_tool_mass_kg'];actor.tool_com=np.asarray(prior['known_tool_com_in_wrist_m'])
    actor.arrival_request=json.loads(a.goal.read_text());actor.arrival=None;actor.arrival_started=None
    actor.arrival_events=[];actor.groot_started=0.;actor.poses=[]
    actor.groot=SimpleNamespace(navigation=SimpleNamespace(position=np.array(review['navigation']['last_estimated_xy_m'])))
    with np.load(a.observation/'sensor_inputs.npz') as z:
        packet={k:z[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        depth=z['head_depth'];rgb=z['head_rgb']
    packet.update(time_s=0.,head_depth=None,head_rgb=None)
    with np.load(a.run/'trace.npz') as z:torque=z['motor_controls'][-1].copy()
    waiting=actor.arrival_update(packet,torque,[])
    checks=dict(requests_fresh_camera=waiting['phase']=='station_localize' and not waiting['complete'],
        retains_preceding_command=np.array_equal(waiting['torque'],torque))
    response=actor.arrival_update(dict(packet,head_depth=depth,head_rgb=rgb),torque,[])
    handoff=next(e for e in response['events'] if e.get('kind')=='sensor_based_station_arrival_handoff')
    checks.update(camera_registration_accepted=handoff['localization']['registration']['accepted'],
        corrected_estimate_not_ignored=np.linalg.norm(np.array(handoff['localization']['corrected_estimated_position_m'])[:2]-actor.groot.navigation.position)>.05,
        no_reset_or_object_input=not handoff['plant_reset'] and not handoff['object_pose_input'],
        declared_goal=np.array_equal(handoff['route'][-1]['goal_xy_m'],actor.arrival_request['foot_center_xy_m']),
        starts_live_arrival=response['phase']=='station_arrival' and not response['complete'])
    finite=True;bounded=True
    for i in range(1,251):
        response=actor.arrival_update(dict(packet,time_s=.001*i),None,None)
        command=response['torque'];finite &= np.isfinite(command).all()
        bounded &= np.all(command>=model.actuator_ctrlrange[:,0]) and np.all(command<=model.actuator_ctrlrange[:,1])
    checks.update(consecutive_sensor_packets_finite=finite,source_motor_command_bounds=bounded)
    out.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__),Path('pickup_groot_actor.py'),Path('carry_station_localization.py')]
    for file in files:(out/file.name).write_bytes(file.read_bytes())
    record=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        localization=handoff['localization'],source_trace_sha256=sha(a.run/'trace.npz'),
        source_observations_sha256=sha(a.observation/'sensor_inputs.npz'),
        code_sha256={f.name:sha(out/f.name) for f in files},physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record))
    raise SystemExit(0 if record['passed'] else 1)


if __name__=='__main__':main()
