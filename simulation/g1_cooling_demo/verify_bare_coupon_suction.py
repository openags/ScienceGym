"""Replay the external suction fixture with independent native contact checks.

The component's fixture is not a robot or a validated commercial asset. This
replay checks its recorded finite motor/contact forces, lift, physical support
after release, and the disabled-suction counterfactual without executing the
source controller. It does not qualify a selected-demo specimen operation.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args();source=args.source.resolve();out=args.output.resolve()
    report=json.loads((source/'review.json').read_text())
    for file,key in [('world.xml','world_sha256'),('trace.npz','trace_sha256'),
                     ('probe_bare_coupon_suction.py','source_sha256')]:
        if sha(source/file)!=report[key]:raise ValueError('Source changed: '+file)
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
    with np.load(source/'trace.npz') as trace:
        controls=trace['motor_controls'];samples=trace['samples'];device=trace['device_state']
        d.qpos[:]=trace['initial_qpos'];d.qvel[:]=trace['initial_qvel']
    assert m.neq==m.nmocap==m.nplugin==0 and m.nu==2 and m.opt.timestep==.0001
    assert controls.shape==(65000,2) and samples.shape==(6500,1+m.nq+m.nv)
    assert np.all(np.isfinite(controls)) and np.all(np.isfinite(samples))
    assert np.all(np.abs(controls[:,0])<=2.) and np.all(np.isin(controls[:,1],[0.,1.]))
    mujoco.mj_forward(m,d)
    specimen=m.body('optical_witness_white').id;lip=m.body('cup_contact_lip').id
    panel=m.body('installed_pike_panel_source_frame').id
    paint=np.array(['paint' in m.geom(g).name for g in range(m.ngeom)])
    start_z=float(d.xpos[specimen,2]);weight=float(m.body_mass[specimen])*9.81
    force=np.zeros(6);held=0.;released=0.;peaks=dict(q_error=0.,v_error=0.,time_error_s=0.,
        specimen_penetration_m=0.,lip_penetration_m=0.,lift_m=0.,adhesion_n=0.)
    bad_contact=False;invalid_activation=False;external_force=False;device_mismatches=0
    native_steps=0;comparisons=0
    for step,command in enumerate(controls):
        t=float(d.time)
        gs=d.contact.geom;bs=m.geom_bodyid[gs]
        touching=(d.contact.dist<=0.)&np.any(bs==lip,axis=1)
        seal_ids=gs[touching][bs[touching]==lip]
        sealed=len(np.unique(seal_ids))>=6 and np.all(np.any(bs[touching]==specimen,axis=1)) and not np.any(paint[gs[touching]])
        pressed=.4<=t<1.5 or 4.3<=t<5.6
        invalid_activation|=bool(command[1]>0 and (pressed or not sealed))
        if step%10==0:
            device_mismatches+=int(not np.array_equal(device[step//10],[pressed,sealed,command[1]]))
        d.ctrl[:]=command;mujoco.mj_step(m,d);native_steps+=1
        external_force|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
        if step%10==0:
            row=samples[step//10];comparisons+=1
            peaks['q_error']=max(peaks['q_error'],float(np.max(np.abs(d.qpos-row[1:1+m.nq]))))
            peaks['v_error']=max(peaks['v_error'],float(np.max(np.abs(d.qvel-row[1+m.nq:]))))
            peaks['time_error_s']=max(peaks['time_error_s'],abs(float(d.time)-row[0]))
        gs=d.contact.geom;bs=m.geom_bodyid[gs];depth=-d.contact.dist
        specimen_contacts=np.any(bs==specimen,axis=1);lip_contacts=np.any(bs==lip,axis=1)
        peaks['specimen_penetration_m']=max(peaks['specimen_penetration_m'],float(np.max(depth[specimen_contacts],initial=0.)))
        peaks['lip_penetration_m']=max(peaks['lip_penetration_m'],float(np.max(depth[lip_contacts],initial=0.)))
        bad_contact|=bool(np.any(paint[gs[lip_contacts]]))
        lift=float(d.xpos[specimen,2])-start_z
        peaks['lift_m']=max(peaks['lift_m'],lift)
        peaks['adhesion_n']=max(peaks['adhesion_n'],abs(float(d.actuator_force[1])))
        if 2.7<=t<3.2 and lift>.012 and command[1]>0 and np.any(lip_contacts&specimen_contacts):
            held+=m.opt.timestep
        if t>5.6:
            support=0.
            for index in np.flatnonzero(specimen_contacts&np.any(bs==panel,axis=1)):
                mujoco.mj_contactForce(m,d,int(index),force)
                support+=max(0.,float(force[0]))
            speed=float(np.linalg.norm(d.qvel[:6]))
            if support>=.8*weight and abs(lift)<.0002 and speed<.005 and command[1]==0 and not np.any(lip_contacts&specimen_contacts):
                released+=m.opt.timestep
    disabled=report['disable_suction']
    checks=dict(source_completed=report['passed_component'] is True,
        exact_native_state_replay=peaks['q_error']<1e-10 and peaks['v_error']<1e-10,
        continuous_clock=peaks['time_error_s']<1e-10 and abs(d.time-6.5)<1e-8,
        all_native_commands_replayed=native_steps==65000 and comparisons==6500,
        no_pose_attachment=m.neq==m.nmocap==0,no_external_forces=not external_force,
        finite_adhesion=peaks['adhesion_n']<=report['adhesion_force_n']+1e-12,
        suction_requires_seal_and_button_release=not invalid_activation,
        recorded_device_state_matches_native_contacts=device_mismatches==0,
        cup_never_touches_paint=not bad_contact,
        physical_port_support_after_release=released>.8,
        contact_bounds=max(peaks['specimen_penetration_m'],peaks['lip_penetration_m'])<=.00002,
        no_numerical_warning=not np.any(d.warning.number))
    if disabled:checks['disabled_suction_cannot_lift']=peaks['lift_m']<.001 and peaks['adhesion_n']==0.
    else:checks['coupon_held_above_port']=held>.49
    result=dict(scope=__doc__,passed_independent_component=all(checks.values()),checks=checks,
        simulated_seconds=float(d.time),native_steps=native_steps,states_compared=comparisons,
        peaks=peaks,held_s=held,passively_supported_after_release_s=released,
        source_review_sha256=sha(source/'review.json'),source_trace_sha256=sha(source/'trace.npz'),
        source_world_sha256=sha(source/'world.xml'),verifier_sha256=sha(Path(__file__)),
        force_is_calibrated=False,robot_execution=False,selected_demo_changed=False,
        qualified_complete_experiment=False)
    out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_independent_component'] else 1)


if __name__=='__main__':main()
