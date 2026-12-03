"""Move a retained grasp along a public arm path using robot sensors only."""
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from balance import Balance
from device_contact_scope import sha
from rolling_foot_odometry import RollingFootOdometry
from robot_separation import RobotSeparation


class HeldArmApproach:
    def __init__(self, model, initial_qpos, initial_qvel, initial_torque, plan,
                 candidate, tool_mass, tool_com, motion_seconds=12., *, authored_path=None, position_integral_gain=0., visual_map_feedback=False, heading_integral_gain=0.):
        if authored_path is None:
            plan=Path(plan);review=json.loads((plan/'review.json').read_text())
            assert review['passing_paths'] and review['paths_sha256']==sha(plan/'paths.npz')
            with np.load(plan/'paths.npz') as z:self.path=z[candidate].copy()
            self.whole_body_path=bool(review.get('whole_body_path',False))
        else:
            if plan is not None:raise ValueError('Specify either a recorded plan or a runtime path')
            self.path=np.array(authored_path,dtype=float,copy=True)
            if not np.isfinite(self.path).all():raise ValueError('Nonfinite runtime arm path')
            self.whole_body_path=False
        if not 6.<=motion_seconds<=30. or self.path.shape!=(61,model.nq):raise ValueError('Invalid inspection path')
        self.m=model;self.d=mujoco.MjData(model);self.planning=mujoco.MjData(model)
        self.d.qpos[:]=initial_qpos;self.d.qvel[:]=initial_qvel;mujoco.mj_forward(model,self.d)
        if np.max(abs(self.path[0]-initial_qpos))>.005:raise ValueError('Arm path does not start at the observed own state')
        self.estimate=RollingFootOdometry(model,self.d,initial_qpos[:2])
        self.balance=Balance(model,self.d);self.balance.solver_backend='clarabel';self.balance.rotate_foot_constraints=True
        self.balance.pelvis_rotation=self.d.body('pelvis').xmat.reshape(3,3).copy()
        self.balance.joint_limit_indices=[i for i,j in enumerate(model.actuator_trnid[:,0]) if '_hand_' not in model.joint(j).name]
        self.balance.joint_limit_margin_rad=.005;self.balance.joint_limit_frequency_rad_s=12.
        self.separation=RobotSeparation(model,[('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
            ('right_shoulder_roll_link_collision_0','torso_link_collision_0'),
            ('left_shoulder_roll_link_collision_0','torso_link_collision_0')],margin=.0008,activation=.004,frequency=20.)
        joints=model.actuator_trnid[:,0];self.qa=model.jnt_qposadr[joints];self.va=model.jnt_dofadr[joints]
        self.hand=np.array([i for i,j in enumerate(joints) if '_hand_' in model.joint(j).name])
        self.selector=np.eye(model.nv)[:,self.va[self.hand]];self.hand_target=self.d.qpos[self.qa[self.hand]].copy()
        _,damping=self.gains()
        self.hand_residual=np.asarray(initial_torque)[self.hand]-(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+damping@self.d.qvel[self.va[self.hand]]
        self.mass=float(tool_mass);self.tool_com=np.asarray(tool_com).copy();self.motion_seconds=float(motion_seconds)
        self.duration=motion_seconds+4.;self.next_control=0.;self.last_time=None;self.body=np.array(initial_torque,copy=True)
        self.tracking=[];self.finished=False
        self.left_position=self.d.site('left_wrist_reference').xpos.copy()
        self.left_rotation=self.d.site('left_wrist_reference').xmat.reshape(3,3).copy()
        self.goal_position=None;self.goal_rotation=None
        self.rotation_integral=np.zeros(3)
        if not 0.<=position_integral_gain<=2.:raise ValueError('Position integral gain must lie in [0, 2] per second')
        self.position_integral_gain=float(position_integral_gain)
        self.position_integral=np.zeros(3)
        if not 0.<=heading_integral_gain<=1.:raise ValueError('Heading integral gain must lie in [0, 1] per second')
        self.heading_integral_gain=float(heading_integral_gain);self.heading_integral=0.
        self.initial_pelvis_rotation=self.balance.pelvis_rotation.copy()
        self.map_localizer=None;self.map_events=[]
        if visual_map_feedback:
            from map_localization import MapLocalization
            self.map_localizer=MapLocalization(model,self.d,width=640,height=480,pixel_center=.5,translation_axes=(0,1))
        self.initial_com_target=self.balance.com_target.copy()
        self.planning.qpos[:]=self.path[0];mujoco.mj_forward(model,self.planning)
        self.initial_planned_com=self.planning.subtree_com[model.body('pelvis').id].copy()

    def gains(self):
        mass=np.empty((self.m.nv,self.m.nv));mujoco.mj_fullM(self.m,self.d,mass)
        values,axes=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        if min(values)<=0.:raise RuntimeError('Nonpositive hand inertia')
        kp=np.minimum(3.,.25*values/.001**2);kd=np.minimum(2*np.sqrt(kp*values),.4*values/.001)
        return (axes*kp)@axes.T,(axes*kd)@axes.T

    def wrist_target(self, time_s, position, rotation):
        """Default screened path; manipulation actors may supply a sensor goal."""
        return position, rotation

    def torque(self, packet):
        t=float(packet['time_s'])
        if self.last_time is not None and abs(t-self.last_time-.001)>1e-8:raise ValueError('Expected consecutive 1 ms sensor packets')
        self.last_time=t;self.estimate.update(packet);mujoco.mj_forward(self.m,self.d)
        if packet['depth'] is not None:
            if self.map_localizer is None:raise ValueError('Unexpected depth input without a map-feedback request')
            before=self.d.qpos[:3].copy()
            registration=self.map_localizer.register(packet['depth'],iterations=12,max_depth_difference_m=.12,huber_scale_m=.008)
            self.map_events.append(dict(time_s=t,initial_estimated_position_m=before.tolist(),registration=registration))
            if not registration['accepted']:raise RuntimeError('Native head depth did not resolve the arm work-station map')
            self.estimate.position[:]=self.d.qpos[:3];self.estimate.previous=self.estimate.position.copy()
            mujoco.mj_forward(self.m,self.d)
        if t>=self.next_control-1e-8:
            heading_error=Rotation.from_matrix(self.initial_pelvis_rotation@self.d.body('pelvis').xmat.reshape(3,3).T).as_rotvec()[2]
            self.heading_integral=float(np.clip(self.heading_integral+self.heading_integral_gain*.01*heading_error,-.03,.03))
            self.balance.pelvis_rotation=Rotation.from_rotvec([0.,0.,self.heading_integral]).as_matrix()@self.initial_pelvis_rotation
            fraction=float(np.clip((t-2.)/self.motion_seconds,0.,1.));fraction=fraction**3*(10.+fraction*(-15.+6.*fraction))
            index=fraction*(len(self.path)-1);i=min(int(index),len(self.path)-2)
            self.planning.qpos[:]=self.path[i]+(index-i)*(self.path[i+1]-self.path[i])
            if self.whole_body_path:
                mujoco.mj_forward(self.m,self.planning)
                self.balance.com_target=self.initial_com_target+self.planning.subtree_com[self.m.body('pelvis').id]-self.initial_planned_com
            else:mujoco.mj_kinematics(self.m,self.planning)
            target=self.planning.site('right_wrist_reference');position=target.xpos.copy();rotation=target.xmat.reshape(3,3).copy()
            position,rotation=self.wrist_target(t,position,rotation)
            wrist=self.d.site('right_wrist_reference')
            error=Rotation.from_matrix(rotation@wrist.xmat.reshape(3,3).T).as_rotvec()
            self.position_integral+=self.position_integral_gain*.01*(position-wrist.xpos)
            self.position_integral*=min(1.,.002/max(np.linalg.norm(self.position_integral),1e-12))
            self.rotation_integral+=2.*.01*error
            self.rotation_integral*=min(1.,.06/max(np.linalg.norm(self.rotation_integral),1e-12))
            left_position=self.planning.site('left_wrist_reference').xpos.copy() if self.whole_body_path else self.left_position
            left_rotation=self.planning.site('left_wrist_reference').xmat.reshape(3,3).copy() if self.whole_body_path else self.left_rotation
            self.balance.palm_rotations=dict(right=Rotation.from_rotvec(self.rotation_integral).as_matrix()@rotation,left=left_rotation)
            self.balance.self_separation_constraints=self.separation.constraints(self.d,t)
            load=dict(body='right_wrist_yaw_link',point=wrist.xpos+wrist.xmat.reshape(3,3)@self.tool_com,force=np.array([0.,0.,self.mass*9.81]))
            self.body=self.balance.torque(targets=dict(right=position+self.position_integral,left=left_position),
                posture=self.planning.qpos[self.qa],dt=.01,surface_forces=[load])
            self.tracking.append([t,float(np.linalg.norm(position-wrist.xpos)),float(np.linalg.norm(Rotation.from_matrix(rotation@wrist.xmat.reshape(3,3).T).as_rotvec()))])
            self.goal_position=position;self.goal_rotation=rotation;self.next_control=t+.01
        command=self.body.copy();stiffness,damping=self.gains()
        command[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.hand_residual+\
            stiffness@(self.hand_target-self.d.qpos[self.qa[self.hand]])-damping@self.d.qvel[self.va[self.hand]]
        self.finished=t>=self.duration-1e-8
        return np.clip(command,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])

    def close(self):
        if self.map_localizer is not None:self.map_localizer.close()
