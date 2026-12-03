"""Check the instrument contact boundary against recorded robot interactions.

Compare native external contacts at recorded states, including a real key-press
contact. Short open-loop continuations are diagnostics, not fresh robot runs.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import device_geom_ids, sha


def external_contacts(model, data, instrument):
    rows = []
    for contact in data.contact:
        a, b = map(int, contact.geom)
        if a in instrument and b in instrument:
            continue
        rows.append((model.geom(a).name, model.geom(b).name,
                     *map(float, [contact.dist, *contact.pos, *contact.frame])))
    return sorted(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('candidate', type=Path)
    p.add_argument('press_run', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    run, candidate, press_run, out = [v.resolve() for v in [a.run, a.candidate, a.press_run, a.output]]
    revision = json.loads((candidate / 'revision.json').read_text())
    assert sha(run / 'world.xml') == revision['input_world_sha256']
    assert sha(press_run / 'world.xml') == sha(run / 'world.xml')
    assert sha(candidate / 'world.xml') == revision['world_sha256']
    models = [mujoco.MjModel.from_xml_path(str(folder / 'world.xml')) for folder in [run, candidate]]
    original, changed = models
    instrument = device_geom_ids(original)
    assert instrument == device_geom_ids(changed)
    fields = ['geom_bodyid', 'geom_type', 'geom_dataid', 'geom_size', 'geom_pos', 'geom_quat',
        'geom_matid', 'geom_rgba', 'geom_group', 'mesh_vert', 'mesh_face', 'tex_data', 'mat_rgba',
        'body_mass', 'body_inertia', 'jnt_range', 'jnt_stiffness', 'dof_damping',
        'dof_frictionloss', 'actuator_gear', 'actuator_ctrlrange']
    checks = {f: bool(np.array_equal(getattr(original, f), getattr(changed, f))) for f in fields}
    checks['no_new_actuator_or_attachment'] = original.nu == changed.nu and original.neq == changed.neq
    checks['all_external_mask_classes_preserved'] = all(
        (int(original.geom_contype[i]), int(original.geom_conaffinity[i])) ==
        (int(changed.geom_contype[i]), int(changed.geom_conaffinity[i]))
        for i in range(original.ngeom) if i not in instrument)
    checks['no_internal_explicit_pair'] = not any(int(x) in instrument and int(y) in instrument
        for x, y in zip(changed.pair_geom1, changed.pair_geom2))
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out / Path(__file__).name)
    shutil.copyfile(Path(__file__).with_name('device_contact_scope.py'), out / 'device_contact_scope.py')
    report = dict(scope=__doc__, candidate_revision_sha256=sha(candidate / 'revision.json'),
        checks=checks, contacts=[], continuations=[], fresh_execution=False,
        qualified_robot_skill=False, qualified_paper_branch=False)
    def save():
        (out / 'review.json').write_text(json.dumps(report, indent=2) + '\n')
    save()
    cases = []
    for folder, kind in [(run, 'tool'), (press_run, 'key_press')]:
        result = json.loads((folder / 'result.json').read_text())
        assert sha(folder / 'trace.npz') == result['trace_sha256']
        with np.load(folder / 'trace.npz') as trace:
            times = trace['time']
            if kind == 'tool':
                indices = [int(np.argmin(abs(times - target))) for target in [0., 55., 88.]]
            else:
                indices = [int(np.argmax(trace['qpos'][:, original.joint('nicolet_key_slide_1').qposadr[0]]))]
            for index in indices:
                cases.append(dict(kind=kind, time=float(times[index]), qpos=trace['qpos'][index].copy(),
                    qvel=trace['qvel'][index].copy(), ctrl=trace['ctrl'][index].copy()))
    intended_contact_seen = False
    for case in cases:
        contacts, internal_counts = [], []
        for model in models:
            data = mujoco.MjData(model)
            data.qpos[:] = case['qpos']; data.qvel[:] = case['qvel']
            mujoco.mj_forward(model, data)
            contacts.append(external_contacts(model, data, instrument))
            internal_counts.append(sum(int(c.geom[0]) in instrument and int(c.geom[1]) in instrument
                                       for c in data.contact))
            if model is changed and case['kind'] == 'key_press':
                for c in data.contact:
                    bodies = {model.body(int(model.geom_bodyid[int(g)])).name for g in c.geom}
                    if {'nicolet_key_1', 'right_hand_index_1_link'} <= bodies:
                        intended_contact_seen = True
        same = len(contacts[0]) == len(contacts[1]) and all(
            x[:2] == y[:2] and np.allclose(x[2:], y[2:], atol=1e-12, rtol=0.)
            for x, y in zip(*contacts))
        report['contacts'].append(dict(kind=case['kind'], time_s=case['time'],
            external_contacts_original_candidate=[len(c) for c in contacts],
            external_contacts_preserved=bool(same), internal_contacts_original_candidate=internal_counts))
        if case['kind'] != 'tool':
            continue
        elapsed, states, warnings = [], [], []
        for model in models:
            data = mujoco.MjData(model)
            mujoco.mju_threadpool(data, 4)
            data.qpos[:] = case['qpos']; data.qvel[:] = case['qvel']; data.ctrl[:] = case['ctrl']
            mujoco.mj_forward(model, data)
            start = time.perf_counter()
            for _ in range(200):
                mujoco.mj_step(model, data)
            elapsed.append(time.perf_counter() - start)
            states.append(np.r_[data.qpos, data.qvel])
            warnings.append(data.warning.number.tolist())
        report['continuations'].append(dict(start_time_s=case['time'], simulated_steps=200,
            fixed_initial_motor_command=True, wall_seconds_original_candidate=elapsed,
            diagnostic_speedup=elapsed[0] / elapsed[1],
            maximum_endpoint_state_difference=float(np.max(abs(states[0] - states[1]))),
            finite=bool(np.isfinite(states).all()), numerical_warnings=warnings))
        save()
    checks['external_native_contacts_preserved_at_checked_states'] = all(r['external_contacts_preserved'] for r in report['contacts'])
    checks['observed_finger_key_contact_retained'] = intended_contact_seen
    checks['no_internal_native_contacts_at_checked_states'] = all(r['internal_contacts_original_candidate'][1] == 0 for r in report['contacts'])
    checks['bounded_continuations_finite_without_warnings'] = all(r['finite'] and not np.any(r['numerical_warnings']) for r in report['continuations'])
    report['passed_boundary_checks'] = all(checks.values())
    report['status'] = 'finished'
    save()
    print(json.dumps(dict(passed_boundary_checks=report['passed_boundary_checks'],
        failed_checks=[k for k, v in checks.items() if not v], contacts=report['contacts'],
        continuations=report['continuations']), indent=2))
    if not report['passed_boundary_checks']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
