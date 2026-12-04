"""Screen an ordinary sourced glass slide as a bare-coupon staging support.

Both slide and specimen are free rigid bodies on a work surface. No attachment
or custom robot fixture is introduced. The coupon placement and material/contact
parameters are explicit engineering inferences. Passing is component evidence,
not full tool/hand access, robot pickup, or an accepted laboratory revision.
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

from build_tool_station import absolve_assets, sha

ROOT=Path(__file__).resolve().parents[2]
SOURCE='https://www.fishersci.com/shop/products/fisherbrand-economy-plain-glass-microscope-slides/12550a3'


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('component',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--initial-gap',type=float,default=0.)
    a=p.parse_args();base,out=a.component.resolve(),a.output.resolve()
    if not 0<=a.initial_gap<=.00002:p.error('Initial supported clearance must be 0 to 20 micrometres')
    report=json.loads((base/'review.json').read_text());assert sha(base/'world.xml')==report['world_sha256']
    asset_dir=ROOT/'assets/fisherbrand_12550a3_v1';asset_dir.mkdir(exist_ok=True)
    size=np.array([.025,.075,.001]);density=2500.;mass=float(np.prod(size)*density)
    mesh=trimesh.creation.box(extents=size)
    mesh.visual=trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        name='plain_glass_inferred_appearance',baseColorFactor=[.82,.91,.93,.35],metallicFactor=0.,roughnessFactor=.12,alphaMode='BLEND'))
    if not (asset_dir/'source.json').exists():mesh.export(asset_dir/'slide.glb')
    metadata=dict(product='Fisherbrand Economy Plain Glass Microscope Slides',catalogue='12-550-A3',
        source_url=SOURCE,source_checked_date='2026-11-06',source_locator='Product option 75 x 25 mm; specification thickness 1 mm; glass; ground edges',
        dimensions_m=size.tolist(),manufacturer_cad=False,geometry='Original dimension-based box reconstruction',
        inferred=dict(density_kg_m3=density,friction=[.3,.002,.0001],visual_appearance='Unmeasured clear glass rendering',
            placement='Sample back on slide, rim overhang selected for tweezer access; not reported paper protocol'),
        commercial_geometry_rescaled=False,robot_specific_features=False,material_cleanliness_qualified=False,
        geometry_sha256=sha(asset_dir/'slide.glb'),asset_acceptance=False)
    if (asset_dir/'source.json').exists():
        if json.loads((asset_dir/'source.json').read_text()) != metadata:
            raise ValueError('Existing sourced slide asset changed')
    else:(asset_dir/'source.json').write_text(json.dumps(metadata,indent=2)+'\n')
    xml=ET.parse(base/'world.xml').getroot();absolve_assets(xml,base/'world.xml')
    world=xml.find('worldbody');tray=world.find("body[@name='carrier_tray']");world.remove(tray)
    for contact in list(xml.find('contact')):xml.find('contact').remove(contact)
    ET.SubElement(world,'geom',name='work_surface',type='plane',size='.2 .2 .01',
        friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',rgba='.2 .25 .28 1')
    slide=ET.SubElement(world,'body',name='ordinary_glass_slide')
    ET.SubElement(slide,'freejoint',name='ordinary_glass_slide_free')
    inertia=mass/12*np.array([size[1]**2+size[2]**2,size[0]**2+size[2]**2,size[0]**2+size[1]**2])
    ET.SubElement(slide,'inertial',pos='0 0 0',mass=str(mass),diaginertia=' '.join(map(str,inertia)))
    ET.SubElement(slide,'geom',name='glass_slide',type='box',size='.0125 .0375 .0005',
        friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',rgba='.82 .91 .93 .45')
    out.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'build_tool_station.py']:shutil.copyfile(Path(__file__).with_name(name),out/name)
    ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==0 and m.neq==0 and m.nq==14
    coupon_id=m.body('optical_witness_white').id;slide_id=m.body('ordinary_glass_slide').id
    rotation=Rotation.from_euler('x',np.pi);mujoco.mj_forward(m,d);points=[]
    for gid in np.flatnonzero(m.geom_bodyid==coupon_id):
        mid=int(m.geom_dataid[gid]);adr,n=m.mesh_vertadr[mid],m.mesh_vertnum[mid]
        v=m.mesh_vert[adr:adr+n].astype(float)@d.geom_xmat[gid].reshape(3,3).T+d.geom_xpos[gid];points.append(v)
    bottom=float((np.vstack(points)@rotation.as_matrix().T)[:,2].min())
    rows=[];traces={};probe=m.geom('lower_tip_envelope').id
    for x in [0.,.003,.005,.007]:
        mujoco.mj_resetData(m,d)
        d.joint('ordinary_glass_slide_free').qpos[:]=[0,0,.0005,1,0,0,0]
        d.joint('optical_witness_white_free').qpos[:]=np.r_[[x,0,.001+a.initial_gap-bottom],rotation.as_quat(scalar_first=True)]
        mujoco.mj_forward(m,d);initial=d.joint('optical_witness_white_free').qpos.copy()
        peak=0.;paint=set();tail_speed=[];trace=[];initial_pen=max([0.]+[-float(c.dist) for c in d.contact])
        for step in range(2000):
            mujoco.mj_step(m,d)
            for ci,c in enumerate(d.contact):
                if coupon_id not in m.geom_bodyid[c.geom]:continue
                peak=max(peak,-float(c.dist));force=np.zeros(6);mujoco.mj_contactForce(m,d,ci,force)
                if force[0]>.001 and any('paint' in m.geom(int(g)).name for g in c.geom):
                    paint.add(tuple(m.geom(int(g)).name for g in c.geom))
            if step%10==0:trace.append(np.r_[d.time,d.qpos,d.qvel])
            if d.time>.75:tail_speed.append(float(np.linalg.norm(d.joint('optical_witness_white_free').qvel[:3])))
        final=d.joint('optical_witness_white_free').qpos.copy()
        qdelta=Rotation.from_quat(final[3:],scalar_first=True)*rotation.inv()
        # This conservative lower-tip envelope is 0.5 mm thick and 1.5 mm wide.
        sample_back_z=final[2]+bottom
        m.geom_pos[probe]=[final[0]+.0125-.0008+.003175,final[1],sample_back_z-.00025-.00005]
        mujoco.mj_forward(m,d)
        clearance=min(mujoco.mj_geomDistance(m,d,probe,m.geom(name).id,.02,None) for name in ['glass_slide','work_surface'])
        checks=dict(no_initial_intersection=initial_pen<=1e-8,existing_coupon_contact_bound=peak<=.00002,
            coated_face_untouched=not paint,translation_stable=np.linalg.norm(final[:3]-initial[:3])<.00025,
            orientation_stable=qdelta.magnitude()<np.deg2rad(1),settled=max(tail_speed)<.005,
            lower_tip_envelope_clear=clearance>.0002,slide_stable=np.linalg.norm(d.body(slide_id).xpos[:2])<.00025,
            finite=bool(np.isfinite(d.qpos).all()),no_numerical_warnings=not np.any(d.warning.number))
        row=dict(center_offset_m=x,checks={k:bool(v) for k,v in checks.items()},passed=bool(all(checks.values())),
            maximum_coupon_penetration_m=peak,lower_tip_clearance_m=float(clearance),
            final_coupon_qpos=final.tolist(),final_slide_qpos=d.joint('ordinary_glass_slide_free').qpos.tolist(),
            translation_change_m=float(np.linalg.norm(final[:3]-initial[:3])),rotation_change_rad=float(qdelta.magnitude()))
        rows.append(row);traces[str(x)]=np.asarray(trace);print(json.dumps(row),flush=True)
    np.savez_compressed(out/'traces.npz',**traces)
    result=dict(scope=__doc__,source_component_sha256=sha(base/'world.xml'),asset_source_sha256=sha(asset_dir/'source.json'),
        world_sha256=sha(out/'world.xml'),builder_sha256=sha(__file__),trace_sha256=sha(out/'traces.npz'),
        rows=rows,passing_candidates=sum(r['passed'] for r in rows),source_url=SOURCE,initial_clearance_m=a.initial_gap,
        robotic_grasp_qualified=False,full_robot_and_tool_clearance_checked=False,full_scene_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
