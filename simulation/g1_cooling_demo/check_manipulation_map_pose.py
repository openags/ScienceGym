"""Check native-depth map correction on retained manipulation sensor frames.

The observer receives public geometry, encoders/IMU and native camera pixels.
Native positions only render the sensor and score the estimate separately.
This does not execute or qualify a new manipulation attempt.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from carry_station_localization import localize_station
from device_contact_scope import sha
from frozen_collision_plugins import load
from rolling_foot_odometry import RollingFootOdometry
from tool_cameras import ToolCameras


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--times',type=float,nargs='+',default=[5.])
    a=parser.parse_args();run,robot,out=a.run,a.robot,a.output
    r=json.loads((run/'review.json').read_text())
    c=json.loads((run/'contract.json').read_text()) if (run/'contract.json').exists() else r
    assert r['trace_sha256']==sha(run/'trace.npz') and r['sensors_sha256']==sha(run/'sensors.npz')
    assert c['world_sha256']==sha(run/'world.xml')
    load(c.get('collision_plugins',[]),sha(Path('frozen_collision_plugins.py')))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
    origin=c['runtime_robot_state']['initial_xy_prior'] if 'runtime_robot_state' in c else r['initial_xy_prior_m']
    estimator=RollingFootOdometry(cm,cd,origin)
    with np.load(run/'trace.npz') as z:samples=z['samples']
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    selected={int(np.searchsorted(sensors['time_s'],t)) for t in a.times}
    if max(selected)>=len(sensors['time_s']):raise ValueError('Observation time outside retained execution')
    out.mkdir(exist_ok=False,parents=True);camera=ToolCameras(m);results=[]
    try:
        for i,t in enumerate(sensors['time_s']):
            if i>max(selected):break
            packet={k:v[i] for k,v in sensors.items()};packet['depth']=None
            estimator.update(packet)
            if i not in selected:continue
            before=cd.qpos[:3].copy();row=samples[min(int(np.searchsorted(samples[:,0],t)),len(samples)-1)]
            d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];mujoco.mj_forward(m,d)
            frames=camera.read(d)
            registered,registration=localize_station(cm,dict(packet,time_s=0.),frames['head_depth'],before[:2])
            name=f'{float(t):.3f}.npz'
            np.savez_compressed(out/name,**frames,**{k:v for k,v in packet.items() if k!='depth'},estimated_xy_m=before[:2])
            results.append(dict(time_s=float(t),before_error_m=(before-d.qpos[:3]).tolist(),
                after_error_m=(registered.qpos[:3]-d.qpos[:3]).tolist(),registration=registration,
                input_file=name,input_sha256=sha(out/name)))
    finally:camera.close()
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,frames=results,source_world_sha256=sha(run/'world.xml'),
        source_trace_sha256=sha(run/'trace.npz'),source_sensors_sha256=sha(run/'sensors.npz'),
        public_map_sha256=sha(robot),check_sha256=sha(out/Path(__file__).name),physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps([dict(time_s=x['time_s'],before=x['before_error_m'],after=x['after_error_m']) for x in results]))


if __name__=='__main__':main()
