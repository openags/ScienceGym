"""Reusable own-state reference handling controller for a continuous plant.

The model contains only the robot and its architectural prior. Recipes contain
authored contact geometry, a declared mass prior and screened robot paths.
Runtime object poses, device states, contacts and evaluator outputs are absent.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from balance import Balance


RECIPE_FIELDS={'proposal','authored_grip_force_directions','finger_force_targets_n','mass_prior_kg',
    'opened_finger_positions','closed_finger_positions','closing_duration_s','wrist_integral',
    'trajectory_feedforward','release_stiffness_nm_per_rad','return_schedule','release_begin_s',
    'retreat_begin_s','settle_begin_s','transfer_clock_knots_s','transfer_duration_s','follow_planned_com',
    'port_opened_finger_positions','port_withdrawal_bow_m','grip_unload_lead_s'}


def make_recipe(contract):
    """Explicit input boundary: omit plant initialization, object states and audits."""
    return {k:v for k,v in contract.items() if k in RECIPE_FIELDS}


def smooth(x):
    u=np.clip(x,0.,1.);return u*u*(3-2*u)


class ReferenceController:
    def __init__(self,model,initial_qpos,approach_robot_q,recipe,transfer_robot_q=None):
        if set(recipe)-RECIPE_FIELDS:raise ValueError('Non-controller fields in reference recipe')
        self.m=model;self.d=mujoco.MjData(model);self.d.qpos[:]=initial_qpos
        mujoco.mj_forward(model,self.d);self.recipe=recipe;self.path=approach_robot_q
        if model.nu!=43 or model.neq or sum(model.jnt_type==mujoco.mjtJoint.mjJNT_FREE)!=1:
            raise ValueError('Expected only the official free G1/Dex3 robot')
        self.features=[(model.body(c['part']).id,np.array(c['hand_local_point_m'])) for c in recipe['proposal']['contacts']]
        self.normals=np.array(recipe['authored_grip_force_directions']);self.weights=np.array(recipe['finger_force_targets_n'])
        self.mass_prior=recipe['mass_prior_kg'];self.opened=np.array(recipe['opened_finger_positions'])
        self.closed=np.array(recipe['closed_finger_positions']);self.finger_names=list(recipe['proposal']['q'])
        self.port_opened=np.array(recipe.get('port_opened_finger_positions',self.opened))
        self.port_bow=np.array(recipe.get('port_withdrawal_bow_m',[0.,0.]))
        if self.port_opened.shape!=self.opened.shape or self.port_bow.shape!=(2,):
            raise ValueError('Invalid port release geometry')
        self.names=[model.joint(int(j)).name for j in model.actuator_trnid[:,0]]
        self.qa=model.jnt_qposadr[model.actuator_trnid[:,0]];self.va=model.jnt_dofadr[model.actuator_trnid[:,0]]
        self.hands=np.array([i for i,n in enumerate(self.names) if '_hand_' in n])
        self.selector=np.eye(model.nv)[:,self.va[self.hands]]
        self.fm=np.array([self.names.index(n) for n in self.finger_names])
        self.arm=np.array([i for i,n in enumerate(self.names) if n.startswith(('waist_','right_shoulder_','right_elbow_','right_wrist_'))])
        self.balance=Balance(model,self.d);self.balance.rotate_foot_constraints=True;self.balance.solver_backend='clarabel'
        self.balance.com_target=self.d.subtree_com[model.body('pelvis').id].copy()
        self.balance.pelvis_rotation=self.d.body('pelvis').xmat.reshape(3,3).copy()
        self.balance.palm_rotations={s:self.d.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
        self.left=self.d.site('left_wrist_reference').xpos.copy()
        self.start=self.d.site('right_wrist_reference').xpos.copy()
        self.rotation=self.d.site('right_wrist_reference').xmat.reshape(3,3).copy()
        self.posture=self.balance.posture.copy();self.path_posture=self.path[:,self.qa]
        self.follow_com=bool(recipe.get('follow_planned_com',False))
        if self.follow_com:
            reference=mujoco.MjData(model);self.approach_com=[]
            for q in self.path:
                reference.qpos[:]=q;mujoco.mj_forward(model,reference)
                self.approach_com.append(reference.subtree_com[model.body('pelvis').id].copy())
            self.approach_com=np.array(self.approach_com)
        self.transfer=transfer_robot_q is not None;self.return_schedule=recipe.get('return_schedule')
        self.release=recipe.get('release_begin_s',16.);self.retreat=recipe.get('retreat_begin_s',18.)
        self.settle=recipe.get('settle_begin_s',15.)
        if self.transfer:
            self.knots=np.array(recipe['transfer_clock_knots_s']);self.transfer_duration=recipe['transfer_duration_s']
            reference=mujoco.MjData(model);positions=[];rotations=[];left=[];left_rotations=[];com=[]
            for q in transfer_robot_q:
                reference.qpos[:]=q;mujoco.mj_kinematics(model,reference)
                if self.follow_com:
                    mujoco.mj_comPos(model,reference)
                    com.append(reference.subtree_com[model.body('pelvis').id].copy())
                for side,ps,rs in [('right',positions,rotations),('left',left,left_rotations)]:
                    site=reference.site(side+'_wrist_reference');ps.append(site.xpos.copy());rs.append(site.xmat.reshape(3,3).copy())
            self.positions=np.array(positions);self.rotations=Slerp(self.knots,Rotation.from_matrix(np.array(rotations)))
            self.left_positions=np.array(left);self.left_rotations=Slerp(self.knots,Rotation.from_matrix(np.array(left_rotations)))
            self.motor_path=transfer_robot_q[:,self.qa]
            self.transfer_com=np.array(com)
        self.position_integral=np.zeros(3);self.rotation_integral=np.zeros(3)
        self.body_torque=np.zeros(model.nu);self.tick=0;self.last_time=None;self.tracking=[]

    def motion_time(self,t):
        duration=self.recipe['closing_duration_s']
        return t if t<=4. else 4.+(t-4.)*2./duration if t<4.+duration else t-(duration-2.)

    def clock(self,t):
        if self.return_schedule and t>=self.return_schedule['return_begin_s']:
            return float(self.knots[-1])*(1.-float(smooth((t-self.return_schedule['return_begin_s'])/self.transfer_duration)))
        return float(self.knots[-1])*float(smooth((t-7.)/self.transfer_duration))

    def interpolate(self,values,t):
        return np.array([np.interp(t,self.knots,values[:,i]) for i in range(values.shape[1])])

    def wrist_target(self,t):
        if self.transfer and t>=7.:
            fraction=smooth((t-self.retreat)/2.)
            if self.return_schedule:
                fraction*=1.-smooth((t-self.return_schedule['reapproach_s'])/3.)
            offset=np.r_[4.*fraction*(1.-fraction)*self.port_bow,.06*fraction]
            if self.return_schedule:offset[2]+=.06*smooth((t-self.return_schedule['cup_retreat_s'])/2.)
            return self.interpolate(self.positions,self.clock(t))+offset
        return self.start+np.array([0.,0.,-.06*smooth((t-1.)/3.)+
            .015*(smooth((t-7.)/3.)-smooth((t-12.)/3.))+.06*smooth((t-18.)/2.)])

    def torque(self,qpos,qvel,time_s):
        if self.last_time is not None and abs(time_s-self.last_time-.001)>1e-8:
            raise ValueError('Reference controller requires consecutive 1 ms own-state packets')
        self.last_time=time_s;m,d=self.m,self.d;d.qpos[:]=qpos;d.qvel[:]=qvel;mujoco.mj_forward(m,d)
        t=self.motion_time(time_s);approach=float(smooth((t-1.)/3.))
        grip=float(smooth((t-4.)/2.)*(1-smooth((t-self.release)/2.)))
        if self.return_schedule:
            grip+=float(smooth((t-self.return_schedule['regrasp_s'])/4.)*(1-smooth((t-self.return_schedule['cup_release_s'])/2.)))
        grip_force=grip
        lead=self.recipe.get('grip_unload_lead_s',0.)
        if lead:
            if not 0.<lead<=1.:raise ValueError('Unload only after the scheduled support transfer')
            grip_force=float(smooth((t-4.)/2.)*(1-smooth((t-self.release+lead)/lead)))
            if self.return_schedule:
                grip_force+=float(smooth((t-self.return_schedule['regrasp_s'])/4.)*
                    (1-smooth((t-self.return_schedule['cup_release_s']+lead)/lead)))
        target=self.wrist_target(t)
        self.posture[self.arm]=[np.interp(approach,np.linspace(0,1,len(self.path)),self.path_posture[:,i]) for i in self.arm]
        if self.follow_com:
            self.balance.com_target=np.array([np.interp(approach,np.linspace(0,1,len(self.path)),self.approach_com[:,i]) for i in range(3)])
        desired_rotation=self.rotation;desired_left=self.left;grip_turn=np.eye(3)
        if self.transfer and t>=7.:
            clock=self.clock(t);self.posture[self.arm]=self.interpolate(self.motor_path,clock)[self.arm]
            desired_rotation=self.rotations(clock).as_matrix();desired_left=self.interpolate(self.left_positions,clock)
            self.balance.palm_rotations['left']=self.left_rotations(clock).as_matrix()
            grip_turn=desired_rotation@self.rotation.T
            if self.follow_com:self.balance.com_target=self.interpolate(self.transfer_com,clock)
        opened=self.opened
        if self.transfer and t>=self.settle and (not self.return_schedule or t<self.return_schedule['cup_settle_s']):
            opened=self.port_opened
        self.posture[self.fm]=opened+grip*(self.closed-opened)
        payload=float(smooth(t-7.)*(1-smooth(t-self.settle)))
        if self.return_schedule:
            payload+=float(smooth(t-self.return_schedule['return_begin_s'])*(1-smooth(t-self.return_schedule['cup_settle_s'])))
        loads=[];hand_load=np.zeros(len(self.hands))
        for (b,pt),normal,weight in zip(self.features,self.normals,self.weights):
            point=d.xpos[b]+d.xmat[b].reshape(3,3)@pt
            vector=(grip_turn@normal)*weight*grip_force+np.array([0.,0.,self.mass_prior*9.81*payload/len(self.features)])
            loads.append(dict(body=m.body(b).name,point=point,force=vector))
            jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv));mujoco.mj_jac(m,d,jp,jr,point,b)
            hand_load+=jp[:,self.va[self.hands]].T@vector
        if self.tick%10==0:
            integral=self.recipe['wrist_integral']
            if integral['enabled']:
                wrist=d.site('right_wrist_reference');pe=target-wrist.xpos
                re=Rotation.from_matrix(desired_rotation@wrist.xmat.reshape(3,3).T).as_rotvec()
                self.position_integral+=integral['gain_per_s']*.01*pe
                self.rotation_integral+=integral['gain_per_s']*.01*re
                self.position_integral*=min(1.,integral['position_bound_m']/max(np.linalg.norm(self.position_integral),1e-12))
                self.rotation_integral*=min(1.,integral['rotation_bound_rad']/max(np.linalg.norm(self.rotation_integral),1e-12))
                self.tracking.append(np.r_[t,pe,re,self.position_integral,self.rotation_integral])
                target=target+self.position_integral
                self.balance.palm_rotations['right']=Rotation.from_rotvec(self.rotation_integral).as_matrix()@desired_rotation
            else:self.balance.palm_rotations['right']=desired_rotation
            future_t=self.motion_time(time_s+.0001)
            velocities={'right':(self.wrist_target(future_t)-self.wrist_target(t))/.0001} if self.recipe['trajectory_feedforward'] else None
            angular=None
            if self.transfer and t>=7. and self.recipe['trajectory_feedforward']:
                future=self.rotations(self.clock(future_t)).as_matrix()
                angular={'right':Rotation.from_matrix(future@desired_rotation.T).as_rotvec()/.0001}
            self.body_torque=self.balance.torque(targets=dict(left=desired_left,right=target),posture=self.posture,dt=.01,
                surface_forces=loads,target_velocities=velocities,palm_angular_velocities=angular)
        mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
        modes,U=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        release=self.recipe['release_stiffness_nm_per_rad'];stiffness=3.+(release-3.)*float(smooth(t-self.settle))
        if self.return_schedule:
            stiffness+=(3.-release)*float(smooth(t-self.return_schedule['regrasp_s'])*(1-smooth(t-self.return_schedule['cup_settle_s'])))
        kp=np.minimum(stiffness,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
        torque=self.body_torque.copy();torque[self.hands]=(d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+hand_load+U@(
            kp*(U.T@(self.posture[self.hands]-d.qpos[self.qa[self.hands]]))-kd*(U.T@d.qvel[self.va[self.hands]]))
        self.tick+=1
        return np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])


class ReferenceRetrievalController:
    """Resume the authored retrieval recipe after a new empty-hand approach.

    Only the recipe's clock resumes. The physical robot/reference state and
    controller integrals are not restored from the installation recording.
    Contact normals keep the original authored grasp frame, even though this
    controller is initialized with the wrist over the measurement port.
    """
    def __init__(self,model,initial_qpos,approach_robot_q,recipe,transfer_robot_q,
                 authored_grasp_robot_q):
        schedule=recipe.get('return_schedule')
        if not schedule:raise ValueError('A screened reference retrieval recipe is required')
        self.core=ReferenceController(model,initial_qpos,approach_robot_q,recipe,transfer_robot_q)
        authored=mujoco.MjData(model);authored.qpos[:]=authored_grasp_robot_q
        mujoco.mj_kinematics(model,authored)
        self.core.rotation=authored.site('right_wrist_reference').xmat.reshape(3,3).copy()
        self.time_origin=np.floor((schedule['reapproach_s']+recipe['closing_duration_s']-2.)*1000.)/1000.
        self.last_time=None

    def torque(self,qpos,qvel,time_s):
        if self.last_time is not None and abs(time_s-self.last_time-.001)>1e-8:
            raise ValueError('Retrieval requires consecutive 1 ms own-state packets')
        self.last_time=time_s
        return self.core.torque(qpos,qvel,time_s+self.time_origin)
