"""Compose the external manipulation contact recipes into one full-room model.

This creates a new candidate, never transfers successful component runs. There
are no runtime geometry, solver, object-pose or attachment switches. Device
internals remain outside the manipulation model.
"""
import argparse
import copy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load


def pair_key(pair):
    return tuple(sorted((pair.attrib['geom1'],pair.attrib['geom2'])))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','reference','tool','specimen','keys','output']:p.add_argument(n,type=Path)
    p.add_argument('--physics-timestep',type=float,choices=[.00005,.0001,.0002],default=.00005)
    p.add_argument('--preserve-support-contact',action='store_true',
        help='Preserve each glass support contact solver instead of averaging with the worktop default')
    a=p.parse_args();paths={n:getattr(a,n).resolve() for n in ['scene','reference','tool','specimen','keys']}
    binding=json.loads((paths['scene']/'binding.json').read_text())
    assert sha(paths['scene']/'world.xml')==binding['world_sha256']
    initial=json.loads((paths['scene']/'initial_state.json').read_text())
    contracts={n:json.loads((paths[n]/'contract.json').read_text()) for n in ['reference','tool','specimen','keys']}
    for n,c in contracts.items():
        expected=c.get('world_sha256',c.get('model_sha256',c.get('plant_sha256')))
        assert expected==sha(paths[n]/'world.xml'),n
    load(binding['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    original=mujoco.MjModel.from_xml_path(str(paths['reference']/'world.xml'))
    tree=ET.parse(paths['reference']/'world.xml');root=tree.getroot();contact=root.find('contact')
    existing={pair_key(x):x for x in contact.findall('pair')};added=[]
    for n in ['tool','specimen','keys']:
        for pair in ET.parse(paths[n]/'world.xml').findall('./contact/pair'):
            key=pair_key(pair)
            if key in existing:
                assert existing[key].attrib==pair.attrib,(n,key,'Conflicting native contact recipe')
            else:
                contact.append(copy.deepcopy(pair));existing[key]=pair
                added.append(dict(source=n,geoms=list(key),attributes=pair.attrib))
    if a.preserve_support_contact:
        for station in ['materials','ftir']:
            slide=original.geom(station+'_glass_slide_contact').id
            bench=original.geom(binding['placements'][station]['support_geom']).id
            assert original.geom_priority[slide]==original.geom_priority[bench]
            names=[original.geom(g).name for g in [slide,bench]]
            assert tuple(sorted(names)) not in existing
            friction=np.maximum(original.geom_friction[slide],original.geom_friction[bench])
            attrs=dict(name=station+'_glass_worktop_support',geom1=names[0],geom2=names[1],
                condim=str(max(int(original.geom_condim[slide]),int(original.geom_condim[bench]))),
                friction=' '.join(map(str,friction[[0,0,1,2,2]])),
                solref=' '.join(map(str,original.geom_solref[slide])),
                solimp=' '.join(map(str,original.geom_solimp[slide])))
            ET.SubElement(contact,'pair',**attrs)
            added.append(dict(source='preserved_glass_contact_parameters',geoms=names,attributes=attrs))
    root.find('option').set('timestep',str(a.physics_timestep))
    # All instrument surfaces in this selected model already use meshes.
    # Old SDF extension declarations have no users. Remove their loading
    # dependency only after checking every compiled plugin attachment class.
    assert not np.any(original.geom_type==int(mujoco.mjtGeom.mjGEOM_SDF))
    for field in ['body_plugin','geom_plugin','actuator_plugin','sensor_plugin']:
        assert np.all(getattr(original,field)==-1),field
    removed_extensions=[ET.tostring(e,encoding='unicode') for e in root.findall('extension')]
    for extension in list(root.findall('extension')):root.remove(extension)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    for n in [Path(__file__).name,'device_contact_scope.py','frozen_collision_plugins.py']:
        shutil.copyfile(Path(__file__).with_name(n),out/n)
    tree.write(out/'world.xml',encoding='unicode')
    combined=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    invariant_fields=['body_pos','body_quat','body_mass','body_inertia','body_ipos','body_iquat',
        'geom_type','geom_bodyid','geom_dataid','geom_pos','geom_quat','geom_size','geom_rgba',
        'geom_contype','geom_conaffinity','mesh_vert','mesh_face','jnt_type','jnt_range',
        'jnt_axis','jnt_pos','actuator_trnid','actuator_ctrlrange','actuator_gear','mat_rgba','tex_data']
    invariants={n:np.array_equal(getattr(original,n),getattr(combined,n)) for n in invariant_fields}
    assert all(invariants.values()) and combined.nu==43 and combined.neq==0 and combined.nplugin==0
    source=mujoco.MjModel.from_xml_path(str(paths['scene']/'world.xml'))
    sd=mujoco.MjData(source);sd.qpos[:]=initial['qpos'];sd.qvel[:]=initial['qvel']
    cd=mujoco.MjData(combined)
    for j in range(source.njnt):
        name=source.joint(j).name
        cd.joint(name).qpos[:]=sd.joint(name).qpos;cd.joint(name).qvel[:]=sd.joint(name).qvel
    state=dict(qpos=cd.qpos.tolist(),qvel=cd.qvel.tolist(),authored_initial_condition=True,
        robot_placement_credited=False,source_initial_state_sha256=sha(paths['scene']/'initial_state.json'))
    (out/'initial_state.json').write_text(json.dumps(state,indent=2)+'\n')
    report=dict(scope=__doc__,passed_model_composition=True,source_scene_sha256=binding['world_sha256'],
        placements=binding['placements'],lab_from_work=binding['lab_from_work'],
        protected_reference_start=binding.get('protected_reference_start'),
        source_world_sha256={n:sha(folder/'world.xml') for n,folder in paths.items()},
        source_contract_sha256={n:sha(paths[n]/'contract.json') for n in contracts},
        world_sha256=sha(out/'world.xml'),initial_state_sha256=sha(out/'initial_state.json'),
        source_sha256={f.name:sha(f) for f in out.glob('*.py')},
        invariants=invariants,native_contact_pairs=combined.npair,added_pairs=added,
        removed_unused_extension_declarations=removed_extensions,collision_plugins=[],
        physics_timestep_s=float(combined.opt.timestep),reference_hinge_configuration_preserved=True,
        common_solver=dict(cone='elliptic',impratio=float(combined.opt.impratio)),
        glass_contact_solver_preserved=a.preserve_support_contact,
        contact_parameters_are_uncalibrated_approximations=True,
        visible_geometry_and_robot_unchanged=True,runtime_model_mutations_allowed=False,
        component_success_transferred=False,qualified_complete_experiment=False)
    (out/'binding.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(output=str(out),native_pairs=combined.npair,added_pairs=len(added),
        plugins=combined.nplugin,passed_model_composition=True)),flush=True)


if __name__=='__main__':main()
