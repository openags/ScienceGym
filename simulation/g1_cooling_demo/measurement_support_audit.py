"""Private, read-only evaluator for the five authored measurement-start objects.

It never returns object state to a robot controller. The same acceptance
bounds apply to the original SDF and native-contact candidate scenes.
"""
import mujoco
import numpy as np


class InitialSupportAudit:
    def __init__(self, model, data, binding, tail_start=2.5):
        self.m=model; self.tail_start=tail_start; self.external=False
        names=['optical_witness_white','materials_glass_slide','ftir_glass_slide',
               'pike_reference','pike_reference_cap']
        material=binding['placements']['materials']['support_geom']
        ftir=binding['placements']['ftir']['support_geom']
        material_body=model.body(int(model.geom_bodyid[model.geom(material).id])).name
        ftir_body=model.body(int(model.geom_bodyid[model.geom(ftir).id])).name
        def geoms(body):
            return {model.geom(g).name for g in range(model.ngeom)
                if model.geom_bodyid[g]==model.body(body).id and
                (model.geom_contype[g] or model.geom_conaffinity[g])}
        self.expected={'optical_witness_white':{'materials_glass_slide'},
            'materials_glass_slide':{'optical_witness_white',material_body},
            'ftir_glass_slide':{ftir_body},'pike_reference':{'pike_reference_cap'},
            'pike_reference_cap':{'pike_reference',ftir_body}}
        self.allowed={'optical_witness_white':{'materials_glass_slide_contact'},
            'materials_glass_slide':{'optical_copper_witness',material},
            'ftir_glass_slide':{ftir},'pike_reference':geoms('pike_reference_cap'),
            'pike_reference_cap':geoms('pike_reference')|{ftir}}
        self.stats={name:dict(body=model.body(name).id,initial=data.body(name).xpos.copy(),
            mass=float(model.body_mass[model.body(name).id]),peak_penetration=0.,peak_load=0.,
            tail_speed=0.,tail_spin=0.,net_support=[],contacts=set(),own_geoms=set(),other_geoms=set())
            for name in names}
        self.ids={s['body']:name for name,s in self.stats.items()}
        self.awake_probe=None

    def observe(self, data):
        m=self.m; load_z={n:0. for n in self.stats}; normal=load_z.copy()
        if any(m.body_treeid[b]>=0 and data.tree_asleep[m.body_treeid[b]]>=0 for b in self.ids):
            # Native sleeping islands omit contact forces. Recompute support
            # in evaluator-owned data, preserving the actual running plant.
            if self.awake_probe is None:self.awake_probe=mujoco.MjData(m)
            probe=self.awake_probe;probe.time=data.time
            for field in ['qpos','qvel','act','ctrl','qfrc_applied','xfrc_applied',
                          'mocap_pos','mocap_quat','eq_active','qacc_warmstart']:
                getattr(probe,field)[:]=getattr(data,field)
            mujoco.mj_forward(m,probe);data=probe
        for ci,c in enumerate(data.contact):
            bodies=[int(m.geom_bodyid[g]) for g in c.geom]
            if not any(b in self.ids for b in bodies):continue
            f=np.zeros(6);mujoco.mj_contactForce(m,data,ci,f)
            force=c.frame.reshape(3,3).T@f[:3]
            for side,bid in enumerate(bodies):
                if bid not in self.ids:continue
                name=self.ids[bid];s=self.stats[name]
                s['peak_penetration']=max(s['peak_penetration'],-float(c.dist))
                if f[0]>1e-8:
                    s['contacts'].add(m.body(bodies[1-side]).name)
                    s['own_geoms'].add(m.geom(int(c.geom[side])).name)
                    s['other_geoms'].add(m.geom(int(c.geom[1-side])).name)
                load_z[name]+=(1 if side else -1)*float(force[2]);normal[name]+=float(f[0])
        self.external|=bool(np.any(data.xfrc_applied) or np.any(data.qfrc_applied))
        for name,s in self.stats.items():
            s['peak_load']=max(s['peak_load'],normal[name])
            if data.time>=self.tail_start:
                v=data.joint(name+'_free').qvel
                s['tail_speed']=max(s['tail_speed'],float(np.linalg.norm(v[:3])))
                s['tail_spin']=max(s['tail_spin'],float(np.linalg.norm(v[3:])))
                s['net_support'].append(load_z[name])

    def result(self, data):
        rows={}
        for name,s in self.stats.items():
            drift=float(np.linalg.norm(data.body(name).xpos[:2]-s['initial'][:2]))
            mean=float(np.mean(s['net_support'])) if s['net_support'] else None
            checks=dict(intended_contacts_only=s['contacts']==self.expected[name] and s['other_geoms']<=self.allowed[name],
                bounded_penetration=s['peak_penetration']<=.00002,
                bounded_load=s['peak_load']<=(20. if name.startswith('pike') else 1.),
                settled=bool(s['net_support']) and s['tail_speed']<.005 and s['tail_spin']<.02,
                support_balances_weight=mean is not None and abs(mean-s['mass']*9.81)<=.05*s['mass']*9.81,
                placement_retained=drift<.0001,
                no_optical_face_load=not any('paint' in g or 'optical_face' in g for g in s['own_geoms']))
            rows[name]=dict(passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
                maximum_penetration_m=s['peak_penetration'],maximum_normal_load_n=s['peak_load'],
                tail_speed_m_s=s['tail_speed'],tail_spin_rad_s=s['tail_spin'],mean_net_support_n=mean,
                xy_drift_m=drift,mass_kg=s['mass'],contact_bodies=sorted(s['contacts']),
                own_contact_geoms=sorted(s['own_geoms']),other_contact_geoms=sorted(s['other_geoms']))
        return dict(objects=rows,passed_initial_support=all(r['passed'] for r in rows.values()) and not self.external,
            no_external_forces=not self.external,robot_handling_qualified=False)
