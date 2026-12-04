"""Preserve the cap's declared contact solver at the pointing-finger interface.

MuJoCo otherwise averages equal-priority finger and cap solver parameters,
making the 20 ms robot default dominate the 4 ms small-cap contact. These
explicit native pairs use the existing cap parameters, original mixed friction
and contact dimensions. This is an uncalibrated numerical approximation, not
a claim about the manufacturer's switch mechanics.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np


def bind(path):
    path = Path(path)
    model = mujoco.MjModel.from_xml_path(str(path))
    root = ET.parse(path)
    contact = root.getroot().find('contact')
    if contact is None:
        contact = ET.SubElement(root.getroot(), 'contact')
    finger_body = model.body('right_hand_index_1_link').id
    fingers = [g for g in range(model.ngeom) if model.geom_bodyid[g] == finger_body
               and (model.geom_contype[g] or model.geom_conaffinity[g])]
    if len(fingers) != 1:
        raise ValueError('Expected the unchanged official distal index collider')
    finger = fingers[0]
    added = []
    existing = {frozenset((p.get('geom1'), p.get('geom2'))) for p in contact.findall('pair')}
    for index in range(4):
        body = model.body('nicolet_key_'+str(index)).id
        caps = [g for g in range(model.ngeom) if model.geom_bodyid[g] == body
                and (model.geom_contype[g] or model.geom_conaffinity[g])]
        if len(caps) != 1:
            raise ValueError('Expected one original physical key cap')
        cap = caps[0]
        if model.geom_priority[cap] != model.geom_priority[finger]:
            raise ValueError('This revision requires equal original contact priorities')
        names = (model.geom(finger).name, model.geom(cap).name)
        if frozenset(names) in existing:
            raise ValueError('Do not replace an existing contact pair')
        friction = np.maximum(model.geom_friction[cap], model.geom_friction[finger])
        values = dict(name='ftir_index_key_'+str(index), geom1=names[0], geom2=names[1],
            condim=str(max(int(model.geom_condim[cap]), int(model.geom_condim[finger]))),
            friction=' '.join(map(str, friction[[0, 0, 1, 2, 2]])),
            solref=' '.join(map(str, model.geom_solref[cap])),
            solimp=' '.join(map(str, model.geom_solimp[cap])))
        ET.SubElement(contact, 'pair', **values)
        added.append(values)
    root.write(path, encoding='unicode')
    return dict(interfaces=added, inferred_uncalibrated_contact_parameters=True,
        basis=__doc__, source_geometry_mass_joints_actuators_unchanged=True,
        source_friction_and_contact_dimensions_preserved=True,
        source_cap_solver_parameters_preserved=True, acceptance_thresholds_unchanged=True)
