"""Permit native sleep/contact-wake for unattended free laboratory objects.

No geometry, inertia, friction, contact pair, joint or motor is removed. The
robot, held tool, specimen and currently used materials slide remain awake.
This changes eligibility only; no runtime sleep/wake command is sent.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha

SELECTED = ('carrier_tray', 'pike_reference', 'pike_reference_cap', 'ftir_glass_slide')


def bind(path, bodies=SELECTED):
    path = Path(path)
    bodies=tuple(bodies)
    if not bodies or len(set(bodies))!=len(bodies) or not set(bodies).issubset(SELECTED):
        raise ValueError('Sleep selection must contain distinct declared passive objects')
    before = mujoco.MjModel.from_xml_path(str(path))
    assert before.opt.enableflags & mujoco.mjtEnableBit.mjENBL_SLEEP
    digest = sha(path)
    tree = ET.parse(path)
    for name in bodies:
        body = tree.find(".//body[@name='"+name+"']")
        if body is None or body.find('freejoint') is None:
            raise ValueError('Expected passive free body: '+name)
        body.set('sleep', 'allowed')
    tree.write(path, encoding='unicode')
    after = mujoco.MjModel.from_xml_path(str(path))
    fields = ['geom_bodyid', 'geom_type', 'geom_size', 'geom_pos', 'geom_quat',
        'geom_contype', 'geom_conaffinity', 'geom_friction', 'geom_solref', 'geom_solimp',
        'geom_margin', 'body_mass', 'body_inertia', 'body_ipos', 'body_iquat',
        'jnt_range', 'jnt_stiffness', 'dof_damping', 'dof_frictionloss',
        'actuator_ctrlrange', 'actuator_forcerange', 'actuator_gear', 'mesh_vert', 'mesh_face',
        'pair_geom1', 'pair_geom2', 'pair_friction', 'pair_solref', 'pair_solimp']
    preserved = {key: bool(np.array_equal(getattr(before, key), getattr(after, key))) for key in fields}
    assert all(preserved.values())
    changed = set(map(int, np.flatnonzero(before.tree_sleep_policy != after.tree_sleep_policy)))
    expected = {int(after.body_treeid[after.body(name).id]) for name in bodies}
    allowed=int(mujoco.mjtSleepPolicy.mjSLEEP_ALLOWED)
    assert all(after.tree_sleep_policy[i]==allowed for i in expected)
    assert changed == {i for i in expected if before.tree_sleep_policy[i]!=allowed}
    return dict(scope=__doc__, source_world_sha256=digest, world_sha256=sha(path),
        bodies=list(bodies), changed_trees=sorted(changed), compiled_preservation=preserved,
        sleep_tolerance=float(after.opt.sleep_tolerance), runtime_wake='native contact only',
        qualification_transfer_allowed=False, full_scene_adopted=False)
