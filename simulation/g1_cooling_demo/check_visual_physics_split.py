"""Measure a physics/render split against identical native integration windows.

These short windows start from saved states and apply the same saved torques.
They measure an optimization only, not another manipulation success. The full
visual world is retained separately and every collidable geom stays physical.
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
from separate_visual_geometry import bind


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--steps',type=int,default=1000)
    args=parser.parse_args();run=args.run.resolve();out=args.output.resolve()
    if not 100<=args.steps<=10000:raise ValueError('Window length outside diagnostic bounds')
    contract=json.loads((run/'contract.json').read_text())
    assert sha(run/'world.xml')==contract['world_sha256']
    load(contract['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(run/'world.xml',out/'world.xml')
    for name in [Path(__file__).name,'separate_visual_geometry.py']:
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    revision=bind(out/'world.xml')
    (out/'revision.json').write_text(json.dumps(revision,indent=2)+'\n')
    models=[mujoco.MjModel.from_xml_path(str(p)) for p in [run/'world.xml',out/'world.xml']]
    with np.load(run/'trace.npz') as trace:
        controls=trace['motor_controls'];samples=trace['samples']
        starts=[(0,trace['initial_qpos'],trace['initial_qvel'])]
        for fraction in [.35,.8]:
            sample=samples[int(len(samples)*fraction)]
            step=round(float(sample[0])/models[0].opt.timestep)
            starts.append((step,sample[1:1+models[0].nq],sample[1+models[0].nq:]))
    rows=[]
    for start,q,v in starts:
        sequences=[];timings=[]
        for model in models:
            data=mujoco.MjData(model);data.qpos[:]=q;data.qvel[:]=v
            data.time=start*model.opt.timestep;mujoco.mj_forward(model,data)
            mujoco.mju_threadpool(data,4)
            sequence=[];begun=time.perf_counter()
            for control in controls[start:start+args.steps]:
                data.ctrl[:]=control;mujoco.mj_step(model,data)
                sequence.append(np.r_[data.qpos,data.qvel])
            timings.append(time.perf_counter()-begun);sequences.append(np.array(sequence))
        error=abs(sequences[0]-sequences[1]);nq=models[0].nq
        rows.append(dict(start_step=start,steps=len(error),maximum_q_error=float(error[:,:nq].max()),
            maximum_v_error=float(error[:,nq:].max()),baseline_wall_s=timings[0],candidate_wall_s=timings[1],
            speedup=timings[0]/timings[1]))
        print(json.dumps(rows[-1]),flush=True)
    result=dict(scope=__doc__,passed=all(r['maximum_q_error']<1e-9 and r['maximum_v_error']<1e-8 for r in rows),
        windows=rows,source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
        revision_sha256=sha(out/'revision.json'),source_sha256={p.name:sha(p) for p in out.glob('*.py')},
        new_successful_episodes=0,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
