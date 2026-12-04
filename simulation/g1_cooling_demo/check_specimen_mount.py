"""Passive specimen seating and native mount classification on the selected port.

Each placement is an authored component test, not a robot installation. These
cases test the original painted witness and actual port collision geometry.
The evaluator's mount verdict remains private and cannot drive the robot.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets, numbers
from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_mount_audit import NativeMountAudit

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene', type=Path)
    p.add_argument('output', type=Path)
    a = p.parse_args()
    scene, out = a.scene.resolve(), a.output.resolve()
    binding = json.loads((scene/'binding.json').read_text())
    assert sha(scene/'world.xml') == binding['world_sha256']
    assert sha(scene/'initial_state.json') == binding['initial_state_sha256']
    load(binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    full = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    fd = mujoco.MjData(full)
    fd.qpos[:] = json.loads((scene/'initial_state.json').read_text())['qpos']
    mujoco.mj_forward(full, fd)
    source = ET.parse(scene/'world.xml').getroot()
    absolve_assets(source, scene/'world.xml')
    xml = ET.Element('mujoco', model='passive_white_witness_mount')
    for tag in ['compiler', 'option', 'default']:
        if source.find(tag) is not None:
            xml.append(deepcopy(source.find(tag)))
    world = ET.SubElement(xml, 'worldbody')
    world.append(deepcopy(source.find(".//body[@name='optical_witness_white']")))
    bid = full.body('installed_pike_panel_source_frame').id
    port = ET.SubElement(world, 'body', name='source_panel', pos=numbers(fd.xpos[bid]),
        quat=numbers(Rotation.from_matrix(fd.xmat[bid].reshape(3, 3)).as_quat(scalar_first=True)))
    for name in binding['support_geom_groups']['optical_source_panel_surface']:
        assert int(full.geom_bodyid[full.geom(name).id]) == bid
        port.append(deepcopy(source.find(".//geom[@name='"+name+"']")))
    meshes = {g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    materials = {g.get('material') for g in world.iter('geom') if g.get('material')}
    textures = {n.get('texture') for n in source.findall('asset/material') if n.get('name') in materials}
    assets = ET.SubElement(xml, 'asset')
    for n in source.find('asset'):
        if ((n.tag == 'mesh' and n.get('name') in meshes) or
            (n.tag == 'material' and n.get('name') in materials) or
            (n.tag == 'texture' and n.get('name') in textures)):
            assets.append(deepcopy(n))
    out.mkdir(parents=True, exist_ok=False)
    ET.indent(xml)
    ET.ElementTree(xml).write(out/'world.xml', encoding='unicode')
    for path in [Path(__file__), HERE/'ftir_mount_audit.py', HERE/'ftir_process_adapter.py']:
        shutil.copyfile(path, out/path.name)
    results = []
    cases = [('center', [0., 0.], False, True), ('x_offset', [.0004, 0.], False, True),
             ('y_offset', [0., -.0004], False, True), ('off_center', [.001, 0.], False, False),
             ('wrong_face', [0., 0.], True, False)]
    for label, xy, inverted, expected in cases:
        m = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
        d = mujoco.MjData(m)
        assert m.nu == m.neq == m.nmocap == 0 and m.nv == 6
        mujoco.mj_forward(m, d)
        audit = NativeMountAudit(m, port_body='source_panel')
        R = d.body('source_panel').xmat.reshape(3, 3).copy()
        origin = d.body('source_panel').xpos.copy()
        rotation = R @ (Rotation.from_euler('x', np.pi).as_matrix() if inverted else np.eye(3))
        # The lowest actual vertex is placed 10 um above the port top; no
        # contact binding, hidden forces or geometry edits are introduced.
        specimen_vertices = np.vstack([audit._local_vertices(g) for g in range(m.ngeom)
            if m.geom_bodyid[g] == m.body('optical_witness_white').id])
        low = np.min((specimen_vertices @ rotation.T) @ R[:, 2])
        target = origin + R @ np.r_[audit.center_xy+xy, audit.plane+.00001-low]
        d.joint('optical_witness_white_free').qpos[:] = np.r_[target, Rotation.from_matrix(rotation).as_quat(scalar_first=True)]
        initial = d.qpos.copy()
        rows, tail = [], []
        immutable = True
        sleeping_reconstructed = False
        peak = 0.
        for step in range(round(3./m.opt.timestep)):
            mujoco.mj_forward(m, d)
            before = (d.qpos.copy(), d.qvel.copy(), d.tree_asleep.copy(), float(d.time))
            mount = audit.observe(d)
            immutable &= (np.array_equal(before[0], d.qpos) and np.array_equal(before[1], d.qvel)
                          and np.array_equal(before[2], d.tree_asleep) and before[3] == d.time)
            sleeping_reconstructed |= audit.diagnostics['sleeping_support_recomputed_in_private_data']
            for contact in d.contact:
                peak = max(peak, -float(contact.dist))
            if d.time >= 2.5:
                tail.append(mount.valid)
            if step % 2 == 0:
                rows.append(np.r_[d.time, d.qpos, d.qvel, int(mount.valid)])
            mujoco.mj_step(m, d)
        checks = dict(classification=bool(tail) and all(v == expected for v in tail),
            penetration=peak <= .00002, finite=bool(np.isfinite(d.qpos).all()),
            evaluator_leaves_plant_unchanged=bool(immutable),
            asleep_contact_reconstruction_exercised=bool(sleeping_reconstructed),
            no_warnings=not bool(np.any(d.warning.number)),
            no_external_forces=not bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)))
        np.savez_compressed(out/(label+'_trace.npz'), samples=np.array(rows), initial_qpos=initial)
        row = dict(case=label, offset_m=xy, painted_face_down=not inverted,
            expected_valid_mount=expected, checks=checks, passed=all(checks.values()),
            maximum_penetration_m=peak, final_diagnostics=audit.diagnostics,
            trace_sha256=sha(out/(label+'_trace.npz')))
        results.append(row)
        print(json.dumps(dict(case=label, passed=row['passed'], checks=checks)), flush=True)
    report = dict(scope=__doc__, passed=all(r['passed'] for r in results), cases=results,
        source_world_sha256=sha(scene/'world.xml'), source_binding_sha256=sha(scene/'binding.json'),
        world_sha256=sha(out/'world.xml'),
        source_sha256={n: sha(out/n) for n in [Path(__file__).name, 'ftir_mount_audit.py', 'ftir_process_adapter.py']},
        robot_installation_qualified=False, continuous_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
