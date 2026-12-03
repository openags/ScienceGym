"""Enable native contact-wake sleeping for the four passive FTIR keys.

Only the idle keys' sleep eligibility changes. Their geometry, mass, spring,
friction, travel and contacts remain unchanged. Native contact wakes each key;
there is no scripted wake, motion, contact suppression or controller truth input.
Fresh execution and independent replay are required for every candidate run.
"""
import hashlib
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bind(path):
    path=Path(path)
    before=mujoco.MjModel.from_xml_path(str(path))
    assert before.opt.enableflags & mujoco.mjtEnableBit.mjENBL_SLEEP
    source_sha=sha(path);tree=ET.parse(path);names=['nicolet_key_'+str(i) for i in range(4)]
    for name in names:
        body=tree.find(f".//body[@name='{name}']")
        if body is None:raise ValueError('Missing passive key: '+name)
        body.set('sleep','allowed')
    tree.write(path,encoding='unicode')
    after=mujoco.MjModel.from_xml_path(str(path))
    fields=['geom_bodyid','geom_type','geom_size','geom_pos','geom_quat','geom_contype','geom_conaffinity',
        'geom_friction','geom_solref','geom_solimp','geom_margin','body_mass','body_inertia','body_ipos','body_iquat',
        'jnt_range','jnt_stiffness','dof_damping','dof_frictionloss','actuator_ctrlrange','actuator_gear','mesh_vert','mesh_face']
    preserved={key:bool(np.array_equal(getattr(before,key),getattr(after,key))) for key in fields}
    assert all(preserved.values())
    changed=np.flatnonzero(before.tree_sleep_policy!=after.tree_sleep_policy)
    expected={int(after.body_treeid[after.body(name).id]) for name in names}
    allowed=int(mujoco.mjtSleepPolicy.mjSLEEP_ALLOWED)
    assert all(after.tree_sleep_policy[i]==allowed for i in expected)
    assert set(map(int,changed))=={i for i in expected if before.tree_sleep_policy[i]!=allowed}
    return dict(scope=__doc__,source_model_sha256=source_sha,model_sha256=sha(path),
        selected_bodies=names,changed_trees=list(map(int,changed)),compiled_preservation=preserved,sleep_tolerance=float(after.opt.sleep_tolerance),
        qualification_transfer_allowed=False,acceptance_modified=False)
