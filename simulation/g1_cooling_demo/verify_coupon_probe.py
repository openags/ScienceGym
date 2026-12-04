"""Independently replay a hand/tool/coupon fixture from its original state.

This replays every native integration step, including the explicitly recorded
external wrist servo forces. It grants no humanoid, perception or whole-task
qualification. It additionally checks official finger limits and actual finger
loads; the probe controller's force estimates are not acceptance evidence.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run,out=a.run.resolve(),a.output.resolve()
    source=json.loads((run/'review.json').read_text())
    assert source['world_sha256']==sha(run/'world.xml')
    assert source['component_trace_sha256']==sha(run/'component_trace.npz')
    assert source['externally_servoed_free_wrist'] and source['native_split_step']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==7 and m.neq==m.nmocap==0
    with np.load(run/'component_trace.npz') as z:
        samples=z['samples'];controls=z['motor_controls'];forces=z['external_wrist_generalized_forces']
        d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    assert controls.shape==(len(forces),m.nu) and forces.shape==(len(controls),6)
    assert np.isfinite(np.r_[controls.ravel(),forces.ravel(),samples.ravel()]).all()
    mujoco.mj_forward(m,d)
    wa=int(m.joint('probe_wrist_free').dofadr[0]);coupon=m.body('optical_witness_white').id
    initial=d.xpos[coupon].copy();slide=m.body('materials_glass_slide').id
    tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    fingers={name:{b for b in range(m.nbody) if m.body(b).name.startswith('right_hand_'+name)}
             for name in ['thumb','index','middle']}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    sample_steps={round(float(row[0])/m.opt.timestep)-1:i for i,row in enumerate(samples)}
    assert len(sample_steps)==len(samples)
    schedule=source['schedule_s'];rows=[];paint=set();peak_pen=lift_max=hold=tail_support=tail_clear=0.
    q_error=v_error=joint_excess=0.;finger_peak={n:0. for n in fingers};maximum_load_step=None
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    started=time.monotonic();compared=0
    for step,(u,external) in enumerate(zip(controls,forces)):
        t=float(d.time)
        mujoco.mj_step1(m,d);d.ctrl[:]=u;d.qfrc_applied[wa:wa+6]=external;mujoco.mj_step2(m,d)
        if step in sample_steps:
            row=samples[sample_steps[step]];compared+=1
            q_error=max(q_error,float(np.max(abs(d.qpos-row[1:1+m.nq]))))
            v_error=max(v_error,float(np.max(abs(d.qvel-row[1+m.nq:1+m.nq+m.nv]))))
        joint_excess=max(joint_excess,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        loads={name:0. for name in fingers};support=False;held=False
        for ci,c in enumerate(d.contact):
            bids=[int(m.geom_bodyid[g]) for g in c.geom]
            if coupon not in bids and not tool.intersection(bids):continue
            force=np.zeros(6);mujoco.mj_contactForce(m,d,ci,force)
            if coupon in bids:
                peak_pen=max(peak_pen,-float(c.dist))
                if force[0]>.001:
                    names=[m.geom(int(g)).name for g in c.geom]
                    if any('paint' in n for n in names):paint.add(tuple(names))
                    support|=slide in bids or 0 in bids
                    held|=bool(tool.intersection(bids))
            if tool.intersection(bids):
                for name,ids in fingers.items():
                    if ids.intersection(bids):loads[name]+=max(0.,float(force[0]))
        if max(loads.values())>max(finger_peak.values()):maximum_load_step=step
        for name in fingers:finger_peak[name]=max(finger_peak[name],loads[name])
        lift=float(d.xpos[coupon,2]-initial[2]);lift_max=max(lift_max,lift)
        if schedule['lift_end']<t<schedule['hold_end'] and lift>.005 and held and not support:hold+=m.opt.timestep
        if t>schedule['retreat_end']:
            if support:tail_support+=m.opt.timestep
            if not held:tail_clear+=m.opt.timestep
        if step%round(.1/m.opt.timestep)==0:rows.append([float(d.time),lift,*loads.values()])
        if step%round(5./m.opt.timestep)==0:
            print(json.dumps(dict(replayed_seconds=float(d.time),max_q_error=q_error,max_v_error=v_error)),flush=True)
    displacement=float(np.linalg.norm(d.xpos[coupon]-initial))
    checks=dict(source_probe_passed=source['passed_component'],all_samples_compared=compared==len(samples),
        exact_native_position_replay=q_error<1e-9,exact_native_velocity_replay=v_error<1e-8,
        native_motor_limits=bool(np.all(controls>=m.actuator_ctrlrange[:,0]-1e-12) and
                                 np.all(controls<=m.actuator_ctrlrange[:,1]+1e-12)),
        official_finger_joint_limits=joint_excess<=.01,actual_finger_loads=max(finger_peak.values())<=4.,
        coupon_lifted=lift_max>.005,unsupported_tool_hold=hold>1.,coupon_contact_bound=peak_pen<=.00002,
        paint_untouched=not paint,returned_to_support=tail_support>.9,released_clear_of_tool=tail_clear>.9,
        final_position=displacement<.001,finite=bool(np.isfinite(d.qpos).all()),
        no_numerical_warnings=not np.any(d.warning.number),complete_duration=d.time>=schedule['end']-1e-8)
    np.savez_compressed(out/'contact_loads.npz',samples=np.array(rows))
    report=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},
        passed_independent_component=bool(all(checks.values())),source_review_sha256=sha(run/'review.json'),
        source_model_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'component_trace.npz'),
        verifier_sha256=sha(out/Path(__file__).name),loads_sha256=sha(out/'contact_loads.npz'),
        steps_replayed=len(controls),samples_compared=compared,simulated_seconds=float(d.time),
        maximum_replay_q_error=q_error,maximum_replay_v_error=v_error,
        maximum_coupon_penetration_m=peak_pen,maximum_coupon_lift_m=lift_max,
        unsupported_tool_hold_s=hold,final_supported_s=tail_support,final_tool_clear_s=tail_clear,
        maximum_finger_load_n=finger_peak,maximum_finger_load_step=maximum_load_step,
        maximum_joint_limit_excess_rad=joint_excess,final_coupon_displacement_m=displacement,
        painted_contacts=sorted(paint),wall_seconds=time.monotonic()-started,
        fixture_external_wrist_forces_replayed=True,qualified_humanoid_manipulation=False,
        qualified_reacquisition=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_independent_component'] else 1)


if __name__=='__main__':main()
