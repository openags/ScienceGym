"""Native two-hand button operation in an explicitly staged full-room G1 scene.

The pen and coupon are initially placed in the screened instrument-port pose;
the hands are already nearby. Motor torques alone drive the free G1, passive
pen and passive button. This does not credit initial preparation, visual tool
acquisition or specimen transfer. Balance uses own-root truth by default;
sensor modes record their explicit inputs and estimation. The
device reads its native button/contact state, never a scheduled suction toggle.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from balance import Balance
from device_contact_scope import sha
from probe_vacuum_pen_hold import smooth
from vacuum_pen_interface import NativeVacuumPen
from held_pen_kinematics import estimate_pen_in_wrist
from vacuum_cup_compliance import add_cup_flexure
from ftir_mount_audit import NativeMountAudit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['path','fixture','robot','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--candidate',default='33')
    parser.add_argument('--press-depth',type=float,default=.0018,help='Authored wrist stroke including hand compliance; passive button travel remains unchanged')
    parser.add_argument('--explicit-button-contact',action='store_true',help='Use the declared pen contact response for the source left index/cap pair')
    parser.add_argument('--button-hold-seconds',type=float,default=.5,help='Physical settling interval at the commanded press before release')
    parser.add_argument('--encoder-align-cup',action='store_true',help='Align the acquired pen before button approach using own finger encoders and the authored initial port target')
    parser.add_argument('--cup-seating-m',type=float,default=0.,help='Bounded authored approach into the target surface; no specimen feedback')
    parser.add_argument('--compliant-cup',action='store_true',help='Explicit uncalibrated passive external-cup flexure; preserves neutral geometry and total inertia')
    parser.add_argument('--suction-cycle',action='store_true',help='Continue on the same native state through lift, return, button vent and withdrawal')
    parser.add_argument('--axial-cup-compliance',action='store_true',help='Add passive axial cup compression to isolate rim contact from small wrist motion')
    parser.add_argument('--grip-ramp-seconds',type=float,default=.25,help='Bounded motor-force ramp when acquiring the staged pen')
    parser.add_argument('--grip-normal-max',type=float,default=2.,help='Commanded three-finger barrel preload, 1 to 3 N; the original 4 N measured-force limit remains unchanged')
    parser.add_argument('--grip-preload-start-s',type=float,help='Retain the original 2 N acquisition, then blend to the requested preload over 0.5 s before button release')
    parser.add_argument('--external-contact-interface',action='store_true',help='External button/back-face contact operating model; no micro-sealing qualification')
    parser.add_argument('--suction-release-gap-m',type=float,default=0.,help='Bounded native adhesion release layer; actual contact is still required to start pickup')
    parser.add_argument('--barrel-contact-patch-m',type=float,default=0.,help='Explicit finite torsional contact length for the three finger/barrel pairs; uncalibrated external contact candidate')
    parser.add_argument('--return-frame-calibration',type=Path,help='Explicit prior-trial placement bias compensation, applied through wrist motor targets; no live specimen pose input')
    parser.add_argument('--active-specimen-awake',action='store_true',help='Keep the manipulated coupon in native dynamics so stable support remains force-auditable; idle devices may still sleep')
    parser.add_argument('--sensor-based-balance',action='store_true',help='Use native encoders/IMU and an authored initial stance prior instead of live root coordinates')
    parser.add_argument('--foot-contact-point-estimate',action='store_true',help='Use official foot-sphere geometry for the encoder/IMU stance estimate')
    parser.add_argument('--visual-map-balance',action='store_true',help='Correct the estimated work-station XY with native head depth and the public laboratory map')
    parser.add_argument('--proximal-ring-support-review',type=Path,help='Declare separately bounded proximal index support on the external rear rubber ring; this is a new grasp-contact revision')
    parser.add_argument('--unchanged-world-from',type=Path,help='Reject a controller comparison unless its world exactly matches the bound previous run')
    args=parser.parse_args();path,fixture,robot,out=[getattr(args,n).resolve() for n in ['path','fixture','robot','output']]
    if args.foot_contact_point_estimate and not args.sensor_based_balance:parser.error('Foot-point estimation requires sensor-based balance')
    if args.visual_map_balance and not args.foot_contact_point_estimate:parser.error('Visual map balance requires the foot-point sensor estimate')
    if not .0015<=args.press_depth<=.0035:parser.error('Candidate wrist stroke must be between 1.5 and 3.5 mm')
    if not .5<=args.button_hold_seconds<=2.:parser.error('Button hold must be between 0.5 and 2 seconds')
    if not 0.<=args.cup_seating_m<=.0003:parser.error('Cup seating must be within 0.3 mm')
    if args.cup_seating_m and not args.encoder_align_cup:parser.error('Cup seating requires encoder alignment')
    if args.axial_cup_compliance and not args.compliant_cup:parser.error('Axial compliance requires the declared cup model')
    if not .02<=args.grip_ramp_seconds<=.25:parser.error('Grip force ramp must be between 0.02 and 0.25 seconds')
    if not 1.<=args.grip_normal_max<=3.:parser.error('Barrel preload must be between 1 and 3 N')
    if args.grip_preload_start_s is not None and (not 3.<=args.grip_preload_start_s<=10. or args.grip_normal_max<2.):
        parser.error('Delayed preload requires a 3 to 10 s start and at least the original 2 N target')
    if not 0.<=args.suction_release_gap_m<=.0002 or args.suction_release_gap_m and not args.external_contact_interface:
        parser.error('A release layer up to 0.2 mm requires the explicit external-contact model')
    if not 0.<=args.barrel_contact_patch_m<=.001:parser.error('Finger torsional contact length is bounded to 1 mm')
    calibration=None;grip_revision=None
    if args.proximal_ring_support_review:
        if not args.suction_cycle:parser.error('Auxiliary support is scoped to the suction-cycle grasp revision')
        audit=json.loads(args.proximal_ring_support_review.read_text());grip_revision=audit['proposed_auxiliary_support']
        assert grip_revision['geoms']==['vacuum_pen_grip_ring_4','dex3_right_geom_15']
        assert grip_revision['maximum_normal_force_n']==.5 and grip_revision['maximum_penetration_m']==.00025
        assert grip_revision['maximum_aggregate_index_force_n']==4. and not audit['source_failure_reclassified']
    if args.return_frame_calibration:
        if not args.suction_cycle:parser.error('Return calibration requires the suction cycle')
        calibration=json.loads(args.return_frame_calibration.read_text())
        shift=np.asarray(calibration['translation_xy_m'],dtype=float);angle=float(calibration['yaw_rad'])
        if shift.shape!=(2,) or not np.isfinite(shift).all() or np.linalg.norm(shift)>.003 or not np.isfinite(angle) or abs(angle)>.06:
            parser.error('Return calibration is limited to 3 mm translation and 0.06 rad yaw')
        for item in calibration['evidence']:
            if sha(Path(item['path']))!=item['sha256']:raise ValueError('Return calibration evidence changed')
    extra_hold=args.button_hold_seconds-.5;duration=8.5+extra_hold;steps=round(duration/.0001)
    alignment_delay=2. if args.encoder_align_cup else 0.
    duration+=alignment_delay;steps=round(duration/.0001)
    first_button_end=duration
    if args.suction_cycle:
        if not args.encoder_align_cup:parser.error('The staged suction cycle requires cup alignment')
        duration=first_button_end+16.5;steps=round(duration/.0001)
    plan=json.loads((path/'review.json').read_text());fr=json.loads((fixture/'review.json').read_text())
    assert plan['passing_paths'] and fr['passed_component']
    assert plan['paths_sha256']==sha(path/'offline_paths.npz') and plan['world_sha256']==sha(plan['world'])
    grasp_file=Path(__file__).parent/'analysis/measurement_vacuum_pen_grasp_02/review.json'
    assert fr['source_grasp_sha256']==sha(grasp_file)
    proposal=json.loads(grasp_file.read_text())['candidates'][fr['candidate']]
    assert fr['candidate']==plan['alternate_grasp_index']
    xml=ET.parse(plan['world']).getroot();xml.find('option').set('timestep','.0001')
    fx=ET.parse(fixture/'world.xml').getroot()
    for pair in fx.findall('contact/pair'):
        finger=pair.get('geom1').removeprefix('hand_contact_')
        surfaces=[g for g in xml.findall(f".//body[@name='{finger}']/geom") if g.get('contype','1')!='0']
        assert len(surfaces)==1
        pair=deepcopy(pair);pair.set('geom1',surfaces[0].get('name'))
        if args.barrel_contact_patch_m:
            friction=pair.get('friction').split();friction[2]=str(args.barrel_contact_patch_m)
            pair.set('condim','4');pair.set('friction',' '.join(friction))
        xml.find('contact').append(pair)
    if args.explicit_button_contact:
        surfaces=[g for g in xml.findall(".//body[@name='left_hand_index_1_link']/geom") if g.get('contype','1')!='0']
        assert len(surfaces)==1
        # Same finite normal response used for the candidate pen/barrel pairs;
        # no geometry, passive button spring, travel, or acceptance is changed.
        ET.SubElement(xml.find('contact'),'pair',geom1=surfaces[0].get('name'),geom2='vacuum_pen_button_cap',
            condim='3',friction='1 1 .005 .0001 .0001',solref='.002 1',solimp='.99 .99 .0001')
    cup_revision=add_cup_flexure(xml,axial=args.axial_cup_compliance) if args.compliant_cup else None
    if args.suction_release_gap_m:
        for i in range(8):
            geom=xml.find(f".//geom[@name='vacuum_pen_lip_{i}']")
            # MuJoCo 3.16 uses margin for force generation and gap as an
            # additional detection buffer. Keep the physical surface at zero;
            # matching margin to gap would make the cup float above copper.
            geom.set('margin','0');geom.set('gap',str(args.suction_release_gap_m))
    sleep_revision=None;before_sleep=None
    if args.active_specimen_awake:
        if not args.suction_cycle:parser.error('Active specimen dynamics is scoped to the suction cycle')
        before_sleep=mujoco.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'))
        body=xml.find(".//body[@name='optical_witness_white']")
        sleep_revision=dict(body='optical_witness_white',previous_xml_policy=body.get('sleep','auto'),
            selected_policy='never',runtime_wake_command=False,acceptance_changed=False,
            reason='Keep the manipulated object active for continuous support-force evaluation; native sleeping removes static support contacts',
            source='https://mujoco.readthedocs.io/en/stable/computation/')
        body.set('sleep','never')
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    if grip_revision is not None:(out/'proximal_ring_support_review.json').write_bytes(args.proximal_ring_support_review.read_bytes())
    if calibration is not None:(out/'return_frame_calibration.json').write_bytes(args.return_frame_calibration.read_bytes())
    for name in [Path(__file__).name,'balance.py','conic_balance.py','vacuum_pen_interface.py','probe_vacuum_pen_hold.py','held_pen_kinematics.py','vacuum_cup_compliance.py']:
        (out/name).write_bytes((Path(__file__).parent/name).read_bytes())
    if args.unchanged_world_from:
        previous=json.loads((args.unchanged_world_from/'review.json').read_text())
        if sha(out/'world.xml')!=previous['world_sha256'] or sha(args.unchanged_world_from/'world.xml')!=previous['world_sha256']:
            raise ValueError('Controller comparison changed the bound contact model; correct the request before running')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    if before_sleep is not None:
        fields=['geom_pos','geom_quat','geom_size','body_mass','body_inertia','body_ipos','body_iquat',
            'jnt_range','jnt_stiffness','dof_damping','dof_frictionloss','actuator_ctrlrange','actuator_forcerange',
            'pair_geom1','pair_geom2','pair_friction','pair_solref','pair_solimp']
        preservation={key:bool(np.array_equal(getattr(before_sleep,key),getattr(m,key))) for key in fields}
        assert all(preservation.values())
        selected=int(m.body_treeid[m.body('optical_witness_white').id])
        assert set(np.flatnonzero(m.tree_sleep_policy!=before_sleep.tree_sleep_policy))=={selected}
        assert m.tree_sleep_policy[selected]==mujoco.mjtSleepPolicy.mjSLEEP_NEVER
        sleep_revision.update(compiled_preservation=preservation,changed_tree=selected)
    trajectory=np.load(path/'offline_paths.npz')[args.candidate]
    if args.compliant_cup:
        source_model=mujoco.MjModel.from_xml_path(plan['world']);source_data=mujoco.MjData(source_model);source_data.qpos[:]=trajectory[0]
        for j in range(source_model.njnt):d.joint(source_model.joint(j).name).qpos[:]=source_data.joint(j).qpos
    else:d.qpos[:]=trajectory[0]
    mujoco.mj_forward(m,d)
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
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
            if args.foot_contact_point_estimate:mujoco.mj_forward(cm,cd)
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
            n=cm.joint(j).name;cd.joint(n).qpos[:]=d.joint(n).qpos;cd.joint(n).qvel[:]=d.joint(n).qvel
        mujoco.mj_forward(cm,cd)
    own_state();names=[cm.joint(int(j)).name for j in cm.actuator_trnid[:,0]]
    assert m.nu==44 and cm.nu==43 and m.neq==cm.neq==m.nmocap==0
    assert names==[m.joint(int(j)).name for j in m.actuator_trnid[:43,0]]
    qa=cm.jnt_qposadr[cm.actuator_trnid[:,0]];va=cm.jnt_dofadr[cm.actuator_trnid[:,0]]
    hands=np.array([i for i,n in enumerate(names) if '_hand_' in n])
    selector=np.eye(cm.nv)[:,va[hands]];native_qa=m.jnt_qposadr[m.actuator_trnid[:43,0]];native_va=m.jnt_dofadr[m.actuator_trnid[:43,0]]
    postures=trajectory[:,native_qa];initial_posture=cd.qpos[qa].copy()
    start={s:cd.site(s+'_wrist_reference').xpos.copy() for s in ['left','right']}
    rotations={s:cd.site(s+'_wrist_reference').xmat.reshape(3,3).copy() for s in ['left','right']}
    normal=d.body('vacuum_pen').xmat.reshape(3,3)[:,0].copy()
    # This target is supplied by the offline port setup, not read back during
    # execution. The initial scene remains a declared staged diagnostic.
    pen_target=np.eye(4);pen_target[:3,:3]=d.body('vacuum_pen').xmat.reshape(3,3)
    pen_target[:3,3]=d.body('vacuum_pen').xpos-np.array([0.,0.,args.cup_seating_m])
    aligned_position=start['right'].copy();aligned_rotation=rotations['right'].copy();acquired_frame=None;fit_error=None
    offsets=np.r_[np.linspace(.025,0.,26),np.linspace(-.0001,-.0018,18)]
    assert len(offsets)==len(trajectory)
    balance=Balance(cm,cd);balance.solver_backend='clarabel';balance.rotate_foot_constraints=True
    balance.com_target=cd.subtree_com[cm.body('pelvis').id].copy();balance.pelvis_rotation=cd.body('pelvis').xmat.reshape(3,3).copy()
    balance.palm_rotations={s:r.copy() for s,r in rotations.items()}
    device=NativeVacuumPen(m,contact_interface=args.external_contact_interface)
    position_integrals={s:np.zeros(3) for s in start};rotation_integrals={s:np.zeros(3) for s in start}
    local_normals=[]
    for c in proposal['contacts']:
        n=-np.r_[c['pen_contact_m'][:2],0.];n/=np.linalg.norm(n)
        local_normals.append(np.array(proposal['wrist_in_pen_rotation']).T@n)
    normals=np.array(local_normals);_,_,v=np.linalg.svd(normals.T);weights=v[-1];weights*=np.sign(weights.sum());weights*=args.grip_normal_max/weights.max()
    assert min(weights)>0.
    robot_bodies={m.body('pelvis').id};pen={m.body('vacuum_pen').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:robot_bodies.add(b)
        if int(m.body_parentid[b]) in pen:pen.add(b)
    fingers={m.body(c['part']).id for c in proposal['contacts']};index=m.body('left_hand_index_1_link').id
    auxiliary_pair=frozenset(m.geom(n).id for n in grip_revision['geoms']) if grip_revision else None
    aggregate_index=m.body('right_hand_index_1_link').id;auxiliary_force_peak=0.;auxiliary_contact_s=0.
    cap=m.geom('vacuum_pen_button_cap').id;coupon=m.body('optical_witness_white').id
    mount_audit=NativeMountAudit(m) if args.suction_cycle else None
    paint_geoms=np.array(['paint' in m.geom(g).name and m.geom_bodyid[g]==coupon for g in range(m.ngeom)])
    port_geoms=np.array([m.geom(n).id for n in mount_audit.geoms]) if mount_audit else np.array([],dtype=int)
    relevant=np.isin(m.geom_bodyid,list(robot_bodies|pen|{coupon}));geom_names=[m.geom(g).name for g in range(m.ngeom)]
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    urdf=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    specs={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    speed_limits=np.array([float(specs[n]['velocity']) for n in names]);ranges=m.jnt_range[m.actuator_trnid[:43,0]]
    q0=d.qpos.copy();v0=d.qvel.copy();root_z=float(d.qpos[2]);controls=[];samples=[];device_records=[];violations=[]
    sensor_sources={};initial_map_xy=cd.qpos[:2].copy()
    if args.sensor_based_balance:
        from quasistatic_walking import StanceEstimate
        sensor_files=['quasistatic_walking.py','observations.py']
        if args.foot_contact_point_estimate:
            from rolling_foot_odometry import RollingFootOdometry
            runtime_estimate=RollingFootOdometry(cm,cd,initial_map_xy)
            sensor_files+=['rolling_foot_odometry.py','odometry.py']
        else:runtime_estimate=StanceEstimate(cm,cd,initial_map_xy)
        if args.visual_map_balance:
            from tool_cameras import ToolCameras
            from map_localization import MapLocalization
            map_camera=ToolCameras(m);map_localizer=MapLocalization(cm,cd,width=640,height=480,pixel_center=.5,translation_axes=(0,1))
            (out/'camera_frames').mkdir()
            sensor_files+=['map_localization.py','tool_cameras.py','sensor_rendering.py']
        for name in sensor_files:
            (out/name).write_bytes(Path(__file__).with_name(name).read_bytes());sensor_sources[name]=sha(out/name)
    coupon_initial=d.body('optical_witness_white').xpos.copy();suction_active_s=unsupported_sample_s=returned_sample_s=0.
    maximum_coupon_lift=0.;initial_coupon_rotation=d.body('optical_witness_white').xmat.reshape(3,3).copy()
    force=np.zeros(6);cache={};body_torque=np.zeros(43);hand_torque=np.zeros(len(hands));failure=None;pressed=released=0.;started=time.monotonic()
    peaks=dict(button_depression_m=0.,left_button_force_n=0.,grip_force_n=0.,other_depth_m=0.,grip_depth_m=0.,sole_depth_m=0.,root_drop_m=0.,root_tilt_rad=0.)
    for step in range(steps):
        t=float(d.time)
        bt=t-alignment_delay
        distance=.025*(1.-smooth((bt-1.)/2.))-args.press_depth*smooth(bt-3.)+args.press_depth*smooth(bt-4.5-extra_hold)+.025*smooth((bt-5.5-extra_hold)/2.)
        carry_height=0.
        if args.suction_cycle:
            ct=t-first_button_end
            if ct>=0. and suction_active_s<.1:failure='No contact-qualified suction pickup before lift'
            carry_height=.015*(smooth(ct/2.)-smooth((ct-3.5)/2.)+smooth((ct-10.5)/2.))
            if ct>=0.:
                distance=.025*(1.-smooth((ct-6.)/2.))-args.press_depth*smooth(ct-8.)+args.press_depth*smooth(ct-12.5)+.025*smooth((ct-13.5)/2.)
        if step%10==0:
            try:own_state()
            except RuntimeError as exc:failure=str(exc);break
            position=np.clip(np.interp(-distance,-offsets,np.arange(len(offsets))),0.,len(offsets)-1.)
            a=int(position);b=min(a+1,len(offsets)-1);fraction=position-a
            posture=(1.-fraction)*postures[a]+fraction*postures[b]
            posture[hands]=initial_posture[hands]
            targets=dict(right=start['right'],left=start['left']+normal*(distance-.025))
            desired_rotations={s:r.copy() for s,r in rotations.items()}
            if args.encoder_align_cup:
                if acquired_frame is None and t>=.8:
                    acquired_frame,fit_error=estimate_pen_in_wrist(cm,cd,proposal)
                    desired=pen_target@np.linalg.inv(acquired_frame)
                    aligned_position=desired[:3,3];aligned_rotation=desired[:3,:3]
                alignment=smooth((t-1.)/2.)
                targets['right']=(1.-alignment)*start['right']+alignment*aligned_position
                delta=Rotation.from_matrix(aligned_rotation@rotations['right'].T).as_rotvec()
                desired_rotations['right']=Rotation.from_rotvec(alignment*delta).as_matrix()@rotations['right']
            for side in targets:targets[side]=targets[side]+np.array([0.,0.,carry_height])
            if calibration is not None:
                fraction=smooth((t-first_button_end-3.5)/2.)
                correction=Rotation.from_euler('z',fraction*calibration['yaw_rad']).as_matrix()
                center=pen_target[:3,3]+np.array([0.,0.,carry_height])
                shift=np.r_[calibration['translation_xy_m'],0.]*fraction
                for side in targets:
                    targets[side]=center+correction@(targets[side]-center)+shift
                    desired_rotations[side]=correction@desired_rotations[side]
            load=np.zeros(cm.nv);loads=[];wr=cd.site('right_wrist_reference').xmat.reshape(3,3)
            grip=smooth(t/args.grip_ramp_seconds)
            if args.grip_preload_start_s is not None:
                target=2.+(args.grip_normal_max-2.)*smooth((t-args.grip_preload_start_s)/.5)
                grip*=target/args.grip_normal_max
            for c,n,w in zip(proposal['contacts'],normals,weights):
                body=cm.body(c['part']).id;point=cd.xpos[body]+cd.xmat[body].reshape(3,3)@c['hand_local_point_m']
                vector=grip*(wr@n*w+np.array([0.,0.,.073*9.81/3.]))
                loads.append(dict(body=c['part'],point=point,force=vector))
                jp=np.zeros((3,cm.nv));jr=np.zeros((3,cm.nv));mujoco.mj_jac(cm,cd,jp,jr,point,body);load+=jp.T@vector
            if step%100==0:
                adjusted={}
                for side in start:
                    wrist=cd.site(side+'_wrist_reference');position_integrals[side]+=2.*.01*(targets[side]-wrist.xpos)
                    position_integrals[side]*=min(1.,.002/max(np.linalg.norm(position_integrals[side]),1e-12))
                    err=Rotation.from_matrix(desired_rotations[side]@wrist.xmat.reshape(3,3).T).as_rotvec()
                    rotation_integrals[side]+=2.*.01*err;rotation_integrals[side]*=min(1.,.1/max(np.linalg.norm(rotation_integrals[side]),1e-12))
                    balance.palm_rotations[side]=Rotation.from_rotvec(rotation_integrals[side]).as_matrix()@desired_rotations[side]
                    adjusted[side]=targets[side]+position_integrals[side]
                try:body_torque=balance.torque(targets=adjusted,posture=posture,dt=.01,surface_forces=loads)
                except RuntimeError as exc:failure=str(exc);break
            mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            values,axes=np.linalg.eigh(np.linalg.inv(selector.T@np.linalg.solve(mass,selector)))
            kp=np.minimum(3.,.25*values/.001**2);kd=np.minimum(2*np.sqrt(kp*values),.4*values/.001)
            hand_torque=(cd.qfrc_bias-cd.qfrc_passive+load)[va[hands]]+axes@(kp*(axes.T@(posture[hands]-cd.qpos[qa[hands]]))-kd*(axes.T@cd.qvel[va[hands]]))
        d.ctrl[:43]=body_torque;d.ctrl[hands]=hand_torque;state=device.update(d)
        d.ctrl[:]=np.clip(d.ctrl,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1]);controls.append(d.ctrl.copy())
        mujoco.mj_step(m,d)
        if step%10==0:samples.append(np.r_[d.time,d.qpos,d.qvel]);device_records.append([t,*[state[k] for k in ['button_pressed','native_seal','adhesion_active']]])
        finger_loads={b:0. for b in fingers};button_force=0.;coupon_other_support=False;coupon_support_force=0.;auxiliary_force=0.
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];key=tuple(map(int,c.geom))
            if key not in cache:
                bs=set(map(int,m.geom_bodyid[list(key)]));ns=[geom_names[g] for g in key]
                sole=bool(floors.intersection(key)) and any('ankle_roll_link_collision' in n for n in ns)
                auxiliary=auxiliary_pair is not None and frozenset(key)==auxiliary_pair
                grip_contact=bool(bs&pen) and bool(bs&fingers) or auxiliary;button=cap in key and index in bs
                cache[key]=(bs,ns,sole,grip_contact,button,auxiliary)
            bs,ns,sole,grip_contact,button,auxiliary=cache[key];bound=.001 if sole else .00025 if grip_contact or button else .00002
            depth_key='sole_depth_m' if sole else 'grip_depth_m' if grip_contact or button else 'other_depth_m'
            peaks[depth_key]=max(peaks[depth_key],-float(c.dist))
            if c.dist<-bound and len(violations)<10:violations.append(dict(time_s=float(d.time),parts=ns,penetration_m=-float(c.dist)))
            if grip_contact or button:
                mujoco.mj_contactForce(m,d,int(ci),force)
                if button:button_force+=max(0.,float(force[0]))
                if grip_contact:
                    for body in bs&fingers:finger_loads[body]+=max(0.,float(force[0]))
                if auxiliary:
                    auxiliary_force+=max(0.,float(force[0]))
            if coupon in bs and bool(bs&pen) and any('paint' in n for n in ns) and c.dist<=0.:failure='Pen touched paint'
            if args.suction_cycle and coupon in bs and not bs&pen:
                mujoco.mj_contactForce(m,d,int(ci),force)
                if force[0]>.0001:coupon_other_support=True;coupon_support_force+=max(0.,float(force[0]))
        if args.suction_cycle:
            selected=np.any(paint_geoms[d.contact.geom],axis=1)&(d.contact.dist<=0.)
            gs=d.contact.geom[selected];other=np.where(paint_geoms[gs[:,0]],gs[:,1],gs[:,0])
            local=(d.contact.pos[selected]-d.xpos[mount_audit.port])@d.xmat[mount_audit.port].reshape(3,3)
            # Preserve the existing source flat-specimen rule: outer port
            # annulus support is legal, paint/tool contact and aperture loading
            # are forbidden. Ordinary staging supports do not get this exception.
            legal=np.isin(other,port_geoms)&(np.linalg.norm(local[:,:2]-mount_audit.center_xy,axis=1)>=mount_audit.radius-1e-9)
            if not np.all(legal):failure='Forbidden painted-face contact outside the source port-support rule'
        auxiliary_force_peak=max(auxiliary_force_peak,auxiliary_force)
        if auxiliary_force>.01:auxiliary_contact_s+=m.opt.timestep
        depression=-float(d.joint('vacuum_pen_button_slide').qpos[0]);peaks['button_depression_m']=max(peaks['button_depression_m'],depression)
        peaks['left_button_force_n']=max(peaks['left_button_force_n'],button_force)
        peaks['grip_force_n']=max(peaks['grip_force_n'],max(finger_loads.values()),finger_loads[aggregate_index]+auxiliary_force)
        peaks['root_drop_m']=max(peaks['root_drop_m'],root_z-float(d.qpos[2]));peaks['root_tilt_rad']=max(peaks['root_tilt_rad'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        if 4.+extra_hold<=bt<4.5+extra_hold and depression>=.0015 and button_force>.02:pressed+=m.opt.timestep
        if t>duration-1. and depression<=.0005 and button_force<.001:released+=m.opt.timestep
        if state['adhesion_active']:suction_active_s+=m.opt.timestep
        sample_lift=float(d.xpos[coupon,2]-coupon_initial[2]);maximum_coupon_lift=max(maximum_coupon_lift,sample_lift)
        if args.suction_cycle:
            ct=t-first_button_end
            if 2.<=ct<3.5 and sample_lift>.01 and state['adhesion_active'] and not coupon_other_support:
                unsupported_sample_s+=m.opt.timestep
            if t>duration-1. and coupon_support_force>.01 and not state['adhesion_active']:
                sample_error=float(np.linalg.norm(d.xpos[coupon]-coupon_initial))
                angle=float(np.linalg.norm(Rotation.from_matrix(d.body('optical_witness_white').xmat.reshape(3,3)@initial_coupon_rotation.T).as_rotvec()))
                if sample_error<.001 and angle<.02:returned_sample_s+=m.opt.timestep
        if violations:failure='Native contact bound exceeded'
        if auxiliary_force_peak>.5:failure='Declared proximal ring support force exceeded 0.5 N'
        if peaks['grip_force_n']>4. or peaks['left_button_force_n']>4.:failure='Finger force exceeded'
        if np.any(abs(d.qvel[native_va])>speed_limits+.001):failure='Source joint speed exceeded'
        if np.max(np.maximum(ranges[:,0]-d.qpos[native_qa],d.qpos[native_qa]-ranges[:,1]))>.01:failure='Source joint range exceeded'
        if peaks['root_drop_m']>.05 or peaks['root_tilt_rad']>.2:failure='Body stability bound exceeded'
        if np.any(d.warning.number) or np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='Numerical warning or external force'
        if step%5000==0:print(json.dumps(dict(time_s=float(d.time),wall_s=time.monotonic()-started,button_depression_m=depression,device=state,sample_lift_m=sample_lift)),flush=True)
        if failure:break
    np.savez_compressed(out/'trace.npz',initial_qpos=q0,initial_qvel=v0,motor_controls=np.asarray(controls),samples=np.asarray(samples),device_state=np.asarray(device_records))
    if sensor_packets:np.savez_compressed(out/'sensors.npz',**{k:np.array([p[k] for p in sensor_packets]) for k in sensor_packets[0]})
    if map_camera is not None:
        map_camera.close();map_localizer.close()
        (out/'camera_index.json').write_text(json.dumps(map_frames,indent=2)+'\n')
    checks=dict(completed=failure is None and len(controls)==steps,native_button_depressed=pressed>.45,
        native_button_released=released>.95,contact_bounds=not violations,free_g1=m.neq==m.nmocap==0)
    if args.suction_cycle:checks.update(bounded_suction_hold=suction_active_s>3.,unsupported_sample_hold=unsupported_sample_s>1.49,
        sample_returned_and_vented=returned_sample_s>.99)
    if grip_revision is not None:checks['bounded_auxiliary_grip_support']=auxiliary_contact_s>.05 and auxiliary_force_peak<=.5
    result=dict(scope=__doc__,passed_development_button=bool(all(checks.values())),checks=checks,failure=failure,simulated_seconds=float(d.time),
        pressed_s=pressed,released_s=released,peaks=peaks,violations=violations,device_events=device.events,
        world_sha256=sha(out/'world.xml'),trace_sha256=sha(out/'trace.npz'),source_sha256=sha(out/Path(__file__).name),
        source_path_review_sha256=sha(path/'review.json'),source_fixture_review_sha256=sha(fixture/'review.json'),
        source_robot_sha256=sha(robot),own_root_truth_used=not args.sensor_based_balance,initial_specimen_preplaced=True,
        commanded_wrist_press_depth_m=args.press_depth,button_travel_unchanged=True,
        explicit_button_contact_response=args.explicit_button_contact,contact_response_is_calibrated=False,
        button_hold_seconds=args.button_hold_seconds,planned_duration_s=duration,
        button_schedule_delay_s=alignment_delay,encoder_align_cup=args.encoder_align_cup,cup_seating_m=args.cup_seating_m,
        acquired_feature_residual_m=fit_error,acquired_frame_in_wrist=None if acquired_frame is None else acquired_frame.tolist(),
        external_cup_compliance_revision=cup_revision,
        suction_cycle=args.suction_cycle,first_button_end_s=first_button_end,suction_active_s=suction_active_s,
        unsupported_sample_s=unsupported_sample_s,returned_sample_s=returned_sample_s,maximum_coupon_lift_m=maximum_coupon_lift,
        return_frame_calibration_sha256=sha(out/'return_frame_calibration.json') if calibration is not None else None,
        return_frame_calibration=calibration,
        active_specimen_sleep_revision=sleep_revision,
        painted_face_support_rule='Existing source flat-specimen outer port annulus only; no aperture or tool contact',
        grip_force_ramp_s=args.grip_ramp_seconds,
        grip_normal_target_max_n=args.grip_normal_max,
        grip_preload_start_s=args.grip_preload_start_s,
        unchanged_world_comparison=None if args.unchanged_world_from is None else dict(run=str(args.unchanged_world_from),review_sha256=sha(args.unchanged_world_from/'review.json')),
        device_interface_profile=device.profile,
        vacuum_micro_sealing_physics_qualified=False,
        native_suction_release_gap_m=args.suction_release_gap_m,release_layer_is_calibrated=False,
        finger_barrel_torsional_contact_length_m=args.barrel_contact_patch_m,barrel_contact_is_calibrated=False,
        mujoco_version=mujoco.__version__,
        adhesion_model_reference='https://mujoco.readthedocs.io/en/stable/XMLreference.html#actuator-adhesion',
        isolated_controller=False,robot_acquisition_qualified=False,specimen_transfer_qualified=False,qualified_complete_experiment=False)
    if args.suction_cycle:result['passed_development_suction_cycle']=bool(all(checks.values()))
    if args.sensor_based_balance:result.update(sensors_sha256=sha(out/'sensors.npz'),
        sensor_source_sha256=sensor_sources,runtime_base_estimation='Native encoder/IMU official foot-sphere odometry' if args.foot_contact_point_estimate else 'Native encoder/IMU level-floor stance estimate',
        initial_xy_prior_m=initial_map_xy.tolist(),initial_xy_source='Authored staged work stance',live_root_translation_input=False)
    if map_camera is not None:result.update(camera_index_sha256=sha(out/'camera_index.json'),native_camera_frames=len(map_frames),
        native_head_depth_map_registration=True,camera_mode=[640,480],camera_period_s=.5,first_camera_time_s=.5,
        correction_axes=[0,1],public_map_sha256=sha(robot),object_pose_input=False,physical_pose_reset=False)
    if grip_revision is not None:result.update(auxiliary_grip_support=grip_revision,
        auxiliary_support_review_sha256=sha(out/'proximal_ring_support_review.json'),
        auxiliary_support_contact_s=auxiliary_contact_s,auxiliary_support_force_peak_n=auxiliary_force_peak,
        previous_grasp_qualification_transferred=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='device_events'}),flush=True)
    raise SystemExit(0 if result['passed_development_button'] else 1)


if __name__=='__main__':main()
