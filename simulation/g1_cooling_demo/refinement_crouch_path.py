"""Adjust a public lower-body plan while keeping both declared sole frames.

This only supplies a candidate robot posture. All subsequent wrist planning
still checks original joint margins and static laboratory contacts.
"""
import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from observed_rim_flip_planning import frame


def retarget(model,qpos,extra_lowering_m):
    if not 0.<=extra_lowering_m<=.025:
        raise ValueError('Local visual refinement allows at most 25 mm additional crouch')
    if extra_lowering_m==0.:return np.array(qpos,copy=True)
    d=mujoco.MjData(model);d.qpos[:]=qpos;mujoco.mj_kinematics(model,d)
    soles={s:frame(d.site(s+'_sole')) for s in ['left','right']}
    d.qpos[2]-=extra_lowering_m
    for side in ['left','right']:
        ids=np.array([model.joint(side+'_'+n+'_joint').id for n in
            ['hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll']])
        qa=model.jnt_qposadr[ids];low=model.jnt_range[ids,0]+.005;high=model.jnt_range[ids,1]-.005
        target=soles[side]
        def residual(q):
            d.qpos[qa]=q;mujoco.mj_kinematics(model,d);actual=frame(d.site(side+'_sole'))
            return np.r_[(actual[:3,3]-target[:3,3])/.01,
                Rotation.from_matrix(target[:3,:3]@actual[:3,:3].T).as_rotvec()/.1]
        fitted=least_squares(residual,np.clip(d.qpos[qa],low,high),bounds=(low,high),
            max_nfev=150,ftol=1e-11,xtol=1e-11,gtol=1e-11)
        if np.linalg.norm(residual(fitted.x))>1e-4:
            raise RuntimeError('Refined crouch cannot preserve the original sole frames')
    return d.qpos.copy()
