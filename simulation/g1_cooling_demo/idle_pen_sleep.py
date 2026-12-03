"""Allow native contact-wake sleeping of the unattended vacuum pen.

The passive button's spring otherwise keeps the pen and its parking rest
awake together. All geometry, joints, materials and actuator channels remain;
the robot must physically touch the pen to wake it before operating it.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def bind(path):
    path=Path(path);before=mujoco.MjModel.from_xml_path(str(path));digest=sha(path)
    if not before.opt.enableflags & mujoco.mjtEnableBit.mjENBL_SLEEP:
        raise ValueError('Native sleep must already be enabled')
    tree=ET.parse(path);body=tree.find(".//body[@name='vacuum_pen']")
    if body is None or body.find('freejoint') is None:
        raise ValueError('Expected an unattended free vacuum pen')
    body.set('sleep','allowed');tree.write(path,encoding='unicode')
    after=mujoco.MjModel.from_xml_path(str(path))
    fields=['geom_bodyid','geom_type','geom_size','geom_pos','geom_quat','geom_contype','geom_conaffinity',
        'geom_friction','geom_solref','geom_solimp','geom_margin','body_mass','body_inertia','body_ipos','body_iquat',
        'jnt_range','jnt_stiffness','dof_damping','dof_frictionloss','actuator_ctrlrange','actuator_forcerange',
        'actuator_gear','mesh_vert','mesh_face','pair_geom1','pair_geom2','pair_friction','pair_solref','pair_solimp']
    preserved={key:bool(np.array_equal(getattr(before,key),getattr(after,key))) for key in fields}
    if not all(preserved.values()):raise ValueError('Idle-pen sleep changed physical parameters')
    tree_id=int(after.body_treeid[after.body('vacuum_pen').id])
    changed=set(map(int,np.flatnonzero(before.tree_sleep_policy!=after.tree_sleep_policy)))
    expected={tree_id} if before.tree_sleep_policy[tree_id]!=int(mujoco.mjtSleepPolicy.mjSLEEP_ALLOWED) else set()
    if changed!=expected or after.tree_sleep_policy[tree_id]!=int(mujoco.mjtSleepPolicy.mjSLEEP_ALLOWED):
        raise ValueError('Unexpected native sleep eligibility change')
    return dict(scope=__doc__,source_world_sha256=digest,world_sha256=sha(path),body='vacuum_pen',
        changed_trees=sorted(changed),compiled_preservation=preserved,sleep_tolerance=float(after.opt.sleep_tolerance),
        runtime_sleep_wake_commands=False,collision_pairs_removed=False,qualification_transfer_allowed=False)
