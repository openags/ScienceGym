"""Screen robot retreat poses for seeing a placed copper back in the head camera.

This is an offline observability test, not a release or a dynamics execution.
Public robot state, tool geometry and the declared support recipe determine
the arm path. A separate private scene copy assumes placement has completed
solely to render the candidate camera view and score its observation error.
No object is assigned or teleported in a running experiment.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from copper_back_observation import detect
from coupon_camera_observation import camera_arguments
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from observed_rim_flip_planning import frame
from probe_observed_rim_flip import original_guard_contract
from sample_contact_checks import CachedToolContactGuard
from screen_recorded_rim_flip import assign,pose
from tool_cameras import ToolCameras


def retreat_path(model, initial, prior, center, normal, distance, height, lateral=0.):
    """Plan own arm geometry only; placement and opening are preconditions."""
    d=mujoco.MjData(model);d.qpos[:]=initial;mujoco.mj_forward(model,d)
    wrist=frame(d.site('right_wrist_reference'))
    source=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])
    outward=(wrist@np.linalg.inv(source))[:3,0]
    outward-=normal*float(outward@normal);outward/=np.linalg.norm(outward)
    if outward@(wrist[:3,3]-center)<0.:outward=-outward
    sideways=np.cross(normal,outward)
    names=['waist_'+n+'_joint' for n in ['yaw','roll','pitch']]+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    ids=np.array([model.joint(n).id for n in names]);qa=model.jnt_qposadr[ids]
    low=model.jnt_range[ids,0]+.005;high=model.jnt_range[ids,1]-.005
    pairs=[(model.geom(a).id,model.geom(b).id) for a,b in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0'),
        ('right_shoulder_yaw_link_collision_0','torso_link_collision_0')]]
    points=np.zeros(6);states=[];targets=[];failure=None
    # First clear the rim horizontally; only then lift and retract for sight.
    offsets=[outward*x for x in np.linspace(0.,.004,5)]
    offsets += [outward*.004+normal*x for x in np.linspace(0.,height,9)[1:]]
    offsets += [outward*x+normal*height for x in np.linspace(.004,distance,17)[1:]]
    if lateral:offsets += [outward*distance+normal*height+sideways*x for x in np.linspace(0.,lateral,17)[1:]]
    for index,offset in enumerate(offsets):
        goal=wrist[:3,3]+offset;anchor=d.qpos[qa].copy()
        def residual(q):
            d.qpos[qa]=q;mujoco.mj_kinematics(model,d);actual=d.site('right_wrist_reference')
            clearance=[min(0.,mujoco.mj_geomDistance(model,d,a,b,.01,points)-.0008)/.001 for a,b in pairs]
            return np.r_[(actual.xpos-goal)/.01,
                Rotation.from_matrix(wrist[:3,:3]@actual.xmat.reshape(3,3).T).as_rotvec()/.1,
                clearance,.0001*(q-anchor)]
        fit=least_squares(residual,np.clip(anchor,low,high),bounds=(low,high),
            max_nfev=160,ftol=1e-9,xtol=1e-9,gtol=1e-9)
        errors=residual(fit.x)
        if np.linalg.norm(errors[:3])*.01>.0002 or np.linalg.norm(errors[3:6])*.1>.005:
            failure=dict(index=index,kind='own_arm_reach',position_error_m=float(np.linalg.norm(errors[:3])*.01),
                rotation_error_rad=float(np.linalg.norm(errors[3:6])*.1));break
        states.append(d.qpos.copy());target=wrist.copy();target[:3,3]=goal;targets.append(target)
    return dict(passed=failure is None,failure=failure,own_path=np.asarray(states),
        wrist_targets=np.asarray(targets),outward_work=outward.tolist(),sideways_work=sideways.tolist())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['source','inputs','plan','geometry','recipe','output']:p.add_argument(key,type=Path)
    p.add_argument('--lateral-screen',action='store_true')
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
    er=json.loads((a.inputs/'review.json').read_text());exported=json.loads((a.inputs/'inputs.json').read_text())
    gr=json.loads((a.geometry/'review.json').read_text());pr=json.loads((a.plan/'review.json').read_text())
    recipe=json.loads(a.recipe.read_text())
    assert er['passed'] and er['inputs_sha256']==sha(a.inputs/'inputs.json')
    assert gr['passed_dense_geometry'] and gr['source_world_sha256']==sha(a.source/'world.xml')
    assert gr['source_screen_sha256']==sha(a.plan/'review.json')
    assert pr['passed_public_planning'] and pr['request_sha256']==sha(a.recipe)
    assert pr['paths_sha256']==sha(a.plan/'paths.npz') and pr['public_model_sha256']==er['public_model_sha256']
    assert er['public_model_sha256']==sha(er['public_model'])
    cm=mujoco.MjModel.from_xml_path(er['public_model']);own=mujoco.MjData(cm)
    with np.load(a.plan/'paths.npz') as z:initial=z['own_path'][-1].copy()
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    with np.load(a.geometry/'reviewed_key_states.npz') as z:physical=z['qpos'][-1].copy()
    d.qpos[:]=physical;mujoco.mj_fwdPosition(m,d)
    tool_relative=np.linalg.inv(pose(d.site('right_wrist_reference')))@pose(d.body('tweezer'))
    coupon_pose=pose(d.body('optical_witness_white'));audit=NativeMountAudit(m)
    vertices=audit._local_vertices(m.geom('optical_copper_witness').id)
    face=vertices.mean(0);face[2]=vertices[:,2].min();back=vertices.mean(0);back[2]=vertices[:,2].max()
    target=np.asarray(recipe['target_copper_paint_side_face_center_m'])
    normal=np.asarray(recipe['support_normal_work']);target=target-normal*recipe['preplacement_clearance_m']
    axis=np.cross(coupon_pose[:3,2],normal);angle=float(np.arctan2(np.linalg.norm(axis),coupon_pose[:3,2]@normal))
    if np.linalg.norm(axis)>1e-12:
        coupon_pose[:3,:3]=Rotation.from_rotvec(axis/np.linalg.norm(axis)*angle).as_matrix()@coupon_pose[:3,:3]
    coupon_pose[:3,3]=target-coupon_pose[:3,:3]@face
    expected_back=coupon_pose[:3,3]+coupon_pose[:3,:3]@back
    guard=CachedToolContactGuard(m,dict(original_guard_contract(a.source),retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    camera=ToolCameras(m,height=720,width=1280);records=[];paths={}
    try:
        cases=[(.04,.02,side) for side in [.06,-.06,.10,-.10]] if a.lateral_screen else [(d,h,0.) for d,h in [(.04,.02),(.08,.03),(.12,.03),(.08,.06)]]
        for distance,height,lateral in cases:
            name=f'out_{distance:.2f}_up_{height:.2f}_side_{lateral:.2f}'
            result=retreat_path(cm,initial,exported['prior'],target,normal,distance,height,lateral)
            row=dict(candidate=name,outward_distance_m=distance,raise_m=height,
                lateral_distance_m=lateral,sideways_work=result['sideways_work'],
                public_arm_path_passed=result['passed'],public_failure=result['failure'],
                outward_work=result['outward_work'],geometry_is_unexecuted_post_release_hypothesis=True)
            paths[name]=result['own_path'];paths[name+'_wrists']=result['wrist_targets']
            if result['passed']:
                own.qpos[:]=result['own_path'][-1];mujoco.mj_forward(cm,own)
                d.qpos[:]=physical
                for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=own.joint(j).qpos
                mujoco.mj_kinematics(m,d);assign(d,'tweezer',pose(d.site('right_wrist_reference'))@tool_relative)
                assign(d,'optical_witness_white',coupon_pose);mujoco.mj_fwdPosition(m,d)
                row['final_hypothesis_contact_violation']=guard.first_violation(d,0.)
                images=camera.read(d);args=camera_arguments(cm,own,images['head_depth'],
                    exported['source_public_cycle_inputs']['arguments']['worktop_geom'])
                observation=detect(images['head_rgb'],*args);row['observation']=observation
                if observation['candidate_found']:
                    candidate=observation['candidate']
                    row['private_center_error_m']=float(np.linalg.norm(np.asarray(candidate['center_m'])-expected_back))
                    row['private_normal_error_rad']=float(np.arccos(np.clip(np.asarray(candidate['normal_toward_camera'])@normal,-1.,1.)))
                row['visible_placed_face']=bool(observation['candidate_found'] and row.get('private_center_error_m',1.)<.001
                    and row.get('private_normal_error_rad',1.)<.03)
                frame_name=name+'.npz';np.savez_compressed(a.output/frame_name,rgb=images['head_rgb'],depth=images['head_depth'],
                    world_from_depth_camera=args[1],world_from_rgb_camera=args[2],depth_fovy=args[3],rgb_fovy=args[4],bounds=args[5])
                Image.fromarray(images['head_rgb']).save(a.output/(name+'.png'))
                row.update(frame=frame_name,frame_sha256=sha(a.output/frame_name))
            records.append(row);print(json.dumps(row),flush=True)
    finally:camera.close()
    np.savez_compressed(a.output/'planning_paths.npz',**paths)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    review=dict(scope=__doc__,records=records,passing_view_candidates=sum(r.get('visible_placed_face',False) for r in records),
        source_inputs_review_sha256=sha(a.inputs/'review.json'),source_plan_review_sha256=sha(a.plan/'review.json'),
        source_geometry_review_sha256=sha(a.geometry/'review.json'),source_geometry_states_sha256=sha(a.geometry/'reviewed_key_states.npz'),
        source_world_sha256=sha(a.source/'world.xml'),source_recipe_sha256=sha(a.recipe),source_sha256=sha(__file__),
        paths_sha256=sha(a.output/'planning_paths.npz'),public_model_sha256=er['public_model_sha256'],
        native_object_state_input_to_planner=False,placement_assumed_only_in_private_planning_copy=True,
        assumed_settled_specimen_rotation_correction_rad=angle,
        descent_release_and_retreat_physics_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(review,indent=2)+'\n')


if __name__=='__main__':main()
