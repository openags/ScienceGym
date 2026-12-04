"""Replan from a saved native sensor packet, without loading the physical scene.

This is a planning diagnostic. No stored robot trajectory or instrument pose
is read, and no robot operation is credited.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from dex3_ftir_hand import POINTING
from dex3_ftir_planning import ObservedKeyApproach
from ftir_vision import KeyRowObservation
from observations import StateEstimate


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','prior','output']:p.add_argument(n,type=Path)
    p.add_argument('--time',type=float,default=2.1)
    p.add_argument('--housing-clearance',type=float)
    p.add_argument('--plan-waist',action='store_true')
    a=p.parse_args();run,prior,out=[getattr(a,n).resolve() for n in ['run','prior','output']]
    setup=json.loads((run/'policy_source/robot_setup.json').read_text())
    result=json.loads((run/'result.json').read_text())
    assert result['sensors_sha256']==sha(run/'sensors.npz')
    assert result['camera_index_sha256']==sha(run/'camera_index.json')
    model=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));data=mujoco.MjData(model)
    data.qpos[:7]=setup['root_qpos']
    for n,v in setup['joints'].items():data.joint(n).qpos[0]=v
    mujoco.mj_forward(model,data);estimate=StateEstimate(model,data)
    with np.load(run/'sensors.npz') as z:
        indices=np.flatnonzero(z['camera_frame_id']>=0)
        i=int(indices[np.argmin(abs(z['time_s'][indices]-a.time))]);frame_id=int(z['camera_frame_id'][i])
        packet={k:z[k][i].copy() for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    entry=json.loads((run/'camera_index.json').read_text())[frame_id]
    assert entry['sha256']==sha(run/entry['file'])
    with np.load(run/entry['file']) as frame:rgb=frame['rgb'];depth=frame['depth']
    estimate.update(packet|{'depth':depth});detection=KeyRowObservation(model,data).observe(rgb,depth)
    assert detection['accepted']
    margin=setup.get('housing_clearance_m',.002) if a.housing_clearance is None else a.housing_clearance
    planner=ObservedKeyApproach(model,data,depth,hand_q={n:setup['joints'][n] for n in POINTING},
        exterior_prior=prior,housing_clearance=margin,plan_waist=a.plan_waist or setup.get('plan_waist',False))
    plan=planner.build(detection,setup['target_key_label'],press_depth=setup['press_depth_m'])
    out.mkdir(parents=True,exist_ok=False)
    modules=[Path(__file__).name,'dex3_ftir_planning.py','ftir_exterior_prior.py','dex3_ftir_hand.py',
        'ftir_vision.py','observations.py','source_proximity.py','joint_rrt.py','ftir_hand.py',
        'robot_source_meshes.py','tool_approach_planning.py']
    for name in modules:shutil.copyfile(Path(__file__).with_name(name),out/name)
    report=dict(scope=__doc__,planned=plan['planned'],plan=plan,packet_time_s=float(packet['time_s']),
        source_sensors_sha256=sha(run/'sensors.npz'),source_camera_sha256=entry['sha256'],
        source_robot_sha256=sha(run/'controller_model/world.xml'),source_prior_sha256=sha(prior),
        source_sha256={n:sha(out/n) for n in modules},qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(planned=plan['planned'],registration=plan.get('exterior_registration'),
        attempts=[{k:v for k,v in x.items() if k!='rrt'} for x in plan.get('attempts',[])])),flush=True)


if __name__=='__main__':main()
