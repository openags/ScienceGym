"""Relocate a frozen full-room model and its exact asset bytes into one folder.

This packages scene inspection, not an executed experiment or a controller.
Absolute model asset paths and unused binary plugin dependencies are forbidden.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    scene,out=a.scene.resolve(),a.output.resolve()
    binding=json.loads((scene/'binding.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256'] and not binding['collision_plugins']
    assert sha(scene/'initial_state.json')==binding['initial_state_sha256']
    original=mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    assert original.nplugin==0
    tree=ET.parse(scene/'world.xml');compiler=tree.find('compiler')
    if compiler is not None:
        for name in ['assetdir','meshdir','texturedir']:
            if compiler.get(name):raise ValueError('Unexpected source asset directory override')
    out.mkdir(parents=True,exist_ok=False);(out/'assets').mkdir()
    files={};sources=[]
    for element in tree.iter():
        name=element.get('file')
        if name is None:continue
        if element.tag not in {'mesh','texture','hfield'}:raise ValueError('Unexpected external dependency')
        source=Path(name);source=source if source.is_absolute() else scene/source
        source=source.resolve();digest=sha(source);destination=Path('assets')/(digest+source.suffix.lower())
        if str(destination) not in files:
            shutil.copyfile(source,out/destination)
            files[str(destination)]=dict(sha256=digest,bytes=source.stat().st_size)
        assert sha(out/destination)==digest
        sources.append(dict(asset_name=element.get('name'),tag=element.tag,
            source=str(source.relative_to(ROOT)),packaged=str(destination),sha256=digest))
        element.set('file',destination.as_posix())
    tree.write(out/'world.xml',encoding='unicode')
    shutil.copyfile(scene/'initial_state.json',out/'initial_state.json')
    shutil.copyfile(scene/'binding.json',out/'source_binding.json')
    if (scene/'prepared_station.json').exists():
        assert sha(scene/'prepared_station.json')==binding['prepared_station_sha256']
        shutil.copyfile(scene/'prepared_station.json',out/'source_prepared_station.json')
    shutil.copyfile(__file__,out/Path(__file__).name)
    shutil.copyfile(HERE/'inspect_manipulation_scene.py',out/'inspect_manipulation_scene.py')
    attribution={
        'unitree_ros_LICENSE.txt':ROOT/'assets/unitree_g1_inspire_v1/vendor/unitree_ros/LICENSE',
        'unitree_Dex3_source.json':HERE/'analysis/g1_dex3_comparison_01/source.json',
        'laboratory_import.json':HERE/'runs/ftir_approach_11/laboratory_import.json',
        'nicolet_sources.json':ROOT/'assets/nicolet_6700_v1/sources.json',
        'pike_sources.json':ROOT/'assets/pike_integratir_dtgs_v1/sources.json',
        'support_source.json':ROOT/'assets/fisherbrand_12550a3_v1/source.json',
        'nicolet_font_license.txt':ROOT/'assets/nicolet_6700_v1/FONT_LICENSE.txt',
        'pike_font_license.txt':ROOT/'assets/pike_integratir_dtgs_v1/FONT_LICENSE.txt',
    }
    (out/'provenance').mkdir()
    for name,source in attribution.items():shutil.copyfile(source,out/'provenance'/name)
    combined=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    # File-path offsets are expected to change. All physics/rendering arrays
    # must remain byte-identical, including mesh/texture content and contacts.
    fields=[n for n in dir(original) if not n.startswith('_') and isinstance(getattr(original,n),np.ndarray)
            and not n.endswith('_pathadr')]
    invariants={n:np.array_equal(getattr(original,n),getattr(combined,n)) for n in fields}
    assert all(invariants.values()),[n for n,v in invariants.items() if not v]
    for path in out.rglob('*'):
        if path.is_file():files[str(path.relative_to(out))]=dict(sha256=sha(path),bytes=path.stat().st_size)
    report=dict(scope=__doc__,passed=True,world_sha256=sha(out/'world.xml'),
        source_world_sha256=binding['world_sha256'],source_binding_sha256=sha(scene/'binding.json'),
        original_asset_references=len(sources),unique_asset_files=len({s['packaged'] for s in sources}),
        compiled_array_invariants=invariants,mujoco_version=mujoco.__version__,files=files,sources=sources,
        all_model_asset_paths_relative=True,external_plugin_dependencies=0,
        scene_inspection_only=True,controller_included=False,qualified_complete_experiment=False,
        commands=['python inspect_manipulation_scene.py --check','python inspect_manipulation_scene.py --view'])
    (out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed','original_asset_references','unique_asset_files','external_plugin_dependencies']}),flush=True)


if __name__=='__main__':main()
