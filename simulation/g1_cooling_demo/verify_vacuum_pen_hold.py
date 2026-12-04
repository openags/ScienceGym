"""Independently replay the motor-driven Dex3 / passive-pen fixture.

Checks every native step, including actual support transfer, source hand motor
limits and unintended contact. The externally mounted wrist fixture remains
explicit; a pass grants no whole-G1 or complete-experiment qualification.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();source=args.source.resolve();out=args.output.resolve()
    original=json.loads((source/'review.json').read_text())
    assert original['world_sha256']==sha(source/'world.xml') and original['trace_sha256']==sha(source/'trace.npz')
    assert original['source_sha256']==sha(source/'probe_vacuum_pen_hold.py')
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
    with np.load(source/'trace.npz') as z:
        controls=z['motor_controls'];samples=z['samples'];d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    mujoco.mj_forward(m,d)
    urdf=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    specs={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    motors=[i for i,j in enumerate(m.actuator_trnid[:,0]) if '_hand_' in m.joint(int(j)).name]
    names=[m.joint(int(m.actuator_trnid[i,0])).name for i in motors]
    joints=m.actuator_trnid[motors,0];qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints]
    maximum_speed=np.zeros(len(motors));maximum_effort=np.zeros(len(motors));maximum_range=0.
    pen=m.body('vacuum_pen').id;pen_bodies={pen,m.body('vacuum_pen_button').id,m.body('vacuum_pen_lip').id}
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    supports={g for g in range(m.ngeom) if m.geom(g).name=='test_support_plane' or m.geom(g).name.startswith('authored_support_')}
    pen_mass=sum(m.body_mass[list(pen_bodies)])
    force=np.zeros(6);held=released=0.;external=False;comparisons=0;relative_initial=None;violations=[]
    peaks=dict(q_error=0.,v_error=0.,clock_error_s=0.,grip_penetration_m=0.,other_penetration_m=0.,
        finger_force_n=0.,held_pen_drift_m=0.)
    for step,command in enumerate(controls):
        t=float(d.time);d.ctrl[:]=command;mujoco.mj_step(m,d)
        if step%10==0:
            row=samples[comparisons];comparisons+=1
            peaks['q_error']=max(peaks['q_error'],float(np.max(abs(d.qpos-row[1:1+m.nq]))))
            peaks['v_error']=max(peaks['v_error'],float(np.max(abs(d.qvel-row[1+m.nq:]))))
            peaks['clock_error_s']=max(peaks['clock_error_s'],abs(float(d.time)-row[0]))
        maximum_speed=np.maximum(maximum_speed,abs(d.qvel[va]));maximum_effort=np.maximum(maximum_effort,abs(d.actuator_force[motors]))
        maximum_range=max(maximum_range,max(max(float(specs[n]['lower'])-q,q-float(specs[n]['upper'])) for n,q in zip(names,d.qpos[qa])))
        loads={b:0. for b in fingers};support=0.;other_support=False
        for ci,c in enumerate(d.contact):
            gs=list(map(int,c.geom));bs=set(map(int,m.geom_bodyid[gs]));mujoco.mj_contactForce(m,d,ci,force)
            intended=bool(bs&pen_bodies) and bool(bs&fingers)
            key='grip_penetration_m' if intended else 'other_penetration_m'
            peaks[key]=max(peaks[key],-float(c.dist))
            bound=.00025 if intended else .00002
            if c.dist < -bound and len(violations)<10:
                violations.append(dict(time_s=float(d.time),parts=[m.geom(g).name for g in gs],penetration_m=-float(c.dist)))
            if intended:
                for b in bs&fingers:loads[b]+=max(0.,float(force[0]))
            if bs&pen_bodies and supports.intersection(gs):
                sign=1. if int(m.geom_bodyid[gs[1]]) in pen_bodies else -1.
                support+=sign*float((c.frame.reshape(3,3).T@force[:3])[2])
            elif bs&pen_bodies and not intended and force[0]>.001:other_support=True
        peaks['finger_force_n']=max(peaks['finger_force_n'],max(loads.values()))
        if 2.5<=t<4.:
            wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.xpos[pen]-wrist.xpos)
            if relative_initial is None:relative_initial=relative.copy()
            peaks['held_pen_drift_m']=max(peaks['held_pen_drift_m'],float(np.linalg.norm(relative-relative_initial)))
            if min(loads.values())>.05 and support<.001 and not other_support and d.xpos[pen,2]>.015:held+=m.opt.timestep
        if t>7. and support>.8*pen_mass*9.81 and max(loads.values())<.001 and not other_support:released+=m.opt.timestep
        external|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
    motor_rows=[dict(joint=n,maximum_speed_rad_s=float(speed),speed_limit_rad_s=float(specs[n]['velocity']),
        maximum_effort_nm=float(effort),effort_limit_nm=float(specs[n]['effort'])) for n,speed,effort in zip(names,maximum_speed,maximum_effort)]
    checks=dict(source_completed=original['passed_component'] is True,
        every_native_command_replayed=len(controls)==80000 and comparisons==len(samples)==8000,
        exact_state_replay=peaks['q_error']<1e-10 and peaks['v_error']<1e-10,
        continuous_clock=peaks['clock_error_s']<1e-10 and abs(float(d.time)-8.)<1e-8,
        passive_pen_no_attachment=m.neq==m.nmocap==0,
        no_suction_or_pen_actuator=m.nu==8 and not any(m.actuator_trntype==mujoco.mjtTrn.mjTRN_BODY),
        three_finger_lift=held>1.49,passive_support_after_release=released>.99,
        held_drift=peaks['held_pen_drift_m']<.002,contact_bounds=not violations,
        finger_force=peaks['finger_force_n']<=4.,source_joint_ranges=maximum_range<=.01,
        source_motor_limits=len(motors)==7 and all(r['maximum_speed_rad_s']<=r['speed_limit_rad_s']+.001 and
            r['maximum_effort_nm']<=r['effort_limit_nm']+1e-8 for r in motor_rows),
        no_external_forces=not external,no_numerical_warning=not np.any(d.warning.number))
    result=dict(scope=__doc__,passed_independent_component=all(checks.values()),checks=checks,peaks=peaks,
        held_s=held,released_s=released,motor_limits=motor_rows,violations=violations,
        native_steps=len(controls),states_compared=comparisons,source_review_sha256=sha(source/'review.json'),
        source_trace_sha256=sha(source/'trace.npz'),source_world_sha256=sha(source/'world.xml'),
        source_urdf_sha256=sha(urdf),verifier_sha256=sha(Path(__file__)),
        full_g1_execution=False,button_operation=False,selected_demo_changed=False,qualified_complete_experiment=False)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_independent_component'] else 1)


if __name__=='__main__':main()
