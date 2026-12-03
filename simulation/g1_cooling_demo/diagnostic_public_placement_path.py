"""Screen short own-wrist paths against the declared robot and fixed lab map."""
import copy

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from carry_tool_actor import declared_sole_support,validate_support_prior
from observed_rim_flip_planning import frame


def plan(model,own,prior,goal,steps=21):
    if any(model.body(i).name in {'tweezer','optical_witness_white','vacuum_pen'} for i in range(model.nbody)):
        raise ValueError('Placement planning requires the public robot and static map')
    goal=np.asarray(goal,dtype=float)
    if goal.shape!=(4,4) or not np.isfinite(goal).all():raise ValueError('A finite wrist frame is required')
    d=mujoco.MjData(model);d.qpos[:]=own.qpos;mujoco.mj_forward(model,d)
    start=frame(d.site('right_wrist_reference'));delta=Rotation.from_matrix(goal[:3,:3]@start[:3,:3].T).as_rotvec()
    if np.linalg.norm(goal[:3,3]-start[:3,3])>.16 or np.linalg.norm(delta)>.06:
        raise ValueError('Placement adjustment exceeds the local screened workspace')
    names=['waist_'+n+'_joint' for n in ['yaw','roll','pitch']]+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=np.array([model.joint(n).id for n in names]);qa=model.jnt_qposadr[joints]
    low=model.jnt_range[joints,0]+.005;high=model.jnt_range[joints,1]-.005
    pairs=[(model.geom(a).id,model.geom(b).id) for a,b in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0'),
        ('right_shoulder_yaw_link_collision_0','torso_link_collision_0')]]
    collision=copy.copy(model);collision.opt.disableflags &= ~int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    cd=mujoco.MjData(collision);support=validate_support_prior(collision,prior['carry_support_contacts'])
    points=np.zeros(6);states=[];wrists=[];maximum_position=maximum_angle=0.
    for fraction in np.linspace(0.,1.,steps):
        target=start.copy();target[:3,3]=start[:3,3]+fraction*(goal[:3,3]-start[:3,3])
        target[:3,:3]=Rotation.from_rotvec(fraction*delta).as_matrix()@start[:3,:3]
        anchor=d.qpos[qa].copy()
        def residual(q):
            d.qpos[qa]=q;mujoco.mj_kinematics(model,d);wrist=d.site('right_wrist_reference')
            gaps=[min(0.,mujoco.mj_geomDistance(model,d,a,b,.01,points)-.0008)/.001 for a,b in pairs]
            return np.r_[(wrist.xpos-target[:3,3])/.01,
                Rotation.from_matrix(target[:3,:3]@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
                gaps,.0001*(q-anchor)]
        fit=least_squares(residual,np.clip(anchor,low,high),bounds=(low,high),
            max_nfev=160,ftol=1e-9,xtol=1e-9,gtol=1e-9)
        errors=residual(fit.x);pe=float(np.linalg.norm(errors[:3])*.01);re=float(np.linalg.norm(errors[3:6])*.1)
        maximum_position=max(maximum_position,pe);maximum_angle=max(maximum_angle,re)
        if pe>.0002 or re>.005:raise RuntimeError('Public reach: '+str(dict(fraction=float(fraction),position_error_m=pe,angle_error_rad=re,joint_values=fit.x.tolist())))
        cd.qpos[:]=d.qpos;mujoco.mj_fwdPosition(collision,cd)
        for contact in cd.contact:
            bound=.001 if declared_sole_support(collision,contact,support) else .00002
            if contact.dist < -bound:
                raise RuntimeError('Placement path intersects public geometry: '+str([collision.geom(int(g)).name for g in contact.geom]))
        states.append(d.qpos.copy());wrists.append(target)
    return np.asarray(states),np.asarray(wrists),dict(states_checked=len(states),
        maximum_position_error_m=maximum_position,maximum_angle_error_rad=maximum_angle,
        robot_only=True,tool_and_specimen_geometry_qualified=False,physical_execution_qualified=False)
