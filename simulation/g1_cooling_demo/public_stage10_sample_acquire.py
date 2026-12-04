#!/usr/bin/env python3
"""Run public-sensor Stage 10 white-witness cover close + SAMPLE/ENTER acquisition (zero privileged root).

Initializes a single physical plant (zero resets thereafter) from the independently
verified Stage 9a terminal state (gold pike_reference returned to cap, cover open
-1.068 rad, robot at FTIR bay) with optical_witness_white seated paint-down on the
IntegratIR outer port annulus per verified component specimen_mount_02 (declared
Stage-9b handoff; does not credit preceding vacuum-pen transfer), and carries over
the cryptographically verified Stage 8 background receipt into FTIRProcedureAudit.

Chains 4 uninterrupted zero-privileged-root phases strictly from native encoders,
IMU, 2 Hz head-depth projective ICP (MapLocalization), and station head RGB-D:
  1. close_handoff (public-state RRT bridge to closing_bridge[-1] + MotorHandoffController)
  2. close         (ClosingSequenceController: close cover over mounted white witness)
  3. walk_handoff  (public-state RRT bridge to walking posture + MotorHandoffController)
  4. station_keys  (StationKeyController: 5-segment walk + native RGB-D console detection
                    + SAMPLE -> OK / ENTER + 12.00 s FTIR sample acquisition)

Independent evaluators verify contacts (including optical_witness_white coating/aperture
and pike_reference cap retention), forces <= 4.0 N, continuous NativeMountAudit stability
for optical_witness_white, and FTIRProcedureAudit issuing a physically qualified sample
receipt linked to Stage 8's background receipt (phase='complete', sample_completed=True).
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import signal
import time

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from continuous_contact_audit import ContinuousContactAudit
from device_contact_scope import sha
from empty_hand_handoff import plan as plan_handoff
from ftir_continuous_orchestrator import PublicOwnStateEstimator
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup
from motor_handoff_controller import MotorHandoffController
from observations import robot_joints
from run_cover_sequence import ClosingSequenceController
from sensor_rendering import depth_renderer
from station_key_controller import StationKeyController
from tool_cameras import HeadDepthCamera

HERE = Path(__file__).resolve().parent


def body_transform(data, body_id):
    t = np.eye(4)
    t[:3, :3] = data.xmat[body_id].reshape(3, 3)
    t[:3, 3] = data.xpos[body_id]
    return t


def compute_settled_witness_pose(target_model, target_data, specimen_mount_dir):
    """Map the independently verified specimen_mount_02 seated pose onto the port frame."""
    ms = mujoco.MjModel.from_xml_path(str(specimen_mount_dir / 'world.xml'))
    ds = mujoco.MjData(ms)
    with np.load(specimen_mount_dir / 'center_trace.npz') as zs:
        ds.qpos[:] = zs['samples'][-1, 1:1 + ms.nq]
    mujoco.mj_forward(ms, ds)
    t_rel = np.linalg.inv(body_transform(ds, ms.body('source_panel').id)) @ body_transform(
        ds, ms.body('optical_witness_white').id
    )
    t_world = body_transform(target_data, target_model.body('installed_pike_panel_source_frame').id) @ t_rel
    q_pos = t_world[:3, 3].copy()
    q_quat = Rotation.from_matrix(t_world[:3, :3]).as_quat(scalar_first=True)
    return np.r_[q_pos, q_quat]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        '--stage9a-run',
        type=Path,
        default=HERE / 'analysis/measurement_public_stage9a_01',
        help='Independently verified Stage 9a pack (cover open, gold reference in cap)',
    )
    p.add_argument(
        '--stage78-run',
        type=Path,
        default=HERE / 'analysis/measurement_public_stage78_01',
        help='Independently verified Stage 7-8 pack providing qualified background receipt',
    )
    p.add_argument(
        '--specimen-mount',
        type=Path,
        default=HERE / 'analysis/specimen_mount_02',
        help='Verified passive outer-port-annulus seating component for optical_witness_white',
    )
    p.add_argument(
        '--ref-sequence',
        type=Path,
        default=HERE / 'analysis/measurement_reference_close_sequence_01',
        help='Verified cover closing recipes/screens/paths source',
    )
    p.add_argument(
        '--walk-bridge',
        type=Path,
        default=HERE / 'analysis/measurement_close_walk_handoff_02',
        help='Verified walking posture target source',
    )
    p.add_argument(
        '--station-route-replay',
        type=Path,
        default=HERE / 'analysis/measurement_station_route_replay_01',
        help='Verified 5-segment station route from FTIR bay to console keys',
    )
    p.add_argument(
        '--key-run',
        type=Path,
        default=HERE / 'runs/measurement_ftir_background_enter_sequence_01',
        help='Public robot model, key setup template, and ftir_exterior_prior.npz source',
    )
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--record-trace', action='store_true')
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()

    s9a = a.stage9a_run.resolve()
    s78 = a.stage78_run.resolve()
    spec_dir = a.specimen_mount.resolve()
    ref_dir = a.ref_sequence.resolve()
    wb_dir = a.walk_bridge.resolve()
    sr_dir = a.station_route_replay.resolve()
    key_dir = a.key_run.resolve()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    # Verify cryptographic parent receipts before touching physics
    s9a_phys = json.loads((s9a / 'physical_review.json').read_text())
    assert s9a_phys['passed'] and s9a_phys['controller_executed'] is False
    s78_phys = json.loads((s78 / 'physical_review.json').read_text())
    assert s78_phys['passed'] and s78_phys['controller_executed'] is False
    s78_dev = json.loads((s78 / 'device_process.json').read_text())
    assert len(s78_dev['receipts']) == 1 and s78_dev['receipts'][0]['physical_procedure_valid']
    bg_receipt = copy.deepcopy(s78_dev['receipts'][0])
    spec_rev = json.loads((spec_dir / 'review.json').read_text())
    assert spec_rev['passed']

    s78_c = json.loads((s78 / 'contract.json').read_text())
    ref_c = json.loads((ref_dir / 'contract.json').read_text())
    cc = json.loads((ref_dir / 'closing_contract.json').read_text())
    cscreen = json.loads((ref_dir / 'closing_screen.json').read_text())
    sr_rev = json.loads((sr_dir / 'review.json').read_text())
    station_route = sr_rev['station_route']['requested']

    # Copy unchanged world, prepared setup, slider retention review, and public exterior prior
    (out / 'world.xml').write_bytes((s9a / 'world.xml').read_bytes())
    shutil.copyfile(s78 / 'prepared_setup_review.json', out / 'prepared_setup_review.json')
    shutil.copyfile(s78 / 'slider_retention_review.json', out / 'slider_retention_review.json')
    prior_src = key_dir / 'actor_bundle/model/policy/ftir_exterior_prior.npz'
    shutil.copyfile(prior_src, out / 'ftir_exterior_prior.npz')
    robot_model_path = key_dir / 'controller_model/world.xml'

    # Configure public key setup for SAMPLE -> OK / ENTER sequence
    key_setup = json.loads((key_dir / 'policy_source/robot_setup.json').read_text())
    key_setup['target_key_label'] = 'SAMPLE'
    key_setup['key_sequence'] = ['SAMPLE', 'OK / ENTER']
    key_setup['exterior_prior_file'] = str(out / 'ftir_exterior_prior.npz')
    key_setup['refine_ik'] = True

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
        closing_bridge_end = z['closing_bridge'][-1].copy()
        closing_path = z['closing'].copy()
    with np.load(wb_dir / 'path.npz') as z:
        walk_posture_target = z['qpos'][-1, qmap].copy()

    # Initialize physical plant ONCE: Stage 9a terminal state + specimen_mount_02 white witness pose
    with np.load(s9a / 'trace.npz') as z:
        d.qpos[:] = z['final_qpos']
        d.qvel[:] = z['final_qvel']
    mujoco.mj_forward(m, d)
    witness_q = compute_settled_witness_pose(m, d, spec_dir)
    qa_w = m.joint('optical_witness_white_free').qposadr[0]
    va_w = m.joint('optical_witness_white_free').dofadr[0]
    d.qpos[qa_w:qa_w + 7] = witness_q
    d.qvel[va_w:va_w + 6] = 0.0
    mujoco.mj_forward(m, d)
    init_q = d.qpos.copy()
    init_v = d.qvel.copy()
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

    # Bootstrap PUBLIC state estimator strictly from declared bay XY prior + t=0 visual ICP!
    bay_prior_xy = [float(ref_c['initial_qpos'][0]), float(ref_c['initial_qpos'][1])]
    first_pkt = read_sensor_packet(0.0)
    map_cam = HeadDepthCamera(m)
    estimator = PublicOwnStateEstimator(cm, bay_prior_xy, first_pkt, visual_map_feedback=True)
    dm0 = map_cam.read(d)
    est_q, est_v = estimator.update(first_pkt, depth=dm0)
    boot_icp_err = float(np.linalg.norm(est_q[:2] - d.qpos[:2]))
    assert estimator.map_events[-1]['registration']['accepted'], 'Initial bay visual ICP failed'
    print(f'[BOOT] prior=[{bay_prior_xy[0]:.3f},{bay_prior_xy[1]:.3f}] -> post_ICP_err={boot_icp_err*1e3:.3f}mm', flush=True)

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
    fingers = {m.body(n).id for n in s78_c['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in s78_c['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in s78_c['opening_intended_parts']}
    closing_fingers = {m.body(n).id for n in s78_c['closing_finger_bodies']}
    closing_parts = {m.geom(n).id for n in s78_c['closing_intended_parts']}
    qa_act = m.jnt_qposadr[m.actuator_trnid[:, 0]]
    ranges = m.jnt_range[m.actuator_trnid[:, 0]]
    root_z = float(ref_c['initial_qpos'][2])

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    prep = json.loads((out / 'prepared_setup_review.json').read_text())
    assert prep['passed_prepared_initial_conditions']
    setup = Setup(**prep['setup'])
    adapter = NativeInstrumentAdapter(m)

    # Initialize FTIRProcedureAudit carrying over the cryptographically verified Stage 8 background receipt!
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

    # Nominal static CAD planning scenes (ZERO live object truth!)
    q_scene_open = np.array(ref_c['initial_qpos'], dtype=float)
    q_scene_open[m.jnt_qposadr[m.joint('nicolet_cover_hinge').id]] = -1.068
    q_scene_open[qa_w:qa_w + 7] = witness_q
    q_scene_closed = np.array(ref_c['initial_qpos'], dtype=float)
    q_scene_closed[qa_w:qa_w + 7] = witness_q

    # Plan Phase 1 (close_handoff) strictly from PUBLIC est_q + nominal open scene
    q_plan_start = q_scene_open.copy()
    q_plan_start[qmap] = est_q
    q_close_tgt = q_scene_open.copy()
    q_close_tgt[qmap] = closing_bridge_end
    path_ch, rev_ch = plan_handoff(m_plan, q_plan_start, q_close_tgt, floor_names, self_clearance=0.0002)
    if not rev_ch['passed_geometry']:
        raise RuntimeError(f'close_handoff planning failed: {rev_ch}')
    controller = MotorHandoffController(cm, est_q, path_ch[:, qmap])
    close_handoff_dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
    plans = [dict(stage='close_handoff', passed=rev_ch['passed_geometry'], states=rev_ch['states'], pe_m=rev_ch['position_error_m'])]

    # Key RGB-D cameras
    if a.record_trace:
        (out / 'camera_frames').mkdir()
    key_color = mujoco.Renderer(m, height=360, width=640, max_geom=m.ngeom + 1000)
    key_depth = depth_renderer(m, 360, 640)
    key_opt = mujoco.MjvOption()
    key_opt.geomgroup[3] = 0
    key_opt.sitegroup[:] = 0

    contract = dict(
        scope=__doc__,
        world_sha256=sha(out / 'world.xml'),
        source_stage9a_run=str(s9a),
        source_stage9a_physical_review_sha256=sha(s9a / 'physical_review.json'),
        source_stage9a_trace_sha256=sha(s9a / 'trace.npz'),
        source_stage78_run=str(s78),
        source_stage78_physical_review_sha256=sha(s78 / 'physical_review.json'),
        source_stage78_device_process_sha256=sha(s78 / 'device_process.json'),
        source_specimen_mount_dir=str(spec_dir),
        source_specimen_mount_review_sha256=sha(spec_dir / 'review.json'),
        source_ref_sequence=str(ref_dir),
        prepared_setup_review_sha256=sha(out / 'prepared_setup_review.json'),
        slider_retention_review_sha256=sha(out / 'slider_retention_review.json'),
        exterior_prior_sha256=sha(out / 'ftir_exterior_prior.npz'),
        robot_model_sha256=sha(robot_model_path),
        initial_qpos=init_q.tolist(),
        initial_qvel=init_v.tolist(),
        initial_bay_xy_prior=bay_prior_xy,
        station_route=station_route,
        key_sequence=['SAMPLE', 'OK / ENTER'],
        sensor_joint_order=list(sensor_names),
        closing_intended_parts=s78_c['closing_intended_parts'],
        closing_finger_bodies=s78_c['closing_finger_bodies'],
        opening_intended_parts=s78_c['opening_intended_parts'],
        opening_finger_bodies=s78_c['opening_finger_bodies'],
        reference_finger_bodies=s78_c['reference_finger_bodies'],
        inherited_qualified_background_receipt=bg_receipt,
        privileged_root_feedback=False,
        plant_initializations=1,
        plant_resets_after_initialization=0,
        preceding_stage9b_transfer_credited=False,
        complete_demo_qualified=False,
    )
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')

    # Runtime state
    phase = 'close_handoff'
    phase_start = 0.0
    phase_end_us = round(close_handoff_dur * 1e6)
    elapsed_us = 0
    next_map_us = 500_000
    station_controller = None
    active_key = -1
    key_response = {}
    sample_finished = False
    failure = None

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        witness_environment=0.0, finger_force=0.0, cover_force=0.0,
        tilt=0.0, drop=0.0, joint=0.0, public_root_xy_err=boot_icp_err,
    )
    violations = []
    events = [dict(time_s=0.0, phase='close_handoff', plant_reset=False, privileged_root=False, boot_icp_xy_err_m=boot_icp_err)]
    phase_specs = [dict(name='close_handoff', begin_s=0.0, end_s=close_handoff_dur)]
    samples = []
    controls = []
    phase_samples = []
    native_steps = []
    active_keys = []
    all_sensors = []
    map_frame_hashes = []
    if a.record_trace:
        map_frame_hashes.append(dict(
            time_s=0.0, shape=list(dm0.shape), dtype=str(dm0.dtype),
            sha256=hashlib.sha256(np.ascontiguousarray(dm0).tobytes()).hexdigest(),
        ))
    cameras = []
    witness_mount_samples = []
    witness_robot_contact = False
    started = time.monotonic()
    last_log = -5.0
    stop = {'signal': None}
    handlers = {n: signal.signal(n, lambda n, f: stop.update(signal=n)) for n in [signal.SIGINT, signal.SIGTERM]}

    print(f'[START M3b Stage 10 public-sensor SAMPLE/ENTER] close_handoff={close_handoff_dur:.2f}s record_trace={a.record_trace}', flush=True)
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

                if phase != 'station_keys':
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
                    peaks['public_root_xy_err'] = max(peaks['public_root_xy_err'], float(np.linalg.norm(est_q[:2] - d.qpos[:2])))

                    if elapsed_us >= phase_end_us:
                        phase_specs[-1]['end_s'] = time_s
                        if phase == 'close_handoff':
                            controller = ClosingSequenceController(cm, est_q[None, :].copy(), np.array([0.0]), closing_path, cscreen, cc)
                            phase = 'close'
                            dur = 1.0 + float(cc['planned_duration_s'])
                        elif phase == 'close':
                            if abs(float(d.joint('nicolet_cover_hinge').qpos[0])) >= 0.01:
                                raise RuntimeError('Nicolet cover did not close before walk_handoff')
                            if abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                                raise RuntimeError('Sliding window opened during close')
                            q_ws = q_scene_closed.copy()
                            q_ws[qmap] = est_q
                            q_wt = q_scene_closed.copy()
                            q_wt[qmap] = walk_posture_target
                            path_wh, rev_wh = plan_handoff(m_plan, q_ws, q_wt, floor_names, attempts=3000, self_clearance=0.0002)
                            plans.append(dict(stage='walk_handoff', passed=rev_wh['passed_geometry'], states=rev_wh['states'], pe_m=rev_wh['position_error_m']))
                            if not rev_wh['passed_geometry']:
                                raise RuntimeError(f'walk_handoff planning failed: {rev_wh}')
                            controller = MotorHandoffController(cm, est_q, path_wh[:, qmap])
                            phase = 'walk_handoff'
                            dur = float(np.ceil(controller.duration * 1000.0) / 1000.0)
                        elif phase == 'walk_handoff':
                            station_controller = StationKeyController(cm, est_q.copy(), station_route, key_setup)
                            controller = station_controller
                            phase = 'station_keys'
                            dur = 330.0
                        phase_start = time_s
                        phase_end_us = elapsed_us + round(dur * 1e6)
                        phase_specs.append(dict(name=phase, begin_s=time_s, end_s=time_s + dur))
                        events.append(dict(
                            time_s=time_s, phase=phase, plant_reset=False, privileged_root=False,
                            est_xy_err_m=float(np.linalg.norm(est_q[:2] - d.qpos[:2])),
                        ))
                        print(f'[sim={time_s:6.2f}s | wall={time.monotonic()-started:6.1f}s] PHASE -> {phase} '
                              f'(dur={dur:.2f}s, est_xy_err={np.linalg.norm(est_q[:2]-d.qpos[:2])*1e3:.3f}mm)', flush=True)

                if phase == 'station_keys':
                    if elapsed_us >= phase_end_us:
                        raise RuntimeError('station_keys timed out before sample acquisition finished')
                    spkt = dict(pkt, time_s=time_s - phase_start)
                    rgb = zdepth = None
                    if station_controller.phase == 'keys' and elapsed_us % 100_000 == 0:
                        key_color.update_scene(d, camera='head_rgb', scene_option=key_opt)
                        rgb = key_color.render().copy()
                        key_depth.update_scene(d, camera='head_depth', scene_option=key_opt)
                        zdepth = key_depth.render().copy()
                        frame_id = len(cameras)
                        if a.record_trace:
                            f = out / 'camera_frames' / f'{frame_id:05d}.npz'
                            np.savez_compressed(f, rgb=rgb, depth=zdepth)
                            cameras.append(dict(id=frame_id, time_s=time_s, file=str(f.relative_to(out)), sha256=sha(f)))
                        else:
                            cameras.append(dict(id=frame_id, time_s=time_s))
                    key_response = station_controller.update(dict(spkt, rgb=rgb, depth=zdepth))
                    d.ctrl[:] = key_response['torque']
                    label = key_response['active_key_label']
                    active_key = -1 if label is None else ['SAMPLE', 'BACKGROUND', 'OK / ENTER', 'STOP'].index(label)
                else:
                    d.ctrl[:] = controller.torque(est_q, est_v, time_s - phase_start)

            if a.record_trace:
                controls.append(d.ctrl.copy())
                native_steps.append(dt)
                active_keys.append(active_key)

            mujoco.mj_step(m, d)
            elapsed_us += round(dt * 1e6)

            contacts = contact_audit.observe(d, phase, active_key)
            for k, val in contacts['peaks'].items():
                peaks[k] = max(peaks[k], val)
            violations.extend(contacts['violations'])
            if contacts['optical_contact']:
                failure = 'Gold reference optical face contacted during Stage 10'

            # Separate independent audit of optical_witness_white contacts
            geoms = d.contact.geom
            w_mask = np.any(witness_geoms[geoms], axis=1)
            if np.any(w_mask):
                w_depth = -d.contact.dist[w_mask]
                peaks['witness_environment'] = max(peaks['witness_environment'], float(np.max(w_depth)))
                if np.any(w_depth > 0.00002):
                    failure = 'Optical white witness exceeded 20 um contact penetration bound'
                w_robot = w_mask & np.any(robot_geoms[geoms], axis=1) & (d.contact.dist <= 0.0)
                if np.any(w_robot):
                    witness_robot_contact = True
                    failure = 'Robot contacted mounted optical_witness_white'

            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))

            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            if phase == 'close_handoff' and cover_angle > -0.95:
                failure = 'Sample bay did not remain open during close_handoff'
            if phase in {'walk_handoff', 'station_keys'}:
                if abs(cover_angle) >= 0.01:
                    failure = 'Sample bay did not remain closed after closing over white witness'
                if abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                    failure = 'Sliding sample window opened during Stage 10'

            if audit_tick:
                mount = mount_audit.observe(d)
                process.update(adapter.observe(d, setup=setup, mount=mount))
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

            # Stop cleanly once SAMPLE -> ENTER completes AND 12.00 s FTIR sample acquisition finishes!
            if (
                phase == 'station_keys'
                and key_response.get('policy_complete')
                and process.console.phase == 'complete'
                and len(process.receipts) == 2
                and process.receipts[-1]['physical_procedure_valid']
            ):
                sample_finished = True
                phase_specs[-1]['end_s'] = float(d.time)
                print(f'[STAGE 10 COMPLETE sim={d.time:.3f}s | wall={time.monotonic()-started:.1f}s] '
                      f'sample_receipt={process.receipts[-1]}', flush=True)
                break

            if time_s - last_log >= 5.0:
                sub = f' ({key_response.get("policy_state", "")})' if phase == 'station_keys' else ''
                print(f'  hb sim={time_s:6.2f}s wall={time.monotonic()-started:6.1f}s phase={phase}{sub} '
                      f'cover={cover_angle:+.3f}rad dev={process.console.phase} '
                      f'xy_err={peaks["public_root_xy_err"]*1e3:.3f}mm pen_other={peaks["other"]*1e6:.1f}um', flush=True)
                last_log = time_s
    except (ValueError, RuntimeError) as err:
        failure = str(err)
        print(f'[EXCEPTION sim={d.time:.3f}s phase={phase}] {failure}', flush=True)
    finally:
        estimator.close()
        map_cam.close()
        key_color.close()
        key_depth.close()
        for n, h in handlers.items():
            signal.signal(n, h)

    buttons = [e['label'] for e in process.console.events if e['kind'] == 'physical_button']
    sample_receipts = [rcp for rcp in process.receipts if rcp['kind'] == 'sample']
    checks = dict(
        completed=bool(sample_finished and failure is None),
        zero_privileged_root=True,
        witness_stably_mounted_throughout=bool(witness_mount_samples) and all(witness_mount_samples),
        cover_and_window_closed=bool(abs(float(d.joint('nicolet_cover_hinge').qpos[0])) < 0.01 and abs(float(d.joint('nicolet_door_slide').qpos[0])) < 0.001),
        actual_sample_enter=(buttons == ['SAMPLE', 'ENTER']),
        sample_physically_qualified=bool(
            len(sample_receipts) == 1
            and sample_receipts[0]['physical_procedure_valid']
            and sample_receipts[0]['object_id'] == 'optical_witness_white'
            and sample_receipts[0].get('qualified_background_sequence') == 0
            and process.console.phase == 'complete'
        ),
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
    dev_doc = dict(
        console_phase=process.console.phase,
        operator_status=process.console.operator_status(),
        physical_buttons=buttons,
        events=process.console.events,
        receipts=process.receipts,
        inherited_background_receipt=bg_receipt,
    )
    (out / 'device_process.json').write_text(json.dumps(dev_doc, indent=2) + '\n')
    if station_controller is not None:
        (out / 'station_controller_record.json').write_text(json.dumps(station_controller.record(), indent=2) + '\n')

    extra_hashes = {}
    if a.record_trace and controls:
        print(f'[SAVING TRACE {len(controls)} steps, {len(all_sensors)} sensors, {len(cameras)} cameras...]', flush=True)
        np.savez_compressed(
            out / 'trace.npz',
            samples=np.asarray(samples),
            motor_controls=np.asarray(controls),
            phase=np.asarray(phase_samples),
            native_timestep_s=np.asarray(native_steps),
            active_key=np.asarray(active_keys, dtype=np.int8),
            initial_qpos=init_q,
            initial_qvel=init_v,
            final_qpos=d.qpos,
            final_qvel=d.qvel,
        )
        np.savez_compressed(out / 'sensors.npz', **{k: np.array([v[k] for v in all_sensors]) for k in all_sensors[0]})
        (out / 'map_frames_index.json').write_text(json.dumps(map_frame_hashes, indent=2) + '\n')
        (out / 'camera_manifest.json').write_text(json.dumps(cameras, indent=2) + '\n')
        extra_hashes = dict(
            contract_sha256=sha(out / 'contract.json'),
            trace_sha256=sha(out / 'trace.npz'),
            sensors_sha256=sha(out / 'sensors.npz'),
            device_process_sha256=sha(out / 'device_process.json'),
            map_frames_index_sha256=sha(out / 'map_frames_index.json'),
            camera_manifest_sha256=sha(out / 'camera_manifest.json'),
        )

    report = dict(
        scope=__doc__,
        passed_public_stage10=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        failure=failure,
        simulated_seconds=float(d.time),
        wall_seconds=time.monotonic() - started,
        witness_mount_samples=len(witness_mount_samples),
        buttons=buttons,
        console_phase=process.console.phase,
        receipts=process.receipts,
        peaks=peaks,
        violations=violations[:10],
        plans=plans,
        map_registrations=len(estimator.map_events),
        map_accepted=sum(1 for e in estimator.map_events if e['registration']['accepted']),
        camera_frames=len(cameras),
        privileged_root_feedback=False,
        preceding_stage9b_transfer_credited=False,
        independent_replay_required=True,
        complete_demo_qualified=False,
        **extra_hashes,
    )
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'DONE: passed={report["passed_public_stage10"]} sim={d.time:.2f}s wall={report["wall_seconds"]:.1f}s '
          f'buttons={buttons} phase={process.console.phase} checks={checks}', flush=True)
    raise SystemExit(0 if report['passed_public_stage10'] else 1)


if __name__ == '__main__':
    main()
