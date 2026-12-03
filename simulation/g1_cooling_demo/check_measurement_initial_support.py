"""Check the authored protected-reference start in the complete laboratory.

Recorded standing motor commands are reused only after an exact robot/tool
initial-state and actuator comparison. This asset-settling diagnostic grants
no navigation, handling, perception or successful-episode credit.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','baseline','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--physics-threads',type=int,choices=[0,2,4,8],default=4)
    a=parser.parse_args();scene,base,out=[getattr(a,n).resolve() for n in ['scene','baseline','output']]
    binding=json.loads((scene/'binding.json').read_text())
    initial=json.loads((scene/'initial_state.json').read_text())
    contract=json.loads((base/'contract.json').read_text());result=json.loads((base/'result.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256']
    assert sha(scene/'initial_state.json')==binding['initial_state_sha256']
    assert sha(base/'world.xml')==contract['model_sha256']
    assert sha(base/'trace.npz')==result['trace_sha256']
    assert binding['protected_reference_start']['protected_in_cap']
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    if a.physics_threads:mujoco.mju_threadpool(d,a.physics_threads)
    bm=mujoco.MjModel.from_xml_path(str(base/'world.xml'));bd=mujoco.MjData(bm)
    d.qpos[:],d.qvel[:]=initial['qpos'],initial['qvel']
    bd.qpos[:],bd.qvel[:]=contract['initial_qpos'],contract['initial_qvel']
    assert m.nu==bm.nu==43 and m.neq==0
    for field in ['actuator_ctrlrange','actuator_forcerange','actuator_gear']:
        assert np.array_equal(getattr(m,field),getattr(bm,field)),field
    assert [m.joint(int(j)).name for j in m.actuator_trnid[:,0]]==[bm.joint(int(j)).name for j in bm.actuator_trnid[:,0]]
    expected_changes={'optical_witness_white_free','pike_reference_free','pike_reference_cap_free'}
    compared=[]
    for j in range(bm.njnt):
        name=bm.joint(j).name
        if name in expected_changes:continue
        assert np.array_equal(d.joint(name).qpos,bd.joint(name).qpos),name+' position differs'
        assert np.array_equal(d.joint(name).qvel,bd.joint(name).qvel),name+' velocity differs'
        compared.append(name)
    with np.load(base/'trace.npz') as z:
        times=z['time'];end=np.searchsorted(times,3.,side='right')
        controls=z['ctrl'][:end].copy();times=times[:end].copy()
    assert abs(times[0])<1e-12 and times[-1]>=3.-float(contract['physics_period_s'])-1e-9
    assert np.max(abs(np.diff(times)-float(contract['physics_period_s'])))<1e-9
    out.mkdir(parents=True,exist_ok=False)
    for file in [Path(__file__),HERE/'frozen_collision_plugins.py']:shutil.copyfile(file,out/file.name)
    mujoco.mj_forward(m,d)
    names=['optical_witness_white','materials_glass_slide','ftir_glass_slide','pike_reference','pike_reference_cap']
    material_support=binding['placements']['materials']['support_geom']
    ftir_support=binding['placements']['ftir']['support_geom']
    material_body=m.body(int(m.geom_bodyid[m.geom(material_support).id])).name
    ftir_body=m.body(int(m.geom_bodyid[m.geom(ftir_support).id])).name
    def contact_geoms(body):
        return {m.geom(g).name for g in range(m.ngeom) if m.geom_bodyid[g]==m.body(body).id and (m.geom_contype[g] or m.geom_conaffinity[g])}
    expected={
        'optical_witness_white':{'materials_glass_slide'},
        'materials_glass_slide':{'optical_witness_white',material_body},
        'ftir_glass_slide':{ftir_body},
        'pike_reference':{'pike_reference_cap'},
        'pike_reference_cap':{'pike_reference',ftir_body}}
    allowed_geoms={'optical_witness_white':{'materials_glass_slide_contact'},
        'materials_glass_slide':{'optical_copper_witness',material_support},
        'ftir_glass_slide':{ftir_support},'pike_reference':contact_geoms('pike_reference_cap'),
        'pike_reference_cap':contact_geoms('pike_reference')|{ftir_support}}
    stats={name:dict(body=m.body(name).id,initial=d.body(name).xpos.copy(),mass=float(m.body_mass[m.body(name).id]),
        peak_penetration=0.,peak_load=0.,tail_speed=0.,tail_spin=0.,net_support=[],contacts=set(),own_geoms=set(),other_geoms=set()) for name in names}
    ids={s['body']:name for name,s in stats.items()};samples=[];used=[];external=False
    for step in range(round(3./m.opt.timestep)):
        index=int(np.searchsorted(times,d.time+1e-10,side='right')-1)
        d.ctrl[:]=controls[index];used.append(d.ctrl.copy());mujoco.mj_step(m,d)
        load_z={name:0. for name in names};normal={name:0. for name in names}
        for ci,c in enumerate(d.contact):
            bodies=[int(m.geom_bodyid[g]) for g in c.geom]
            if not any(b in ids for b in bodies):continue
            f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f)
            world_force=c.frame.reshape(3,3).T@f[:3]
            for side,bid in enumerate(bodies):
                if bid not in ids:continue
                name=ids[bid];s=stats[name]
                s['peak_penetration']=max(s['peak_penetration'],-float(c.dist))
                if f[0]>1e-8:
                    s['contacts'].add(m.body(bodies[1-side]).name)
                    s['own_geoms'].add(m.geom(int(c.geom[side])).name)
                    s['other_geoms'].add(m.geom(int(c.geom[1-side])).name)
                load_z[name]+=(1 if side else -1)*float(world_force[2]);normal[name]+=float(f[0])
        external|=bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied))
        for name,s in stats.items():
            s['peak_load']=max(s['peak_load'],normal[name])
            if d.time>=2.5:
                velocity=d.joint(name+'_free').qvel
                s['tail_speed']=max(s['tail_speed'],float(np.linalg.norm(velocity[:3])))
                s['tail_spin']=max(s['tail_spin'],float(np.linalg.norm(velocity[3:])))
                s['net_support'].append(load_z[name])
        if step%round(.001/m.opt.timestep)==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
        if step%round(.5/m.opt.timestep)==0:print('support_seconds',round(float(d.time),4),flush=True)
    mujoco.mj_kinematics(m,d);reports={}
    for name,s in stats.items():
        drift=float(np.linalg.norm(d.body(name).xpos[:2]-s['initial'][:2]))
        mean=float(np.mean(s['net_support']))
        checks=dict(intended_contacts_only=s['contacts']==expected[name] and s['other_geoms']<=allowed_geoms[name],
            bounded_penetration=s['peak_penetration']<=.00002,
            bounded_load=s['peak_load']<=(20. if name.startswith('pike') else 1.),
            settled=s['tail_speed']<.005 and s['tail_spin']<.02,
            support_balances_weight=abs(mean-s['mass']*9.81)<=.05*s['mass']*9.81,
            placement_retained=drift<.0001,
            no_optical_face_load=not any('paint' in g or 'optical_face' in g for g in s['own_geoms']))
        reports[name]=dict(checks={k:bool(v) for k,v in checks.items()},passed=bool(all(checks.values())),
            maximum_penetration_m=s['peak_penetration'],maximum_normal_load_n=s['peak_load'],
            tail_speed_m_s=s['tail_speed'],tail_spin_rad_s=s['tail_spin'],mean_net_support_n=mean,
            mass_kg=s['mass'],xy_drift_m=drift,contact_bodies=sorted(s['contacts']),own_contact_geoms=sorted(s['own_geoms']),other_contact_geoms=sorted(s['other_geoms']))
    np.savez_compressed(out/'support_trace.npz',samples=np.array(samples),motor_controls=np.array(used),
        initial_qpos=np.array(initial['qpos']),initial_qvel=np.array(initial['qvel']))
    checks=dict(all_objects_supported=all(r['passed'] for r in reports.values()),no_external_forces=not external,
        finite=bool(np.isfinite(d.qpos).all() and np.isfinite(d.qvel).all()),no_numerical_warnings=not np.any(d.warning.number))
    report=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},passed_initial_support=bool(all(checks.values())),
        objects=reports,world_sha256=binding['world_sha256'],binding_sha256=sha(scene/'binding.json'),
        initial_state_sha256=binding['initial_state_sha256'],baseline_trace_sha256=result['trace_sha256'],
        initial_joint_states_exactly_compared=compared,source_sha256=sha(__file__),
        trace_sha256=sha(out/'support_trace.npz'),simulated_seconds=float(d.time),
        physics_timestep_s=float(m.opt.timestep),physics_worker_threads=a.physics_threads,
        humanoid_standing_independently_qualified=False,qualified_robot_handling=False,qualified_paper_branch=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2));raise SystemExit(0 if report['passed_initial_support'] else 1)


if __name__=='__main__':main()
