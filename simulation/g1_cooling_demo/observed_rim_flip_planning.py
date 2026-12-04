"""Plan a held-coupon turn from public robot state and observed copper face.

The face-center convention is the observed bare copper plane on the painted
side, not the specimen COM. The prepared support target is a declared recipe
prior. No plant state or actual tool/specimen joint is accepted or queried.
This plans robot geometry; loaded retention and support need native execution.
"""
import copy

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from carry_tool_actor import declared_sole_support,validate_support_prior
from observed_sample_lift_gate import review as review_lift


def frame(site):
    value=np.eye(4);value[:3,:3]=site.xmat.reshape(3,3);value[:3,3]=site.xpos
    return value


def plan(model,own,prior,memory,observation,request):
    if any(model.body(i).name in {'tweezer','optical_witness_white','vacuum_pen'} for i in range(model.nbody)):
        raise ValueError('A public robot/static-map model is required')
    if request.get('support_target_source')!='declared_prepared_workspace':
        raise ValueError('The support recipe must declare its pose prior explicitly')
    normal=np.array(memory['observed_specimen_normal'],dtype=float,copy=True)
    if normal.shape!=(3,) or not np.isfinite(normal).all() or np.linalg.norm(normal)<1e-8:
        raise ValueError('A finite observed face normal is required')
    normal/=np.linalg.norm(normal)
    accepted=review_lift(memory['observed_specimen_center_m'],normal,observation)
    if not accepted['accepted']:raise ValueError('Observed specimen lift is required before flip planning')
    center=np.asarray(observation['candidate']['center_m'],dtype=float)
    face_normal=np.asarray(observation['candidate']['normal_toward_camera'],dtype=float)
    if face_normal.shape!=(3,) or not np.isfinite(face_normal).all() or abs(np.linalg.norm(face_normal)-1.)>1e-6 or face_normal@normal<np.cos(.10):
        raise ValueError('The initial painted-side copper face must still point upward')
    target=np.asarray(request['target_copper_paint_side_face_center_m'],dtype=float)
    support_normal=np.asarray(request['support_normal_work'],dtype=float)
    if support_normal.shape!=(3,) or not np.isfinite(support_normal).all() or abs(np.linalg.norm(support_normal)-1.)>1e-6 or support_normal@normal<np.cos(.10):
        raise ValueError('The declared support plane must match the local work surface')
    offset=np.asarray(request['pivot_offset_work_m'],dtype=float)
    height=float(request['raise_above_observed_face_m']);lowering=float(request['crouch_on_lower_m'])
    direction=request.get('turn_direction_about_outward_tool_axis',1)
    if type(direction) is not int or direction not in (-1,1):
        raise ValueError('Turn direction must explicitly select one half-turn branch')
    view_yaw=float(request.get('post_flip_view_yaw_degrees',0.))
    if not np.isfinite(view_yaw) or abs(view_yaw)>45.:
        raise ValueError('The local viewing yaw must remain within 45 degrees')
    restore_yaw=request.get('restore_view_yaw_before_lowering',False)
    if type(restore_yaw) is not bool:raise ValueError('Viewing-yaw restoration must be explicit')
    if (target.shape!=(3,) or offset.shape!=(2,) or not np.isfinite(np.r_[target,offset,height,lowering]).all()
            or np.linalg.norm(target-center)>.4 or np.linalg.norm(offset)>.2 or not .08<=height<=.22 or not 0.<=lowering<=.2):
        raise ValueError('Flip recipe exceeds the screened local workspace')
    d=mujoco.MjData(model);d.qpos[:]=own.qpos;d.qvel[:]=own.qvel;mujoco.mj_forward(model,d)
    initial=d.qpos.copy();wrist=frame(d.site('right_wrist_reference'))
    # The wrist origin is laterally offset from the tool. Its vector to the
    # specimen is not the tweezer's long axis and can tilt fingers into the
    # bench during a half-turn. Use the source CAD frame of this retained grasp.
    tool_frame=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'],dtype=float)
    if tool_frame.shape!=(4,4) or not np.isfinite(tool_frame).all():raise ValueError('Missing public retained tool frame')
    axis=(wrist@np.linalg.inv(tool_frame))[:3,0];axis-=normal*(axis@normal)
    if np.linalg.norm(axis)<.9:raise ValueError('The retained tool axis is not aligned with the initial specimen plane')
    axis/=np.linalg.norm(axis)
    if axis@(wrist[:3,3]-center)<0.:axis=-axis
    feet={side:frame(d.site(side+'_sole')) for side in ['left','right']}
    names=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    ids=np.array([model.joint(n).id for n in names]);qa=model.jnt_qposadr[ids]
    lo=model.jnt_range[ids,0]+.005;hi=model.jnt_range[ids,1]-.005
    pairs=[(model.geom(a).id,model.geom(b).id) for a,b in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0'),
        ('right_shoulder_yaw_link_collision_0','torso_link_collision_0')]]
    points=np.zeros(6)
    collision=copy.copy(model);collision.opt.disableflags &= ~int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    cd=mujoco.MjData(collision);support=validate_support_prior(collision,prior['carry_support_contacts'])
    def crouch(amount):
        d.qpos[2]=initial[2]-amount;error_max=0.
        for side in ['left','right']:
            joints=np.array([model.joint(side+'_'+n+'_joint').id for n in ['hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll']])
            addresses=model.jnt_qposadr[joints];low=model.jnt_range[joints,0]+.005;high=model.jnt_range[joints,1]-.005
            goal=feet[side]
            def error(q):
                d.qpos[addresses]=q;mujoco.mj_kinematics(model,d);actual=frame(d.site(side+'_sole'))
                return np.r_[(actual[:3,3]-goal[:3,3])/.01,Rotation.from_matrix(goal[:3,:3]@actual[:3,:3].T).as_rotvec()/.1]
            fit=least_squares(error,np.clip(d.qpos[addresses],low,high),bounds=(low,high),max_nfev=150,ftol=1e-11,xtol=1e-11,gtol=1e-11)
            error_max=max(error_max,float(np.linalg.norm(error(fit.x))))
        return error_max
    pivot=center+np.r_[offset,height];above=target+height*support_normal
    flip=Rotation.from_rotvec(np.pi*axis).as_matrix();turned=flip@face_normal
    correction_axis=np.cross(turned,-support_normal);sine=np.linalg.norm(correction_axis)
    correction=(np.eye(3) if sine<1e-10 else Rotation.from_rotvec(
        correction_axis/sine*np.arctan2(sine,float(turned@(-support_normal)))).as_matrix())
    base_final=correction@flip;final=base_final
    if view_yaw:
        final=Rotation.from_rotvec(np.deg2rad(view_yaw)*support_normal).as_matrix()@final
    turn_vector=Rotation.from_matrix(final).as_rotvec()
    if direction*(turn_vector@axis)<0.:turn_vector*=1.-2*np.pi/np.linalg.norm(turn_vector)
    commands=[]
    for u in np.linspace(0.,1.,9):commands.append((center*(1-u)+pivot*u,np.eye(3),'raise'))
    for u in np.linspace(0.,1.,37)[1:]:commands.append((pivot,Rotation.from_rotvec(u*turn_vector).as_matrix(),'turn'))
    for u in np.linspace(0.,1.,13)[1:]:
        rotation=(Rotation.from_rotvec(np.deg2rad(view_yaw)*(1-u)*support_normal).as_matrix()@base_final
                  if restore_yaw else final)
        commands.append((pivot*(1-u)+above*u,rotation,'transfer'))
    if restore_yaw:final=base_final
    for u in np.linspace(0.,1.,25)[1:]:commands.append((above*(1-u)+target*u,final,'lower'))
    states=[];targets=[];records=[];failure=None;q=d.qpos[qa].copy()
    for index,(position,turn,phase) in enumerate(commands):
        if phase=='lower' and lowering:
            fraction=float(np.clip((above-position)@support_normal/height,0.,1.))
            foot_error=crouch(fraction*lowering)
            if foot_error>1e-4:failure=dict(index=index,phase=phase,kind='fixed_sole_crouch',scaled_error=foot_error);break
        goal_position=position+turn@(wrist[:3,3]-center);goal_rotation=turn@wrist[:3,:3];anchor=q.copy()
        def residual(values):
            d.qpos[qa]=values;mujoco.mj_kinematics(model,d);actual=d.site('right_wrist_reference')
            clearance=[min(0.,mujoco.mj_geomDistance(model,d,a,b,.01,points)-.0008)/.001 for a,b in pairs]
            return np.r_[(actual.xpos-goal_position)/.01,Rotation.from_matrix(goal_rotation@actual.xmat.reshape(3,3).T).as_rotvec()/.1,clearance,.0001*(values-anchor)]
        fit=least_squares(residual,np.clip(q,lo,hi),bounds=(lo,hi),max_nfev=160,ftol=1e-9,xtol=1e-9,gtol=1e-9)
        errors=residual(fit.x);pe=float(np.linalg.norm(errors[:3])*.01);re=float(np.linalg.norm(errors[3:6])*.1)
        if pe>.0002 or re>.005:failure=dict(index=index,phase=phase,kind='reach',position_error_m=pe,rotation_error_rad=re);break
        q=fit.x.copy();cd.qpos[:]=d.qpos;mujoco.mj_fwdPosition(collision,cd);bad=[]
        for contact in cd.contact:
            bound=.001 if declared_sole_support(collision,contact,support) else .00002
            if contact.dist < -bound:bad.append(dict(parts=[collision.geom(int(g)).name for g in contact.geom],penetration_m=-float(contact.dist)))
        if bad:failure=dict(index=index,phase=phase,kind='public_model_contact',contacts=bad[:12]);break
        target_frame=np.eye(4);target_frame[:3,:3]=goal_rotation;target_frame[:3,3]=goal_position
        states.append(d.qpos.copy());targets.append(target_frame);records.append(dict(index=index,phase=phase,position_error_m=pe,rotation_error_rad=re))
    return dict(passed_robot_path=failure is None and len(states)==81,failure=failure,
        own_path=np.asarray(states),wrist_targets=np.asarray(targets),records=records,visual_lift_gate=accepted,
        flip_axis_work=axis.tolist(),observed_face_center_m=center.tolist(),
        turn_direction_about_outward_tool_axis=direction,
        post_flip_view_yaw_degrees=view_yaw,
        restore_view_yaw_before_lowering=restore_yaw,
        flip_axis_source='public_tool_CAD_frame_and_own_wrist_orientation',
        final_face_normal_work=(final@face_normal).tolist(),
        prepared_support_is_pose_prior=True,tool_specimen_contact_checked=False,
        actual_loaded_retention_checked=False,release_checked=False,live_execution=False)
