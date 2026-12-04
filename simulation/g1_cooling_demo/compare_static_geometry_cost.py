"""Compare a world-static candidate with the original at identical initial states.

Both diagnostics start from recorded q/v, without restoring source sleep or
solver history. Matching each other does not establish source-run continuity.
Every shape and original contact limit is retained. Timing covers native
steps under the current concurrent workload, not controller/rendering cost.
"""
import argparse
import json
from pathlib import Path
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from probe_observed_rim_flip import original_guard_contract
from sample_contact_checks import CachedToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','candidate','output']:p.add_argument(name,type=Path)
    p.add_argument('--times',nargs='+',type=float,default=[0.,32.5])
    p.add_argument('--seconds',type=float,default=.02)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    candidate=json.loads((a.candidate/'review.json').read_text())
    assert c['world_sha256']==sha(run/'world.xml')==candidate['source_model_sha256']
    assert candidate['passed_geometry_and_inertia'] and candidate['selected_model_sha256']==sha(a.candidate/'world.xml')
    assert r['trace_sha256']==sha(run/'trace.npz') and r['contract_sha256']==sha(run/'contract.json')
    period=float(c['physics_timestep_s']);count=round(a.seconds/period)
    if not 0<count<=4000:raise ValueError('Use at most 4000 native steps per case')
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    laboratory=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    physical=original_guard_contract(run);results=[];initial=[]
    with np.load(run/'trace.npz') as z:
        for requested in a.times:
            if requested==0.:initial.append((0.,z['initial_qpos'].copy(),z['initial_qvel'].copy(),0))
            else:
                row=z['samples'][round(requested/.001)]
                initial.append((float(row[0]),None,None,row.copy()))
    baseline={};models=[('original',run/'world.xml'),('world_static',a.candidate/'world.xml')]
    mujoco.set_mjcb_time(time.perf_counter)
    try:
        for variant,file in models:
            m=mujoco.MjModel.from_xml_path(str(file));m.opt.timestep=period
            guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),laboratory)
            for case,(start,q,v,row) in enumerate(initial):
                if q is None:q=row[1:1+m.nq];v=row[1+m.nq:]
                first=round(start/period)
                with zipfile.ZipFile(run/'trace.npz') as z:commands=rows(z,'motor_controls',first,first+count)
                assert len(commands)==count
                d=mujoco.MjData(m);d.qpos[:]=q;d.qvel[:]=v;d.time=start
                mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
                for timer in d.timer:timer.duration=0.;timer.number=0
                positions=[];velocities=[];contact_counts=[];violation=None;native_seconds=0.
                for command in commands:
                    d.ctrl[:]=command;began=time.perf_counter();mujoco.mj_step(m,d);native_seconds+=time.perf_counter()-began
                    positions.append(d.qpos.copy());velocities.append(d.qvel.copy());contact_counts.append(int(d.ncon))
                    if violation is None:violation=guard.first_violation(d,d.time-period)
                    if np.any(d.warning.number) or not np.isfinite(d.qpos).all():break
                positions=np.asarray(positions);velocities=np.asarray(velocities)
                if variant=='original':baseline[case]=(positions.copy(),velocities.copy(),contact_counts.copy(),native_seconds)
                reference=baseline[case]
                qerr=float(np.max(abs(positions-reference[0]))) if positions.shape==reference[0].shape else None
                verr=float(np.max(abs(velocities-reference[1]))) if velocities.shape==reference[1].shape else None
                name=f'{variant}_{case:02d}.npz'
                np.savez_compressed(out/name,qpos=positions,qvel=velocities,contact_counts=contact_counts)
                timers={name:dict(calls=int(d.timer[index].number),seconds=float(d.timer[index].duration))
                        for name,index in mujoco.mjtTimer.__members__.items() if name!='mjNTIMER'}
                item=dict(variant=variant,start_s=start,native_steps=len(positions),native_wall_s=native_seconds,
                    speedup_vs_original=reference[3]/native_seconds,maximum_q_difference=qerr,maximum_v_difference=verr,
                    exact_state_match=np.array_equal(positions,reference[0]) and np.array_equal(velocities,reference[1]),
                    within_original_replay_tolerance=qerr is not None and verr is not None and max(qerr,verr)<1e-10,
                    contact_counts_match=contact_counts==reference[2],first_original_bound_violation=violation,
                    warning_counts=d.warning.number.tolist(),timers=timers,trace_file=name,trace_sha256=sha(out/name))
                results.append(item);print(json.dumps({k:v for k,v in item.items() if k!='timers'}),flush=True)
                report=dict(scope=__doc__,cases=results,all_cases_finished=len(results)==len(models)*len(initial),
                    native_period_s=period,worker_threads=4,source_contract_sha256=sha(run/'contract.json'),
                    source_trace_sha256=r['trace_sha256'],candidate_review_sha256=sha(a.candidate/'review.json'),
                    source_sha256=sha(out/Path(__file__).name),plant_history_restored=False,
                    controller_reexecuted=False,full_trajectory_equivalence_checked=False,
                    production_model_changed=False,complete_demo_qualified=False)
                (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
                del d
            del m
    finally:mujoco.set_mjcb_time(None)


if __name__=='__main__':main()
