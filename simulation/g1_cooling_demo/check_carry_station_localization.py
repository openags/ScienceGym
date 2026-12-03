"""Check depth-to-public-map localization after the retained carrying route.

The estimator receives only a native RGB-D frame, own encoders/IMU and the
preceding odometry estimate. Native root translation is used by the separate
error measurement only. No physical station-approach success is credited.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from map_localization import MapLocalization
from rolling_foot_odometry import RollingFootOdometry
from tool_cameras import ToolCameras


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--xy-only',action='store_true')
    a=parser.parse_args();run,robot,out=a.run,a.robot,a.output
    r=json.loads((run/'review.json').read_text());c=json.loads((run/'contract.json').read_text())
    assert r['passed_development_diagnostic'] and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and r['sensors_sha256']==sha(run/'sensors.npz')
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    with np.load(run/'trace.npz') as z:
        row=z['samples'][-1];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
    mujoco.mj_forward(m,d);camera=ToolCameras(m)
    try:images=camera.read(d)
    finally:camera.close()
    with np.load(run/'sensors.npz') as z:packet={k:z[k][-1].copy() for k in z.files}
    packet.update(time_s=0.,depth=None)
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
    odometry=RollingFootOdometry(cm,cd,r['navigation']['last_estimated_xy_m'])
    before=odometry.update(packet);mujoco.mj_camlight(cm,cd)
    h,w=images['head_depth'].shape;localizer=MapLocalization(cm,cd,width=w,height=h,pixel_center=.5,
        translation_axes=(0,1) if a.xy_only else (0,1,2))
    try:registration=localizer.register(images['head_depth'],iterations=12,max_depth_difference_m=.12,huber_scale_m=.008)
    finally:localizer.close()
    after=cd.qpos[:3].copy()
    out.mkdir(parents=True,exist_ok=False)
    Image.fromarray(images['head_rgb']).save(out/'head_rgb.png')
    np.savez_compressed(out/'sensor_inputs.npz',**images,**{k:v for k,v in packet.items() if k!='depth'},initial_estimated_position_m=before)
    for name in [Path(__file__).name,'map_localization.py','rolling_foot_odometry.py','tool_cameras.py','sensor_rendering.py']:
        (out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    truth=d.qpos[:3].copy()
    result=dict(scope=__doc__,registration=registration,translation_axes=list(localizer.translation_axes),before_error_m=float(np.linalg.norm(before-truth)),
        after_error_m=float(np.linalg.norm(after-truth)),before_xy_error_m=float(np.linalg.norm(before[:2]-truth[:2])),
        after_xy_error_m=float(np.linalg.norm(after[:2]-truth[:2])),
        source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
        source_sensors_sha256=sha(run/'sensors.npz'),public_robot_map_sha256=sha(robot),
        sensor_inputs_sha256=sha(out/'sensor_inputs.npz'),code_sha256={p.name:sha(p) for p in out.glob('*.py')},
        live_navigation_qualified=False,complete_experiment_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
