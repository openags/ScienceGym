#!/usr/bin/env python3
"""Run public-sensor Stage 9a reference recovery (zero privileged root).

Continues directly from the independently-replayed terminal state of Stage 7-8
(measurement_public_stage78_01) using ONLY public robot sensors (encoders, IMU,
and 2 Hz head-depth projective ICP MapLocalization) across 5 uninterrupted phases:
  1. return_walk       (EmptyHandWalker: 4-segment return to FTIR bay)
  2. reopen_handoff    (public-state RRT bridge + MotorHandoffController)
  3. reopen            (CoverOpeningController: reopen Nicolet cover)
  4. retrieval_handoff (public-state RRT bridge + MotorHandoffController)
  5. retrieve_reference (ReferenceRetrievalController: remove gold pike_reference
                         from IntegratIR port and replace into protective cap)

Zero privileged root pose/velocity enters any controller or planner. Independent
physical evaluators audit contacts, forces, cover angle, reference return to cap,
and empty measurement-port readiness for Stage 9b white-witness installation.
"""
import argparse
import copy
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
from ftir_process_adapter import NativeInstrumentAdapter, Setup
from motor_handoff_controller import MotorHandoffController
from observations import robot_joints
from probe_station_step import EmptyHandWalker
from reference_controller import ReferenceRetrievalController, make_recipe
from tool_cameras import HeadDepthCamera

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        '--stage78-run',
        type=Path,
        default=HERE / 'analysis/measurement_public_stage78_01',
        help='Independently verified Stage 7-8 pack providing world.xml, final state, and public terminal estimate',
    )
    p.add_argument(
        '--ref-sequence',
        type=Path,
        default=HERE / 'analysis/measurement_reference_close_sequence_01',
        help='Verified Stage 7 recipes/screens/controller_paths source',
    )
    p.add_argument(
        '--return-route-replay',
        type=Path,
        default=HERE / 'analysis/measurement_station_return_replay_06',
        help='Verified 4-segment return route from keys back to FTIR bay',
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

    s78 = a.stage78_run.resolve()
    ref_dir = a.ref_sequence.resolve()
    ret_dir = a.return_route_replay.resolve()
    key_dir = a.key_run.resolve()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    # Verify Stage 7-8 parent passed independent zero-error replay
    s78_phys = json.loads((s78 / 'physical_review.json').read_text())
    assert s78_phys['passed'] and s78_phys['controller_executed'] is False
    s78_c = json.loads((s78 / 'contract.json').read_text())
    s78_scr = json.loads((s78 / 'station_controller_record.json').read_text())
    ref_c = json.loads((ref_dir / 'contract.json').read_text())
    oc = json.loads((ref_dir / 'opening_contract.json').read_text())
    oscreen = json.loads((ref_dir / 'opening_screen.json').read_text())
    rc = json.loads((ref_dir / 'reference_contract.json').read_text())
    ret_rev = json.loads((ret_dir / 'review.json').read_text())
    assert ret_rev['passed_independent_station_step']
    return_route = ret_rev['station_route']['requested']

    (out / 'world.xml').write_bytes((s78 / 'world.xml').read_bytes())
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
        reference_approach = z['reference_approach'].copy()
        transfer_path = z['reference_transfer'].copy()
        closing_bridge_0 = z['closing_bridge'][0].copy()

    # Initialize physical plant ONCE at exact verified terminal state of Stage 7-8
    with np.load(s78 / 'trace.npz') as z:
        init_q = z['final_qpos'].copy()
        init_v = z['final_qvel'].copy()
    d.qpos[:] = init_q
    d.qvel[:] = init_v
    mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    # Nominal cup reference position from declared initial scene prior (evaluator-only)
    d_prior = mujoco.MjData(m)
    d_prior.qpos[:] = ref_c['initial_qpos']
    mujoco.mj_kinematics(m, d_prior)
    ref_body = m.body('pike_reference').id
    cup_body = m.body('pike_reference_cap').id
    cup_reference_position = d_prior.body(ref_body).xpos.copy()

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

    # Bootstrap PUBLIC return walker strictly from Stage 8's PUBLIC terminal root estimate + native encoders/IMU!
    public_stage8_root = s78_scr['key_setup_from_own_estimate']['root_qpos']
    first_pkt = read_sensor_packet(0.0)
    boot_est = PublicOwnStateEstimator(cm, public_stage8_root[:2], first_pkt, visual_map_feedback=False)
    est_start_q = boot_est.d.qpos.copy()
    boot_est.close()
    print(f'[BOOT] public Stage-8 root XY err vs plant: {np.linalg.norm(est_start_q[:2]-d.qpos[:2])*1e3:.3f}mm', flush=True)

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
    fingers = {m.body(n).id for n in s78_c['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in s78_c['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in s78_c['opening_intended_parts']}
    qa_act = m.jnt_qposadr[m.actuator_trnid[:, 0]]
    ranges = m.jnt_range[m.actuator_trnid[:, 0]]
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers,
    )
    mount_audit = NativeMountAudit(m)
    prep = json.loads((s78 / 'prepared_setup_review.json').read_text())
    setup = Setup(**prep['setup'])
    adapter = NativeInstrumentAdapter(m)
    map_cam = HeadDepthCamera(m)

    # Nominal planning scene states (ZERO live object truth; pure static CAD priors!)
    port_R = d_prior.xmat[m.body('installed_pike_panel_source_frame').id].reshape(3, 3)
    port_p = d_prior.xpos[m.body('installed_pike_panel_source_frame').id]
    # Installed gold reference sits upside-down (gold face down) on the port plane z=0.102m,
    # body origin 0.033m above optical face -> local [0.04, -0.01, 0.135], R = port_R @ diag(1,-1,-1).
    ref_qa = m.jnt_qposadr[m.joint('pike_reference_free').id]
    ref_prior_pos = port_p + port_R @ np.array([0.04, -0.01, 0.135])
    ref_prior_quat = Rotation.from_matrix(port_R @ np.diag([1.0, -1.0, -1.0])).as_quat(scalar_first=True)
    q_scene_closed = np.array(ref_c['initial_qpos'], dtype=float)
    q_scene_closed[ref_qa:ref_qa + 3] = ref_prior_pos
    q_scene_closed[ref_qa + 3:ref_qa + 7] = ref_prior_quat
    q_scene_open = q_scene_closed.copy()
    q_scene_open[m.jnt_qposadr[m.joint('nicolet_cover_hinge').id]] = -1.068

    contract = dict(
        scope=__doc__,
        world_sha256=sha(out / 'world.xml'),
        source_stage78_run=str(s78),
        source_stage78_physical_review_sha256=sha(s78 / 'physical_review.json'),
        source_stage78_trace_sha256=sha(s78 / 'trace.npz'),
        robot_model_sha256=sha(robot_model_path),
        initial_qpos=init_q.tolist(),
        initial_qvel=init_v.tolist(),
        public_initial_root_xy=list(public_stage8_root[:2]),
        return_route=return_route,
        sensor_joint_order=list(sensor_names),
        privileged_root_feedback=False,
        plant_initializations=1,
        plant_resets_after_initialization=0,
        complete_demo_qualified=False,
    )
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')

    # Runtime state
    walker = EmptyHandWalker(cm, est_start_q, return_route[-1]['goal_xy_m'], route=return_route)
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
        finger_force=0.0, cover_force=0.0, tilt=0.0, drop=0.0, joint=0.0,
        public_root_xy_err_post_icp=0.0, public_root_xy_err_pre_icp=0.0,
    )
    violations = []
    events = [dict(time_s=0.0, phase='return_walk', plant_reset=False, privileged_root=False)]
    plans = []
    phase_specs = [dict(name='return_walk', begin_s=0.0, end_s=None)]
    samples = []
    controls = []
    phase_samples = []
    native_steps = []
    all_sensors = []
    map_frame_hashes = []

    mount_before_ret = []
    last_mount = None
    cup_tail = []
    return_hold = 0.0
    cover_reopen_peak = 0.0
    failure = None
    completed_all = False
    ret_actor = None
    started = time.monotonic()
    last_log = -5.0
    stop = {'signal': None}
    handlers = {n: signal.signal(n, lambda n, f: stop.update(signal=n)) for n in [signal.SIGINT, signal.SIGTERM]}

    def audit_phase_name(ph):
        if ph == 'reopen':
            return 'open'
        if ph == 'retrieve_reference':
            return 'reference'
        return ph

    print(f'[START M3 Stage 9a public-sensor recovery] record_trace={a.record_trace}', flush=True)
    try:
        while True:
            if stop['signal'] is not None:
                raise RuntimeError(f'Interrupted by signal {stop["signal"]}')
            dt = 0.00005 if phase == 'retrieve_reference' else 0.0002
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
                            # Transition return_walk -> reopen_handoff using PUBLIC visual ICP!
                            walk_est_xy = walker.walker.d.qpos[:2].copy()
                            pre_icp_err = float(np.linalg.norm(walk_est_xy - d.qpos[:2]))
                            peaks['public_root_xy_err_pre_icp'] = pre_icp_err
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

                            # Plan reopen_handoff strictly from PUBLIC est_q + nominal closed scene!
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
                else:
                    # Manipulation phases: strictly public RollingFootOdometry + 2 Hz MapLocalization!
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
                            q_plan_start = q_scene_open.copy()
                            q_plan_start[qmap] = est_q
                            q_target = q_plan_start.copy()
                            q_target[qmap] = closing_bridge_0
                            path_rh, rev_rh = plan_handoff(m_plan, q_plan_start, q_target, floor_names)
                            plans.append(dict(stage='retrieval_handoff', passed=rev_rh['passed_geometry'], states=rev_rh['states'], pe_m=rev_rh['position_error_m']))
                            if not rev_rh['passed_geometry']:
                                raise RuntimeError(f'retrieval_handoff planning failed: {rev_rh}')
                            controller = MotorHandoffController(cm, est_q, path_rh[:, qmap])
                            phase = 'retrieval_handoff'
                            dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
                        elif phase == 'retrieval_handoff':
                            ret_actor = ReferenceRetrievalController(
                                cm, est_q, reference_approach, make_recipe(rc),
                                transfer_path, np.array(rc['initial_qpos'])[qmap],
                            )
                            controller = ret_actor
                            phase = 'retrieve_reference'
                            dur = float(np.ceil((rc['planned_duration_s'] - ret_actor.time_origin) * 1000.0) / 1000.0)
                        elif phase == 'retrieve_reference':
                            completed_all = True
                            print(f'[STAGE 9a COMPLETE sim={time_s:.3f}s | wall={time.monotonic()-started:.1f}s]', flush=True)
                            break
                        phase_start = time_s
                        phase_end_us = elapsed_us + round(dur * 1e6)
                        phase_specs.append(dict(name=phase, begin_s=time_s, end_s=time_s + dur))
                        events.append(dict(time_s=time_s, phase=phase, plant_reset=False, privileged_root=False,
                                           est_xy_err_m=float(np.linalg.norm(est_q[:2] - d.qpos[:2]))))
                        print(f'[sim={time_s:6.2f}s | wall={time.monotonic()-started:6.1f}s] PHASE -> {phase} '
                              f'(dur={dur:.2f}s, est_xy_err={np.linalg.norm(est_q[:2]-d.qpos[:2])*1e3:.3f}mm)', flush=True)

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
                failure = 'Optical reference face contacted during recovery'
            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))

            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            if phase in {'reopen', 'retrieval_handoff', 'retrieve_reference'}:
                cover_reopen_peak = max(cover_reopen_peak, -cover_angle)
            if phase == 'return_walk':
                if abs(cover_angle) >= 0.01:
                    failure = 'Sample bay opened during return_walk'
                if abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                    failure = 'Sample window opened during return_walk'
            if phase in {'retrieval_handoff', 'retrieve_reference'} and cover_angle > -0.95:
                failure = 'Sample bay did not remain open during reference retrieval'

            if audit_tick:
                mount = mount_audit.observe(d)
                last_mount = mount
                if phase != 'retrieve_reference':
                    # NativeMountAudit requires a 0.25 s continuous dwell from t=0 to set valid=True;
                    # verify all 8 physical mount checks (object_id=='pike_reference') immediately and
                    # require full dwell validity (mount.valid) once t >= 0.30 s.
                    ok_m = (mount.object_id == 'pike_reference') if time_s < 0.30 else (mount.valid and mount.object_id == 'pike_reference')
                    mount_before_ret.append(ok_m)
                    if not ok_m:
                        failure = f'Reference lost stable installation during {phase}'

            if phase == 'retrieve_reference' and ret_actor is not None:
                t_ref = ret_actor.core.motion_time(time_s - phase_start + ret_actor.time_origin)
                sched = rc['return_schedule']
                if sched['return_begin_s'] + 1.0 < t_ref < sched['cup_settle_s'] and contacts['held'] and not contacts['supported']:
                    return_hold += dt
                if t_ref > sched['cup_retreat_s'] + 2.0:
                    cup_tail.append(bool(contacts['supported'] and not contacts['held']))

            if control_tick and a.record_trace:
                samples.append(np.r_[d.time, d.qpos, d.qvel])
                phase_samples.append(len(phase_specs) - 1)

            if violations or peaks['finger_force'] > 4.0 or peaks['cover_force'] > 4.0 or peaks['joint'] > 0.01 or peaks['tilt'] > 0.2 or peaks['drop'] > 0.05 or np.any(d.warning.number):
                failure = failure or 'Private evaluator stopped a physical boundary violation'
            if failure:
                print(f'[FAILED sim={d.time:.3f}s phase={phase}] {failure} violations={violations[:2]}', flush=True)
                break

            if time_s - last_log >= 5.0:
                sub = f' walk={walker.walker.phase}' if phase == 'return_walk' else ''
                print(f'  hb sim={time_s:6.2f}s wall={time.monotonic()-started:6.1f}s phase={phase}{sub} '
                      f'cover={cover_angle:+.3f}rad icp_err={peaks["public_root_xy_err_post_icp"]*1e3:.3f}mm '
                      f'f_max={peaks["finger_force"]:.2f}N pen_other={peaks["other"]*1e6:.1f}um', flush=True)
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

    replacement_err = float(np.linalg.norm(d.body(ref_body).xpos - cup_reference_position))
    if last_mount is None or (mount_audit.last_time is not None and float(d.time) > mount_audit.last_time):
        final_mount = mount_audit.observe(d)
    else:
        final_mount = last_mount
    checks = dict(
        completed=bool(completed_all and failure is None),
        zero_privileged_root=True,
        reference_stable_before_retrieval=bool(mount_before_ret) and all(mount_before_ret),
        cover_reopened=bool(cover_reopen_peak >= 0.9),
        reference_carried_back=bool(return_hold > 1.0),
        reference_returned_to_cap=bool(cup_tail) and all(cup_tail) and replacement_err < 0.002,
        port_empty_and_ready_for_sample=bool((not final_mount.valid) and final_mount.object_id is None and float(d.joint('nicolet_cover_hinge').qpos[0]) <= -0.95),
        contacts=not violations,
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
        print(f'[SAVING TRACE {len(controls)} steps, {len(all_sensors)} sensors...]', flush=True)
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
        passed_public_stage9a=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        failure=failure,
        simulated_seconds=float(d.time),
        wall_seconds=time.monotonic() - started,
        replacement_error_m=replacement_err,
        return_hold_s=return_hold,
        cup_tail_samples=len(cup_tail),
        peaks=peaks,
        violations=violations[:10],
        plans=plans,
        map_registrations=0 if estimator is None else len(estimator.map_events),
        map_accepted=0 if estimator is None else sum(1 for e in estimator.map_events if e['registration']['accepted']),
        privileged_root_feedback=False,
        independent_replay_required=True,
        complete_demo_qualified=False,
        **extra_hashes,
    )
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'DONE: passed={report["passed_public_stage9a"]} sim={d.time:.2f}s wall={report["wall_seconds"]:.1f}s '
          f'repl_err={replacement_err*1e3:.3f}mm checks={checks}', flush=True)
    raise SystemExit(0 if report['passed_public_stage9a'] else 1)


if __name__ == '__main__':
    main()
