"""Prepare a fresh full-laboratory trial with the separately sourced flat tool.

The robot, room, specimen, instrument and free tray retain their original start.
Only the selected tool and initial finger preshape change. The new tool starts
in its independently checked passive tray support state; none of this counts as
robot preparation, tool acquisition, scene acceptance or transferred success.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from build_tool_station import absolve_assets, free_pose, pose
from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['station','asset','support','fit','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--candidate',type=int,default=0)
    parser.add_argument('--appearance-threshold',type=float,default=64.)
    parser.add_argument('--appearance-comparison',choices=['below','above'],default='above')
    parser.add_argument('--wrist-self-clearance',action='store_true',help='Declare encoder-derived own-wrist separation during execution')
    args=parser.parse_args()
    if not 0 <= args.appearance_threshold <= 255:raise ValueError('RGB threshold out of range')
    station,asset,support,fit,out=[getattr(args,n).resolve() for n in ['station','asset','support','fit','output']]
    old=json.loads((station/'contract.json').read_text())
    shape=json.loads((asset/'model_review.json').read_text())
    sr=json.loads((support/'review.json').read_text());sc=json.loads((support/'contract.json').read_text())
    fr=json.loads((fit/'review.json').read_text());fc=json.loads((fit/'contract.json').read_text())
    assert sha(station/'world.xml')==old['plant_sha256']
    assert shape['passed_geometry_and_compilation'] and sr['passed']
    assert sha(support/'contract.json')==sr['contract_sha256'] and sha(support/'support.xml')==sc['plant_sha256']
    assert sha(fit/'contract.json')==fr['contract_sha256']
    assert fc['source_hashes'][str((support/'review.json').relative_to(Path(__file__).resolve().parents[2]))]==sha(support/'review.json')
    selected=fr['candidates'][args.candidate];assert all(selected['checks'].values())
    root=ET.parse(station/'world.xml').getroot();absolve_assets(root,station/'world.xml')
    replacement=ET.parse(asset/'tool.xml').getroot();absolve_assets(replacement,asset/'tool.xml')
    world=root.find('worldbody');previous=world.find("body[@name='tweezer']")
    old_geoms={g.get('name') for g in previous.iter('geom')}
    # Material pairs belong to the replaced tool, including its PTFE surface.
    # Do not accidentally apply those old material overrides to the new steel
    # asset merely because its beam segments use the same names.
    removed_pairs=[]
    contact=root.find('contact')
    if contact is not None:
        for pair in list(contact):
            if pair.tag=='pair' and old_geoms&{pair.get('geom1'),pair.get('geom2')}:
                removed_pairs.append(dict(pair.attrib));contact.remove(pair)
    old_meshes={g.get('mesh') for g in previous.iter('geom') if g.get('mesh')}
    for node in list(root.find('asset')):
        if node.tag=='mesh' and node.get('name') in old_meshes:root.find('asset').remove(node)
    for node in replacement.find('asset'):root.find('asset').append(deepcopy(node))
    default=ET.SubElement(root.find('default'),'default',{'class':'flat_tool_candidate'})
    for node in replacement.find('default'):default.append(deepcopy(node))
    tool=deepcopy(replacement.find("worldbody/body[@name='tweezer']"))
    # The composed laboratory deliberately disables automatic inertia. Copy
    # the new asset's compiled inertias instead of changing that global rule.
    tool_model=mujoco.MjModel.from_xml_path(str(asset/'tool.xml'))
    def numbers(values):return ' '.join(format(float(v),'.17g') for v in values)
    for body in tool.iter('body'):
        native=tool_model.body(body.get('name'));i=native.id
        if body.find('inertial') is not None:body.remove(body.find('inertial'))
        ET.SubElement(body,'inertial',mass=format(float(tool_model.body_mass[i]),'.17g'),
            pos=numbers(tool_model.body_ipos[i]),quat=numbers(tool_model.body_iquat[i]),
            diaginertia=numbers(tool_model.body_inertia[i]))
    tool.set('childclass','flat_tool_candidate');tool.set('sleep','never')
    for field in ['pos','quat']:
        if previous.get(field):tool.set(field,previous.get(field))
    world.remove(previous);world.append(tool)
    out.mkdir(parents=True,exist_ok=False)
    ET.indent(root);ET.ElementTree(root).write(out/'world.xml',encoding='unicode')
    shutil.copyfile(station/'robot_predictor.xml',out/'robot_predictor.xml')
    original=mujoco.MjModel.from_xml_path(str(station/'world.xml'));od=mujoco.MjData(original)
    od.qpos[:]=old['initial_qpos'];od.qvel[:]=old['initial_qvel']
    model=mujoco.MjModel.from_xml_path(str(out/'world.xml'));data=mujoco.MjData(model)
    for j in range(original.njnt):
        name=original.joint(j).name
        data.joint(name).qpos[:]=od.joint(name).qpos;data.joint(name).qvel[:]=od.joint(name).qvel
    sm=mujoco.MjModel.from_xml_path(str(support/'support.xml'));sd=mujoco.MjData(sm)
    sd.qpos[:]=sr['full_final_qpos']
    with np.load(support/'trace.npz') as trace:sd.qvel[:]=trace['qvel'][-1]
    transform=pose(data.joint('tray_free').qpos)@np.linalg.inv(pose(sd.joint('tray_free').qpos))
    data.joint('tweezer_free').qpos[:]=free_pose(transform@pose(sd.joint('tweezer_free').qpos))
    # Authored stationary initial support: do not import the fixture clock or
    # velocity as if a previous robot movement had happened in this scene.
    data.joint('tweezer_free').qvel[:]=0.
    for j in range(sm.njnt):
        name=sm.joint(j).name
        if name.startswith(('positive_bend_','negative_bend_')):
            data.joint(name).qpos[:]=sd.joint(name).qpos;data.joint(name).qvel[:]=0.
    hand=selected['q'].copy()
    for name,sign in zip(old['closing_drivers'],old['closing_signs']):hand[name]-=sign*.02
    for name,value in hand.items():data.joint(name).qpos[0]=value
    mujoco.mj_forward(model,data)
    tool_bodies={model.body('tweezer').id}
    for b in range(model.nbody):
        if int(model.body_parentid[b]) in tool_bodies:tool_bodies.add(b)
    preserved=all(np.array_equal(data.joint(original.joint(j).name).qpos,od.joint(j).qpos)
        and np.array_equal(data.joint(original.joint(j).name).qvel,od.joint(j).qvel)
        for j in range(original.njnt) if original.joint(j).name not in hand
        and int(model.joint(original.joint(j).name).bodyid[0]) not in tool_bodies)
    bad=[]
    for contact in data.contact:
        names=[model.geom(int(g)).name for g in contact.geom]
        bodies=set(map(int,model.geom_bodyid[contact.geom]))
        sole='lab_part_1515' in names and any('ankle_roll_link_collision' in n for n in names)
        tray_support=bool(bodies&tool_bodies) and model.body('carrier_tray').id in bodies
        bound=.001 if sole else .00025 if tray_support else .00002
        if contact.dist < -bound:bad.append(dict(parts=names,depth_m=-float(contact.dist)))
    features=[dict(body=c['part'],point_local_m=c['point_hand_local_m']) for c in selected['contacts']]
    geometry=dict(scope='Public unposed flat-tool grasp geometry; no world placement or executed acquisition',
        source_tool_from_wrist=selected['source_tool_from_wrist'],pregrasp_hand_q=hand,grasp_hand_q=selected['q'],
        opening_rad=.02,robot_contact_features=features,source_grasp_sha256=sha(fit/'review.json'),
        source_candidate=args.candidate,qualified_grasp_prior=False)
    if args.wrist_self_clearance:
        geometry['own_robot_separation']=dict(pairs=[['right_wrist_roll_link_collision_0','dex3_right_geom_1']],
            margin_m=.0008,activation_m=.004,frequency_rad_s=20.,
            input='Own robot geometry and encoders only',contact_acceptance_changed=False)
    inputs={}
    for file in ['world.xml','robot_predictor.xml']:
        for node in ET.parse(out/file).iter():
            if node.get('file'):inputs[node.get('file')]=sha(Path(node.get('file')))
    (out/'model_inputs.json').write_text(json.dumps(inputs,indent=2)+'\n')
    contract=deepcopy(old)
    for field in ['measurement_scene_binding','grasp_selection_revision']:contract.pop(field,None)
    contract.update(scope=__doc__,plant_sha256=sha(out/'world.xml'),inputs_sha256=sha(out/'model_inputs.json'),
        initial_qpos=data.qpos.tolist(),initial_qvel=data.qvel.tolist(),robot_contact_features=features,
        source_grasp_review=str(fit/'review.json'),source_grasp_candidate=args.candidate,source_grasp_sha256=sha(fit/'review.json'),
        grasp_geometry=geometry,source_contract_sha256=sha(station/'contract.json'),
        unposed_tool_shape=dict(path=str(asset/'rest_geometry.glb'),sha256=sha(asset/'rest_geometry.glb'),
            root_in_asset_m=shape['root_in_asset_m'],appearance_threshold_uint8=args.appearance_threshold,
            appearance_comparison=args.appearance_comparison),
        tool_physical_geometry=dict(asset_review_sha256=sha(asset/'model_review.json'),
            root_in_asset_m=shape['root_in_asset_m'],inferred_mass_kg=shape['compiled_mass_kg'],
            unloaded_inner_tip_gap_m=shape['unloaded_inner_tip_gap_m'],
            material_tip_measurement='compiled_terminal_mesh_surfaces',
            minimum_passive_support_weight_fraction=.8),
        flat_tool_revision=dict(product='Ideal-tek 2A.SA.0',asset_review_sha256=sha(asset/'model_review.json'),
            support_review_sha256=sha(support/'review.json'),unrelated_initial_states_preserved=preserved,
            replaced_tool_material_pairs=removed_pairs,
            qualification_transferred=False,owner_accepted=False),qualified_grasp=False,qualified_approach=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,passed_initial_scene_checks=preserved and not bad,
        contract_sha256=sha(out/'contract.json'),source_sha256=sha(out/Path(__file__).name),
        unrelated_initial_states_preserved=preserved,excessive_contacts=bad,
        qualified_grasp=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_initial_scene_checks'] else 1)


if __name__=='__main__':main()
