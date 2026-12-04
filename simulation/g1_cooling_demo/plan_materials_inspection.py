"""Screen a carried-tool arm approach from sensed materials-station arrival.

The input consists of saved native sensors, the public robot/map, a public
unposed grasp, and an authored work target. No native handled-object state is
used. Static paths do not establish balance, grasp retention or execution.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha


def pose(obj):
    value=np.eye(4);value[:3,:3]=obj.xmat.reshape(3,3);value[:3,3]=obj.xpos
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['observation','robot','grasp_run','component','output']:p.add_argument(n,type=Path)
    p.add_argument('--inspection-roll-degrees',type=float,help='Inspect before assuming the work orientation: rotate about the nominal held-tool long axis by at most 60 degrees')
    p.add_argument('--joint-space',action='store_true',help='Screen joint routes when direct wrist-pose interpolation is unreachable')
    p.add_argument('--heights',type=float,nargs='+',default=[.06,.09,.12])
    a=p.parse_args();out=a.output
    if a.inspection_roll_degrees is not None and abs(a.inspection_roll_degrees)>60.:p.error('Inspection roll is limited to 60 degrees')
    report=json.loads((a.observation/'review.json').read_text())
    assert report['inputs_sha256']==sha(a.observation/'inputs.npz') and report['public_robot_sha256']==sha(a.robot)
    with np.load(a.observation/'inputs.npz') as z:inputs={k:z[k] for k in z.files}
    packet={k:inputs[k] for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    model=mujoco.MjModel.from_xml_path(str(a.robot))
    depth=inputs.get('map_head_depth',inputs['head_depth'])
    data,localization=localize_station(model,packet,depth,inputs['estimated_xy_m'])
    initial=data.qpos.copy();initial_velocity=data.qvel.copy()
    prior=json.loads((a.grasp_run/'policy_source/tool_prior.json').read_text())
    shape=a.grasp_run/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    # An authored wrist recipe is a target, not a measured tool/sample pose.
    with np.load(a.component/'component_trace.npz') as z:target=z['prescribed_wrist_poses'][0].copy()
    from held_arm_planning import screen_paths
    out.mkdir(parents=True,exist_ok=False)
    paths,rows=screen_paths(model,data,prior,tool,target,inspection_roll_degrees=a.inspection_roll_degrees,heights=a.heights,joint_space=a.joint_space)
    for row in rows:print(json.dumps({k:v for k,v in row.items() if k!='checks'}),flush=True)
    np.savez_compressed(out/'paths.npz',**paths)
    np.savez_compressed(out/'initial_estimate.npz',qpos=initial,qvel=initial_velocity)
    files=[Path(__file__).name,'held_arm_planning.py','joint_rrt.py','source_proximity.py','robot_source_meshes.py','ftir_hand.py']
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passing_paths=len(paths),rows=rows,localization=localization,
        inspection_roll_degrees=a.inspection_roll_degrees,joint_space=a.joint_space,
        native_sensor_inputs_sha256=sha(a.observation/'inputs.npz'),public_robot_sha256=sha(a.robot),
        source_grasp_sha256=sha(a.grasp_run/'policy_source/tool_prior.json'),
        authored_target_source_sha256=sha(a.component/'component_trace.npz'),
        initial_estimate_sha256=sha(out/'initial_estimate.npz'),paths_sha256=sha(out/'paths.npz'),
        source_sha256={name:sha(out/name) for name in files},
        fixed_body_clearance_qualified=False,tool_tip_observation_qualified=False,
        physical_execution_qualified=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
