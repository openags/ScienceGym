#!/usr/bin/env python3
"""Independently replay a continuous public-sensor Stage 7-8 run without executing controllers.

Re-integrates recorded motor controls from the sole initial state on the
unchanged physical plant (zero resets, zero controller execution) and checks:
- Exact position, velocity, 1 kHz encoder/IMU sensor, 2 Hz head-depth hash,
  and station RGB-D image replay.
- Declared passive slider friction-response alignment against the preserved
  pre-revision world and 600 s retention study (unchanged 0.8 N friction bound).
- Independent contact bounds (20 um unintended, 250 um intended, 1 mm sole,
  4.0 N finger/cover force, zero optical face contact), joint/body bounds,
  NativeMountAudit stability, cover/window closure, and FTIRProcedureAudit
  (BACKGROUND -> ENTER switches + physically qualified background receipt).
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from continuous_contact_audit import ContinuousContactAudit
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup
from observations import robot_joints
from sensor_rendering import depth_renderer
from tool_cameras import HeadDepthCamera

HERE = Path(__file__).resolve().parent


def max_err(a, b):
    a = np.asarray(a)
    b = np.asarray(b)
    if a.shape != b.shape:
        return float('inf')
    if np.array_equal(a, b):
        return 0.0
    diff = np.abs(a.astype(float) - b.astype(float))
    return float(diff.max()) if np.isfinite(diff).all() else float('inf')


def verify_slider_revision(run, c, m):
    rev = c.get('slider_friction_response_candidate')
    if rev is None:
        return True
    assert rev['friction_bound_n_unchanged'] is True
    assert rev['review_sha256'] == sha(run / 'slider_retention_review.json')
    retention = json.loads((run / 'slider_retention_review.json').read_text())
    assert retention['passed_passive_retention'] and retention['duration_s'] >= 600.0
    src_xml = run / rev['source_file']
    assert sha(src_xml) == rev['source_world_sha256'] == retention['source_world_sha256']
    with tempfile.TemporaryDirectory() as tmp:
        expected = Path(tmp) / 'world.xml'
        tree = ET.parse(src_xml)
        j = tree.find(".//joint[@name='nicolet_door_slide']")
        j.set('solreffriction', '.002 1')
        j.set('solimpfriction', '.9999 .9999 .0001')
        tree.write(expected, encoding='unicode')
        assert sha(expected) == c['world_sha256'] == sha(run / 'world.xml')
    dof = int(m.joint('nicolet_door_slide').dofadr[0])
    assert np.array_equal(m.dof_solref[dof], [0.002, 1.0])
    assert np.array_equal(m.dof_solimp[dof], [0.9999, 0.9999, 0.0001, 0.5, 2.0])
    assert m.dof_frictionloss[dof] == float(rev['source_attributes']['frictionloss'])
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()
    run = a.run.resolve()

    c = json.loads((run / 'contract.json').read_text())
    r = json.loads((run / 'review.json').read_text())
    for k, fn in [
        ('contract_sha256', 'contract.json'),
        ('trace_sha256', 'trace.npz'),
        ('sensors_sha256', 'sensors.npz'),
        ('device_process_sha256', 'device_process.json'),
        ('map_frames_index_sha256', 'map_frames_index.json'),
        ('camera_manifest_sha256', 'camera_manifest.json'),
    ]:
        assert r[k] == sha(run / fn), k
    assert c['world_sha256'] == sha(run / 'world.xml')
    assert c['prepared_setup_review_sha256'] == sha(run / 'prepared_setup_review.json')
    assert c['exterior_prior_sha256'] == sha(run / 'ftir_exterior_prior.npz')
    assert c['plant_initializations'] == 1 and c['plant_resets_after_initialization'] == 0
    assert c['privileged_root_feedback'] is False
    for name, digest in c['source_sha256'].items():
        assert sha(HERE / name) == digest, name

    m = mujoco.MjModel.from_xml_path(str(run / 'world.xml'))
    d = mujoco.MjData(m)
    assert m.nu == 43 and m.neq == 0 and m.nplugin == 0
    slider_ok = verify_slider_revision(run, c, m)

    prep = json.loads((run / 'prepared_setup_review.json').read_text())
    assert prep['passed_prepared_initial_conditions']
    setup = Setup(**prep['setup'])

    with np.load(run / 'trace.npz') as z:
        samples = z['samples']
        controls = z['motor_controls']
        phase_arr = z['phase']
        timesteps = z['native_timestep_s']
        active_keys = z['active_key']
        init_q = z['initial_qpos']
        init_v = z['initial_qvel']
        final_q = z['final_qpos']
        final_v = z['final_qvel']
    assert np.array_equal(init_q, c['initial_qpos']) and np.array_equal(init_v, c['initial_qvel'])
    assert len(timesteps) == len(controls) == len(active_keys)

    with np.load(run / 'sensors.npz') as z:
        sensors = {k: z[k] for k in z.files}
    map_frames = json.loads((run / 'map_frames_index.json').read_text())
    cam_manifest = json.loads((run / 'camera_manifest.json').read_text())
    for item in cam_manifest:
        assert sha(run / item['file']) == item['sha256']

    d.qpos[:] = init_q
    d.qvel[:] = init_v
    mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    # Independent evaluators
    robot_bodies = {m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:
            robot_bodies.add(b)
    robot_geoms = np.isin(m.geom_bodyid, list(robot_bodies))
    ref_body = m.body('pike_reference').id
    cup_body = m.body('pike_reference_cap').id
    fingers = {m.body(n).id for n in c['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in c['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in c['opening_intended_parts']}
    closing_fingers = {m.body(n).id for n in c['closing_finger_bodies']}
    closing_parts = {m.geom(n).id for n in c['closing_intended_parts']}
    imported = json.loads((HERE / 'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {
        m.geom(x['geom']).id
        for x in imported['parts']
        if x['source_part'] in {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}
    }
    qa_act = m.jnt_qposadr[m.actuator_trnid[:, 0]]
    ranges = m.jnt_range[m.actuator_trnid[:, 0]]
    sensor_names = tuple(c['sensor_joint_order'])
    assert sensor_names == tuple(m.joint(j).name for j in robot_joints(m))

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    adapter = NativeInstrumentAdapter(m)
    process = FTIRProcedureAudit()

    map_cam = HeadDepthCamera(m) if map_frames else None
    key_color = key_depth = key_opt = None
    if cam_manifest:
        key_color = mujoco.Renderer(m, height=360, width=640, max_geom=m.ngeom + 1000)
        key_depth = depth_renderer(m, 360, 640)
        key_opt = mujoco.MjvOption()
        key_opt.geomgroup[3] = 0
        key_opt.sitegroup[:] = 0

    phase_names = [ph['name'] for ph in c['phases']]
    base_dt = float(c['physics_timestep_s'])
    windows = c.get('numerical_timestep_schedule', [])
    rc = json.loads((Path(c['source_ref_sequence']) / 'reference_contract.json').read_text())
    ref_begin = c['phases'][2]['begin_s']

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        finger_force=0.0, cover_force=0.0, tilt=0.0, drop=0.0, joint=0.0,
    )
    root_z = float(d.qpos[2])
    cover_angle_peak = 0.0
    cover_open_retained = True
    cover_closed_retained = True
    window_closed_retained = True
    optical_touched = False
    external_forces = False
    warnings_seen = False
    violations = []
    mount_tail = []
    installed_tail = []
    hold = 0.0

    q_err = v_err = sensor_err = rgb_err = depth_err = 0.0
    map_hash_matches = 0
    si = qi = mi = fi = 0
    elapsed_us = 0
    next_log = 0.0
    started = time.monotonic()

    try:
        for step in range(len(controls)):
            dt = base_dt
            for w in windows:
                if w['begin_us'] <= elapsed_us < w['end_us']:
                    dt = w['timestep_s']
            assert timesteps[step] == dt, (step, timesteps[step], dt)
            m.opt.timestep = dt
            time_s = float(d.time)
            control_tick = (elapsed_us % 1000 == 0)
            audit_tick = (elapsed_us % 5000 == 0)
            phase_idx = next(i for i in reversed(range(len(c['phases']))) if elapsed_us >= round(c['phases'][i]['begin_s'] * 1e6))
            phase = phase_names[phase_idx]

            if control_tick and si < len(sensors['time_s']) and abs(time_s - sensors['time_s'][si]) < 1e-8:
                pkt = dict(
                    time_s=time_s,
                    joint_position=np.array([d.sensor(n + '_encoder').data[0] for n in sensor_names]),
                    joint_velocity=np.array([d.sensor(n + '_velocity').data[0] for n in sensor_names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),
                    imu_gyro=d.sensor('imu_angular_velocity').data.copy(),
                )
                for k, val in pkt.items():
                    sensor_err = max(sensor_err, max_err(val, sensors[k][si]))
                si += 1

            if map_cam is not None and mi < len(map_frames) and abs(time_s - map_frames[mi]['time_s']) < 1e-8:
                dm = map_cam.read(d)
                h = hashlib.sha256(np.ascontiguousarray(dm).tobytes()).hexdigest()
                if h == map_frames[mi]['sha256']:
                    map_hash_matches += 1
                mi += 1

            if key_color is not None and fi < len(cam_manifest) and abs(time_s - cam_manifest[fi]['time_s']) < 1e-8:
                key_color.update_scene(d, camera='head_rgb', scene_option=key_opt)
                rgb = key_color.render().copy()
                key_depth.update_scene(d, camera='head_depth', scene_option=key_opt)
                zd = key_depth.render().copy()
                with np.load(run / cam_manifest[fi]['file']) as cf:
                    rgb_err = max(rgb_err, max_err(rgb, cf['rgb']))
                    depth_err = max(depth_err, max_err(zd, cf['depth']))
                fi += 1

            u = controls[step]
            d.ctrl[:] = u
            mujoco.mj_step(m, d)
            elapsed_us += round(dt * 1e6)

            if control_tick and qi < len(samples):
                assert abs(samples[qi, 0] - d.time) < 1e-8
                q_err = max(q_err, max_err(d.qpos, samples[qi, 1:1 + m.nq]))
                v_err = max(v_err, max_err(d.qvel, samples[qi, 1 + m.nq:]))
                assert int(phase_arr[qi]) == phase_idx
                qi += 1

            contacts = contact_audit.observe(d, phase, int(active_keys[step]))
            for k, val in contacts['peaks'].items():
                peaks[k] = max(peaks[k], val)
            if contacts['violations'] and len(violations) < 20:
                violations.extend(contacts['violations'])
            optical_touched |= bool(contacts['optical_contact'])
            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))
            external_forces |= bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
            warnings_seen |= bool(np.any(d.warning.number))

            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            cover_angle_peak = max(cover_angle_peak, -cover_angle)
            if phase in {'handoff', 'reference', 'close_handoff'}:
                cover_open_retained &= (cover_angle <= -0.95)
            if phase in {'walk_handoff', 'station_keys'}:
                cover_closed_retained &= (abs(cover_angle) < 0.01)
                window_closed_retained &= (abs(float(d.joint('nicolet_door_slide').qpos[0])) < 0.001)

            if audit_tick:
                mount = mount_audit.observe(d)
                process.update(adapter.observe(d, setup=setup, mount=mount))
                if phase == 'reference':
                    local = time_s - ref_begin
                    dur = rc['closing_duration_s']
                    t_ref = local if local <= 4.0 else 4.0 + (local - 4.0) * 2.0 / dur if local < 4.0 + dur else local - (dur - 2.0)
                    if rc['retreat_begin_s'] + 2.0 < t_ref < rc['return_schedule']['reapproach_s']:
                        mount_tail.append(mount.valid and mount.object_id == 'pike_reference')
                if phase in {'close_handoff', 'close', 'walk_handoff', 'station_keys'}:
                    installed_tail.append(mount.valid and mount.object_id == 'pike_reference')

            if phase == 'reference':
                local = time_s - ref_begin
                dur = rc['closing_duration_s']
                t_ref = local if local <= 4.0 else 4.0 + (local - 4.0) * 2.0 / dur if local < 4.0 + dur else local - (dur - 2.0)
                if 7.0 < t_ref < rc['settle_begin_s'] and contacts['held'] and not contacts['supported']:
                    hold += dt

            if d.time >= next_log - 1e-8:
                print(json.dumps(dict(time_s=float(d.time), phase=phase, q_err=q_err, v_err=v_err, sensor_err=sensor_err)), flush=True)
                next_log += 10.0
    finally:
        if map_cam is not None:
            map_cam.close()
        if key_color is not None:
            key_color.close()
        if key_depth is not None:
            key_depth.close()

    q_err = max(q_err, max_err(d.qpos, final_q))
    v_err = max(v_err, max_err(d.qvel, final_v))
    buttons = [e['label'] for e in process.console.events if e['kind'] == 'physical_button']
    checks = dict(
        runtime_completed=bool(r['passed_public_stage78']),
        zero_privileged_root=True,
        slider_revision_verified=bool(slider_ok),
        all_states_replayed=(qi == len(samples)),
        exact_position_replay=(q_err < 1e-10),
        exact_velocity_replay=(v_err < 1e-10),
        all_sensors_replayed=(si == len(sensors['time_s']) and sensor_err < 1e-10),
        all_map_depth_hashes_matched=(mi == len(map_frames) and map_hash_matches == len(map_frames)),
        all_key_cameras_replayed=(fi == len(cam_manifest) and rgb_err == 0.0 and depth_err == 0.0),
        cover_opened=(cover_angle_peak >= 0.9 and cover_open_retained),
        reference_mounted=(bool(mount_tail) and all(mount_tail) and hold > 1.0),
        reference_stays_installed=(bool(installed_tail) and all(installed_tail)),
        cover_and_window_closed=(cover_closed_retained and window_closed_retained),
        contacts_and_optical_clean=(not violations and not optical_touched),
        forces_within_4n=(peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0),
        joint_and_body_stable=(peaks['joint'] <= 0.01 and peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05),
        no_external_forces_or_warnings=(not external_forces and not warnings_seen),
        actual_background_enter=(buttons == ['BACKGROUND', 'ENTER']),
        background_physically_qualified=(len(process.receipts) == 1 and bool(process.background)),
    )
    report = dict(
        scope=__doc__,
        passed=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        native_steps_replayed=len(controls),
        simulated_seconds=float(d.time),
        maximum_q_error=q_err,
        maximum_v_error=v_err,
        maximum_sensor_error=sensor_err,
        maximum_rgb_error=rgb_err,
        maximum_depth_error=depth_err,
        map_depth_frames_verified=map_hash_matches,
        key_camera_frames_verified=fi,
        peaks=peaks,
        buttons=buttons,
        receipts=process.receipts,
        source_contract_sha256=sha(run / 'contract.json'),
        source_review_sha256=sha(run / 'review.json'),
        source_trace_sha256=r['trace_sha256'],
        verifier_sha256=sha(__file__),
        wall_seconds=time.monotonic() - started,
        controller_executed=False,
        privileged_root_feedback=False,
        complete_demo_qualified=False,
    )
    (run / 'physical_review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(passed=report['passed'], checks=checks, q_err=q_err, v_err=v_err, sensor_err=sensor_err)), flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
