#!/usr/bin/env python3
"""Run public-sensor Stage 11-12 FTIR closeout (zero privileged root).

Continues bit-for-bit from the independently replayed terminal state of Stage 10
(measurement_public_stage10_01) using ONLY public robot sensors (native encoders,
IMU, and 2 Hz head-depth projective ICP MapLocalization) across 7 uninterrupted
phases on a single physical plant (zero resets, zero privileged root):
  1. return_walk    (EmptyHandWalker: 4-segment return from console keys to FTIR bay)
  2. reopen_handoff (public-state RRT bridge to cover-open posture + MotorHandoffController)
  3. reopen         (CoverOpeningController: reopen Nicolet cover to -1.068 rad,
                     demonstrating physical open_for_unload bay access)
  4. close_handoff  (public-state RRT bridge to closing_bridge[-1] + MotorHandoffController)
  5. close_final    (ClosingSequenceController: close Nicolet cover to 0.0 rad,
                     demonstrating physical close_final_cover)
  6. exit_handoff   (public-state RRT bridge to walking posture + MotorHandoffController)
  7. exit_walk      (EmptyHandWalker: step >= 0.20 m clear back from the FTIR bench,
                     demonstrating physical exit_and_check)

Scientific scope honesty:
  This run demonstrates continuous zero-privileged-root return navigation, bay
  reopening for unload access, final cover closure, and bench exit clearance.
  Live Stage-11 vacuum-pen unloading of optical_witness_white from the port is
  NOT executed in-loop (specimen_unload_from_port_executed=False); optical_witness_white
  remains stably seated on the outer port annulus with <= 20 um contact penetration
  and zero robot contact throughout closeout.
"""
import argparse
import hashlib
import json
from pathlib import Path
import signal
import time

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from continuous_contact_audit import ContinuousContactAudit
from cover_opening_controller import CoverOpeningController
from device_contact_scope import sha
from empty_hand_handoff import plan as plan_handoff
from ftir_continuous_orchestrator import PublicOwnStateEstimator
from ftir_mount_audit import NativeMountAudit
from motor_handoff_controller import MotorHandoffController
from observations import robot_joints
from probe_station_step import EmptyHandWalker
from run_cover_sequence import ClosingSequenceController
from tool_cameras import HeadDepthCamera

HERE = Path(__file__).resolve().parent

DEFAULT_EXIT_ROUTE = [
    {'kind': 'walk', 'goal_xy_m': [5.65, -5.25]},
]


def body_transform(data, body_id):
    t = np.eye(4)
    t[:3, :3] = data.xmat[body_id].reshape(3, 3)
    t[:3, 3] = data.xpos[body_id]
    return t


def compute_nominal_witness_prior_pose(target_model, d_prior, specimen_mount_dir):
    """Compute static CAD prior pose of seated optical_witness_white (zero live truth)."""
    ms = mujoco.MjModel.from_xml_path(str(specimen_mount_dir / 'world.xml'))
    ds = mujoco.MjData(ms)
    with np.load(specimen_mount_dir / 'center_trace.npz') as zs:
        ds.qpos[:] = zs['samples'][-1, 1:1 + ms.nq]
    mujoco.mj_forward(ms, ds)
    t_rel = np.linalg.inv(body_transform(ds, ms.body('source_panel').id)) @ body_transform(
        ds, ms.body('optical_witness_white').id
    )
    t_world = body_transform(d_prior, target_model.body('installed_pike_panel_source_frame').id) @ t_rel
    q_pos = t_world[:3, 3].copy()
    q_quat = Rotation.from_matrix(t_world[:3, :3]).as_quat(scalar_first=True)
    return np.r_[q_pos, q_quat]


def audit_phase_name(ph):
    if ph == 'reopen':
        return 'open'
    if ph == 'close_final':
        return 'close'
    return ph


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        '--stage10-run',
        type=Path,
        default=HERE / 'analysis/measurement_public_stage10_01',
        help='Independently verified Stage 10 pack providing world.xml, final state, and public terminal estimate',
    )
    p.add_argument(
        '--ref-sequence',
        type=Path,
        default=HERE / 'analysis/measurement_reference_close_sequence_01',
        help='Verified cover opening/closing contracts, screens, and controller_paths source',
    )
    p.add_argument(
        '--return-route-replay',
        type=Path,
        default=HERE / 'analysis/measurement_station_return_replay_06',
        help='Verified 4-segment return route from console keys back to FTIR bay',
    )
    p.add_argument(
        '--walk-bridge',
        type=Path,
        default=HERE / 'analysis/measurement_close_walk_handoff_02',
        help='Verified walking posture target source',
    )
    p.add_argument(
        '--specimen-mount',
        type=Path,
        default=HERE / 'analysis/specimen_mount_02',
        help='Static CAD prior pose source for optical_witness_white on port',
    )
    p.add_argument(
        '--key-run',
        type=Path,
        default=HERE / 'runs/measurement_ftir_background_enter_sequence_01',
        help='Public robot model source',
    )
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--record-trace', action='store_true')
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()

    s10 = a.stage10_run.resolve()
    ref_dir = a.ref_sequence.resolve()
    ret_dir = a.return_route_replay.resolve()
    wb_dir = a.walk_bridge.resolve()
    spec_dir = a.specimen_mount.resolve()
    key_dir = a.key_run.resolve()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    # Verify cryptographic parent Stage 10 receipt before running physics
    s10_phys = json.loads((s10 / 'physical_review.json').read_text())
    assert s10_phys['passed'] and s10_phys['controller_executed'] is False
    s10_c = json.loads((s10 / 'contract.json').read_text())
    s10_scr = json.loads((s10 / 'station_controller_record.json').read_text())
    ref_c = json.loads((ref_dir / 'contract.json').read_text())
    oc = json.loads((ref_dir / 'opening_contract.json').read_text())
    oscreen = json.loads((ref_dir / 'opening_screen.json').read_text())
    cc = json.loads((ref_dir / 'closing_contract.json').read_text())
    cscreen = json.loads((ref_dir / 'closing_screen.json').read_text())
    ret_rev = json.loads((ret_dir / 'review.json').read_text())
    assert ret_rev['passed_independent_station_step']
    return_route = ret_rev['station_route']['requested']
    exit_route = DEFAULT_EXIT_ROUTE

    (out / 'world.xml').write_bytes((s10 / 'world.xml').read_bytes())
    robot_model_path = key_dir / 'controller_model/world.xml'

    m = mujoco.MjModel.from_xml_path(str(out / 'world.xml'))
    m_plan = mujoco.MjModel.from_xml_path(str(out / 'world.xml'))
    d = mujoco.MjData(m)
    cm = mujoco.MjModel.from_xml_path(str(robot_model_path))
    assert m.nu == cm.nu == 43 and m.neq == 0 and m.nplugin == 0

    qmap = []
    vmap = []
    for j in range(cm.njnt):
        sj = m.joint(cm.joint(j).name)
        w = 7 if cm.jnt_type[j] == mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(sj.qposadr[0], sj.qposadr[0] + w))
        vmap.extend(range(sj.dofadr[0], sj.dofadr[0] + (6 if w == 7 else 1)))

    with np.load(ref_dir / 'controller_paths.npz') as z:
        opening_path = z['opening'].copy()
        closing_bridge_end = z['closing_bridge'][-1].copy()
        closing_path = z['closing'].copy()
    with np.load(wb_dir / 'path.npz') as z:
        walk_posture_target = z['qpos'][-1, qmap].copy()

    # Initialize physical plant ONCE at exact verified terminal state of Stage 10
    with np.load(s10 / 'trace.npz') as z:
        init_q = z['final_qpos'].copy()
        init_v = z['final_qvel'].copy()
    d.qpos[:] = init_q
    d.qvel[:] = init_v
    mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    if 'hinge_pivot_work_m' not in cscreen:
        cscreen = dict(cscreen, hinge_pivot_work_m=d.xanchor[m.joint('nicolet_cover_hinge').id].tolist())

    sensor_names = tuple(m.joint(j).name for j in robot_joints(m))
    assert sensor_names == tuple(cm.joint(j).name for j in robot_joints(cm))

    def read_sensor_packet(time_s):
        return dict(
            time_s=float(time_s),
            joint_position=np.array([d.sensor(n + '_encoder').data[0] for n in sensor_names]),
            joint_velocity=np.array([d.sensor(n + '_velocity').data[0] for n in sensor_names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),
            imu_gyro=d.sensor('imu_angular_velocity').data.copy(),
        )

    # Bootstrap PUBLIC return walker strictly from Stage 10's PUBLIC terminal root estimate!
    public_stage10_root = s10_scr['key_setup_from_own_estimate']['root_qpos']
    first_pkt = read_sensor_packet(0.0)
    boot_est = PublicOwnStateEstimator(cm, public_stage10_root[:2], first_pkt, visual_map_feedback=False)
    est_start_q = boot_est.d.qpos.copy()
    boot_est.close()
    boot_xy_err = float(np.linalg.norm(est_start_q[:2] - d.qpos[:2]))
    print(f'[BOOT] public Stage-10 root XY err vs plant: {boot_xy_err*1e3:.3f}mm', flush=True)

    # Independent evaluators
    imported = json.loads((HERE / 'runs/ftir_approach_11/laboratory_import.json').read_text())
    floor_names = [
        x['geom'] for x in imported['parts']
        if x['source_part'] in {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}
    ]
    floors = {m.geom(n).id for n in floor_names}
    robot_bodies = {m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:
            robot_bodies.add(b)
    robot_geoms = np.isin(m.geom_bodyid, list(robot_bodies))
    ref_body = m.body('pike_reference').id
    cup_body = m.body('pike_reference_cap').id
    witness_body = m.body('optical_witness_white').id
    witness_geoms = (m.geom_bodyid == witness_body)
    fingers = {m.body(n).id for n in s10_c['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in s10_c['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in s10_c['opening_intended_parts']}
    closing_fingers = {m.body(n).id for n in s10_c['closing_finger_bodies']}
    closing_parts = {m.geom(n).id for n in s10_c['closing_intended_parts']}
    qa_act = m.jnt_qposadr[m.actuator_trnid[:, 0]]
    ranges = m.jnt_range[m.actuator_trnid[:, 0]]
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    map_cam = HeadDepthCamera(m)

    # Nominal static CAD planning scenes (ZERO live object truth!)
    d_prior = mujoco.MjData(m)
    d_prior.qpos[:] = ref_c['initial_qpos']
    mujoco.mj_kinematics(m, d_prior)
    witness_prior_q = compute_nominal_witness_prior_pose(m, d_prior, spec_dir)
    qa_w = m.joint('optical_witness_white_free').qposadr[0]
    q_scene_closed = np.array(ref_c['initial_qpos'], dtype=float)
    q_scene_closed[qa_w:qa_w + 7] = witness_prior_q
    q_scene_open = q_scene_closed.copy()
    q_scene_open[m.jnt_qposadr[m.joint('nicolet_cover_hinge').id]] = -1.068

    contract = dict(
        scope=__doc__,
        world_sha256=sha(out / 'world.xml'),
        source_stage10_run=str(s10),
        source_stage10_physical_review_sha256=sha(s10 / 'physical_review.json'),
        source_stage10_trace_sha256=sha(s10 / 'trace.npz'),
        source_stage10_device_process_sha256=sha(s10 / 'device_process.json'),
        source_ref_sequence=str(ref_dir),
        robot_model_sha256=sha(robot_model_path),
        initial_qpos=init_q.tolist(),
        initial_qvel=init_v.tolist(),
        public_initial_root_xy=list(public_stage10_root[:2]),
        return_route=return_route,
        exit_route=exit_route,
        sensor_joint_order=list(sensor_names),
        opening_intended_parts=s10_c['opening_intended_parts'],
        opening_finger_bodies=s10_c['opening_finger_bodies'],
        closing_intended_parts=s10_c['closing_intended_parts'],
        closing_finger_bodies=s10_c['closing_finger_bodies'],
        reference_finger_bodies=s10_c['reference_finger_bodies'],
        privileged_root_feedback=False,
        plant_initializations=1,
        plant_resets_after_initialization=0,
        specimen_unload_from_port_executed=False,
        complete_demo_qualified=False,
    )
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')

    # Runtime state
    walker = EmptyHandWalker(cm, est_start_q, return_route[-1]['goal_xy_m'], route=return_route)
    exit_walker = None
    estimator = None
    controller = None
    phase = 'return_walk'
    phase_start = 0.0
    phase_end_us = round(260.0 * 1e6)
    elapsed_us = 0
    next_map_us = 0
    est_q = est_start_q.copy()
    est_v = np.zeros(cm.nv)

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        witness_environment=0.0, finger_force=0.0, cover_force=0.0,
        tilt=0.0, drop=0.0, joint=0.0,
        public_root_xy_err_pre_icp=boot_xy_err, public_root_xy_err_post_icp=0.0,
    )
    violations = []
    events = [dict(time_s=0.0, phase='return_walk', plant_reset=False, privileged_root=False, boot_xy_err_m=boot_xy_err)]
    plans = []
    phase_specs = [dict(name='return_walk', begin_s=0.0, end_s=None)]
    samples = []
    controls = []
    phase_samples = []
    native_steps = []
    all_sensors = []
    map_frame_hashes = []

    witness_mount_samples = []
    witness_robot_contact = False
    cover_reopen_peak = 0.0
    bay_root_xy_at_exit_start = None
    exit_done = False
    completed_all = False
    failure = None
    started = time.monotonic()
    last_log = -5.0
    stop = {'signal': None}
    handlers = {n: signal.signal(n, lambda n, f: stop.update(signal=n)) for n in [signal.SIGINT, signal.SIGTERM]}

    print(f'[START M3c Stage 11-12 public-sensor closeout] record_trace={a.record_trace}', flush=True)
    try:
        while True:
            if stop['signal'] is not None:
                raise RuntimeError(f'Interrupted by signal {stop["signal"]}')
            dt = 0.0002
            if m.opt.timestep != dt:
                m.opt.timestep = dt
            time_s = float(d.time)
            control_tick = (elapsed_us % 1000 == 0)
            audit_tick = (elapsed_us % 5000 == 0)

            if control_tick:
                pkt = read_sensor_packet(time_s)
                if a.record_trace:
                    all_sensors.append(pkt)

                if phase == 'return_walk':
                    local_t = time_s - phase_start
                    wpkt = dict(pkt, time_s=local_t, depth=None)
                    d.ctrl[:] = walker.torque(wpkt)
                    if walker.walker.finished and local_t - walker.walker.parking_time >= 2.0:
                        if np.linalg.norm(walker.walker.d.qvel[:6]) < 0.03 or local_t - walker.walker.parking_time > 8.0:
                            walk_est_xy = walker.walker.d.qpos[:2].copy()
                            pre_icp_err = float(np.linalg.norm(walk_est_xy - d.qpos[:2]))
                            peaks['public_root_xy_err_pre_icp'] = max(peaks['public_root_xy_err_pre_icp'], pre_icp_err)
                            estimator = PublicOwnStateEstimator(cm, walk_est_xy, pkt, visual_map_feedback=True)
                            dm = map_cam.read(d)
                            if a.record_trace:
                                map_frame_hashes.append(dict(
                                    time_s=time_s, shape=list(dm.shape), dtype=str(dm.dtype),
                                    sha256=hashlib.sha256(np.ascontiguousarray(dm).tobytes()).hexdigest(),
                                ))
                            est_q, est_v = estimator.update(pkt, depth=dm)
                            post_icp_err = float(np.linalg.norm(est_q[:2] - d.qpos[:2]))
                            peaks['public_root_xy_err_post_icp'] = max(peaks['public_root_xy_err_post_icp'], post_icp_err)
                            next_map_us = elapsed_us + 500_000
                            print(f'[sim={time_s:6.2f}s | wall={time.monotonic()-started:6.1f}s] RETURN WALK DONE! '
                                  f'pre_ICP_err={pre_icp_err*1e3:.2f}mm -> post_ICP_err={post_icp_err*1e3:.3f}mm '
                                  f'(accepted={estimator.map_events[-1]["registration"]["accepted"]})', flush=True)

                            q_plan_start = q_scene_closed.copy()
                            q_plan_start[qmap] = est_q
                            path_ro, rev_ro = plan_handoff(m_plan, q_plan_start, np.array(oc['initial_qpos']), floor_names)
                            plans.append(dict(stage='reopen_handoff', passed=rev_ro['passed_geometry'], states=rev_ro['states'], pe_m=rev_ro['position_error_m']))
                            if not rev_ro['passed_geometry']:
                                raise RuntimeError(f'reopen_handoff planning failed: {rev_ro}')
                            controller = MotorHandoffController(cm, est_q, path_ro[:, qmap])
                            phase_specs[-1]['end_s'] = time_s
                            phase = 'reopen_handoff'
                            phase_start = time_s
                            dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
                            phase_end_us = elapsed_us + round(dur * 1e6)
                            phase_specs.append(dict(name=phase, begin_s=time_s, end_s=time_s + dur))
                            events.append(dict(time_s=time_s, phase=phase, plant_reset=False, privileged_root=False,
                                               pre_icp_xy_err_m=pre_icp_err, post_icp_xy_err_m=post_icp_err))
                            print(f'[sim={time_s:6.2f}s] PHASE -> reopen_handoff (dur={dur:.2f}s)', flush=True)
                            d.ctrl[:] = controller.torque(est_q, est_v, 0.0)
                    elif elapsed_us >= phase_end_us:
                        raise RuntimeError('return_walk timed out')

                elif phase == 'exit_walk':
                    local_t = time_s - phase_start
                    wpkt = dict(pkt, time_s=local_t, depth=None)
                    d.ctrl[:] = exit_walker.torque(wpkt)
                    if exit_walker.walker.finished and local_t - exit_walker.walker.parking_time >= 2.0:
                        if np.linalg.norm(exit_walker.walker.d.qvel[:6]) < 0.03 or local_t - exit_walker.walker.parking_time > 6.0:
                            exit_done = True
                    elif elapsed_us >= phase_end_us:
                        raise RuntimeError('exit_walk timed out')

                else:
                    # Manipulation phases: strictly public RollingFootOdometry + 2 Hz MapLocalization
                    dm = None
                    if elapsed_us >= next_map_us:
                        dm = map_cam.read(d)
                        if a.record_trace:
                            map_frame_hashes.append(dict(
                                time_s=time_s, shape=list(dm.shape), dtype=str(dm.dtype),
                                sha256=hashlib.sha256(np.ascontiguousarray(dm).tobytes()).hexdigest(),
                            ))
                        next_map_us += 500_000
                    est_q, est_v = estimator.update(pkt, depth=dm)
                    peaks['public_root_xy_err_post_icp'] = max(
                        peaks['public_root_xy_err_post_icp'], float(np.linalg.norm(est_q[:2] - d.qpos[:2]))
                    )

                    if elapsed_us >= phase_end_us:
                        phase_specs[-1]['end_s'] = time_s
                        if phase == 'reopen_handoff':
                            controller = CoverOpeningController(cm, est_q, opening_path, oscreen, oc)
                            phase = 'reopen'
                            dur = float(oc['planned_duration_s'])
                        elif phase == 'reopen':
                            if float(d.joint('nicolet_cover_hinge').qpos[0]) > -0.95:
                                raise RuntimeError('Nicolet cover did not reopen to <= -0.95 rad')
                            q_cs = q_scene_open.copy()
                            q_cs[qmap] = est_q
                            q_ct = q_scene_open.copy()
                            q_ct[qmap] = closing_bridge_end
                            path_ch, rev_ch = plan_handoff(m_plan, q_cs, q_ct, floor_names, self_clearance=0.0002)
                            plans.append(dict(stage='close_handoff', passed=rev_ch['passed_geometry'], states=rev_ch['states'], pe_m=rev_ch['position_error_m']))
                            if not rev_ch['passed_geometry']:
                                raise RuntimeError(f'close_handoff planning failed: {rev_ch}')
                            controller = MotorHandoffController(cm, est_q, path_ch[:, qmap])
                            phase = 'close_handoff'
                            dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
                        elif phase == 'close_handoff':
                            controller = ClosingSequenceController(cm, est_q[None, :].copy(), np.array([0.0]), closing_path, cscreen, cc)
                            phase = 'close_final'
                            dur = 1.0 + float(cc['planned_duration_s'])
                        elif phase == 'close_final':
                            if abs(float(d.joint('nicolet_cover_hinge').qpos[0])) >= 0.01:
                                raise RuntimeError('Nicolet cover did not close cleanly during close_final')
                            if abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                                raise RuntimeError('Sliding sample window opened during close_final')
                            q_es = q_scene_closed.copy()
                            q_es[qmap] = est_q
                            q_et = q_scene_closed.copy()
                            q_et[qmap] = walk_posture_target
                            path_eh, rev_eh = plan_handoff(m_plan, q_es, q_et, floor_names, attempts=3000, self_clearance=0.0002)
                            plans.append(dict(stage='exit_handoff', passed=rev_eh['passed_geometry'], states=rev_eh['states'], pe_m=rev_eh['position_error_m']))
                            if not rev_eh['passed_geometry']:
                                raise RuntimeError(f'exit_handoff planning failed: {rev_eh}')
                            controller = MotorHandoffController(cm, est_q, path_eh[:, qmap])
                            phase = 'exit_handoff'
                            dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
                        elif phase == 'exit_handoff':
                            bay_root_xy_at_exit_start = d.qpos[:2].copy()
                            exit_walker = EmptyHandWalker(cm, est_q.copy(), exit_route[-1]['goal_xy_m'], route=exit_route)
                            phase = 'exit_walk'
                            dur = 140.0
                        phase_start = time_s
                        phase_end_us = elapsed_us + round(dur * 1e6)
                        phase_specs.append(dict(name=phase, begin_s=time_s, end_s=time_s + dur))
                        events.append(dict(
                            time_s=time_s, phase=phase, plant_reset=False, privileged_root=False,
                            est_xy_err_m=float(np.linalg.norm(est_q[:2] - d.qpos[:2])),
                        ))
                        print(f'[sim={time_s:6.2f}s | wall={time.monotonic()-started:6.1f}s] PHASE -> {phase} '
                              f'(dur={dur:.2f}s, est_xy_err={np.linalg.norm(est_q[:2]-d.qpos[:2])*1e3:.3f}mm)', flush=True)

                    if phase == 'exit_walk':
                        wpkt = dict(pkt, time_s=0.0, depth=None)
                        d.ctrl[:] = exit_walker.torque(wpkt)
                    else:
                        d.ctrl[:] = controller.torque(est_q, est_v, time_s - phase_start)

            if a.record_trace:
                controls.append(d.ctrl.copy())
                native_steps.append(dt)

            mujoco.mj_step(m, d)
            elapsed_us += round(dt * 1e6)

            contacts = contact_audit.observe(d, audit_phase_name(phase), -1)
            for k, val in contacts['peaks'].items():
                peaks[k] = max(peaks[k], val)
            violations.extend(contacts['violations'])
            if contacts['optical_contact']:
                failure = 'Gold reference optical face contacted during Stage 11-12 closeout'

            # Independent audit of optical_witness_white contacts
            geoms = d.contact.geom
            w_mask = np.any(witness_geoms[geoms], axis=1)
            if np.any(w_mask):
                w_depth = -d.contact.dist[w_mask]
                peaks['witness_environment'] = max(peaks['witness_environment'], float(np.max(w_depth)))
                if np.any(w_depth > 0.00002):
                    failure = 'Optical white witness exceeded 20 um contact penetration bound'
                if np.any(w_mask & np.any(robot_geoms[geoms], axis=1) & (d.contact.dist <= 0.0)):
                    witness_robot_contact = True
                    failure = 'Robot contacted mounted optical_witness_white during closeout'

            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))

            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            door_slide = float(d.joint('nicolet_door_slide').qpos[0])
            if phase in {'reopen', 'close_handoff'}:
                cover_reopen_peak = max(cover_reopen_peak, -cover_angle)
            if phase == 'return_walk':
                if abs(cover_angle) >= 0.01:
                    failure = 'Sample bay opened during return_walk'
                if abs(door_slide) >= 0.001:
                    failure = 'Sliding sample window opened during return_walk'
            if phase == 'close_handoff' and cover_angle > -0.95:
                failure = 'Sample bay did not remain open during close_handoff'
            if phase in {'exit_handoff', 'exit_walk'}:
                if abs(cover_angle) >= 0.01:
                    failure = 'Sample bay did not remain closed after close_final'
                if abs(door_slide) >= 0.001:
                    failure = 'Sliding sample window opened during exit'

            if audit_tick:
                mount = mount_audit.observe(d)
                ok_w = (mount.object_id == 'optical_witness_white') if time_s < 0.30 else (mount.valid and mount.object_id == 'optical_witness_white')
                witness_mount_samples.append(ok_w)
                if not ok_w:
                    failure = f'White witness lost stable port mount during {phase}'

            if control_tick and a.record_trace:
                samples.append(np.r_[d.time, d.qpos, d.qvel])
                phase_samples.append(len(phase_specs) - 1)

            if violations or peaks['finger_force'] > 4.0 or peaks['cover_force'] > 4.0 or peaks['joint'] > 0.01 or peaks['tilt'] > 0.2 or peaks['drop'] > 0.05 or np.any(d.warning.number):
                failure = failure or 'Private evaluator stopped a physical boundary violation'
            if failure:
                print(f'[FAILED sim={d.time:.3f}s phase={phase}] {failure} violations={violations[:2]}', flush=True)
                break

            if exit_done:
                completed_all = True
                phase_specs[-1]['end_s'] = float(d.time)
                print(f'[STAGE 11-12 COMPLETE sim={d.time:.3f}s | wall={time.monotonic()-started:.1f}s]', flush=True)
                break

            if time_s - last_log >= 5.0:
                sub = ''
                if phase == 'return_walk':
                    sub = f' walk={walker.walker.phase}'
                elif phase == 'exit_walk' and exit_walker is not None:
                    sub = f' walk={exit_walker.walker.phase}'
                print(f'  hb sim={time_s:6.2f}s wall={time.monotonic()-started:6.1f}s phase={phase}{sub} '
                      f'cover={cover_angle:+.3f}rad icp_err={peaks["public_root_xy_err_post_icp"]*1e3:.3f}mm '
                      f'f_max={max(peaks["finger_force"], peaks["cover_force"]):.2f}N pen_other={peaks["other"]*1e6:.1f}um', flush=True)
                last_log = time_s
    except (ValueError, RuntimeError) as err:
        failure = str(err)
        print(f'[EXCEPTION sim={d.time:.3f}s phase={phase}] {failure}', flush=True)
    finally:
        if estimator is not None:
            estimator.close()
        map_cam.close()
        for n, h in handlers.items():
            signal.signal(n, h)

    exit_feet = np.array([d.site(side + '_sole').xpos for side in ['left', 'right']])
    exit_foot_goal_err = float(np.linalg.norm(exit_feet[:, :2].mean(0) - np.array(exit_route[-1]['goal_xy_m'])))
    exit_retreat_m = 0.0 if bay_root_xy_at_exit_start is None else float(bay_root_xy_at_exit_start[0] - d.qpos[0])
    final_cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
    final_door_slide = float(d.joint('nicolet_door_slide').qpos[0])

    checks = dict(
        completed=bool(completed_all and failure is None),
        zero_privileged_root=True,
        cover_reopened_for_unload=bool(cover_reopen_peak >= 0.95),
        cover_and_window_finally_closed=bool(abs(final_cover_angle) < 0.01 and abs(final_door_slide) < 0.001),
        exited_clear_of_bench=bool(exit_retreat_m >= 0.20 and exit_foot_goal_err < 0.02),
        witness_undisturbed_throughout=bool(witness_mount_samples) and all(witness_mount_samples) and (not witness_robot_contact),
        contacts=bool(not violations and not witness_robot_contact),
        forces=bool(peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0),
        joint_limits=bool(peaks['joint'] <= 0.01),
        body_stable=bool(peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05),
        no_external_forces=not (np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        no_warnings=not np.any(d.warning.number),
    )

    contract['phases'] = phase_specs
    contract['plans'] = plans
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')
    (out / 'events.json').write_text(json.dumps(events, indent=2) + '\n')

    extra_hashes = {}
    if a.record_trace and controls:
        print(f'[SAVING TRACE {len(controls)} steps, {len(all_sensors)} sensors, {len(map_frame_hashes)} map frames...]', flush=True)
        np.savez_compressed(
            out / 'trace.npz',
            samples=np.asarray(samples),
            motor_controls=np.asarray(controls),
            phase=np.asarray(phase_samples),
            native_timestep_s=np.asarray(native_steps),
            initial_qpos=init_q,
            initial_qvel=init_v,
            final_qpos=d.qpos,
            final_qvel=d.qvel,
        )
        np.savez_compressed(out / 'sensors.npz', **{k: np.array([v[k] for v in all_sensors]) for k in all_sensors[0]})
        (out / 'map_frames_index.json').write_text(json.dumps(map_frame_hashes, indent=2) + '\n')
        extra_hashes = dict(
            contract_sha256=sha(out / 'contract.json'),
            trace_sha256=sha(out / 'trace.npz'),
            sensors_sha256=sha(out / 'sensors.npz'),
            map_frames_index_sha256=sha(out / 'map_frames_index.json'),
        )

    report = dict(
        scope=__doc__,
        passed_public_stage11_12=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        failure=failure,
        simulated_seconds=float(d.time),
        wall_seconds=time.monotonic() - started,
        cover_reopen_peak_rad=cover_reopen_peak,
        final_cover_angle_rad=final_cover_angle,
        final_door_slide_m=final_door_slide,
        exit_retreat_x_m=exit_retreat_m,
        exit_foot_goal_error_m=exit_foot_goal_err,
        final_root_xy_m=d.qpos[:2].tolist(),
        witness_mount_samples=len(witness_mount_samples),
        peaks=peaks,
        violations=violations[:10],
        plans=plans,
        map_registrations=0 if estimator is None else len(estimator.map_events),
        map_accepted=0 if estimator is None else sum(1 for e in estimator.map_events if e['registration']['accepted']),
        privileged_root_feedback=False,
        specimen_unload_from_port_executed=False,
        independent_replay_required=True,
        complete_demo_qualified=False,
        **extra_hashes,
    )
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'DONE: passed={report["passed_public_stage11_12"]} sim={d.time:.2f}s wall={report["wall_seconds"]:.1f}s '
          f'reopen={cover_reopen_peak:.3f}rad retreat={exit_retreat_m*1e3:.1f}mm checks={checks}', flush=True)
    raise SystemExit(0 if report['passed_public_stage11_12'] else 1)


if __name__ == '__main__':
    main()
