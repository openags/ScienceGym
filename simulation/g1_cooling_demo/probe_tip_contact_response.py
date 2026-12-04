"""Compare a declared contact response using a short recorded control window.

This is an initialized, open-loop numerical diagnostic. It never qualifies a
controller, transfers sleeping history, or changes an existing run. Only the
two terminal steel/copper contact time constants may change; all geometric,
material, motor, timestep and acceptance values are retained.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def contact_variant(source, target, time_constant):
    if not .0001 <= time_constant <= .001:
        raise ValueError('Contact response must remain resolved by the 50 us step')
    tree = ET.parse(source)
    root = tree.getroot()
    contact = root.find('contact')
    if contact is None:
        raise ValueError('Expected existing contact declarations')
    pairs = []
    for side in ['negative', 'positive']:
        names = {side + '_steel_arm_22', 'optical_copper_witness'}
        if any({node.get('geom1'), node.get('geom2')} == names for node in contact.findall('pair')):
            raise ValueError('Refuse to overwrite an existing terminal contact pair')
        node = ET.SubElement(contact, 'pair', name='sample_response_' + side,
            geom1=side + '_steel_arm_22', geom2='optical_copper_witness',
            condim='4', friction='.225 .225 .002 .0001 .0001',
            solref=f'{time_constant:.17g} 1', solimp='.9999 .9999 .00001', margin='0', gap='0')
        pairs.append(dict(node.attrib))
    tree.write(target, encoding='unicode')
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--time-constant', type=float, required=True)
    parser.add_argument('--start', type=float, default=18.)
    args = parser.parse_args()
    run, out = args.run.resolve(), args.output.resolve()
    contract = json.loads((run / 'contract.json').read_text())
    review = json.loads((run / 'review.json').read_text())
    assert sha(run / 'world.xml') == contract['world_sha256']
    assert sha(run / 'trace.npz') == review['trace_sha256']
    assert contract['physics_timestep_s'] == .00005
    assert 0 <= args.start < review['simulated_seconds']
    out.mkdir(parents=True, exist_ok=False)
    (out / Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    pairs = contact_variant(run / 'world.xml', out / 'world.xml', args.time_constant)
    original = mujoco.MjModel.from_xml_path(str(run / 'world.xml'))
    m = mujoco.MjModel.from_xml_path(str(out / 'world.xml'))
    m.opt.timestep = .00005
    # Explicit contact pairs must not change inertia, kinematics or controls.
    for name in ['body_mass', 'body_inertia', 'body_ipos', 'body_iquat',
                 'jnt_stiffness', 'dof_damping', 'geom_friction', 'geom_size',
                 'geom_pos', 'geom_quat', 'actuator_ctrlrange']:
        assert np.array_equal(getattr(m, name), getattr(original, name)), name
    with zipfile.ZipFile(run / 'trace.npz') as archive:
        row = rows(archive, 'samples', round(args.start / .001), round(args.start / .001) + 1)[0]
        first = round(row[0] / m.opt.timestep)
        commands = rows(archive, 'motor_controls', first)
    d = mujoco.MjData(m)
    d.qpos[:] = row[1:1+m.nq]
    d.qvel[:] = row[1+m.nq:]
    mujoco.mj_forward(m, d)
    mujoco.mju_threadpool(d, 4)
    ids = [m.geom(side + '_steel_arm_22').id for side in ['negative', 'positive']]
    copper = m.geom('optical_copper_witness').id
    force = np.zeros(6)
    records = []
    peak_depth = peak_force = 0.
    first_violation = None
    started = time.monotonic()
    for step, command in enumerate(commands):
        d.ctrl[:] = command
        mujoco.mj_step(m, d)
        depth = np.zeros(2)
        load = np.zeros(2)
        for ci in np.flatnonzero(np.any(d.contact.geom == copper, axis=1)):
            c = d.contact[int(ci)]
            for side, gid in enumerate(ids):
                if gid in c.geom:
                    depth[side] = max(depth[side], -float(c.dist))
                    mujoco.mj_contactForce(m, d, int(ci), force)
                    load[side] += max(0., float(force[0]))
        peak_depth = max(peak_depth, float(depth.max()))
        peak_force = max(peak_force, float(load.max()))
        if depth.max() > .00002 and first_violation is None:
            first_violation = dict(source_time_s=float(row[0]+d.time-m.opt.timestep), depth_m=depth.tolist())
        if step % 20 == 0:
            records.append([row[0]+d.time, *depth, *load])
        if not np.isfinite(d.qpos).all() or np.any(d.warning.number):
            raise RuntimeError('Numerical failure in contact response diagnostic')
    np.savez_compressed(out / 'contacts.npz', rows=np.asarray(records))
    report = dict(scope=__doc__,source_run=str(run), source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=sha(run/'trace.npz'), source_world_sha256=sha(run/'world.xml'),
        world_sha256=sha(out/'world.xml'), source_sha256=sha(Path(__file__)),
        source_start_s=float(row[0]), steps=len(commands), simulated_seconds=float(d.time),
        contact_pairs=pairs, maximum_tip_penetration_m=peak_depth, maximum_tip_load_n=peak_force,
        first_original_bound_violation=first_violation, original_depth_bound_m=.00002,
        warning_counts=d.warning.number.tolist(), wall_seconds=time.monotonic()-started,
        controller_reexecuted=False, original_bound_changed=False,
        source_sleep_history_restored=False, task_qualification_transferred=False,
        hardware_calibration_claimed=False, complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
