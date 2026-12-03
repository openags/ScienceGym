"""Closed-loop standing diagnostic in the complete measurement scene.

The controller uses a separate own-robot model and robot proprioception/root
pose. Root pose is privileged in this diagnostic; sensor isolation and task
execution are not qualified. Only bounded native motor torques enter the plant.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from balance import Balance
from device_contact_scope import sha
from frozen_collision_plugins import load
from measurement_support_audit import InitialSupportAudit
from laboratory_actuation import LaboratoryActuation

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','controller_model','output']:p.add_argument(name,type=Path)
    p.add_argument('--external-vacuum-channel',action='store_true',
        help='Bind the declared device-owned native contact channel separately from robot motors')
    a=p.parse_args();scene,controller,out=[getattr(a,k).resolve() for k in ['scene','controller_model','output']]
    b=json.loads((scene/'binding.json').read_text());initial=json.loads((scene/'initial_state.json').read_text())
    assert sha(scene/'world.xml')==b['world_sha256'] and sha(scene/'initial_state.json')==b['initial_state_sha256']
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(controller));cd=mujoco.MjData(cm)
    d.qpos[:],d.qvel[:]=initial['qpos'],initial['qvel']
    control_steps=round(.001/m.opt.timestep);body_steps=round(.01/m.opt.timestep)
    assert cm.nu==43 and m.neq==cm.neq==0 and control_steps>=1
    actuation=LaboratoryActuation(m,cm,vacuum_contact=a.external_vacuum_channel)
    pen=None
    if a.external_vacuum_channel:
        from vacuum_pen_interface import NativeVacuumPen
        pen=NativeVacuumPen(m,contact_interface=True)
    actuation.idle_devices(d)
    assert abs(control_steps*m.opt.timestep-.001)<1e-12
    names=[cm.joint(int(j)).name for j in cm.actuator_trnid[:,0]]
    mujoco.mju_threadpool(d,4)
    def proprioception():
        for j in range(cm.njnt):
            name=cm.joint(j).name
            cd.joint(name).qpos[:]=d.joint(name).qpos
            cd.joint(name).qvel[:]=d.joint(name).qvel
        mujoco.mj_forward(cm,cd)
    proprioception();mujoco.mj_forward(m,d)
    for name in ['left_sole','right_sole','left_wrist_reference','right_wrist_reference']:
        assert np.max(abs(d.site(name).xpos-cd.site(name).xpos))<1e-9,name
    balance=Balance(cm,cd);balance.rotate_foot_constraints=True;balance.solver_backend='clarabel'
    support_audit=InitialSupportAudit(m,d,b)
    balance.com_target=cd.subtree_com[cm.body('pelvis').id].copy()
    balance.pelvis_rotation=cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations={side:cd.site(side+'_wrist_reference').xmat.reshape(3,3).copy() for side in ['left','right']}
    targets={side:cd.site(side+'_wrist_reference').xpos.copy() for side in ['left','right']}
    posture=balance.posture.copy();qa=cm.jnt_qposadr[cm.actuator_trnid[:,0]];va=cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    hands=np.array([i for i,name in enumerate(names) if '_hand_' in name])
    selector=np.eye(cm.nv)[:,va[hands]]
    robot={m.body('pelvis').id}
    for bid in range(m.nbody):
        if int(m.body_parentid[bid]) in robot:robot.add(bid)
    out.mkdir(parents=True,exist_ok=False)
    source_names=[Path(__file__).name,'balance.py','conic_balance.py','frozen_collision_plugins.py',
                  'measurement_support_audit.py','laboratory_actuation.py']
    if pen:source_names.append('vacuum_pen_interface.py')
    for name in source_names:
        shutil.copyfile(HERE/name,out/name)
    root_z=float(d.qpos[2]);rows=[];controls=[];peak_drop=peak_tilt=peak_other=peak_sole=0.
    peak_joint=0.;tail_support=[];failure=None;body_torque=np.zeros(cm.nu);peak_device_command=0.
    wall_start=time.monotonic()
    for step in range(round(3./m.opt.timestep)):
        if step%control_steps==0:
            proprioception()
            if step%body_steps==0:
                try:body_torque=balance.torque(targets=targets,posture=posture,dt=.01)
                except RuntimeError as error:failure=str(error);break
            torque=body_torque.copy()
            gravity=(cd.qfrc_bias-cd.qfrc_passive)[va]
            # Retain the source actor's inertia-aware, discrete-time motor
            # controller. A fixed 3/.08 PD destabilized tiny finger modes.
            mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            inverse=selector.T@np.linalg.solve(mass,selector)
            modes,U=np.linalg.eigh(np.linalg.inv(inverse))
            if min(modes)<=0:raise ValueError('Nonpositive own-hand inertia')
            kp=np.minimum(3.,.25*modes/.001**2)
            kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
            error=U.T@(posture[hands]-cd.qpos[qa[hands]]);speed=U.T@cd.qvel[va[hands]]
            torque[hands]=gravity[hands]+U@(kp*error-kd*speed)
            actuation.write_robot(d,np.clip(torque,cm.actuator_ctrlrange[:,0],cm.actuator_ctrlrange[:,1]))
        if pen:
            pen.update(d)
            peak_device_command=max(peak_device_command,abs(float(d.ctrl[pen.actuator])))
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        support_audit.observe(d)
        peak_drop=max(peak_drop,root_z-float(d.qpos[2]))
        R=d.body('pelvis').xmat.reshape(3,3);tilt=float(np.arccos(np.clip(R[2,2],-1,1)));peak_tilt=max(peak_tilt,tilt)
        support=0.
        for ci,c in enumerate(d.contact):
            bodies=[int(m.geom_bodyid[g]) for g in c.geom]
            if not any(bid in robot for bid in bodies):continue
            geoms=[m.geom(int(g)).name for g in c.geom]
            sole='lab_part_1515' in geoms and any('ankle_roll_link_collision' in n for n in geoms)
            if sole:
                peak_sole=max(peak_sole,-float(c.dist));f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f)
                own=1 if bodies[1] in robot else 0
                support+=(1 if own else -1)*float((c.frame.reshape(3,3).T@f[:3])[2])
            else:peak_other=max(peak_other,-float(c.dist))
        for name in names:
            j=m.joint(name);value=float(d.joint(name).qpos[0])
            peak_joint=max(peak_joint,float(j.range[0]-value),float(value-j.range[1]))
        if d.time>2.5:tail_support.append(support)
        if step%control_steps==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
        if peak_drop>.05 or peak_tilt>.2 or np.any(d.warning.number):
            failure='Standing boundary violated';break
        if step%round(.5/m.opt.timestep)==0:print('standing_seconds',round(float(d.time),4),flush=True)
    np.savez_compressed(out/'standing_trace.npz',samples=np.array(rows),motor_controls=np.array(controls),
        initial_qpos=np.array(initial['qpos']),initial_qvel=np.array(initial['qvel']))
    wall_seconds=time.monotonic()-wall_start
    support_result=support_audit.result(d)
    checks=dict(completed=failure is None and d.time>=3.-1e-9,root_height_retained=peak_drop<=.05,
        body_tilt=peak_tilt<=.2,other_contacts=peak_other<=.00002,sole_contacts=peak_sole<=.001,
        joint_limits=peak_joint<=.01,sole_support=bool(tail_support) and min(tail_support)>100.,
        no_external_forces=not (np.any(d.xfrc_applied) or np.any(d.qfrc_applied)),
        no_numerical_warnings=not np.any(d.warning.number),
        idle_device_contact_off=peak_device_command==0.)
    report=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},passed_standing_diagnostic=bool(all(checks.values())),
        world_sha256=b['world_sha256'],initial_state_sha256=b['initial_state_sha256'],controller_model_sha256=sha(controller),
        source_sha256={n:sha(out/n) for n in source_names},
        actuation_interface=actuation.describe(),maximum_device_contact_command=peak_device_command,
        trace_sha256=sha(out/'standing_trace.npz'),simulated_seconds=float(d.time),failure=failure,
        maximum_root_height_drop_m=peak_drop,maximum_body_tilt_rad=peak_tilt,maximum_other_penetration_m=peak_other,
        maximum_sole_penetration_m=peak_sole,maximum_joint_limit_excess_rad=peak_joint,
        minimum_tail_sole_support_n=min(tail_support) if tail_support else None,
        initial_object_support=support_result,wall_seconds=wall_seconds,
        passed_combined_start_diagnostic=bool(all(checks.values()) and support_result['passed_initial_support']),
        privileged_own_root_pose_used=True,sensor_isolation_qualified=False,qualified_robot_handling=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))
    raise SystemExit(0 if report['passed_combined_start_diagnostic'] else 1)


if __name__=='__main__':main()
