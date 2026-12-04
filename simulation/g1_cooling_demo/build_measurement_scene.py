"""Bind sourced specimen supports into the existing complete laboratory.

This authors an initial scene, never a robot action. Source object states are
preserved except the explicitly relocated coupon. The original room, robot,
optical accessory and tool remain. External-only Nicolet contacts and the
reviewed scan-panel proxy are applied as new model revisions. No previous
execution qualification transfers to this candidate.
"""
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import numbers, pose, free_pose
from device_contact_scope import bind as bind_scope, copy_world, sha
from frozen_collision_plugins import load
from scan_panel_collision import bind as bind_panel

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def build(source, staging, output, protected_reference=False, physics_timestep=.0001):
    if physics_timestep not in {.0001,.0005}:raise ValueError('Use a declared physics candidate step')
    contract = json.loads((source/'contract.json').read_text())
    if sha(source/'world.xml') != contract['plant_sha256']:
        raise ValueError('Source model changed')
    review = json.loads((staging/'review.json').read_text())
    if sha(staging/'world.xml') != review['world_sha256']:
        raise ValueError('Staging component changed')
    selected = next(row for row in review['rows'] if row['center_offset_m'] == .005 and row['passed'])
    asset_path = ROOT/'assets/fisherbrand_12550a3_v1/source.json'
    asset = json.loads(asset_path.read_text())
    if sha(asset_path) != review['asset_source_sha256'] or asset['dimensions_m'] != [.025,.075,.001]:
        raise ValueError('Source support identity changed')
    load(contract['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    original = mujoco.MjModel.from_xml_path(str(source/'world.xml'))
    original_data = mujoco.MjData(original)
    original_data.qpos[:], original_data.qvel[:] = contract['initial_qpos'], contract['initial_qvel']
    imported_path = HERE/'runs/ftir_approach_11/laboratory_import.json'
    imported = json.loads(imported_path.read_text())
    lab_from_work = np.array(imported['lab_from_work'])
    work_from_lab = np.linalg.inv(lab_from_work)
    output.mkdir(parents=True, exist_ok=False)
    for name in [Path(__file__).name, 'build_tool_station.py', 'device_contact_scope.py',
                 'scan_panel_collision.py', 'frozen_collision_plugins.py']:
        shutil.copyfile(HERE/name, output/name)
    copy_world(source/'world.xml', output/'world.xml')
    scope = bind_scope(output/'world.xml')
    (output/'device_scope_revision.json').write_text(json.dumps(scope, indent=2)+'\n')
    panel = bind_panel(output/'world.xml', imported_path)
    (output/'scan_panel_revision.json').write_text(json.dumps(panel, indent=2)+'\n')
    tree = ET.parse(output/'world.xml')
    tree.find('option').set('timestep',str(physics_timestep))
    world = tree.find('worldbody')
    size = np.array(asset['dimensions_m'])
    mass = np.prod(size)*asset['inferred']['density_kg_m3']
    inertia = mass/12*np.array([size[1]**2+size[2]**2, size[0]**2+size[2]**2, size[0]**2+size[1]**2])
    placements = {}
    for station,x in [('materials',3.08),('ftir',9.95)]:
        bench_name = 'cary_bench_worktop' if station == 'materials' else 'ftir_bench_worktop'
        part = next(p for p in imported['parts'] if p['source_part'] == bench_name)
        bounds = np.array(part['source_bounds_m'])
        # Component +X faces out from the existing worktop; the whole glass
        # footprint stays on that worktop. This is an inferred staging choice.
        local_to_lab = np.eye(4)
        local_to_lab[:3,:3] = Rotation.from_euler('z',-np.pi/2).as_matrix()
        local_to_lab[:3,3] = [x,bounds[0,1]+size[0]/2,bounds[1,2]]
        transform = work_from_lab@local_to_lab
        name = station+'_glass_slide'
        body = ET.SubElement(world,'body',name=name,sleep='never')
        ET.SubElement(body,'freejoint',name=name+'_free')
        ET.SubElement(body,'inertial',pos='0 0 0',mass=str(mass),diaginertia=numbers(inertia))
        ET.SubElement(body,'geom',name=name+'_contact',type='box',size=numbers(size/2),
            friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',
            rgba='.82 .91 .93 .45',contype='1',conaffinity='1')
        placements[station] = dict(body=name,support_geom=part['geom'],
            bench_bounds_lab_m=bounds.tolist(),component_to_work=transform.tolist(),
            free_qpos=free_pose(transform@pose(selected['final_slide_qpos'])).tolist())
    ET.indent(tree);tree.write(output/'world.xml',encoding='unicode')
    model = mujoco.MjModel.from_xml_path(str(output/'world.xml'))
    data = mujoco.MjData(model)
    for j in range(original.njnt):
        name = original.joint(j).name
        data.joint(name).qpos[:] = original_data.joint(name).qpos
        data.joint(name).qvel[:] = original_data.joint(name).qvel
    for item in placements.values():data.joint(item['body']+'_free').qpos[:] = item['free_qpos']
    data.joint('optical_witness_white_free').qpos[:] = free_pose(
        np.array(placements['materials']['component_to_work'])@pose(selected['final_coupon_qpos']))
    data.joint('optical_witness_white_free').qvel[:] = 0.
    reference_start=None
    if protected_reference:
        support_path=HERE/'analysis/pike_reference_support_09/review.json'
        support=json.loads(support_path.read_text())
        case=next(row for row in support['trials'] if row['case']=='cap_center' and row['passed'])
        reference_in_cap=np.linalg.inv(pose(case['final_qpos'][7:14]))@pose(case['final_qpos'][:7])
        # Transfer the audited reference/cap relative geometry to the existing
        # cap's supported bench pose. This authors a protected storage start.
        data.joint('pike_reference_free').qpos[:]=free_pose(
            pose(data.joint('pike_reference_cap_free').qpos)@reference_in_cap)
        data.joint('pike_reference_free').qvel[:]=0.
        reference_start=dict(source_review=str(support_path),source_review_sha256=sha(support_path),
            case='cap_center',reference_in_cap=reference_in_cap.tolist(),
            installed_by_robot=False,protected_in_cap=True,cap_bench_pose_preserved=True,
            fresh_complete_room_dynamic_support_required=True)
    mujoco.mj_forward(model,data)
    kept_joints = [original.joint(j).name for j in range(original.njnt)
                   if original.joint(j).name not in ({'optical_witness_white_free','pike_reference_free'}
                       if protected_reference else {'optical_witness_white_free'})]
    preserved = all(np.array_equal(data.joint(n).qpos,original_data.joint(n).qpos) and
                    np.array_equal(data.joint(n).qvel,original_data.joint(n).qvel) for n in kept_joints)
    if not preserved or model.nu != 43 or model.neq != original.neq:
        raise ValueError('Unexpected source state, actuation or attachment change')
    watched = {model.body(n).id for n in ['optical_witness_white','materials_glass_slide','ftir_glass_slide','pike_reference','pike_reference_cap']}
    contacts = []
    for contact in data.contact:
        if watched.intersection(int(model.geom_bodyid[g]) for g in contact.geom):
            contacts.append(dict(geoms=[model.geom(int(g)).name for g in contact.geom],distance_m=float(contact.dist)))
    bad = [c for c in contacts if c['distance_m'] < -.00002]
    state = dict(qpos=data.qpos.tolist(),qvel=data.qvel.tolist(),authored_initial_condition=True,
                 robot_placement_credited=False)
    (output/'initial_state.json').write_text(json.dumps(state,indent=2)+'\n')
    binding = dict(schema_version='sciencegym.first_measurement_scene.v1',scope=__doc__,
        source_station=str(source),source_contract_sha256=sha(source/'contract.json'),
        source_world_sha256=sha(source/'world.xml'),world_sha256=sha(output/'world.xml'),
        initial_state_sha256=sha(output/'initial_state.json'),builder_sha256=sha(__file__),
        laboratory_import_sha256=sha(imported_path),lab_from_work=lab_from_work.tolist(),
        support_source=str(asset_path.relative_to(ROOT)),support_source_sha256=sha(asset_path),
        support_component_review_sha256=sha(staging/'review.json'),placements=placements,
        collision_plugins=contract['collision_plugins'],source_actuation_preserved=True,
        original_states_preserved_except=sorted({'optical_witness_white_free','pike_reference_free'}
            if protected_reference else {'optical_witness_white_free'}),source_visuals_preserved=True,
        protected_reference_start=reference_start,physics_timestep_s=physics_timestep,
        new_free_bodies=['materials_glass_slide','ftir_glass_slide'],
        initial_support_contacts=contacts,initial_excessive_contacts=bad,
        passed_initial_support_clearance=not bad,complete_room_dynamic_support_checked=False,
        full_robot_access_checked=False,physical_pickup_executed=False,owner_scene_acceptance=None,
        continuous_execution_qualified=False,
        unresolved=['Whole-body reach and dynamic grasp/carry/release require fresh execution',
            ('Protected reference/cap requires fresh full-room settling and robot removal/insertion checks'
             if protected_reference else 'Reference starts installed and cap starts separately; this is not yet the mission initial state'),
            'Accessory setup, cable mating and OMNIC readiness require explicit inspection',
            'Glass support material, cleanliness and placement remain declared development assumptions'])
    (output/'binding.json').write_text(json.dumps(binding,indent=2)+'\n')
    print(json.dumps({k:binding[k] for k in ['world_sha256','passed_initial_support_clearance',
         'initial_excessive_contacts','new_free_bodies','physical_pickup_executed']}),flush=True)
    return binding


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['source','staging','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--protected-reference',action='store_true')
    parser.add_argument('--physics-timestep',type=float,choices=[.0001,.0005],default=.0001)
    args=parser.parse_args()
    build(args.source.resolve(),args.staging.resolve(),args.output.resolve(),args.protected_reference,args.physics_timestep)
