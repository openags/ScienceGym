"""Replay a recorded operation after replacing housing vent-level collision cells.

This tests an explicit collision-model candidate from its original state. An
exact replay demonstrates that this recorded operation was unaffected; it does
not validate unrelated connector insertion or transfer whole-demo qualification.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha
from exterior_housing_collision import bind
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    source, out = args.source.resolve(), args.output.resolve()
    contract = json.loads((source/'contract.json').read_text())
    result = json.loads((source/'review.json').read_text())
    assert result['passed_development_diagnostic']
    assert sha(source/'world.xml') == contract['world_sha256']
    assert sha(source/'trace.npz') == result['trace_sha256']
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(source/'world.xml', out/'world.xml')
    revision = bind(out/'world.xml')
    (out/'revision.json').write_text(json.dumps(revision, indent=2)+'\n')
    for path in [Path(__file__), HERE/'exterior_housing_collision.py']:
        shutil.copyfile(path, out/path.name)
    model = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    data = mujoco.MjData(model)
    with np.load(source/'trace.npz') as trace:
        controls, samples = trace['motor_controls'], trace['samples']
        data.qpos[:], data.qvel[:] = trace['initial_qpos'], trace['initial_qvel']
    mujoco.mj_forward(model, data)
    mujoco.mju_threadpool(data, 4)
    selected = {round(float(row[0])/model.opt.timestep)-1: i for i, row in enumerate(samples)}
    q_error = v_error = 0.
    compared = 0
    errors = []
    started = time.monotonic()
    for step, command in enumerate(controls):
        data.ctrl[:] = command
        mujoco.mj_step(model, data)
        if step in selected:
            row = samples[selected[step]]
            qe = float(np.max(abs(data.qpos-row[1:1+model.nq])))
            ve = float(np.max(abs(data.qvel-row[1+model.nq:])))
            q_error, v_error = max(q_error, qe), max(v_error, ve)
            errors.append([float(data.time), qe, ve])
            compared += 1
    checks = dict(compiled_preservation=all(revision['compiled_preservation'].values()),
        all_samples_compared=compared == len(samples), position_equivalence=q_error < 1e-9,
        velocity_equivalence=v_error < 1e-8, no_warnings=not np.any(data.warning.number),
        no_external_forces=not(np.any(data.qfrc_applied) or np.any(data.xfrc_applied)),
        full_duration=data.time >= contract['planned_duration_s']-1e-8)
    np.savez_compressed(out/'state_errors.npz', samples=np.array(errors))
    review = dict(scope=__doc__, passed=bool(all(checks.values())),
        source_operation_scope=result['scope'],
        checks={k: bool(v) for k, v in checks.items()}, source_trace_sha256=sha(source/'trace.npz'),
        source_review_sha256=sha(source/'review.json'), revision_sha256=sha(out/'revision.json'),
        world_sha256=sha(out/'world.xml'), errors_sha256=sha(out/'state_errors.npz'),
        source_sha256={p.name: sha(p) for p in out.glob('*.py')},
        steps_replayed=len(controls), samples_compared=compared,
        maximum_position_error=q_error, maximum_velocity_error=v_error,
        simulated_seconds=float(data.time), wall_seconds=time.monotonic()-started,
        qualified_complete_experiment=False, unrelated_connectors_qualified=False)
    (out/'review.json').write_text(json.dumps(review, indent=2)+'\n')
    print(json.dumps(review), flush=True)
    raise SystemExit(0 if review['passed'] else 1)


if __name__ == '__main__':
    main()
