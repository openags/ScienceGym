"""Record native camera views of a declared offline flip-planning hypothesis.

These pictures test future observability only. They are not executed states,
grasp evidence, task completion or a substitute for the live camera recording.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from coupon_camera_observation import camera_arguments
from device_contact_scope import sha
from tool_cameras import ToolCameras


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','geometry','inputs','output']:p.add_argument(name,type=Path)
    a=p.parse_args();gr=json.loads((a.geometry/'review.json').read_text());er=json.loads((a.inputs/'review.json').read_text())
    assert gr['passed_dense_geometry'] and gr['source_world_sha256']==sha(a.source/'world.xml')
    assert er['passed'] and er['public_model_sha256']==sha(er['public_model'])
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(er['public_model']);own=mujoco.MjData(cm)
    with np.load(a.geometry/'reviewed_key_states.npz') as z:states=z['qpos']
    camera=ToolCameras(m,height=720,width=1280);a.output.mkdir(parents=True,exist_ok=False);records=[]
    try:
        for i in [44,56,80]:
            d.qpos[:]=states[i];mujoco.mj_forward(m,d)
            for j in range(cm.njnt):own.joint(cm.joint(j).name).qpos[:]=d.joint(cm.joint(j).name).qpos
            mujoco.mj_forward(cm,own);images=camera.read(d)
            args=camera_arguments(cm,own,images['head_depth'],'lab_part_429')
            name=f'planned_camera_{i:03d}'
            np.savez_compressed(a.output/(name+'.npz'),rgb=images['head_rgb'],depth=images['head_depth'],
                world_from_depth_camera=args[1],world_from_rgb_camera=args[2],depth_fovy=args[3],rgb_fovy=args[4],bounds=args[5])
            Image.fromarray(images['head_rgb']).save(a.output/(name+'.png'))
            records.append(dict(index=i,frame=name+'.npz',sha256=sha(a.output/(name+'.npz'))))
    finally:camera.close()
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,records=records,source_geometry_sha256=sha(a.geometry/'review.json'),
        source_states_sha256=sha(a.geometry/'reviewed_key_states.npz'),source_world_sha256=gr['source_world_sha256'],
        public_model_sha256=er['public_model_sha256'],source_sha256=sha(a.output/Path(__file__).name),
        images_from_planning_hypothesis=True,live_camera_qualification=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
