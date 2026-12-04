"""Offline estimator comparison on retained native sensors; no route success.

Only this evaluator sees the recorded root translation. Each estimator receives
the same encoders/IMU and explicit initial XY prior. Evaluator truth is linearly
interpolated over retained 1 ms states, never injected into either estimator.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from odometry import LegOdometry
from rolling_foot_odometry import RollingFootOdometry


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','output']:p.add_argument(n,type=Path)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    contract=json.loads((a.run/'contract.json').read_text());report=json.loads((a.run/'review.json').read_text())
    assert report['sensors_sha256']==sha(a.run/'sensors.npz') and report['trace_sha256']==sha(a.run/'trace.npz')
    with np.load(a.run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with np.load(a.run/'trace.npz') as z:states=z['samples'];initial=z['initial_qpos']
    times=sensors['time_s'];truth_time=np.r_[0.,states[:,0]];truth_position=np.vstack([initial[:3],states[:,1:4]])
    truth=np.column_stack([np.interp(times,truth_time,truth_position[:,i]) for i in range(3)])
    model=mujoco.MjModel.from_xml_path(str(a.robot));results={};estimates={}
    for name,cls in [('sole_center',LegOdometry),('source_contact_points',RollingFootOdometry)]:
        estimator=cls(model,mujoco.MjData(model),contract['initial_qpos'][:2]);positions=[]
        for i in range(len(times)):
            packet={k:v[i] for k,v in sensors.items()};packet['depth']=None
            positions.append(estimator.update(packet))
        values=np.asarray(positions);estimates[name]=values;error=np.linalg.norm(values[:,:2]-truth[:,:2],axis=1)
        results[name]=dict(final_xy_error_m=float(error[-1]),maximum_xy_error_m=float(error.max()),
            final_error_xy_m=(values[-1,:2]-truth[-1,:2]).tolist(),samples=len(values))
    np.savez_compressed(out/'positions.npz',time_s=times,evaluator_root=truth,**estimates)
    for name in [Path(__file__).name,'rolling_foot_odometry.py','odometry.py']:
        (out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,source_run=str(a.run.resolve()),results=results,
        controller_model_sha256=sha(a.robot),source_sensors_sha256=report['sensors_sha256'],
        source_trace_sha256=report['trace_sha256'],positions_sha256=sha(out/'positions.npz'),
        source_sha256={n:sha(out/n) for n in [Path(__file__).name,'rolling_foot_odometry.py','odometry.py']},
        native_route_reexecuted=False,qualified_navigation=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
