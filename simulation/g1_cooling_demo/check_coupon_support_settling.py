"""Test the original coupon settling onto its original glass support geometry.

The component contains the unmodified specimen, two declared glass supports
and the underlying worktop. Initial gaps/tilts are explicit release hypotheses,
not states produced by the robot. No tool, hand, grasp or full release success
is claimed. This tests whether a proposed small release gap is mechanically
compatible with the existing contact limits before robot execution.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','recipe','output']:p.add_argument(name,type=Path)
    p.add_argument('--clearances',type=float,nargs='+',default=[.0001,.0003,.0006])
    p.add_argument('--tilts',type=float,nargs='+',default=[0.,.003])
    p.add_argument('--tilt-axis',choices=['x','y'],default='y')
    a=p.parse_args();contract=json.loads((a.source/'contract.json').read_text())
    assert contract['world_sha256']==sha(a.source/'world.xml')
    recipe=json.loads(a.recipe.read_text());normal=np.asarray(recipe['support_normal_work'])
    target=np.asarray(recipe['target_copper_paint_side_face_center_m'])-recipe['preplacement_clearance_m']*normal
    assert np.array_equal(normal,[0.,0.,1.])
    source=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));native=mujoco.MjData(source)
    native.qpos[:]=contract['initial_qpos'];mujoco.mj_forward(source,native)
    root=ET.parse(a.source/'world.xml').getroot();parents={child:parent for parent in root.iter() for child in parent}
    component=ET.Element('mujoco',model='original_coupon_glass_support_fixture')
    for tag in ['compiler','option','default']:
        for item in root.findall(tag):component.append(deepcopy(item))
    component.find('option').set('timestep','.0000125')
    component.find('option/flag').set('sleep','disable')
    assets=ET.SubElement(component,'asset');world=ET.SubElement(component,'worldbody')
    names=['staging_a_materials_glass_slide_contact','staging_b_materials_glass_slide_contact','lab_part_429']
    for name in names:
        original=root.find('.//geom[@name="'+name+'"]');parent=parents[original];assert parent.tag=='body'
        body=native.body(parent.get('name'))
        fixed=ET.SubElement(world,'body',name='fixture_'+name,pos=' '.join(map(str,body.xpos)),
            quat=' '.join(map(str,Rotation.from_matrix(body.xmat.reshape(3,3)).as_quat(scalar_first=True))))
        fixed.append(deepcopy(original))
    coupon=deepcopy(root.find('.//body[@name="optical_witness_white"]'));world.append(coupon)
    meshes={g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    for item in root.findall('asset/mesh'):
        if item.get('name') in meshes:assets.append(deepcopy(item))
    for geom in component.iter('geom'):geom.attrib.pop('material',None)
    a.output.mkdir(parents=True,exist_ok=False);file=a.output/'fixture.xml';ET.indent(component);ET.ElementTree(component).write(file,encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(file));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    checks={}
    for name in names:
        checks[name+'_world_geometry']=bool(np.allclose(d.geom(name).xpos,native.geom(name).xpos,rtol=0.,atol=1e-12)
            and np.allclose(d.geom(name).xmat,native.geom(name).xmat,rtol=0.,atol=1e-12))
    for geom in world.iter('geom'):
        name=geom.get('name');g=m.geom(name);original=source.geom(name)
        checks[name+'_contact_parameters']=all(np.array_equal(getattr(g,k),getattr(original,k))
            for k in ['size','friction','solref','solimp','contype','conaffinity','condim'])
    checks['specimen_mass_and_inertia']=all(np.array_equal(getattr(m.body('optical_witness_white'),k),getattr(source.body('optical_witness_white'),k))
        for k in ['mass','inertia','ipos','iquat'])
    if not all(checks.values()):raise ValueError('Original component parameters changed: '+str([k for k,v in checks.items() if not v]))
    vertices=NativeMountAudit(source)._local_vertices(source.geom('optical_copper_witness').id)
    face=vertices.mean(0);face[2]=vertices[:,2].min()
    paint=np.array([m.geom(g).name.startswith('optical_paint_coat') for g in range(m.ngeom)])
    supports={m.geom(n).id for n in names[:2]};reaction=np.zeros(6);records=[];traces={}
    if any(not np.isfinite(v) or not 0.<=v<=.001 for v in a.clearances):raise ValueError('Release gap outside local fixture range')
    if any(not np.isfinite(v) or abs(v)>.005 for v in a.tilts):raise ValueError('Release tilt outside local fixture range')
    for clearance in a.clearances:
        for tilt in a.tilts:
            d=mujoco.MjData(m);R=Rotation.from_euler(a.tilt_axis,tilt).as_matrix()
            initial_face=target+clearance*normal+np.array([0.,.0002,0.])
            d.joint('optical_witness_white_free').qpos[:]=np.r_[initial_face-R@face,Rotation.from_matrix(R).as_quat(scalar_first=True)]
            mujoco.mj_forward(m,d);maximum=0.;paint_hit=False;support_seconds=0.;rows=[];first_violation=None
            initial_penetration=max([max(0.,-float(ct.dist)) for ct in d.contact],default=0.)
            for ct in d.contact:
                if ct.dist<-.00002 and first_violation is None:
                    first_violation=dict(time_s=0.,parts=[m.geom(int(g)).name for g in ct.geom],penetration_m=-float(ct.dist),initial_state=True)
            maximum=initial_penetration
            for step in range(round(.6/m.opt.timestep)):
                mujoco.mj_step(m,d);loads={g:0. for g in supports}
                for ci,ct in enumerate(d.contact):
                    depth=max(0.,-float(ct.dist));maximum=max(maximum,depth)
                    if depth>.00002 and first_violation is None:
                        first_violation=dict(time_s=float(d.time-m.opt.timestep),parts=[m.geom(int(g)).name for g in ct.geom],penetration_m=depth)
                    if np.any(paint[ct.geom]) and ct.dist<=0.:paint_hit=True
                    mujoco.mj_contactForce(m,d,ci,reaction)
                    for g in set(map(int,ct.geom))&supports:loads[g]+=max(0.,float(reaction[0]))
                if d.time>=.1 and min(loads.values())>.001:support_seconds+=m.opt.timestep
                if step%80==0:rows.append(np.r_[d.time,d.qpos,d.qvel,maximum,*loads.values()])
                if np.any(d.warning.number) or not np.isfinite(d.qpos).all():raise RuntimeError('Native component warning')
            mujoco.mj_kinematics(m,d);body=d.body('optical_witness_white');final=body.xpos+body.xmat.reshape(3,3)@face
            error=float(np.linalg.norm(final-target));angle=float(np.arccos(np.clip(body.xmat[8],-1.,1.)))
            row=dict(initial_clearance_m=clearance,initial_tilt_rad=tilt,initial_lateral_offset_m=.0002,
                initial_tilt_axis=a.tilt_axis,initial_penetration_m=initial_penetration,
                maximum_penetration_m=maximum,first_original_bound_violation=first_violation,
                paint_contact=paint_hit,both_supports_loaded_in_final_half_second_s=support_seconds,
                final_face_position_error_m=error,final_face_angle_rad=angle,
                passed_component=first_violation is None and not paint_hit and support_seconds>=.5-2e-5 and error<.001 and angle<.03)
            records.append(row);traces[f'clearance_{clearance:.6f}_tilt_{tilt:.6f}']=np.asarray(rows)
            print(json.dumps(row),flush=True)
    np.savez_compressed(a.output/'traces.npz',**traces);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    review=dict(scope=__doc__,component_complete=True,unchanged_parameter_checks=checks,rows=records,
        source_world_sha256=sha(a.source/'world.xml'),source_recipe_sha256=sha(a.recipe),
        fixture_sha256=sha(file),traces_sha256=sha(a.output/'traces.npz'),source_sha256=sha(__file__),
        component_sleep_disabled_to_measure_settled_support_forces=True,production_sleep_settings_changed=False,
        original_limits_changed=False,robot_release_executed=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(review,indent=2)+'\n')


if __name__=='__main__':main()
