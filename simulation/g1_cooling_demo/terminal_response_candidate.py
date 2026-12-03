"""Revise only two existing tip/copper contact response time constants.

The explicitly declared candidate changes the uncalibrated contact model.
It preserves geometry, material friction, inertia, articulation, motors and
acceptance bounds. Earlier execution qualification cannot transfer to it.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def bind(source,target,time_constant):
    source=Path(source);target=Path(target)
    if source.resolve()==target.resolve():raise ValueError('A separate model file is required')
    if float(time_constant)!=.0001:raise ValueError('Only the explicitly screened 0.1 ms candidate is supported')
    original=mujoco.MjModel.from_xml_path(str(source));tree=ET.parse(source);changes=[]
    for side in ['negative','positive']:
        name='sample_response_'+side;pair=tree.find("contact/pair[@name='"+name+"']")
        if pair is None or {pair.get('geom1'),pair.get('geom2')}!={side+'_steel_arm_22','optical_copper_witness'}:
            raise ValueError('Missing original terminal response pair')
        values=pair.get('solref').split()
        if list(map(float,values))!=[.0002,1.]:raise ValueError('Expected the declared 0.2 ms source response')
        before=dict(pair.attrib);pair.set('solref',f'{float(time_constant):.17g} 1')
        changes.append(dict(name=name,before=before,after=dict(pair.attrib)))
    tree.write(target,encoding='unicode');candidate=mujoco.MjModel.from_xml_path(str(target))
    fields=['geom_bodyid','geom_type','geom_dataid','geom_pos','geom_quat','geom_size','geom_contype','geom_conaffinity',
        'geom_solref','geom_solimp','geom_friction','geom_margin','geom_gap','geom_rgba','body_mass','body_inertia',
        'body_ipos','body_iquat','jnt_type','jnt_bodyid','jnt_axis','jnt_range','jnt_stiffness','dof_damping','dof_frictionloss',
        'mesh_vert','mesh_face','mesh_pos','mesh_quat','actuator_ctrlrange','actuator_forcerange','actuator_gear',
        'actuator_trnid','pair_geom1','pair_geom2','pair_solimp','pair_friction','pair_margin','pair_gap','qpos0','tree_sleep_policy']
    preserved={key:bool(np.array_equal(getattr(original,key),getattr(candidate,key))) for key in fields}
    changed=set(map(int,np.flatnonzero(np.any(original.pair_solref!=candidate.pair_solref,axis=1))))
    wanted={candidate.pair(change['name']).id for change in changes}
    if not all(preserved.values()) or changed!=wanted:raise ValueError('Unexpected contact-candidate model change')
    return dict(scope=__doc__,source_world_sha256=sha(source),world_sha256=sha(target),
        time_constant_s=float(time_constant),changes=changes,compiled_preservation=preserved,
        physical_bounds_changed=False,hardware_calibrated=False,qualification_transferred=False)
