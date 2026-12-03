"""Live own-state controller for the reviewed two-finger opening trajectory.

Inputs contain only the robot's proprioceptive state and authored motion.
Device contacts and device poses never enter this controller.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from balance import Balance
from dex3_ftir_hand import Dex3TwoFingerLiftingHand
from ftir_hand import ArmIK


def smooth(x):
    u=np.clip(x,0.,1.);return u*u*(3-2*u)


class CoverOpeningController:
    def __init__(self,model,initial_qpos,screen_robot_q,screen,contract):
        self.m=model;self.d=mujoco.MjData(model);self.d.qpos[:]=initial_qpos;mujoco.mj_forward(model,self.d)
        self.screen=screen;self.contract=contract;self.path=screen_robot_q
        assert screen['two_finger'] and screen['follow_cover_frame'] and screen['bar_axis_sign']==-1
        assert all(contract[k] for k in ['compensate_finger_flexion','compensate_wrist_rotation','follow_ik_posture','trajectory_feedforward'])
        assert not contract['index_load_control'] and not contract['wrist_integral']['enabled']
        self.hand=Dex3TwoFingerLiftingHand(model,screen['pointing_posture']);ik=ArmIK(model)
        self.center=np.array(screen['closed_handle_work_m']);self.pivot=np.array(screen['actual_compiled_hinge_pivot_work_m']);self.axis=np.array([0.,-1.,0.])
        self.names=[model.joint(int(j)).name for j in model.actuator_trnid[:,0]]
        self.qa=model.jnt_qposadr[model.actuator_trnid[:,0]];self.va=model.jnt_dofadr[model.actuator_trnid[:,0]]
        self.arm=np.array([self.names.index(model.joint(int(j)).name) for j in ik.joints])
        self.hands=np.array([i for i,n in enumerate(self.names) if '_hand_' in n]);self.selector=np.eye(model.nv)[:,self.va[self.hands]]
        self.balance=Balance(model,self.d);self.balance.rotate_foot_constraints=True;self.balance.solver_backend='clarabel'
        self.balance.com_target=self.d.subtree_com[model.body('pelvis').id].copy()
        self.balance.pelvis_rotation=self.d.body('pelvis').xmat.reshape(3,3).copy()
        self.balance.palm_rotations={s:self.d.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
        self.left=self.d.site('left_wrist_reference').xpos.copy();self.posture=self.balance.posture.copy()
        self.initial_arm=self.posture[self.arm].copy();self.path_arm=screen_robot_q[:,self.qa[self.arm]]
        self.body_torque=np.zeros(model.nu);self.tick=0

    def command(self,t):
        c=self.contract;s=self.screen
        angle=-np.pi/3*smooth((t-5.)/c['opening_duration_s']);withdraw=6.+c['opening_duration_s']
        clearance=.02*(1-smooth((t-1.)/3.))-.001*smooth(t-4.)+.021*smooth((t-withdraw)/2.)
        force=c['push_force_n']*smooth(t-4.)*(1-smooth((t-withdraw)/2.))
        turn=Rotation.from_rotvec(self.axis*angle);bar=self.pivot+turn.apply(self.center-self.pivot)
        normal=turn.apply([0.,0.,-1.]);tilt=np.deg2rad(s.get('radial_approach_degrees',0.))
        normal=np.cos(tilt)*normal+np.sin(tilt)*np.cross(normal,self.axis)
        point=bar+normal*(s['source_radius_m']+clearance)+np.cross(normal,self.axis)*s.get('front_offset_m',0.)
        pos,rot,local=self.hand.at_surface(point,normal,-self.axis,
            lean_rad=c['candidate']['lean_rad'],roll_rad=c['candidate']['roll_rad'])
        return pos,rot,local,normal,force

    def torque(self,q,v,t):
        m,d=self.m,self.d;d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d)
        pos,rot,local,normal,force=self.command(t)
        surface=self.hand.observed_contact_point(d,local);points=self.hand.observed_contact_points(d,local)
        mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
        wrist=d.site('right_wrist_reference');observed_local=wrist.xmat.reshape(3,3).T@(surface-wrist.xpos)
        correction=rot@np.mean(local,axis=0)-wrist.xmat.reshape(3,3)@observed_local
        correction*=min(1.,.03/max(np.linalg.norm(correction),1e-12));pos+=correction
        vector=-normal*force
        if self.tick%10==0:
            self.balance.palm_rotations['right']=rot
            progress=float(smooth((t-5.)/self.contract['opening_duration_s']))
            path_q=np.array([np.interp(progress,np.linspace(0,1,len(self.path_arm)),self.path_arm[:,k]) for k in range(len(self.arm))])
            self.posture[self.arm]=self.initial_arm+smooth((t-1.)/3.)*(path_q-self.initial_arm)
            future=self.command(t+.0001);nominal=self.command(t)
            velocities={'right':(future[0]-nominal[0])/.0001}
            angular={'right':Rotation.from_matrix(future[1]@rot.T).as_rotvec()/.0001}
            self.body_torque=self.balance.torque(targets=dict(left=self.left,right=pos),posture=self.posture,dt=.01,
                surface_forces=[dict(body=b,point=p,force=vector/len(points)) for b,p in points],
                target_velocities=velocities,palm_angular_velocities=angular)
        hand_load=np.zeros(len(self.hands))
        for body,point in points:
            jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv));mujoco.mj_jac(m,d,jp,jr,point,m.body(body).id)
            hand_load+=jp[:,self.va[self.hands]].T@vector/len(points)
        modes,U=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        if min(modes)<=0:raise ValueError('Nonpositive own-hand inertia')
        kp=np.minimum(3.,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
        torque=self.body_torque.copy()
        torque[self.hands]=(d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+hand_load+U@(
            kp*(U.T@(self.posture[self.hands]-d.qpos[self.qa[self.hands]]))-kd*(U.T@d.qvel[self.va[self.hands]]))
        self.tick+=1
        return np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
