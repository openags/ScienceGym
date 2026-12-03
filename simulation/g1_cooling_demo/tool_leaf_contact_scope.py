"""Exclude contacts between subdivisions of the same continuous steel leaf.

The two tweezer leaves still collide with each other and with every original
external surface. This task-scoped approximation excludes a leaf folding onto
itself; it does not qualify arbitrary large deformation or hardware dynamics.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def bind(path):
    path=Path(path);before=mujoco.MjModel.from_xml_path(str(path));source=sha(path)
    if any(int(value)&~3 for value in np.r_[before.geom_contype,before.geom_conaffinity]):
        raise ValueError('Reserved leaf contact bits are already used')
    tree=ET.parse(path);groups={}
    for side,bit,other in [('negative',4,8),('positive',8,4)]:
        selected=[g for g in tree.findall('.//geom') if (g.get('name') or '').startswith(side+'_steel_arm_')]
        if len(selected)!=23:raise ValueError('Expected the original 23 segments per continuous leaf')
        groups[side]=[before.geom(g.get('name')).id for g in selected]
        for g in selected:
            i=before.geom(g.get('name')).id
            if before.geom_contype[i]!=1 or before.geom_conaffinity[i]!=1:
                raise ValueError('Unexpected original leaf contact mask')
            g.set('contype',str(bit));g.set('conaffinity',str(3|other))
    tree.write(path,encoding='unicode');after=mujoco.MjModel.from_xml_path(str(path))
    fields=['geom_bodyid','geom_type','geom_size','geom_pos','geom_quat','geom_friction','geom_solref','geom_solimp',
        'geom_margin','body_mass','body_inertia','body_ipos','body_iquat','jnt_range','jnt_stiffness','dof_damping',
        'dof_frictionloss','actuator_ctrlrange','actuator_forcerange','actuator_gear','mesh_vert','mesh_face',
        'pair_geom1','pair_geom2','pair_friction','pair_solref','pair_solimp']
    preserved={name:bool(np.array_equal(getattr(before,name),getattr(after,name))) for name in fields}
    if not all(preserved.values()):raise ValueError('Leaf scope changed physical geometry or parameters')
    changed=[]
    for side,ids in groups.items():
        for i in ids:
            old=(before.geom_contype[i]&before.geom_conaffinity)|(before.geom_contype&before.geom_conaffinity[i])
            new=(after.geom_contype[i]&after.geom_conaffinity)|(after.geom_contype&after.geom_conaffinity[i])
            different=np.flatnonzero((old!=0)!=(new!=0))
            if set(map(int,different))!=set(ids):
                raise ValueError('Contact filtering changed outside a continuous leaf')
            changed.extend((int(i),int(j)) for j in different if j>i)
    return dict(scope=__doc__,source_world_sha256=source,world_sha256=sha(path),
        geometry_mass_and_material_preservation=preserved,disabled_same_leaf_geom_pairs=len(changed),
        opposing_leaf_contacts_preserved=True,all_external_contact_permissions_preserved=True,
        large_self_folding_supported=False,physical_bounds_changed=False,qualification_transfer_allowed=False)
