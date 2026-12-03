"""Build a review-only, visibly clamped coupon carrier and protective rest.

This is an authored robot-laboratory fixture, not a PIKE product or apparatus
reported by the paper. The unchanged copper/paint meshes are preassembled in
visible opposed rim clips. Rigid clamping is an explicit preparation assumption,
not a runtime grasp attachment. The selected demo scene is not changed.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
import trimesh

from device_contact_scope import sha
from build_tool_station import numbers,absolve_assets


def sector(inner,outer,z0,z1,a0,a1):
    angles=np.linspace(a0,a1,5);vertices=[]
    for z in [z0,z1]:
        for r in [inner,outer]:
            vertices.extend([[r*np.cos(a),r*np.sin(a),z] for a in angles])
    # Each <=22.5 degree convex cell conservatively fills its own annular
    # chord only. The complete central aperture remains empty.
    return trimesh.convex.convex_hull(np.asarray(vertices))


def ring(inner,outer,z0,z1,count=16):
    return [sector(inner,outer,z0,z1,2*np.pi*i/count,2*np.pi*(i+1)/count) for i in range(count)]


def add_mass(parts,initial_mass,initial_center,initial_inertia):
    terms=[(initial_mass,initial_center,initial_inertia)] if initial_mass else []
    for mesh,density in parts:
        terms.append((mesh.volume*density,mesh.center_mass,mesh.moment_inertia*density))
    mass=sum(x[0] for x in terms);center=sum(w*c for w,c,_ in terms)/mass
    inertia=sum(I+w*(np.dot(c-center,c-center)*np.eye(3)-np.outer(c-center,c-center)) for w,c,I in terms)
    return mass,center,inertia


def inertial(body,mass,center,inertia):
    previous=body.find('inertial')
    if previous is not None:body.remove(previous)
    ET.SubElement(body,'inertial',mass=str(mass),pos=numbers(center),
        fullinertia=numbers([inertia[0,0],inertia[1,1],inertia[2,2],inertia[0,1],inertia[0,2],inertia[1,2]]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    source=a.scene.resolve();out=a.output.resolve();b=json.loads((source/'binding.json').read_text())
    assert b['world_sha256']==sha(source/'world.xml') and not b['collision_plugins']
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((source/'initial_state.json').read_text());d.qpos[:]=initial['qpos'];mujoco.mj_forward(m,d)
    out.mkdir(parents=True,exist_ok=False);(out/'meshes').mkdir()
    xml=ET.parse(source/'world.xml');root=xml.getroot();absolve_assets(root,source/'world.xml')
    body=root.find(".//body[@name='optical_witness_white']");original_geoms=deepcopy(list(body.findall('geom')))
    carrier=[]
    for i,mesh in enumerate(ring(.024,.026,.0069,.0339)):carrier.append((f'carrier_grip_wall_{i:02}',mesh))
    for i,mesh in enumerate(ring(.0127,.026,.00025,.00105)):carrier.append((f'carrier_radial_support_{i:02}',mesh))
    for i,mesh in enumerate(ring(.024,.026,.00005,.0069)):carrier.append((f'carrier_port_foot_{i:02}',mesh))
    for i in range(3):
        angle=2*np.pi*i/3
        for label,z,h in [('lower',.00008,.00006),('upper',.00081,.0004)]:
            mesh=trimesh.creation.box([.0032,.0012,h]);mesh.apply_translation([.0127,0,z])
            mesh.apply_transform(trimesh.transformations.rotation_matrix(angle,[0,0,1]))
            carrier.append((f'carrier_visible_rim_clip_{i}_{label}',mesh))
        # A visible retaining bridge joins each opposed pair outside the
        # copper edge. Its screw is visual only; no screw dynamics are added.
        mesh=trimesh.creation.box([.0012,.0012,.001]);mesh.apply_translation([.014,0,.00055])
        mesh.apply_transform(trimesh.transformations.rotation_matrix(angle,[0,0,1]))
        carrier.append((f'carrier_retainer_bridge_{i}',mesh))
    rest=ring(.0235,.028,.001,.003)+[trimesh.creation.cylinder(radius=.028,height=.001,sections=64,transform=trimesh.transformations.translation_matrix([0,0,.0005]))]
    rows=[];visual=trimesh.Scene()
    def add(target,name,mesh,rgba,density):
        file=out/'meshes'/f'{name}.obj';mesh.export(file)
        ET.SubElement(root.find('asset'),'mesh',name=name,file=str(file))
        ET.SubElement(target,'geom',name=name,type='mesh',mesh=name,rgba=rgba,friction='.3 .002 .0001',
                      solref='.002 1',solimp='.99 .99 .0001',contype='1',conaffinity='1')
        copy=mesh.copy();copy.visual=trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
            baseColorFactor=[int(float(v)*255) for v in rgba.split()],metallicFactor=.8 if density==2700 else 0.,roughnessFactor=.35))
        visual.add_geometry(copy,node_name=name,geom_name=name)
        rows.append(dict(name=name,mesh_sha256=sha(file),density_kg_m3=density,dimension_evidence='authored_inference',
                         dynamic_role='external_handling_and_support',internal_mechanism_simulated=False))
    for name,mesh in carrier:add(body,name,mesh,'.55 .58 .60 1',2700.)
    old=m.body('optical_witness_white')
    # body_iquat is body-relative; global ximat would rotate the old tensor.
    from scipy.spatial.transform import Rotation
    R=Rotation.from_quat(old.iquat,scalar_first=True).as_matrix()
    mass,center,I=add_mass([(mesh,2700.) for _,mesh in carrier],float(old.mass[0]),old.ipos.copy(),R@np.diag(old.inertia)@R.T)
    inertial(body,mass,center,I)
    rest_body=ET.SubElement(root.find('worldbody'),'body',name='coupon_carrier_protective_rest',sleep='auto')
    ET.SubElement(rest_body,'freejoint',name='coupon_carrier_protective_rest_free')
    for i,mesh in enumerate(rest):add(rest_body,f'carrier_protective_rest_{i:02}',mesh,'.10 .12 .14 1',1400.)
    rm,rc,ri=add_mass([(mesh,1400.) for mesh in rest],0,None,None);inertial(rest_body,rm,rc,ri)
    ET.indent(root);xml.write(out/'world.xml',encoding='unicode')
    nm=mujoco.MjModel.from_xml_path(str(out/'world.xml'));nd=mujoco.MjData(nm)
    for j in range(m.njnt):
        name=m.joint(j).name;nd.joint(name).qpos[:]=d.joint(name).qpos;nd.joint(name).qvel[:]=d.joint(name).qvel
    # Authored preparation: a protective rest on the same materials bench,
    # moved inwards from the slide edge so its complete base is supported.
    bench=m.geom('lab_part_429').id;mid=int(m.geom_dataid[bench]);vertices=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
    vertices=vertices@d.geom_xmat[bench].reshape(3,3).T+d.geom_xpos[bench]
    rest_origin=np.array([vertices[:,0].min()+.035,d.body('materials_glass_slide').xpos[1],vertices[:,2].max()])
    nd.joint('coupon_carrier_protective_rest_free').qpos[:]=np.r_[rest_origin,[1.,0.,0.,0.]]
    nd.joint('optical_witness_white_free').qpos[:]=np.r_[rest_origin+[0,0,.003-.00005+.00001],[1.,0.,0.,0.]]
    mujoco.mj_forward(nm,nd)
    assert nm.nu==m.nu==43 and nm.neq==m.neq==0 and nm.nplugin==0
    assert all(ET.tostring(x)==ET.tostring(y) for x,y in zip(original_geoms,body.findall('geom')[:len(original_geoms)]))
    (out/'initial_state.json').write_text(json.dumps(dict(qpos=nd.qpos.tolist(),qvel=nd.qvel.tolist()),indent=2)+'\n')
    visual.export(out/'carrier_and_rest.glb')
    candidate=dict(scope=__doc__,paper_doi='10.1038/s41467-018-07293-9',
        manufacturer=None,commercial_model=None,authored_robot_fixture=True,reported_by_paper=False,
        source_scene_sha256=sha(source/'world.xml'),world_sha256=sha(out/'world.xml'),
        unchanged_copper_and_coating_geometries=True,carrier_outer_diameter_m=.052,
        carrier_height_m=.03385,carrier_with_coupon_mass_kg=mass,rest_mass_kg=rm,
        material_density_evidence='Inferred aluminium 2700 kg/m^3 and polymer 1400 kg/m^3; no manufacturer calibration',
        preparation_assumption='The prepared copper witness is mechanically retained by visible opposed clips on its unpainted rim before the robot episode.',
        robot_loading_or_clamping_credited=False,robot_grasp_attachments=False,
        task_change='Handle the visibly clamped specimen assembly instead of pinching bare foil with a tweezer; selected task is unchanged until this candidate is reviewed.',
        reference_geometry_basis='52 mm external grip diameter selected to reuse the demonstrated reference-holder hand workspace; custom interior differs and needs fresh qualification.',
        optical_clearance_basis='Existing 21.6 mm coating and 18 mm aperture unchanged. All new solid fixture material is outside 22.2 mm diameter.',
        source_resources=[dict(url='https://www.piketech.com/files/user-manuals/MidIntegratIRwDTGSManual.pdf',
            use='Original flat specimen port handling; does not document or endorse this carrier'),
            dict(url='https://doi.org/10.1038/s41467-018-07293-9',use='Paper identity; no claim this fixture appears in the publication')],
        parts=rows,source_sha256=sha(Path(__file__)),selected_for_demo=False,owner_accepted=False,
        physical_support_qualified=False,robot_manipulation_qualified=False,qualified_complete_experiment=False)
    (out/'candidate.json').write_text(json.dumps(candidate,indent=2)+'\n')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    print(json.dumps({k:candidate[k] for k in ['world_sha256','carrier_with_coupon_mass_kg','selected_for_demo','physical_support_qualified']}))


if __name__=='__main__':main()
