"""Compare the two native integration pipelines on retained contact states.

This validates the numerical-loop optimization only. It does not replay the
controller or qualify the retained probe's manipulation outcome.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run,out=a.run.resolve(),a.output.resolve()
    report=json.loads((run/'review.json').read_text())
    assert sha(run/'world.xml')==report['world_sha256'] and sha(run/'component_trace.npz')==report['component_trace_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));assert int(m.opt.integrator)!=int(mujoco.mjtIntegrator.mjINT_RK4)
    with np.load(run/'component_trace.npz') as z:
        samples=z['samples'];controls=z['motor_controls'];forces=z['external_wrist_generalized_forces']
    rows=[];addr=m.joint('probe_wrist_free').dofadr[0]
    for target in [0.,10.,22.]:
        row=samples[np.argmin(abs(samples[:,0]-target))];start=round(row[0]/m.opt.timestep)
        left=mujoco.MjData(m);right=mujoco.MjData(m)
        for d in [left,right]:
            d.time=row[0];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:1+m.nq+m.nv]
        dq=dv=0.;cost=[0.,0.]
        for step in range(start,start+200):
            for which,d in enumerate([left,right]):
                begin=time.perf_counter()
                if which:mujoco.mj_step1(m,d)
                else:mujoco.mj_forward(m,d)
                d.ctrl[:]=controls[step]
                d.qfrc_applied[addr:addr+6]=forces[step]
                if which:mujoco.mj_step2(m,d)
                else:mujoco.mj_step(m,d)
                cost[which]+=time.perf_counter()-begin
            dq=max(dq,float(np.max(abs(left.qpos-right.qpos))));dv=max(dv,float(np.max(abs(left.qvel-right.qvel))))
        rows.append(dict(start_time_s=float(row[0]),steps=200,maximum_qpos_difference=dq,maximum_qvel_difference=dv,
            wall_seconds=cost,passed=dq<1e-9 and dv<1e-8))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    result=dict(scope=__doc__,passed=all(r['passed'] for r in rows),cases=rows,
        source_review_sha256=sha(run/'review.json'),source_sha256=sha(out/Path(__file__).name),
        reference='https://mujoco.readthedocs.io/en/latest/programming/simulation.html',
        controller_replay=False,manipulation_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
