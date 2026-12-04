"""Exercise inherited own-robot clearance against recorded wrist near-collisions.

Uses actual recorded configurations and the public robot predictor. This is
an offline controller-hook regression, not a dynamic carry qualification.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import mujoco
import numpy as np

from carry_tool_actor import ToolActor as Carry
from inspection_tool_actor import ToolActor as Inspect
from visual_tool_actor import ToolActor as Visual
from robot_separation import RobotSeparation
from evaluate_tool_actuation_recording import rows,sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('recording',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run,out=a.recording.resolve(),a.output.resolve();result=json.loads((run/'result.json').read_text())
    assert sha(run/'trace.npz')==result['trace_sha256']
    plant=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    public=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));qmap=[];vmap=[]
    for j in range(public.njnt):
        source=plant.joint(public.joint(j).name);free=public.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+(7 if free else 1)))
        vmap.extend(range(source.dofadr[0],source.dofadr[0]+(6 if free else 1)))
    requested=[39.5,39.6748];states=[]
    with zipfile.ZipFile(run/'trace.npz') as z:
        times=rows(z,'time')
        for t in requested:
            i=int(np.argmin(abs(times-t)));states.append((float(times[i]),rows(z,'qpos',i,i+1)[0,qmap],rows(z,'qvel',i,i+1)[0,vmap]))
    measurements=[]
    for cls in [Visual,Carry,Inspect]:
        for k,(t,q,v) in enumerate(states):
            actor=cls.__new__(cls);actor.d=mujoco.MjData(public);actor.d.qpos[:]=q;actor.d.qvel[:]=v
            mujoco.mj_forward(public,actor.d);actor.balance=SimpleNamespace(self_separation_constraints=[])
            actor.own_separation=RobotSeparation(public,[('right_wrist_roll_link_collision_0','dex3_right_geom_1')],
                margin=.0008,activation=.004,frequency=20.)
            actor.next_balance=0.;actor.phase='hold';error=None
            try:actor.before_target(t,.001)
            except RuntimeError as e:error=str(e)
            constrained=bool(actor.balance.self_separation_constraints)
            expected=constrained and error is None if k==0 else error=='Controller geometry entered a protected self-collision pair'
            measurements.append(dict(actor_module=cls.__module__,time_s=t,constraints_generated=constrained,
                rejected_unsafe_state=error is not None,error=error,passed=expected))
    out.mkdir(parents=True,exist_ok=False);sources={}
    for n in [Path(__file__).name,'carry_tool_actor.py','inspection_tool_actor.py','visual_tool_actor.py','robot_separation.py']:
        (out/n).write_bytes(Path(__file__).with_name(n).read_bytes());sources[n]=sha(out/n)
    report=dict(scope=__doc__,source_result_sha256=sha(run/'result.json'),source_trace_sha256=result['trace_sha256'],
        public_model_sha256=sha(run/'controller_model/world.xml'),source_sha256=sources,measurements=measurements,
        passed=all(r['passed'] for r in measurements),qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
