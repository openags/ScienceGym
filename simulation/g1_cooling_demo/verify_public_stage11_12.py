#!/usr/bin/env python3
"""Independently replay a public-sensor Stage 11-12 closeout run without executing controllers.

Re-integrates recorded motor controls from the sole initial state (the verified
Stage 10 terminal state) on the unchanged physical plant (zero resets, zero
controller execution) and verifies:
- Cryptographic hashes of contract, world, trace, sensors, map_frames_index, and
  parent Stage 10 physical_review + trace + device_process.
- Bit-for-bit exact initial-state continuity from Stage 10's verified terminal state.
- Bit-for-bit exact position, velocity, 1 kHz encoder/IMU sensor, and 2 Hz
  head-depth SHA-256 replay.
- Independent ContinuousContactAudit bounds (20 um unintended, 250 um intended,
  1 mm sole, 4.0 N finger/cover force, zero gold optical-face contact, zero
  robot-witness contact, witness <= 20 um), joint/body bounds, zero external
  forces, zero solver warnings.
- Independent verification of cover reopen (>= 0.95 rad), final cover/window
  closure (< 0.01 rad / < 1 mm), exit retreat (>= 0.20 m clear of FTIR bench and
  < 20 mm foot-goal error), and undisturbed white-witness port mounting.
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
    if ph == 'close_final':
        return 'close'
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

    # Verify parent Stage 10 receipts match hashes recorded in contract
    s10 = Path(c['source_stage10_run'])
    assert sha(s10 / 'physical_review.json') == c['source_stage10_physical_review_sha256']
    assert sha(s10 / 'trace.npz') == c['source_stage10_trace_sha256']
    assert sha(s10 / 'device_process.json') == c['source_stage10_device_process_sha256']
    ref_c = json.loads((Path(c['source_ref_sequence']) / 'contract.json').read_text())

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

    # Confirm bit-for-bit initial-state continuity from Stage 10 terminal state!
    with np.load(s10 / 'trace.npz') as pz:
        parent_continuity_ok = bool(
            np.array_equal(init_q, pz['final_qpos']) and np.array_equal(init_v, pz['final_qvel'])
        )
    assert parent_continuity_ok, 'Stage 11-12 initial state does not match parent Stage 10 terminal state'

    with np.load(run / 'sensors.npz') as z:
        sensors = {k: z[k] for k in z.files}
    map_frames = json.loads((run / 'map_frames_index.json').read_text())

    d.qpos[:] = init_q
    d.qvel[:] = init_v
    mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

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
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    map_cam = HeadDepthCamera(m) if map_frames else None

    phase_specs = c['phases']
    phase_names = [ph['name'] for ph in phase_specs]
    exit_route = c['exit_route']

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        witness_environment=0.0, finger_force=0.0, cover_force=0.0,
        tilt=0.0, drop=0.0, joint=0.0,
    )
    cover_reopen_peak = 0.0
    cover_closed_during_return = True
    window_closed_during_return = True
    cover_open_during_close_handoff = True
    cover_closed_during_exit = True
    window_closed_during_exit = True
    optical_touched = False
    witness_robot_contact = False
    external_forces = False
    warnings_seen = False
    violations = []
    witness_mount_samples = []
    bay_root_xy_at_exit_start = None

    q_err = v_err = sensor_err = 0.0
    map_hash_matches = 0
    si = qi = mi = 0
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
            if phase == 'exit_walk' and bay_root_xy_at_exit_start is None:
                bay_root_xy_at_exit_start = d.qpos[:2].copy()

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
            door_slide = float(d.joint('nicolet_door_slide').qpos[0])
            if phase in {'reopen', 'close_handoff'}:
                cover_reopen_peak = max(cover_reopen_peak, -cover_angle)
            if phase == 'return_walk':
                cover_closed_during_return &= (abs(cover_angle) < 0.01)
                window_closed_during_return &= (abs(door_slide) < 0.001)
            if phase == 'close_handoff':
                cover_open_during_close_handoff &= (cover_angle <= -0.95)
            if phase in {'exit_handoff', 'exit_walk'}:
                cover_closed_during_exit &= (abs(cover_angle) < 0.01)
                window_closed_during_exit &= (abs(door_slide) < 0.001)

            if audit_tick:
                mount = mount_audit.observe(d)
                ok_w = (mount.object_id == 'optical_witness_white') if time_s < 0.30 else (mount.valid and mount.object_id == 'optical_witness_white')
                witness_mount_samples.append(ok_w)

            if d.time >= next_log - 1e-8:
                print(json.dumps(dict(time_s=float(d.time), phase=phase, q_err=q_err, v_err=v_err, sensor_err=sensor_err)), flush=True)
                next_log += 10.0
    finally:
        if map_cam is not None:
            map_cam.close()

    q_err = max(q_err, max_err(d.qpos, final_q))
    v_err = max(v_err, max_err(d.qvel, final_v))
    exit_feet = np.array([d.site(side + '_sole').xpos for side in ['left', 'right']])
    exit_foot_goal_err = float(np.linalg.norm(exit_feet[:, :2].mean(0) - np.array(exit_route[-1]['goal_xy_m'])))
    exit_retreat_m = 0.0 if bay_root_xy_at_exit_start is None else float(bay_root_xy_at_exit_start[0] - d.qpos[0])
    final_cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
    final_door_slide = float(d.joint('nicolet_door_slide').qpos[0])

    checks = dict(
        parent_stage10_state_continuity=parent_continuity_ok,
        zero_privileged_root=True,
        exact_state_replay=bool(qi == len(samples) and q_err == 0.0 and v_err == 0.0),
        exact_sensor_replay=bool(si == len(sensors['time_s']) and sensor_err == 0.0),
        exact_map_depth_replay=bool(mi == len(map_frames) and map_hash_matches == len(map_frames)),
        cover_closed_during_return=bool(cover_closed_during_return and window_closed_during_return),
        cover_reopened_for_unload=bool(cover_reopen_peak >= 0.95 and cover_open_during_close_handoff),
        cover_and_window_finally_closed=bool(
            cover_closed_during_exit and window_closed_during_exit
            and abs(final_cover_angle) < 0.01 and abs(final_door_slide) < 0.001
        ),
        exited_clear_of_bench=bool(exit_retreat_m >= 0.20 and exit_foot_goal_err < 0.02),
        witness_undisturbed_throughout=bool(witness_mount_samples) and all(witness_mount_samples) and (not witness_robot_contact),
        contacts=bool(not violations and not optical_touched and not witness_robot_contact),
        forces=bool(peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0),
        joint_limits=bool(peaks['joint'] <= 0.01),
        body_stable=bool(peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05),
        no_external_forces=not external_forces,
        no_warnings=not warnings_seen,
    )

    report = dict(
        scope=__doc__,
        passed=bool(all(checks.values())),
        controller_executed=False,
        privileged_root_feedback=False,
        specimen_unload_from_port_executed=False,
        complete_demo_qualified=False,
        checks={k: bool(v) for k, v in checks.items()},
        simulated_seconds=float(d.time),
        steps=len(controls),
        replay_wall_seconds=time.monotonic() - started,
        qpos_max_error=q_err,
        qvel_max_error=v_err,
        sensor_max_error=sensor_err,
        samples_checked=qi,
        sensors_checked=si,
        map_frames_checked=mi,
        map_hash_matches=map_hash_matches,
        cover_reopen_peak_rad=cover_reopen_peak,
        final_cover_angle_rad=final_cover_angle,
        final_door_slide_m=final_door_slide,
        exit_retreat_x_m=exit_retreat_m,
        exit_foot_goal_error_m=exit_foot_goal_err,
        final_root_xy_m=d.qpos[:2].tolist(),
        witness_mount_samples=len(witness_mount_samples),
        peaks=peaks,
        violations=violations,
        contract_sha256=sha(run / 'contract.json'),
        trace_sha256=sha(run / 'trace.npz'),
        sensors_sha256=sha(run / 'sensors.npz'),
        map_frames_index_sha256=sha(run / 'map_frames_index.json'),
    )
    (run / 'physical_review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2), flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
