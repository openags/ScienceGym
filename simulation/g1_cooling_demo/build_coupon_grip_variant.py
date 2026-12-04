"""Author an explicit masked-rim preparation candidate for the inferred witness.

The paper does not specify this witness's dimensions or masked rim. Copper
diameter/thickness and coating thickness are retained; a 20 mm painted disk
covers the 18 mm accessory aperture while leaving a 2.5 mm handling rim.
This is a new specimen-preparation assumption, never a successful robot action.
"""
from copy import deepcopy
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import ConvexHull
import trimesh

from build_tool_station import numbers,absolve_assets
from check_coupon_tool_access import mesh_at
from check_measurement_reach import body_pose
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();source,out=a.scene.resolve(),a.output.resolve()
    b=json.loads((source/'binding.json').read_text());initial=json.loads((source/'initial_state.json').read_text())
    assert sha(source/'world.xml')==b['world_sha256'] and sha(source/'initial_state.json')==b['initial_state_sha256']
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(old)
    od.qpos[:]=initial['qpos'];mujoco.mj_forward(old,od)
    body=old.body('optical_witness_white').id;to_body=np.linalg.inv(body_pose(od,body))
    parts=['optical_copper_witness']+['optical_paint_coat_'+str(i) for i in range(1,4)]
    original={name:mesh_at(old,od,old.geom(name).id).apply_transform(to_body) for name in parts}
    inferred_density={name:8960. if 'copper' in name else 1200. for name in parts}
    if not np.isclose(sum(mesh.volume*inferred_density[n] for n,mesh in original.items()),old.body_mass[body],rtol=2e-6):
        raise ValueError('Source inferred densities do not reconstruct the original mass')
    old_radius=max(np.linalg.norm(original[parts[1]].vertices[:,:2],axis=1));scale=.010/old_radius
    xml=ET.parse(source/'world.xml').getroot();absolve_assets(xml,source/'world.xml')
    for name in parts[1:]:
        geom=xml.find(".//geom[@name='"+name+"']");asset=xml.find("asset/mesh[@name='"+geom.get('mesh')+"']")
        previous=np.fromstring(asset.get('scale','1 1 1'),sep=' ')
        asset.set('scale',numbers(previous*[scale,scale,1]))
    out.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'check_coupon_tool_access.py','check_measurement_reach.py']:
        shutil.copyfile(HERE/name,out/name)
    ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=initial['qpos'];mujoco.mj_forward(m,d)
    transform=np.linalg.inv(body_pose(d,m.body('optical_witness_white').id))
    meshes={name:mesh_at(m,d,m.geom(name).id).apply_transform(transform) for name in parts}
    rows=[(mesh.volume*inferred_density[name],mesh.center_mass,mesh.moment_inertia*inferred_density[name]) for name,mesh in meshes.items()]
    mass=sum(r[0] for r in rows);center=sum(w*c for w,c,I in rows)/mass
    inertia=sum(I+w*(np.dot(c-center,c-center)*np.eye(3)-np.outer(c-center,c-center)) for w,c,I in rows)
    node=xml.find(".//body[@name='optical_witness_white']/inertial")
    node.attrib.clear();node.set('mass',str(mass));node.set('pos',numbers(center))
    node.set('fullinertia',numbers([inertia[0,0],inertia[1,1],inertia[2,2],inertia[0,1],inertia[0,2],inertia[1,2]]))
    ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    planes=ConvexHull(meshes[parts[1]].vertices[:,:2]).equations
    paint_inradius=float(np.min(-planes[:,2]/np.linalg.norm(planes[:,:2],axis=1)))
    if paint_inradius<.0095:raise ValueError('Paint must cover the aperture with the declared alignment allowance')
    visual=trimesh.Scene()
    for name,mesh in meshes.items():
        mesh.visual.face_colors=[166,77,31,255] if 'copper' in name else [194,191,179,255]
        visual.add_geometry(mesh,geom_name=name,node_name=name)
    visual.export(out/'witness_white_mask20mm.glb')
    preparation=dict(scope=__doc__,reported_by_paper=False,paper_doi='10.1038/s41467-018-07293-9',
        copper_diameter_m=.025,copper_thickness_m=.0005,paint_layers=3,paint_layer_thickness_m=.00002,
        previous_paint_diameter_m=float(old_radius*2),paint_diameter_m=.020,nominal_uncoated_rim_m=.0025,
        source_aperture_diameter_m=.018,aperture_source='assets/pike_integratir_dtgs_v1: manufacturer-specified 18 mm sample port',
        painted_polygon_inradius_m=paint_inradius,center_alignment_allowance_m=.0005,
        source_model_sha256=b['world_sha256'],mass_kg=float(mass),inferred_densities_kg_m3=inferred_density,
        body_inertia_recomputed=True,friction_or_contact_acceptance_changed=False,
        mask_preparation_is_initial_condition=True,robot_fabrication_credited=False,
        robot_handling_qualified=False,selected_for_delivered_demo=False)
    (out/'specimen_preparation.json').write_text(json.dumps(preparation,indent=2)+'\n')
    shutil.copyfile(source/'initial_state.json',out/'initial_state.json')
    result=deepcopy(b);result.update(upstream_scene=str(source),upstream_binding_sha256=sha(source/'binding.json'),
        world_sha256=sha(out/'world.xml'),builder_sha256=sha(__file__),
        specimen_preparation_sha256=sha(out/'specimen_preparation.json'),specimen_preparation=preparation,
        passed_initial_support_clearance=False,fresh_geometry_and_support_check_required=True,
        dynamic_specimen_pickup_qualified=False)
    (out/'binding.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(world_sha256=result['world_sha256'],paint_diameter_m=.020,paint_inradius_m=paint_inradius,mass_kg=mass)))


if __name__=='__main__':main()
