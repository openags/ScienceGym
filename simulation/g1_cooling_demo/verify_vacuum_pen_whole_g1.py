"""Independent native replay of the staged free-G1 pen pickup/return diagnostic.

Checks every physical step and all 43 official motor limits. A pass remains a
development component: it does not qualify visual acquisition, device operation,
specimen handling, navigation, initial preparation or a complete experiment.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import sys

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--button',action='store_true',help='Verify the staged two-hand passive button operation and device gate')
    parser.add_argument('--suction-cycle',action='store_true',help='Also require native specimen lift, return, vent and withdrawal in the same continuous state')
    parser.add_argument('--apparatus-source',type=Path,help='Required original candidate for an existing-free-rest trial')
    args=parser.parse_args();run,out=[getattr(args,n).resolve() for n in ['run','output']]
    if args.suction_cycle:args.button=True
    r=json.loads((run/'review.json').read_text())
    assert r['world_sha256']==sha(run/'world.xml') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['source_sha256']==sha(run/('probe_vacuum_pen_button_g1.py' if args.button else 'probe_vacuum_pen_whole_g1.py'))
    if r.get('return_frame_calibration_sha256'):
        assert sha(run/'return_frame_calibration.json')==r['return_frame_calibration_sha256']
        assert json.loads((run/'return_frame_calibration.json').read_text())==r['return_frame_calibration']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    with np.load(run/'trace.npz') as z:
        controls=z['motor_controls'];samples=z['samples'];d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    mujoco.mj_forward(m,d);root_z=float(d.qpos[2]);pen_id=m.body('vacuum_pen').id;initial_z=float(d.xpos[pen_id,2])
    robot={m.body('pelvis').id};pen={pen_id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in pen:pen.add(b)
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    auxiliary_pair=None;auxiliary_force_peak=0.;auxiliary_contact_s=0.;aggregate_index=m.body('right_hand_index_1_link').id
    if r.get('auxiliary_grip_support'):
        assert r['auxiliary_support_review_sha256']==sha(run/'proximal_ring_support_review.json')
        audit=json.loads((run/'proximal_ring_support_review.json').read_text());revision=audit['proposed_auxiliary_support']
        assert revision==r['auxiliary_grip_support'] and revision['geoms']==['vacuum_pen_grip_ring_4','dex3_right_geom_15']
        assert revision['maximum_normal_force_n']==.5 and revision['maximum_penetration_m']==.00025
        assert revision['maximum_aggregate_index_force_n']==4. and not audit['source_failure_reclassified']
        auxiliary_pair=frozenset(m.geom(n).id for n in revision['geoms'])
    existing_rest=bool(r.get('existing_apparatus_rest'))
    if existing_rest!=(args.apparatus_source is not None):
        raise ValueError('Existing-rest replay must bind its original apparatus scene')
    apparatus_preserved=True;apparatus_binding=None;rest_drift=0.;rest0=None
    if existing_rest:
        source=args.apparatus_source;review=json.loads((source/'review.json').read_text())
        assert sha(source/'world.xml')==r['source_scene_sha256']==review['world_sha256']
        assert sha(source/'initial_state.json')==review['initial_state_sha256']
        source_model=mujoco.MjModel.from_xml_path(str(source/'world.xml'));source_data=mujoco.MjData(source_model)
        initial=json.loads((source/'initial_state.json').read_text())
        source_data.qpos[:]=initial['qpos'];source_data.qvel[:]=initial['qvel']
        apparatus_preserved=all(np.array_equal(source_data.joint(j).qpos,d.joint(source_model.joint(j).name).qpos)
            and np.array_equal(source_data.joint(j).qvel,d.joint(source_model.joint(j).name).qvel)
            for j in range(source_model.njnt) if int(m.joint(source_model.joint(j).name).bodyid[0]) not in robot)
        assert m.joint('pen_parking_rest_free').type==mujoco.mjtJoint.mjJNT_FREE
        rest0=d.body('pen_parking_rest').xpos.copy()
        apparatus_binding=dict(source_world_sha256=sha(source/'world.xml'),
            source_initial_state_sha256=sha(source/'initial_state.json'),source_review_sha256=sha(source/'review.json'))
    support_prefix='pen_rest_wedge_' if existing_rest else 'authored_support_'
    support={g for g in range(m.ngeom) if m.geom(g).name.startswith(support_prefix)}
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floor={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    coupon=m.body('optical_witness_white').id
    coupon_awake=True
    if r.get('active_specimen_sleep_revision'):
        revision=r['active_specimen_sleep_revision']
        assert revision['body']=='optical_witness_white' and revision['selected_policy']=='never'
        assert revision['acceptance_changed'] is False and all(revision['compiled_preservation'].values())
        assert m.tree_sleep_policy[m.body_treeid[coupon]]==mujoco.mjtSleepPolicy.mjSLEEP_NEVER
    relevant=np.isin(m.geom_bodyid,list(robot|pen|({coupon} if args.button else set())));names=[m.geom(g).name for g in range(m.ngeom)]
    cache={};force=np.zeros(6);held=released=0.;external=False;violations=[];relative0=None;compared=0
    maximum=dict(q_error=0.,v_error=0.,time_error_s=0.,finger_force_n=0.,body_tilt_rad=0.,
        body_drop_m=0.,held_drift_m=0.,joint_range_excess_rad=0.,grip_depth_m=0.,other_depth_m=0.,sole_depth_m=0.)
    motor_joints=m.actuator_trnid[:43,0];qa=m.jnt_qposadr[motor_joints];va=m.jnt_dofadr[motor_joints]
    motor_names=[m.joint(int(j)).name for j in motor_joints]
    source=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(source).getroot().findall('joint') if j.find('limit') is not None}
    low=np.array([float(limits[n]['lower']) for n in motor_names]);high=np.array([float(limits[n]['upper']) for n in motor_names])
    speeds=np.zeros(43);efforts=np.zeros(43);duration=float(r.get('planned_duration_s',8.))
    device=None;button_pressed=button_released=button_gripped=0.;device_command_error=0.;paint_contact=False
    button_cap=m.geom('vacuum_pen_button_cap').id;left_index=m.body('left_hand_index_1_link').id
    maximum.update(button_depression_m=0.,button_force_n=0.,adhesion_force_n=0.)
    if args.button:
        # Replay the frozen device implementation belonging to this run.
        # Later candidate revisions must not silently change historical evidence.
        module_name='sciencegym_vacuum_'+sha(run/'vacuum_pen_interface.py')
        spec=importlib.util.spec_from_file_location(module_name,run/'vacuum_pen_interface.py')
        module=importlib.util.module_from_spec(spec);sys.modules[module_name]=module;spec.loader.exec_module(module)
        kwargs={'contact_interface':True} if r.get('device_interface_profile') in {'external_contact_v1','external_contact_v2'} else {}
        device=module.NativeVacuumPen(m,**kwargs)
        if r.get('device_interface_profile'):assert device.profile==r['device_interface_profile']
    extra_hold=float(r.get('button_hold_seconds',.5))-.5
    button_delay=float(r.get('button_schedule_delay_s',0.))
    first_end=float(r.get('first_button_end_s',duration))
    coupon_initial=d.xpos[coupon].copy();coupon_rotation=d.xmat[coupon].reshape(3,3).copy()
    suction_active_s=unsupported_sample_s=returned_sample_s=0.
    maximum['coupon_lift_m']=0.
    sensors=None;sensor_error=0.;sensor_compared=0
    if r.get('sensors_sha256'):
        from observations import robot_joints
        assert not r['own_root_truth_used'] and not r['live_root_translation_input']
        assert r['sensors_sha256']==sha(run/'sensors.npz')
        for name,digest in r['sensor_source_sha256'].items():assert sha(run/name)==digest
        with np.load(run/'sensors.npz') as raw:sensors={k:raw[k] for k in raw.files}
        sensor_names=[m.joint(j).name for j in robot_joints(m)]
    camera=None;camera_steps={};camera_compared=0;rgb_error=depth_error=0.
    if r.get('native_head_depth_map_registration'):
        from tool_cameras import ToolCameras
        assert sensors is not None and r['camera_index_sha256']==sha(run/'camera_index.json')
        records=json.loads((run/'camera_index.json').read_text())
        assert len(records)==r['native_camera_frames']
        for record in records:
            assert sha(run/'camera_frames'/record['file'])==record['sha256'] and record['registration']['accepted']
            assert abs(sensors['time_s'][record['sensor_index']]-record['time_s'])<1e-8
            camera_steps[round(record['time_s']/m.opt.timestep)]=record
        assert len(camera_steps)==len(records)
        camera=ToolCameras(m)
    if args.suction_cycle:
        from ftir_mount_audit import NativeMountAudit
        mount=NativeMountAudit(m);port_geoms=np.array([m.geom(n).id for n in mount.geoms])
        painted=np.array(['paint' in n and m.geom_bodyid[g]==coupon for g,n in enumerate(names)])
    sample_stride=round(.001/m.opt.timestep) if existing_rest else 10
    for step,u in enumerate(controls):
        t=float(d.time);d.ctrl[:]=u
        if step in camera_steps:
            captured=camera.read(d);record=camera_steps[step]
            with np.load(run/'camera_frames'/record['file']) as raw:
                rgb_error=max(rgb_error,float(np.max(abs(captured['head_rgb'].astype(float)-raw['head_rgb']))))
                depth_error=max(depth_error,float(np.max(abs(captured['head_depth']-raw['head_depth']))))
            camera_compared+=1
        if sensors is not None and step%sample_stride==0:
            packet=dict(time_s=t,joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in sensor_names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in sensor_names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            for name,value in packet.items():sensor_error=max(sensor_error,float(np.max(abs(value-sensors[name][sensor_compared]))))
            sensor_compared+=1
        if device:
            device.update(d);device_command_error=max(device_command_error,abs(float(d.ctrl[43]-u[43])))
        mujoco.mj_step(m,d)
        if r.get('active_specimen_sleep_revision'):coupon_awake &= bool(d.tree_awake[m.body_treeid[coupon]])
        if rest0 is not None:rest_drift=max(rest_drift,float(np.linalg.norm(d.body('pen_parking_rest').xpos-rest0)))
        if step%sample_stride==0:
            row=samples[compared];compared+=1
            maximum['q_error']=max(maximum['q_error'],float(np.max(abs(row[1:1+m.nq]-d.qpos))))
            maximum['v_error']=max(maximum['v_error'],float(np.max(abs(row[1+m.nq:]-d.qvel))))
            maximum['time_error_s']=max(maximum['time_error_s'],abs(float(row[0]-d.time)))
        loads={b:0. for b in fingers};support_load=0.;other_support=False;button_force=0.;auxiliary_force=0.
        coupon_supported=False;coupon_support_load=0.
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];key=tuple(map(int,c.geom))
            if key not in cache:
                bs=set(map(int,m.geom_bodyid[list(key)]));ns=[names[g] for g in key]
                sole=bool(floor.intersection(key)) and any('ankle_roll_link_collision' in n for n in ns)
                auxiliary=auxiliary_pair is not None and frozenset(key)==auxiliary_pair
                grip=bool(bs&pen) and bool(bs&fingers) or auxiliary;button=args.button and button_cap in key and left_index in bs
                cache[key]=(bs,ns,sole,grip,button,auxiliary)
            bs,ns,sole,grip,button,auxiliary=cache[key]
            depth_name='sole_depth_m' if sole else 'grip_depth_m' if grip or button else 'other_depth_m'
            maximum[depth_name]=max(maximum[depth_name],-float(c.dist))
            if c.dist<(-.001 if sole else -.00025 if grip or button else -.00002) and len(violations)<20:
                violations.append(dict(time_s=float(d.time),parts=ns,penetration_m=-float(c.dist)))
            if bs&pen:
                mujoco.mj_contactForce(m,d,int(ci),force)
                if grip:
                    for b in bs&fingers:loads[b]+=max(0.,float(force[0]))
                    if auxiliary:auxiliary_force+=max(0.,float(force[0]))
                elif button:button_force+=max(0.,float(force[0]))
                elif support.intersection(key):
                    sign=1. if int(m.geom_bodyid[key[1]]) in pen else -1.
                    support_load+=sign*float((c.frame.reshape(3,3).T@force[:3])[2])
                elif force[0]>.001:other_support=True
            if args.button and coupon in bs and bool(bs&pen) and any('paint' in n for n in ns) and c.dist<=0.:paint_contact=True
            if args.suction_cycle and coupon in bs and not bs&pen:
                mujoco.mj_contactForce(m,d,int(ci),force)
                if force[0]>.0001:coupon_supported=True;coupon_support_load+=max(0.,float(force[0]))
        if args.suction_cycle:
            selected=np.any(painted[d.contact.geom],axis=1)&(d.contact.dist<=0.)
            gs=d.contact.geom[selected];other=np.where(painted[gs[:,0]],gs[:,1],gs[:,0])
            points=(d.contact.pos[selected]-d.xpos[mount.port])@d.xmat[mount.port].reshape(3,3)
            paint_contact|=bool(np.any(~np.isin(other,port_geoms)) or
                np.any(np.linalg.norm(points[:,:2]-mount.center_xy,axis=1)<mount.radius-1e-9))
        auxiliary_force_peak=max(auxiliary_force_peak,auxiliary_force)
        if auxiliary_force>.01:auxiliary_contact_s+=m.opt.timestep
        maximum['finger_force_n']=max(maximum['finger_force_n'],max(loads.values()),loads[aggregate_index]+auxiliary_force)
        maximum['body_tilt_rad']=max(maximum['body_tilt_rad'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        maximum['body_drop_m']=max(maximum['body_drop_m'],root_z-float(d.qpos[2]))
        maximum['joint_range_excess_rad']=max(maximum['joint_range_excess_rad'],float(np.max(np.maximum(low-d.qpos[qa],d.qpos[qa]-high))))
        speeds=np.maximum(speeds,abs(d.qvel[va]));efforts=np.maximum(efforts,abs(d.actuator_force[:43]))
        if 2.5<=t<4.:
            wrist=d.site('right_wrist_reference');relative=wrist.xmat.reshape(3,3).T@(d.xpos[pen_id]-wrist.xpos)
            if relative0 is None:relative0=relative.copy()
            maximum['held_drift_m']=max(maximum['held_drift_m'],float(np.linalg.norm(relative-relative0)))
            if min(loads.values())>.05 and support_load<.001 and not other_support and d.xpos[pen_id,2]-initial_z>.015:held+=m.opt.timestep
        if t>duration-1. and support_load>.8*.073*9.81 and max(loads.values())<.001 and not other_support:released+=m.opt.timestep
        if args.button:
            depression=-float(d.joint('vacuum_pen_button_slide').qpos[0])
            maximum['button_depression_m']=max(maximum['button_depression_m'],depression)
            maximum['button_force_n']=max(maximum['button_force_n'],button_force)
            maximum['adhesion_force_n']=max(maximum['adhesion_force_n'],abs(float(d.actuator_force[43])))
            if 4.+extra_hold<=t-button_delay<4.5+extra_hold:
                if depression>=.0015 and button_force>.02:button_pressed+=m.opt.timestep
                if min(loads.values())>.05:button_gripped+=m.opt.timestep
            if t>duration-1. and depression<=.0005 and button_force<.001:button_released+=m.opt.timestep
        if args.suction_cycle:
            active=bool(d.ctrl[43]>0.);suction_active_s+=m.opt.timestep if active else 0.
            lift=float(d.xpos[coupon,2]-coupon_initial[2]);maximum['coupon_lift_m']=max(maximum['coupon_lift_m'],lift)
            if first_end+2.<=t<first_end+3.5 and lift>.01 and active and not coupon_supported:
                unsupported_sample_s+=m.opt.timestep
            if t>duration-1. and coupon_support_load>.01 and not active:
                position_error=float(np.linalg.norm(d.xpos[coupon]-coupon_initial))
                angle=float(np.linalg.norm(Rotation.from_matrix(d.xmat[coupon].reshape(3,3)@coupon_rotation.T).as_rotvec()))
                if position_error<.001 and angle<.02:returned_sample_s+=m.opt.timestep
        external|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
        if step%10000==0:print(json.dumps(dict(time_s=float(d.time),q_error=maximum['q_error'])),flush=True)
    maximum['final_coupon_position_error_m']=float(np.linalg.norm(d.xpos[coupon]-coupon_initial))
    maximum['final_coupon_rotation_error_rad']=float(np.linalg.norm(Rotation.from_matrix(d.xmat[coupon].reshape(3,3)@coupon_rotation.T).as_rotvec()))
    motors=[dict(joint=n,speed_rad_s=float(speeds[i]),speed_limit_rad_s=float(limits[n]['velocity']),
        effort_nm=float(efforts[i]),effort_limit_nm=float(limits[n]['effort'])) for i,n in enumerate(motor_names)]
    checks=dict(source_runtime_passed=r['passed_development_button' if args.button else 'passed_development_component'],
        every_native_command_replayed=len(controls)==round(duration/m.opt.timestep),all_saved_states_compared=compared==len(samples),
        exact_position_replay=maximum['q_error']<1e-10,exact_velocity_replay=maximum['v_error']<1e-10,
        continuous_clock=maximum['time_error_s']<1e-10 and abs(float(d.time)-duration)<1e-8,
        free_robot=m.nmocap==m.neq==0 and m.joint(0).type==mujoco.mjtJoint.mjJNT_FREE,
        no_fixture_joint=mujoco.mj_name2id(m,mujoco.mjtObj.mjOBJ_JOINT,'test_fixture_vertical')<0,
        no_suction_command=bool(m.nu==44 and np.all(controls[:,43]==0.)),
        source_motor_limits=all(x['speed_rad_s']<=x['speed_limit_rad_s']+.001 and x['effort_nm']<=x['effort_limit_nm']+1e-8 for x in motors),
        joint_ranges=maximum['joint_range_excess_rad']<=.01,
        body_stable=maximum['body_tilt_rad']<=.2 and maximum['body_drop_m']<=.05,
        three_finger_unsupported_hold=held>1.49,passive_support_after_release=released>.99,
        grip_drift=maximum['held_drift_m']<.002,contact_bounds=not violations,
        finger_forces=maximum['finger_force_n']<=4.,no_external_forces=not external,
        no_numerical_warnings=not np.any(d.warning.number))
    if existing_rest:
        checks.update(original_apparatus_initial_state_preserved=apparatus_preserved,
            free_rest_position_retained=rest_drift<=.001)
    if args.button:
        for name in ['no_suction_command','three_finger_unsupported_hold','passive_support_after_release','grip_drift']:checks.pop(name)
        checks.update(native_button_depressed=button_pressed>.45,native_button_released=button_released>.95,
            native_three_finger_grip_during_press=button_gripped>.49,
            native_device_command_replay=device_command_error==0.,native_device_events=device.events==r['device_events'],
            bounded_adhesion=maximum['adhesion_force_n']<=.080000001,
            button_force=maximum['button_force_n']<=4.,no_paint_contact=not paint_contact)
    if args.suction_cycle:
        checks['source_runtime_passed']=r['passed_development_suction_cycle']
        checks.update(native_seal_hold=suction_active_s>3.,unsupported_specimen=unsupported_sample_s>1.49,
            specimen_return_and_vent=returned_sample_s>.99)
        if r.get('active_specimen_sleep_revision'):checks['active_specimen_continuous_dynamics']=bool(coupon_awake)
    if sensors is not None:checks.update(native_sensor_replay=sensor_error<1e-8,all_sensor_packets_compared=sensor_compared==len(sensors['time_s']))
    if auxiliary_pair is not None:checks['bounded_auxiliary_grip_support']=auxiliary_contact_s>.05 and auxiliary_force_peak<=.5
    if camera is not None:
        camera.close()
        checks.update(native_camera_replay=rgb_error==0. and depth_error<1e-8,
            all_camera_frames_compared=camera_compared==len(camera_steps))
    result=dict(scope=__doc__,passed_independent_full_body_probe=bool(all(checks.values())),
        checks={k:bool(v) for k,v in checks.items()},maximum=maximum,held_s=held,released_s=released,
        native_steps=len(controls),samples_compared=compared,motor_limits=motors,violations=violations,
        source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),source_review_sha256=sha(run/'review.json'),
        source_urdf_sha256=sha(source),verifier_sha256=sha(Path(__file__)),sensor_isolation_qualified=False,
        qualified_complete_experiment=False)
    if existing_rest:result.update(apparatus_source=apparatus_binding,maximum_free_rest_drift_m=rest_drift,
        robot_initial_pose_is_staged=True,original_apparatus_preparation_credited=False)
    if camera is not None:result.update(camera_frames_compared=camera_compared,
        maximum_native_rgb_error=rgb_error,maximum_native_depth_error_m=depth_error,
        source_camera_index_sha256=sha(run/'camera_index.json'))
    if auxiliary_pair is not None:result.update(auxiliary_support_contact_s=auxiliary_contact_s,
        auxiliary_support_force_peak_n=auxiliary_force_peak,source_auxiliary_support_review_sha256=r['auxiliary_support_review_sha256'],
        previous_grasp_qualification_transferred=False)
    if args.button:
        result['passed_independent_button']=result.pop('passed_independent_full_body_probe')
        result.update(button_pressed_s=button_pressed,button_released_s=button_released,
            button_gripped_s=button_gripped,maximum_device_command_error=device_command_error,
            button_interface_sha256=sha(run/'vacuum_pen_interface.py'),initial_specimen_preplaced=True,
            specimen_transfer_qualified=False)
    if args.suction_cycle:
        result['passed_independent_suction_cycle']=result.pop('passed_independent_button')
        result.update(suction_active_s=suction_active_s,unsupported_sample_s=unsupported_sample_s,
            returned_sample_s=returned_sample_s,original_initial_specimen_handling_qualified=False)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    key='passed_independent_suction_cycle' if args.suction_cycle else 'passed_independent_button' if args.button else 'passed_independent_full_body_probe'
    raise SystemExit(0 if result[key] else 1)


if __name__=='__main__':main()
