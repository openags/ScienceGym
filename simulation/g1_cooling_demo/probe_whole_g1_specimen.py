"""Transfer a specimen fixture's commanded path to a free, motor-driven full G1.

Development diagnostic only: authored held-tool starting state, privileged own
root pose, and prerecorded finger position targets. This does not qualify visual
control, navigation, tool acquisition or a continuous experiment. Plant objects
are never reset after initialization; there are no external wrist/root forces.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from balance import Balance
from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_hand import ArmIK
from idle_key_sleep import bind as bind_idle_keys
from idle_object_sleep import bind as bind_idle_objects
from coupon_flip_commands import CouponFlipCommands


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','reach','component','controller_model','output']:p.add_argument(n,type=Path)
    p.add_argument('--tool-load-prior',action='store_true',
        help='Compensate the declared held-tool weight at its initial wrist-relative center of mass')
    p.add_argument('--duration-seconds',type=float,
        help='Short diagnostic only; a truncated run cannot qualify the complete operation')
    p.add_argument('--idle-object-sleep',action='store_true')
    p.add_argument('--wrist-pose-integral',action='store_true',
        help='Bounded own-wrist pose integral for precise long-tool positioning')
    p.add_argument('--sensor-based-balance',action='store_true',help='Update the runtime robot estimate using native encoders/IMU and fixed stance anchors; no live root translation input')
    p.add_argument('--foot-contact-point-estimate',action='store_true',help='Use the source foot collision spheres for height and velocity estimation, including foot rocking')
    p.add_argument('--visual-map-balance',action='store_true',help='Correct the own XY estimate from native head depth and the public map twice per second')
    p.add_argument('--wrist-self-clearance',action='store_true',help='Constrain the source wrist/palm geometry using encoders before contact, without changing collision shapes or acceptance')
    p.add_argument('--replacement-lowering-m',type=float,default=0.,
        help='Declared lowering adjustment before release so the specimen reaches its support')
    p.add_argument('--flip-plan',type=Path,help='Continue the original pickup into a screened flip, placement and tool withdrawal in the selected full lab')
    p.add_argument('--flip-candidate',default='0')
    p.add_argument('--diagnostic-initial-state-run',type=Path,help='Short suffix diagnostic from a retained physical state; never credits pickup or a full sequence')
    p.add_argument('--diagnostic-start-s',type=float,default=47.5)
    a=p.parse_args();scene,reach,component,controller,out=[getattr(a,n).resolve() for n in
        ['scene','reach','component','controller_model','output']]
    if not 0.<=a.replacement_lowering_m<=.0005:
        p.error('Replacement lowering must be between zero and 0.5 mm')
    if a.diagnostic_initial_state_run and (not a.flip_plan or not 18.<=a.diagnostic_start_s<48.):
        p.error('Suffix diagnostics require a flip plan and an airborne/placed state before release')
    if a.sensor_based_balance and a.diagnostic_initial_state_run:p.error('Sensor stance trials must begin from the declared authored initial state')
    if a.foot_contact_point_estimate and not a.sensor_based_balance:p.error('Foot-point estimation requires sensor-based balance')
    if a.visual_map_balance and not a.foot_contact_point_estimate:p.error('Visual map balance requires the foot-point sensor estimate')
    binding=json.loads((scene/'binding.json').read_text())
    cr=json.loads((component/'review.json').read_text())
    rr=json.loads((reach/'review.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256']==rr['world_sha256']==cr['source_scene_sha256']
    assert sha(reach/'review.json')==cr['source_reach_review_sha256']
    assert sha(component/'world.xml')==cr['world_sha256']
    assert sha(component/'component_trace.npz')==cr['component_trace_sha256']
    assert cr['passed_component'] and cr['externally_servoed_free_wrist']
    out.mkdir(parents=True,exist_ok=False)
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    xml=ET.parse(a.flip_plan/'world.xml' if a.flip_plan else scene/'world.xml');cx=ET.parse(component/'world.xml')
    for name in ['timestep','cone','impratio']:
        value=cx.find('option').get(name)
        if value is not None:xml.find('option').set(name,value)
    contacts=xml.find('contact');existing={frozenset([n.get('geom1'),n.get('geom2')]):n for n in contacts.findall('pair')}
    copied=[]
    for node in cx.findall('contact/pair'):
        key=frozenset([node.get('geom1'),node.get('geom2')])
        if key in existing:contacts.remove(existing[key])
        contacts.append(deepcopy(node));copied.append(dict(node.attrib))
    xml.write(out/'world.xml',encoding='unicode')
    sleep=bind_idle_keys(out/'world.xml')
    object_sleep=bind_idle_objects(out/'world.xml') if a.idle_object_sleep else None
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    fixture=mujoco.MjModel.from_xml_path(str(component/'world.xml'));fd=mujoco.MjData(fixture)
    cm=mujoco.MjModel.from_xml_path(str(controller));cd=mujoco.MjData(cm)
    with np.load(reach/'authored_candidates.npz') as z:
        initial_reach=z['qpos'][0]
    if a.flip_plan:
        old_scene=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));old_state=mujoco.MjData(old_scene)
        old_state.qpos[:]=initial_reach
        for j in range(old_scene.njnt):d.joint(old_scene.joint(j).name).qpos[:]=old_state.joint(j).qpos
        with np.load(a.flip_plan/'offline_paths.npz') as z:planning_start=z[a.flip_candidate][0]
        for side in ['a','b']:
            name='staging_'+side+'_materials_glass_slide_free';address=int(m.joint(name).qposadr[0])
            d.joint(name).qpos[:]=planning_start[address:address+7]
    else:d.qpos[:]=initial_reach
    with np.load(component/'component_trace.npz') as z:
        fd.qpos[:]=z['initial_qpos'];fd.qvel[:]=z['initial_qvel']
        wrist_commands=z['prescribed_wrist_poses'];finger_commands=z['own_hand_feedback']
    if a.replacement_lowering_m:
        times=np.arange(len(wrist_commands))*fixture.opt.timestep
        phase=cr['schedule_s']
        u=np.clip((times-phase['hold_end'])/(phase['lower_end']-phase['hold_end']),0.,1.)
        wrist_commands[:,2]-=a.replacement_lowering_m*u*u*(3.-2.*u)
    mujoco.mj_forward(fixture,fd)
    tool_mass=float(fixture.body_subtreemass[fixture.body('tweezer').id])
    tool_com_in_wrist=fd.body('right_wrist_yaw_link').xmat.reshape(3,3).T@(
        fd.subtree_com[fixture.body('tweezer').id]-fd.body('right_wrist_yaw_link').xpos)
    for j in range(fixture.njnt):
        name=fixture.joint(j).name
        if name=='probe_wrist_free':continue
        d.joint(name).qpos[:]=fd.joint(j).qpos
        d.joint(name).qvel[:]=fd.joint(j).qvel
    runtime_estimate=None;sensor_packets=[];map_camera=None;map_localizer=None;map_frames=[];next_map_time=.5
    def own_state():
        nonlocal next_map_time
        if runtime_estimate is not None:
            from observations import robot_joints
            packet=dict(time_s=float(d.time),depth=None,
                joint_position=np.array([d.sensor(cm.joint(j).name+'_encoder').data[0] for j in robot_joints(cm)]),
                joint_velocity=np.array([d.sensor(cm.joint(j).name+'_velocity').data[0] for j in robot_joints(cm)]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            runtime_estimate.update(packet)
            if a.foot_contact_point_estimate:mujoco.mj_forward(cm,cd)
            sensor_packets.append({k:v for k,v in packet.items() if k!='depth'})
            if map_camera is not None and packet['time_s']>=next_map_time-1e-8:
                images=map_camera.read(d);before=cd.qpos[:3].copy()
                registration=map_localizer.register(images['head_depth'],iterations=12,max_depth_difference_m=.12,huber_scale_m=.008)
                name=f'{len(map_frames):05d}.npz';np.savez_compressed(out/'camera_frames'/name,**images)
                map_frames.append(dict(time_s=packet['time_s'],sensor_index=len(sensor_packets)-1,file=name,
                    sha256=sha(out/'camera_frames'/name),initial_estimated_position_m=before.tolist(),registration=registration))
                if not registration['accepted']:raise RuntimeError('Native head depth did not resolve the manipulation work-station map')
                runtime_estimate.position[:]=cd.qpos[:3];runtime_estimate.previous=runtime_estimate.position.copy()
                mujoco.mj_forward(cm,cd);next_map_time=packet['time_s']+.5
            return
        for j in range(cm.njnt):
            name=cm.joint(j).name
            cd.joint(j).qpos[:]=d.joint(name).qpos
            cd.joint(j).qvel[:]=d.joint(name).qvel
        mujoco.mj_forward(cm,cd)
    own_state();ik=ArmIK(cm)
    wrist=fd.body('right_wrist_yaw_link')
    target_position=wrist.xpos.copy();target_rotation=wrist.xmat.reshape(3,3).copy()
    def initial_residual(q):
        cd.qpos[ik.qa]=q;mujoco.mj_kinematics(cm,cd)
        site=cd.site('right_wrist_reference')
        return np.r_[(site.xpos-target_position)/.01,
            Rotation.from_matrix(target_rotation@site.xmat.reshape(3,3).T).as_rotvec()/.1]
    fit=least_squares(initial_residual,np.clip(cd.qpos[ik.qa],ik.low,ik.high),
        bounds=(ik.low,ik.high),max_nfev=300,ftol=1e-11,xtol=1e-11,gtol=1e-11)
    error=initial_residual(fit.x);arm=fit.x
    pe,re=float(np.linalg.norm(error[:3])*.01),float(np.linalg.norm(error[3:])*.1)
    (out/'initial_reach_review.json').write_text(json.dumps(dict(position_error_m=pe,
        rotation_error_rad=re,passed=pe<=.0002 and re<=.004),indent=2)+'\n')
    if pe>.0002 or re>.004:raise ValueError('Initial clear held wrist is unreachable')
    for name,value in zip([cm.joint(int(j)).name for j in ik.joints],arm):d.joint(name).qpos[0]=value
    mujoco.mj_forward(m,d);own_state()
    initial_q,initial_v=d.qpos.copy(),d.qvel.copy()
    assert m.nu==cm.nu==43 and m.neq==cm.neq==m.nmocap==0
    assert abs(m.opt.timestep-fixture.opt.timestep)<1e-12
    names=[cm.joint(int(j)).name for j in cm.actuator_trnid[:,0]]
    assert names==[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    for field in ['actuator_ctrlrange','actuator_forcerange','actuator_gear']:
        assert np.array_equal(getattr(m,field),getattr(cm,field))
    right_names=[fixture.joint(int(j)).name for j in fixture.actuator_trnid[:,0]]
    right=np.array([names.index(n) for n in right_names])
    assert finger_commands.shape[1]==11
    qa,va=cm.jnt_qposadr[cm.actuator_trnid[:,0]],cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    left_ids=np.array([i for i,n in enumerate(names) if n.startswith('left_hand_')])
    selector=np.eye(cm.nv)[:,va[left_ids]]
    robot={m.body('pelvis').id};tool={m.body('tweezer').id}
    for bid in range(m.nbody):
        if int(m.body_parentid[bid]) in robot:robot.add(bid)
        if int(m.body_parentid[bid]) in tool:tool.add(bid)
    fingers={n:{b for b in robot if m.body(b).name.startswith('right_hand_'+n)} for n in ['thumb','index','middle']}
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floor={m.geom(p['geom']).id for p in imported['parts'] if p['source_part'] in
           {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    grip_pairs={frozenset([n['geom1'],n['geom2']]) for n in cr['reference_hand_contact_revision']['interfaces']}
    coupon=m.body('optical_witness_white').id;slide=m.body('materials_glass_slide').id
    def contact_kind(c):
        gs=[int(g) for g in c.geom];bs=[int(m.geom_bodyid[g]) for g in gs]
        ns=[m.geom(g).name for g in gs]
        sole=bool(floor.intersection(gs)) and any('ankle_roll_link_collision' in n for n in ns)
        grip=frozenset(ns) in grip_pairs
        return bs,ns,sole,grip
    initial_bad=[]
    for c in d.contact:
        bs,ns,sole,grip=contact_kind(c)
        if robot.intersection(bs) and c.dist<(-.001 if sole else -.00025 if grip else -.00002):
            initial_bad.append(dict(parts=ns,distance_m=float(c.dist)))
    (out/'initial_contact_review.json').write_text(json.dumps(dict(passed=not initial_bad,violations=initial_bad),indent=2)+'\n')
    if initial_bad:raise ValueError('Authored initial body contact is invalid')
    balance=Balance(cm,cd);balance.solver_backend='clarabel';balance.rotate_foot_constraints=True
    balance.com_target=cd.subtree_com[cm.body('pelvis').id].copy()
    balance.pelvis_rotation=cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations={s:cd.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
    wrist_separation=None
    if a.wrist_self_clearance:
        from robot_separation import RobotSeparation
        wrist_separation=RobotSeparation(cm,[('right_wrist_roll_link_collision_0','dex3_right_geom_1')],
            margin=.0006,activation=.004,frequency=20.)
    left_target=cd.site('left_wrist_reference').xpos.copy();posture=balance.posture.copy()
    flip=CouponFlipCommands(a.flip_plan,a.flip_candidate,cm) if a.flip_plan else None
    initial_com_target=balance.com_target.copy()
    arm_ids=np.array([names.index(cm.joint(int(j)).name) for j in ik.joints])
    source_files=[Path(__file__),*[HERE/n for n in ['balance.py','conic_balance.py','ftir_hand.py','idle_key_sleep.py','idle_object_sleep.py','frozen_collision_plugins.py','coupon_flip_commands.py']]]
    if a.sensor_based_balance:source_files.extend(HERE/n for n in ['quasistatic_walking.py','observations.py'])
    if a.foot_contact_point_estimate:source_files.extend(HERE/n for n in ['rolling_foot_odometry.py','odometry.py'])
    if a.visual_map_balance:source_files.extend(HERE/n for n in ['map_localization.py','tool_cameras.py','sensor_rendering.py'])
    if a.wrist_self_clearance:source_files.append(HERE/'robot_separation.py')
    for f in source_files:shutil.copyfile(f,out/f.name)
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_scene_sha256=binding['world_sha256'],
        component_review_sha256=sha(component/'review.json'),component_trace_sha256=cr['component_trace_sha256'],
        reach_sha256=sha(reach/'review.json'),controller_model_sha256=sha(controller),
        initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),idle_sleep_revision=sleep,
        idle_object_sleep_revision=object_sleep,
        copied_contact_pairs=copied,collision_plugins=binding['collision_plugins'],
        source_sha256={f.name:sha(out/f.name) for f in source_files},physics_timestep_s=float(m.opt.timestep),
        finger_control=dict(kp=12.,kd=.16,reference='prerecorded commanded targets, not live force feedback'),
        acceptance=dict(coupon_penetration_m=.00002,paint_contact_allowed=False,replacement_error_m=.001,
            hand_tool_penetration_m=.00025,other_robot_penetration_m=.00002,sole_penetration_m=.001,
            maximum_finger_load_n=4.,maximum_joint_excess_rad=.001,maximum_body_tilt_rad=.2),
        initial_tool_already_held=True,privileged_own_root_pose_used=not a.sensor_based_balance)
    if a.wrist_self_clearance:contract['wrist_clearance_controller']=dict(
        pairs=[['right_wrist_roll_link_collision_0','dex3_right_geom_1']],margin_m=.0006,activation_m=.004,
        source='Own encoder-derived official collision geometry',plant_contact_input=False,physical_acceptance_changed=False)
    if a.sensor_based_balance:
        from quasistatic_walking import StanceEstimate
        if a.foot_contact_point_estimate:
            from rolling_foot_odometry import RollingFootOdometry
            runtime_estimate=RollingFootOdometry(cm,cd,cd.qpos[:2])
        else:runtime_estimate=StanceEstimate(cm,cd,cd.qpos[:2])
        contract['runtime_robot_state']=dict(inputs=['native joint encoders','native joint velocities','native IMU quaternion','native IMU gyro'],
            initial_xy_prior=cd.qpos[:2].tolist(),initial_xy_source='Authored work stance for this preheld component',
            base_translation='Source foot-sphere kinematics and no-slip velocity integration' if a.foot_contact_point_estimate else 'No-slip level-floor stance estimate',live_root_translation_input=False,
            initial_tool_acquisition_credited=False,isolated_process=False)
        if a.visual_map_balance:
            from tool_cameras import ToolCameras
            from map_localization import MapLocalization
            map_camera=ToolCameras(m);map_localizer=MapLocalization(cm,cd,width=640,height=480,pixel_center=.5,translation_axes=(0,1))
            (out/'camera_frames').mkdir()
            contract['runtime_robot_state'].update(native_head_depth_map_registration=True,
                camera_mode=[640,480],camera_period_s=.5,first_camera_time_s=.5,
                correction_axes=[0,1],public_map_sha256=sha(controller),object_pose_input=False,physical_pose_reset=False)
    contract['held_tool_load_prior']=dict(enabled=a.tool_load_prior,mass_kg=tool_mass,
        center_of_mass_in_wrist_m=tool_com_in_wrist.tolist(),
        basis='Authored initial held-tool geometry and pinned source mass; no runtime tool-state feedback')
    contract['requested_diagnostic_duration_s']=a.duration_seconds
    contract['replacement_lowering_m']=a.replacement_lowering_m
    contract['wrist_pose_integral']=dict(enabled=a.wrist_pose_integral,gain_per_s=2.,
        translation_limit_m=.002,rotation_limit_rad=.05,observation='Own wrist kinematics only')
    if flip:
        contract['flip_staging']=dict(plan=str(a.flip_plan.resolve()),candidate=a.flip_candidate,
            review_sha256=flip.review_sha256,times_s=flip.times.tolist(),
            release_end_s=flip.release_end,exit_end_s=flip.exit_end,end_s=flip.end,
            continued_source_finger_release=flip.extended_release,
            initial_coupon_on_original_slide=True,initial_tool_already_held=True,
            two_ordinary_slides_prepositioned=True,slide_setup_executed=False,
            continuous_object_dynamics=True,planned_crouch_m=float(-np.min(flip.root_heights-flip.root_heights[0])),
            maximum_root_height_tracking_error_m=.05,source_whole_body_controller=True,
            candidate_modifies_apparatus_setup=True,selected_initial_state_unchanged=True)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    mujoco.mju_threadpool(d,4)
    initial_coupon=d.xpos[coupon].copy();schedule=cr['schedule_s'];controls=[];rows=[];violations=[]
    body_torque=np.zeros(m.nu);left_torque=np.zeros(len(left_ids));gravity=np.zeros(m.nu)
    peak=dict(coupon=0.,other=0.,grip=0.,sole=0.,load=0.,joint=0.,tilt=0.,drop=0.,lift=0.)
    hold=tail_support=tail_clear=0.;paint=set();failure=None;started=time.monotonic()
    stride=round(.001/m.opt.timestep);qp_stride=round(.01/m.opt.timestep)
    geom_names=[m.geom(g).name for g in range(m.ngeom)]
    relevant_geom=np.isin(m.geom_bodyid,list(robot|{coupon}))
    contact_metadata={}
    def cached_contact_kind(c):
        key=tuple(int(g) for g in c.geom)
        if key not in contact_metadata:
            bs=[int(m.geom_bodyid[g]) for g in key];ns=[geom_names[g] for g in key]
            sole=bool(floor.intersection(key)) and any('ankle_roll_link_collision' in n for n in ns)
            contact_metadata[key]=(bs,ns,sole,frozenset(ns) in grip_pairs)
        return contact_metadata[key]
    steps=len(wrist_commands)
    if flip:steps=round(flip.end/m.opt.timestep)
    if a.duration_seconds is not None:
        if not 0.<a.duration_seconds<=steps*m.opt.timestep:
            raise ValueError('Diagnostic duration must be positive and within the source path')
        steps=min(steps,round(a.duration_seconds/m.opt.timestep))
    hand_time=np.arange(steps)*m.opt.timestep
    if flip:
        hand_time=np.where(hand_time<flip.start,hand_time,
            np.where(hand_time<flip.release_start,18.,21.5+np.clip((hand_time-flip.release_start)/2.,0.,4. if flip.extended_release else 1.)))
    desired_commands=np.column_stack([np.interp(hand_time,finger_commands[:,0],finger_commands[:,4+i]) for i in range(7)])
    tracking=[]
    position_integral=np.zeros(3);rotation_integral=np.zeros(3)
    staging_slides={m.body('staging_slide_'+side).id for side in ['a','b']} if flip else set()
    root_height_error=0.;root_target_delta=0.;final_supported_s=final_released_s=0.
    first_step=0;trace_initial_q=initial_q.copy();trace_initial_v=initial_v.copy();initial_time=0.
    if a.diagnostic_initial_state_run:
        previous=a.diagnostic_initial_state_run
        previous_review=json.loads((previous/'review.json').read_text())
        previous_contract=json.loads((previous/'contract.json').read_text())
        assert previous_contract['world_sha256']==sha(out/'world.xml')
        assert previous_review['trace_sha256']==sha(previous/'trace.npz')
        with np.load(previous/'trace.npz') as saved:
            row=saved['samples'][np.searchsorted(saved['samples'][:,0],a.diagnostic_start_s)]
            own=saved['own_wrist_tracking'];own_row=own[max(0,np.searchsorted(own[:,0],row[0],side='right')-1)]
        assert row[0]<48.
        d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];d.time=float(row[0])
        mujoco.mj_forward(m,d);own_state()
        position_integral=own_row[7:10].copy();rotation_integral=own_row[10:13].copy()
        first_step=round(d.time/m.opt.timestep);initial_time=float(d.time)
        trace_initial_q=d.qpos.copy();trace_initial_v=d.qvel.copy()
        contract.update(initial_qpos=trace_initial_q.tolist(),initial_qvel=trace_initial_v.tolist(),initial_time_s=initial_time,
            diagnostic_initialization=dict(source=str(previous),source_trace_sha256=sha(previous/'trace.npz'),
                source_review_sha256=sha(previous/'review.json'),source_state_time_s=initial_time,
                original_root_reference_z_m=float(initial_q[2]),prefix_execution_credited=False,full_sequence_qualification_allowed=False))
        contract['flip_staging']['initial_coupon_on_original_slide']=False
        (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    for step in range(first_step,steps):
        t=float(d.time);command=wrist_commands[min(step,len(wrist_commands)-1)]
        desired=desired_commands[step]
        if step%stride==0 or step==first_step:
            try:own_state()
            except RuntimeError as error:failure=str(error);break
            if flip and t>=flip.start:
                command,posture,com_delta,root_target_delta=flip.at(t)
                balance.com_target[2]=initial_com_target[2]+com_delta
            posture[right]=desired
            if step%qp_stride==0 or step==first_step:
                rotation=Rotation.from_quat(command[3:],scalar_first=True).as_matrix()
                wrist=cd.site('right_wrist_reference')
                orientation_error=Rotation.from_matrix(rotation@wrist.xmat.reshape(3,3).T).as_rotvec()
                if a.wrist_pose_integral:
                    position_integral+=2.*.01*(command[:3]-wrist.xpos)
                    rotation_integral+=2.*.01*orientation_error
                    position_integral*=min(1.,.002/max(np.linalg.norm(position_integral),1e-12))
                    rotation_integral*=min(1.,.05/max(np.linalg.norm(rotation_integral),1e-12))
                controlled_position=command[:3]+position_integral
                controlled_rotation=Rotation.from_rotvec(rotation_integral).as_matrix()@rotation
                balance.palm_rotations['right']=controlled_rotation
                if not flip or t<flip.start:
                    target_arm,_,_=ik.solve(cd,controlled_position,controlled_rotation,posture[arm_ids])
                    posture[arm_ids]=target_arm
                future=flip.at(t+.001)[0] if flip and t>=flip.start else wrist_commands[min(step+stride,len(wrist_commands)-1)]
                velocity=(future[:3]-command[:3])/.001
                loads=[]
                if a.tool_load_prior:
                    wrist=cd.site('right_wrist_reference')
                    loads=[dict(body='right_wrist_yaw_link',
                        point=wrist.xpos+wrist.xmat.reshape(3,3)@tool_com_in_wrist,
                        force=np.array([0.,0.,tool_mass*9.81]))]
                try:
                    if wrist_separation is not None:balance.self_separation_constraints=wrist_separation.constraints(cd,t)
                    body_torque=balance.torque(targets=dict(left=left_target,right=controlled_position),
                        target_velocities={'right':velocity},posture=posture,dt=.01,surface_forces=loads)
                except RuntimeError as error:failure=str(error);break
                wrist=cd.site('right_wrist_reference')
                tracking.append(np.r_[t,wrist.xpos-command[:3],
                    orientation_error,position_integral,rotation_integral])
            gravity=(cd.qfrc_bias-cd.qfrc_passive)[va]
            mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            modes,U=np.linalg.eigh(np.linalg.inv(selector.T@np.linalg.solve(mass,selector)))
            kp=np.minimum(3.,.25*modes/.001**2);kd=np.minimum(2*np.sqrt(kp*modes),.4*modes/.001)
            left_torque=gravity[left_ids]+U@(kp*(U.T@(posture[left_ids]-cd.qpos[qa[left_ids]]))-
                kd*(U.T@cd.qvel[va[left_ids]]))
        mujoco.mj_step1(m,d)
        torque=body_torque.copy();torque[left_ids]=left_torque
        # Right finger encoders close the fast motor loop; no sample state enters.
        torque[right]=(gravity[right]+12.*(desired-d.qpos[m.jnt_qposadr[m.actuator_trnid[right,0]]])-
            .16*d.qvel[m.jnt_dofadr[m.actuator_trnid[right,0]]])
        d.ctrl[:]=np.clip(torque,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
        controls.append(d.ctrl.copy());mujoco.mj_step2(m,d)
        loads={n:0. for n in fingers};supported=held=False
        for ci in np.flatnonzero(np.any(relevant_geom[d.contact.geom],axis=1)):
            c=d.contact[int(ci)]
            bs,ns,sole,grip=cached_contact_kind(c)
            force=np.zeros(6);mujoco.mj_contactForce(m,d,ci,force)
            if coupon in bs:
                peak['coupon']=max(peak['coupon'],-float(c.dist))
                if force[0]>.001:
                    if any('paint' in n for n in ns):paint.add(tuple(ns))
                    supported|=(bool(staging_slides.intersection(bs)) if flip and t>flip.start else slide in bs)
                    held|=bool(tool.intersection(bs))
            if robot.intersection(bs):
                kind='sole' if sole else 'grip' if grip else 'other'
                peak[kind]=max(peak[kind],-float(c.dist))
                bound=.001 if sole else .00025 if grip else .00002
                if c.dist < -bound and len(violations)<10:violations.append(dict(time_s=float(d.time),parts=ns,depth_m=-float(c.dist),bound_m=bound))
            if tool.intersection(bs):
                for n,ids in fingers.items():
                    if ids.intersection(bs):loads[n]+=max(0.,float(force[0]))
        peak['load']=max(peak['load'],*loads.values())
        values=d.qpos[m.jnt_qposadr[m.actuator_trnid[:,0]]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
        peak['joint']=max(peak['joint'],float(np.max(np.maximum(ranges[:,0]-values,values-ranges[:,1]))))
        peak['tilt']=max(peak['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat.reshape(3,3)[2,2],-1,1))))
        peak['drop']=max(peak['drop'],float(initial_q[2]-d.qpos[2]))
        root_height_error=max(root_height_error,abs(float(d.qpos[2]-initial_q[2]-root_target_delta)))
        lift=float(d.xpos[coupon,2]-initial_coupon[2]);peak['lift']=max(peak['lift'],lift)
        if schedule['lift_end']<t<schedule['hold_end'] and lift>.005 and held and not supported:hold+=m.opt.timestep
        if t>schedule['retreat_end']:
            if supported:tail_support+=m.opt.timestep
            if not held:tail_clear+=m.opt.timestep
        if flip and t>flip.exit_end:
            if supported:final_supported_s+=m.opt.timestep
            if not held:final_released_s+=m.opt.timestep
        if step%stride==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
        if violations or paint or peak['coupon']>.00002 or peak['load']>4. or peak['joint']>.001 or peak['tilt']>.2 or (root_height_error if flip else peak['drop'])>.05 or np.any(d.warning.number):
            failure='Private evaluator stopped a development boundary violation';break
        if step%round(1./m.opt.timestep)==0:print(json.dumps(dict(seconds=float(d.time),lift_m=lift,maximum_finger_load_n=peak['load'])),flush=True)
    if map_camera is not None:
        map_camera.close();map_localizer.close()
        (out/'camera_index.json').write_text(json.dumps(map_frames,indent=2)+'\n')
    np.savez_compressed(out/'trace.npz',samples=np.array(rows),motor_controls=np.array(controls),
                        initial_qpos=trace_initial_q,initial_qvel=trace_initial_v,initial_time_s=initial_time,own_wrist_tracking=np.array(tracking))
    if sensor_packets:np.savez_compressed(out/'sensors.npz',**{k:np.array([p[k] for p in sensor_packets]) for k in sensor_packets[0]})
    displacement=float(np.linalg.norm(d.xpos[coupon]-initial_coupon))
    checks=dict(completed=failure is None and d.time>=schedule['end']-1e-8,
        lifted=peak['lift']>.005,held=hold>1.,returned=tail_support>.9,released=tail_clear>.9,
        replacement=displacement<.001,contact_bounds=not violations and peak['coupon']<=.00002,
        paint_untouched=not paint,finger_loads=peak['load']<=4.,joint_limits=peak['joint']<=.001,
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        body_stable=peak['tilt']<=.2 and peak['drop']<=.05,no_warnings=not np.any(d.warning.number))
    flip_result=None
    if flip:
        final_position_error=float(np.linalg.norm(d.xpos[coupon]-flip.final_coupon_qpos[:3]))
        target_rotation=Rotation.from_quat(flip.final_coupon_qpos[3:],scalar_first=True).as_matrix()
        final_rotation_error=float(np.linalg.norm(Rotation.from_matrix(target_rotation@d.xmat[coupon].reshape(3,3).T).as_rotvec()))
        checks.update(completed=failure is None and d.time>=flip.end-1e-8,
            returned=final_supported_s>.9,released=final_released_s>.9,
            replacement=final_position_error<.001,flipped=final_rotation_error<.02,
            body_stable=peak['tilt']<=.2 and root_height_error<=.05)
        flip_result=dict(final_position_error_m=final_position_error,final_rotation_error_rad=final_rotation_error,
            final_supported_s=final_supported_s,final_released_s=final_released_s,
            maximum_root_height_tracking_error_m=root_height_error)
    report=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},
        passed_full_body_development_probe=bool(all(checks.values())),failure=failure,peaks=peak,
        violations=violations,painted_contacts=sorted(paint),final_displacement_m=displacement,
        hold_s=hold,simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        qualified_sensor_isolated_manipulation=False,qualified_complete_experiment=False)
    if flip:report['flip_staging']=flip_result
    if sensor_packets:report.update(sensors_sha256=sha(out/'sensors.npz'),runtime_base_estimation='native_encoder_imu_stance',
        live_root_translation_input=False)
    if map_camera is not None:report.update(camera_index_sha256=sha(out/'camera_index.json'),native_camera_frames=len(map_frames),
        public_map_registration=True)
    if a.diagnostic_initial_state_run:
        report.update(passed_full_body_development_probe=False,
            diagnostic_initialization=contract['diagnostic_initialization'],suffix_executed_seconds=float(d.time-initial_time),
            passed_release_suffix_diagnostic=bool(all(v for k,v in checks.items() if k not in {'lifted','held'})))
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report.get('passed_release_suffix_diagnostic',report['passed_full_body_development_probe']) else 1)


if __name__=='__main__':main()
