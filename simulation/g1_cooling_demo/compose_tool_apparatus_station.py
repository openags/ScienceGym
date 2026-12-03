"""Combine a declared tool trial with the reviewed added-apparatus layout.

Preserve every tool-station state and add the six candidate-08 objects at their
authored states. This is a new scene candidate, not transferred support,
manipulation or scene-acceptance qualification. The device channel stays off.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from build_tool_station import absolve_assets
from device_contact_scope import sha
from laboratory_actuation import LaboratoryActuation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['station','apparatus','output']:parser.add_argument(n,type=Path)
    args=parser.parse_args();station,apparatus,out=[getattr(args,n).resolve() for n in ['station','apparatus','output']]
    contract=json.loads((station/'contract.json').read_text());review=json.loads((apparatus/'review.json').read_text())
    assert contract['plant_sha256']==sha(station/'world.xml')
    assert review['passed_composition'] and review['passive_support_passed']
    assert review['world_sha256']==sha(apparatus/'world.xml') and review['initial_state_sha256']==sha(apparatus/'initial_state.json')
    source=ET.parse(station/'world.xml').getroot();added=ET.parse(apparatus/'world.xml').getroot()
    absolve_assets(source,station/'world.xml');absolve_assets(added,apparatus/'world.xml')
    old_bodies={n.get('name') for n in source.find('worldbody') if n.tag=='body'}
    new_bodies=[n for n in added.find('worldbody') if n.tag=='body' and n.get('name') not in old_bodies]
    assert {n.get('name') for n in new_bodies}=={'staging_slide_a','staging_slide_b','unload_slide_a','unload_slide_b','vacuum_pen','pen_parking_rest'}
    new_geoms={n.get('name') for b in new_bodies for n in b.iter('geom')}
    new_joints={n.get('name') for b in new_bodies for n in b.iter() if n.tag in {'joint','freejoint'}}
    new_body_names={n.get('name') for b in new_bodies for n in b.iter('body')}
    for body in new_bodies:source.find('worldbody').append(deepcopy(body))
    assets=source.find('asset');existing={n.get('name'):n for n in assets}
    for node in added.find('asset'):
        if node.get('name') not in existing:assets.append(deepcopy(node))
        # Shared textures/meshes already belong to the unchanged source room.
    for section in ['actuator','sensor']:
        known={n.get('name') for n in source.find(section)}
        for node in added.find(section):
            if node.get('name') in known:continue
            if not ({node.get('body'),node.get('joint'),node.get('objname')} & (new_body_names|new_joints)):
                raise ValueError('Unexpected apparatus channel: '+str(node.attrib))
            source.find(section).append(deepcopy(node))
    for node in added.findall('contact/pair'):
        if {node.get('geom1'),node.get('geom2')}&new_geoms:source.find('contact').append(deepcopy(node))
    out.mkdir(parents=True,exist_ok=False);ET.indent(source);ET.ElementTree(source).write(out/'world.xml',encoding='unicode')
    shutil.copyfile(station/'robot_predictor.xml',out/'robot_predictor.xml')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    old=mujoco.MjModel.from_xml_path(str(station/'world.xml'));od=mujoco.MjData(old)
    od.qpos[:]=contract['initial_qpos'];od.qvel[:]=contract['initial_qvel']
    other=mujoco.MjModel.from_xml_path(str(apparatus/'world.xml'));ad=mujoco.MjData(other)
    state=json.loads((apparatus/'initial_state.json').read_text());ad.qpos[:]=state['qpos'];ad.qvel[:]=state['qvel']
    for j in range(m.njnt):
        name=m.joint(j).name;src=ad if name in new_joints else od
        d.joint(name).qpos[:]=src.joint(name).qpos;d.joint(name).qvel[:]=src.joint(name).qvel
    mujoco.mj_forward(m,d)
    public=mujoco.MjModel.from_xml_path(str(out/'robot_predictor.xml'))
    actuation=LaboratoryActuation(m,public,vacuum_contact=True);actuation.idle_devices(d)
    ids={m.body(n).id for n in new_body_names};overlaps=[]
    for c in d.contact:
        if ids&set(map(int,m.geom_bodyid[c.geom])) and c.dist<-.00002:
            overlaps.append(dict(parts=[m.geom(int(g)).name for g in c.geom],depth_m=-float(c.dist)))
    preserved=all(np.array_equal(d.joint(old.joint(j).name).qpos,od.joint(j).qpos) and
        np.array_equal(d.joint(old.joint(j).name).qvel,od.joint(j).qvel) for j in range(old.njnt))
    added_exact=all(np.array_equal(d.joint(n).qpos,ad.joint(n).qpos) and np.array_equal(d.joint(n).qvel,ad.joint(n).qvel) for n in new_joints)
    inputs={}
    for filename in ['world.xml','robot_predictor.xml']:
        for node in ET.parse(out/filename).iter():
            if node.get('file'):inputs[node.get('file')]=sha(Path(node.get('file')))
    (out/'model_inputs.json').write_text(json.dumps(inputs,indent=2)+'\n')
    contract.update(scope=__doc__,plant_sha256=sha(out/'world.xml'),inputs_sha256=sha(out/'model_inputs.json'),
        initial_qpos=d.qpos.tolist(),initial_qvel=d.qvel.tolist(),source_tool_station_contract_sha256=sha(station/'contract.json'),
        added_apparatus=dict(review_sha256=sha(apparatus/'review.json'),world_sha256=sha(apparatus/'world.xml'),
            initial_state_sha256=sha(apparatus/'initial_state.json'),body_names=sorted(new_body_names),
            all_source_states_preserved=preserved,added_states_exact=added_exact,owner_accepted=False),
        external_device_contacts=dict(vacuum_pen_suction='idle_only'),qualified_grasp=False,qualified_approach=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n');(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    checks=dict(all_original_states_preserved=preserved,added_states_exact=added_exact,
        no_added_overlaps=not overlaps,robot_only_policy_channels=len(actuation.motor_ids)==43,
        device_channel_separate=m.nu==44 and len(actuation.device_ids)==1,device_channel_off=not np.any(d.ctrl))
    result=dict(scope=__doc__,passed_initial_scene_checks=all(checks.values()),checks=checks,overlaps=overlaps,
        contract_sha256=sha(out/'contract.json'),source_sha256=sha(out/Path(__file__).name),actuation=actuation.describe(),
        qualified_manipulation=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_initial_scene_checks'] else 1)


if __name__=='__main__':main()
