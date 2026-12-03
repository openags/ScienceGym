"""Compare native collision cost at the same authored complete-room start.

No state is advanced and no contact is disabled. Timing is a collision-query
diagnostic, not whole-demo throughput or physical qualification.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['baseline','candidate','output']:p.add_argument(n,type=Path)
    a=p.parse_args();rows=[]
    for path in [a.baseline,a.candidate]:
        path=path.resolve();b=json.loads((path/'binding.json').read_text())
        assert sha(path/'world.xml')==b['world_sha256'] and sha(path/'initial_state.json')==b['initial_state_sha256']
        load(b['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
        m=mujoco.MjModel.from_xml_path(str(path/'world.xml'));d=mujoco.MjData(m)
        q=json.loads((path/'initial_state.json').read_text());d.qpos[:],d.qvel[:]=q['qpos'],q['qvel']
        mujoco.mj_forward(m,d)
        for _ in range(5):mujoco.mj_collision(m,d)
        timing=[]
        for _ in range(30):
            t=time.perf_counter();mujoco.mj_collision(m,d);timing.append(time.perf_counter()-t)
        rows.append(dict(scene=str(path),world_sha256=b['world_sha256'],initial_state_sha256=b['initial_state_sha256'],
            geoms=int(m.ngeom),contacts=int(d.ncon),queries=len(timing),median_collision_seconds=float(np.median(timing)),
            minimum_collision_seconds=min(timing),maximum_collision_seconds=max(timing)))
    if rows[0]['initial_state_sha256']!=rows[1]['initial_state_sha256']:raise ValueError('Initial joint/object states differ')
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,cases=rows,median_collision_speedup=rows[0]['median_collision_seconds']/rows[1]['median_collision_seconds'],
        same_initial_state=True,contacts_disabled=False,mujoco_version=mujoco.__version__,source_sha256=sha(out/Path(__file__).name),qualified_demo=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
