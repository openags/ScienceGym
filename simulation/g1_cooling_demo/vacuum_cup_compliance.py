"""Uncalibrated external cup flexure for contact development, not pump dynamics.

Two passive angular coordinates approximate small elastic cup deformation.
They are a contact-model hypothesis, not two claimed manufactured hinges.
The original contact rim, diameter, neutral appearance, total mass and finite
adhesion bound are retained. No contact exclusions or acceptance changes occur.
"""
import xml.etree.ElementTree as ET

import numpy as np


def add_cup_flexure(xml, axial=False):
    pen=xml.find(".//body[@name='vacuum_pen']");lip=pen.find("body[@name='vacuum_pen_lip']")
    if lip.find('joint') is not None:raise ValueError('Cup already has a motion model')
    root=pen.find('inertial');old_mass=float(root.get('mass'));old_com=np.fromstring(root.get('pos'),sep=' ')
    old_inertia=np.diag(np.fromstring(root.get('diaginertia'),sep=' '))
    cup_mass=.00025;cup_com=np.array([0.,0.,-.0284]);cup_inertia=np.diag([7.e-10,7.e-10,1.32e-9])
    def shift(mass,position):return mass*(position@position*np.eye(3)-np.outer(position,position))
    new_mass=old_mass-cup_mass;new_com=(old_mass*old_com-cup_mass*cup_com)/new_mass
    new_inertia=old_inertia+shift(old_mass,old_com)-cup_inertia-shift(cup_mass,cup_com)-shift(new_mass,new_com)
    assert np.all(np.linalg.eigvalsh(new_inertia)>0.) and np.max(abs(new_inertia-np.diag(np.diag(new_inertia))))<1e-16
    root.set('mass',str(new_mass));root.set('pos',' '.join(map(str,new_com)))
    root.set('diaginertia',' '.join(map(str,np.diag(new_inertia))))
    for name,axis in [('x','1 0 0'),('y','0 1 0')]:
        ET.SubElement(lip,'joint',name='vacuum_cup_flex_'+name,type='hinge',axis=axis,pos='0 0 .003',
            range='-.17 .17',stiffness='.0005',damping='.000003',frictionloss='0',armature='0')
    if axial:
        ET.SubElement(lip,'joint',name='vacuum_cup_compression',type='slide',axis='0 0 1',
            range='0 .0007',stiffness='100',damping='.1',frictionloss='0',armature='0',
            solreflimit='.0002 1',solimplimit='.9999 .9999 .00001')
        # Compliance is carried by the cup coordinates. Keep the numerical
        # copper contact rigid enough to enforce the unchanged 20 um bound.
        for index in range(8):
            ET.SubElement(xml.find('contact'),'pair',geom1='vacuum_pen_lip_'+str(index),
                geom2='optical_copper_witness',condim='3',friction='.5 .5 .001 .00001 .00001',
                solref='.0005 1',solimp='.9999 .9999 .00001')
    ET.SubElement(lip,'inertial',mass=str(cup_mass),pos='0 0 .0016',diaginertia='7e-10 7e-10 1.32e-9')
    skirt=pen.find("geom[@name='vacuum_pen_cup_skirt']");pen.remove(skirt)
    visual=ET.SubElement(lip,'body',name='vacuum_pen_cup_visual');skirt.set('pos','0 0 .0016');visual.append(skirt)
    return dict(scope=__doc__,angular_stiffness_nm_rad=.0005,angular_damping_nms_rad=.000003,
        angular_range_rad=[-.17,.17],moving_cup_mass_kg=cup_mass,
        neutral_total_mass_com_inertia_preserved=True,force_is_calibrated=False,
        physical_joint_count_claim=False,internal_device_mechanism_simulated=False,
        axial_compliance=axial,axial_stiffness_n_m=100. if axial else None,
        axial_damping_ns_m=.1 if axial else None,axial_range_m=[0.,.0007] if axial else None,
        rim_copper_numerical_contact=dict(solref=[.0005,1.],solimp=[.9999,.9999,.00001]) if axial else None)
