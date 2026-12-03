"""Own-hand Cartesian grip regulator extracted from the verified tool actor.

Inputs are hand/wrist proprioception and applied motor torque. The model must
contain only the robot hand: tool, specimen and contact truth are unavailable.
Normal-load regulation and tangent retention follow dex3_tool_actor.py; using
this kernel in a component fixture does not transfer the full actor's validation.
"""
import mujoco
import numpy as np


class Dex3GripRegulator:
    def __init__(self, model, prior, initial_command, kp, kd):
        self.m=model;self.d=mujoco.MjData(model)
        if model.nu!=7 or model.neq or any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody)):
            raise ValueError('Expected an own-hand-only motor model')
        self.names=[model.joint(int(j)).name for j in model.actuator_trnid[:,0]]
        self.qa=model.jnt_qposadr[model.actuator_trnid[:,0]]
        self.va=model.jnt_dofadr[model.actuator_trnid[:,0]]
        self.features=[(model.body(r['body']).id,np.asarray(r['point_local_m'])) for r in prior['robot_contact_features']]
        companion=['right_hand_thumb_2_joint','right_hand_index_0_joint','right_hand_middle_0_joint']
        self.pairs=[np.array([self.names.index(a),self.names.index(b)]) for a,b in zip(prior['closing_drivers'],companion)]
        self.axes=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3]
        self.command=np.array(initial_command,copy=True);ranges=model.jnt_range[model.actuator_trnid[:,0]]
        self.lower=np.maximum(ranges[:,0]+.005,self.command-.25)
        self.upper=np.minimum(ranges[:,1]-.005,self.command+.25)
        self.kp,self.kd=kp,kd;self.filtered=np.zeros(7);self.previous_velocity=None
        self.reference=None;self.force_proxy=np.zeros(3)
        self.gain=float(prior['tool_cartesian_normal_gain_m_per_n_s'])

    def update(self, qpos, qvel, previous_motor_torque, force_target=None, motion_scale=1.):
        """One 1 ms control update; no plant model, object poses or contacts."""
        m,d=self.m,self.d;dt=.001
        if not 1<=motion_scale<=4:raise ValueError('Invalid bounded finger-speed multiplier')
        if np.shape(qpos)!=(m.nq,) or np.shape(qvel)!=(m.nv,):raise ValueError('Own-hand state shape differs')
        if not np.isfinite(np.r_[qpos,qvel,previous_motor_torque]).all():raise ValueError('Nonfinite hand observation')
        d.qpos[:],d.qvel[:]=qpos,qvel;mujoco.mj_forward(m,d)
        bias=(d.qfrc_bias-d.qfrc_passive)[self.va]
        if self.previous_velocity is not None:
            mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
            predicted=(mass@((d.qvel-self.previous_velocity)/dt))[self.va]+bias
            self.filtered+=(1-np.exp(-dt/.03))*(previous_motor_torque-predicted-self.filtered)
        self.previous_velocity=d.qvel.copy()
        wrist=d.site('right_wrist_reference');axes=self.axes@wrist.xmat.reshape(3,3).T
        points=np.array([d.xpos[b]+d.xmat[b].reshape(3,3)@p for b,p in self.features])
        positions=(axes@(points-wrist.xpos).T).T;matrices=[];loads=[]
        for i,((body,_),pair) in enumerate(zip(self.features,self.pairs)):
            jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv));mujoco.mj_jac(m,d,jp,jr,points[i],body)
            jac=axes@jp[:,self.va[pair]]
            matrix=np.vstack(((1 if i==0 else -1)*jac[1],jac[2]))
            s=np.linalg.svd(matrix,compute_uv=False)
            if s[-1]<.001 or s[0]/s[-1]>100:raise RuntimeError('Ill-conditioned finger Jacobian')
            matrices.append(matrix);loads.append(np.linalg.solve(matrix.T,self.filtered[pair]))
        self.force_proxy=np.array(loads)[:,0]
        if np.max(abs(self.force_proxy))>4. or np.max(abs(self.filtered))>.3:
            raise RuntimeError('Own-hand load exceeds original development bound')
        if force_target is not None:
            target=np.asarray(force_target)
            if target.shape!=(3,) or not np.isfinite(target).all() or np.any(target<=0) or np.max(target)>=4.:
                raise ValueError('Invalid bounded grip force target')
            if self.reference is None:self.reference=positions.copy()
            for i,pair in enumerate(self.pairs):
                normal=float(np.clip(self.gain*(target[i]-self.force_proxy[i]),-.0005*motion_scale,.0005*motion_scale))
                tangent=float(np.clip(-2*(positions[i,2]-self.reference[i,2]),-.0005,.0005))
                speed=np.linalg.solve(matrices[i],[normal,tangent])
                speed*=min(1.,.03*motion_scale/max(np.max(abs(speed)),1e-12))
                self.command[pair]=np.clip(self.command[pair]+speed*dt,self.lower[pair],self.upper[pair])
        torque=bias+self.kp*(self.command-d.qpos[self.qa])-self.kd*d.qvel[self.va]
        return np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
