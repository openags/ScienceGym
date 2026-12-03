"""Private evaluator of actual FTIR mounting, never a robot/instrument sensor.

Geometry, native contact support, withdrawal, orientation and a continuous
settling dwell are required. A gold face cannot carry load. A flat painted
coupon may rest on the port's outer annulus, as in the source flat-specimen
procedure; contact inside the measurement aperture is forbidden. Tool contact
with paint remains forbidden by the separate handling audit.
"""
import mujoco
import numpy as np

from ftir_process_adapter import Mount


class NativeMountAudit:
    def __init__(self, model, port_body='installed_pike_panel_source_frame', port_geoms=None):
        self.m=model;self.port=model.body(port_body).id
        self.geoms=set(port_geoms or [model.geom(g).name for g in range(model.ngeom)
            if model.geom_bodyid[g]==self.port and (model.geom_contype[g] or model.geom_conaffinity[g])])
        if not self.geoms:raise ValueError('No physical port support')
        self.center_xy=np.array([.04,-.01]);self.radius=.009
        self.plane=max(self._local_vertices(model.geom(n).id)[:,2].max() for n in self.geoms)
        if abs(self.plane-.102)>1e-6:raise ValueError('Unexpected source panel frame')
        self.candidates={};self.since=None;self.last_time=None;self.last_id=None;self.diagnostics={}
        self._awake_probe = None
        for body,kind,face,sign in [('pike_reference','gold_reference','pike_reference_optical_face',1),
                                    ('optical_witness_white','white_witness','optical_paint_coat_3',-1)]:
            try:bid=model.body(body).id;gid=model.geom(face).id
            except KeyError:continue
            if kind == 'white_witness':
                # Source layer numbering runs from the exposed coating toward
                # copper. Determine the exposed face from actual geometry.
                coats = [g for g in range(model.ngeom) if model.geom_bodyid[g] == bid
                         and model.geom(g).name.startswith('optical_paint_coat_')]
                gid = min(coats, key=lambda g: self._local_vertices(g)[:,2].min())
                face = model.geom(gid).name
            vertices=self._local_vertices(gid);point=vertices.mean(axis=0)
            point[2]=vertices[:,2].max() if sign==1 else vertices[:,2].min()
            self.candidates[body]=dict(body=bid,kind=kind,face=face,sign=sign,point=point)
        if not self.candidates:raise ValueError('No known measurement objects')

    def _local_vertices(self, gid):
        m=self.m;mid=int(m.geom_dataid[gid])
        if int(m.geom_type[gid]) not in [int(mujoco.mjtGeom.mjGEOM_MESH),int(mujoco.mjtGeom.mjGEOM_SDF)]:raise ValueError('Expected source mesh geometry')
        from scipy.spatial.transform import Rotation
        vertices=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
        R=Rotation.from_quat(m.geom_quat[gid],scalar_first=True).as_matrix()
        return vertices@R.T+m.geom_pos[gid]

    def observe(self, data):
        m=self.m;t=float(data.time)
        if self.last_time is not None and t<=self.last_time:raise ValueError('Mount evaluator requires increasing time')
        gap=self.last_time is not None and t-self.last_time>.01+1e-9
        sleeping = any(m.body_treeid[c['body']] >= 0 and
                       data.tree_asleep[m.body_treeid[c['body']]] >= 0
                       for c in self.candidates.values())
        if sleeping:
            # Sleeping islands omit contacts/constraint forces. Reconstruct
            # instantaneous native forces in separate evaluator-owned data;
            # never wake, modify, or advance the execution plant. No synthetic
            # weight/support value is substituted for a contact solve.
            if self._awake_probe is None:
                self._awake_probe = mujoco.MjData(m)
            probe = self._awake_probe
            probe.time = data.time
            for field in ['qpos','qvel','act','ctrl','qfrc_applied','xfrc_applied',
                          'mocap_pos','mocap_quat','eq_active','qacc_warmstart']:
                getattr(probe, field)[:] = getattr(data, field)
            mujoco.mj_forward(m, probe)
            data = probe
        self.last_time=t;R=data.xmat[self.port].reshape(3,3);origin=data.xpos[self.port];normal=R[:,2]
        ready=[];reports={}
        for name,candidate in self.candidates.items():
            bid=candidate['body'];B=data.xmat[bid].reshape(3,3)
            face=data.xpos[bid]+B@candidate['point'];local=R.T@(face-origin)
            centering=float(np.linalg.norm(local[:2]-self.center_xy));height=float(local[2]-self.plane)
            facing=float(-(candidate['sign']*B[:,2])@normal)
            velocity=data.joint(name+'_free').qvel
            support=0.;others=set();surface_errors=set();penetration=0.
            for ci,contact in enumerate(data.contact):
                bs=m.geom_bodyid[contact.geom]
                if bid not in bs:continue
                force=np.zeros(6);mujoco.mj_contactForce(m,data,ci,force)
                if force[0]<=1e-8:continue
                side=0 if bs[0]==bid else 1;other=m.geom(int(contact.geom[1-side])).name
                own=m.geom(int(contact.geom[side])).name
                penetration=max(penetration,-float(contact.dist))
                if other not in self.geoms:
                    others.add(other);continue
                support+=(1 if side else -1)*float(normal@(contact.frame.reshape(3,3).T@force[:3]))
                point=R.T@(contact.pos-origin)
                # Direct flat-specimen seating includes the physical port rim.
                # A previously added 20 um exclusion band rejected that legal
                # support. Only the aperture interior is forbidden here;
                # numerical boundary tolerance is 1 nm, not a contact allowance.
                if np.linalg.norm(point[:2]-self.center_xy)<self.radius-1e-9:surface_errors.add('contact_inside_aperture')
                if own=='pike_reference_optical_face':surface_errors.add('gold_optical_face_loaded')
                if name=='pike_reference':
                    ref_point=B.T@(contact.pos-data.xpos[bid])
                    if np.linalg.norm(ref_point[:2])<.009 and ref_point[2]>.03285:surface_errors.add('gold_optical_footprint_loaded')
            weight=float(m.body_mass[bid]*(-m.opt.gravity@normal))
            checks=dict(centered=centering<=.0005+1e-9,facing_aperture=facing>=np.cos(np.deg2rad(5)),
                face_at_port=-.00002<=height<=.0002,settled=np.linalg.norm(velocity[:3])<.005 and np.linalg.norm(velocity[3:])<.02,
                physically_supported=weight>0 and abs(support-weight)<=.1*weight,
                released_and_no_foreign_contact=not others,measurement_area_clear=not surface_errors,
                penetration=penetration<=.00002)
            if all(checks.values()):ready.append(name)
            reports[name]=dict(checks={k:bool(v) for k,v in checks.items()},centering_m=centering,face_gap_m=height,
                support_n=support,other_contacts=sorted(others),surface_errors=sorted(surface_errors))
        selected=ready[0] if len(ready)==1 else None
        if gap or selected!=self.last_id or selected is None:self.since=t if selected else None
        self.last_id=selected
        valid=selected is not None and self.since is not None and t-self.since>=.25-1e-9
        self.diagnostics=dict(time_s=t,candidates=reports,continuous_support_since_s=self.since,valid=valid,
            public_instrument_feedback=False,robot_observation=False,
            sleeping_support_recomputed_in_private_data=sleeping)
        return Mount(selected,self.candidates[selected]['kind'] if selected else None,valid)
