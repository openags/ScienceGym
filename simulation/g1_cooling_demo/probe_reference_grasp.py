"""Motor-only full-G1 reference pickup and replacement development diagnostic.

The robot starts at an authored stance with an empty open hand. The original
reference/cup and full room remain free native bodies. Only own-robot state,
offline contact geometry and an explicit object-mass prior enter the controller.
No runtime reference pose/contact feedback or external plant force is applied.
"""
import argparse
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation,Slerp

from balance import Balance
from reference_controller import ReferenceController, make_recipe
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def smooth(x):
    u=np.clip(x,0.,1.);return u*u*(3-2*u)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','grasp','reach','robot_model','output']:p.add_argument(n,type=Path)
    p.add_argument('--candidate',type=int,default=3)
    p.add_argument('--maximum-grip-force-n',type=float,default=2.5)
    p.add_argument('--native-grip-pairs',action='store_true',
        help='Declare stiff native holder/finger contacts and the prior elliptic grip solver')
    p.add_argument('--wrist-integral',action='store_true')
    p.add_argument('--trajectory-feedforward',action='store_true')
    p.add_argument('--follow-planned-com',action='store_true',
        help='Follow the own-model COM of the screened robot path instead of the initial COM')
    p.add_argument('--close-duration',type=float,default=2.)
    p.add_argument('--physics-timestep',type=float,default=.0005)
    p.add_argument('--grip-impedance',type=float,default=.99)
    p.add_argument('--release-stiffness',type=float,default=3.,
        help='Own-finger position stiffness after replacement; transitions before opening')
    p.add_argument('--idle-sleep',action='store_true',
        help='Allow native sleep/contact wake for unattended keys and free objects')
    p.add_argument('--transfer-plan',type=Path,
        help='Execute an independently screened cup-to-port proposal after grasping')
    p.add_argument('--soft-finger',action='store_true',
        help='Enable the source torsional friction coefficient for finite finger contact patches')
    p.add_argument('--simplify-static-housings',action='store_true',
        help='Use source exterior hulls for two remote housings; preserve all manipulation interfaces')
    p.add_argument('--return-to-cup',action='store_true',
        help='After physical port release, regrasp and return along the screened path in the same plant')
    p.add_argument('--maximum-transfer-wrist-speed',type=float,default=.025)
    p.add_argument('--maximum-transfer-joint-speed',type=float,default=.12)
    p.add_argument('--port-retreat-overlap',type=float,default=0.,
        help='Begin upward withdrawal during the final portion of opening the fingers at the port')
    p.add_argument('--port-release-plan',type=Path,
        help='Use a screened port-specific finger opening and withdrawal path')
    p.add_argument('--grip-unload-lead',type=float,default=0.,
        help='Unload the normal force before opening fingers, after the scheduled support transfer')
    p.add_argument('--operating-scene',type=Path,
        help='Use the composed full-room contact model without changing it at runtime')
    p.add_argument('--operating-cover-run',type=Path,
        help='Reuse the frozen passive hinge configuration from a passed cover operation')
    a=p.parse_args();scene,grasp,reach,robot_path,out=[getattr(a,n).resolve() for n in ['scene','grasp','reach','robot_model','output']]
    if not 0<a.maximum_grip_force_n<4.:p.error('Use the original sub-4 N development guard')
    if not 2.<=a.close_duration<=10.:p.error('Closing duration must be between 2 and 10 seconds')
    if a.physics_timestep not in [.0005,.00025,.0002,.0001,.00005]:p.error('Use a timestep that divides the 1 ms controller period')
    if not .9<=a.grip_impedance<=.9999:p.error('Invalid declared grip impedance')
    if not .1<=a.release_stiffness<=3.:p.error('Release stiffness outside controller design range')
    if a.soft_finger and not a.native_grip_pairs:p.error('Soft-finger contact requires explicit native pairs')
    if not 0.<=a.grip_unload_lead<=1.:p.error('Unload lead must be between zero and one second')
    if a.return_to_cup and not a.transfer_plan:p.error('Return requires a screened cup-to-port path')
    if a.transfer_plan and not(a.operating_cover_run or a.operating_scene):p.error('Transfer requires a declared passive cover configuration')
    if a.operating_scene and (a.native_grip_pairs or a.idle_sleep or a.simplify_static_housings or a.operating_cover_run):
        p.error('The composed model fixes contact, sleep, housing and hinge settings')
    if not 0<=a.port_retreat_overlap<=.8 or (a.port_retreat_overlap and not a.transfer_plan):
        p.error('Port withdrawal overlap requires a transfer and must be between 0 and 0.8 s')
    if a.port_release_plan and (not a.transfer_plan or a.port_retreat_overlap):
        p.error('A screened release requires a transfer and separate opening/withdrawal')
    if not .01<=a.maximum_transfer_wrist_speed<=.05 or not .06<=a.maximum_transfer_joint_speed<=.24:
        p.error('Transfer speed outside the declared slow manipulation range')
    duration=21.+a.close_duration-2.
    def motion_time(t):
        return t if t<=4. else 4.+(t-4.)*2./a.close_duration if t<4.+a.close_duration else t-(a.close_duration-2.)
    binding=json.loads((scene/'binding.json').read_text());gr=json.loads((grasp/'review.json').read_text())
    rr=json.loads((reach/'review.json').read_text());chosen=next(r for r in rr['rows'] if r['candidate']==a.candidate and r['passed'])
    assert rr['source_grasp_sha256']==sha(grasp/'review.json') and rr['paths_sha256']==sha(reach/'authored_paths.npz')
    assert rr['source_scene_sha256']==binding['world_sha256']==sha(scene/'world.xml')
    assert rr['source_robot_sha256']==sha(robot_path)
    proposal=gr['candidates'][chosen['grasp_index']];assert all(proposal['checks'].values())
    transfer=None;transfer_q=None
    if a.transfer_plan:
        folder=a.transfer_plan.resolve();transfer=json.loads((folder/'review.json').read_text())
        assert transfer['source_reach_sha256']==sha(reach/'review.json')
        assert transfer['source_scene_sha256']==binding['world_sha256']
        assert transfer['source_grasp_sha256']==sha(grasp/'review.json')
        assert any(r['candidate']==a.candidate and r['passed'] for r in transfer['rows'])
        assert transfer['paths_sha256']==sha(folder/'paths.npz')
        with np.load(folder/'paths.npz') as z:transfer_q=z[str(a.candidate)].copy()
    plant_binding=binding;plant_world=scene/'world.xml'
    if a.operating_scene:
        operating=a.operating_scene.resolve();plant_binding=json.loads((operating/'binding.json').read_text())
        assert plant_binding['passed_model_composition'] and all(plant_binding['invariants'].values())
        assert plant_binding['source_scene_sha256']==binding['world_sha256']
        assert plant_binding['world_sha256']==sha(operating/'world.xml')
        assert plant_binding['physics_timestep_s']==a.physics_timestep
        plant_world=operating/'world.xml'
    load(plant_binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(plant_world,out/'world.xml')
    if a.operating_scene:shutil.copyfile(operating/'binding.json',out/'operating_scene_binding.json')
    hinge_revision=None
    if a.operating_cover_run:
        cover=a.operating_cover_run.resolve();cc=json.loads((cover/'contract.json').read_text())
        cr=json.loads((cover/'review.json').read_text())
        assert cr['passed_development_diagnostic'] and cr['contract_sha256']==sha(cover/'contract.json')
        assert cc['world_sha256']==sha(cover/'world.xml') and cc['scene_binding_sha256']==sha(scene/'binding.json')
        revision=cc['hinge_friction_revision'];xml=ET.parse(out/'world.xml')
        joint=xml.find(".//joint[@name='nicolet_cover_hinge']");assert dict(joint.attrib)==revision['before']
        permitted={'frictionloss','solreffriction','solimpfriction'}
        assert all(k in permitted or revision['before'].get(k)==v for k,v in revision['after'].items())
        for k in permitted:joint.set(k,revision['after'][k])
        xml.write(out/'world.xml',encoding='unicode')
        shutil.copyfile(cover/'contract.json',out/'operating_cover_contract.json')
        shutil.copyfile(cover/'review.json',out/'operating_cover_review.json')
        hinge_revision=dict(source_contract_sha256=sha(out/'operating_cover_contract.json'),
            source_review_sha256=sha(out/'operating_cover_review.json'),configuration=revision,
            source_scene_unchanged=True,cover_opening_execution_credited=False)
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));contact_revision=None
    if a.native_grip_pairs:
        xml=ET.parse(out/'world.xml');root=xml.getroot();contacts=root.find('contact')
        if contacts is None:contacts=ET.SubElement(root,'contact')
        added=[]
        for c in proposal['contacts']:
            bid=m.body(c['part']).id
            geoms=[g for g in range(m.ngeom) if m.geom_bodyid[g]==bid and (m.geom_contype[g] or m.geom_conaffinity[g])]
            assert len(geoms)==1
            holder=m.geom('pike_reference_holder').id;finger=geoms[0]
            assert m.geom_priority[holder]==m.geom_priority[finger]
            mixed=np.maximum(m.geom_friction[holder],m.geom_friction[finger])
            expanded=mixed[[0,0,1,2,2]]
            values=dict(name='reference_grasp_'+c['part'],geom1=m.geom(geoms[0]).name,geom2='pike_reference_holder',
                condim=str(max(int(m.geom_condim[holder]),int(m.geom_condim[finger]),4 if a.soft_finger else 1)),
                friction=' '.join(map(str,expanded)),solref='.002 1',solimp=f'{a.grip_impedance} {a.grip_impedance} .0001')
            ET.SubElement(contacts,'pair',**values);added.append(values)
        option=root.find('option');before=dict(option.attrib);option.set('cone','elliptic');option.set('impratio','10')
        xml.write(out/'world.xml',encoding='unicode')
        contact_revision=dict(interfaces=added,options_before=before,options_after=dict(option.attrib),
            inferred_uncalibrated_contact_parameters=True,source_geometry_mass_unchanged=True,original_scene_unchanged=True,
            friction_preserved_from_original_equal_priority_geom_mixing=True,
            contact_dimension_preserved=not a.soft_finger,
            soft_finger_torsion_enabled=a.soft_finger,
            soft_finger_basis='Finite finger patches may resist twisting; activate the existing source 5 mm torsional coefficient. Uncalibrated contact approximation.' if a.soft_finger else None)
        m=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    if a.physics_timestep!=m.opt.timestep:
        xml=ET.parse(out/'world.xml');xml.getroot().find('option').set('timestep',str(a.physics_timestep))
        xml.write(out/'world.xml',encoding='unicode');m=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    sleep_revision=None
    if a.idle_sleep:
        from idle_key_sleep import bind as bind_keys
        from idle_object_sleep import bind as bind_objects
        sleep_revision=dict(keys=bind_keys(out/'world.xml'),objects=bind_objects(
            out/'world.xml',bodies=('carrier_tray','ftir_glass_slide')))
        m=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    housing_revision=None
    if a.simplify_static_housings:
        from exterior_housing_collision import bind as bind_housings
        housing_revision=bind_housings(out/'world.xml')
        m=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    d=mujoco.MjData(m)
    control_steps=round(.001/m.opt.timestep);body_steps=round(.01/m.opt.timestep)
    cm=mujoco.MjModel.from_xml_path(str(robot_path));cd=mujoco.MjData(cm)
    with np.load(reach/'authored_paths.npz') as z:path=z[str(a.candidate)].copy()
    if transfer:
        path[:,m.joint('nicolet_cover_hinge').qposadr[0]]=transfer['cover_required_angle_rad']
    d.qpos[:]=path[-1];mujoco.mj_forward(m,d)
    ref_id=m.body('pike_reference').id;cap_id=m.body('pike_reference_cap').id
    ref_initial=d.xpos[ref_id].copy();mass_prior=float(m.body_mass[ref_id]);root_z=float(d.qpos[2])
    qmap=[];vmap=[]
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.joint(j).type==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
        vmap.extend(range(source.dofadr[0],source.dofadr[0]+(6 if width==7 else 1)))
    cd.qpos[:]=d.qpos[qmap];mujoco.mj_forward(cm,cd)
    features=[(cm.body(x['part']).id,np.array(x['hand_local_point_m'])) for x in proposal['contacts']]
    normals=np.array([np.r_[ref_initial[:2]-np.array(x['holder_contact_work_m'])[:2],0.] for x in proposal['contacts']])
    normals/=np.linalg.norm(normals,axis=1)[:,None]
    if len(features)==2:
        chord=np.array(proposal['contacts'][1]['holder_contact_work_m'])-np.array(proposal['contacts'][0]['holder_contact_work_m'])
        chord/=np.linalg.norm(chord)
        normals=np.array([chord,-chord])
    _,_,vh=np.linalg.svd(normals[:,:2].T);weights=vh[-1];weights*=np.sign(weights.sum())
    assert np.min(weights)>0
    weights*=a.maximum_grip_force_n/weights.max()
    finger_names=list(proposal['q']);finger_ids=np.array([cm.joint(n).id for n in finger_names]);fqa=cm.jnt_qposadr[finger_ids]
    closed=cd.qpos[fqa].copy();lower=cm.jnt_range[finger_ids,0]+.005;upper=cm.jnt_range[finger_ids,1]-.005
    contact_positions=np.array([cd.xpos[b]+cd.xmat[b].reshape(3,3)@pt for b,pt in features])
    def opening_residual(q):
        cd.qpos[fqa]=q;mujoco.mj_kinematics(cm,cd)
        points=np.array([cd.xpos[b]+cd.xmat[b].reshape(3,3)@pt for b,pt in features])
        delta=points-contact_positions
        return np.r_[(np.sum(delta*normals,axis=1)+.003)/.001,
            delta[:,2]/.01,.001*(q-closed)]
    fit=least_squares(opening_residual,np.clip(closed,lower,upper),bounds=(lower,upper),max_nfev=250)
    opened=fit.x.copy();opening_error=float(np.max(abs(opening_residual(opened)[:len(features)]))*.001)
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot=np.isin(m.geom_bodyid,list(bodies));names=[m.geom(g).name for g in range(m.ngeom)]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    preflight=[]
    for row in path:
        d.qpos[:]=row
        for n,q in zip(finger_names,opened):d.joint(n).qpos[0]=q
        mujoco.mj_fwdPosition(m,d)
        for ci in np.flatnonzero(np.any(robot[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];parts=[names[int(g)] for g in c.geom]
            sole=bool(floors.intersection(map(int,c.geom))) and any('ankle_roll_link_collision' in n for n in parts)
            if c.dist<(-.001 if sole else -.00002):preflight.append(dict(parts=parts,depth_m=-float(c.dist)))
    (out/'opening_review.json').write_text(json.dumps(dict(open_hand_q=dict(zip(finger_names,map(float,opened))),
        opening_normal_error_m=opening_error,opening_basis='Three millimetres radially outward; tangential displacement is free and vertical displacement weakly regularized',
        approach_collisions=preflight[:10],passed=not preflight and opening_error<.001),indent=2)+'\n')
    if preflight or opening_error>.001:raise ValueError('Open-hand approach did not pass')
    d.qpos[:]=path[0]
    for n,q in zip(finger_names,opened):d.joint(n).qpos[0]=q
    mujoco.mj_forward(m,d);cd.qpos[:]=d.qpos[qmap];mujoco.mj_forward(cm,cd)
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();balance=Balance(cm,cd)
    balance.rotate_foot_constraints=True;balance.solver_backend='clarabel';balance.com_target=cd.subtree_com[cm.body('pelvis').id].copy()
    balance.pelvis_rotation=cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations={s:cd.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
    left=cd.site('left_wrist_reference').xpos.copy();wrist_start=cd.site('right_wrist_reference').xpos.copy()
    wrist_rotation=cd.site('right_wrist_reference').xmat.reshape(3,3).copy()
    motor_names=[cm.joint(int(j)).name for j in cm.actuator_trnid[:,0]]
    qa=cm.jnt_qposadr[cm.actuator_trnid[:,0]];va=cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    hands=np.array([i for i,n in enumerate(motor_names) if '_hand_' in n]);selector=np.eye(cm.nv)[:,va[hands]]
    fm=np.array([motor_names.index(n) for n in finger_names]);posture=balance.posture.copy()
    arm_indices=np.array([i for i,n in enumerate(motor_names) if n.startswith(('waist_','right_shoulder_','right_elbow_','right_wrist_'))])
    path_posture=path[:,np.array(qmap)[qa]]
    release_begin,retreat_begin,settle_begin=16.,18.,15.
    transfer_times=transfer_positions=transfer_rotations=transfer_left=transfer_left_rotations=None
    return_schedule=None
    if transfer:
        reference=mujoco.MjData(cm);positions=[];rotations=[];left_positions=[];left_rotations=[]
        for row in transfer_q:
            reference.qpos[:]=row[qmap];mujoco.mj_kinematics(cm,reference)
            for side,ps,rs in [('right',positions,rotations),('left',left_positions,left_rotations)]:
                site=reference.site(side+'_wrist_reference');ps.append(site.xpos.copy());rs.append(site.xmat.reshape(3,3).copy())
        positions=np.array(positions);rotations=np.array(rotations)
        motor_path=transfer_q[:,np.array(qmap)[qa]]
        increments=np.maximum(np.linalg.norm(np.diff(positions,axis=0),axis=1)/a.maximum_transfer_wrist_speed,
            np.max(abs(np.diff(motor_path,axis=0)),axis=1)/a.maximum_transfer_joint_speed)
        transfer_times=np.r_[0.,np.cumsum(np.maximum(increments,.02))]
        # A smooth whole-path clock has a maximum derivative of 1.5.
        transfer_duration=1.5*float(transfer_times[-1]);settle_begin=7.+transfer_duration
        release_begin=settle_begin+1.;retreat_begin=release_begin+2.-a.port_retreat_overlap
        duration=retreat_begin+3.+a.close_duration-2.
        duration=float(np.ceil(duration/m.opt.timestep)*m.opt.timestep)
        transfer_positions=positions;transfer_rotations=Slerp(transfer_times,Rotation.from_matrix(rotations))
        transfer_left=np.array(left_positions);transfer_left_rotations=Slerp(transfer_times,Rotation.from_matrix(np.array(left_rotations)))
        shutil.copyfile(folder/'review.json',out/'transfer_review.json');shutil.copyfile(folder/'paths.npz',out/'transfer_paths.npz')
        if a.return_to_cup:
            reapproach=retreat_begin+3.;regrasp=reapproach+3.;return_begin=regrasp+5.
            cup_settle=return_begin+transfer_duration;cup_release=cup_settle+1.;cup_retreat=cup_release+2.
            return_schedule=dict(reapproach_s=reapproach,regrasp_s=regrasp,return_begin_s=return_begin,
                cup_settle_s=cup_settle,cup_release_s=cup_release,cup_retreat_s=cup_retreat)
            duration=float(np.ceil((cup_retreat+3.+a.close_duration-2.)/m.opt.timestep)*m.opt.timestep)
    def transfer_clock(t):
        if return_schedule and t>=return_schedule['return_begin_s']:
            return float(transfer_times[-1])*(1.-float(smooth((t-return_schedule['return_begin_s'])/transfer_duration)))
        return float(transfer_times[-1])*float(smooth((t-7.)/transfer_duration))
    def path_vector(values,clock):
        return np.array([np.interp(clock,transfer_times,values[:,i]) for i in range(values.shape[1])])
    modules=[Path(__file__).name,'reference_controller.py','balance.py','conic_balance.py','frozen_collision_plugins.py']
    if a.idle_sleep:modules+=['idle_key_sleep.py','idle_object_sleep.py','device_contact_scope.py']
    if transfer:modules+=['ftir_mount_audit.py','ftir_process_adapter.py','ftir_process.py']
    if a.simplify_static_housings:modules+=['exterior_housing_collision.py','device_contact_scope.py']
    modules=list(dict.fromkeys(modules))
    for n in modules:shutil.copyfile(HERE/n,out/n)
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_scene_sha256=sha(scene/'binding.json'),
        source_grasp_sha256=sha(grasp/'review.json'),source_reach_sha256=sha(reach/'review.json'),
        robot_model_sha256=sha(robot_path),source_sha256={n:sha(out/n) for n in modules},
        collision_plugins=plant_binding['collision_plugins'],candidate=a.candidate,proposal=proposal,
        operating_scene_binding_sha256=sha(out/'operating_scene_binding.json') if a.operating_scene else None,
        initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),physics_timestep_s=m.opt.timestep,
        planned_duration_s=duration,closing_duration_s=a.close_duration,finger_force_targets_n=weights.tolist(),mass_prior_kg=mass_prior,
        authored_grip_force_directions=normals.tolist(),
        contact_revision=contact_revision,trajectory_feedforward=a.trajectory_feedforward,
        follow_planned_com=a.follow_planned_com,controller_module='reference_controller.ReferenceController',
        grip_unload_lead_s=a.grip_unload_lead,
        native_sleep_revision=sleep_revision,release_stiffness_nm_per_rad=a.release_stiffness,
        static_housing_revision=housing_revision,
        operating_cover_revision=hinge_revision,
        wrist_integral=dict(enabled=a.wrist_integral,gain_per_s=2.,position_bound_m=.002,rotation_bound_rad=.05),
        controller_inputs='Own robot qpos/qvel including privileged root; authored grasp points, mass and schedule',
        thresholds=dict(intended_penetration_m=.00025,other_penetration_m=.00002,sole_penetration_m=.001,
            reference_environment_penetration_m=.00002,
            maximum_finger_force_n=4.,maximum_joint_excess_rad=.01,maximum_body_tilt_rad=.2,
            minimum_lift_m=.008,minimum_hold_s=1.,maximum_replacement_error_m=.002),
        opened_finger_positions=opened.tolist(),closed_finger_positions=closed.tolist())
    if transfer:
        contract.update(motion='cup_port_cup' if return_schedule else 'cup_to_port',source_transfer_sha256=sha(out/'transfer_review.json'),
            transfer_paths_sha256=sha(out/'transfer_paths.npz'),transfer_duration_s=transfer_duration,
            transfer_clock_knots_s=transfer_times.tolist(),release_begin_s=release_begin,
            retreat_begin_s=retreat_begin,settle_begin_s=settle_begin,
            initial_cover_open=True,maximum_wrist_path_speed_m_s=a.maximum_transfer_wrist_speed,
            maximum_joint_path_speed_rad_s=a.maximum_transfer_joint_speed,
            port_release_retreat_overlap_s=a.port_retreat_overlap,
            return_schedule=return_schedule,plant_resets_after_initialization=0,mount_audit_period_s=.005)
        contract['minimum_cover_open_angle_rad']=-.95
    if a.port_release_plan:
        release=a.port_release_plan.resolve();rc=json.loads((release/'review.json').read_text())
        assert rc['passed'] and rc['source_transfer_sha256']==sha(out/'transfer_review.json')
        assert rc['source_scene_sha256']==binding['world_sha256'] and rc['source_robot_sha256']==sha(robot_path)
        assert rc['finger_names']==finger_names and rc['paths_sha256']==sha(release/'paths.npz')
        shutil.copyfile(release/'review.json',out/'port_release_review.json')
        shutil.copyfile(release/'paths.npz',out/'port_release_paths.npz')
        contract.update(port_opened_finger_positions=rc['port_opened_finger_positions'],
            port_withdrawal_bow_m=rc['withdrawal_bow_m'],source_port_release_sha256=sha(out/'port_release_review.json'))
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    mujoco.mju_threadpool(d,4);body_torque=np.zeros(m.nu);trace=[];controls=[];violations=[];optical=[];tail=[]
    finger_bodies={m.body(c['part']).id for c in proposal['contacts']};peak=dict(other=0.,reference_environment=0.,intended=0.,sole=0.,force=0.,joint=0.,tilt=0.,drop=0.,lift=0.)
    ranges=m.jnt_range[m.actuator_trnid[:,0]];plantqa=m.jnt_qposadr[m.actuator_trnid[:,0]]
    hold=return_hold=0.;failure=None;begun=time.monotonic();force=np.zeros(6)
    position_integral=np.zeros(3);rotation_integral=np.zeros(3);tracking=[]
    mount_audit=None;mounted_tail=[];port_handoff_checked=False
    maximum_cover_angle=float(d.joint('nicolet_cover_hinge').qpos[0])
    if transfer:
        from ftir_mount_audit import NativeMountAudit
        mount_audit=NativeMountAudit(m)
    port_id=m.body('installed_pike_panel_source_frame').id
    controller=ReferenceController(cm,initial_q[qmap],path[:,qmap],make_recipe(contract),
        transfer_q[:,qmap] if transfer else None)
    for step in range(round(duration/m.opt.timestep)):
        t=motion_time(float(d.time))
        if step%control_steps==0:
            try:d.ctrl[:]=controller.torque(d.qpos[qmap],d.qvel[vmap],float(d.time))
            except RuntimeError as error:failure=str(error);break
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d);loads={b:0. for b in finger_bodies};supported=held=False
        relevant=robot|(m.geom_bodyid==ref_id)
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];g=tuple(map(int,c.geom));bs=set(map(int,m.geom_bodyid[list(g)]));parts=[names[i] for i in g]
            mujoco.mj_contactForce(m,d,int(ci),force)
            if ref_id in bs and force[0]>.001:
                support_id=cap_id if return_schedule else port_id if transfer else cap_id
                supported|=support_id in bs;held|=bool(finger_bodies.intersection(bs))
                if 'pike_reference_optical_face' in parts:optical.append(dict(time_s=float(d.time),parts=parts))
            if not np.any(robot[list(g)]):
                if ref_id in bs:
                    peak['reference_environment']=max(peak['reference_environment'],-float(c.dist))
                    if c.dist<-.00002 and len(violations)<10:
                        violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(c.dist),kind='reference_environment'))
                continue
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            intended='pike_reference_holder' in parts and bool(finger_bodies.intersection(bs))
            kind='sole' if sole else 'intended' if intended else 'other';peak[kind]=max(peak[kind],-float(c.dist))
            bound=.001 if sole else .00025 if intended else .00002
            if c.dist<-bound and len(violations)<10:violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(c.dist)))
            if ref_id in bs:
                for b in finger_bodies.intersection(bs):loads[b]+=max(0.,float(force[0]))
        peak['force']=max(peak['force'],max(loads.values()))
        values=d.qpos[plantqa];peak['joint']=max(peak['joint'],float(np.max(np.maximum(ranges[:,0]-values,values-ranges[:,1]))))
        peak['tilt']=max(peak['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peak['drop']=max(peak['drop'],root_z-float(d.qpos[2]));height=float(d.xpos[ref_id,2]-ref_initial[2]);peak['lift']=max(peak['lift'],height)
        holding_interval=7.<t<settle_begin if transfer else 10.<t<12.
        if holding_interval and held and not supported and height>.008:hold+=m.opt.timestep
        if return_schedule and return_schedule['return_begin_s']+1.<t<return_schedule['cup_settle_s']:
            if held and not supported and height>.008:return_hold+=m.opt.timestep
        final_retreat=return_schedule['cup_retreat_s'] if return_schedule else retreat_begin
        if t>final_retreat+2.:tail.append((supported,not held))
        if mount_audit and step%round(contract['mount_audit_period_s']/m.opt.timestep)==0:
            observation=mount_audit.observe(d)
            if t>retreat_begin+2. and (not return_schedule or t<return_schedule['reapproach_s']):
                mounted_tail.append(observation.valid and observation.object_id=='pike_reference')
        if return_schedule and t>=return_schedule['reapproach_s'] and not port_handoff_checked:
            port_handoff_checked=True
            if not mounted_tail or not all(mounted_tail):
                failure='Private evaluator rejected unsupported or misaligned reference before regrasp';break
        if step%control_steps==0:trace.append(np.r_[d.time,d.qpos,d.qvel])
        maximum_cover_angle=max(maximum_cover_angle,float(d.joint('nicolet_cover_hinge').qpos[0]))
        if violations or optical or peak['force']>4. or peak['joint']>.01 or peak['tilt']>.2 or peak['drop']>.05 or np.any(d.warning.number):
            failure='Private evaluator stopped a boundary violation';break
        if transfer and maximum_cover_angle>contract['minimum_cover_open_angle_rad']:
            failure='Private evaluator stopped loss of the required open sample bay';break
        if step%round(2./m.opt.timestep)==0:print(json.dumps(dict(time_s=float(d.time),lift_m=height,maximum_finger_n=peak['force'])),flush=True)
    np.savez_compressed(out/'trace.npz',samples=np.array(trace),motor_controls=np.array(controls),initial_qpos=initial_q,initial_qvel=initial_v,own_wrist_tracking=np.array(controller.tracking))
    destination=transfer_q[-1,m.joint('pike_reference_free').qposadr[0]:m.joint('pike_reference_free').qposadr[0]+3] if transfer and not return_schedule else ref_initial
    error=float(np.linalg.norm(d.xpos[ref_id]-destination))
    checks=dict(completed=failure is None and d.time>=duration-1e-8,lifted=peak['lift']>.008,held=hold>1.,
        returned=bool(tail) and all(s and c for s,c in tail),replacement=error<.002,contacts=not violations,
        optical_untouched=not optical,finger_forces=peak['force']<=4.,joint_limits=peak['joint']<=.01,
        body_stable=peak['tilt']<=.2 and peak['drop']<=.05,no_warnings=not np.any(d.warning.number),
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)))
    if transfer:
        checks['mounted_on_measurement_port']=bool(mounted_tail) and all(mounted_tail)
        checks['cover_stayed_open']=maximum_cover_angle<=contract['minimum_cover_open_angle_rad']
    if return_schedule:checks['held_during_return']=return_hold>1.
    report=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},passed_development_diagnostic=bool(all(checks.values())),
        failure=failure,peaks=peak,violations=violations,optical_contacts=optical[:10],hold_s=hold,replacement_error_m=error,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-begun,contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        qualified_reference_installation=False,qualified_complete_experiment=False)
    if transfer:report.update(motion=contract['motion'],final_mount_audit=mount_audit.diagnostics,
        intermediate_port_audit_samples=len(mounted_tail),return_to_cup=bool(return_schedule),return_hold_s=return_hold,
        maximum_cover_angle_rad=maximum_cover_angle)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
