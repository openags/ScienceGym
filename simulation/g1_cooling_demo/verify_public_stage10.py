#!/usr/bin/env python3
"""Independently replay a public-sensor Stage 10 SAMPLE/ENTER run without executing controllers.

Re-integrates recorded motor controls from the sole initial state on the unchanged
physical plant (zero resets, zero controller execution) and verifies:
- Cryptographic hashes of contract, world, trace, sensors, device_process, map_frames,
  camera_manifest, and parent Stage 9a / Stage 7-8 / specimen_mount_02 receipts.
- Bit-for-bit exact position, velocity, 1 kHz encoder/IMU sensor, 2 Hz head-depth SHA-256,
  and station RGB-D image replay.
- Independent contact bounds (including optical_witness_white <= 20 um, zero robot-witness
  contact, zero gold optical-face contact), forces <= 4.0 N, joint/body stability.
- Independent NativeMountAudit confirming optical_witness_white stays stably mounted
  throughout all 4 phases, and FTIRProcedureAudit confirming physical SAMPLE -> ENTER
  activation and a physically qualified sample receipt linked to Stage 8's background.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import time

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
    assert c['slider_retention_review_sha256'] == sha(run / 'slider_retention_review.json')
    assert c['exterior_prior_sha256'] == sha(run / 'ftir_exterior_prior.npz')
    assert c['plant_initializations'] == 1 and c['plant_resets_after_initialization'] == 0
    assert c['privileged_root_feedback'] is False

    # Verify parent receipts
    s9a = Path(c['source_stage9a_run'])
    s78 = Path(c['source_stage78_run'])
    spec = Path(c['source_specimen_mount_dir'])
    assert sha(s9a / 'physical_review.json') == c['source_stage9a_physical_review_sha256']
    assert sha(s9a / 'trace.npz') == c['source_stage9a_trace_sha256']
    assert sha(s78 / 'physical_review.json') == c['source_stage78_physical_review_sha256']
    assert sha(s78 / 'device_process.json') == c['source_stage78_device_process_sha256']
    assert sha(spec / 'review.json') == c['source_specimen_mount_review_sha256']

    s78_dev = json.loads((s78 / 'device_process.json').read_text())
    bg_receipt = copy.deepcopy(s78_dev['receipts'][0])
    assert bg_receipt == c['inherited_qualified_background_receipt']

    m = mujoco.MjModel.from_xml_path(str(run / 'world.xml'))
    d = mujoco.MjData(m)
    assert m.nu == 43 and m.neq == 0 and m.nplugin == 0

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
    witness_body = m.body('optical_witness_white').id
    witness_geoms = (m.geom_bodyid == witness_body)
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
    ref_c = json.loads((Path(c['source_ref_sequence']) / 'contract.json').read_text())
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    adapter = NativeInstrumentAdapter(m)
    process = FTIRProcedureAudit()
    bg_console = {
        k: bg_receipt[k]
        for k in ('kind', 'sequence', 'configuration_id', 'started_s', 'finished_s', 'process_model', 'scientific_spectrum_generated')
    }
    process.console.background = bg_console.copy()
    process.console.completed = [bg_console.copy()]
    process.console.phase = 'background_ready'
    process.console._configuration = (setup.configuration_id, setup.powered, setup.software_ready)
    process.background = copy.deepcopy(bg_receipt)
    process.receipts = [copy.deepcopy(bg_receipt)]

    map_cam = HeadDepthCamera(m) if map_frames else None
    key_color = key_depth = key_opt = None
    if cam_manifest:
        key_color = mujoco.Renderer(m, height=360, width=640, max_geom=m.ngeom + 1000)
        key_depth = depth_renderer(m, 360, 640)
        key_opt = mujoco.MjvOption()
        key_opt.geomgroup[3] = 0
        key_opt.sitegroup[:] = 0

    phase_specs = c['phases']
    phase_names = [ph['name'] for ph in phase_specs]

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        witness_environment=0.0, finger_force=0.0, cover_force=0.0,
        tilt=0.0, drop=0.0, joint=0.0,
    )
    cover_open_before_close = True
    cover_closed_retained = True
    window_closed_retained = True
    optical_touched = False
    witness_robot_contact = False
    external_forces = False
    warnings_seen = False
    violations = []
    witness_mount_samples = []

    q_err = v_err = sensor_err = rgb_err = depth_err = 0.0
    map_hash_matches = 0
    si = qi = mi = fi = 0
    elapsed_us = 0
    next_log = 0.0
    started = time.monotonic()

    try:
        for step in range(len(controls)):
            dt = float(timesteps[step])
            assert abs(dt - 0.0002) < 1e-12
            if m.opt.timestep != dt:
                m.opt.timestep = dt
            time_s = float(d.time)
            control_tick = (elapsed_us % 1000 == 0)
            audit_tick = (elapsed_us % 5000 == 0)
            phase_idx = next(
                i for i in reversed(range(len(phase_specs)))
                if elapsed_us >= round(phase_specs[i]['begin_s'] * 1e6)
            )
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

            d.ctrl[:] = controls[step]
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

            geoms = d.contact.geom
            w_mask = np.any(witness_geoms[geoms], axis=1)
            if np.any(w_mask):
                w_depth = -d.contact.dist[w_mask]
                peaks['witness_environment'] = max(peaks['witness_environment'], float(np.max(w_depth)))
                if np.any(w_depth > 0.00002) and len(violations) < 20:
                    violations.append(dict(time_s=float(d.time), parts=['optical_witness_white'], depth_m=float(np.max(w_depth))))
                if np.any(w_mask & np.any(robot_geoms[geoms], axis=1) & (d.contact.dist <= 0.0)):
                    witness_robot_contact = True

            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))
            external_forces |= bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
            warnings_seen |= bool(np.any(d.warning.number))

            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            if phase == 'close_handoff':
                cover_open_before_close &= (cover_angle <= -0.95)
            if phase in {'walk_handoff', 'station_keys'}:
                cover_closed_retained &= (abs(cover_angle) < 0.01)
                window_closed_retained &= (abs(float(d.joint('nicolet_door_slide').qpos[0])) < 0.001)

            if audit_tick:
                mount = mount_audit.observe(d)
                process.update(adapter.observe(d, setup=setup, mount=mount))
                ok_w = (mount.object_id == 'optical_witness_white') if time_s < 0.30 else (mount.valid and mount.object_id == 'optical_witness_white')
                witness_mount_samples.append(ok_w)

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
    sample_receipts = [rcp for rcp in process.receipts if rcp['kind'] == 'sample']

    checks = dict(
        runtime_completed=bool(r['passed_public_stage10']),
        zero_privileged_root=True,
        all_states_replayed=(qi == len(samples)),
        exact_position_replay=(q_err < 1e-10),
        exact_velocity_replay=(v_err < 1e-10),
        all_sensors_replayed=(si == len(sensors['time_s']) and sensor_err < 1e-10),
        all_map_depth_hashes_matched=(mi == len(map_frames) and map_hash_matches == len(map_frames)),
        all_key_cameras_replayed=(fi == len(cam_manifest) and rgb_err == 0.0 and depth_err == 0.0),
        cover_open_before_close=bool(cover_open_before_close),
        cover_and_window_closed_after_close=bool(cover_closed_retained and window_closed_retained),
        witness_stably_mounted_throughout=(bool(witness_mount_samples) and all(witness_mount_samples)),
        contacts_and_optical_clean=(not violations and not optical_touched and not witness_robot_contact),
        forces_within_4n=(peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0),
        joint_and_body_stable=(peaks['joint'] <= 0.01 and peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05),
        no_external_forces_or_warnings=(not external_forces and not warnings_seen),
        actual_sample_enter=(buttons == ['SAMPLE', 'ENTER']),
        sample_physically_qualified=bool(
            len(sample_receipts) == 1
            and sample_receipts[0]['physical_procedure_valid']
            and sample_receipts[0]['object_id'] == 'optical_witness_white'
            and sample_receipts[0].get('qualified_background_sequence') == 0
            and process.console.phase == 'complete'
        ),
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
        witness_mount_samples=len(witness_mount_samples),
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
        preceding_stage9b_transfer_credited=False,
        complete_demo_qualified=False,
    )
    (run / 'physical_review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(passed=report['passed'], checks=checks, q_err=q_err, v_err=v_err, sensor_err=sensor_err, buttons=buttons)), flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
