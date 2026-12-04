"""Review candidate: park the pen upright in a visible, freely supported bored rest.

The rest is an explicitly authored laboratory part, not manufacturer equipment
or paper-reported apparatus. Only the added pen's initial pose changes; all
original robot, instrument, specimen, slide and reference states are preserved.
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

SOURCE_BYTES=Path(__file__).read_bytes()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','support_recipe','output']:p.add_argument(name,type=Path)
    a=p.parse_args();out=a.output;out.mkdir(parents=True,exist_ok=False)
    old_review=json.loads((a.source/'review.json').read_text())
    assert sha(a.source/'world.xml')==old_review['world_sha256']
    old=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));od=mujoco.MjData(old)
    state=json.loads((a.source/'initial_state.json').read_text());od.qpos[:]=state['qpos'];od.qvel[:]=state['qvel']
    recipe=ET.parse(a.support_recipe/'world.xml').getroot()
    recipe_review=json.loads((a.support_recipe/'review.json').read_text())
    dimensions=recipe_review['authored_ring_support'];assert dimensions['enabled']
    inner=float(dimensions['inner_radius_m']);outer=float(dimensions['outer_radius_m']);height=float(dimensions['height_m'])
    density=7850.;rest_mass=.5*16*np.sin(2*np.pi/16)*(outer**2-inner**2)*height*density
    lateral_inertia=rest_mass*(3*(outer**2+inner**2)+height**2)/12
    axial_inertia=rest_mass*(outer**2+inner**2)/2
    meshes=[deepcopy(n) for n in recipe.findall('asset/mesh') if n.get('name','').startswith('authored_support_')]
    geoms=[deepcopy(n) for n in recipe.findall('worldbody/geom') if n.get('name','').startswith('authored_support_')]
    assert len(meshes)==len(geoms)==16
    for n in meshes:n.set('name',n.get('name').replace('authored_support_','pen_rest_wedge_'))
    for n in geoms:
        n.set('name',n.get('name').replace('authored_support_','pen_rest_wedge_'))
        n.set('mesh',n.get('mesh').replace('authored_support_','pen_rest_wedge_'))
        n.set('rgba','.52 .55 .58 1');n.set('density','7850')
    # A new authored apparatus placement; no execution teleports an object.
    origin=np.array([6.27,.20,.885]);quat=Rotation.from_euler('z',-90,degrees=True).as_quat(scalar_first=True)
    def add_rest(xml):
        for n in meshes:xml.find('asset').append(deepcopy(n))
        body=ET.SubElement(xml.find('worldbody'),'body',name='pen_parking_rest',pos=' '.join(map(str,origin)))
        ET.SubElement(body,'freejoint',name='pen_parking_rest_free')
        ET.SubElement(body,'inertial',pos='0 0 -.015005',mass=str(rest_mass),
            diaginertia=' '.join(map(str,[lateral_inertia,lateral_inertia,axial_inertia])))
        for n in geoms:body.append(deepcopy(n))
        for n in geoms:
            ET.SubElement(xml.find('contact'),'pair',name='rest_bench_'+n.get('name'),
                geom1=n.get('name'),geom2='lab_part_429',condim='3',friction='.5 .5 .002 .0001 .0001',
                solref='.001 1',solimp='.9999 .9999 .00001')
        return xml
    xml=add_rest(ET.parse(a.source/'world.xml').getroot())
    fixture=add_rest(ET.parse(a.source/'passive_support_fixture.xml').getroot())
    # Keep the two new stacked bodies awake in the support measurement only.
    # Automatic sleep otherwise removes the very contact forces being counted.
    # The full candidate retains its original automatic sleeping policy.
    for name in ['vacuum_pen','pen_parking_rest']:
        fixture.find(f".//body[@name='{name}']").set('sleep','never')
    for tree,name in [(xml,'world.xml'),(fixture,'passive_support_fixture.xml')]:
        ET.indent(tree);ET.ElementTree(tree).write(out/name,encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    for j in range(old.njnt):
        name=old.joint(j).name;d.joint(name).qpos[:]=od.joint(name).qpos;d.joint(name).qvel[:]=od.joint(name).qvel
    d.joint('vacuum_pen_free').qpos[:]=np.r_[origin,quat];d.joint('vacuum_pen_free').qvel[:]=0.
    d.joint('pen_parking_rest_free').qpos[:]=np.r_[origin,1.,0.,0.,0.]
    mujoco.mj_forward(m,d)
    preserved=all(np.array_equal(od.joint(j).qpos,d.joint(old.joint(j).name).qpos) and
        np.array_equal(od.joint(j).qvel,d.joint(old.joint(j).name).qvel)
        for j in range(old.njnt) if old.joint(j).name!='vacuum_pen_free')
    initial=dict(qpos=d.qpos.tolist(),qvel=d.qvel.tolist(),authored_initial_condition=True,
        explicitly_relocated_added_object='vacuum_pen',original_sample_unchanged=True,
        apparatus_preparation_executed=False,owner_accepted=False)
    (out/'initial_state.json').write_text(json.dumps(initial,indent=2)+'\n')
    items=[*old_review['added_body_names'],'pen_parking_rest']
    sm=mujoco.MjModel.from_xml_path(str(out/'passive_support_fixture.xml'));sd=mujoco.MjData(sm)
    for j in range(sm.njnt):
        name=sm.joint(j).name;sd.joint(name).qpos[:]=d.joint(name).qpos;sd.joint(name).qvel[:]=d.joint(name).qvel
    mujoco.mj_forward(sm,sd);q0=sd.qpos.copy();v0=sd.qvel.copy();roots={}
    for name in items:
        bodies={sm.body(name).id}
        for b in range(sm.nbody):
            if int(sm.body_parentid[b]) in bodies:bodies.add(b)
        roots.update({b:name for b in bodies})
    supported={name:0. for name in items};rows=[];peak=0.;force=np.zeros(6)
    for step in range(5000):
        mujoco.mj_step(sm,sd);edges=[];ground=set()
        for ci,c in enumerate(sd.contact):
            bs=list(map(int,sm.geom_bodyid[c.geom]));names=[roots.get(b) for b in bs]
            if not any(names):continue
            peak=max(peak,-float(c.dist));mujoco.mj_contactForce(sm,sd,ci,force)
            if force[0]<=.001:continue
            if all(names):edges.append(tuple(names))
            else:ground.update(n for n in names if n)
        # A loaded contact path through the freely supported rest counts;
        # floating contact cycles without a connection to the bench do not.
        for _ in items:
            for first,second in edges:
                if first in ground or second in ground:ground.update([first,second])
        if sd.time>.5:
            for name in ground:supported[name]+=sm.opt.timestep
        if step%5==0:rows.append(np.r_[sd.time,sd.qpos,sd.qvel])
    np.savez_compressed(out/'passive_support_trace.npz',samples=np.array(rows),initial_qpos=q0,initial_qvel=v0)
    checks=dict(all_items_supported=all(v>.49 for v in supported.values()),bounded_support_penetration=peak<.00002,
        settled=bool(np.max(abs(sd.qvel))<.01),no_warning=not np.any(sd.warning.number),
        no_external_forces=not np.any(sd.qfrc_applied) and not np.any(sd.xfrc_applied),no_attachments=sm.neq==sm.nmocap==0)
    manifest=dict(name='ScienceGym bored pen parking rest',commercial_product=False,manufacturer_cad=False,
        paper_reported=False,role='External passive tool parking support',diameter_m=outer*2,height_m=height,
        bore_radius_m=inner,density_kg_m3=density,density_is_material_assumption=True,
        inertia_approximation='Uniform annular-cylinder inertia; mass from the 16-sector polygon volume',
        compiled_mass_kg=float(m.body('pen_parking_rest').mass[0]),
        geometry_source=str((a.support_recipe/'world.xml').resolve()),geometry_source_sha256=sha(a.support_recipe/'world.xml'),
        pen_held_only_by_contact=True,bench_attachment=False,robot_setup_credited=False,
        design_requires_asset_review=True)
    (out/'pen_rest_source.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    result=dict(scope=__doc__,passed_composition=preserved,passive_support_passed=bool(all(checks.values())),
        passive_support_checks={k:bool(v) for k,v in checks.items()},support_seconds=supported,maximum_penetration_m=peak,
        added_body_names=items,support_edges_mode='connected_load_path_to_architecture',
        passive_fixture_pen_and_rest_kept_awake=True,full_candidate_sleep_policy_changed=False,
        source_scene_world_sha256=old_review['source_scene_world_sha256'],previous_candidate_sha256=sha(a.source/'world.xml'),
        world_sha256=sha(out/'world.xml'),initial_state_sha256=sha(out/'initial_state.json'),
        passive_fixture_sha256=sha(out/'passive_support_fixture.xml'),passive_trace_sha256=sha(out/'passive_support_trace.npz'),
        source_sha256=sha(out/Path(__file__).name),all_previous_states_except_declared_added_pen_preserved=preserved,
        owner_accepted=False,selected_scene_changed=False,physical_grasp_qualified=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passed_support=result['passive_support_passed'],checks=checks,peak=peak,mass_kg=manifest['compiled_mass_kg'])),flush=True)
    raise SystemExit(0 if result['passed_composition'] and result['passive_support_passed'] else 1)


if __name__=='__main__':main()
