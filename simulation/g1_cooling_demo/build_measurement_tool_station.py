"""Bind the current measurement scene to the isolated visual tool controller.

This prepares a fresh attempt. Initial placement and previous skill success
are never counted as execution in the revised scene.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha, copy_world
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def build(scene, source, standing, geometry, output):
    binding = json.loads((scene/'binding.json').read_text())
    initial = json.loads((scene/'initial_state.json').read_text())
    old = json.loads((source/'contract.json').read_text())
    start = json.loads((standing/'review.json').read_text())
    shape = json.loads((geometry/'review.json').read_text())
    assert sha(scene/'world.xml') == binding['world_sha256'] == start['world_sha256'] == shape['world_sha256']
    assert sha(scene/'initial_state.json') == binding['initial_state_sha256'] == start['initial_state_sha256']
    assert start['passed_combined_start_diagnostic']
    geometry_pass = (shape.get('passed') is True or
                     shape.get('passed_prepared_geometry') is True)
    assert geometry_pass
    assert sha(source/'world.xml') == old['plant_sha256']
    assert sha(source/'robot_predictor.xml') == old['predictor_sha256']
    load(binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    model = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    data = mujoco.MjData(model)
    data.qpos[:], data.qvel[:] = initial['qpos'], initial['qvel']
    load(old.get('collision_plugins', []), sha(HERE/'frozen_collision_plugins.py'))
    original = mujoco.MjModel.from_xml_path(str(source/'world.xml'))
    od = mujoco.MjData(original)
    od.qpos[:], od.qvel[:] = old['initial_qpos'], old['initial_qvel']
    # All joints shared with the tool station, including the free tray/tool,
    # retain their initial state. Added specimen/reference bodies are explicit.
    preserved = all(np.array_equal(data.joint(original.joint(j).name).qpos, od.joint(j).qpos)
                    and np.array_equal(data.joint(original.joint(j).name).qvel, od.joint(j).qvel)
                    for j in range(original.njnt))
    assert preserved and model.nu == original.nu == 43
    mujoco.mj_forward(model, data)
    excessive = [dict(geoms=[model.geom(int(g)).name for g in c.geom], distance_m=float(c.dist))
                 for c in data.contact if c.dist < -.00002]
    assert not excessive, excessive
    output.mkdir(parents=True, exist_ok=False)
    copy_world(scene/'world.xml', output/'world.xml')
    shutil.copyfile(source/'robot_predictor.xml', output/'robot_predictor.xml')
    for directory, filename in [(scene, 'binding.json'), (scene, 'initial_state.json')]:
        shutil.copyfile(directory/filename, output/('measurement_'+filename))
    shutil.copyfile(standing/'review.json', output/'initial_support_review.json')
    shutil.copyfile(geometry/'review.json', output/'geometry_review.json')
    shutil.copyfile(__file__, output/Path(__file__).name)
    inputs = {}
    for filename in ['world.xml', 'robot_predictor.xml']:
        for node in ET.parse(output/filename).iter():
            if node.get('file'):
                path = Path(node.get('file'))
                assert path.is_absolute(), path
                inputs[str(path)] = sha(path)
    (output/'model_inputs.json').write_text(json.dumps(inputs, indent=2)+'\n')
    contract = deepcopy(old)
    contract.update(scope=__doc__, plant_sha256=sha(output/'world.xml'),
        inputs_sha256=sha(output/'model_inputs.json'),
        initial_qpos=initial['qpos'], initial_qvel=initial['qvel'],
        collision_plugins=binding['collision_plugins'],
        measurement_scene_binding=dict(source_scene=str(scene),
            records_sha256={n: sha(output/n) for n in ['measurement_binding.json',
                'measurement_initial_state.json', 'initial_support_review.json', 'geometry_review.json']},
            original_tool_station_contract_sha256=sha(source/'contract.json'),
            builder_sha256=sha(output/Path(__file__).name),
            initial_object_placement_credited=False, qualification_transfer_allowed=False))
    (output/'contract.json').write_text(json.dumps(contract, indent=2)+'\n')
    review = dict(scope=__doc__, passed_initial_scene_checks=True,
        contract_sha256=sha(output/'contract.json'), original_joint_states_preserved=preserved,
        excessive_contacts=excessive, standing_support_diagnostic_passed=True,
        support_diagnostic_uses_privileged_own_pose=True, fresh_isolated_execution_required=True,
        qualified_grasp=False, qualified_paper_branch=False)
    (output/'review.json').write_text(json.dumps(review, indent=2)+'\n')
    print(json.dumps(review), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ['scene', 'source', 'standing', 'geometry', 'output']:
        p.add_argument(name, type=Path)
    a = p.parse_args()
    build(*(getattr(a, name).resolve() for name in ['scene', 'source', 'standing', 'geometry', 'output']))
