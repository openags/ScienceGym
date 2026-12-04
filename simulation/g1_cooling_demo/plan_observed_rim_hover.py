"""Plan a no-contact rim hover from an earlier unobstructed RGB-D observation.

The specimen is assumed unmoved since it was seen. A retained grasp transports
the two observed tip locations in the sensed wrist frame. Flexure and slip make
this a bounded manipulation hypothesis, not measured current tip positions.
No private evaluation fields or native object state enter planning.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from observed_rim_planning import observed_memory, plan_hover


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['observed','current','robot','grasp','output']:p.add_argument(n,type=Path)
    p.add_argument('--hover-m',type=float,default=.003)
    p.add_argument('--waist-motion-limit-rad',type=float,default=0.)
    a=p.parse_args()
    if not .003<=a.hover_m<=.02:p.error('This path must stop at least 3 mm above the observed rim')
    if not 0.<=a.waist_motion_limit_rad<=.05:p.error('Waist adjustment must be between 0 and 0.05 rad')
    earlier=json.loads((a.observed/'review.json').read_text());now=json.loads((a.current/'review.json').read_text())
    for folder,r in [(a.observed,earlier),(a.current,now)]:
        assert r['public_robot_sha256']==sha(a.robot) and r['inputs_sha256']==sha(folder/'inputs.npz')
    assert earlier['specimen_observation']['candidate_found'] and earlier['blank_specimen_rejected']
    assert earlier['distal_observation']['both_visible']
    memory=observed_memory(earlier)
    with np.load(a.current/'inputs.npz') as z:raw={k:z[k] for k in z.files}
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']};packet.update(time_s=0.,depth=None)
    m=mujoco.MjModel.from_xml_path(str(a.robot))
    d,localization=localize_station(m,packet,raw.get('map_head_depth',raw['head_depth']),raw['estimated_xy_m'])
    initial=d.qpos.copy();initial_v=d.qvel.copy()
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    shape=a.grasp/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    a.output.mkdir(parents=True,exist_ok=False)
    paths,plan=plan_hover(m,d,prior,tool,memory,hover_m=a.hover_m,waist_motion_limit_rad=a.waist_motion_limit_rad)
    np.savez_compressed(a.output/'paths.npz',**paths)
    np.savez_compressed(a.output/'initial_estimate.npz',qpos=initial,qvel=initial_v)
    files=[Path(__file__).name,'observed_rim_planning.py','held_arm_planning.py','joint_rrt.py','source_proximity.py','robot_source_meshes.py','ftir_hand.py','carry_station_localization.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passing_paths=len(paths),localization=localization,**memory,**plan,
        original_native_contact_acceptance_changed=False,
        initial_estimate_sha256=sha(a.output/'initial_estimate.npz'),paths_sha256=sha(a.output/'paths.npz'),
        public_robot_sha256=sha(a.robot),observed_review_sha256=sha(a.observed/'review.json'),
        current_review_sha256=sha(a.current/'review.json'),source_sha256={n:sha(a.output/n) for n in files},
        stationary_sample_and_retained_grasp_are_hypotheses=True,requires_same_chain_initial_observation=True,
        grasping_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passing_paths','predicted_current_tips_m','hover_target_tip_m','target_wrist','rows']}),flush=True)


if __name__=='__main__':main()
