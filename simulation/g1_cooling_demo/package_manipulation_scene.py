"""Relocate a frozen full-room model and its exact asset bytes into one folder.

Default mode packages scene inspection. --policy-model exports the prepared
FTIR inputs for independent policies without controller code or recordings.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def _policy_assets(model,out,files,*,public_hashes=None):
    """Copy only MJCF references. Keep the isolated public XML byte-identical."""
    xml=ET.parse(model/'world.xml')
    compiler=xml.find('compiler')
    opts=compiler.attrib.copy() if compiler is not None else {}
    public=public_hashes is not None
    dest=out/'actor_bundle/model' if public else out
    dest.mkdir(parents=True,exist_ok=True)
    for node in xml.iter():
        name=node.get('file')
        if not name:continue
        if node.tag not in ('mesh','texture','hfield') or opts.get('strippath')=='true':
            raise ValueError('Expected a self-contained model with external mesh, texture or height data')
        directory={'mesh':'meshdir','texture':'texturedir'}.get(node.tag,'assetdir')
        rel=Path(opts.get(directory,opts.get('assetdir','')))/name
        source=(model/rel).resolve(strict=True)
        suffix=source.suffix.lower()
        if suffix not in {'.msh','.obj','.stl','.png','.hfield'}:
            raise ValueError('Unexpected asset type: '+suffix)
        digest=sha(source)
        if public:
            if (rel.is_absolute() or '..' in rel.parts or rel.parts[0] not in ('meshes','textures')
                    or not source.is_relative_to(model)
                    or public_hashes.get((Path('actor_bundle/model')/rel).as_posix())!=digest):
                raise ValueError('Public asset is outside the verified bundle: '+name)
            target=dest/rel
        else:
            # Reuse an identical public asset if the lab references it too.
            key=digest+suffix
            target=files.get(key,out/'assets'/key)
            if not node.get('name'):node.set('name',Path(name).stem)
            node.set('file',target.relative_to(out).as_posix())
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,target)
            if sha(target)!=digest:raise ValueError('Asset changed during export: '+name)
        files[digest+suffix]=target
    if public:
        shutil.copyfile(model/'world.xml',dest/'world.xml')
    else:
        for key in ('assetdir','meshdir','texturedir'):
            if compiler is not None:compiler.attrib.pop(key,None)
        xml.write(dest/'world.xml',encoding='utf-8')


def _compiled(world):
    """Compare compiled content across relocation without retaining two large plants."""
    from laboratory_actuation import ftir_motor_ids
    m=mujoco.MjModel.from_xml_path(str(world))
    if m.nplugin or m.neq:
        raise ValueError('Expected a plugin-free, unconstrained FTIR plant')
    motors=[m.actuator(int(i)).name for i in ftir_motor_ids(m)]
    arrays={k:hashlib.sha256(np.ascontiguousarray(a)).hexdigest()
            for k in dir(m) if not k.startswith('_') and not k.endswith('_pathadr')
            and isinstance(a:=getattr(m,k),np.ndarray)}
    return (m.nu,m.nq,m.nv,motors,arrays)


def export_policy_inputs(scene,out,public,instrument_contract=None,setup=None):
    stage=instrument_contract or scene/'placement/stage78/contract.json'
    setup=setup or stage.parent/'prepared_setup_review.json'
    receipt=public.parents[1]/'actor_isolation.json'
    iso=json.loads(receipt.read_bytes())
    c=json.loads((scene/'contract.json').read_bytes())
    bg=json.loads(stage.read_bytes())
    world=sha(scene/'world.xml')
    declaration=c['public_static_equipment_map']
    if (world!=c['model_sha256'] or sha(scene/'laboratory_import.json')!=c['laboratory_import_sha256']
            or sha(setup)!=bg['prepared_setup_review_sha256']):
        raise ValueError('Prepared plant, laboratory import or instrument setup hash mismatch')
    if (iso['passed'] is not True or iso['bundled_model_sha256']!=sha(public/'world.xml')
            or iso['source_model_sha256']!=declaration['public_model_sha256']
            or declaration['live_object_state_available'] is not False):
        raise ValueError('Mismatched public robot bundle')
    override=bg['world_sha256']!=world
    if override and instrument_contract is None:
        raise ValueError('A separate instrument setup requires an explicit --instrument-contract')
    if out.is_relative_to(public):
        raise ValueError('Do not expose the prepared plant through the public model mount')
    out.mkdir(parents=True,exist_ok=False)
    files={}
    _policy_assets(public,out,files,public_hashes={r['path']:r['sha256'] for r in iso['input_files']})
    _policy_assets(scene,out,files)
    source=_compiled(scene/'world.xml')
    if source[0]!=44 or source[1:3]!=(len(c['initial_qpos']),len(c['initial_qvel'])):
        raise ValueError('Incomplete 44-channel FTIR plant or incompatible initial state')
    relocated=_compiled(out/'world.xml')
    if source!=relocated:
        changed=[k for k,v in source[4].items() if relocated[4].get(k)!=v]
        raise ValueError(f'Plant changed in relocation: {changed[:12]}')
    robot=_compiled(out/'actor_bundle/model/world.xml')
    if robot[0]!=43 or robot[3]!=source[3]:
        raise ValueError('Public and private motor ordering differs')
    shutil.copyfile(receipt,out/'actor_isolation.json')
    shutil.copyfile(scene/'laboratory_import.json',out/'laboratory_import.json')
    c['model_sha256']=sha(out/'world.xml')
    (out/'contract.json').write_bytes(json.dumps(c,indent=2).encode())
    target=out/'placement/stage78'
    target.mkdir(parents=True)
    shutil.copyfile(setup,target/'prepared_setup_review.json')
    if override:
        shutil.copyfile(stage,target/'contract.json')
    else:
        bg['world_sha256']=c['model_sha256']
        (target/'contract.json').write_bytes(json.dumps(bg,indent=2).encode())
    report=dict(scope='FTIR independent policy inputs only',mujoco_version=mujoco.__version__,
                source_world_sha256=world,source_contract_sha256=sha(scene/'contract.json'),
                source_instrument_sha256=sha(stage),world_sha256=c['model_sha256'],
                public_model='actor_bundle/model',unique_asset_files=len(files),
                replay_options=['--instrument-contract','placement/stage78/contract.json'] if override else [],
                files={p.relative_to(out).as_posix():sha(p) for p in sorted(out.rglob('*')) if p.is_file()})
    (out/'manifest.json').write_bytes(json.dumps(report,indent=2).encode())
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--policy-model',type=Path,help='Verified actor_bundle/model for independent FTIR recording')
    p.add_argument('--instrument-contract',type=Path)
    p.add_argument('--setup',type=Path)
    a=p.parse_args()
    scene,out=a.scene.resolve(),a.output.resolve()
    if a.policy_model:
        report=export_policy_inputs(scene,out,a.policy_model.resolve(),a.instrument_contract,a.setup)
        print(json.dumps({k:v for k,v in report.items() if k!='files'}))
        return
    if a.instrument_contract or a.setup:p.error('Use --policy-model when exporting instrument inputs')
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
