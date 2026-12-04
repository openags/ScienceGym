"""Attribute native collision cost with bounded diagnostic contact omissions.

Omission cases are not executable task models. No output scene is exported,
physical time never advances, and no qualification uses their filtered contacts.
Every case uses the same Python callback logic, including the unfiltered case.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from static_box_collision import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    contract=json.loads((run/'contract.json').read_text())
    result=json.loads((run/'result.json').read_text())
    assert not contract.get('collision_plugins')
    assert sha(run/'world.xml')==contract['model_sha256']
    assert sha(run/'trace.npz')==result['trace_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    def kind(body):
        while body:
            name=m.body(int(body)).name
            if name=='tweezer':return 1
            if name=='carrier_tray':return 2
            if name=='lab_nicolet':return 4
            if name=='pelvis':return 8
            body=m.body_parentid[body]
        return 16
    groups=[kind(int(b)) for b in m.geom_bodyid]
    names={1:'tweezer',2:'tray',4:'ftir',8:'robot',16:'other_environment'}
    pairs=Counter()
    def count(model,data,a,b):
        pairs[tuple(sorted([names[groups[a]],names[groups[b]]]))]+=1
        return 0
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,source_world_sha256=sha(run/'world.xml'),
        source_trace_sha256=result['trace_sha256'],source_script_sha256=sha(__file__),rows=[])
    with np.load(run/'trace.npz') as z:
        t=z['time'].copy();q=z['qpos'].copy();v=z['qvel'].copy()
    try:
        for target in [0.,55.,88.]:
            i=int(np.argmin(abs(t-target)));mujoco.set_mjcb_contactfilter(None)
            d.qpos[:]=q[i];d.qvel[:]=v[i];mujoco.mj_forward(m,d)
            mujoco.set_mjcb_contactfilter(count);pairs.clear();mujoco.mj_collision(m,d)
            row=dict(time_s=float(t[i]),candidate_pairs={':'.join(k):v for k,v in pairs.items()},cases=[])
            for mask,label in [(0,'unfiltered'),*names.items()]:
                def omit(model,data,a,b,mask=mask):
                    return int(bool((groups[a]|groups[b])&mask))
                mujoco.set_mjcb_contactfilter(omit)
                for _ in range(3):mujoco.mj_collision(m,d)
                times=[]
                for _ in range(30):
                    start=time.perf_counter();mujoco.mj_collision(m,d);times.append(time.perf_counter()-start)
                row['cases'].append(dict(omitted_group=label,median_collision_s=float(np.median(times)),contacts=int(d.ncon)))
            report['rows'].append(row);print(json.dumps(row),flush=True)
    finally:
        mujoco.set_mjcb_contactfilter(None)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
