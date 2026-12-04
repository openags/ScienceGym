"""Run opening, an online motor-driven handoff, and closing in one native plant.

Opening can use the live own-state controller or a declared recorded-control
prefix. Handoff and closing use own-robot feedback and authored geometry. The
plant is initialized once and never reset at phase changes. This is a continuous
development diagnostic, not a visual-policy episode or the complete experiment.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation,Slerp

from balance import Balance
from dex3_ftir_hand import Dex3PointingHand
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def smooth(x):
    u=np.clip(x,0.,1.);return u*u*(3-2*u)


class ClosingSequenceController:
    """Own-robot state only; no plant body poses or contact observations."""
    def __init__(self,model,bridge_robot_q,bridge_times,screen_robot_q,screen,closing_contract):
        self.m=model;self.d=mujoco.MjData(model);self.reference=mujoco.MjData(model)
        self.bridge=bridge_robot_q;self.bridge_times=bridge_times;self.bridge_duration=float(bridge_times[-1])+1.
        self.screen_q=screen_robot_q;self.screen=screen;self.cc=closing_contract
        self.hand=Dex3PointingHand(model,screen['pointing_posture'])
        self.local=self.hand.pad_origin+self.hand.pad_rotation@np.array(closing_contract['candidate']['feature']['point_m'])
        self.names=[model.joint(int(j)).name for j in model.actuator_trnid[:,0]]
        self.qa=model.jnt_qposadr[model.actuator_trnid[:,0]];self.va=model.jnt_dofadr[model.actuator_trnid[:,0]]
        self.hands=np.array([i for i,n in enumerate(self.names) if '_hand_' in n])
        self.selector=np.eye(model.nv)[:,self.va[self.hands]]
        self.times=np.linspace(0.,1.,len(screen_robot_q));rotations=[];left=[];left_rot=[]
        for q in screen_robot_q:
            self.reference.qpos[:]=q;mujoco.mj_kinematics(model,self.reference)
            rotations.append(self.reference.site('right_wrist_reference').xmat.reshape(3,3).copy())
            left.append(self.reference.site('left_wrist_reference').xpos.copy())
            left_rot.append(self.reference.site('left_wrist_reference').xmat.reshape(3,3).copy())
        self.rotations=Slerp(self.times,Rotation.from_matrix(np.array(rotations)))
        self.left=np.array(left);self.left_rotations=Slerp(self.times,Rotation.from_matrix(np.array(left_rot)))
        self.start_posture=bridge_robot_q[-1,self.qa].copy();self.body_torque=np.zeros(model.nu)
        self.balance=None;self.tick=0

    def closing_command(self,t):
        progress=float(smooth((t-5.)/self.cc['opening_duration_s']))
        angle=-np.deg2rad(self.screen['maximum_angle_deg'])*(1-progress)
        clearance=.02*(1-smooth((t-1.)/3.))-.001*smooth(t-4.)+.021*smooth((t-13.)/2.)
        normal=np.array([0.,0.,1.]);R=self.rotations(progress).as_matrix()
        pivot=np.array(self.screen['hinge_pivot_work_m'])
        center=np.array(self.screen['closed_surface_point_work_m'])
        bar=pivot+Rotation.from_rotvec([0.,-angle,0.]).apply(center-pivot)
        pos=bar+normal*(self.screen['surface_radius_m']+clearance)-R@self.local
        required=(.3-.2674793709912652*np.cos(angle))/(.28*max(.2,np.cos(angle)))+.25
        force=min(self.cc['push_force_n'],max(0.,required))*smooth(t-4.)*(1-smooth((t-13.)/2.))
        posture=np.array([np.interp(progress,self.times,self.screen_q[:,j]) for j in self.qa])
        posture=self.start_posture+smooth((t-1.)/3.)*(posture-self.start_posture)
        left=np.array([np.interp(progress,self.times,self.left[:,j]) for j in range(3)])
        return pos,R,force,posture,left,self.left_rotations(progress).as_matrix()

    def torque(self,q,v,t):
        m,d=self.m,self.d;d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d)
        if self.balance is None:
            self.balance=Balance(m,d);self.balance.rotate_foot_constraints=True;self.balance.solver_backend='clarabel'
            self.balance.com_target=d.subtree_com[m.body('pelvis').id].copy()
            self.balance.pelvis_rotation=d.body('pelvis').xmat.reshape(3,3).copy()
            self.balance.palm_rotations={s:d.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
        velocities=angular=None;surface_forces=[];hand_load=np.zeros(len(self.hands))
        if t<self.bridge_duration:
            reference=np.array([np.interp(t,self.bridge_times,self.bridge[:,j]) for j in range(m.nq)])
            # The bridge has a fixed root quaternion; only selected hinge joints vary.
            self.reference.qpos[:]=reference;mujoco.mj_kinematics(m,self.reference)
            posture=reference[self.qa]
            targets={s:self.reference.site(s+'_wrist_reference').xpos.copy() for s in ['left','right']}
            rotations={s:self.reference.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
        else:
            now=t-self.bridge_duration
            pos,R,force,posture,left,left_R=self.closing_command(now)
            wrist=d.site('right_wrist_reference');surface=self.hand.observed_contact_point(d,self.local)
            observed_local=wrist.xmat.reshape(3,3).T@(surface-wrist.xpos)
            correction=R@self.local-wrist.xmat.reshape(3,3)@observed_local
            correction*=min(1.,.03/max(np.linalg.norm(correction),1e-12));pos+=correction
            vector=np.array([0.,0.,-force])
            surface_forces=[dict(body=self.hand.body_name,point=surface,force=vector)]
            jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv))
            mujoco.mj_jac(m,d,jp,jr,surface,m.body(self.hand.body_name).id)
            hand_load=jp[:,self.va[self.hands]].T@vector
            nominal=self.closing_command(now);future=self.closing_command(now+.0001)
            velocities={'right':(future[0]-nominal[0])/.0001}
            angular={'right':Rotation.from_matrix(future[1]@R.T).as_rotvec()/.0001}
            targets=dict(left=left,right=pos);rotations=dict(left=left_R,right=R)
        if self.tick%10==0:
            self.balance.palm_rotations=rotations
            self.body_torque=self.balance.torque(targets=targets,posture=posture,dt=.01,
                surface_forces=surface_forces,target_velocities=velocities,palm_angular_velocities=angular)
        mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
        modes,U=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        if min(modes)<=0:raise ValueError('Nonpositive hand inertia')
        kp=np.minimum(3.,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
        torque=self.body_torque.copy()
        torque[self.hands]=(d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+hand_load+U@(
            kp*(U.T@(posture[self.hands]-d.qpos[self.qa[self.hands]]))-kd*(U.T@d.qvel[self.va[self.hands]]))
        self.tick+=1
        return np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['opening','closing','handoff','screen','robot_model','output']:p.add_argument(n,type=Path)
    p.add_argument('--live-opening-screen',type=Path,
        help='Run the opening controller live from own robot state instead of replaying its source motor commands')
    a=p.parse_args();opening,closing,handoff,screen,robot_path,out=[getattr(a,n).resolve() for n in
        ['opening','closing','handoff','screen','robot_model','output']]
    oc=json.loads((opening/'contract.json').read_text());cc=json.loads((closing/'contract.json').read_text())
    hr=json.loads((handoff/'review.json').read_text());sr=json.loads((screen/'review.json').read_text())
    assert hr['passed_geometry'] and hr['path_sha256']==sha(handoff/'path.npz')
    assert hr['source_opening_contract_sha256']==sha(opening/'contract.json')
    assert hr['source_closing_contract_sha256']==sha(closing/'contract.json')
    assert cc['screen_review_sha256']==sha(screen/'review.json')
    assert sr['paths_sha256']==sha(screen/'authored_paths.npz')
    assert oc['world_sha256']==cc['world_sha256']==sha(opening/'world.xml')
    assert oc['robot_model_sha256']==cc['robot_model_sha256']==sha(robot_path)
    assert oc['physics_timestep_s']==cc['physics_timestep_s']==.0005
    load(oc['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(opening/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot_path))
    with np.load(opening/'trace.npz') as z:
        prefix=z['motor_controls'].copy();initial_q=z['initial_qpos'].copy();initial_v=z['initial_qvel'].copy()
        prefix_samples=z['samples'].copy()
    assert sha(opening/'trace.npz')==hr['source_opening_trace_sha256']
    with np.load(handoff/'path.npz') as z:bridge=z['qpos'].copy()
    with np.load(screen/'authored_paths.npz') as z:screen_path=z[str(cc['candidate']['candidate'])].copy()
    qmap=[];vmap=[]
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.joint(j).type==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
        vmap.extend(range(source.dofadr[0],source.dofadr[0]+(6 if width==7 else 1)))
    assert len(qmap)==cm.nq and len(vmap)==cm.nv
    bridge_robot=bridge[:,qmap];screen_robot=screen_path[:,qmap]
    opening_controller=None
    if a.live_opening_screen:
        from cover_opening_controller import CoverOpeningController
        live=a.live_opening_screen.resolve();live_screen=json.loads((live/'review.json').read_text())
        assert sha(live/'review.json')==oc['screen_review_sha256']
        assert live_screen['paths_sha256']==sha(live/'authored_paths.npz')
        with np.load(live/'authored_paths.npz') as z:live_path=z[str(oc['candidate']['candidate'])][:,qmap].copy()
        opening_controller=CoverOpeningController(cm,initial_q[qmap],live_path,live_screen,oc)
    increments=np.maximum(np.max(abs(np.diff(bridge_robot[:,7:],axis=0)),axis=1)/.15,.02)
    bridge_times=np.r_[0.,np.cumsum(increments)]
    # Pinned source hinge geometry is authoring input, never live plant feedback.
    authored=mujoco.MjData(m);authored.qpos[:]=screen_path[0];mujoco.mj_kinematics(m,authored)
    sr=dict(sr,hinge_pivot_work_m=authored.xanchor[m.joint('nicolet_cover_hinge').id].tolist())
    controller=ClosingSequenceController(cm,bridge_robot,bridge_times,screen_robot,sr,cc)
    prefix_seconds=len(prefix)*m.opt.timestep
    steps=len(prefix)+round((controller.bridge_duration+17.)/m.opt.timestep);duration=steps*m.opt.timestep
    d.qpos[:]=initial_q;d.qvel[:]=initial_v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    assert m.nu==43 and m.neq==m.nmocap==0
    bodies={m.body('pelvis').id}
    for body in range(m.nbody):
        if int(m.body_parentid[body]) in bodies:bodies.add(body)
    robot=np.isin(m.geom_bodyid,list(bodies));names=[m.geom(g).name for g in range(m.ngeom)]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    interfaces={m.geom(x['geom']).id for x in oc['intended_source_parts']}
    fingers={m.body(n).id for n in oc['lifting_finger_bodies']}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(opening/'world.xml',out/'world.xml')
    modules=[Path(__file__).name,'balance.py','conic_balance.py','dex3_ftir_hand.py','robot_source_meshes.py','frozen_collision_plugins.py']
    if opening_controller is not None:modules+=['cover_opening_controller.py','ftir_hand.py']
    for name in modules:shutil.copyfile(HERE/name,out/name)
    thresholds=dict(cc['thresholds'])
    contract=dict(scope=__doc__,motion='opening_bridge_closing',world_sha256=sha(out/'world.xml'),
        source_opening_contract_sha256=sha(opening/'contract.json'),source_closing_contract_sha256=sha(closing/'contract.json'),
        source_handoff_sha256=sha(handoff/'review.json'),source_screen_sha256=sha(screen/'review.json'),
        robot_model_sha256=sha(robot_path),source_sha256={n:sha(out/n) for n in modules},
        collision_plugins=oc['collision_plugins'],initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        thresholds=thresholds,intended_source_parts=oc['intended_source_parts'],lifting_finger_bodies=oc['lifting_finger_bodies'],
        physics_timestep_s=m.opt.timestep,planned_duration_s=duration,prefix_duration_s=prefix_seconds,
        bridge_duration_s=controller.bridge_duration,maximum_bridge_joint_speed_rad_s=.15,
        controller_inputs='Own robot qpos/qvel including privileged root; preauthored paths and hinge geometry',
        opening_prefix_replayed_controls=opening_controller is None,
        all_phases_live_own_state_control=opening_controller is not None,
        plant_state_resets_after_initialization=0,
        qualified_fresh_visual_policy_episode=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    peaks=dict(other=0.,intended=0.,sole=0.,load=0.,joint=0.,tilt=0.,drop=0.,opening=0.)
    rows=[];controls=[];phases=[];violations=[];tail=[];boundaries=[];force=np.zeros(6)
    failure=None;started=time.monotonic();prefix_error=0.;boundary_phase=-1
    compare={round(r[0]/m.opt.timestep)-1:r for r in prefix_samples}
    for step in range(steps):
        phase=0 if step<len(prefix) else 1 if d.time<prefix_seconds+controller.bridge_duration else 2
        if phase!=boundary_phase:
            boundaries.append(dict(phase=phase,time_s=float(d.time),state_sha256=hashlib.sha256(np.r_[d.qpos,d.qvel].tobytes()).hexdigest()))
            boundary_phase=phase
        if phase==0 and opening_controller is None:d.ctrl[:]=prefix[step]
        elif step%2==0:
            active=opening_controller if phase==0 else controller
            relative_time=float(d.time) if phase==0 else float(d.time)-prefix_seconds
            try:d.ctrl[:]=active.torque(d.qpos[qmap].copy(),d.qvel[vmap].copy(),relative_time)
            except RuntimeError as error:failure=str(error);break
        controls.append(d.ctrl.copy());phases.append(phase);mujoco.mj_step(m,d)
        if step in compare:
            expected=compare[step];prefix_error=max(prefix_error,float(np.max(abs(np.r_[d.qpos,d.qvel]-expected[1:]))))
        load_n=0.;touching=False
        for ci in np.flatnonzero(np.any(robot[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];geoms=tuple(map(int,contact.geom));parts=[names[g] for g in geoms]
            body_ids=set(map(int,m.geom_bodyid[list(geoms)]))
            sole=bool(floors.intersection(geoms)) and any('ankle_roll_link_collision' in n for n in parts)
            intended=bool(interfaces.intersection(geoms)) and bool(fingers.intersection(body_ids))
            kind='sole' if sole else 'intended' if intended else 'other';peaks[kind]=max(peaks[kind],-float(contact.dist))
            bound=.001 if sole else .00025 if intended else .00002
            if contact.dist<-bound and len(violations)<10:violations.append(dict(time_s=float(d.time),phase=phase,parts=parts,depth_m=-float(contact.dist),bound_m=bound))
            mujoco.mj_contactForce(m,d,int(ci),force)
            if intended:load_n+=max(0.,float(force[0]))
            touching|=not sole and force[0]>.01
        angle=float(d.joint('nicolet_cover_hinge').qpos[0]);peaks['opening']=max(peaks['opening'],-angle)
        peaks['load']=max(peaks['load'],load_n)
        values=d.qpos[qa];peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-values,values-ranges[:,1]))))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],initial_q[2]-float(d.qpos[2]))
        if d.time>=duration-1.:tail.append((angle,not touching))
        if step%2==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
        if violations or load_n>4. or peaks['joint']>.01 or peaks['tilt']>.2 or peaks['drop']>.05 or np.any(d.warning.number):
            failure='Private evaluator stopped a boundary violation';break
        if step%4000==0:print(json.dumps(dict(time_s=float(d.time),phase=phase,cover_rad=angle,load_n=load_n)),flush=True)
    np.savez_compressed(out/'trace.npz',samples=np.array(rows),motor_controls=np.array(controls),
        initial_qpos=initial_q,initial_qvel=initial_v,phases=np.array(phases,dtype=np.int8))
    checks=dict(completed=failure is None and d.time>=duration-1e-8,
        all_phases=len(boundaries)==3,opened=peaks['opening']>=.9,
        closed_after_release=bool(tail) and all(abs(x)<=.03 and clear for x,clear in tail),
        contacts=not violations,load=peaks['load']<=4.,joint_limits=peaks['joint']<=.01,
        body_stable=peaks['tilt']<=.2 and peaks['drop']<=.05,
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        no_warnings=not np.any(d.warning.number))
    if opening_controller is None:checks['prefix_exact']=prefix_error<1e-8
    report=dict(scope=__doc__,passed_development_diagnostic=bool(all(checks.values())),
        checks={k:bool(v) for k,v in checks.items()},failure=failure,peaks=peaks,violations=violations,
        boundaries=boundaries,prefix_maximum_state_error=prefix_error,final_cover_angle_rad=angle,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        all_phases_live_own_state_control=opening_controller is not None,
        qualified_fresh_visual_policy_episode=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
