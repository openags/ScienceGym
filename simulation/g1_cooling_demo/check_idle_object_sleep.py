"""Compare native idle-object sleep against a pinned motor replay.

This bounded test measures state differences and query cost. It does not grant
robot-operation credit or replace a separate contact-wake check.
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
from idle_object_sleep import bind, SELECTED

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    source, out = args.source.resolve(), args.output.resolve()
    contract = json.loads((source/'contract.json').read_text())
    report = json.loads((source/'review.json').read_text())
    assert sha(source/'world.xml') == contract['world_sha256']
    assert sha(source/'trace.npz') == report['trace_sha256']
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    out.mkdir(parents=True, exist_ok=False)
    for name in ['world.xml', 'contract.json']:
        shutil.copyfile(source/name, out/name)
    revision = bind(out/'world.xml')
    for path in [Path(__file__), HERE/'idle_object_sleep.py']:
        shutil.copyfile(path, out/path.name)
    model = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    data = mujoco.MjData(model)
    with np.load(source/'trace.npz') as trace:
        controls, samples = trace['motor_controls'], trace['samples']
        data.qpos[:], data.qvel[:] = trace['initial_qpos'], trace['initial_qvel']
    mujoco.mj_forward(model, data)
    mujoco.mju_threadpool(data, 4)
    sample_steps = {round(float(row[0])/model.opt.timestep)-1: i for i, row in enumerate(samples)}
    trees = {name: int(model.body_treeid[model.body(name).id]) for name in SELECTED}
    asleep = {name: 0 for name in SELECTED}
    q_error = v_error = 0.
    histories, timings = [], []
    began = time.monotonic()
    for step, control in enumerate(controls):
        started = time.perf_counter()
        mujoco.mj_step1(model, data)
        data.ctrl[:] = control
        mujoco.mj_step2(model, data)
        timings.append(time.perf_counter()-started)
        for name, tree in trees.items():
            asleep[name] += int(data.tree_asleep[tree] >= 0)
        if step in sample_steps:
            expected = samples[sample_steps[step]]
            q_error = max(q_error, float(np.max(abs(data.qpos-expected[1:1+model.nq]))))
            v_error = max(v_error, float(np.max(abs(data.qvel-expected[1+model.nq:]))))
            histories.append(np.r_[data.time, data.qpos, data.qvel, data.tree_asleep[list(trees.values())]])
    checks = dict(compiled_preserved=all(revision['compiled_preservation'].values()),
        all_idle_objects_slept=all(asleep.values()), position_difference=q_error < 1e-5,
        velocity_difference=v_error < 1e-3, no_warnings=not np.any(data.warning.number),
        no_external_forces=not(np.any(data.qfrc_applied) or np.any(data.xfrc_applied)))
    np.savez_compressed(out/'comparison.npz', samples=np.array(histories), step_wall_s=np.array(timings))
    result = dict(scope=__doc__, revision=revision, passed=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()}, source_trace_sha256=sha(source/'trace.npz'),
        slept_steps=asleep, maximum_position_difference=q_error, maximum_velocity_difference=v_error,
        median_native_step_ms=float(np.median(timings)*1000),
        last_second_native_step_ms=float(np.median(timings[-round(1/model.opt.timestep):])*1000),
        simulated_seconds=float(data.time), wall_seconds=time.monotonic()-began,
        comparison_sha256=sha(out/'comparison.npz'),
        source_sha256={p.name: sha(p) for p in out.glob('*.py')},
        contact_wake_checked=False, qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
