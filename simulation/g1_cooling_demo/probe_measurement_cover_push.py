"""Whole-G1 motor-only underside lid-push development diagnostic.

The source screen supplies an authored initial station and geometric path.
Only the own-robot state enters feedback, including privileged root pose.
No lid state, contact force, sample state or device geometry is controller
feedback. Private contact checks may stop a failure, never correct the motion.
This is neither sensor-isolated operation nor a complete opening/closing skill.
"""
import argparse
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from balance import Balance
from device_contact_scope import sha
from dex3_ftir_hand import Dex3PointingHand, Dex3TwoFingerLiftingHand
from frozen_collision_plugins import load
from ftir_hand import ArmIK

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ['scene', 'screen', 'controller_model', 'output']:
        p.add_argument(name, type=Path)
    p.add_argument('--push-force-n', type=float, default=3.)
    p.add_argument('--closing-surface',action='store_true',
        help='Use a separately screened top-of-handle closing path, with native motor/contact dynamics')
    p.add_argument('--candidate', type=int,
                   help='Use a specific passing static path instead of the first passing path')
    p.add_argument('--compensate-finger-flexion',action='store_true')
    p.add_argument('--trajectory-feedforward',action='store_true',
                   help='Track planned wrist linear and angular velocities using only the authored path')
    p.add_argument('--compensate-wrist-rotation',action='store_true',
                   help='Use own wrist rotation to keep the selected fingertip on its planned point')
    p.add_argument('--follow-ik-posture',action='store_true',
                   help='Follow the screened arm-joint path as the whole-body posture target, without resetting the plant')
    p.add_argument('--opening-duration',type=float,default=7.)
    p.add_argument('--front-edge-push',action='store_true',
                   help='Declare the adjacent rigid exterior front lip as part of the index-finger lifting interface')
    p.add_argument('--index-load-control',action='store_true',
                   help='Regulate contact offset from own index motor/inertia residuals; no plant contact feedback')
    p.add_argument('--wrist-integral',action='store_true',
                   help='Correct persistent wrist orientation error from own encoders with a bounded integral')
    p.add_argument('--native-hinge-stiction',action='store_true',
                   help='Declare a stiffer numerical friction constraint; preserve the source friction torque')
    p.add_argument('--hinge-friction-nm',type=float,
                   help='Explicit uncalibrated operating-hinge approximation; requires stiction and must retain the lid against gravity')
    p.add_argument('--operating-scene',type=Path,
                   help='Execute in a composed model with the same source geometry and fixed contact recipes')
    p.add_argument('--physics-timestep',type=float,choices=[.00005,.0001,.0002,.0005,.001],
                   help='Declare the new run timestep before initialization; never change a running model')
    p.add_argument('--integrator',choices=['implicitfast'],
                   help='Explicit numerical candidate; preserves geometry, materials, motor limits and acceptance, without transferring source qualification')
    a = p.parse_args()
    if not 0. <= a.push_force_n <= 3.5:
        p.error('Push force must be between 0 and 3.5 N')
    if not 3. <= a.opening_duration <= 30.:
        p.error('Opening duration must be between 3 and 30 s')
    if a.hinge_friction_nm is not None and (not a.native_hinge_stiction or
            not np.isfinite(a.hinge_friction_nm) or a.hinge_friction_nm<=0):
        p.error('An operating-hinge approximation requires positive friction and native stiction')
    opening_end=5.+a.opening_duration
    withdraw_start=opening_end+1.
    duration=withdraw_start+4.
    scene, screen, controller, out = [getattr(a, k).resolve() for k in
                                     ['scene', 'screen', 'controller_model', 'output']]
    b = json.loads((scene/'binding.json').read_text())
    sr = json.loads((screen/'review.json').read_text())
    assert sr.get('source_world_sha256',sr.get('source_scene_sha256')) == sha(scene/'world.xml') == b['world_sha256']
    assert sha(controller) == sr['robot_model_sha256']
    assert sha(screen/'authored_paths.npz') == sr['paths_sha256']
    if a.closing_surface:
        assert sr['descending'] and sr['world_up_normal'] and sr['surface_geom']=='lab_part_2294'
    else:
        assert sr['follow_cover_frame'] and sr['bar_axis_sign'] == -1
    candidates = [r for r in sr['rows'] if r['passed'] and
                  (a.candidate is None or r['candidate'] == a.candidate)]
    if not candidates:
        raise ValueError('The requested candidate did not pass the source geometry screen')
    chosen = candidates[0]
    plant_binding=b;plant_world=scene/'world.xml'
    if a.operating_scene:
        if a.native_hinge_stiction or a.hinge_friction_nm is not None:
            p.error('The composed model already fixes the hinge parameters')
        operating=a.operating_scene.resolve();plant_binding=json.loads((operating/'binding.json').read_text())
        assert plant_binding['passed_model_composition'] and all(plant_binding['invariants'].values())
        assert plant_binding['source_scene_sha256']==b['world_sha256']
        assert plant_binding['world_sha256']==sha(operating/'world.xml')
        plant_world=operating/'world.xml'
    load(plant_binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(plant_world, out/'world.xml')
    numerical_revision=None
    if a.physics_timestep is not None or a.integrator is not None:
        xml=ET.parse(out/'world.xml');option=xml.find('option');before=dict(option.attrib)
        if a.physics_timestep is not None:option.set('timestep',str(a.physics_timestep))
        if a.integrator is not None:option.set('integrator',a.integrator)
        xml.write(out/'world.xml',encoding='unicode')
        numerical_revision=dict(before=before,after=dict(option.attrib),
            source_world_sha256=sha(plant_world),geometry_materials_and_acceptance_unchanged=True,
            solver_safety_time_constant_clamping_may_differ=True,
            qualification_transferred=False,selected_scene_unchanged=True,
            documentation='https://mujoco.readthedocs.io/en/stable/modeling.html#preventing-slip')
    if a.operating_scene:shutil.copyfile(operating/'binding.json',out/'operating_scene_binding.json')
    hinge_revision=None
    if a.native_hinge_stiction:
        xml=ET.parse(out/'world.xml')
        node=next(n for n in xml.iter('joint') if n.get('name')=='nicolet_cover_hinge')
        before=dict(node.attrib)
        node.set('solreffriction','.002 1');node.set('solimpfriction','.9999 .9999 .0001')
        if a.hinge_friction_nm is not None:
            node.set('frictionloss',str(a.hinge_friction_nm))
        xml.write(out/'world.xml',encoding='unicode')
        hinge_revision=dict(before=before,after=dict(node.attrib),
            geometry_mass_unchanged=True,friction_torque_unchanged=a.hinge_friction_nm is None,
            uncalibrated_development_parameters=True,
            operating_hinge_basis=('Declared passive lid that retains its position against gravity; '
                'no vendor torque curve is available and no internal mechanism is simulated'
                if a.hinge_friction_nm is not None else None),
            full_scene_adopted=False)
    m = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    d = mujoco.MjData(m)
    cm, cd = mujoco.MjModel.from_xml_path(str(controller)), None
    cd = mujoco.MjData(cm)
    with np.load(screen/'authored_paths.npz') as z:
        authored_path=z[str(chosen['candidate'])].copy()
        d.qpos[:] = authored_path[0]
    def observe_robot():
        for j in range(cm.njnt):
            name = cm.joint(j).name
            cd.joint(j).qpos[:] = d.joint(name).qpos
            cd.joint(j).qvel[:] = d.joint(name).qvel
        mujoco.mj_forward(cm, cd)
    observe_robot()
    hand_class=Dex3TwoFingerLiftingHand if sr.get('two_finger') else Dex3PointingHand
    if sr.get('two_finger') and a.index_load_control:
        raise ValueError('The single-index residual controller is not a two-finger controller')
    hand, ik = hand_class(cm, sr.get('pointing_posture')), ArmIK(cm)
    center = np.array(sr['closed_surface_point_work_m'] if a.closing_surface else sr['closed_handle_work_m'])
    if a.closing_surface:
        mujoco.mj_forward(m,d)
        pivot=d.xanchor[m.joint('nicolet_cover_hinge').id].copy()
        path_controller=mujoco.MjData(cm)
        path_rotations=[];path_left=[];path_left_rotations=[]
        for row in authored_path:
            for j in range(cm.njnt):
                target=cm.joint(j);source=m.joint(target.name)
                width=7 if target.type==mujoco.mjtJoint.mjJNT_FREE else 1
                path_controller.qpos[target.qposadr[0]:target.qposadr[0]+width]=row[source.qposadr[0]:source.qposadr[0]+width]
            mujoco.mj_kinematics(cm,path_controller)
            path_rotations.append(path_controller.site('right_wrist_reference').xmat.reshape(3,3).copy())
            path_left.append(path_controller.site('left_wrist_reference').xpos.copy())
            path_left_rotations.append(path_controller.site('left_wrist_reference').xmat.reshape(3,3).copy())
        from scipy.spatial.transform import Slerp
        path_times=np.linspace(0.,1.,len(authored_path))
        wrist_rotation=Slerp(path_times,Rotation.from_matrix(np.array(path_rotations)))
        left_rotation=Slerp(path_times,Rotation.from_matrix(np.array(path_left_rotations)))
        closing_local=hand.pad_origin+hand.pad_rotation@np.array(chosen['feature']['point_m'])
    else:
        pivot = np.array(sr['actual_compiled_hinge_pivot_work_m'])
    axis = np.array([0., -1., 0.])  # pinned Nicolet station orientation
    joint = m.joint('nicolet_cover_hinge').id
    mujoco.mj_forward(m, d)
    assert np.max(abs(d.xaxis[joint]-axis)) < 1e-9
    if a.hinge_friction_nm is not None:
        closed_gravity_torque=abs(float(d.qfrc_bias[m.jnt_dofadr[joint]]))
        if a.hinge_friction_nm<1.05*closed_gravity_torque:
            raise ValueError('Operating hinge must retain the source cover against gravity with 5% reserve')
        hinge_revision['closed_gravity_torque_nm']=closed_gravity_torque
        hinge_revision['minimum_retaining_torque_nm']=1.05*closed_gravity_torque
    def geometry(angle, clearance):
        turn = Rotation.from_rotvec(axis*angle)
        bar = pivot+turn.apply(center-pivot)
        if a.closing_surface:
            progress=float(np.clip(1.+angle/np.deg2rad(sr['maximum_angle_deg']),0.,1.))
            rot=wrist_rotation(progress).as_matrix()
            normal=np.array([0.,0.,1.])
            point=bar+normal*(sr['surface_radius_m']+clearance)
            return point-rot@closing_local,rot,closing_local,normal
        normal = turn.apply([0., 0., -1.])
        tilt=np.deg2rad(sr.get('radial_approach_degrees',0.))
        normal=np.cos(tilt)*normal+np.sin(tilt)*np.cross(normal,axis)
        point = bar+normal*(sr['source_radius_m']+clearance)
        point += np.cross(normal,axis)*sr.get('front_offset_m',0.)
        pos, rot, local = hand.at_surface(point, normal, -axis,
            lean_rad=chosen['lean_rad'], roll_rad=chosen['roll_rad'])
        return pos, rot, local, normal
    starting_angle=-np.deg2rad(sr['maximum_angle_deg']) if a.closing_surface else 0.
    start_pos, start_rot, _, _ = geometry(starting_angle, .02)
    arm, pe, re = ik.solve(cd, start_pos, start_rot, cd.qpos[ik.qa])
    if a.closing_surface:
        from scipy.optimize import least_squares
        solve_names=[cm.joint(int(j)).name for j in ik.joints]+sr['additional_waist_joints']
        solve_ids=np.array([cm.joint(n).id for n in solve_names])
        solve_q=cm.jnt_qposadr[solve_ids]
        lower=cm.jnt_range[solve_ids,0]+.02;upper=cm.jnt_range[solve_ids,1]-.02
        anchor=cd.qpos[solve_q].copy()
        def initial_residual(q):
            cd.qpos[solve_q]=q;mujoco.mj_kinematics(cm,cd)
            wrist=cd.site('right_wrist_reference')
            return np.r_[(wrist.xpos-start_pos)/.01,
                Rotation.from_matrix(start_rot@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
                .0001*(q-anchor)]
        fitted=least_squares(initial_residual,np.clip(anchor,lower,upper),bounds=(lower,upper),
            max_nfev=300,ftol=1e-11,xtol=1e-11,gtol=1e-11)
        error=initial_residual(fitted.x);pe=np.linalg.norm(error[:3])*.01;re=np.linalg.norm(error[3:6])*.1
        for n,q in zip(solve_names,fitted.x):d.joint(n).qpos[0]=q
        arm=cd.qpos[ik.qa].copy()
    (out/'initial_approach_review.json').write_text(json.dumps(dict(position_error_m=pe,
        rotation_error_rad=re,passed=bool(pe<=.0005 and re<=.01)),indent=2)+'\n')
    if pe > .0005 or re > .01:
        raise ValueError('Clear initial approach pose is unreachable')
    for name, value in zip([cm.joint(int(j)).name for j in ik.joints], arm):
        d.joint(name).qpos[0] = value
    mujoco.mj_forward(m, d)
    observe_robot()
    initial_q, initial_v = d.qpos.copy(), d.qvel.copy()
    assert m.nu == cm.nu == 43 and m.neq == cm.neq == 0
    control_steps=round(.001/m.opt.timestep);body_steps=round(.01/m.opt.timestep)
    assert control_steps>=1 and abs(control_steps*m.opt.timestep-.001)<1e-12
    names = [cm.joint(int(j)).name for j in cm.actuator_trnid[:, 0]]
    assert names == [m.joint(int(j)).name for j in m.actuator_trnid[:, 0]]
    for field in ['actuator_ctrlrange', 'actuator_forcerange', 'actuator_gear']:
        assert np.array_equal(getattr(m, field), getattr(cm, field))
    robot = {m.body('pelvis').id}
    for bid in range(m.nbody):
        if int(m.body_parentid[bid]) in robot:
            robot.add(bid)
    imported = json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floor = {m.geom(part['geom']).id for part in imported['parts']
             if part['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    handle_source={'geom':sr['surface_geom'],'basis':'Pinned source cylindrical handle'} if a.closing_surface else sr['source_handle_geometry']
    handle = m.geom(handle_source['geom']).id
    intended_geoms={handle}
    intended_source_parts=[handle_source]
    if a.front_edge_push:
        lip=next(part for part in imported['parts'] if part['instance']=='nicolet'
                 and part['source_part']=='sample_cover_front_lip')
        lip_gid=m.geom(lip['geom']).id
        assert m.geom_bodyid[lip_gid]==m.body('nicolet_cover').id
        intended_geoms.add(lip_gid);intended_source_parts.append(lip)
    finger_bodies={m.body(n).id for n in getattr(hand,'body_names',[hand.body_name])}
    def classify(c):
        ids = [int(g) for g in c.geom]
        bodies = [int(m.geom_bodyid[g]) for g in ids]
        sole = bool(floor.intersection(ids)) and any('ankle_roll_link_collision' in m.geom(g).name for g in ids)
        intended = bool(intended_geoms.intersection(ids)) and bool(finger_bodies.intersection(bodies))
        return bool(robot.intersection(bodies)), sole, intended
    initial_bad = [[m.geom(int(g)).name for g in c.geom] for c in d.contact
                   if classify(c)[0] and c.dist < (-.001 if classify(c)[1] else -.00002)]
    if initial_bad:
        raise ValueError('Initial approach collides: '+str(initial_bad[:4]))
    modules = [Path(__file__).name, 'balance.py', 'conic_balance.py',
               'dex3_ftir_hand.py', 'ftir_hand.py', 'frozen_collision_plugins.py', 'robot_source_meshes.py']
    for name in modules:
        shutil.copyfile(HERE/name, out/name)
    thresholds = dict(unintended_penetration_m=.00002, intended_finger_penetration_m=.00025,
        sole_penetration_m=.001, maximum_finger_load_n=4., maximum_joint_excess_rad=.01,
        maximum_body_tilt_rad=.2, maximum_root_drop_m=.05,
        minimum_open_angle_rad=.9, minimum_final_open_angle_rad=.85)
    if a.closing_surface:
        thresholds['maximum_final_closed_angle_rad']=.03
    contract = dict(scope=__doc__, scene_binding_sha256=sha(scene/'binding.json'),
        world_sha256=sha(out/'world.xml'), screen_review_sha256=sha(screen/'review.json'),
        robot_model_sha256=sha(controller), candidate=chosen, initial_qpos=initial_q.tolist(),
        initial_qvel=initial_v.tolist(), thresholds=thresholds,
        contact_bound_basis='Existing verify_ftir_cover.py intended pad, unintended surface, sole and opening bounds; 4 N development finger guard',
        push_force_n=a.push_force_n, planned_duration_s=duration,opening_duration_s=a.opening_duration,
        motion='closing' if a.closing_surface else 'opening',
        compensate_finger_flexion=a.compensate_finger_flexion,
        trajectory_feedforward=a.trajectory_feedforward,
        compensate_wrist_rotation=a.compensate_wrist_rotation,
        follow_ik_posture=a.follow_ik_posture,
        declared_front_edge_push=a.front_edge_push,
        lifting_finger_bodies=sorted(m.body(b).name for b in finger_bodies),
        index_load_control=a.index_load_control,
        wrist_integral=dict(enabled=a.wrist_integral,gain_per_s=.8,maximum_rotation_rad=.25,
            observation='Own wrist rotation only; no cover or contact state'),
        index_load_control_parameters=(dict(filter_s=.02,clearance_gain_m_n_s=.0015,
            maximum_clearance_speed_m_s=.001,maximum_clearance_offset_m=.0015,
            target_basis='Existing source friction, gravity and conservative motion torque at the commanded angle')
            if a.index_load_control else None),
        intended_source_parts=intended_source_parts,
        affordance_basis=('Inferred vertical downward press on the original cylindrical handle; force schedule uses the declared passive hinge and source mass. No internal device mechanism.' if a.closing_surface else 'Inferred underside lifting with distal fingers on the handle and, when declared, its adjacent rigid exterior front lip.'),
        hinge_friction_revision=hinge_revision,
        controller_period_s=.001, physics_timestep_s=float(m.opt.timestep),
        privileged_own_root_pose_used=True, collision_plugins=plant_binding['collision_plugins'],
        operating_scene_binding_sha256=sha(out/'operating_scene_binding.json') if a.operating_scene else None,
        source_sha256={n:sha(out/n) for n in modules})
    contract['numerical_revision']=numerical_revision
    (out/'contract.json').write_text(json.dumps(contract, indent=2)+'\n')
    balance = Balance(cm, cd)
    balance.rotate_foot_constraints, balance.solver_backend = True, 'clarabel'
    balance.com_target = cd.subtree_com[cm.body('pelvis').id].copy()
    balance.pelvis_rotation = cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations = {s:cd.site(s+'_wrist_reference').xmat.reshape(3,3).copy()
                              for s in ['left','right']}
    left = cd.site('left_wrist_reference').xpos.copy()
    posture = balance.posture.copy()
    arm_names=[cm.joint(int(j)).name for j in ik.joints]
    if a.closing_surface:arm_names+=sr['additional_waist_joints']
    arm_motors=np.array([names.index(n) for n in arm_names])
    initial_arm=posture[arm_motors].copy()
    path_arm=authored_path[:,[m.joint(n).qposadr[0] for n in arm_names]]
    qa, va = cm.jnt_qposadr[cm.actuator_trnid[:,0]], cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    hands = np.array([i for i,n in enumerate(names) if '_hand_' in n])
    selector = np.eye(cm.nv)[:,va[hands]]
    def smooth(x):
        u = np.clip(x,0.,1.)
        return u*u*(3-2*u)
    load_clearance=0.
    def command(t):
        progress=smooth((t-5.)/a.opening_duration)
        angle = starting_angle*(1-progress) if a.closing_surface else -np.pi/3*progress
        clearance = .02*(1-smooth((t-1.)/3.))-.001*smooth(t-4.)
        clearance += .021*smooth((t-withdraw_start)/2.)
        clearance += load_clearance*(1-smooth((t-withdraw_start)/2.))
        force = a.push_force_n*smooth(t-4.)*(1-smooth((t-withdraw_start)/2.))
        if a.closing_surface:
            torque=float(m.dof_frictionloss[m.jnt_dofadr[joint]])-.2674793709912652*np.cos(angle)
            required=torque/(.28*max(.2,np.cos(angle)))+.25
            force=min(a.push_force_n,max(0.,required))*smooth(t-4.)*(1-smooth((t-withdraw_start)/2.))
        return (*geometry(angle, clearance), force)
    mujoco.mju_threadpool(d,4)
    peak = dict(other=0., intended=0., sole=0., load=0., tilt=0., root_drop=0., joint=0.)
    rows, controls, violations, tail = [], [], [], []
    failure, body_torque = None, np.zeros(m.nu)
    hand_load = np.zeros(len(hands))
    index_ids=np.array([names.index('right_hand_index_'+str(j)+'_joint') for j in [0,1]])
    previous_velocity=None;filtered_index=np.zeros(2);load_history=[]
    rotation_integral=np.zeros(3);orientation_history=[]
    started = time.monotonic()
    for step in range(round(duration/m.opt.timestep)):
        if step % control_steps == 0:
            observe_robot()
            pos, rot, local, normal, force = command(float(d.time))
            if a.wrist_integral:
                observed=cd.site('right_wrist_reference').xmat.reshape(3,3)
                error=Rotation.from_matrix(rot@observed.T).as_rotvec()
                rotation_integral+=.8*.001*error
                rotation_integral*=min(1.,.25/max(np.linalg.norm(rotation_integral),1e-12))
                orientation_history.append(np.r_[d.time,error,rotation_integral])
            surface = hand.observed_contact_point(cd, local)
            surface_points=(hand.observed_contact_points(cd,local) if sr.get('two_finger')
                            else [(hand.body_name,surface)])
            mass = np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            if a.index_load_control:
                jp,jr=np.zeros((3,cm.nv)),np.zeros((3,cm.nv))
                mujoco.mj_jac(cm,cd,jp,jr,surface,cm.body(hand.body_name).id)
                if previous_velocity is not None:
                    predicted=mass@((cd.qvel-previous_velocity)/.001)+cd.qfrc_bias-cd.qfrc_passive
                    residual=d.ctrl[index_ids]-predicted[va[index_ids]]
                    filtered_index+=(1-np.exp(-.001/.02))*(residual-filtered_index)
                previous_velocity=cd.qvel.copy()
                matrix=jp[:,va[index_ids]].T@np.column_stack([-normal,np.cross(axis,-normal)])
                if np.linalg.svd(matrix,compute_uv=False)[-1]<.0001:
                    failure='Own index load estimator is ill-conditioned';break
                inferred=np.linalg.solve(matrix,filtered_index)
                planned_angle=np.pi/3*float(smooth((float(d.time)-5.)/a.opening_duration))
                target=(.65+.2674793709912652*np.cos(planned_angle)+.15*.25)/.28+.05
                if 4.<=d.time<withdraw_start:
                    speed=float(np.clip(.0015*(inferred[0]-target),-.001,.001))
                    next_clearance=float(np.clip(load_clearance+speed*.001,-.0015,.0015))
                    pos+=normal*(next_clearance-load_clearance)
                    load_clearance=next_clearance
                load_history.append([float(d.time),*inferred,target,load_clearance])
            if a.compensate_finger_flexion:
                wrist=cd.site('right_wrist_reference')
                observed_local=wrist.xmat.reshape(3,3).T@(surface-wrist.xpos)
                nominal_local=np.mean(local,axis=0) if sr.get('two_finger') else local
                if a.compensate_wrist_rotation:
                    correction=rot@nominal_local-wrist.xmat.reshape(3,3)@observed_local
                    limit=.03
                else:
                    correction=rot@(nominal_local-observed_local)
                    limit=.004
                correction*=min(1.,limit/max(np.linalg.norm(correction),1e-12))
                pos+=correction
            force_vector = -normal*force
            if step % body_steps == 0:
                balance.palm_rotations['right'] = Rotation.from_rotvec(rotation_integral).as_matrix()@rot
                if a.closing_surface:
                    fraction=float(smooth((float(d.time)-5.)/a.opening_duration))
                    left=np.array([np.interp(fraction,path_times,np.array(path_left)[:,k]) for k in range(3)])
                    balance.palm_rotations['left']=left_rotation(fraction).as_matrix()
                if a.follow_ik_posture:
                    progress=float(smooth((float(d.time)-5.)/a.opening_duration))
                    path_q=np.array([np.interp(progress,np.linspace(0,1,len(path_arm)),path_arm[:,k])
                                     for k in range(len(arm_names))])
                    posture[arm_motors]=initial_arm+smooth((float(d.time)-1.)/3.)*(path_q-initial_arm)
                velocities,angular_velocities=None,None
                if a.trajectory_feedforward:
                    future=command(float(d.time)+.0001)
                    nominal=command(float(d.time))
                    velocities={'right':(future[0]-nominal[0])/.0001}
                    angular_velocities={'right':Rotation.from_matrix(future[1]@rot.T).as_rotvec()/.0001}
                try:
                    body_torque = balance.torque(targets=dict(left=left,right=pos),
                        posture=posture, dt=.01, surface_forces=[dict(body=body,
                        point=point, force=force_vector/len(surface_points)) for body,point in surface_points],target_velocities=velocities,
                        palm_angular_velocities=angular_velocities)
                except RuntimeError as error:
                    failure=str(error);break
            hand_load = np.zeros(len(hands))
            for body,point in surface_points:
                jp, jr = np.zeros((3,cm.nv)), np.zeros((3,cm.nv))
                mujoco.mj_jac(cm,cd,jp,jr,point,cm.body(body).id)
                hand_load += jp[:,va[hands]].T@force_vector/len(surface_points)
            modes, U = np.linalg.eigh(np.linalg.inv(selector.T@np.linalg.solve(mass,selector)))
            if min(modes)<=0:raise ValueError('Nonpositive own-hand inertia')
            kp=np.minimum(3.,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
            torque=body_torque.copy()
            torque[hands]=(cd.qfrc_bias-cd.qfrc_passive)[va[hands]]+hand_load+U@(
                kp*(U.T@(posture[hands]-cd.qpos[qa[hands]]))-kd*(U.T@cd.qvel[va[hands]]))
            d.ctrl[:]=np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
        controls.append(d.ctrl.copy())
        mujoco.mj_step(m,d)
        load_n=0.; touching=False
        for ci,c in enumerate(d.contact):
            is_robot,sole,intended=classify(c)
            if not is_robot:continue
            kind='sole' if sole else 'intended' if intended else 'other'
            peak[kind]=max(peak[kind],-float(c.dist))
            f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f)
            if intended:load_n+=max(0.,float(f[0]))
            if not sole and f[0]>.01:touching=True
            bound=.001 if sole else .00025 if intended else .00002
            if c.dist < -bound and len(violations)<10:
                violations.append(dict(time_s=float(d.time),geoms=[m.geom(int(g)).name for g in c.geom],
                                       penetration_m=-float(c.dist),bound_m=bound))
        peak['load']=max(peak['load'],load_n)
        peak['tilt']=max(peak['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat.reshape(3,3)[2,2],-1,1))))
        peak['root_drop']=max(peak['root_drop'],float(initial_q[2]-d.qpos[2]))
        values=np.array([d.joint(n).qpos[0] for n in names]);ranges=m.jnt_range[m.actuator_trnid[:,0]]
        peak['joint']=max(peak['joint'],float(np.max(np.maximum(ranges[:,0]-values,values-ranges[:,1]))))
        if d.time>=duration-1.:tail.append([float(d.joint('nicolet_cover_hinge').qpos[0]),not touching])
        if step%control_steps==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
        if (violations or load_n>4. or peak['tilt']>.2 or peak['root_drop']>.05 or
                peak['joint']>.01 or np.any(d.warning.number)):
            failure='Private evaluator stopped development boundary violation';break
        if step%round(1./m.opt.timestep)==0:print(json.dumps(dict(seconds=float(d.time),cover_rad=float(d.joint('nicolet_cover_hinge').qpos[0]),load_n=load_n)),flush=True)
    np.savez_compressed(out/'trace.npz',samples=np.array(rows),motor_controls=np.array(controls),
                        initial_qpos=initial_q,initial_qvel=initial_v,own_index_load_control=np.array(load_history),
                        own_wrist_orientation=np.array(orientation_history))
    angle=float(d.joint('nicolet_cover_hinge').qpos[0])
    checks=dict(completed=failure is None and d.time>=duration-1e-8,opened=angle<=-.9,
        retained_after_release=bool(tail) and all(a<=-.85 and clear for a,clear in tail),
        contacts=not violations,finger_load=peak['load']<=4.,body_tilt=peak['tilt']<=.2,
        height=peak['root_drop']<=.05,joint_limits=peak['joint']<=.01,
        no_numerical_warnings=not np.any(d.warning.number),
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)))
    if a.closing_surface:
        del checks['opened'];del checks['retained_after_release']
        checks['closed']=abs(angle)<=thresholds['maximum_final_closed_angle_rad']
        checks['closed_after_release']=bool(tail) and all(abs(x)<=.03 and clear for x,clear in tail)
    report=dict(scope=__doc__,passed_development_diagnostic=bool(all(checks.values())),
        checks={k:bool(v) for k,v in checks.items()},failure=failure,simulated_seconds=float(d.time),
        final_cover_angle_rad=angle,peaks=peak,violations=violations,wall_seconds=time.monotonic()-started,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        source_sha256=contract['source_sha256'],qualified_robot_operation=False,
        sensor_isolation_qualified=False,complete_open_close_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':
    main()
