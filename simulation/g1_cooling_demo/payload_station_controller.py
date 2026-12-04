"""Encoder/IMU station walking with a carried wrist and native hand motor control.

The starting map position, held-tool mass, and initial holding torques are
declared priors. No live object pose, contact, or success signal enters control.
The geometric grasp is never implemented as a physical attachment.
"""
import mujoco
import numpy as np

from quasistatic_station_route import QuasistaticStationRoute
from quasistatic_turning import yaw_rotation
from robot_separation import RobotSeparation


class PayloadStationRoute(QuasistaticStationRoute):
    def __init__(self, model, data, route, tool_mass, tool_com_in_wrist, carrying_posture=False, carrying_com_height_change=.015, carrying_wrist_height=.30, protect_retained_wrist=False):
        super().__init__(model,data,data.qpos[:2],route)
        self.initial_root=data.qpos[:3].copy()
        forward=data.body('pelvis').xmat.reshape(3,3)[:,0]
        self.initial_yaw=float(np.arctan2(forward[1],forward[0]))
        wrist=data.site('right_wrist_reference')
        self.wrist_offset=wrist.xpos-self.initial_root
        self.wrist_rotation=wrist.xmat.reshape(3,3).copy()
        self.posture=data.qpos[model.jnt_qposadr[model.actuator_trnid[:,0]]].copy()
        self.carrying_posture=bool(carrying_posture)
        if not -.08<=carrying_com_height_change<=.02:raise ValueError('Carrying COM target change is outside the declared range')
        self.carrying_com_height_change=float(carrying_com_height_change)
        self.initial_posture=self.posture.copy()
        if not .25<=carrying_wrist_height<=.40:raise ValueError('Carrying wrist height is outside the declared range')
        self.carrying_offset=yaw_rotation(self.initial_yaw)@np.array([.28,-.22,carrying_wrist_height])
        self.waist_indices=[i for i,j in enumerate(model.actuator_trnid[:,0]) if model.joint(j).name.startswith('waist_')]
        self.mass=float(tool_mass);self.tool_com=np.array(tool_com_in_wrist,copy=True)
        self.previous_target=None;self.previous_rotation=None;self.previous_time=None
        self.separation=RobotSeparation(model,[(side+'_shoulder_roll_link_collision_0',
            'torso_link_collision_0') for side in ['left','right']])
        self.wrist_separation=(RobotSeparation(model,[('right_wrist_roll_link_collision_0','dex3_right_geom_1')],
            margin=.0008,activation=.004,frequency=20.) if protect_retained_wrist else None)
        for i,j in enumerate(model.actuator_trnid[:,0]):
            name=model.joint(j).name
            if '_hand_' not in name:self.walking_posture_weights[i]=.1
            if name.startswith('left_') and any(n in name for n in ['shoulder','elbow','wrist']):
                self.walking_posture_weights[i]=1.
            if self.carrying_posture and name.startswith('waist_'):self.walking_posture_weights[i]=1.

    def begin_step(self,t):
        if self.carrying_posture and self.phase=='settle' and t<8.:
            return
        super().begin_step(t)
        if self.phase=='shift':
            feet=np.asarray(self.balance.foot_positions)
            direction=feet[self.swing,:2]-feet[1-self.swing,:2]
            self.shift_to[:2]+=.01*direction/np.linalg.norm(direction)

    def control_tasks(self,t):
        # Follow the commanded torso heading during alternating foot turns.
        # The measured base translation comes solely from the stance estimate.
        desired=self.balance.pelvis_rotation
        rotation=desired@yaw_rotation(-self.initial_yaw)
        fraction=self.blend(t/6.) if self.carrying_posture else 0.
        offset=(1.-fraction)*self.wrist_offset+fraction*self.carrying_offset
        target=self.d.qpos[:3]+rotation@offset
        if self.carrying_posture:
            self.posture[self.waist_indices]=(1.-fraction)*self.initial_posture[self.waist_indices]
            # The source preheld state is already crouched. Reposition the
            # loaded hand beside the torso before requesting lateral steps.
            self.balance.com_target[2]=self.initial_com_height+self.carrying_com_height_change*fraction
        wrist_rotation=rotation@self.wrist_rotation
        self.balance.palm_rotations={'right':wrist_rotation}
        self.balance.joint_limit_indices=[i for i,j in enumerate(self.m.actuator_trnid[:,0])
                                          if '_hand_' not in self.m.joint(j).name]
        self.balance.joint_limit_margin_rad=.03 if self.carrying_posture else .01
        self.balance.joint_limit_frequency_rad_s=20. if self.carrying_posture else 12.
        self.balance.self_separation_constraints=self.separation.constraints(self.d,t)
        if self.wrist_separation is not None:
            self.balance.self_separation_constraints+=self.wrist_separation.constraints(self.d,t)
        motion={}
        if self.previous_time is not None:
            from scipy.spatial.transform import Rotation
            dt=t-self.previous_time
            motion=dict(target_velocities={'right':(target-self.previous_target)/dt},
                palm_angular_velocities={'right':Rotation.from_matrix(wrist_rotation@self.previous_rotation.T).as_rotvec()/dt})
        self.previous_target=target.copy();self.previous_rotation=wrist_rotation.copy();self.previous_time=t
        wrist=self.d.site('right_wrist_reference')
        loads=[dict(body='right_wrist_yaw_link',
            point=wrist.xpos+wrist.xmat.reshape(3,3)@self.tool_com,
            force=np.array([0.,0.,self.mass*9.81]))]
        return dict(targets={'right':target},posture=self.posture,surface_forces=loads,**motion)


class PayloadStationController:
    def __init__(self,model,initial_qpos,initial_qvel,initial_torque,route,tool_mass,tool_com_in_wrist,carrying_posture=False,carrying_com_height_change=.015,carrying_wrist_height=.30,protect_retained_wrist=False):
        self.m=model;self.d=mujoco.MjData(model)
        self.d.qpos[:]=initial_qpos;self.d.qvel[:]=initial_qvel;mujoco.mj_forward(model,self.d)
        self.walker=PayloadStationRoute(model,self.d,route,tool_mass,tool_com_in_wrist,carrying_posture,carrying_com_height_change,carrying_wrist_height,protect_retained_wrist)
        joints=model.actuator_trnid[:,0];self.qa=model.jnt_qposadr[joints];self.va=model.jnt_dofadr[joints]
        self.hand=np.array([i for i,j in enumerate(joints) if '_hand_' in model.joint(j).name])
        self.selector=np.eye(model.nv)[:,self.va[self.hand]]
        self.target=self.d.qpos[self.qa[self.hand]].copy()
        k,b=self.gains()
        gravity=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]
        self.residual=np.array(initial_torque)[self.hand]-gravity+b@self.d.qvel[self.va[self.hand]]
        self.initial_torque=np.array(initial_torque,copy=True)
        self.last_time=None

    def gains(self):
        mass=np.empty((self.m.nv,self.m.nv));mujoco.mj_fullM(self.m,self.d,mass)
        effective=np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector))
        values,axes=np.linalg.eigh(effective)
        if min(values)<=0.:raise RuntimeError('Nonpositive hand inertia')
        kp=np.minimum(3.,.25*values/.001**2);kd=np.minimum(2*np.sqrt(kp*values),.4*values/.001)
        return (axes*kp)@axes.T,(axes*kd)@axes.T

    def torque(self,packet):
        t=float(packet['time_s'])
        if self.last_time is not None and abs(t-self.last_time-.001)>1e-8:
            raise ValueError('Payload walking requires consecutive native 1 ms packets')
        self.last_time=t
        u,_=self.walker.torque(packet);u=u.copy();k,b=self.gains()
        u[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.residual+\
            k@(self.target-self.d.qpos[self.qa[self.hand]])-b@self.d.qvel[self.va[self.hand]]
        return np.clip(u,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])
