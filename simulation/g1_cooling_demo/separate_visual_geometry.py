"""Keep a full render model and remove strictly non-contact visuals from physics.

All bodies, joints, collision surfaces, explicit contact pairs, inertia and
actuators are preserved. Render and physics models share the same generalized
state layout. This is a compiled-model transformation, not contact suppression.
"""
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def bind(path):
    path = Path(path)
    render_path = path.with_name('render_world.xml')
    if render_path.exists():
        raise FileExistsError(render_path)
    original = mujoco.MjModel.from_xml_path(str(path))
    tree = ET.parse(path)
    protected = {node.get(k) for node in tree.iter() for k in ['geom', 'geom1', 'geom2'] if node.get(k)}
    for node in tree.iter():
        if node.get('objtype') == 'geom':
            protected.add(node.get('objname'))
        if node.get('reftype') == 'geom':
            protected.add(node.get('refname'))
    removed = []
    for body in tree.findall('.//body')+[tree.find('worldbody')]:
        for geom in list(body.findall('geom')):
            name = geom.get('name')
            if not name or name in protected:
                continue
            gid = original.geom(name).id
            if original.geom_contype[gid] == original.geom_conaffinity[gid] == 0:
                body.remove(geom)
                removed.append(name)
    shutil.copyfile(path, render_path)
    tree.write(path, encoding='unicode')
    physical = mujoco.MjModel.from_xml_path(str(path))
    assert (physical.nbody, physical.njnt, physical.nq, physical.nv, physical.nu,
            physical.neq, physical.nmocap) == (original.nbody, original.njnt, original.nq,
            original.nv, original.nu, original.neq, original.nmocap)
    mapping = np.array([original.geom(physical.geom(g).name).id for g in range(physical.ngeom)])
    geom_fields = ['geom_bodyid', 'geom_type', 'geom_dataid', 'geom_size', 'geom_pos', 'geom_quat',
        'geom_contype', 'geom_conaffinity', 'geom_condim', 'geom_priority', 'geom_friction',
        'geom_solref', 'geom_solimp', 'geom_margin', 'geom_gap']
    whole_fields = ['body_mass', 'body_inertia', 'body_ipos', 'body_iquat', 'body_parentid',
        'jnt_type', 'jnt_bodyid', 'jnt_qposadr', 'jnt_dofadr', 'jnt_range', 'jnt_stiffness',
        'dof_damping', 'dof_frictionloss', 'actuator_ctrlrange', 'actuator_forcerange',
        'actuator_gear', 'actuator_trnid', 'pair_friction', 'pair_solref', 'pair_solimp']
    checks = {f: bool(np.array_equal(getattr(original, f)[mapping], getattr(physical, f))) for f in geom_fields}
    checks.update({f: bool(np.array_equal(getattr(original, f), getattr(physical, f))) for f in whole_fields})
    for field in ['pair_geom1', 'pair_geom2']:
        checks[field] = bool(np.array_equal(getattr(original, field), mapping[getattr(physical, field)]))
    checks['all_active_geometries_retained'] = all(original.geom(g).name not in removed for g in range(original.ngeom)
        if original.geom_contype[g] or original.geom_conaffinity[g])
    assert all(checks.values()), [k for k, v in checks.items() if not v]
    return dict(scope=__doc__, render_world_sha256=sha(render_path), physics_world_sha256=sha(path),
        before_geoms=original.ngeom, physics_geoms=physical.ngeom, removed_visual_count=len(removed),
        removed_names=removed, compiled_preservation=checks, shared_state_layout=True,
        acceptance_modified=False, qualification_transfer_allowed=False)
