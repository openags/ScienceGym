"""Screen a parking goal from an observed pre-turn robot posture.

This is a reach hypothesis for an empty, upright retained tool, not a path from
the eventual placement endpoint. Hand/tool/glass contacts need native testing.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from observed_rim_flip_planning import frame
from public_placement_path import plan


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['inputs','fixture','output']:p.add_argument(name,type=Path)
    p.add_argument('--via-raised-turn',action='store_true')
    a=p.parse_args();r=json.loads((a.inputs/'review.json').read_text())
    x=json.loads((a.inputs/'inputs.json').read_text());f=json.loads((a.fixture/'review.json').read_text())
    assert r['passed'] and r['inputs_sha256']==sha(a.inputs/'inputs.json') and r['own_state_sha256']==sha(a.inputs/'own_state.npz')
    assert f['component_complete'] and all(f['unchanged_parameter_checks'].values())
    assert f['fixture_sha256']==sha(a.fixture/'fixture.xml') and f['traces_sha256']==sha(a.fixture/'traces.npz')
    assert r['public_model_sha256']==sha(r['public_model'])
    m=mujoco.MjModel.from_xml_path(r['public_model']);own=mujoco.MjData(m)
    with np.load(a.inputs/'own_state.npz') as z:own.qpos[:]=z['qpos'];own.qvel[:]=z['qvel']
    mujoco.mj_forward(m,own);wrist=frame(own.site('right_wrist_reference'))
    S=np.asarray(x['prior']['grasp_geometry']['source_tool_from_wrist']);records=[];paths={}
    for i,row in enumerate(f['records']):
        if not row['passed_component'] or row['initial_gap_m']!=.00001:continue
        if a.via_raised_turn and row['yaw_degrees']!=180.:continue
        tool=np.eye(4);tool[:3,:3]=Rotation.from_euler('z',row['yaw_degrees'],degrees=True).as_matrix()
        tool[:3,3]=row['initial_tool_origin_m'];goal=tool@S
        pe=float(np.linalg.norm(goal[:3,3]-wrist[:3,3]));re=float(np.linalg.norm(Rotation.from_matrix(goal[:3,:3]@wrist[:3,:3].T).as_rotvec()))
        item=dict(fixture_record=i,yaw_degrees=row['yaw_degrees'],wrist_translation_m=pe,wrist_angle_rad=re,
            target_tool_frame=tool.tolist(),target_wrist_frame=goal.tolist(),passed_public_reach=False)
        try:
            if a.via_raised_turn:
                working=mujoco.MjData(m);working.qpos[:]=own.qpos;mujoco.mj_forward(m,working)
                raised=wrist.copy();raised[2,3]+=.10
                states,targets,first=plan(m,working,x['prior'],raised)
                working.qpos[:]=states[-1];mujoco.mj_forward(m,working)
                above=goal.copy();above[2,3]+=.10
                rotation=Rotation.from_matrix(above[:3,:3]@raised[:3,:3].T).as_rotvec()
                blocks=[states];frames=[targets];reviews=[first]
                for fraction in np.linspace(0.,1.,49)[1:]:
                    waypoint=raised.copy();waypoint[:3,3]=(1.-fraction)*raised[:3,3]+fraction*above[:3,3]
                    waypoint[:3,:3]=Rotation.from_rotvec(fraction*rotation).as_matrix()@raised[:3,:3]
                    segment,wrists,checked=plan(m,working,x['prior'],waypoint,steps=2)
                    blocks.append(segment[1:]);frames.append(wrists[1:]);reviews.append(checked)
                    working.qpos[:]=segment[-1];mujoco.mj_forward(m,working)
                segment,wrists,last=plan(m,working,x['prior'],goal)
                blocks.append(segment[1:]);frames.append(wrists[1:]);reviews.append(last)
                states=np.concatenate(blocks);targets=np.concatenate(frames)
                review=dict(raised_clearance_m=.10,segments=reviews,states_checked=len(states),
                    robot_only=True,tool_and_specimen_geometry_qualified=False,physical_execution_qualified=False)
            else:states,targets,review=plan(m,own,x['prior'],goal)
            item.update(passed_public_reach=True,public_path_review=review)
            paths[f'candidate_{i}']=states;paths[f'candidate_{i}_wrists']=targets
        except (RuntimeError,ValueError) as error:item['failure']=str(error)
        records.append(item);print(json.dumps(item),flush=True)
    a.output.mkdir(parents=True,exist_ok=False);np.savez_compressed(a.output/'paths.npz',**paths)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    review=dict(scope=__doc__,records=records,source_inputs_review_sha256=sha(a.inputs/'review.json'),
        source_fixture_review_sha256=sha(a.fixture/'review.json'),public_model_sha256=r['public_model_sha256'],
        paths_sha256=sha(a.output/'paths.npz'),source_sha256=sha(__file__),
        actual_post_placement_state_used=False,hand_tool_glass_contact_checked=False,
        via_raised_turn=a.via_raised_turn,
        release_executed=False,robot_parking_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(review,indent=2)+'\n')


if __name__=='__main__':main()
