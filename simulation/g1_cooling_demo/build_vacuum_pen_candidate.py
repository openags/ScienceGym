"""Build a source-based Ideal-tek UVO draft for access and grasp development.

Only the published outer envelope and available cup diameter are dimensioned
facts. Detail positions, probe length, inertia and button travel are declared
reconstruction assumptions. This is neither manufacturer CAD nor an accepted
asset, and it does not replace the selected measurement scene.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import trimesh

from device_contact_scope import sha


def build(output):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    root=ET.Element('mujoco',model='idealtek_uvo_external_interface_draft')
    ET.SubElement(root,'compiler',angle='radian',autolimits='true')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic',impratio='100')
    assets=ET.SubElement(root,'asset')
    for name,rgba,metal in [('chrome','.65 .69 .73 1','1'),('rubber','.025 .03 .035 1','0')]:
        ET.SubElement(assets,'material',name='vacuum_pen_'+name,rgba=rgba,specular=metal,shininess='.65' if metal=='1' else '.1')
    world=ET.SubElement(root,'worldbody')
    body=ET.SubElement(world,'body',name='vacuum_pen')
    ET.SubElement(body,'freejoint',name='vacuum_pen_free')
    # Published 73 g is a set-level net mass. It is an explicitly conservative
    # development mass here, not a measured assembled-pen inertial model.
    mass=.0715;radius=.008;length=.152
    inertia=[mass*(3*radius**2+length**2)/12]*2+[mass*radius**2/2]
    ET.SubElement(body,'inertial',mass=str(mass),pos='0 0 .076',diaginertia=' '.join(map(str,inertia)))
    scene=trimesh.Scene();parts=[]
    def geom(parent,name,kind,size,pos,material,**attrs):
        node=ET.SubElement(parent,'geom',name='vacuum_pen_'+name,type=kind,
            size=' '.join(map(str,size)),pos=' '.join(map(str,pos)),material='vacuum_pen_'+material,
            mass='0',friction='.6 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',**attrs)
        if kind=='cylinder':mesh=trimesh.creation.cylinder(radius=size[0],height=2*size[1],sections=64)
        elif kind=='ellipsoid':
            mesh=trimesh.creation.icosphere(subdivisions=3,radius=1.);mesh.apply_scale(size)
        else:raise ValueError(kind)
        xyz=np.asarray(pos,dtype=float)
        if parent is not body:xyz+=np.fromstring(parent.get('pos','0 0 0'),sep=' ')
        mesh.apply_translation(xyz)
        color=[168,177,185,255] if material=='chrome' else [12,15,18,255]
        mesh.visual=trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            name=material,baseColorFactor=color,metallicFactor=.9 if material=='chrome' else 0.,
            roughnessFactor=.23 if material=='chrome' else .72))
        scene.add_geometry(mesh,node_name=node.get('name'),geom_name=node.get('name'))
        parts.append(dict(name=node.get('name'),role='external_contact',body=parent.get('name')))
        return node
    geom(body,'barrel','cylinder',[.0073,.0675],[0,0,.0805],'chrome')
    geom(body,'front_collar','cylinder',[.0075,.004],[0,0,.009],'rubber')
    geom(body,'nozzle','cylinder',[.002,.0025],[0,0,.0025],'rubber')
    for i,z in enumerate([.020,.026,.032,.144,.148]):
        geom(body,f'grip_ring_{i}','cylinder',[.008,.0008],[0,0,z],'rubber')
    geom(body,'end_cap','cylinder',[.0074,.002],[0,0,.150],'chrome')
    geom(body,'luer_seat','cylinder',[.0031,.004],[0,0,-.004],'chrome')
    geom(body,'straight_probe','cylinder',[.0009,.009],[0,0,-.017],'chrome')
    # Inferred cup profile; its published 6.5 mm lip is not the previously
    # tested Virtual Industries V9025 cup and needs separate contact evidence.
    geom(body,'cup_neck','cylinder',[.0015,.0015],[0,0,-.0265],'rubber')
    geom(body,'cup_skirt','ellipsoid',[.00325,.00325,.0016],[0,0,-.0284],'rubber',contype='0',conaffinity='0')
    lip=ET.SubElement(body,'body',name='vacuum_pen_lip',pos='0 0 -.030')
    for i in range(8):
        angle=2*np.pi*i/8
        ET.SubElement(lip,'geom',name=f'vacuum_pen_lip_{i}',type='sphere',size='.0003',
            pos=' '.join(map(str,[.00295*np.cos(angle),.00295*np.sin(angle),.0003])),
            mass='0',material='vacuum_pen_rubber',friction='.5 .001 .00001',
            solref='.002 1',solimp='.99 .99 .0001',margin='0',gap='0')
    geom(body,'button_base','ellipsoid',[.002,.0045,.007],[.008,0,.061],'rubber')
    button=ET.SubElement(body,'body',name='vacuum_pen_button',pos='.015 0 .061')
    ET.SubElement(button,'joint',name='vacuum_pen_button_slide',type='slide',axis='1 0 0',
        range='-.0025 0',stiffness='150',springref='0',damping='.03',frictionloss='.02')
    ET.SubElement(button,'inertial',mass='.0015',pos='0 0 0',diaginertia='3e-8 3e-8 3e-8')
    geom(button,'button_cap','ellipsoid',[.001,.006,.008],[0,0,0],'rubber')
    actuator=ET.SubElement(root,'actuator')
    ET.SubElement(actuator,'adhesion',name='vacuum_pen_suction',body='vacuum_pen_lip',gain='.08',ctrlrange='0 1')
    sensor=ET.SubElement(root,'sensor')
    ET.SubElement(sensor,'jointpos',name='vacuum_pen_button_position',joint='vacuum_pen_button_slide')
    ET.indent(root);ET.ElementTree(root).write(output/'model.xml',encoding='unicode')
    scene.export(output/'tool.glb');(output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    source=dict(scope=__doc__,manufacturer='Ideal-tek',model='UVO0000000.00 / Vampire Classic',
        paper_reported=False,robot_handling_reconstruction=True,asset_acceptance=False,
        manufacturer_cad=False,selected_for_demo=False,physical_grasp_qualified=False,
        references=[dict(url='https://www.ideal-tek.com/scheda.php?c=Vacuum+Tools&f=1&idp=4480&l=3&m=2',
            locator='Product dimensions, net set weight and included straight needle / 6.5 mm cup',type='manufacturer_product'),
            dict(local_reference='/tmp/sciencegym-vacuum-tool/UVO0000000.00.pdf',
                locator='Page 1, product photograph and 152 x 16 x 24 mm envelope',
                inspected=True,redistributed=False,type='manufacturer_datasheet')],
        resource_search=dict(date='2026-11-07',queries=['site:ideal-tek.com UVO0000000 STEP',
            'site:ideal-tek.com UVO0000000 instructions'],reusable_cad_found=False,
            multiview_dimensioned_drawing_found=False),
        specified=dict(product_oal_m=.152,width_m=.016,height_m=.024,cup_lip_diameter_m=.0065,set_net_mass_kg=.073),
        inferred=dict(envelope_interpretation='152 mm pen body excludes the separately pictured probe and cup',
            component_positions='Visual estimates from the inspected oblique manufacturer photograph',
            assembled_tool_span_m=.182,straight_probe_span_m=.026,button_center_from_nose_m=.061,
            button_travel_m=.0025,button_spring_n_m=150.,button_friction_n=.02,
            mass_kg=.073,mass_basis='Published set net mass used as an uncalibrated conservative candidate',
            inertia='Uniform barrel approximation, no internal mechanisms',suction_limit_n=.08,
            suction_limit_is_measured=False,operating_sequence='Press, contact, release to hold; press through withdrawal to release. Inferred for this model; exact UVO manual not obtained.'),
        cup_collision='Eight contact lip spheres; skirt visualization only; no long-range attraction',
        collision_internals=0,parts=parts,
        omitted_details=['Engraved lettering','Internal pump','Unseen rear details','Separate storage tube and unused tips'],
        unresolved=['Exact assembled dimensions with needle','Separate pen mass and inertia','Button travel/force',
                    'Exact operating manual','Rear/side source comparison','Native hand grasp and button operation',
                    'Full-room port access and specimen transfer'],
        source_sha256=sha(output/Path(__file__).name),model_sha256=sha(output/'model.xml'),geometry_sha256=sha(output/'tool.glb'))
    reference=Path(source['references'][1]['local_reference'])
    if reference.exists():source['references'][1]['sha256']=sha(reference)
    (output/'source.json').write_text(json.dumps(source,indent=2)+'\n')
    print(json.dumps(dict(output=str(output),model_sha256=source['model_sha256'],asset_acceptance=False)),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    build(parser.parse_args().output)
