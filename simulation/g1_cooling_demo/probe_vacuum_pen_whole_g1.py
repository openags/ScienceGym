"""Development transfer of native pen grasp from wrist fixture to free G1.

The robot starts standing with its open fingers near a passively supported pen
in the original laboratory. This is an explicitly staged motor-control test;
own-root truth is used for balance. There is no wrist fixture, object attachment,
scene reset after initialization, robot base wrench, suction or device-internal
simulation. It does not qualify navigation, visual acquisition or a full task.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from balance import Balance
from device_contact_scope import sha
from fit_reference_grasp import NAMES
from probe_vacuum_pen_hold import smooth
from held_pen_kinematics import estimate_pen_in_wrist
from laboratory_actuation import LaboratoryActuation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','port','fixture','robot','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--pen-position',nargs=3,type=float,default=[6.28125,-4.65,.885])
    parser.add_argument('--base-xy',nargs=2,type=float,default=[5.8,-4.45])
    parser.add_argument('--duration',type=float,default=8.)
    parser.add_argument('--grip-normal-max',type=float,default=2.)
    parser.add_argument('--wrist-velocity-feedforward',action='store_true')
    parser.add_argument('--carrying-normal-max',type=float,help='Increase grip only during the declared lift/hold, then relax before support transfer')
    parser.add_argument('--lift-height',type=float,default=.02,help='Lift far enough to withdraw the physical probe from its support bore')
    parser.add_argument('--encoder-realign-return',action='store_true',help='Estimate the acquired pen frame from own finger encoders and align it before a slower return')
    parser.add_argument('--wrist-rotation-integral',action='store_true',help='Bounded own-wrist orientation integral; no object-pose feedback')
    parser.add_argument('--existing-apparatus-rest',action='store_true',
        help='Use the declared pen pose and free rest already in the candidate scene; only the robot is staged')
    args=parser.parse_args();scene,port,fixture,robot,out=[getattr(args,n).resolve() for n in ['scene','port','fixture','robot','output']]
    total_duration=10. if args.encoder_realign_return else 8.
    if args.encoder_realign_return and args.duration==8.:args.duration=total_duration
    if not 0.<args.duration<=total_duration:parser.error('Invalid diagnostic duration')
    if not 1.<=args.grip_normal_max<=3.:parser.error('Declared normal-force target must be in [1, 3] N')
    if args.carrying_normal_max is not None and not args.grip_normal_max<=args.carrying_normal_max<=3.:
        parser.error('Carrying force target must be at least the initial target and at most 3 N')
    if not .02<=args.lift_height<=.06:parser.error('Diagnostic lift must be between 20 and 60 mm')
    fr=json.loads((fixture/'review.json').read_text());assert fr['passed_component'] and fr['wrist_fixture']
    gr=json.loads((Path(__file__).parent/'analysis/measurement_vacuum_pen_grasp_02/review.json').read_text())
    assert fr['source_grasp_sha256']==sha(Path(__file__).parent/'analysis/measurement_vacuum_pen_grasp_02/review.json')
    proposal=gr['candidates'][fr['candidate']]
    xml=ET.parse(port/'world.xml').getroot();fx=ET.parse(fixture/'world.xml').getroot()
    if not args.existing_apparatus_rest:xml.find('option').set('timestep','.0001')
    contacts=xml.find('contact')
    for pair in fx.findall('contact/pair'):
        name=pair.get('geom1');finger=name.removeprefix('hand_contact_')
        surfaces=[g for g in xml.findall(f".//body[@name='{finger}']/geom") if g.get('contype','1')!='0']
        assert len(surfaces)==1
        node=deepcopy(pair);node.set('geom1',surfaces[0].get('name'));contacts.append(node)
    origin=np.array(args.pen_position);pr=Rotation.from_euler('z',-90,degrees=True).as_matrix()
    if args.existing_apparatus_rest:
        if scene!=port:raise ValueError('Existing apparatus must use the same scene and port source')
        candidate=json.loads((scene/'review.json').read_text())
        assert candidate['passed_composition'] and candidate['passive_support_passed']
        assert candidate['world_sha256']==sha(scene/'world.xml')
        assert candidate['initial_state_sha256']==sha(scene/'initial_state.json')
        assert xml.find(".//body[@name='pen_parking_rest']/freejoint") is not None
    else:
        support=ET.SubElement(xml.find('worldbody'),'body',name='candidate_pen_support',pos=' '.join(map(str,origin)),
            quat=' '.join(map(str,Rotation.from_matrix(pr).as_quat(scalar_first=True))))
        for mesh in fx.findall('asset/mesh'):
            if mesh.get('name','').startswith('authored_support_'):xml.find('asset').append(deepcopy(mesh))
        for geom in fx.findall('worldbody/geom'):
            if geom.get('name','').startswith('authored_support_'):support.append(deepcopy(geom))
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    for name in [Path(__file__).name,'balance.py','conic_balance.py','probe_vacuum_pen_hold.py','held_pen_kinematics.py','laboratory_actuation.py']:
        (out/name).write_bytes((Path(__file__).parent/name).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
    sm=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));initial=json.loads((scene/'initial_state.json').read_text())
    sd=mujoco.MjData(sm);sd.qpos[:]=initial['qpos'];sd.qvel[:]=initial['qvel']
    for j in range(sm.njnt):
        width=7 if sm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        d.joint(sm.joint(j).name).qpos[:]=initial['qpos'][sm.jnt_qposadr[j]:sm.jnt_qposadr[j]+width]
        if args.existing_apparatus_rest:d.joint(sm.joint(j).name).qvel[:]=sd.joint(j).qvel
    d.qpos[:2]=args.base_xy;d.qpos[3:7]=[1.,0.,0.,0.]
    if args.existing_apparatus_rest:
        mujoco.mj_kinematics(m,d)
        origin=d.body('vacuum_pen').xpos.copy();pr=d.body('vacuum_pen').xmat.reshape(3,3).copy()
    else:d.joint('vacuum_pen_free').qpos[:]=np.r_[origin,Rotation.from_matrix(pr).as_quat(scalar_first=True)]
    for n,v in proposal['q'].items():d.joint(n).qpos[0]=v
    def own_state():
        for j in range(cm.njnt):
            n=cm.joint(j).name;cd.joint(n).qpos[:]=d.joint(n).qpos;cd.joint(n).qvel[:]=d.joint(n).qvel
        mujoco.mj_forward(cm,cd)
    own_state()
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    ids=np.array([cm.joint(n).id for n in selected]);iq=cm.jnt_qposadr[ids]
    low=cm.jnt_range[ids,0]+.005;high=cm.jnt_range[ids,1]-.005
    goal=origin+pr@proposal['wrist_in_pen_position_m'];rotation=pr@proposal['wrist_in_pen_rotation']
    anchor=cd.qpos[iq].copy()
    def residual(values):
        cd.qpos[iq]=values;mujoco.mj_kinematics(cm,cd);w=cd.site('right_wrist_reference')
        return np.r_[(w.xpos-goal)/.01,Rotation.from_matrix(rotation@w.xmat.reshape(3,3).T).as_rotvec()/.1,.0001*(values-anchor)]
    fit=least_squares(residual,np.clip(anchor,low,high),bounds=(low,high),max_nfev=250,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
    for n,v in zip(selected,fit.x):d.joint(n).qpos[0]=v
    mujoco.mj_forward(m,d);own_state()
    robot_bodies={m.body('pelvis').id};pen_bodies={m.body('vacuum_pen').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:robot_bodies.add(b)
        if int(m.body_parentid[b]) in pen_bodies:pen_bodies.add(b)
    fingers={m.body(c['part']).id for c in proposal['contacts']}
    support_prefix='pen_rest_wedge_' if args.existing_apparatus_rest else 'authored_support_'
    supports={g for g in range(m.ngeom) if m.geom(g).name.startswith(support_prefix)}
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    relevant=np.isin(m.geom_bodyid,list(robot_bodies|pen_bodies));geom_names=[m.geom(g).name for g in range(m.ngeom)]
    cache={}
    def classify(gs):
        key=tuple(map(int,gs))
        if key not in cache:
            bs=set(map(int,m.geom_bodyid[list(key)]));names=[geom_names[g] for g in key]
            sole=bool(floors.intersection(key)) and any('ankle_roll_link_collision' in n for n in names)
            grip=bool(bs&pen_bodies) and bool(bs&fingers)
            cache[key]=(bs,names,sole,grip)
        return cache[key]
    violations=[]
    for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
        c=d.contact[int(ci)];_,names,sole,grip=classify(c.geom)
        if c.dist<(-.001 if sole else -.00025 if grip else -.00002):violations.append(dict(parts=names,depth_m=-float(c.dist)))
    preflight=dict(reachable=pe<.0002 and re<.005,position_error_m=pe,rotation_error_rad=re,initial_contacts_clear=not violations,violations=violations)
    (out/'preflight.json').write_text(json.dumps(preflight,indent=2)+'\n')
    np.savez_compressed(out/'initial_state.npz',qpos=d.qpos,qvel=d.qvel)
    if not preflight['reachable'] or violations:
        print(json.dumps(preflight),flush=True);raise SystemExit(1)
    assert m.nu==44 and cm.nu==43 and m.neq==m.nmocap==cm.neq==0
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True);actuation.idle_devices(d)
    names=[cm.joint(int(j)).name for j in cm.actuator_trnid[:,0]]
    assert names==[m.joint(int(j)).name for j in m.actuator_trnid[:43,0]]
    for field in ['actuator_ctrlrange','actuator_forcerange','actuator_gear']:
        assert np.array_equal(getattr(m,field)[:43],getattr(cm,field))
    qa=cm.jnt_qposadr[cm.actuator_trnid[:,0]];va=cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    right=np.array([names.index(n) for n in NAMES]);hands=np.array([i for i,n in enumerate(names) if '_hand_' in n])
    selector=np.eye(cm.nv)[:,va[hands]];posture=cd.qpos[qa].copy()
    target=np.array([proposal['q'][n] for n in NAMES]);opened=np.array(fr['opened_finger_positions'])
    local_normals=[]
    for c in proposal['contacts']:
        normal=-np.r_[c['pen_contact_m'][:2],0.];normal/=np.linalg.norm(normal)
        local_normals.append(np.array(proposal['wrist_in_pen_rotation']).T@normal)
    normals=np.array(local_normals);_,_,vh=np.linalg.svd(normals.T)
    weights=vh[-1];weights*=np.sign(weights.sum());assert np.min(weights)>0.;weights*=args.grip_normal_max/weights.max()
    balance=Balance(cm,cd);balance.solver_backend='clarabel';balance.rotate_foot_constraints=True
    balance.com_target=cd.subtree_com[cm.body('pelvis').id].copy()
    balance.pelvis_rotation=cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations={s:cd.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
    left_target=cd.site('left_wrist_reference').xpos.copy()
    q0=d.qpos.copy();v0=d.qvel.copy();root_z=float(d.qpos[2]);initial_pen=d.body('vacuum_pen').xpos.copy()
    controls=[];samples=[];failure=None;held=released=0.;force=np.zeros(6);relative0=None
    body_torque=np.zeros(43);hand_torque=np.zeros(len(hands));integral=np.zeros(3);rotation_integral=np.zeros(3)
    acquired_frame=None;acquired_residual=None;aligned_goal=goal.copy();aligned_rotation=rotation.copy()
    release_begin=7.2 if args.encoder_realign_return else 5.2
    withdraw_begin=8. if args.encoder_realign_return else 6.
    maximum=dict(grip_depth_m=0.,other_depth_m=0.,sole_depth_m=0.,finger_force_n=0.,
        root_drop_m=0.,root_tilt_rad=0.,lift_m=0.,held_drift_m=0.,wrist_error_m=0.)
    urdf=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    specs={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    speeds=np.array([float(specs[n]['velocity']) for n in names]);maximum_speed=np.zeros(43)
    native_qa=m.jnt_qposadr[m.actuator_trnid[:43,0]];native_va=m.jnt_dofadr[m.actuator_trnid[:43,0]]
    ranges=m.jnt_range[m.actuator_trnid[:43,0]];started=time.monotonic();steps=round(args.duration/m.opt.timestep)
    control_stride=round(.001/m.opt.timestep);body_stride=round(.01/m.opt.timestep)
    assert abs(control_stride*m.opt.timestep-.001)<1e-12
    initial_rest=d.body('pen_parking_rest').xpos.copy() if args.existing_apparatus_rest else None
    rest_drift=0.
    for step in range(steps):
        t=float(d.time)
        if step%control_stride==0:
            own_state();grip=smooth((t-.2)/.6)*(1.-smooth((t-release_begin)/.6))
            lower_start=5. if args.encoder_realign_return else 4.;lower_duration=2. if args.encoder_realign_return else 1.
            raised=args.lift_height*(smooth(t-1.5)-smooth((t-lower_start)/lower_duration))+.04*smooth(t-withdraw_begin)
            if args.encoder_realign_return and acquired_frame is None and t>=3.8:
                acquired_frame,acquired_residual=estimate_pen_in_wrist(cm,cd,proposal)
                desired_pen=np.eye(4);desired_pen[:3,:3]=pr;desired_pen[:3,3]=origin
                desired_wrist=desired_pen@np.linalg.inv(acquired_frame)
                aligned_goal=desired_wrist[:3,3];aligned_rotation=desired_wrist[:3,:3]
            alignment=smooth(t-4.) if args.encoder_realign_return else 0.
            desired=(1.-alignment)*goal+alignment*aligned_goal+np.array([0.,0.,raised])
            desired_rotation=Rotation.from_rotvec(alignment*Rotation.from_matrix(aligned_rotation@rotation.T).as_rotvec()).as_matrix()@rotation
            posture[right]=target+(opened-target)*smooth((t-release_begin)/.6)
            loads=[];hand_load=np.zeros(cm.nv)
            wr=cd.site('right_wrist_reference').xmat.reshape(3,3)
            force_scale=1.
            if args.carrying_normal_max is not None:
                force_scale+=(args.carrying_normal_max/args.grip_normal_max-1.)*(smooth((t-1.5)/1.)-smooth((t-4.)/1.))
            for c,n,w in zip(proposal['contacts'],normals,weights):
                b=cm.body(c['part']).id;point=cd.xpos[b]+cd.xmat[b].reshape(3,3)@c['hand_local_point_m']
                vector=grip*(wr@n*w*force_scale+np.array([0.,0.,.073*9.81/3.]))
                loads.append(dict(body=c['part'],point=point,force=vector))
                jp=np.zeros((3,cm.nv));jr=np.zeros((3,cm.nv));mujoco.mj_jac(cm,cd,jp,jr,point,b);hand_load+=jp.T@vector
            if step%body_stride==0:
                error=desired-cd.site('right_wrist_reference').xpos;integral+=2.*.01*error
                integral*=min(1.,.002/max(np.linalg.norm(integral),1e-12))
                orientation_error=Rotation.from_matrix(desired_rotation@cd.site('right_wrist_reference').xmat.reshape(3,3).T).as_rotvec()
                if args.wrist_rotation_integral:
                    rotation_integral+=2.*.01*orientation_error
                    rotation_integral*=min(1.,.1/max(np.linalg.norm(rotation_integral),1e-12))
                balance.palm_rotations['right']=Rotation.from_rotvec(rotation_integral).as_matrix()@desired_rotation
                def derivative(x):
                    return 30.*x*x*(1.-x)**2 if 0.<x<1. else 0.
                velocity=np.array([0.,0.,args.lift_height*(derivative(t-1.5)-derivative((t-lower_start)/lower_duration)/lower_duration)+.04*derivative(t-withdraw_begin)])
                if args.encoder_realign_return:velocity+=derivative(t-4.)*(aligned_goal-goal)
                try:body_torque=balance.torque(targets=dict(left=left_target,right=desired+integral),posture=posture,dt=.01,surface_forces=loads,
                    target_velocities={'right':velocity} if args.wrist_velocity_feedforward else None)
                except RuntimeError as exc:failure=str(exc);break
                maximum['wrist_error_m']=max(maximum['wrist_error_m'],float(np.linalg.norm(error)))
            mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            values,axes=np.linalg.eigh(np.linalg.inv(selector.T@np.linalg.solve(mass,selector)))
            kp=np.minimum(3.,.25*values/.001**2);kd=np.minimum(2*np.sqrt(kp*values),.4*values/.001)
            hand_torque=(cd.qfrc_bias-cd.qfrc_passive+hand_load)[va[hands]]+axes@(
                kp*(axes.T@(posture[hands]-cd.qpos[qa[hands]]))-kd*(axes.T@cd.qvel[va[hands]]))
        robot_command=body_torque.copy();robot_command[hands]=hand_torque
        actuation.write_robot(d,np.clip(robot_command,cm.actuator_ctrlrange[:,0],cm.actuator_ctrlrange[:,1]))
        actuation.idle_devices(d)
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        if step%control_stride==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
        if initial_rest is not None:
            rest_drift=max(rest_drift,float(np.linalg.norm(d.body('pen_parking_rest').xpos-initial_rest)))
        finger_loads={b:0. for b in fingers};support_load=0.;unintended_support=False
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];bs,ns,sole,is_grip=classify(c.geom)
            key='sole_depth_m' if sole else 'grip_depth_m' if is_grip else 'other_depth_m'
            maximum[key]=max(maximum[key],-float(c.dist))
            if c.dist<(-.001 if sole else -.00025 if is_grip else -.00002) and len(violations)<10:
                violations.append(dict(time_s=float(d.time),parts=ns,depth_m=-float(c.dist)))
            if bs&pen_bodies:
                mujoco.mj_contactForce(m,d,int(ci),force)
                if is_grip:
                    for b in bs&fingers:finger_loads[b]+=max(0.,float(force[0]))
                elif supports.intersection(c.geom):
                    sign=1. if int(m.geom_bodyid[c.geom[1]]) in pen_bodies else -1.
                    support_load+=sign*float((c.frame.reshape(3,3).T@force[:3])[2])
                elif force[0]>.001:unintended_support=True
        maximum['finger_force_n']=max(maximum['finger_force_n'],max(finger_loads.values()))
        maximum['root_drop_m']=max(maximum['root_drop_m'],root_z-float(d.qpos[2]))
        maximum['root_tilt_rad']=max(maximum['root_tilt_rad'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))))
        lift=float(d.body('vacuum_pen').xpos[2]-initial_pen[2]);maximum['lift_m']=max(maximum['lift_m'],lift)
        maximum_speed=np.maximum(maximum_speed,abs(d.qvel[native_va]))
        if 2.5<=t<4.:
            wrist=d.site('right_wrist_reference');relative=wrist.xmat.reshape(3,3).T@(d.body('vacuum_pen').xpos-wrist.xpos)
            if relative0 is None:relative0=relative.copy()
            maximum['held_drift_m']=max(maximum['held_drift_m'],float(np.linalg.norm(relative-relative0)))
            if min(finger_loads.values())>.05 and support_load<.001 and not unintended_support and lift>.015:held+=m.opt.timestep
        if t>total_duration-1. and support_load>.8*.073*9.81 and max(finger_loads.values())<.001 and not unintended_support:released+=m.opt.timestep
        if violations:failure='Native contact bound exceeded'
        if np.max(np.maximum(ranges[:,0]-d.qpos[native_qa],d.qpos[native_qa]-ranges[:,1]))>.01:failure='Source joint range exceeded'
        if np.any(maximum_speed>speeds+.001):failure='Source joint speed exceeded'
        if maximum['finger_force_n']>4.:failure='Finger force exceeded'
        if maximum['root_drop_m']>.05 or maximum['root_tilt_rad']>.2:failure='Body stability bound exceeded'
        if rest_drift>.001:failure='Free pen rest displaced more than 1 mm'
        if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='Unexpected external force'
        if np.any(d.warning.number):failure='Numerical warning'
        if step%round(.5/m.opt.timestep)==0:print(json.dumps(dict(time_s=float(d.time),wall_s=time.monotonic()-started,lift_m=lift,held_s=held)),flush=True)
        if failure:break
    np.savez_compressed(out/'trace.npz',initial_qpos=q0,initial_qvel=v0,motor_controls=np.asarray(controls),samples=np.asarray(samples))
    checks=dict(completed=failure is None and len(controls)==round(total_duration/m.opt.timestep),three_finger_lift=held>1.49,
        passive_release=released>.99,contact_bounds=not violations,held_drift=maximum['held_drift_m']<.002,
        free_robot=m.nmocap==m.neq==0 and m.joint(0).type==mujoco.mjtJoint.mjJNT_FREE,
        no_test_fixture_joint=mujoco.mj_name2id(m,mujoco.mjtObj.mjOBJ_JOINT,'test_fixture_vertical')<0)
    result=dict(scope=__doc__,passed_development_component=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        failure=failure,simulated_seconds=float(d.time),held_s=held,released_s=released,maximum=maximum,violations=violations,
        world_sha256=sha(out/'world.xml'),trace_sha256=sha(out/'trace.npz'),source_fixture_review_sha256=sha(fixture/'review.json'),
        source_scene_sha256=sha(scene/'world.xml'),source_robot_sha256=sha(robot),source_sha256=sha(out/Path(__file__).name),
        initial_pen_on_visible_authored_support=True,initial_hand_already_near_tool=True,own_root_truth_used=True,
        grip_normal_target_n=args.grip_normal_max,wrist_velocity_feedforward=args.wrist_velocity_feedforward,
        carrying_normal_target_n=args.carrying_normal_max,
        lift_height_m=args.lift_height,
        encoder_realign_return=args.encoder_realign_return,acquired_frame_in_wrist=None if acquired_frame is None else acquired_frame.tolist(),
        wrist_rotation_integral=args.wrist_rotation_integral,
        existing_apparatus_rest=args.existing_apparatus_rest,maximum_free_rest_drift_m=rest_drift,
        actuation_interface=actuation.describe(),device_contact_enabled=False,
        acquired_feature_residual_m=acquired_residual,planned_duration_s=total_duration,
        button_operation=False,selected_scene_changed=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_development_component'] else 1)


if __name__=='__main__':main()
