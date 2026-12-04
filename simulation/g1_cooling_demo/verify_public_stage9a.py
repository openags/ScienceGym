#!/usr/bin/env python3
"""Independently replay a public-sensor Stage 9a reference recovery run without executing controllers.

Re-integrates recorded motor controls from the sole initial state (the verified
Stage 7-8 terminal state) on the unchanged physical plant (zero resets, zero
controller execution) and verifies:
- Cryptographic hashes of contract, world, trace, sensors, map_frames_index, and
  source Stage 7-8 physical_review + trace.
- Bit-for-bit exact position, velocity, 1 kHz encoder/IMU sensor, and 2 Hz
  head-depth SHA-256 replay.
- Independent ContinuousContactAudit bounds (20 um unintended, 250 um intended,
  1 mm sole, 4.0 N finger/cover force, zero optical-face contact), joint/body bounds,
  zero external forces, zero solver warnings.
- Independent NativeMountAudit confirming gold pike_reference stays stably installed
  throughout return_walk, reopen_handoff, reopen, and retrieval_handoff, and that
  after retrieve_reference the IntegratIR port is empty with cover open (<= -0.95 rad)
  while pike_reference is returned into pike_reference_cap within < 2.0 mm.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from continuous_contact_audit import ContinuousContactAudit
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from observations import robot_joints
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


def audit_phase_name(ph):
    if ph == 'reopen':
        return 'open'
    if ph == 'retrieve_reference':
        return 'reference'
    return ph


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
        ('map_frames_index_sha256', 'map_frames_index.json'),
    ]:
        assert r[k] == sha(run / fn), k
    assert c['world_sha256'] == sha(run / 'world.xml')
    assert c['plant_initializations'] == 1 and c['plant_resets_after_initialization'] == 0
    assert c['privileged_root_feedback'] is False

    # Verify parent Stage 7-8 receipts match hashes recorded in contract
    s78 = Path(c['source_stage78_run'])
    assert sha(s78 / 'physical_review.json') == c['source_stage78_physical_review_sha256']
    assert sha(s78 / 'trace.npz') == c['source_stage78_trace_sha256']
    s78_c = json.loads((s78 / 'contract.json').read_text())
    ref_dir = Path(s78_c['source_ref_sequence'])
    ref_c = json.loads((ref_dir / 'contract.json').read_text())
    rc = json.loads((ref_dir / 'reference_contract.json').read_text())

    m = mujoco.MjModel.from_xml_path(str(run / 'world.xml'))
    d = mujoco.MjData(m)
    assert m.nu == 43 and m.neq == 0 and m.nplugin == 0

    with np.load(run / 'trace.npz') as z:
        samples = z['samples']
        controls = z['motor_controls']
        phase_arr = z['phase']
        timesteps = z['native_timestep_s']
        init_q = z['initial_qpos']
        init_v = z['initial_qvel']
        final_q = z['final_qpos']
        final_v = z['final_qvel']
    assert np.array_equal(init_q, c['initial_qpos']) and np.array_equal(init_v, c['initial_qvel'])
    assert len(timesteps) == len(controls)

    # Confirm initial state matches parent Stage 7-8 final state bit-for-bit!
    with np.load(s78 / 'trace.npz') as pz:
        parent_continuity_ok = bool(
            np.array_equal(init_q, pz['final_qpos']) and np.array_equal(init_v, pz['final_qvel'])
        )
    assert parent_continuity_ok, 'Stage 9a initial state does not match parent Stage 7-8 terminal state'

    with np.load(run / 'sensors.npz') as z:
        sensors = {k: z[k] for k in z.files}
    map_frames = json.loads((run / 'map_frames_index.json').read_text())

    d.qpos[:] = init_q
    d.qvel[:] = init_v
    mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    # Nominal cup reference position from declared initial scene prior
    d_prior = mujoco.MjData(m)
    d_prior.qpos[:] = ref_c['initial_qpos']
    mujoco.mj_kinematics(m, d_prior)
    ref_body = m.body('pike_reference').id
    cup_body = m.body('pike_reference_cap').id
    cup_reference_position = d_prior.body(ref_body).xpos.copy()

    robot_bodies = {m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:
            robot_bodies.add(b)
    robot_geoms = np.isin(m.geom_bodyid, list(robot_bodies))
    fingers = {m.body(n).id for n in s78_c['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in s78_c['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in s78_c['opening_intended_parts']}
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
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers,
    )
    mount_audit = NativeMountAudit(m)
    map_cam = HeadDepthCamera(m) if map_frames else None

    phase_specs = c['phases']
    phase_names = [ph['name'] for ph in phase_specs]
    ret_phase_spec = next((ph for ph in phase_specs if ph['name'] == 'retrieve_reference'), None)
    ret_begin_s = float(ret_phase_spec['begin_s']) if ret_phase_spec else float('inf')
    ret_begin_us = round(ret_begin_s * 1e6) if ret_phase_spec else (1 << 60)
    sched = rc['return_schedule']
    closing_dur = float(rc['closing_duration_s'])
    ret_time_origin = float(np.floor((sched['reapproach_s'] + closing_dur - 2.0) * 1000.0) / 1000.0)

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        finger_force=0.0, cover_force=0.0, tilt=0.0, drop=0.0, joint=0.0,
    )
    cover_reopen_peak = 0.0
    cover_closed_during_return = True
    window_closed_during_return = True
    cover_open_during_retrieval = True
    optical_touched = False
    external_forces = False
    warnings_seen = False
    violations = []
    mount_before_ret = []
    last_mount = None
    return_hold = 0.0
    cup_tail = []

    q_err = v_err = sensor_err = 0.0
    map_hash_matches = 0
    si = qi = mi = 0
    elapsed_us = 0
    next_log = 0.0
    started = time.monotonic()

    try:
        for step in range(len(controls)):
            dt = float(timesteps[step])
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
            expected_dt = 0.00005 if elapsed_us > ret_begin_us else 0.0002
            assert abs(dt - expected_dt) < 1e-12, (step, elapsed_us, phase, dt, expected_dt)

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

            d.ctrl[:] = controls[step]
            mujoco.mj_step(m, d)
            elapsed_us += round(dt * 1e6)

            if control_tick and qi < len(samples):
                assert abs(samples[qi, 0] - d.time) < 1e-8
                q_err = max(q_err, max_err(d.qpos, samples[qi, 1:1 + m.nq]))
                v_err = max(v_err, max_err(d.qvel, samples[qi, 1 + m.nq:]))
                assert int(phase_arr[qi]) == phase_idx
                qi += 1

            contacts = contact_audit.observe(d, audit_phase_name(phase), -1)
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
            if phase in {'reopen', 'retrieval_handoff', 'retrieve_reference'}:
                cover_reopen_peak = max(cover_reopen_peak, -cover_angle)
            if phase == 'return_walk':
                cover_closed_during_return &= (abs(cover_angle) < 0.01)
                window_closed_during_return &= (abs(float(d.joint('nicolet_door_slide').qpos[0])) < 0.001)
            if phase in {'retrieval_handoff', 'retrieve_reference'}:
                cover_open_during_retrieval &= (cover_angle <= -0.95)

            if audit_tick:
                mount = mount_audit.observe(d)
                last_mount = mount
                if phase != 'retrieve_reference':
                    ok_m = (mount.object_id == 'pike_reference') if time_s < 0.30 else (mount.valid and mount.object_id == 'pike_reference')
                    mount_before_ret.append(ok_m)

            if phase == 'retrieve_reference':
                local = time_s - ret_begin_s + ret_time_origin
                t_ref = local if local <= 4.0 else 4.0 + (local - 4.0) * 2.0 / closing_dur if local < 4.0 + closing_dur else local - (closing_dur - 2.0)
                if sched['return_begin_s'] + 1.0 < t_ref < sched['cup_settle_s'] and contacts['held'] and not contacts['supported']:
                    return_hold += dt
                if t_ref > sched['cup_retreat_s'] + 2.0:
                    cup_tail.append(bool(contacts['supported'] and not contacts['held']))

            if d.time >= next_log - 1e-8:
                print(json.dumps(dict(time_s=float(d.time), phase=phase, q_err=q_err, v_err=v_err, sensor_err=sensor_err)), flush=True)
                next_log += 10.0

        # Also check terminal sensor packet & map frame if recorded at loop exit tick
        time_s = float(d.time)
        if si < len(sensors['time_s']) and abs(time_s - sensors['time_s'][si]) < 1e-8:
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
    finally:
        if map_cam is not None:
            map_cam.close()

    q_err = max(q_err, max_err(d.qpos, final_q))
    v_err = max(v_err, max_err(d.qvel, final_v))
    replacement_err = float(np.linalg.norm(d.body(ref_body).xpos - cup_reference_position))
    if last_mount is None or (mount_audit.last_time is not None and float(d.time) > mount_audit.last_time):
        final_mount = mount_audit.observe(d)
    else:
        final_mount = last_mount

    checks = dict(
        runtime_completed=bool(r['passed_public_stage9a']),
        parent_stage78_state_continuity=parent_continuity_ok,
        zero_privileged_root=True,
        all_states_replayed=(qi == len(samples)),
        exact_position_replay=(q_err < 1e-10),
        exact_velocity_replay=(v_err < 1e-10),
        all_sensors_replayed=(si == len(sensors['time_s']) and sensor_err < 1e-10),
        all_map_depth_hashes_matched=(mi == len(map_frames) and map_hash_matches == len(map_frames)),
        cover_and_window_closed_during_return=(cover_closed_during_return and window_closed_during_return),
        reference_stable_before_retrieval=(bool(mount_before_ret) and all(mount_before_ret)),
        cover_reopened_and_held=(cover_reopen_peak >= 0.9 and cover_open_during_retrieval),
        reference_carried_back=(return_hold > 1.0),
        reference_returned_to_cap=(bool(cup_tail) and all(cup_tail) and replacement_err < 0.002),
        port_empty_and_ready_for_sample=(
            (not final_mount.valid) and final_mount.object_id is None and float(d.joint('nicolet_cover_hinge').qpos[0]) <= -0.95
        ),
        contacts_and_optical_clean=(not violations and not optical_touched),
        forces_within_4n=(peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0),
        joint_and_body_stable=(peaks['joint'] <= 0.01 and peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05),
        no_external_forces_or_warnings=(not external_forces and not warnings_seen),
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
        map_depth_frames_verified=map_hash_matches,
        replacement_error_m=replacement_err,
        return_hold_s=return_hold,
        cup_tail_samples=len(cup_tail),
        peaks=peaks,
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
    print(json.dumps(dict(passed=report['passed'], checks=checks, q_err=q_err, v_err=v_err, sensor_err=sensor_err, repl_err_mm=replacement_err * 1e3)), flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
