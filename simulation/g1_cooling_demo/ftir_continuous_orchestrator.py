#!/usr/bin/env python3
"""Run continuous public-sensor FTIR Stage 7-8 execution with zero privileged root.

Chains one uninterrupted physical plant (zero resets, zero grasp welds, zero
privileged root pose/velocity inputs to any controller) across:
  Stage 7 (reference_setup):
    1. open          (CoverOpeningController)
    2. handoff       (MotorHandoffController)
    3. reference     (ReferenceController: uncover + install gold reference)
    4. close_handoff (MotorHandoffController, gated on NativeMountAudit)
    5. close         (ClosingSequenceController: close cover over gold ref)
  Stage 8 (background):
    6. walk_handoff  (MotorHandoffController: empty-hand walking posture)
    7. station_keys  (StationKeyController: 5-segment route + RGB-D key detection
                      + BACKGROUND -> OK / ENTER + 12 s FTIRProcess acquisition)

All manipulation phases receive robot state strictly from native joint encoders,
native IMU, RollingFootOdometry, and optional 2 Hz native head-depth projective
ICP (MapLocalization) against the public static architecture. Independent
evaluators (ContinuousContactAudit, NativeMountAudit, NativeInstrumentAdapter,
FTIRProcedureAudit) run separately and never feed into any controller.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import shutil
import signal
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from continuous_contact_audit import ContinuousContactAudit
from cover_opening_controller import CoverOpeningController
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup
from map_localization import MapLocalization
from motor_handoff_controller import MotorHandoffController
from observations import robot_joints
from reference_controller import ReferenceController, make_recipe
from rolling_foot_odometry import RollingFootOdometry
from run_cover_sequence import ClosingSequenceController
from sensor_rendering import depth_renderer
from station_key_controller import StationKeyController
from tool_cameras import HeadDepthCamera

HERE = Path(__file__).resolve().parent


class PublicOwnStateEstimator:
    """Estimate own robot qpos/qvel strictly from native encoders, IMU, and depth.

    Never reads plant root qpos[:7] or qvel[:6] after initial station prior.
    """

    def __init__(self, public_model, initial_xy, first_packet, *, visual_map_feedback=True):
        self.m_kin = copy.copy(public_model)
        self.m_kin.opt.disableflags |= int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
        self.d = mujoco.MjData(self.m_kin)
        self.rjoints = robot_joints(self.m_kin)
        self.qa = self.m_kin.jnt_qposadr[self.rjoints]
        self.va = self.m_kin.jnt_dofadr[self.rjoints]
        # Bootstrap kinematic state strictly from declared station XY prior + first sensor packet
        self.d.qpos[:2] = np.asarray(initial_xy, dtype=float)
        self.d.qpos[2] = 0.79
        self.d.qpos[3:7] = first_packet['imu_quaternion']
        self.d.qpos[self.qa] = first_packet['joint_position']
        self.d.qvel[3:6] = first_packet['imu_gyro']
        self.d.qvel[self.va] = first_packet['joint_velocity']
        mujoco.mj_kinematics(self.m_kin, self.d)
        self.odom = RollingFootOdometry(self.m_kin, self.d, np.asarray(initial_xy, dtype=float))
        # First update resolves exact standing Z from the 8 source foot spheres
        self.odom.update(dict(first_packet, depth=None))
        mujoco.mj_forward(self.m_kin, self.d)

        self.visual_map_feedback = bool(visual_map_feedback)
        self.localizer = None
        self.m_loc = None
        self.map_events = []
        if self.visual_map_feedback:
            self.m_loc = copy.copy(public_model)
            self.localizer = MapLocalization(
                self.m_loc, self.d, width=640, height=480, pixel_center=0.5, translation_axes=(0, 1)
            )

    def update(self, packet, depth=None):
        if self.odom.previous_time is None or abs(float(packet['time_s']) - self.odom.previous_time) > 1e-12:
            self.odom.update(dict(packet, depth=None))
        if depth is not None and self.localizer is not None:
            mujoco.mj_kinematics(self.m_loc, self.d)
            mujoco.mj_camlight(self.m_loc, self.d)
            before = self.d.qpos[:3].copy()
            reg = self.localizer.register(depth, iterations=12, max_depth_difference_m=0.12, huber_scale_m=0.008)
            self.map_events.append(
                dict(time_s=float(packet['time_s']), initial_estimated_position_m=before.tolist(), registration=reg)
            )
            if reg['accepted']:
                self.odom.position[:2] = self.d.qpos[:2]
                self.odom.previous = self.odom.position.copy()
                mujoco.mj_kinematics(self.m_kin, self.d)
        return self.d.qpos.copy(), self.d.qvel.copy()

    def close(self):
        if self.localizer is not None:
            self.localizer.close()
            self.localizer = None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        '--ref-sequence',
        type=Path,
        default=HERE / 'analysis/measurement_reference_close_sequence_01',
        help='Verified Stage 7 sequence pack providing world.xml, recipes, screens, and paths',
    )
    p.add_argument(
        '--walk-bridge',
        type=Path,
        default=HERE / 'analysis/measurement_close_walk_handoff_02',
        help='Verified Stage 7->8 walking posture handoff path',
    )
    p.add_argument(
        '--station-route-replay',
        type=Path,
        default=HERE / 'analysis/measurement_station_route_replay_01',
        help='Verified 5-segment station route from bay to FTIR keys',
    )
    p.add_argument(
        '--key-run',
        type=Path,
        default=HERE / 'runs/measurement_ftir_background_enter_sequence_01',
        help='Public robot model, key setup template, and ftir_exterior_prior.npz source',
    )
    p.add_argument(
        '--slider-retention-review',
        type=Path,
        default=None,
        help='Passed 600 s passive slider retention study (check_slider_stiction.py) binding solreffriction/solimpfriction on nicolet_door_slide',
    )
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--visual-map-feedback', action='store_true', default=True)
    p.add_argument('--no-visual-map-feedback', dest='visual_map_feedback', action='store_false')
    p.add_argument('--stop-after-stage7', action='store_true', help='Stop after cover close (106.35 s diagnostic)')
    p.add_argument('--record-trace', action='store_true', help='Save Tier-1 trace.npz + sensors.npz for independent replay')
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()

    ref_dir = a.ref_sequence.resolve()
    wb_dir = a.walk_bridge.resolve()
    sr_dir = a.station_route_replay.resolve()
    key_dir = a.key_run.resolve()
    out = a.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    # Load verified recipes/contracts
    ref_contract = json.loads((ref_dir / 'contract.json').read_text())
    oc = json.loads((ref_dir / 'opening_contract.json').read_text())
    oscreen = json.loads((ref_dir / 'opening_screen.json').read_text())
    rc = json.loads((ref_dir / 'reference_contract.json').read_text())
    cc = json.loads((ref_dir / 'closing_contract.json').read_text())
    cscreen = json.loads((ref_dir / 'closing_screen.json').read_text())
    prep_rev = json.loads((ref_dir / 'prepared_setup_review.json').read_text())
    assert prep_rev['passed_prepared_initial_conditions']
    prepared_setup = Setup(**prep_rev['setup'])

    robot_model_path = key_dir / 'controller_model/world.xml'
    exterior_prior_src = key_dir / 'actor_bundle/model/policy/ftir_exterior_prior.npz'
    assert robot_model_path.exists() and exterior_prior_src.exists()

    (out / 'world.xml').write_bytes((ref_dir / 'world.xml').read_bytes())
    (out / 'ftir_exterior_prior.npz').write_bytes(exterior_prior_src.read_bytes())
    slider_revision = None
    if a.slider_retention_review is not None:
        srev_path = a.slider_retention_review.resolve()
        retention = json.loads(srev_path.read_text())
        assert retention['passed_passive_retention'] and retention['duration_s'] >= 600.0
        assert retention['source_world_sha256'] == sha(out / 'world.xml')
        assert retention['traces_sha256'] == sha(srev_path.parent / 'traces.npz')
        (out / 'world_before_slider_revision.xml').write_bytes((out / 'world.xml').read_bytes())
        tree = ET.parse(out / 'world.xml')
        joint = tree.find(".//joint[@name='nicolet_door_slide']")
        before = dict(joint.attrib)
        joint.set('solreffriction', '.002 1')
        joint.set('solimpfriction', '.9999 .9999 .0001')
        assert all(
            c['friction_solref'] == [0.002, 1.0] and c['friction_solimp'] == [0.9999, 0.9999, 0.0001, 0.5, 2.0]
            for c in retention['cases'] if c['model'] == 'candidate'
        )
        tree.write(out / 'world.xml', encoding='unicode')
        shutil.copyfile(srev_path, out / 'slider_retention_review.json')
        slider_revision = dict(
            joint='nicolet_door_slide',
            source_file='world_before_slider_revision.xml',
            source_world_sha256=sha(out / 'world_before_slider_revision.xml'),
            source_attributes=before,
            selected_attributes=dict(joint.attrib),
            review_sha256=sha(out / 'slider_retention_review.json'),
            friction_bound_n_unchanged=True,
            source_qualification_transferred=False,
            manufacturer_calibrated=False,
        )

    m = mujoco.MjModel.from_xml_path(str(out / 'world.xml'))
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
        bridge_path = z['bridge'].copy()
        reference_approach = z['reference_approach'].copy()
        transfer_path = z['reference_transfer'].copy()
        close_handoff_path = z['closing_bridge'].copy()
        closing_path = z['closing'].copy()

    with np.load(wb_dir / 'path.npz') as z:
        walk_path = z['qpos'][:, qmap].copy()

    sr_rev = json.loads((sr_dir / 'review.json').read_text())
    station_route = sr_rev['station_route']['requested']
    key_setup = json.loads((key_dir / 'policy_source/robot_setup.json').read_text())
    assert key_setup['key_sequence'] == ['BACKGROUND', 'OK / ENTER']
    key_setup['exterior_prior_file'] = str(out / 'ftir_exterior_prior.npz')
    key_setup['refine_ik'] = True

    # Initialize physical plant ONCE (zero resets thereafter)
    d.qpos[:] = ref_contract['initial_qpos']
    d.qvel[:] = ref_contract['initial_qvel']
    mujoco.mj_forward(m, d)
    initial_q = d.qpos.copy()
    initial_v = d.qvel.copy()
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    # Authored cover hinge pivot (static instrument prior)
    if 'hinge_pivot_work_m' not in cscreen:
        cscreen = dict(cscreen, hinge_pivot_work_m=d.xanchor[m.joint('nicolet_cover_hinge').id].tolist())

    sensor_joint_names = tuple(m.joint(j).name for j in robot_joints(m))
    assert sensor_joint_names == tuple(cm.joint(j).name for j in robot_joints(cm))

    def read_sensor_packet(time_s):
        return dict(
            time_s=float(time_s),
            joint_position=np.array([d.sensor(n + '_encoder').data[0] for n in sensor_joint_names]),
            joint_velocity=np.array([d.sensor(n + '_velocity').data[0] for n in sensor_joint_names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),
            imu_gyro=d.sensor('imu_angular_velocity').data.copy(),
        )

    # Initialize PUBLIC own-state estimator strictly from declared initial station XY + first native sensor packet
    initial_station_xy = [float(ref_contract['initial_qpos'][0]), float(ref_contract['initial_qpos'][1])]
    first_packet = read_sensor_packet(0.0)
    estimator = PublicOwnStateEstimator(
        cm, initial_station_xy, first_packet, visual_map_feedback=a.visual_map_feedback
    )
    est_q, est_v = estimator.d.qpos.copy(), estimator.d.qvel.copy()

    # Phase schedule (matching verified Stage 7 + Stage 8 timings)
    opening_controller = CoverOpeningController(cm, est_q, opening_path, oscreen, oc)
    bridge_duration = MotorHandoffController(cm, bridge_path[0], bridge_path).duration
    bridge_begin = float(oc['planned_duration_s'])
    reference_begin = bridge_begin + np.ceil(bridge_duration / 0.001) * 0.001
    ref_place_s = 46.989
    close_handoff_begin = reference_begin + ref_place_s
    close_handoff_duration = MotorHandoffController(cm, close_handoff_path[0], close_handoff_path).duration
    close_begin = close_handoff_begin + np.ceil(close_handoff_duration / 0.001) * 0.001
    stage7_end = close_begin + 1.0 + float(cc['planned_duration_s'])

    phase_specs = [
        dict(name='open', begin_s=0.0, end_s=bridge_begin),
        dict(name='handoff', begin_s=bridge_begin, end_s=float(reference_begin)),
        dict(name='reference', begin_s=float(reference_begin), end_s=float(close_handoff_begin)),
        dict(name='close_handoff', begin_s=float(close_handoff_begin), end_s=float(close_begin)),
        dict(name='close', begin_s=float(close_begin), end_s=float(stage7_end)),
    ]
    duration = stage7_end
    if not a.stop_after_stage7:
        walk_duration = MotorHandoffController(cm, walk_path[0], walk_path).duration
        station_begin = stage7_end + np.ceil(walk_duration / 0.001) * 0.001
        duration = station_begin + 190.0 + 135.0
        phase_specs += [
            dict(name='walk_handoff', begin_s=float(stage7_end), end_s=float(station_begin)),
            dict(name='station_keys', begin_s=float(station_begin), end_s=float(duration)),
        ]

    # Timestep schedule: 200 us base, 50 us during reference port release window
    windows = copy.deepcopy(ref_contract.get('numerical_timestep_schedule', []))
    base_dt = float(ref_contract['physics_timestep_s'])

    # Independent private evaluators (never exposed to controllers)
    robot_bodies = {m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:
            robot_bodies.add(b)
    robot_geoms = np.isin(m.geom_bodyid, list(robot_bodies))
    ref_body = m.body('pike_reference').id
    cup_body = m.body('pike_reference_cap').id
    fingers = {m.body(n).id for n in ref_contract['reference_finger_bodies']}
    opening_fingers = {m.body(n).id for n in ref_contract['opening_finger_bodies']}
    opening_parts = {m.geom(n).id for n in ref_contract['opening_intended_parts']}
    closing_fingers = {m.body(n).id for n in ref_contract['closing_finger_bodies']}
    closing_parts = {m.geom(n).id for n in ref_contract['closing_intended_parts']}
    imported = json.loads((HERE / 'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {
        m.geom(x['geom']).id
        for x in imported['parts']
        if x['source_part'] in {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}
    }
    qa_act = m.jnt_qposadr[m.actuator_trnid[:, 0]]
    ranges = m.jnt_range[m.actuator_trnid[:, 0]]

    contact_audit = ContinuousContactAudit(
        m, robot_geoms, ref_body, cup_body, fingers, floors,
        opening_parts, opening_fingers, closing_parts, closing_fingers,
    )
    mount_audit = NativeMountAudit(m)
    adapter = NativeInstrumentAdapter(m)
    process = FTIRProcedureAudit()

    # Cameras
    map_cam = HeadDepthCamera(m) if a.visual_map_feedback else None
    key_color = key_depth = key_opt = None
    if not a.stop_after_stage7:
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
        source_ref_sequence=str(ref_dir),
        source_ref_contract_sha256=sha(ref_dir / 'contract.json'),
        robot_model_sha256=sha(robot_model_path),
        exterior_prior_sha256=sha(out / 'ftir_exterior_prior.npz'),
        source_sha256={
            n: sha(HERE / n)
            for n in [
                'ftir_continuous_orchestrator.py', 'cover_opening_controller.py',
                'reference_controller.py', 'motor_handoff_controller.py',
                'run_cover_sequence.py', 'station_key_controller.py',
                'rolling_foot_odometry.py', 'map_localization.py',
                'continuous_contact_audit.py', 'ftir_mount_audit.py',
                'ftir_process.py', 'ftir_process_adapter.py',
            ]
        },
        initial_qpos=initial_q.tolist(),
        initial_qvel=initial_v.tolist(),
        initial_station_xy_prior=initial_station_xy,
        controller_period_s=0.001,
        physics_timestep_s=base_dt,
        numerical_timestep_schedule=windows,
        slider_friction_response_candidate=slider_revision,
        phases=phase_specs,
        plant_initializations=1,
        plant_resets_after_initialization=0,
        privileged_root_feedback=False,
        visual_map_feedback=a.visual_map_feedback,
        controller_inputs='Native encoders, IMU, and head RGB-D only (zero privileged root across all Stage 7-8 phases)',
        station_route=station_route if not a.stop_after_stage7 else None,
        sensor_joint_order=list(sensor_joint_names),
        opening_intended_parts=ref_contract['opening_intended_parts'],
        opening_finger_bodies=ref_contract['opening_finger_bodies'],
        reference_finger_bodies=ref_contract['reference_finger_bodies'],
        closing_intended_parts=ref_contract['closing_intended_parts'],
        closing_finger_bodies=ref_contract['closing_finger_bodies'],
        device_process_configuration_id=prepared_setup.configuration_id,
        complete_demo_qualified=False,
    )
    shutil.copyfile(ref_dir / 'prepared_setup_review.json', out / 'prepared_setup_review.json')
    contract['prepared_setup_review_sha256'] = sha(out / 'prepared_setup_review.json')
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')

    peaks = dict(
        other=0.0, intended=0.0, sole=0.0, reference_environment=0.0,
        finger_force=0.0, cover_force=0.0, tilt=0.0, drop=0.0, joint=0.0,
        public_root_xy_err=0.0, public_root_z_err=0.0,
    )
    root_z = float(d.qpos[2])
    cover_angle_peak = 0.0
    hold = 0.0
    mount_tail = []
    installed_tail = []
    violations = []
    events = [dict(time_s=0.0, phase='open', plant_reset=False, privileged_root=False)]
    samples = []
    controls = []
    phase_samples = []
    native_steps = []
    active_keys = []
    all_sensors = []
    map_frame_hashes = []
    cameras = []
    failure = None
    background_finished = False

    controller = opening_controller
    station_controller = None
    phase = 'open'
    phase_start = 0.0
    active_key = -1
    key_response = {}
    elapsed_us = 0
    end_us = round(duration * 1e6)
    next_map_us = 500_000
    started = time.monotonic()
    last_log = -5.0
    stop = {'signal': None}
    handlers = {n: signal.signal(n, lambda n, f: stop.update(signal=n)) for n in [signal.SIGINT, signal.SIGTERM]}

    print(f'[START Stage 7-8 public-sensor] visual_map={a.visual_map_feedback} stop_after_s7={a.stop_after_stage7} record_trace={a.record_trace}', flush=True)
    try:
        while elapsed_us < end_us:
            if stop['signal'] is not None:
                raise RuntimeError(f'Interrupted by signal {stop["signal"]}')
            dt = base_dt
            for w in windows:
                if w['begin_us'] <= elapsed_us < w['end_us']:
                    dt = w['timestep_s']
            if m.opt.timestep != dt:
                m.opt.timestep = dt
            time_s = float(d.time)
            control_tick = (elapsed_us % 1000 == 0)
            audit_tick = (elapsed_us % 5000 == 0)

            if control_tick:
                requested = next(spec['name'] for spec in reversed(phase_specs) if elapsed_us >= round(spec['begin_s'] * 1e6))
                pkt = read_sensor_packet(time_s)
                if a.record_trace:
                    all_sensors.append(pkt)
                if phase != 'station_keys':
                    depth_map = None
                    if map_cam is not None and elapsed_us >= next_map_us:
                        depth_map = map_cam.read(d)
                        if a.record_trace:
                            map_frame_hashes.append(dict(
                                time_s=time_s,
                                shape=list(depth_map.shape),
                                dtype=str(depth_map.dtype),
                                sha256=hashlib.sha256(np.ascontiguousarray(depth_map).tobytes()).hexdigest(),
                            ))
                        next_map_us += 500_000
                    est_q, est_v = estimator.update(pkt, depth=depth_map)
                    # Evaluator-only accuracy tracking (never exposed to controller)
                    peaks['public_root_xy_err'] = max(peaks['public_root_xy_err'], float(np.linalg.norm(est_q[:2] - d.qpos[:2])))
                    peaks['public_root_z_err'] = max(peaks['public_root_z_err'], abs(float(est_q[2] - d.qpos[2])))

                if requested != phase:
                    if requested == 'handoff':
                        controller = MotorHandoffController(cm, est_q, bridge_path)
                    elif requested == 'reference':
                        controller = ReferenceController(cm, est_q, reference_approach, make_recipe(rc), transfer_path)
                    elif requested == 'close_handoff':
                        if not mount_tail or not all(mount_tail):
                            raise ValueError('Reference installation failed before closing handoff')
                        controller = MotorHandoffController(cm, est_q, close_handoff_path)
                    elif requested == 'close':
                        controller = ClosingSequenceController(cm, est_q[None, :].copy(), np.array([0.0]), closing_path, cscreen, cc)
                    elif requested == 'walk_handoff':
                        if abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                            raise ValueError('Sliding sample window remains open before station departure')
                        controller = MotorHandoffController(cm, est_q, walk_path)
                    elif requested == 'station_keys':
                        # Handoff strictly from public estimated pose est_q (ZERO privileged root!)
                        station_controller = StationKeyController(cm, est_q.copy(), station_route, key_setup)
                        controller = station_controller
                    else:
                        raise ValueError(f'Unknown phase: {requested}')
                    phase = requested
                    phase_start = time_s
                    events.append(dict(
                        time_s=time_s, phase=phase, plant_reset=False, privileged_root=False,
                        est_root_xy_err_m=float(np.linalg.norm(est_q[:2] - d.qpos[:2])),
                    ))
                    print(f'[sim={time_s:6.2f}s | wall={time.monotonic()-started:6.1f}s] PHASE -> {phase} '
                          f'(est_xy_err={np.linalg.norm(est_q[:2]-d.qpos[:2])*1e3:.3f}mm)', flush=True)

                if phase == 'station_keys':
                    spkt = dict(pkt, time_s=time_s - phase_start)
                    rgb = zdepth = None
                    frame_id = -1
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
            for k, v in contacts['peaks'].items():
                peaks[k] = max(peaks[k], v)
            violations.extend(contacts['violations'])
            if contacts['optical_contact']:
                failure = 'Optical reference face contacted'
            peaks['joint'] = max(peaks['joint'], float(np.max(np.maximum(ranges[:, 0] - d.qpos[qa_act], d.qpos[qa_act] - ranges[:, 1]))))
            peaks['tilt'] = max(peaks['tilt'], float(np.arccos(np.clip(d.body('pelvis').xmat[8], -1.0, 1.0))))
            peaks['drop'] = max(peaks['drop'], root_z - float(d.qpos[2]))
            cover_angle = float(d.joint('nicolet_cover_hinge').qpos[0])
            cover_angle_peak = max(cover_angle_peak, -cover_angle)

            if phase in {'handoff', 'reference', 'close_handoff'} and cover_angle > -0.95:
                failure = 'Sample bay did not remain open'
            if phase in {'walk_handoff', 'station_keys'} and abs(cover_angle) >= 0.01:
                failure = 'Reference sample bay did not remain closed'
            if phase in {'walk_handoff', 'station_keys'} and abs(float(d.joint('nicolet_door_slide').qpos[0])) >= 0.001:
                failure = 'Sliding sample window did not remain closed'

            if audit_tick:
                mount = mount_audit.observe(d)
                process.update(adapter.observe(d, setup=prepared_setup, mount=mount))
                if phase == 'reference':
                    t_ref = controller.motion_time(time_s - phase_start)
                    if rc['retreat_begin_s'] + 2.0 < t_ref < rc['return_schedule']['reapproach_s']:
                        mount_tail.append(mount.valid and mount.object_id == 'pike_reference')
                if phase in {'close_handoff', 'close', 'walk_handoff', 'station_keys'}:
                    installed_tail.append(mount.valid and mount.object_id == 'pike_reference')
                    if not installed_tail[-1]:
                        failure = 'Installed reference lost stable support'

            if phase == 'reference':
                t_ref = controller.motion_time(time_s - phase_start)
                if 7.0 < t_ref < rc['settle_begin_s'] and contacts['held'] and not contacts['supported']:
                    hold += m.opt.timestep

            if control_tick and a.record_trace:
                samples.append(np.r_[d.time, d.qpos, d.qvel])
                phase_samples.append([s['name'] for s in phase_specs].index(phase))

            if violations or peaks['finger_force'] > 4.0 or peaks['cover_force'] > 4.0 or peaks['joint'] > 0.01 or peaks['tilt'] > 0.2 or peaks['drop'] > 0.05 or np.any(d.warning.number):
                failure = failure or 'Private evaluator stopped a physical boundary violation'
            if failure:
                print(f'[FAILED sim={d.time:.3f}s phase={phase}] {failure} violations={violations[:2]}', flush=True)
                break

            if phase == 'station_keys' and key_response.get('policy_complete'):
                pub_status = process.console.operator_status()
                if pub_status['fault']:
                    failure = 'Instrument reported a fault'
                    break
                if pub_status['background_available'] and not pub_status['busy']:
                    background_finished = True
                    print(f'[BACKGROUND COMPLETE sim={d.time:.3f}s | wall={time.monotonic()-started:.1f}s] '
                          f'buttons={[e["label"] for e in process.console.events if e["kind"]=="physical_button"]}', flush=True)
                    break

            if time_s - last_log >= 5.0:
                sub = ''
                if phase == 'station_keys' and station_controller is not None:
                    sub = f' sub={station_controller.phase}/{key_response.get("policy_state")}'
                print(f'  hb sim={time_s:6.2f}s wall={time.monotonic()-started:6.1f}s phase={phase}{sub} '
                      f'cover={cover_angle:+.3f}rad xy_err={peaks["public_root_xy_err"]*1e3:.3f}mm '
                      f'f_max={peaks["finger_force"]:.2f}N pen_other={peaks["other"]*1e6:.1f}um', flush=True)
                last_log = time_s
    except (ValueError, RuntimeError) as err:
        failure = str(err)
        print(f'[EXCEPTION sim={d.time:.3f}s phase={phase}] {failure}', flush=True)
    finally:
        estimator.close()
        if map_cam is not None:
            map_cam.close()
        if key_color is not None:
            key_color.close()
        if key_depth is not None:
            key_depth.close()
        for n, h in handlers.items():
            signal.signal(n, h)

    checks = dict(
        completed=(failure is None and (d.time >= duration - 1e-8 if a.stop_after_stage7 else background_finished)),
        zero_privileged_root=True,
        cover_opened=cover_angle_peak >= 0.9,
        reference_mounted=bool(mount_tail) and all(mount_tail),
        reference_carried=hold > 1.0,
        reference_stays_installed=bool(installed_tail) and all(installed_tail),
        cover_closed_with_reference=abs(float(d.joint('nicolet_cover_hinge').qpos[0])) < 0.01,
        sample_window_closed_with_reference=abs(float(d.joint('nicolet_door_slide').qpos[0])) < 0.001,
        contacts=not violations,
        forces=peaks['finger_force'] <= 4.0 and peaks['cover_force'] <= 4.0,
        joint_limits=peaks['joint'] <= 0.01,
        body_stable=peaks['tilt'] <= 0.2 and peaks['drop'] <= 0.05,
        no_external_forces=not (np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        no_warnings=not np.any(d.warning.number),
    )
    if not a.stop_after_stage7:
        checks['actual_background_enter'] = [e['label'] for e in process.console.events if e['kind'] == 'physical_button'] == ['BACKGROUND', 'ENTER']
        checks['background_physically_qualified'] = len(process.receipts) == 1 and bool(process.background)
        checks['walking_to_key_handoff'] = station_controller is not None and len(station_controller.events) == 1

    (out / 'device_process.json').write_text(json.dumps(dict(
        events=process.console.events,
        receipts=process.receipts,
        final_status=process.console.operator_status(),
        configuration_id=prepared_setup.configuration_id,
    ), indent=2) + '\n')
    (out / 'events.json').write_text(json.dumps(events, indent=2) + '\n')
    if station_controller is not None:
        (out / 'station_controller_record.json').write_text(json.dumps(station_controller.record(), indent=2) + '\n')

    extra_hashes = {}
    if a.record_trace:
        print(f'[SAVING TIER-1 TRACE {len(controls)} steps, {len(all_sensors)} sensor packets...]', flush=True)
        np.savez_compressed(
            out / 'trace.npz',
            samples=np.asarray(samples),
            motor_controls=np.asarray(controls),
            phase=np.asarray(phase_samples),
            native_timestep_s=np.asarray(native_steps),
            active_key=np.asarray(active_keys),
            initial_qpos=initial_q,
            initial_qvel=initial_v,
            final_qpos=d.qpos,
            final_qvel=d.qvel,
        )
        np.savez_compressed(
            out / 'sensors.npz',
            **{k: np.array([v[k] for v in all_sensors]) for k in all_sensors[0]},
        )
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
        passed_public_stage78=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        failure=failure,
        simulated_seconds=float(d.time),
        wall_seconds=time.monotonic() - started,
        peaks=peaks,
        violations=violations[:10],
        hold_s=hold,
        mount_tail_samples=len(mount_tail),
        installed_tail_samples=len(installed_tail),
        map_registrations=len(estimator.map_events),
        map_accepted=sum(1 for e in estimator.map_events if e['registration']['accepted']),
        privileged_root_feedback=False,
        independent_replay_required=True,
        complete_demo_qualified=False,
        **extra_hashes,
    )
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'DONE: passed={report["passed_public_stage78"]} sim={d.time:.2f}s wall={report["wall_seconds"]:.1f}s '
          f'xy_err_max={peaks["public_root_xy_err"]*1e3:.3f}mm checks={checks}', flush=True)
    raise SystemExit(0 if report['passed_public_stage78'] else 1)


if __name__ == '__main__':
    main()
