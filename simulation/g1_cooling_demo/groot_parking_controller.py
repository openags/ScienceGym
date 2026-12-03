"""Motor-only stationary support after a sensor-based coarse walking arrival.

The controller consumes the route's encoder/IMU estimate. Two nearly level feet
are an explicit support hypothesis, never a native contact oracle. A smooth
torque blend joins walking to standing; physical acceptance remains external.
"""
import mujoco
import numpy as np

from balance import Balance


class StationarySupport:
    def __init__(self,model):
        self.m=model;self.d=mujoco.MjData(model)
        self.balance=None;self.weight=0.;self.torque_command=None
        self.last_qp=None;self.events=[];self.guard_since=None
        self.hand=np.array([i for i,j in enumerate(model.actuator_trnid[:,0]) if '_hand_' in model.joint(int(j)).name])
        self.spheres=[[model.geom(f'{side}_ankle_roll_link_collision_{i}').id for i in range(4)] for side in ['left','right']]

    def torque(self,estimated,walking_torque,time,requested,target_yaw=None):
        m,d=self.m,self.d;d.qpos[:]=estimated.qpos;d.qvel[:]=estimated.qvel
        mujoco.mj_forward(m,d)
        if self.balance is None and requested:
            heights=[min(d.geom_xpos[g,2]-m.geom_size[g,0] for g in side) for side in self.spheres]
            level=min(float(d.site(side+'_sole').xmat[8]) for side in ['left','right'])
            admissible=abs(heights[0]-heights[1])<.001 and level>np.cos(np.deg2rad(3.))
            if admissible:
                if self.guard_since is None:self.guard_since=time
            else:self.guard_since=None
            if self.guard_since is not None and time-self.guard_since>=.05:
                self.balance=Balance(m,d);self.balance.solver_backend='clarabel';self.balance.rotate_foot_constraints=True
                self.balance.com_target=d.subtree_com[m.body('pelvis').id].copy()
                self.balance.pelvis_rotation=d.body('pelvis').xmat.reshape(3,3).copy()
                if target_yaw is not None:
                    from quasistatic_turning import yaw_rotation
                    forward=self.balance.pelvis_rotation[:,0]
                    current_yaw=float(np.arctan2(forward[1],forward[0]))
                    self.balance.pelvis_rotation=yaw_rotation(float(target_yaw)-current_yaw)@self.balance.pelvis_rotation
                self.balance.palm_rotations={s:d.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
                self.targets={s:d.site(s+'_wrist_reference').xpos.copy() for s in ['left','right']}
                self.posture=self.balance.posture.copy();self.torque_command=walking_torque.copy();self.last_qp=None
                self.events.append(dict(time_s=time,event='stationary_support_begin',estimated_sole_height_difference_m=abs(heights[0]-heights[1])))
                if target_yaw is not None:self.events[-1]['commanded_pelvis_yaw_rad']=float(target_yaw)
        elif not requested:self.guard_since=None
        if self.balance is None:return walking_torque
        self.weight=float(np.clip(self.weight+(.001/.5 if requested else -.001/.5),0.,1.))
        if self.last_qp is None or time-self.last_qp>=.01-1e-9:
            self.torque_command=self.balance.torque(targets=self.targets,posture=self.posture,dt=.01)
            self.last_qp=time
        result=(1.-self.weight)*walking_torque+self.weight*self.torque_command
        # Retain the already running hand regulator and its holding preload.
        result[self.hand]=walking_torque[self.hand]
        if self.weight==0. and not requested:
            self.balance=None;self.events.append(dict(time_s=time,event='stationary_support_end'))
        return result
