"""Measure a bounded native replay prefix, checking the actual trace sampling clock.

This excludes controller, camera, monitoring and serialization work. It cannot
establish an end-to-end speedup or transfer qualification to another thread count.
"""
import argparse
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--seconds',type=float,default=.4)
    a=p.parse_args()
    if not 0.<a.seconds<=2.:p.error('Use a bounded prefix of at most two seconds')
    c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'review.json').read_text())
    assert sha(a.run/'world.xml')==c['world_sha256'] and sha(a.run/'trace.npz')==r['trace_sha256']
    with np.load(a.run/'trace.npz') as z:
        q=z['initial_qpos'];v=z['initial_qvel'];controls=z['motor_controls'];samples=z['samples']
    rows=[]
    for threads in [0,1,4]:
        m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
        d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d)
        if threads:mujoco.mju_threadpool(d,threads)
        steps=min(len(controls),round(a.seconds/m.opt.timestep))
        # Trace samples contain post-step states at a 1 ms interval. Infer
        # and validate that interval instead of assuming native-step rows.
        interval=float(samples[1,0]-samples[0,0]);stride=round(interval/m.opt.timestep)
        assert stride>0 and abs(interval-stride*m.opt.timestep)<1e-10
        assert abs(samples[0,0]-m.opt.timestep)<1e-10
        compared=0;qerr=verr=0.;started=time.monotonic()
        for step in range(steps):
            d.ctrl[:]=controls[step];mujoco.mj_step(m,d)
            if step%stride==0:
                row=samples[compared];assert abs(row[0]-d.time)<1e-8
                qerr=max(qerr,float(np.max(abs(row[1:1+m.nq]-d.qpos))))
                verr=max(verr,float(np.max(abs(row[1+m.nq:]-d.qvel))));compared+=1
        elapsed=time.monotonic()-started
        rows.append(dict(threadpool_workers=threads,native_steps=steps,simulated_seconds=float(d.time),
            wall_seconds=elapsed,sample_stride_native_steps=stride,compared_samples=compared,
            maximum_qpos_error=qerr,maximum_qvel_error=verr,
            replay_matches=qerr<1e-9 and verr<1e-8))
        print(json.dumps(rows[-1]),flush=True)
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,source_trace_sha256=r['trace_sha256'],source_world_sha256=c['world_sha256'],
        source_sha256=sha(a.output/Path(__file__).name),rows=rows,
        all_prefixes_replayed=all(row['replay_matches'] for row in rows),
        production_configuration_changed=False,qualification_transferred=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    raise SystemExit(0 if result['all_prefixes_replayed'] else 1)


if __name__=='__main__':main()
