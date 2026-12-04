"""Regulate a retained Dex3 grasp from whole-robot proprioception and motor effort.

The public model contains robot geometry only. No native object pose, contact
force, specimen state or contact label is an input. The two-coordinate finger
Jacobian preserves tangential position while regulating estimated normal load.
"""
import mujoco
import numpy as np


def closing_force_target(prior, closed_thumb_target_n):
    """Validate a legacy command or an explicit source-bound tool command."""
    if not np.isfinite(closed_thumb_target_n):
        raise ValueError('Closing target must be finite')
    profile=prior.get('retained_grip_profile')
    if profile is not None:
        target=np.asarray(profile['closed_force_target_n'],dtype=float)
        if profile['tool_shape_sha256']!=prior['tool_shape_sha256']:
            raise ValueError('Retained closing profile belongs to a different tool')
        if target.shape!=(3,) or not np.isfinite(target).all() or not 0.<target[0]<=3.3:
            raise ValueError('Invalid declared retained closing load')
        if not np.allclose(target,target[0]*np.array([1.,.45,.55]),rtol=0.,atol=1e-12):
            raise ValueError('Retained closing profile has incompatible finger ratios')
        if abs(closed_thumb_target_n-target[0])>1e-12:
            raise ValueError('Closing target differs from the source-bound tool profile')
        if target[0]<prior['hold_force_proxy_n'][0]:
            raise ValueError('Closing load cannot be smaller than the declared holding load')
        for key in ['source_tool_contract_sha256','source_stroke_review_sha256']:
            digest=profile[key]
            if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
                raise ValueError('Retained closing profile lacks source evidence hashes')
    elif not 2.4<=closed_thumb_target_n<=3.3:
        raise ValueError('Closing target must stay within the declared 2.4–3.3 N range unless a tool-specific profile is supplied')
    # Preserve the original default's floating-point values.
    return (np.array([3.3,1.485,1.815]) if closed_thumb_target_n==3.3
            else closed_thumb_target_n*np.array([1.,.45,.55]))


class RetainedGripFeedback:
    def __init__(self, model, prior, initial_command, initial_torque, normal_gain=None, closed_thumb_target_n=3.3):
        if any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody)):
            raise ValueError('Grip observer requires a robot-only public model')
        self.m=model
        self.names=[model.joint(int(j)).name for j in model.actuator_trnid[:,0]]
        self.right=np.array([i for i,n in enumerate(self.names) if n.startswith('right_hand_')])
        self.va=model.jnt_dofadr[model.actuator_trnid[:,0]]
        self.command=np.array(initial_command,copy=True)
        ranges=model.jnt_range[model.actuator_trnid[self.right,0]]
        self.low=np.maximum(ranges[:,0]+.005,self.command-.25)
        self.high=np.minimum(ranges[:,1]-.005,self.command+.25)
        self.features=[(model.body(r['body']).id,np.asarray(r['point_local_m'])) for r in prior['robot_contact_features']]
        own_names=[self.names[i] for i in self.right]
        companion=['right_hand_thumb_2_joint','right_hand_index_0_joint','right_hand_middle_0_joint']
        self.pairs=[np.array([own_names.index(a),own_names.index(b)]) for a,b in zip(prior['closing_drivers'],companion)]
        self.axes=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3]
        self.filtered=np.zeros(7);self.previous_velocity=None;self.previous_torque=np.array(initial_torque)[self.right].copy()
        self.force_proxy=np.zeros(3);self.reference=None;self.initial_force=None
        self.gain=float(prior.get('tool_cartesian_normal_gain_m_per_n_s',.0003) if normal_gain is None else normal_gain)
        if not .00015<=self.gain<=.0009:
            raise ValueError('Normal-load gain exceeds the original tool actor range')
        self.history=[]
        self.closed_force_target=closing_force_target(prior,closed_thumb_target_n)
        self.release_start_s=27.5

    def update(self, data, time_s):
        m,d=self.m,data;dt=.001
        bias=(d.qfrc_bias-d.qfrc_passive)[self.va[self.right]]
        if self.previous_velocity is not None:
            mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
            predicted=(mass@((d.qvel-self.previous_velocity)/dt))[self.va[self.right]]+bias
            self.filtered+=(1-np.exp(-dt/.03))*(self.previous_torque-predicted-self.filtered)
        self.previous_velocity=d.qvel.copy()
        wrist=d.site('right_wrist_reference');axes=self.axes@wrist.xmat.reshape(3,3).T
        points=np.array([d.xpos[b]+d.xmat[b].reshape(3,3)@p for b,p in self.features])
        positions=(axes@(points-wrist.xpos).T).T;matrices=[];loads=[]
        for i,((body,_),pair) in enumerate(zip(self.features,self.pairs)):
            jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv));mujoco.mj_jac(m,d,jp,jr,points[i],body)
            jac=axes@jp[:,self.va[self.right[pair]]]
            matrix=np.vstack(((1 if i==0 else -1)*jac[1],jac[2]))
            singular=np.linalg.svd(matrix,compute_uv=False)
            if singular[-1]<.001 or singular[0]/singular[-1]>100:
                raise RuntimeError('Ill-conditioned retained finger Jacobian')
            matrices.append(matrix);loads.append(np.linalg.solve(matrix.T,self.filtered[pair]))
        self.force_proxy=np.array(loads)[:,0]
        if np.max(abs(self.force_proxy))>4. or np.max(abs(self.filtered))>.3:
            raise RuntimeError('Own-hand load observer exceeded its original bound')
        if time_s>=8. and self.reference is None:
            if min(self.force_proxy)<=.02:raise RuntimeError('No initial three-finger load estimate')
            self.reference=positions.copy();self.initial_force=self.force_proxy.copy()
        target=None
        if self.reference is not None:
            def smooth(x):
                x=np.clip(x,0.,1.);return x*x*(3.-2.*x)
            closed=smooth((time_s-8.)/9.)*(1-smooth((time_s-self.release_start_s)/2.))
            target=self.initial_force+closed*(self.closed_force_target-self.initial_force)
            for i,pair in enumerate(self.pairs):
                normal=float(np.clip(self.gain*(target[i]-self.force_proxy[i]),-.0005,.0005))
                tangent=float(np.clip(-2.*(positions[i,2]-self.reference[i,2]),-.0005,.0005))
                speed=np.linalg.solve(matrices[i],[normal,tangent])
                speed*=min(1.,.03/max(np.max(abs(speed)),1e-12))
                self.command[pair]=np.clip(self.command[pair]+dt*speed,self.low[pair],self.high[pair])
        self.history.append(np.r_[time_s,self.force_proxy,np.zeros(3) if target is None else target,self.command])
        return self.command.copy()
