"""Compose a review candidate with the external tools needed by the handling route.

The original robot, paint-up witness, reference, tools and instrument states are
preserved by joint name. Added ordinary slides and a horizontal draft vacuum pen
are declared initial apparatus, not robot setup credit or owner acceptance.
The separate passive-support fixture cannot qualify a robot operation.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','flip_plan','pen_asset','output']:p.add_argument(n,type=Path)
    p.add_argument('--pen-settled-source',type=Path,help='Use a bound, passively settled pen pose as authored initial apparatus; no robot setup credit')
    a=p.parse_args();scene,flip,asset,out=[getattr(a,n).resolve() for n in ['scene','flip_plan','pen_asset','output']]
    binding=json.loads((scene/'binding.json').read_text());fr=json.loads((flip/'review.json').read_text())
    pen_source=json.loads((asset/'source.json').read_text())
    assert binding['world_sha256']==sha(scene/'world.xml')==fr['source_scene_sha256']
    assert pen_source['model_sha256']==sha(asset/'model.xml')
    assert fr['world_sha256']==sha(flip/'world.xml') and fr['paths_sha256']==sha(flip/'offline_paths.npz')
    old=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));od=mujoco.MjData(old)
    state=json.loads((scene/'initial_state.json').read_text());od.qpos[:]=state['qpos'];od.qvel[:]=state['qvel'];mujoco.mj_forward(old,od)
    xml=ET.parse(scene/'world.xml').getroot();absolve_assets(xml,scene/'world.xml')
    fx=ET.parse(flip/'world.xml').getroot();absolve_assets(fx,flip/'world.xml')
    fm=mujoco.MjModel.from_xml_path(str(flip/'world.xml'))
    with np.load(flip/'offline_paths.npz') as z:planning=z['0'][0].copy()
    additions=[];placements={};copied_pairs=[]
    for prefix,offset in [('staging',0.),('unload',-6.47)]:
        for side in ['a','b']:
            original=fx.find(f".//body[@name='staging_slide_{side}']");body=deepcopy(original)
            name_map={n.get('name'):n.get('name').replace('staging_',prefix+'_',1) for n in body.iter() if n.get('name')}
            for node in body.iter():
                if node.get('name'):node.set('name',name_map[node.get('name')])
            xml.find('worldbody').append(body);additions.append(body.get('name'))
            source_name=f'staging_{side}_materials_glass_slide_free';joint_name=name_map[source_name]
            index=int(fm.joint(source_name).qposadr[0]);pose=planning[index:index+7].copy();pose[1]+=offset
            placements[joint_name]=pose.tolist()
            geoms={n.get('name') for n in original.iter('geom')}
            for source_pair in fx.findall('contact/pair'):
                if not geoms.intersection([source_pair.get('geom1'),source_pair.get('geom2')]):continue
                pair=deepcopy(source_pair)
                if pair.get('name'):pair.set('name',pair.get('name').replace('staging_',prefix+'_',1))
                for field in ['name','geom1','geom2']:
                    if pair.get(field) in name_map:pair.set(field,name_map[pair.get(field)])
                    if prefix=='unload' and pair.get(field)=='lab_part_429':pair.set(field,'lab_part_1514')
                # Explicit pairs have no controller-dependent state.
                xml.find('contact').append(pair);copied_pairs.append(dict(pair.attrib))
    pen=ET.parse(asset/'model.xml').getroot();absolve_assets(pen,asset/'model.xml')
    for section in ['asset','worldbody','actuator','sensor']:
        if xml.find(section) is None:ET.SubElement(xml,section)
        for node in pen.find(section):xml.find(section).append(deepcopy(node))
    additions.append('vacuum_pen')
    pen_rotation=Rotation.from_euler('x',-90,degrees=True)*Rotation.from_euler('z',180,degrees=True)
    placements['vacuum_pen_free']=[6.11,.88,.85805,*pen_rotation.as_quat(scalar_first=True)]
    settled_source=None;pen_initial={}
    if a.pen_settled_source:
        folder=a.pen_settled_source;previous=json.loads((folder/'review.json').read_text())
        assert previous['source_pen_manifest_sha256']==sha(asset/'source.json')
        assert previous['passive_fixture_sha256']==sha(folder/'passive_support_fixture.xml')
        assert previous['passive_trace_sha256']==sha(folder/'passive_support_trace.npz')
        assert previous['passive_support_checks']['all_items_supported'] and previous['passive_support_checks']['settled']
        pm=mujoco.MjModel.from_xml_path(str(folder/'passive_support_fixture.xml'))
        with np.load(folder/'passive_support_trace.npz') as z:row=z['samples'][-1].copy()
        pd=mujoco.MjData(pm);pd.qpos[:]=row[1:1+pm.nq];pd.qvel[:]=row[1+pm.nq:]
        for j in range(pm.njnt):
            name=pm.joint(j).name
            if name.startswith('vacuum_pen_'):pen_initial[name]=(pd.joint(j).qpos.copy(),pd.joint(j).qvel.copy())
        placements['vacuum_pen_free']=pen_initial['vacuum_pen_free'][0].tolist()
        settled_source=dict(review_sha256=sha(folder/'review.json'),trace_sha256=sha(folder/'passive_support_trace.npz'),
            source_time_s=float(row[0]),original_seed_failed_impact_check_preserved=True,
            placement_is_authored_initial_condition=True,robot_setup_credited=False)
    pen_support_pairs=[]
    for geom in pen.find('worldbody').iter('geom'):
        if geom.get('contype','1')=='0':continue
        pair=ET.SubElement(xml.find('contact'),'pair',name='declared_bench_'+geom.get('name'),
            geom1=geom.get('name'),geom2='lab_part_429',condim='3',friction='.6 .6 .002 .0001 .0001',
            solref=geom.get('solref','.002 1'),solimp=geom.get('solimp','.99 .99 .0001'))
        pen_support_pairs.append(dict(pair.attrib))
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    for j in range(old.njnt):
        name=old.joint(j).name;d.joint(name).qpos[:]=od.joint(j).qpos;d.joint(name).qvel[:]=od.joint(j).qvel
    for name,pose in placements.items():d.joint(name).qpos[:]=pose
    for name,(q,v) in pen_initial.items():d.joint(name).qpos[:]=q;d.joint(name).qvel[:]=v
    mujoco.mj_forward(m,d)
    preserved={old.joint(j).name:bool(np.array_equal(d.joint(old.joint(j).name).qpos,od.joint(j).qpos) and
        np.array_equal(d.joint(old.joint(j).name).qvel,od.joint(j).qvel)) for j in range(old.njnt)}
    assert all(preserved.values())
    added_bodies={m.body(n).id for n in additions}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in added_bodies:added_bodies.add(b)
    overlaps=[]
    for contact in d.contact:
        if not added_bodies.intersection(map(int,m.geom_bodyid[contact.geom])) or contact.dist>=-.00002:continue
        overlaps.append(dict(parts=[m.geom(int(g)).name for g in contact.geom],penetration_m=-float(contact.dist)))
    initial=dict(qpos=d.qpos.tolist(),qvel=d.qvel.tolist(),authored_initial_condition=True,
        robot_placement_credited=False,source_initial_state_sha256=sha(scene/'initial_state.json'),
        added_apparatus_prepositioned=True,apparatus_preparation_executed=False,owner_accepted=False)
    (out/'initial_state.json').write_text(json.dumps(initial,indent=2)+'\n')
    # A separate gravity-only fixture verifies that these new items have real
    # supports. Existing robot/instrument mechanisms are absent from this test.
    fixture=deepcopy(xml);fixture.find('option').set('timestep','.0002')
    for section in ['actuator','sensor','contact','equality','keyframe']:
        node=fixture.find(section)
        if node is not None:fixture.remove(node)
    world=fixture.find('worldbody')
    environment=deepcopy(xml.find(".//body[@name='lab_architecture']"))
    environment.set('pos',' '.join(map(str,od.body('lab_architecture').xpos)))
    environment.set('quat',' '.join(map(str,od.body('lab_architecture').xquat)))
    for body in list(world):
        if body.tag=='body' and body.get('name') not in additions:world.remove(body)
    for node in list(world):
        if node.tag!='body':world.remove(node)
    world.append(environment)
    fixture_geoms={g.get('name') for g in world.iter('geom')}
    pairs=ET.SubElement(fixture,'contact')
    for pair in xml.findall('contact/pair'):
        if {pair.get('geom1'),pair.get('geom2')}<=fixture_geoms:pairs.append(deepcopy(pair))
    ET.indent(fixture);ET.ElementTree(fixture).write(out/'passive_support_fixture.xml',encoding='unicode')
    sm=mujoco.MjModel.from_xml_path(str(out/'passive_support_fixture.xml'));sd=mujoco.MjData(sm)
    for name,pose in placements.items():sd.joint(name).qpos[:]=pose
    for name,(q,v) in pen_initial.items():sd.joint(name).qpos[:]=q;sd.joint(name).qvel[:]=v
    mujoco.mj_forward(sm,sd);start=sd.qpos.copy();start_v=sd.qvel.copy();peak_depth=0.;supported={n:0. for n in additions};rows=[]
    root_for={}
    for n in additions:
        root=sm.body(n).id;children={root}
        for b in range(sm.nbody):
            if int(sm.body_parentid[b]) in children:children.add(b)
        for b in children:root_for[b]=n
    force=np.zeros(6)
    for step in range(5000):
        mujoco.mj_step(sm,sd);loads={n:0. for n in additions}
        for ci,c in enumerate(sd.contact):
            bodies=list(map(int,sm.geom_bodyid[c.geom]));items={root_for[b] for b in bodies if b in root_for}
            if not items:continue
            peak_depth=max(peak_depth,-float(c.dist));mujoco.mj_contactForce(sm,sd,ci,force)
            if any(b not in root_for for b in bodies):
                for n in items:loads[n]+=max(0.,float(force[0]))
        if sd.time>.5:
            for n,load in loads.items():
                if load>.001:supported[n]+=sm.opt.timestep
        if step%5==0:rows.append(np.r_[sd.time,sd.qpos,sd.qvel])
    drift={n:float(np.linalg.norm(sd.joint(n).qpos[:3]-np.array(pose[:3]))) for n,pose in placements.items()}
    support_checks=dict(no_initial_overlap=not overlaps,all_items_supported=all(v>.49 for v in supported.values()),
        bounded_support_penetration=peak_depth<.00002,bounded_initial_settling=max(drift.values())<.001,
        settled=bool(np.max(abs(sd.qvel))<.01),no_external_forces=not np.any(sd.qfrc_applied) and not np.any(sd.xfrc_applied),
        no_warning=not np.any(sd.warning.number))
    np.savez_compressed(out/'passive_support_trace.npz',samples=np.array(rows),initial_qpos=start,initial_qvel=start_v)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,passed_composition=all(preserved.values()) and not overlaps,
        passive_support_checks={k:bool(v) for k,v in support_checks.items()},passive_support_passed=all(support_checks.values()),
        support_seconds=supported,maximum_support_penetration_m=peak_depth,settling_displacement_m=drift,pen_settled_initialization=settled_source,
        original_joint_states_preserved=preserved,added_body_names=additions,placements=placements,initial_overlaps=overlaps,
        source_scene_world_sha256=sha(scene/'world.xml'),source_initial_state_sha256=sha(scene/'initial_state.json'),
        source_flip_plan_sha256=sha(flip/'review.json'),source_pen_manifest_sha256=sha(asset/'source.json'),
        pen_is_manufacturer_cad=False,pen_internal_physics_simulated=False,original_specimen_face_or_support_changed=False,
        copied_slide_contact_pairs=copied_pairs,pen_worktop_contact_pairs=pen_support_pairs,
        contact_response_basis='Preserve each added pen surface response at the existing worktop; finite numerical approximation, not a measured material calibration',
        world_sha256=sha(out/'world.xml'),initial_state_sha256=sha(out/'initial_state.json'),
        passive_fixture_sha256=sha(out/'passive_support_fixture.xml'),passive_trace_sha256=sha(out/'passive_support_trace.npz'),
        source_sha256=sha(out/Path(__file__).name),robot_reach_qualified=False,apparatus_setup_executed=False,
        owner_scene_acceptance=False,selected_for_demo=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['passed_composition','passive_support_checks','maximum_support_penetration_m','initial_overlaps','settling_displacement_m']}),flush=True)
    raise SystemExit(0 if result['passed_composition'] and result['passive_support_passed'] else 1)


if __name__=='__main__':main()
