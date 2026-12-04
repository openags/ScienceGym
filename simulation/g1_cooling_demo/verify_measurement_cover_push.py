"""Independently replay a motor-only cover opening or closing diagnostic.

Every native step starts from the original episode state and recorded motor
commands. Saved intermediate poses are compared, never installed. This checks
the declared approximate hinge, not manufacturer dynamics or sensor isolation.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    run, out = args.run.resolve(), args.output.resolve()
    contract = json.loads((run/'contract.json').read_text())
    original = json.loads((run/'review.json').read_text())
    assert original['contract_sha256'] == sha(run/'contract.json')
    assert original['trace_sha256'] == sha(run/'trace.npz')
    assert contract['world_sha256'] == sha(run/'world.xml')
    for name, digest in contract['source_sha256'].items():
        assert sha(run/name) == digest
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    model = mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    data = mujoco.MjData(model)
    assert model.nu == 43 and model.neq == model.nmocap == 0
    assert model.opt.timestep == contract['physics_timestep_s']
    with np.load(run/'trace.npz') as trace:
        controls, samples = trace['motor_controls'], trace['samples']
        data.qpos[:], data.qvel[:] = trace['initial_qpos'], trace['initial_qvel']
    assert np.array_equal(data.qpos, contract['initial_qpos'])
    assert np.array_equal(data.qvel, contract['initial_qvel'])
    assert np.isfinite(controls).all() and np.isfinite(samples).all()
    assert controls.shape[1] == model.nu and samples.shape[1] == 1+model.nq+model.nv
    sample_steps = {round(float(row[0])/model.opt.timestep)-1: i for i, row in enumerate(samples)}
    assert len(sample_steps) == len(samples) and all(0 <= s < len(controls) for s in sample_steps)
    robot = {model.body('pelvis').id}
    for body in range(model.nbody):
        if int(model.body_parentid[body]) in robot:
            robot.add(body)
    robot_geom = np.isin(model.geom_bodyid, list(robot))
    geom_names = [model.geom(g).name for g in range(model.ngeom)]
    imported = json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {model.geom(p['geom']).id for p in imported['parts'] if p['source_part'] in
              {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}}
    intended_geoms = {model.geom(p['geom']).id for p in contract['intended_source_parts']}
    finger_bodies = {model.body(name).id for name in contract['lifting_finger_bodies']}
    limits = contract['thresholds']
    sequence=contract.get('motion')=='opening_bridge_closing'
    closing=contract.get('motion','opening')=='closing' or sequence
    if sequence:
        with np.load(run/'trace.npz') as trace:phases=trace['phases'].copy()
        assert phases.shape==(len(controls),)
    metadata = {}
    def classify(geoms):
        key = tuple(int(g) for g in geoms)
        if key not in metadata:
            names = tuple(geom_names[g] for g in key)
            bodies = tuple(int(model.geom_bodyid[g]) for g in key)
            sole = bool(floors.intersection(key)) and any('ankle_roll_link_collision' in n for n in names)
            intended = bool(intended_geoms.intersection(key)) and bool(finger_bodies.intersection(bodies))
            metadata[key] = (names, sole, intended)
        return metadata[key]
    mujoco.mj_forward(model, data)
    mujoco.mju_threadpool(data, 4)
    initial_root_z = float(data.qpos[2])
    qa = model.jnt_qposadr[model.actuator_trnid[:, 0]]
    ranges = model.jnt_range[model.actuator_trnid[:, 0]]
    peak = dict(other=0., intended=0., sole=0., load=0., tilt=0., drop=0., joint=0.,opening=0.)
    phase_angles={}
    violations, tail, loads = [], [], []
    q_error = v_error = 0.
    compared = 0
    force = np.zeros(6)
    started = time.monotonic()
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out/Path(__file__).name)
    for step, command in enumerate(controls):
        data.ctrl[:] = command
        mujoco.mj_step(model, data)
        if step in sample_steps:
            expected = samples[sample_steps[step]]
            q_error = max(q_error, float(np.max(abs(data.qpos-expected[1:1+model.nq]))))
            v_error = max(v_error, float(np.max(abs(data.qvel-expected[1+model.nq:]))))
            compared += 1
        load_n, touching = 0., False
        for ci in np.flatnonzero(np.any(robot_geom[data.contact.geom], axis=1)):
            contact = data.contact[int(ci)]
            names, sole, intended = classify(contact.geom)
            kind = 'sole' if sole else 'intended' if intended else 'other'
            peak[kind] = max(peak[kind], -float(contact.dist))
            bound = limits['sole_penetration_m' if sole else 'intended_finger_penetration_m'
                           if intended else 'unintended_penetration_m']
            if contact.dist < -bound and len(violations) < 10:
                violations.append(dict(time_s=float(data.time), parts=names,
                                       depth_m=-float(contact.dist), bound_m=bound))
            mujoco.mj_contactForce(model, data, int(ci), force)
            if intended:
                load_n += max(0., float(force[0]))
            touching |= not sole and force[0] > .01
        peak['load'] = max(peak['load'], load_n)
        peak['tilt'] = max(peak['tilt'], float(np.arccos(np.clip(data.body('pelvis').xmat[8], -1, 1))))
        peak['drop'] = max(peak['drop'], initial_root_z-float(data.qpos[2]))
        values = data.qpos[qa]
        peak['joint'] = max(peak['joint'], float(np.max(np.maximum(ranges[:, 0]-values, values-ranges[:, 1]))))
        angle = float(data.joint('nicolet_cover_hinge').qpos[0])
        peak['opening']=max(peak['opening'],-angle)
        if sequence and (step==len(controls)-1 or phases[step]!=phases[step+1]):
            phase_angles[int(phases[step])]=angle
        if data.time >= contract['planned_duration_s']-1.:
            tail.append((angle, not touching))
        if step % 20 == 0:
            loads.append([float(data.time), angle, load_n])
    checks = dict(source_probe_passed=original['passed_development_diagnostic'],
        complete_duration=data.time >= contract['planned_duration_s']-1e-8,
        all_saved_states_compared=compared == len(samples), exact_positions=q_error < 1e-9,
        exact_velocities=v_error < 1e-8, contact_bounds=not violations,
        motor_limits=np.all(controls >= model.actuator_ctrlrange[:, 0]-1e-12) and
                     np.all(controls <= model.actuator_ctrlrange[:, 1]+1e-12),
        joint_limits=peak['joint'] <= limits['maximum_joint_excess_rad'],
        finger_loads=peak['load'] <= limits['maximum_finger_load_n'],
        body_stable=peak['tilt'] <= limits['maximum_body_tilt_rad'] and peak['drop'] <= limits['maximum_root_drop_m'],
        cover_open=angle <= -limits['minimum_open_angle_rad'],
        retained_after_hand_release=bool(tail) and all(a <= -limits['minimum_final_open_angle_rad'] and clear for a, clear in tail),
        no_external_forces=not(np.any(data.xfrc_applied) or np.any(data.qfrc_applied)),
        no_warnings=not np.any(data.warning.number), finite=np.isfinite(data.qpos).all() and np.isfinite(data.qvel).all())
    if closing:
        del checks['cover_open'];del checks['retained_after_hand_release']
        checks['cover_closed']=abs(angle)<=limits['maximum_final_closed_angle_rad']
        checks['closed_after_hand_release']=bool(tail) and all(
            abs(a)<=limits['maximum_final_closed_angle_rad'] and clear for a,clear in tail)
    if sequence:
        expected_phases=np.where(np.arange(len(controls))*model.opt.timestep<contract['prefix_duration_s'],0,
            np.where(np.arange(len(controls))*model.opt.timestep<contract['prefix_duration_s']+contract['bridge_duration_s'],1,2))
        checks['phase_schedule']=np.array_equal(phases,expected_phases)
        checks['opened_before_handoff']=phase_angles.get(0,0.)<=-limits['minimum_open_angle_rad']
        checks['retained_through_handoff']=phase_angles.get(1,0.)<=-limits['minimum_final_open_angle_rad']
    np.savez_compressed(out/'loads.npz', samples=np.array(loads))
    result = dict(scope=__doc__, motion=contract.get('motion','opening'),
        passed_independent_cover_probe=bool(all(checks.values())),
        passed_independent_opening_probe=bool(all(checks.values())) and not closing,
        passed_independent_closing_probe=bool(all(checks.values())) and closing and not sequence,
        passed_independent_open_close_probe=bool(all(checks.values())) and sequence,
        phase_terminal_cover_angles_rad=phase_angles,
        checks={k: bool(v) for k, v in checks.items()}, peaks=peak, violations=violations,
        simulated_seconds=float(data.time), wall_seconds=time.monotonic()-started,
        steps_replayed=len(controls), samples_compared=compared, final_cover_angle_rad=angle,
        maximum_q_error=q_error, maximum_v_error=v_error,
        source_review_sha256=sha(run/'review.json'), source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=sha(run/'trace.npz'), source_world_sha256=sha(run/'world.xml'),
        verifier_sha256=sha(out/Path(__file__).name), loads_sha256=sha(out/'loads.npz'),
        qualified_sensor_isolated_manipulation=False, qualified_open_close_skill=False,
        qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)
    raise SystemExit(0 if result['passed_independent_cover_probe'] else 1)


if __name__ == '__main__':
    main()
