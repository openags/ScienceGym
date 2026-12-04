"""Build passive contact retention for the existing inferred optical holder.

The preassembled annulus, clips and screws are one rigid bolted assembly; the
coupon is an independent free body retained only by surface contacts. This
candidate uses the existing source solids, not a robot-specific attachment.
Clip tightening and coupon fabrication are initial conditions, not robot work.
It cannot confer commercial-device accuracy or manipulation qualification.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from build_tool_station import absolve_assets, free_pose, numbers, sha
from build_bare_optical_coupon import source_part
from convex_cells import decompose

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('coupon_component',type=Path);parser.add_argument('output',type=Path)
    a=parser.parse_args();base=a.coupon_component.resolve();out=a.output.resolve()
    review=json.loads((base/'review.json').read_text())
    assert review['passed_component_support'] and sha(base/'world.xml')==review['world_sha256']
    asset=ROOT/'assets/cooling_optical_specimens_v1'
    manifest=json.loads((asset/'manifest.json').read_text())
    source=asset/'witness_white.glb'
    assert sha(source)==next(v['sha256'] for v in manifest['assets'] if v['id']=='optical_witness_white')
    scene=trimesh.load(source,force='scene',process=False)
    names=['annular_carrier',*[f'spring_clip_{n}' for n in [0,120,240]],*[f'retainer_screw_{n}' for n in [0,120,240]]]
    out.mkdir(parents=True,exist_ok=False)
    for name in ['build_retained_optical_coupon.py','build_bare_optical_coupon.py','convex_cells.py','build_tool_station.py']:
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    xml=ET.parse(base/'world.xml').getroot();absolve_assets(xml,base/'world.xml')
    xml.find('option').set('timestep','.0005')
    world=xml.find('worldbody');coupon=deepcopy(world.find("body[@name='optical_witness_white']"))
    for child in list(world):world.remove(child)
    ET.SubElement(world,'light',pos='.1 -.1 .3',dir='0 0 -1')
    ET.SubElement(world,'geom',name='ordinary_support_plane',type='plane',size='.1 .1 .01',
        friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',rgba='.3 .35 .4 1')
    holder=ET.SubElement(world,'body',name='optical_witness_holder')
    ET.SubElement(holder,'freejoint',name='optical_witness_holder_free')
    meshes={};massparts=[];parts=[]
    for name in names:
        mesh=source_part(scene,name);meshes[name]=mesh
        density=2700. if name=='annular_carrier' else 8000.
        mass=mesh.volume*density
        massparts.append((mass,mesh.center_mass,mesh.moment_inertia*density))
        path=out/(name+'.obj');path.write_text(trimesh.exchange.obj.export_obj(mesh,digits=17))
        ET.SubElement(xml.find('asset'),'mesh',name=name,file=str(path))
        ET.SubElement(holder,'geom',name=name+'_visual',type='mesh',mesh=name,group='2',
            contype='0',conaffinity='0',rgba='.35 .38 .42 1')
        # The default absolute merge allowance is too large relative to tiny
        # screw-head sectors. Tighten it without relaxing the final solid-volume
        # check or filling the screwdriver slot.
        cells=decompose(mesh,merge_absolute_tolerance=1e-20)
        for index,cell in enumerate(cells):
            key=f'{name}_contact_{index:03d}';file=out/(key+'.obj')
            file.write_text(trimesh.exchange.obj.export_obj(cell,digits=17))
            ET.SubElement(xml.find('asset'),'mesh',name=key,file=str(file),inertia='shell')
            ET.SubElement(holder,'geom',name=key,type='mesh',mesh=key,group='3',
                friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001')
        parts.append(dict(name=name,density_kg_m3=density,mass_kg=float(mass),cells=len(cells),
            original_volume_m3=float(mesh.volume),cell_volume_m3=float(sum(c.volume for c in cells))))
        print('retention_part',name,'cells',len(cells),flush=True)
    mass=sum(v[0] for v in massparts);center=sum(m*c for m,c,I in massparts)/mass
    inertia=sum(I+m*(np.dot(c-center,c-center)*np.eye(3)-np.outer(c-center,c-center)) for m,c,I in massparts)
    ET.SubElement(holder,'inertial',mass=str(mass),pos=numbers(center),fullinertia=numbers(
        [inertia[0,0],inertia[1,1],inertia[2,2],inertia[0,1],inertia[0,2],inertia[1,2]]))
    world.append(coupon)
    ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    if m.nu or m.neq or m.njnt!=2:raise ValueError('Retention must have exactly two free bodies and no attachment constraints')
    all_vertices=np.vstack([v.vertices for v in meshes.values()]);trials=[];traces={}
    for angle in [0.,90.,180.]:
        d=mujoco.MjData(m);rotation=Rotation.from_euler('x',angle,degrees=True).as_matrix()
        T=np.eye(4);T[:3,:3]=rotation;T[2,3]=.002-np.min((all_vertices@rotation.T)[:,2])
        for name in ['optical_witness_holder_free','optical_witness_white_free']:d.joint(name).qpos[:]=free_pose(T)
        mujoco.mj_forward(m,d)
        initial_relative=d.body('optical_witness_white').xpos-d.body('optical_witness_holder').xpos
        rows=[];peak_pen=0.;paint_contacts=set();max_relative=0.;max_tail_speed=0.
        holder_id=m.body('optical_witness_holder').id;coupon_id=m.body('optical_witness_white').id
        for index in range(round(1./m.opt.timestep)):
            mujoco.mj_step(m,d)
            for ci,c in enumerate(d.contact):
                if coupon_id not in m.geom_bodyid[c.geom]:continue
                peak_pen=max(peak_pen,max(0.,-float(c.dist)))
                force=np.zeros(6);mujoco.mj_contactForce(m,d,ci,force)
                if force[0]>1e-6 and any('paint' in m.geom(int(g)).name for g in c.geom):
                    paint_contacts.add(tuple(m.geom(int(g)).name for g in c.geom))
            relative=d.body('optical_witness_white').xpos-d.body('optical_witness_holder').xpos
            max_relative=max(max_relative,float(np.linalg.norm(relative-initial_relative)))
            if d.time>.75:max_tail_speed=max(max_tail_speed,float(np.max(abs(d.qvel))))
            if index%10==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
        checks=dict(no_external_forces=not (np.any(d.xfrc_applied) or np.any(d.qfrc_applied)),
            no_numerical_warnings=not np.any(d.warning.number),
            no_painted_face_contact=not paint_contacts,penetration_within_20_um=peak_pen<=.00002,
            retained_relative_translation=max_relative<.0003,settled=max_tail_speed<.02)
        trials.append(dict(initial_rotation_x_deg=angle,checks=checks,passed=all(checks.values()),
            maximum_coupon_penetration_m=peak_pen,maximum_relative_translation_m=max_relative,
            maximum_tail_generalized_speed=max_tail_speed,painted_face_contacts=sorted(paint_contacts)))
        traces[str(int(angle))]=np.asarray(rows);print(json.dumps(trials[-1]),flush=True)
    np.savez_compressed(out/'traces.npz',**traces)
    report=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_specimen_sha256=sha(source),
        source_manifest_sha256=sha(asset/'manifest.json'),source_component_review_sha256=sha(base/'review.json'),
        inferred_density_assembly_and_contact_parameters=True,parts=parts,trials=trials,
        passed_passive_retention=all(v['passed'] for v in trials),
        source_hashes={p.name:sha(p) for p in out.glob('*.py')},trace_sha256=sha(out/'traces.npz'),
        runtime_attachment_equalities=0,tool_attachment_present=False,robot_handling_qualified=False,
        fabrication_and_clip_installation_executed=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
