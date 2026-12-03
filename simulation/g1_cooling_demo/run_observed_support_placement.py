#!/usr/bin/env python3
"""Run formal constant-12.5us supported placement for independent replay verification.

Writes a clean Tier-1 evidence pack compatible with verify_observed_support_placement.py:
- Reads initial plant state directly from source_run/trace.npz (zero reset shortcuts).
- Declares and hashes the 2-pair staging glass-slide compliance alignment via
  staging_slide_contact_revision.bind() (preserving world_before_staging_compliance.xml).
- Records every 12.5 us motor command, every 1 ms sensor packet, and every 0.5 s RGB-D frame.
- Avoids copying 650 unrelated .py files into the output directory (AGENTS.md compliant).
"""
import argparse
import json
from pathlib import Path
import signal
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from observed_support_placement import ObservedSupportPlacement
from sample_contact_checks import CachedToolContactGuard
import staging_slide_contact_revision
from support_placement_metrics import SupportPlacementMetrics
from tool_cameras import HeadDepthCamera, ToolCameras


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('seed', type=Path, help='Existing placement pack providing verified inputs/proposal/public_start/guard')
    p.add_argument('output', type=Path)
    p.add_argument('--staging-fixture-compliance', action='store_true')
    p.add_argument('--workers', type=int, default=2)
    a = p.parse_args()
    seed = a.seed.resolve()
    out = a.output.resolve()

    seed_c = json.loads((seed / 'contract.json').read_text())
    source = Path(seed_c['source_run']).resolve()
    sc = json.loads((source / 'contract.json').read_text())
    sr = json.loads((source / 'review.json').read_text())
    assert sr['passed_runtime_diagnostic'] and sr['contract_sha256'] == sha(source / 'contract.json')
    assert sr['trace_sha256'] == sha(source / 'trace.npz') and sc['world_sha256'] == sha(source / 'world.xml')

    exported = json.loads((seed / 'inputs.json').read_text())
    proposal = json.loads((seed / 'proposal.json').read_text())
    recipe = exported['completed_flip_recipe']
    assert proposal['source_recipe_sha256'] == sha(source / 'recipe.json')

    cm = mujoco.MjModel.from_xml_path(seed_c['public_model'])
    own = mujoco.MjData(cm)
    with np.load(seed / 'public_start.npz') as z:
        own.qpos[:] = z['qpos']; own.qvel[:] = z['qvel']; initial_torque = z['torque'].copy()
    mujoco.mj_forward(cm, own)

    out.mkdir(parents=True, exist_ok=False)
    (out / 'world.xml').write_bytes((source / 'world.xml').read_bytes())
    staging_rev = staging_slide_contact_revision.bind(out) if a.staging_fixture_compliance else None

    m = mujoco.MjModel.from_xml_path(str(out / 'world.xml'))
    m.opt.timestep = sc['physics_timestep_s']
    assert m.opt.timestep == 0.0000125
    assert abs(float(m.body_mass[m.body('optical_witness_white').id]) - proposal['known_specimen_mass_kg']) < 1e-12

    d = mujoco.MjData(m)
    index = round(seed_c['source_controller_time_s'] / 0.001)
    with zipfile.ZipFile(source / 'trace.npz') as z:
        state = rows(z, 'samples', index, index + 1)[0]
    assert abs(state[0] - seed_c['source_controller_time_s'] - m.opt.timestep) < 1e-8
    q = state[1:1 + m.nq].copy(); v = state[1 + m.nq:].copy()
    d.qpos[:] = q; d.qvel[:] = v; mujoco.mj_forward(m, d)
    if a.workers > 0:
        mujoco.mju_threadpool(d, a.workers)

    actor = ObservedSupportPlacement(cm, own, initial_torque, exported, proposal)
    physical = seed_c['original_guard_contract']
    guard = CachedToolContactGuard(
        m, dict(physical, retained_specimen_contract={'guard_only': True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()),
    )
    actuation = LaboratoryActuation(m, cm, vacuum_contact=True)
    metrics = SupportPlacementMetrics(m, d, guard, actuation, recipe)
    names = [cm.joint(j).name for j in robot_joints(cm)]

    (out / 'inputs.json').write_bytes((seed / 'inputs.json').read_bytes())
    (out / 'proposal.json').write_bytes((seed / 'proposal.json').read_bytes())
    (out / 'recipe.json').write_bytes((source / 'recipe.json').read_bytes())
    (out / 'camera_frames').mkdir()
    np.savez_compressed(out / 'public_start.npz', qpos=own.qpos, qvel=own.qvel, torque=initial_torque)

    tracked_py = [
        'sample_contact_checks.py', 'sample_cycle_monitor.py', 'tool_contact_guard.py',
        'laboratory_actuation.py', 'tool_cameras.py', 'sensor_rendering.py',
        'observations.py', 'support_placement_metrics.py', 'support_placement_audit.py',
        'observed_support_placement.py', 'held_arm_approach.py', 'staging_slide_contact_revision.py',
    ]
    contract = dict(
        scope=__doc__,
        source_run=str(source),
        source_contract_sha256=sha(source / 'contract.json'),
        source_trace_sha256=sr['trace_sha256'],
        source_inputs_review_sha256=seed_c['source_inputs_review_sha256'],
        source_state_time_s=float(state[0]),
        source_controller_time_s=seed_c['source_controller_time_s'],
        source_state_after_controller_offset_s=m.opt.timestep,
        initial_qpos=q.tolist(),
        initial_qvel=v.tolist(),
        public_model=seed_c['public_model'],
        public_model_sha256=sha(seed_c['public_model']),
        inputs_sha256=sha(out / 'inputs.json'),
        proposal_sha256=sha(out / 'proposal.json'),
        recipe_sha256=sha(out / 'recipe.json'),
        public_start_sha256=sha(out / 'public_start.npz'),
        world_sha256=sha(out / 'world.xml'),
        staging_slide_contact_revision=staging_rev,
        physical_acceptance=sc['physical_acceptance'],
        original_guard_contract=physical,
        physics_timestep_s=float(m.opt.timestep),
        controller_period_s=0.001,
        worker_threads=a.workers,
        laboratory_actuation=actuation.describe(),
        maximum_duration_s=actor.duration,
        source_sha256={n: sha(Path(__file__).with_name(n)) for n in tracked_py},
        controller_isolated=False,
        native_object_state_input=False,
        plant_history_restored=False,
        initialization_only=True,
        preceding_continuity_credited=False,
        source_qualification_transferred=False,
        complete_demo_qualified=False,
    )
    (out / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')

    camera = HeadDepthCamera(m)
    sample_camera = ToolCameras(m, height=720, width=1280)
    samples = []; commands = []; sensors = []; frames = []; loads = []; phases = []
    step = 0; failure = None; next_camera = 0.5; next_progress = 0.0
    command = initial_torque.copy(); started = time.monotonic()
    last_stage = None
    stop = {'signal': None}
    handlers = {n: signal.signal(n, lambda n, f: stop.update(signal=n)) for n in [signal.SIGINT, signal.SIGTERM]}
    try:
        while not actor.finished:
            if stop['signal'] is not None:
                raise RuntimeError('Interrupted; partial trace retained, signal ' + str(stop['signal']))
            control = (step % 80 == 0)
            if control:
                packet = dict(
                    time_s=float(d.time), depth=None,
                    joint_position=np.array([d.sensor(n + '_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n + '_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),
                    imu_gyro=d.sensor('imu_angular_velocity').data.copy(),
                )
                images = None
                if d.time >= next_camera - 1e-8:
                    packet['depth'] = camera.read(d)
                    images = sample_camera.read(d)
                    name = f'{len(frames):05d}.npz'
                    np.savez_compressed(
                        out / 'camera_frames' / name,
                        head_depth=packet['depth'],
                        sample_head_rgb=images['head_rgb'],
                        sample_head_depth=images['head_depth'],
                    )
                    frames.append(dict(time_s=float(d.time), file=name, sha256=sha(out / 'camera_frames' / name)))
                    next_camera += 0.5
                sensors.append({key: value for key, value in packet.items() if key != 'depth'})
                command = actor.torque(packet)
                if images is not None:
                    actor.observe(float(d.time), images)
                metrics.placement.set_events(actor.events)
                phases.append(dict(time_s=float(d.time), phase=actor.stage))
                if actor.stage != last_stage:
                    last_stage = actor.stage
                    lat = metrics.placement.latest or {}
                    print(f'[sim={d.time:6.2f}s | wall={time.monotonic()-started:7.1f}s] STAGE -> {actor.stage} '
                          f'(sup={lat.get("total_intended_support_n",0):.4f}N pre={metrics.placement.preopen_supported_s:.3f}s '
                          f'fin={metrics.placement.final_supported_s:.3f}s)', flush=True)
            actuation.write_robot(d, command)
            actuation.idle_devices(d)
            commands.append(d.ctrl.copy())
            mujoco.mj_step(m, d)
            problem = metrics.update(d, command)
            if problem:
                raise RuntimeError(problem)
            if control:
                samples.append(np.r_[d.time, d.qpos, d.qvel])
                loads.append([d.time, metrics.maximum_drift, *metrics.contacts.loads.values(), *metrics.contacts.jaw_loads.values()])
            if d.time >= next_progress - 1e-8:
                lat = metrics.placement.latest or {}
                il = lat.get('intended_support_loads_n', {})
                print(f'  hb sim={d.time:6.2f}s wall={time.monotonic()-started:7.1f}s stage={actor.stage} '
                      f'a={il.get("staging_a_materials_glass_slide_contact",0):.4f} '
                      f'b={il.get("staging_b_materials_glass_slide_contact",0):.4f} '
                      f'pre={metrics.placement.preopen_supported_s:.3f}s fin={metrics.placement.final_supported_s:.3f}s '
                      f'tool={lat.get("remaining_tool_load_n",0):.3f}N pen={lat.get("maximum_sample_penetration_m",0)*1e6:.2f}um',
                      flush=True)
                next_progress += 1.0
            step += 1
    except (ValueError, RuntimeError) as error:
        failure = str(error)
        print(f'[FAILED at sim={d.time:.4f}s | wall={time.monotonic()-started:.1f}s] {failure}', flush=True)
    finally:
        actor.close(); camera.close(); sample_camera.close()
        for number, handler in handlers.items():
            signal.signal(number, handler)

    print(f'[SAVING TRACE {len(commands)} steps...]', flush=True)
    np.savez_compressed(
        out / 'trace.npz',
        samples=np.asarray(samples),
        motor_controls=np.asarray(commands),
        initial_qpos=q, initial_qvel=v, final_qpos=d.qpos, final_qvel=d.qvel,
        loads=np.asarray(loads),
    )
    np.savez_compressed(out / 'sensors.npz', **{key: np.array([pkt[key] for pkt in sensors]) for key in sensors[0]})
    np.savez_compressed(out / 'controller_history.npz', tracking=np.asarray(actor.tracking), grip=np.asarray(actor.grip_feedback.history))
    for name, value in [
        ('camera_frames/index.json', frames),
        ('events.json', actor.events),
        ('phases.json', phases),
        ('placement_observations.json', actor.observations),
        ('map_events.json', actor.map_events),
        ('support_load_events.json', actor.support_load.records),
    ]:
        (out / name).write_text(json.dumps(value, indent=2) + '\n')

    native = metrics.report(float(d.time))
    checks = dict(
        completed=failure is None and actor.finished,
        original_native_invariants=native['passed'],
        fresh_placed_back_observations=actor.placement_gate.complete,
    )
    report = dict(
        scope=__doc__,
        passed_runtime_diagnostic=all(checks.values()),
        checks=checks,
        failure=failure,
        simulated_seconds=float(d.time),
        wall_seconds=time.monotonic() - started,
        native=native,
        contract_sha256=sha(out / 'contract.json'),
        trace_sha256=sha(out / 'trace.npz'),
        sensors_sha256=sha(out / 'sensors.npz'),
        events_sha256=sha(out / 'events.json'),
        phases_sha256=sha(out / 'phases.json'),
        observations_sha256=sha(out / 'placement_observations.json'),
        controller_history_sha256=sha(out / 'controller_history.npz'),
        support_load_events_sha256=sha(out / 'support_load_events.json'),
        independent_replay_required=True,
        source_qualification_transferred=False,
        preceding_continuity_credited=False,
        complete_demo_qualified=False,
    )
    (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'DONE: passed={report["passed_runtime_diagnostic"]} checks={checks} sim={d.time:.3f}s wall={report["wall_seconds"]:.1f}s', flush=True)
    if not report['passed_runtime_diagnostic']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
