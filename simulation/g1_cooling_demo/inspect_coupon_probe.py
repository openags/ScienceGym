"""Locate contact problems in sampled probe states; no fresh-run qualification."""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run,out=a.run.resolve(),a.output.resolve();r=json.loads((run/'review.json').read_text())
    assert sha(run/'world.xml')==r['world_sha256'] and sha(run/'component_trace.npz')==r['component_trace_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m);bid=m.body('optical_witness_white').id
    with np.load(run/'component_trace.npz') as z:
        samples=z['samples'];controls=z['motor_controls'];forces=z['external_wrist_generalized_forces']
    wa=m.joint('probe_wrist_free').dofadr[0];rows=[]
    for row in samples:
        d.time=row[0];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:1+m.nq+m.nv]
        index=round((row[0]-m.opt.timestep)/m.opt.timestep);d.ctrl[:]=controls[index];d.qfrc_applied[wa:wa+6]=forces[index]
        mujoco.mj_forward(m,d);worst=None
        for ci,c in enumerate(d.contact):
            if bid not in m.geom_bodyid[c.geom]:continue
            if c.dist<-.00002 and (worst is None or -c.dist>worst['penetration_m']):
                f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f)
                worst=dict(time_s=float(row[0]),penetration_m=-float(c.dist),normal_force_n=float(f[0]),
                    geoms=[m.geom(int(g)).name for g in c.geom],position_m=c.pos.tolist(),
                    specimen_speed_m_s=float(np.linalg.norm(d.joint('optical_witness_white_free').qvel[:3])))
        if worst:rows.append(worst)
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    result=dict(scope=__doc__,source_review_sha256=sha(run/'review.json'),sampled_states=len(samples),
        violating_sampled_states=len(rows),first_violation=rows[0] if rows else None,
        worst_samples=sorted(rows,key=lambda x:-x['penetration_m'])[:20],
        source_sha256=sha(out/Path(__file__).name),physical_replay=False,qualified_manipulation=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
