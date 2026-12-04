"""Check the returned robot's access to the cover before a long continuation.

This is explicitly a geometric hypothesis combining a verified return pose
with a recorded prepared compartment. It never initializes an execution plant
and cannot establish continuity, acquisition, or robot manipulation success.
The actual continuation must replan from its own state and execute every step.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from empty_hand_handoff import plan
from ftir_process_adapter import NativeInstrumentAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['background', 'returned', 'return_replay', 'output']:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    background, returned, replay, out = [getattr(args, name).resolve()
        for name in ['background', 'returned', 'return_replay', 'output']]
    bc = json.loads((background / 'contract.json').read_text())
    rc = json.loads((returned / 'contract.json').read_text())
    rr = json.loads((returned / 'review.json').read_text())
    ir = json.loads((replay / 'review.json').read_text())
    assert rr['passed_development_diagnostic'] and ir['passed_independent_station_step']
    assert rr['contract_sha256'] == sha(returned / 'contract.json')
    assert rr['trace_sha256'] == sha(returned / 'trace.npz')
    assert rc['world_sha256'] == sha(returned / 'world.xml')
    assert bc['world_sha256'] == sha(background / 'world.xml')
    assert ir['contract_sha256'] == sha(returned / 'contract.json')
    assert ir['source_trace_sha256'] == sha(returned / 'trace.npz')
    model = mujoco.MjModel.from_xml_path(str(background / 'world.xml'))
    old = mujoco.MjModel.from_xml_path(str(returned / 'world.xml'))
    data, old_data = mujoco.MjData(model), mujoco.MjData(old)
    with np.load(returned / 'trace.npz') as trace:
        row = trace['samples'][-1]
        old_data.qpos[:] = row[1:1 + old.nq]
    complete = (background / 'trace.npz').exists()
    if complete:
        scene_file = background / 'trace.npz'
    else:
        manifest = json.loads((background / 'partial_trace/manifest.json').read_text())
        assert manifest['contract_sha256'] == sha(background / 'contract.json')
        chunk = manifest['chunks'][-1]
        scene_file = background / 'partial_trace' / chunk['path']
        assert sha(scene_file) == chunk['sha256']
    with np.load(scene_file) as trace:
        scene_row = trace['samples'][-1]
        data.qpos[:] = scene_row[1:1 + model.nq]
    robot = {old.body('pelvis').id}
    for body in range(old.nbody):
        if int(old.body_parentid[body]) in robot:
            robot.add(body)
    names = [old.joint(j).name for j in range(old.njnt)
             if int(old.jnt_bodyid[j]) in robot]
    for name in names:
        data.joint(name).qpos[:] = old_data.joint(name).qpos
    mujoco.mj_forward(model, data)
    if not NativeInstrumentAdapter(model).observe(data).cover_closed:
        raise ValueError('Recorded compartment is not closed')
    opening = json.loads((background / 'opening_contract.json').read_text())
    imported = json.loads((Path(__file__).parent / 'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = [part['geom'] for part in imported['parts'] if part['source_part'] in
              {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}]
    out.mkdir(parents=True, exist_ok=False)
    for name in [Path(__file__).name, 'empty_hand_handoff.py']:
        (out / name).write_bytes(Path(__file__).with_name(name).read_bytes())
    path, review = plan(model, data.qpos, np.asarray(opening['initial_qpos']), floors)
    np.savez_compressed(out / 'geometric_path.npz', qpos=path, hypothetical_initial_qpos=data.qpos)
    review.update(scope=__doc__,
        input_evidence={str(p): sha(p) for p in [background / 'contract.json',
            background / 'world.xml', background / 'opening_contract.json', scene_file,
            returned / 'contract.json', returned / 'trace.npz', replay / 'review.json']},
        background_record_time_s=float(scene_row[0]), background_trace_complete=complete,
        returned_robot_time_s=float(row[0]), robot_joint_names=names,
        robot_pose_source='Verified separate return diagnostic; not a continuous episode',
        compartment_source='Recorded background run; other objects retain that recorded pose',
        path_sha256=sha(out / 'geometric_path.npz'),
        source_sha256={n: sha(out / n) for n in [Path(__file__).name, 'empty_hand_handoff.py']},
        live_plant_state_written=False, physical_execution=False, qualified_complete_experiment=False)
    (out / 'review.json').write_text(json.dumps(review, indent=2) + '\n')
    print(json.dumps({k: v for k, v in review.items() if k not in ['input_evidence', 'robot_joint_names']}))
    raise SystemExit(0 if review['passed_geometry'] else 1)


if __name__ == '__main__':
    main()
