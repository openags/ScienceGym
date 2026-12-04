"""Replay every motor command of a full-body specimen diagnostic independently.

The verifier does not run the controller and never copies saved intermediate
states into the plant. It grants no visual-control or complete-episode credit.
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

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def descendants(model, name):
    ids = {model.body(name).id}
    for body in range(model.nbody):
        if int(model.body_parentid[body]) in ids:
            ids.add(body)
    return ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['run', 'component', 'output']:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run, component, out = [getattr(args, name).resolve()
                           for name in ['run', 'component', 'output']]
    contract = json.loads((run/'contract.json').read_text())
    source = json.loads((run/'review.json').read_text())
    if contract.get('diagnostic_initialization'):raise ValueError('A retained-state suffix cannot qualify a complete specimen operation')
    fixture = json.loads((component/'review.json').read_text())
    assert source['contract_sha256'] == sha(run/'contract.json')
    assert source['trace_sha256'] == sha(run/'trace.npz')
    assert contract['world_sha256'] == sha(run/'world.xml')
    assert contract['component_review_sha256'] == sha(component/'review.json')
    for name, digest in contract['source_sha256'].items():
        assert sha(run/name) == digest, name
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    model = mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    data = mujoco.MjData(model)
    assert model.nu == 43 and model.neq == model.nmocap == 0
    assert abs(model.opt.timestep-contract['physics_timestep_s']) < 1e-15
    with np.load(run/'trace.npz') as trace:
        controls, samples = trace['motor_controls'], trace['samples']
        data.qpos[:] = trace['initial_qpos']
        data.qvel[:] = trace['initial_qvel']
    assert np.array_equal(data.qpos, contract['initial_qpos'])
    assert np.array_equal(data.qvel, contract['initial_qvel'])
    assert controls.shape[1] == model.nu
    assert samples.shape[1] == 1+model.nq+model.nv
    assert np.isfinite(controls).all() and np.isfinite(samples).all()
    sensors=None;sensor_error=0.;sensor_compared=0;sensor_stride=round(.001/model.opt.timestep)
    if contract.get('runtime_robot_state'):
        from observations import robot_joints
        assert contract['privileged_own_root_pose_used'] is False
        assert contract['runtime_robot_state']['live_root_translation_input'] is False
        assert source['sensors_sha256']==sha(run/'sensors.npz')
        with np.load(run/'sensors.npz') as raw:sensors={k:raw[k] for k in raw.files}
        sensor_names=[model.joint(j).name for j in robot_joints(model)]
    steps = {round(float(row[0])/model.opt.timestep)-1: i
             for i, row in enumerate(samples)}
    assert len(steps) == len(samples) and all(0 <= s < len(controls) for s in steps)
    mujoco.mj_forward(model, data)
    mujoco.mju_threadpool(data, 4)
    camera=None;camera_steps={};camera_compared=0;rgb_error=depth_error=0.
    if contract.get('runtime_robot_state',{}).get('native_head_depth_map_registration'):
        from tool_cameras import ToolCameras
        assert source['camera_index_sha256']==sha(run/'camera_index.json')
        records=json.loads((run/'camera_index.json').read_text())
        assert len(records)==source['native_camera_frames']
        for record in records:
            assert sha(run/'camera_frames'/record['file'])==record['sha256']
            assert record['registration']['accepted']
            assert abs(sensors['time_s'][record['sensor_index']]-record['time_s'])<1e-8
            camera_steps[round(record['time_s']/model.opt.timestep)]=record
        assert len(camera_steps)==len(records)
        camera=ToolCameras(model)
    robot, tool = descendants(model, 'pelvis'), descendants(model, 'tweezer')
    coupon, slide = model.body('optical_witness_white').id, model.body('materials_glass_slide').id
    initial_coupon, initial_root_z = data.xpos[coupon].copy(), float(data.qpos[2])
    flip=contract.get('flip_staging')
    root_times=root_delta=final_coupon_qpos=None
    if flip:
        path=Path(flip['plan']);plan=json.loads((path/'review.json').read_text())
        assert sha(path/'review.json')==flip['review_sha256']
        assert sha(path/'offline_paths.npz')==plan['paths_sha256'] and plan['release_and_exit_checked']
        with np.load(path/'offline_paths.npz') as z:planned=z[flip['candidate']]
        planned=np.insert(planned,81,planned[80],axis=0)
        root_times=np.asarray(flip['times_s']);root_delta=planned[:,2]-planned[0,2]
        address=int(model.joint('optical_witness_white_free').qposadr[0])
        final_coupon_qpos=planned[-1,address:address+7]
        assert len(root_times)==len(root_delta)
        support_bodies={model.body('staging_slide_'+side).id for side in ['a','b']}
    else:support_bodies={slide}
    imported = json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {model.geom(p['geom']).id for p in imported['parts'] if p['source_part'] in
              {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}}
    geom_names = [model.geom(g).name for g in range(model.ngeom)]
    grip_pairs = {frozenset([model.geom(p['geom1']).id, model.geom(p['geom2']).id])
                  for p in fixture['reference_hand_contact_revision']['interfaces']}
    finger_ids = {name: {b for b in robot if model.body(b).name.startswith('right_hand_'+name)}
                  for name in ['thumb', 'index', 'middle']}
    robot_geom = np.isin(model.geom_bodyid, list(robot))
    relevant_geom = robot_geom | (model.geom_bodyid == coupon)
    qa = model.jnt_qposadr[model.actuator_trnid[:, 0]]
    joint_ranges = model.jnt_range[model.actuator_trnid[:, 0]]
    urdf=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    source_limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    speeds=np.array([float(source_limits[model.joint(int(j)).name]['velocity']) for j in model.actuator_trnid[:,0]])
    va=model.jnt_dofadr[model.actuator_trnid[:,0]];speed_excess=0.
    limits, schedule = contract['acceptance'], fixture['schedule_s']
    peak = dict(coupon=0., other=0., grip=0., sole=0., joint=0., tilt=0., drop=0., lift=0.)
    finger_peak = {name: 0. for name in finger_ids}
    paint, violations, rows = set(), [], []
    hold = supported_tail = clear_tail = q_error = v_error = 0.
    root_height_error=0.
    compared = 0
    force = np.zeros(6);contact_metadata={}
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out/Path(__file__).name)
    started = time.monotonic()
    for step, command in enumerate(controls):
        now = float(data.time)
        if step in camera_steps:
            captured=camera.read(data);record=camera_steps[step]
            with np.load(run/'camera_frames'/record['file']) as raw:
                rgb_error=max(rgb_error,float(np.max(abs(captured['head_rgb'].astype(float)-raw['head_rgb']))))
                depth_error=max(depth_error,float(np.max(abs(captured['head_depth']-raw['head_depth']))))
            camera_compared+=1
        if sensors is not None and step%sensor_stride==0:
            packet=dict(time_s=now,
                joint_position=np.array([data.sensor(n+'_encoder').data[0] for n in sensor_names]),
                joint_velocity=np.array([data.sensor(n+'_velocity').data[0] for n in sensor_names]),
                imu_quaternion=data.sensor('imu_orientation').data.copy(),
                imu_gyro=data.sensor('imu_angular_velocity').data.copy())
            for name,value in packet.items():sensor_error=max(sensor_error,float(np.max(abs(value-sensors[name][sensor_compared]))))
            sensor_compared+=1
        mujoco.mj_step1(model, data)
        data.ctrl[:] = command
        mujoco.mj_step2(model, data)
        if step in steps:
            row = samples[steps[step]]
            compared += 1
            q_error = max(q_error, float(np.max(abs(data.qpos-row[1:1+model.nq]))))
            v_error = max(v_error, float(np.max(abs(data.qvel-row[1+model.nq:]))))
        loads = {name: 0. for name in finger_ids}
        supported = held = False
        # The vectorized filter skips irrelevant contacts, not physics steps.
        selected = np.flatnonzero(np.any(relevant_geom[data.contact.geom], axis=1))
        for ci in selected:
            contact = data.contact[int(ci)]
            geoms = tuple(int(g) for g in contact.geom)
            if geoms not in contact_metadata:
                bodies = tuple(int(model.geom_bodyid[g]) for g in geoms)
                names = tuple(geom_names[g] for g in geoms)
                robot_contact=any(robot_geom[g] for g in geoms)
                sole=bool(floors.intersection(geoms)) and any('ankle_roll_link_collision' in n for n in names)
                grip=frozenset(geoms) in grip_pairs
                kind='sole' if sole else 'grip' if grip else 'other'
                bound=limits['sole_penetration_m' if sole else 'hand_tool_penetration_m' if grip else 'other_robot_penetration_m']
                load_names=tuple(name for name,ids in finger_ids.items() if tool.intersection(bodies) and ids.intersection(bodies))
                contact_metadata[geoms]=(bodies,names,robot_contact,kind,bound,coupon in bodies,load_names)
            bodies,names,robot_contact,kind,bound,coupon_contact,load_names=contact_metadata[geoms]
            if coupon_contact or load_names:mujoco.mj_contactForce(model,data,int(ci),force)
            if coupon_contact:
                peak['coupon'] = max(peak['coupon'], -float(contact.dist))
                if force[0] > .001:
                    if any('paint' in name for name in names):
                        paint.add(names)
                    supported |= bool(support_bodies.intersection(bodies)) if flip and now>18. else slide in bodies
                    held |= bool(tool.intersection(bodies))
            if robot_contact:
                peak[kind] = max(peak[kind], -float(contact.dist))
                if contact.dist < -bound and len(violations) < 10:
                    violations.append(dict(time_s=float(data.time), parts=names,
                                           depth_m=-float(contact.dist), bound_m=bound))
            for name in load_names:loads[name] += max(0.,float(force[0]))
        for name in finger_peak:
            finger_peak[name] = max(finger_peak[name], loads[name])
        values = data.qpos[qa]
        peak['joint'] = max(peak['joint'], float(np.max(np.maximum(
            joint_ranges[:, 0]-values, values-joint_ranges[:, 1]))))
        peak['tilt'] = max(peak['tilt'], float(np.arccos(np.clip(data.body('pelvis').xmat[8], -1, 1))))
        peak['drop'] = max(peak['drop'], initial_root_z-float(data.qpos[2]))
        if flip:
            # Compare to the predeclared crouch, not an enlarged fall bound.
            expected=initial_root_z+float(np.interp(now,root_times,root_delta))
            root_height_error=max(root_height_error,abs(float(data.qpos[2])-expected))
        speed_excess=max(speed_excess,float(np.max(abs(data.qvel[va])-speeds)))
        lift = float(data.xpos[coupon, 2]-initial_coupon[2])
        peak['lift'] = max(peak['lift'], lift)
        if schedule['lift_end'] < now < schedule['hold_end'] and lift > .005 and held and not supported:
            hold += model.opt.timestep
        if now > (flip.get('exit_end_s',55.) if flip else schedule['retreat_end']):
            supported_tail += model.opt.timestep if supported else 0.
            clear_tail += model.opt.timestep if not held else 0.
        if step % round(.1/model.opt.timestep) == 0:
            rows.append([float(data.time), lift, *loads.values()])
        if step % round(5./model.opt.timestep) == 0:
            print(json.dumps(dict(replayed_seconds=float(data.time), q_error=q_error, v_error=v_error)), flush=True)
    displacement = float(np.linalg.norm(data.xpos[coupon]-initial_coupon))
    if camera is not None:camera.close()
    checks = dict(source_probe_passed=source['passed_full_body_development_probe'],
        complete_duration=data.time >= schedule['end']-1e-8,
        all_samples_compared=compared == len(samples), exact_native_positions=q_error < 1e-9,
        exact_native_velocities=v_error < 1e-8,
        motor_limits=np.all(controls >= model.actuator_ctrlrange[:, 0]-1e-12) and
                     np.all(controls <= model.actuator_ctrlrange[:, 1]+1e-12),
        joint_limits=peak['joint'] <= limits['maximum_joint_excess_rad'],
        finger_loads=max(finger_peak.values()) <= limits['maximum_finger_load_n'],
        contact_bounds=not violations and peak['coupon'] <= limits['coupon_penetration_m'],
        paint_untouched=not paint, lifted=peak['lift'] > .005, unsupported_hold=hold > 1.,
        returned_to_support=supported_tail > .9, released=clear_tail > .9,
        replacement=displacement < limits['replacement_error_m'],
        body_stable=peak['tilt'] <= limits['maximum_body_tilt_rad'] and peak['drop'] <= .05,
        no_external_forces=not(np.any(data.qfrc_applied) or np.any(data.xfrc_applied)),
        finite=np.isfinite(data.qpos).all() and np.isfinite(data.qvel).all(),
        no_warnings=not np.any(data.warning.number))
    flip_result=None
    if sensors is not None:
        checks.update(native_sensor_packets=sensor_error<1e-8,
            all_sensor_packets_compared=sensor_compared==len(sensors['time_s']))
    if camera is not None:checks.update(native_camera_replay=rgb_error==0. and depth_error<1e-8,
        all_camera_frames_compared=camera_compared==len(camera_steps))
    if flip:
        final_position_error=float(np.linalg.norm(data.xpos[coupon]-final_coupon_qpos[:3]))
        R=Rotation.from_quat(final_coupon_qpos[3:],scalar_first=True).as_matrix()
        final_rotation_error=float(np.linalg.norm(Rotation.from_matrix(R@data.xmat[coupon].reshape(3,3).T).as_rotvec()))
        checks.update(complete_duration=data.time>=flip.get('end_s',56.)-1e-8,replacement=final_position_error<limits['replacement_error_m'],
            orientation=final_rotation_error<.02,
            body_stable=peak['tilt']<=limits['maximum_body_tilt_rad'] and root_height_error<=flip['maximum_root_height_tracking_error_m'],
            source_motor_velocity_limits=speed_excess<=1e-6)
        flip_result=dict(final_position_error_m=final_position_error,final_rotation_error_rad=final_rotation_error,
            maximum_root_height_tracking_error_m=root_height_error,maximum_source_speed_excess_rad_s=speed_excess,
            official_urdf_sha256=sha(urdf),initial_tool_already_held=True,two_slides_prepositioned=True)
    np.savez_compressed(out/'contact_loads.npz', samples=np.array(rows))
    report = dict(scope=__doc__, checks={k: bool(v) for k, v in checks.items()},
        passed_independent_full_body_probe=bool(all(checks.values())),
        source_review_sha256=sha(run/'review.json'), source_trace_sha256=sha(run/'trace.npz'),
        source_contract_sha256=sha(run/'contract.json'), source_world_sha256=sha(run/'world.xml'),
        verifier_sha256=sha(out/Path(__file__).name), loads_sha256=sha(out/'contact_loads.npz'),
        steps_replayed=len(controls), samples_compared=compared, peaks=peak,
        maximum_finger_load_n=finger_peak, maximum_q_error=q_error, maximum_v_error=v_error,
        hold_s=hold, supported_tail_s=supported_tail, clear_tail_s=clear_tail,
        final_displacement_m=displacement, painted_contacts=sorted(paint), violations=violations,
        wall_seconds=time.monotonic()-started, simulated_seconds=float(data.time),
        qualified_sensor_isolated_manipulation=False, qualified_complete_experiment=False)
    if flip:report['flip_staging']=flip_result
    if sensors is not None:report.update(source_sensors_sha256=sha(run/'sensors.npz'),
        sensor_packets_compared=sensor_compared,maximum_sensor_error=sensor_error,
        live_root_translation_input=False)
    if camera is not None:report.update(camera_frames_compared=camera_compared,
        maximum_rgb_error=rgb_error,maximum_depth_error=depth_error,
        source_camera_index_sha256=sha(run/'camera_index.json'))
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report), flush=True)
    raise SystemExit(0 if report['passed_independent_full_body_probe'] else 1)


if __name__ == '__main__':
    main()
