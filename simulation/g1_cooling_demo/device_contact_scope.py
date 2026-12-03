"""Restrict Nicolet dynamics to contacts with external manipulators and objects.

Keep every visual/collision shape, passive joint and robot parameter unchanged.
Only contacts between parts of this same instrument are removed: its hinge and
slider limits define admissible mechanism travel. Robot, tool, specimen and
environment contacts remain enabled. This is a new task model, not an exact
physics optimization or a transfer of earlier execution qualifications.

This first revision does not simplify collision geometry or establish that the
device's accessible openings and moving parts are geometrically qualified.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def device_geom_ids(model):
    root = model.body('lab_nicolet').id
    bodies = {root}
    for bid in range(root + 1, model.nbody):
        if int(model.body_parentid[bid]) in bodies:
            bodies.add(bid)
    return {int(i) for i in np.flatnonzero(np.isin(model.geom_bodyid, list(bodies)))}


def mask_contact(a, b):
    return bool((a[0] & b[1]) or (b[0] & a[1]))


def bind(path):
    """Revise a copied plant only; never expose this model to the controller."""
    path = Path(path)
    original = path.read_bytes()
    before = mujoco.MjModel.from_xml_path(str(path))
    ids = device_geom_ids(before)
    active = {i for i in ids if before.geom_contype[i] or before.geom_conaffinity[i]}
    classes = {(int(a), int(b)) for a, b in zip(before.geom_contype, before.geom_conaffinity)}
    if classes != {(0, 0), (1, 1)}:
        raise ValueError('This explicit mask revision requires the reviewed 0/0 and 1/1 source masks')
    names = {before.geom(i).name for i in ids}
    active_names = {before.geom(i).name for i in active}
    tree = ET.ElementTree(ET.fromstring(original))
    changed = []
    for geom in tree.iter('geom'):
        if geom.get('name') in active_names:
            # Instrument type 2 does not match its own affinity 1. Any external
            # collidable geom has type 1, which still matches that affinity.
            geom.set('contype', '2')
            geom.set('conaffinity', '1')
            changed.append(geom.get('name'))
    if set(changed) != active_names:
        raise ValueError('All source instrument collision geoms must be explicit in this XML')
    removed, retained_external = [], []
    contact = tree.find('contact')
    if contact is not None:
        for pair in list(contact.findall('pair')):
            a, b = pair.get('geom1'), pair.get('geom2')
            if a in names and b in names:
                removed.append(dict(pair.attrib))
                contact.remove(pair)
            else:
                retained_external.append(dict(pair.attrib))
    if not removed:
        raise ValueError('Expected the existing explicit cover/slider internal contact pairs')
    try:
        ET.indent(tree)
        tree.write(path, encoding='unicode')
        after = mujoco.MjModel.from_xml_path(str(path))
        fields = ['geom_bodyid', 'geom_type', 'geom_dataid', 'geom_size', 'geom_pos',
            'geom_quat', 'geom_friction', 'geom_solref', 'geom_solimp', 'geom_margin',
            'geom_gap', 'geom_condim', 'geom_priority', 'geom_matid', 'geom_group',
            'geom_rgba', 'body_mass', 'body_inertia', 'body_ipos', 'body_iquat',
            'jnt_range', 'jnt_stiffness', 'dof_damping', 'dof_frictionloss',
            'actuator_ctrlrange', 'actuator_gear', 'mesh_vert', 'mesh_face',
            'tex_data', 'mat_rgba', 'tree_sleep_policy', 'qpos0']
        preserved = {key: bool(np.array_equal(getattr(before, key), getattr(after, key)))
                     for key in fields}
        if not all(preserved.values()):
            raise ValueError('Unexpected compiled changes: ' + str([k for k, v in preserved.items() if not v]))
        external_ids = sorted(set(range(before.ngeom)) - ids)
        if not all(np.array_equal(getattr(before, key)[external_ids], getattr(after, key)[external_ids])
                   for key in ['geom_contype', 'geom_conaffinity']):
            raise ValueError('External collision masks changed')
        external_classes = {(int(before.geom_contype[i]), int(before.geom_conaffinity[i]))
                            for i in external_ids}
        if not all(mask_contact((1, 1), cls) == mask_contact((2, 1), cls)
                   for cls in external_classes):
            raise ValueError('An external collision class is no longer enabled')
        if mask_contact((2, 1), (2, 1)):
            raise ValueError('Instrument self contacts remain enabled')
        new_pairs = tree.findall('contact/pair')
        if [dict(p.attrib) for p in new_pairs] != retained_external:
            raise ValueError('External explicit contact pairs changed')
        for name in ['nicolet_cover_hinge', 'nicolet_door_slide', *['nicolet_key_slide_' + str(k) for k in range(4)]]:
            if after.joint(name).id != before.joint(name).id:
                raise ValueError('Device joint layout changed')
        if after.nu != before.nu or after.neq != before.neq:
            raise ValueError('Actuators or equality attachments changed')
    except Exception:
        path.write_bytes(original)
        raise
    inventory = Counter(before.body(int(before.geom_bodyid[i])).name for i in active)
    return dict(schema_version='sciencegym.device_external_contact_scope.v1', scope=__doc__,
        source_world_sha256=hashlib.sha256(original).hexdigest(), world_sha256=sha(path),
        selected_root_body='lab_nicolet', changed_collision_masks=len(changed),
        instrument_collision_geoms_by_body=dict(inventory),
        collision_geometries_removed=0, visual_geometries_removed=0,
        removed_internal_pairs=removed, retained_external_explicit_pairs=len(retained_external),
        compiled_preservation=preserved, external_collision_mask_rule_preserved=True,
        device_internal_collision_enabled=False, controller_uses_this_plant=False,
        source_device_joint_ranges_preserved=True, scientific_device_process_simulated=False,
        operational_geometry_review_pending=True, fresh_controller_run_required=True,
        qualification_transfer_allowed=False, qualified_paper_branch=False)


def copy_world(source, target):
    """Resolve existing local asset paths without modifying source recordings."""
    tree = ET.parse(source)
    compiler = tree.find('compiler')
    for node in tree.find('asset'):
        if node.get('file'):
            key = 'meshdir' if node.tag == 'mesh' else 'texturedir'
            folder = compiler.get(key, compiler.get('assetdir', ''))
            node.set('file', str((source.parent / folder / node.get('file')).resolve()))
    for key in ['meshdir', 'texturedir', 'assetdir']:
        compiler.attrib.pop(key, None)
    tree.write(target, encoding='unicode')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    source, output = args.source.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, output / Path(__file__).name)
    copy_world(source, output / 'world.xml')
    report = bind(output / 'world.xml')
    report.update(input_world_sha256=sha(source), builder_sha256=sha(__file__))
    (output / 'revision.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ['removed_internal_pairs', 'compiled_preservation']}))


if __name__ == '__main__':
    main()
