"""Independently audit actual coupon support before and after tool opening.

This evaluator is never imported by the public controller. It reads native
contacts, forces, geometry and velocities. Sleeping support forces are solved
in separate evaluator-owned data, following the existing FTIR mount audit;
the execution plant is not woken, modified or advanced by this evaluator.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation


class SupportPlacementAudit:
    def __init__(self,model,tool_bodies,recipe,*,back_down=False):
        self.m=model;self.tool=set(tool_bodies);self.coupon=model.body('optical_witness_white').id
        self.supports={model.geom(name).id for name in ['staging_a_materials_glass_slide_contact','staging_b_materials_glass_slide_contact']}
        self.support_names={g:model.geom(g).name for g in self.supports}
        self.paint={g for g in range(model.ngeom) if model.geom(g).name.startswith('optical_paint_coat')}
        self.geom_names=[model.geom(g).name for g in range(model.ngeom)]
        self.geom_bodyid=model.geom_bodyid
        self.coupon_vadr=int(model.jnt_dofadr[model.joint('optical_witness_white_free').id])
        self.normal=np.asarray(recipe['support_normal_work'],dtype=float)
        self.center=np.asarray(recipe['target_copper_paint_side_face_center_m'])-recipe['preplacement_clearance_m']*self.normal
        gid=model.geom('optical_copper_witness').id;mid=int(model.geom_dataid[gid])
        if int(model.geom_type[gid])!=int(mujoco.mjtGeom.mjGEOM_MESH):raise ValueError('Original copper mesh required')
        vertices=model.mesh_vert[model.mesh_vertadr[mid]:model.mesh_vertadr[mid]+model.mesh_vertnum[mid]]
        vertices=vertices@Rotation.from_quat(model.geom_quat[gid],scalar_first=True).as_matrix().T+model.geom_pos[gid]
        self.face=vertices.mean(0)
        self.face[2]=vertices[:,2].max() if back_down else vertices[:,2].min()
        self.expected_axis=-self.normal if back_down else self.normal
        self.weight=float(model.body_mass[self.coupon]*(-model.opt.gravity@self.normal))
        self.last_time=None;self.steps=0;self.open_time=None;self.open_checked=False
        self.open_support_verified=False;self.preopen_supported_s=0.;self.final_supported_s=0.
        self.maximum_final_supported_s=0.;self.sleep_recomputations=0;self.probe=None
        self.latest=None;self.failure=None;self.reaction=np.zeros(6);self.open_count=0

    def set_events(self,events):
        opened=[e for e in events if e.get('kind')=='oriented_tool_open_requested']
        if len(opened)>1:raise ValueError('Placement can request exactly one tool opening')
        if len(opened)<self.open_count:raise ValueError('Recorded placement opening disappeared')
        if opened:
            if self.open_time is not None and self.open_time!=opened[0]['time_s']:
                raise ValueError('Placement opening time changed')
            self.open_time=float(opened[0]['time_s']);self.open_count=1

    def update(self,data,contact_time_s):
        t=float(contact_time_s);dt=float(self.m.opt.timestep)
        if self.last_time is not None and abs(t-self.last_time-dt)>1e-8:
            raise ValueError('Native placement audit requires every consecutive physics step')
        self.last_time=t;self.steps+=1;current=data
        tree=int(self.m.body_treeid[self.coupon])
        if tree>=0 and data.tree_asleep[tree]>=0:
            if self.probe is None:self.probe=mujoco.MjData(self.m)
            probe=self.probe;probe.time=data.time
            for key in ['qpos','qvel','act','ctrl','qfrc_applied','xfrc_applied','mocap_pos','mocap_quat','eq_active','qacc_warmstart']:
                getattr(probe,key)[:]=getattr(data,key)
            mujoco.mj_forward(self.m,probe);current=probe;self.sleep_recomputations+=1
        load={g:0. for g in self.supports};tool_load=0.;foreign=[];paint=[];depth=0.
        ncon=int(current.ncon)
        if ncon:
            cgeoms=current.contact.geom[:ncon]
            cbodies=self.geom_bodyid[cgeoms]
            hits=np.flatnonzero((cbodies[:,0]==self.coupon)|(cbodies[:,1]==self.coupon))
            for ci in hits:
                ci=int(ci);contact=current.contact[ci]
                side=0 if int(cbodies[ci,0])==self.coupon else 1
                own=int(cgeoms[ci,side]);other=int(cgeoms[ci,1-side])
                dist=float(contact.dist)
                if -dist>depth:depth=-dist
                mujoco.mj_contactForce(self.m,current,ci,self.reaction)
                if own in self.paint and dist<=0.:
                    paint.append([self.geom_names[own],self.geom_names[other]])
                if other in self.supports:
                    normal_force=(1 if side else -1)*float(self.normal@(contact.frame.reshape(3,3).T@self.reaction[:3]))
                    load[other]+=normal_force
                elif int(self.geom_bodyid[other]) in self.tool:
                    rf0=float(self.reaction[0])
                    if rf0>0.:tool_load+=rf0
                elif self.reaction[0]>.001:foreign.append(self.geom_names[other])
        xpos=current.xpos[self.coupon];R=current.xmat[self.coupon].reshape(3,3)
        face=xpos+R@self.face;position_error=float(np.linalg.norm(face-self.center))
        angle=float(np.arccos(np.clip(R[:,2]@self.expected_axis,-1.,1.)))
        v0=self.coupon_vadr;velocity=current.qvel[v0:v0+6]
        intended=sum(load.values());actual_support=intended>=.25*self.weight and not foreign and not paint and depth<=.00002
        if self.open_time is None:
            self.preopen_supported_s=self.preopen_supported_s+dt if actual_support else 0.
        elif not self.open_checked:
            self.open_checked=True
            self.open_support_verified=bool(actual_support and self.preopen_supported_s>=.2-1e-8 and abs(t-self.open_time)<.0011)
            if not self.open_support_verified:self.failure='Tool opening requested without a sustained actual intended-support reaction'
        checks=dict(two_glass_supports_loaded=min(load.values())>.001,
            specimen_weight_supported=abs(intended-self.weight)<=.1*self.weight,
            no_remaining_tool_load=tool_load<=.001,no_foreign_support=not foreign,
            coating_untouched=not paint,original_contact_bound=depth<=.00002,
            face_at_declared_support=position_error<.001 and angle<.03,
            specimen_settled=np.linalg.norm(velocity[:3])<.005 and np.linalg.norm(velocity[3:])<.02)
        qualified=self.open_support_verified and all(checks.values())
        self.final_supported_s=self.final_supported_s+dt if qualified else 0.
        self.maximum_final_supported_s=max(self.maximum_final_supported_s,self.final_supported_s)
        self.latest=dict(time_s=t,checks={k:bool(v) for k,v in checks.items()},
            intended_support_loads_n={self.support_names[g]:value for g,value in load.items()},
            total_intended_support_n=intended,specimen_weight_n=self.weight,remaining_tool_load_n=tool_load,
            face_position_error_m=position_error,face_angle_rad=angle,maximum_sample_penetration_m=depth,
            foreign_supports=foreign,paint_contacts=paint,consecutive_final_support_s=self.final_supported_s)
        if paint:self.failure='Protected coating touched during placement'
        if foreign:self.failure='Unexpected specimen support during placement'
        if depth>.00002:self.failure='Original specimen contact depth exceeded during placement'
        return self.failure

    def report(self):
        checks=dict(native_steps_audited=self.steps>0,one_tool_opening=self.open_count==1,
            supported_before_opening=self.open_support_verified,no_native_placement_failure=self.failure is None,
            final_consecutive_support=self.final_supported_s>=.5-1e-8)
        return dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_steps=self.steps,
            opening_time_s=self.open_time,preopening_supported_seconds=self.preopen_supported_s,
            final_consecutive_support_seconds=self.final_supported_s,maximum_consecutive_support_seconds=self.maximum_final_supported_s,
            sleeping_force_recomputations=self.sleep_recomputations,latest=self.latest,failure=self.failure,
            evaluator_mutates_execution_state=False,controller_receives_native_support=False,complete_demo_qualified=False)
