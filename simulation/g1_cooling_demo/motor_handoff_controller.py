"""Follow a screened empty-hand transition using only own-robot feedback."""
import mujoco
import numpy as np
from balance import Balance


class MotorHandoffController:
    def __init__(self,model,initial_qpos,robot_path,maximum_joint_speed=.25):
        self.m=model;self.d=mujoco.MjData(model);self.reference=mujoco.MjData(model)
        self.path=np.asarray(robot_path)
        if self.path.ndim!=2 or self.path.shape[1]!=model.nq or len(self.path)<2:
            raise ValueError('Expected a screened own-robot path')
        self.d.qpos[:]=initial_qpos;mujoco.mj_forward(model,self.d)
        joints=model.actuator_trnid[:,0];self.qa=model.jnt_qposadr[joints];self.va=model.jnt_dofadr[joints]
        self.hands=np.array([i for i,j in enumerate(joints) if '_hand_' in model.joint(j).name])
        self.selector=np.eye(model.nv)[:,self.va[self.hands]]
        if np.max(abs(self.path[0,self.qa]-self.d.qpos[self.qa]))>.02:
            raise ValueError('Actual own-joint handoff state does not match the screened path')
        increments=np.maximum(.02,np.max(abs(np.diff(self.path[:,self.qa],axis=0)),axis=1)/maximum_joint_speed)
        self.knots=np.r_[0.,np.cumsum(increments)];self.motion_duration=1.5*self.knots[-1]
        self.duration=float(self.motion_duration+2.)
        self.balance=Balance(model,self.d);self.balance.rotate_foot_constraints=True;self.balance.solver_backend='clarabel'
        self.balance.pelvis_rotation=self.d.body('pelvis').xmat.reshape(3,3).copy()
        self.body_torque=np.zeros(model.nu);self.tick=0;self.last_time=None

    def torque(self,qpos,qvel,time_s):
        if self.last_time is not None and abs(time_s-self.last_time-.001)>1e-8:
            raise ValueError('Handoff requires consecutive 1 ms own-state packets')
        self.last_time=time_s;m,d=self.m,self.d
        d.qpos[:]=qpos;d.qvel[:]=qvel;mujoco.mj_forward(m,d)
        fraction=float(np.clip(time_s/self.motion_duration,0.,1.))
        clock=self.knots[-1]*fraction*fraction*(3.-2.*fraction)
        rate=self.knots[-1]*6.*fraction*(1.-fraction)/self.motion_duration
        k=min(int(np.searchsorted(self.knots,clock,side='right')-1),len(self.knots)-2)
        u=(clock-self.knots[k])/(self.knots[k+1]-self.knots[k])
        q=self.path[k]+u*(self.path[k+1]-self.path[k])
        self.reference.qpos[:]=q;mujoco.mj_kinematics(m,self.reference);mujoco.mj_comPos(m,self.reference)
        posture=q[self.qa]
        if self.tick%10==0:
            self.balance.com_target=self.reference.subtree_com[m.body('pelvis').id].copy()
            targets={};rotations={};velocities={};angular={}
            qspeed=rate*(self.path[k+1,self.qa]-self.path[k,self.qa])/(self.knots[k+1]-self.knots[k])
            for side in ['left','right']:
                site=self.reference.site(side+'_wrist_reference');targets[side]=site.xpos.copy()
                rotations[side]=site.xmat.reshape(3,3).copy()
                jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv));mujoco.mj_jacSite(m,self.reference,jp,jr,site.id)
                velocities[side]=jp[:,self.va]@qspeed;angular[side]=jr[:,self.va]@qspeed
            self.balance.palm_rotations=rotations
            self.body_torque=self.balance.torque(targets=targets,posture=posture,dt=.01,
                target_velocities=velocities,palm_angular_velocities=angular)
        mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
        modes,U=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        if min(modes)<=0:raise ValueError('Nonpositive own-hand inertia')
        kp=np.minimum(3.,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
        torque=self.body_torque.copy()
        torque[self.hands]=(d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+U@(
            kp*(U.T@(posture[self.hands]-d.qpos[self.qa[self.hands]]))-kd*(U.T@d.qvel[self.va[self.hands]]))
        self.tick+=1
        return np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
