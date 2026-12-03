"""Inspect the packaged scene at its declared initial state; no robot task replay."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import mujoco


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true');parser.add_argument('--view',action='store_true')
    args=parser.parse_args();root=Path(__file__).resolve().parent
    manifest=json.loads((root/'manifest.json').read_text())
    for name,entry in manifest['files'].items():
        path=(root/name).resolve()
        if not path.is_relative_to(root):raise ValueError('External dependency in manifest')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']:raise ValueError('Changed file: '+name)
    for element in ET.parse(root/'world.xml').iter():
        if element.get('file'):
            path=(root/element.get('file')).resolve()
            if Path(element.get('file')).is_absolute() or not path.is_relative_to(root):
                raise ValueError('Model references an external asset')
    model=mujoco.MjModel.from_xml_path(str(root/'world.xml'))
    initial=json.loads((root/'initial_state.json').read_text());data=mujoco.MjData(model)
    data.qpos[:]=initial['qpos'];data.qvel[:]=initial['qvel'];mujoco.mj_forward(model,data)
    assert model.nu==43 and model.neq==0 and model.nplugin==0
    print(json.dumps(dict(passed=True,assets=manifest['unique_asset_files'],robot_motors=model.nu,
        external_plugins=model.nplugin,view_is_initial_scene_only=True)),flush=True)
    if args.view:
        from mujoco import viewer as viewer_module
        with viewer_module.launch_passive(model,data) as viewer:
            viewer.opt.geomgroup[3]=0;viewer.opt.sitegroup[:]=0
            while viewer.is_running():viewer.sync();time.sleep(.03)


if __name__=='__main__':main()
