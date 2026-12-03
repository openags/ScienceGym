"""Independently replay a full-G1 reference pickup/replacement motor trace.

Only the original initial state and recorded controls initialize/drive the plant.
Saved poses never correct the simulation. Optical-face protection, actual grasp,
cup support, release, loads and full-body motion are independently checked.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    contract=json.loads((run/'contract.json').read_text());source=json.loads((run/'review.json').read_text())
    assert source['contract_sha256']==sha(run/'contract.json') and source['trace_sha256']==sha(run/'trace.npz')
    assert contract['world_sha256']==sha(run/'world.xml')
    for name,digest in contract['source_sha256'].items():assert sha(run/name)==digest
    load(contract['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==43 and m.neq==m.nmocap==0 and m.opt.timestep==contract['physics_timestep_s']
    with np.load(run/'trace.npz') as z:
        controls=z['motor_controls'].copy();samples=z['samples'].copy()
        d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    assert np.array_equal(d.qpos,contract['initial_qpos']) and np.array_equal(d.qvel,contract['initial_qvel'])
    assert controls.shape[1]==m.nu and samples.shape[1]==1+m.nq+m.nv
    assert np.isfinite(controls).all() and np.isfinite(samples).all()
    sample_steps={round(r[0]/m.opt.timestep)-1:i for i,r in enumerate(samples)}
    assert len(sample_steps)==len(samples) and all(0<=i<len(controls) for i in sample_steps)
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    ref=m.body('pike_reference').id;cap=m.body('pike_reference_cap').id
    transfer=contract.get('motion') in {'cup_to_port','cup_port_cup'};support=cap
    returning=contract.get('motion')=='cup_port_cup';return_schedule=contract.get('return_schedule')
    assert not returning or return_schedule
    mount_audit=None;mount_tail=[];destination=None
    if transfer:
        from ftir_mount_audit import NativeMountAudit
        assert contract['source_transfer_sha256']==sha(run/'transfer_review.json')
        assert contract['transfer_paths_sha256']==sha(run/'transfer_paths.npz')
        with np.load(run/'transfer_paths.npz') as z:
            qa_ref=m.joint('pike_reference_free').qposadr[0]
            destination=z[str(contract['candidate'])][-1,qa_ref:qa_ref+3].copy()
        if not returning:support=m.body('installed_pike_panel_source_frame').id
        mount_audit=NativeMountAudit(m)
    ref_initial=d.xpos[ref].copy();quat_initial=d.xquat[ref].copy();root_z=float(d.qpos[2])
    maximum_cover_angle=float(d.joint('nicolet_cover_hinge').qpos[0])
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot=np.isin(m.geom_bodyid,list(bodies));relevant=robot|(m.geom_bodyid==ref)
    fingers={m.body(c['part']).id for c in contract['proposal']['contacts']};names=[m.geom(g).name for g in range(m.ngeom)]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]];limits=contract['thresholds']
    duration=contract['planned_duration_s'];extra=contract['closing_duration_s']-2.
    peak=dict(intended=0.,other=0.,reference_environment=0.,sole=0.,joint=0.,tilt=0.,drop=0.,lift=0.)
    finger_peak={m.body(b).name:0. for b in fingers};force=np.zeros(6);optical=set();violations=[];history=[]
    hold=return_hold=supported_tail=clear_tail=qerror=verror=0.;compared=0
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name);begun=time.monotonic()
    for step,command in enumerate(controls):
        now=float(d.time);d.ctrl[:]=command;mujoco.mj_step(m,d)
        maximum_cover_angle=max(maximum_cover_angle,float(d.joint('nicolet_cover_hinge').qpos[0]))
        if step in sample_steps:
            expected=samples[sample_steps[step]];compared+=1
            qerror=max(qerror,float(np.max(abs(d.qpos-expected[1:1+m.nq]))))
            verror=max(verror,float(np.max(abs(d.qvel-expected[1+m.nq:]))))
        loads={b:0. for b in fingers};supported=held=False
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];g=tuple(map(int,c.geom));bs=set(map(int,m.geom_bodyid[list(g)]));parts=tuple(names[x] for x in g)
            mujoco.mj_contactForce(m,d,int(ci),force)
            if ref in bs:
                for b in fingers.intersection(bs):loads[b]+=max(0.,float(force[0]))
                if force[0]>.001:
                    supported|=support in bs;held|=bool(fingers.intersection(bs))
                    if 'pike_reference_optical_face' in parts:optical.add(parts)
            if not np.any(robot[list(g)]):
                if ref in bs:
                    bound=limits.get('reference_environment_penetration_m',limits['other_penetration_m'])
                    peak['reference_environment']=max(peak['reference_environment'],-float(c.dist))
                    if c.dist<-bound and len(violations)<10:
                        violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(c.dist),bound_m=bound,kind='reference_environment'))
                continue
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            intended='pike_reference_holder' in parts and bool(fingers.intersection(bs))
            kind='sole' if sole else 'intended' if intended else 'other'
            bound=limits[kind+'_penetration_m'];peak[kind]=max(peak[kind],-float(c.dist))
            if c.dist<-bound and len(violations)<10:violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(c.dist),bound_m=bound))
        for b,value in loads.items():finger_peak[m.body(b).name]=max(finger_peak[m.body(b).name],value)
        q=d.qpos[qa];peak['joint']=max(peak['joint'],float(np.max(np.maximum(ranges[:,0]-q,q-ranges[:,1]))))
        peak['tilt']=max(peak['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peak['drop']=max(peak['drop'],root_z-float(d.qpos[2]));height=float(d.xpos[ref,2]-ref_initial[2]);peak['lift']=max(peak['lift'],height)
        holding_interval=7.+extra<now<contract['settle_begin_s']+extra if transfer else 10.+extra<now<12.+extra
        if holding_interval and held and not supported and height>limits['minimum_lift_m']:hold+=m.opt.timestep
        if returning and return_schedule['return_begin_s']+extra+1.<now<return_schedule['cup_settle_s']+extra:
            if held and not supported and height>limits['minimum_lift_m']:return_hold+=m.opt.timestep
        if now>duration-1.:
            supported_tail+=m.opt.timestep if supported else 0.
            clear_tail+=m.opt.timestep if not held else 0.
        if mount_audit and step%round(contract.get('mount_audit_period_s',.001)/m.opt.timestep)==0:
            observed=mount_audit.observe(d)
            at_port=(contract['retreat_begin_s']+extra+2.<now<return_schedule['reapproach_s']+extra) if returning else now>duration-1.
            if at_port:mount_tail.append(observed.valid and observed.object_id=='pike_reference')
        if step%round(.1/m.opt.timestep)==0:history.append([float(d.time),height,*loads.values()])
        if step%round(5./m.opt.timestep)==0:print(json.dumps(dict(replayed_seconds=float(d.time),qerror=qerror,verror=verror)),flush=True)
    displacement=float(np.linalg.norm(d.xpos[ref]-(destination if transfer and not returning else ref_initial)))
    orientation_error=float(2*np.arccos(np.clip(abs(d.xquat[ref]@quat_initial),0.,1.)))
    checks=dict(source_passed=source['passed_development_diagnostic'],complete_duration=d.time>=duration-1e-8,
        all_samples_compared=compared==len(samples),exact_positions=qerror<1e-9,exact_velocities=verror<1e-8,
        motor_limits=np.all(controls>=m.actuator_ctrlrange[:,0]-1e-12) and np.all(controls<=m.actuator_ctrlrange[:,1]+1e-12),
        joint_limits=peak['joint']<=limits['maximum_joint_excess_rad'],contact_bounds=not violations,
        reference_environment_contact_bounds=peak['reference_environment']<=limits.get('reference_environment_penetration_m',limits['other_penetration_m']),
        optical_untouched=not optical,finger_loads=max(finger_peak.values())<=limits['maximum_finger_force_n'],
        lifted=peak['lift']>limits['minimum_lift_m'],unsupported_hold=hold>limits['minimum_hold_s'],
        returned_to_cup=supported_tail>.9,released=clear_tail>.9,replacement=displacement<limits['maximum_replacement_error_m'],
        body_stable=peak['tilt']<=limits['maximum_body_tilt_rad'] and peak['drop']<=.05,
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        no_warnings=not np.any(d.warning.number),finite=np.isfinite(d.qpos).all() and np.isfinite(d.qvel).all())
    if transfer:
        if not returning:checks['returned_to_port']=checks.pop('returned_to_cup')
        checks['mounted_on_measurement_port']=bool(mount_tail) and all(mount_tail)
        checks['cover_stayed_open']=maximum_cover_angle<=contract.get('minimum_cover_open_angle_rad',-.95)
    if returning:checks['held_during_return']=return_hold>limits['minimum_hold_s']
    np.savez_compressed(out/'loads.npz',samples=np.array(history))
    result=dict(scope=__doc__,passed_independent_reference_probe=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        peaks=peak,maximum_finger_loads_n=finger_peak,optical_contacts=sorted(optical),violations=violations,
        maximum_q_error=qerror,maximum_v_error=verror,steps_replayed=len(controls),samples_compared=compared,
        hold_s=hold,supported_tail_s=supported_tail,clear_tail_s=clear_tail,replacement_error_m=displacement,
        final_orientation_error_rad=orientation_error,simulated_seconds=float(d.time),wall_seconds=time.monotonic()-begun,
        source_review_sha256=sha(run/'review.json'),source_contract_sha256=sha(run/'contract.json'),
        source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
        verifier_sha256=sha(out/Path(__file__).name),loads_sha256=sha(out/'loads.npz'),
        qualified_reference_installation=False,qualified_complete_experiment=False)
    if transfer:
        result.update(motion=contract['motion'],qualified_reference_installation=bool(all(checks.values())),
            qualified_reference_return=returning and bool(all(checks.values())),
            final_mount_audit=mount_audit.diagnostics,return_hold_s=return_hold,
            intermediate_port_audit_samples=len(mount_tail),maximum_cover_angle_rad=maximum_cover_angle)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_independent_reference_probe'] else 1)


if __name__=='__main__':main()
