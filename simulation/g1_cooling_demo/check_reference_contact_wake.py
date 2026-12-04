"""Verify native wake of the protected reference/cup under a passive impact.

A small diagnostic sphere falls onto the rear holder. It is not a demo asset,
robot action or grasp qualification. Geometry and impact are identical in both
cases; only reference/cup sleep eligibility differs.
"""
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['run', 'seating', 'output']:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run, seating, out = [getattr(args, n).resolve() for n in ['run', 'seating', 'output']]
    contract = json.loads((run/'contract.json').read_text())
    source = json.loads((run/'review.json').read_text())
    support = json.loads((seating/'review.json').read_text())
    assert contract['world_sha256'] == sha(run/'world.xml')
    assert source['trace_sha256'] == sha(run/'trace.npz')
    assert support['world_sha256'] == sha(seating/'world.xml')
    assert support['passed_component_support']
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    full = mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    with np.load(run/'trace.npz') as trace:
        final = trace['samples'][-1, 1:1+full.nq]
    names = ['pike_reference', 'pike_reference_cap']
    initial = {name: final[full.joint(name+'_free').qposadr[0]:
                          full.joint(name+'_free').qposadr[0]+7] for name in names}
    component = mujoco.MjModel.from_xml_path(str(seating/'world.xml'))
    cd = mujoco.MjData(component)
    for name in names:
        cd.joint(name+'_free').qpos[:] = initial[name]
    mujoco.mj_forward(component, cd)
    geom = component.geom('pike_reference_holder').id
    mesh = int(component.geom_dataid[geom])
    vertices = component.mesh_vert[component.mesh_vertadr[mesh]:
        component.mesh_vertadr[mesh]+component.mesh_vertnum[mesh]]
    world = vertices@cd.geom_xmat[geom].reshape(3, 3).T+cd.geom_xpos[geom]
    start = np.r_[world[:, :2].mean(axis=0), world[:, 2].max()+.2]
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out/Path(__file__).name)
    histories, contact_histories = [], []
    for label in ['baseline', 'sleeping']:
        xml = ET.parse(seating/'world.xml')
        for name in names:
            xml.find(".//body[@name='"+name+"']").set('sleep', 'allowed' if label == 'sleeping' else 'never')
        probe = ET.SubElement(xml.find('worldbody'), 'body', name='wake_probe', sleep='never',
                              pos=' '.join(map(str, start)))
        ET.SubElement(probe, 'freejoint', name='wake_probe_free')
        ET.SubElement(probe, 'inertial', mass='.005', pos='0 0 0',
                      diaginertia='3.2e-8 3.2e-8 3.2e-8')
        ET.SubElement(probe, 'geom', name='wake_probe_geom', type='sphere', size='.004', mass='.005')
        xml.write(out/(label+'.xml'), encoding='unicode')
        model = mujoco.MjModel.from_xml_path(str(out/(label+'.xml')))
        data = mujoco.MjData(model)
        assert model.nu == model.neq == model.nmocap == 0
        for name in names:
            data.joint(name+'_free').qpos[:] = initial[name]
        mujoco.mj_forward(model, data)
        trees = [int(model.body_treeid[model.body(n).id]) for n in names]
        ref, probe = model.body(names[0]).id, model.body('wake_probe').id
        rows, contacts = [], []
        for _ in range(round(.8/model.opt.timestep)):
            mujoco.mj_step(model, data)
            load_n = 0.
            for ci, contact in enumerate(data.contact):
                if set(map(int, model.geom_bodyid[contact.geom])) == {ref, probe}:
                    force = np.zeros(6)
                    mujoco.mj_contactForce(model, data, ci, force)
                    load_n += max(0., float(force[0]))
            rows.append(np.r_[data.qpos, data.qvel])
            contacts.append(np.r_[data.time, data.tree_asleep[trees], load_n])
        histories.append(np.array(rows))
        contact_histories.append(np.array(contacts))
    observed = contact_histories[1]
    loaded = np.flatnonzero(observed[:, -1] > 1e-5)
    delta = abs(histories[0]-histories[1])
    checks = dict(positive_contact=bool(len(loaded)),
        both_asleep_before_contact=bool(len(loaded) and np.any(np.all(observed[:loaded[0], 1:3] >= 0, axis=1))),
        both_awake_during_contact=bool(len(loaded) and np.all(observed[loaded, 1:3] < 0)),
        position_difference=delta[:, :model.nq].max() < 1e-5,
        velocity_difference=delta[:, model.nq:].max() < 1e-3,
        no_warnings=not np.any(data.warning.number),
        no_external_forces=not(np.any(data.qfrc_applied) or np.any(data.xfrc_applied)))
    np.savez_compressed(out/'comparison.npz', baseline=histories[0], sleeping=histories[1],
        baseline_contacts=contact_histories[0], sleeping_contacts=observed)
    result = dict(scope=__doc__, passed=bool(all(checks.values())),
        checks={k: bool(v) for k, v in checks.items()},
        source_trace_sha256=sha(run/'trace.npz'), seating_world_sha256=sha(seating/'world.xml'),
        source_sha256=sha(out/Path(__file__).name), comparison_sha256=sha(out/'comparison.npz'),
        model_sha256={label: sha(out/(label+'.xml')) for label in ['baseline', 'sleeping']},
        maximum_position_difference=float(delta[:, :model.nq].max()),
        maximum_velocity_difference=float(delta[:, model.nq:].max()),
        first_loaded_contact_s=float(observed[loaded[0], 0]) if len(loaded) else None,
        probe_start_m=start.tolist(), probe_mass_kg=.005, qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
