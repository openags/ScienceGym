"""Encoder/IMU odometry using the source feet's possible floor contact points.

Integrate the velocity of the lowest source foot spheres, rather than pinning a
sole-center site while the foot rocks. This assumes a level floor and no slip;
it does not read native contact states, forces or root translation.
"""
import mujoco
import numpy as np

from odometry import LegOdometry


class RollingFootOdometry(LegOdometry):
    def __init__(self,model,data,initial_xy):
        super().__init__(model,data,initial_xy)
        self.spheres=np.array([model.geom(f'{s}_ankle_roll_link_collision_{i}').id
            for s in ['left','right'] for i in range(4)])
        if not np.all(model.geom_type[self.spheres]==mujoco.mjtGeom.mjGEOM_SPHERE):
            raise ValueError('Estimator is bound to the eight source foot spheres')
        self.position=np.r_[self.initial_xy,0.]
        self.jp=np.zeros((3,model.nv));self.jr=np.zeros_like(self.jp)

    def update(self,obs):
        if set(obs)!={'time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro','depth'}:
            raise ValueError('Non-sensor field in actor input')
        m,d=self.m,self.d;t=float(obs['time_s'])
        dt=0. if self.previous_time is None else t-self.previous_time
        if self.previous_time is not None and not 0.<dt<=.01:
            raise ValueError('Odometry requires consecutive proprioceptive observations')
        d.qpos[self.qa]=obs['joint_position'];d.qvel[self.va]=obs['joint_velocity']
        d.qpos[3:7]=obs['imu_quaternion'];d.qvel[3:6]=obs['imu_gyro']
        d.qpos[:3]=0.;d.qvel[:3]=0.
        mujoco.mj_kinematics(m,d);mujoco.mj_comPos(m,d)
        points=d.geom_xpos[self.spheres].copy();points[:,2]-=m.geom_size[self.spheres,0]
        height=points[:,2];minimum=float(height.min())
        weights=np.exp(-(height-minimum)/.0004);weights[height-minimum>.001]=0.;weights/=weights.sum()
        velocity=np.zeros(3)
        for i in np.flatnonzero(weights):
            body=int(m.geom_bodyid[self.spheres[i]])
            mujoco.mj_jac(m,d,self.jp,self.jr,points[i],body)
            velocity-=weights[i]*(self.jp@d.qvel)
        self.position[:2]+=velocity[:2]*dt;self.position[2]=-minimum
        d.qpos[:3]=self.position;d.qvel[:3]=velocity
        self.previous=self.position.copy();self.previous_time=t
        mujoco.mj_kinematics(m,d)
        return self.position.copy()
