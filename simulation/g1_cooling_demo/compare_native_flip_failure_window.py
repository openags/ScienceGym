"""Reproduce the full loaded-turn prefix, then fork its native state in memory.

Only after an unchanged copied baseline exactly reproduces the recorded
failure are smaller integration periods compared on identical commands.
This preserves native sleep/solver history in one process; no disk checkpoint,
closed-loop success, continuous demo or new production model is asserted.
"""
import argparse
import json
from pathlib import Path
import signal
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from probe_observed_rim_flip import original_guard_contract
from sample_contact_checks import CachedToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','copy_check','output']:p.add_argument(key,type=Path)
    p.add_argument('--start',type=float,default=16.5);a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    check=json.loads(a.copy_check.read_text())
    assert check['passed'] and check['source_contract_sha256']==sha(run/'contract.json')
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and c['physics_timestep_s']==.0000125
    period=c['physics_timestep_s'];first=round(a.start/period)
    if first%80 or not 0.<r['simulated_seconds']-a.start<=1.:raise ValueError('Use an aligned final window of at most one second')
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,status='replaying_original_prefix',source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=r['trace_sha256'],source_model_sha256=c['world_sha256'],
        native_copy_check_sha256=sha(a.copy_check),source_sha256=sha(out/Path(__file__).name),cases=[],
        production_model_changed=False,source_bounds_changed=False,closed_loop_controller_executed=False,complete_demo_qualified=False)
    def save():(out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    save();stop={'signal':None};old={n:signal.signal(n,lambda n,f:stop.update(signal=n)) for n in [signal.SIGINT,signal.SIGTERM]}
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=period;d=mujoco.MjData(m)
    with np.load(run/'trace.npz') as z:
        d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel'];samples=z['samples'];fq=z['final_qpos'];fv=z['final_qvel']
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    physical=original_guard_contract(run)
    guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    source_q=source_v=0.;prefix_steps=0;started=time.monotonic()
    def compare_sample(index,data):
        nonlocal source_q,source_v
        if index%80==0:
            row=samples[index//80];assert abs(row[0]-data.time)<1e-8
            source_q=max(source_q,float(np.max(abs(row[1:1+m.nq]-data.qpos))))
            source_v=max(source_v,float(np.max(abs(row[1+m.nq:]-data.qvel))))
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran and shape[1]==m.nu;stride=dtype.itemsize*m.nu
            for index in range(0,first,80):
                if stop['signal']:raise RuntimeError('Interrupted; partial native state retained, no resumable checkpoint claimed')
                block=np.frombuffer(stream.read(80*stride),dtype=dtype).reshape(80,m.nu)
                if not np.all(block==block[0]):raise ValueError('Commands changed inside a declared 1 ms control interval')
                d.ctrl[:]=block[0];mujoco.mj_step(m,d);compare_sample(index,d)
                if max(source_q,source_v)>1e-10:raise ValueError('Original prefix did not reproduce; attribution is disallowed')
                mujoco.mj_step(m,d,nstep=79);prefix_steps=index+80
                if np.any(d.warning.number):raise RuntimeError('Native warning in source prefix')
                if prefix_steps%160000==0:
                    report.update(prefix_native_steps=prefix_steps,maximum_prefix_q_error=source_q,maximum_prefix_v_error=source_v)
                    save();print(json.dumps(dict(time_s=float(d.time),maximum_q_error=source_q,maximum_v_error=source_v,stage='prefix')),flush=True)
            count=shape[0]-first
            if not 0<count<=80001:raise ValueError('Unexpected remaining window size')
            window=np.frombuffer(stream.read(count*stride),dtype=dtype).reshape(count,m.nu).copy()
            assert stream.read(1)==b''
        report.update(status='comparing_native_copies',prefix_native_steps=prefix_steps,
            maximum_prefix_q_error=source_q,maximum_prefix_v_error=source_v,checkpoint_time_s=float(d.time))
        save();np.savez_compressed(out/'checkpoint_qv_diagnostic_only.npz',qpos=d.qpos,qvel=d.qvel)
        for label,substeps in [('unchanged',1),('half_period',2),('quarter_period',4)]:
            m.opt.timestep=period/substeps;trial=mujoco.MjData(m);mujoco.mj_copyData(trial,m,d);mujoco.mju_threadpool(trial,4)
            peak=0.;violation=None;warning=False;states=[];rows=[];case_start=time.monotonic();source_q=source_v=0.
            for offset,command in enumerate(window):
                if stop['signal']:raise RuntimeError('Interrupted during native-window comparison')
                trial.ctrl[:]=command
                for sub in range(substeps):
                    mujoco.mj_step(m,trial)
                    current=guard.first_violation(trial,trial.time-m.opt.timestep)
                    if violation is None and current is not None:violation=current
                    if trial.ncon:peak=max(peak,float(np.max(-trial.contact.dist)))
                    if np.any(trial.warning.number) or not np.isfinite(trial.qpos).all():warning=True;break
                if label=='unchanged':compare_sample(first+offset,trial)
                if offset%80==0:
                    states.append(np.r_[trial.time,trial.qpos,trial.qvel]);rows.append([trial.time,peak])
                if warning:break
            if label=='unchanged':
                source_q=max(source_q,float(np.max(abs(fq-trial.qpos))))
                source_v=max(source_v,float(np.max(abs(fv-trial.qvel))))
            np.savez_compressed(out/(label+'.npz'),samples=np.asarray(states),depths=np.asarray(rows),final_qpos=trial.qpos,final_qvel=trial.qvel)
            item=dict(variant=label,native_period_s=float(m.opt.timestep),substeps_per_original_step=substeps,
                source_commands_consumed=offset+1,completed=offset+1==len(window) and not warning,
                first_original_bound_violation=violation,maximum_all_contact_depth_m=peak,native_warning=warning,
                maximum_source_q_error=source_q if label=='unchanged' else None,
                maximum_source_v_error=source_v if label=='unchanged' else None,
                wall_seconds=time.monotonic()-case_start,trace_sha256=sha(out/(label+'.npz')))
            report['cases'].append(item);save();print(json.dumps(item),flush=True);del trial
            if label=='unchanged':
                original=r['violation']
                reproduced=(source_q<1e-10 and source_v<1e-10 and violation is not None
                    and violation['parts']==original['parts'] and abs(violation['time_s']-original['time_s'])<1e-10
                    and abs(violation['penetration_m']-original['penetration_m'])<1e-12)
                report['unchanged_baseline_reproduced']=reproduced;save()
                if not reproduced:raise ValueError('Copied unchanged window did not reproduce the original failure; alternatives not evaluated')
        report['status']='window_comparison_complete';save()
    except Exception as error:
        report.update(status='failed',failure=str(error),prefix_native_steps=prefix_steps)
        np.savez_compressed(out/'partial_qv_diagnostic_only.npz',time_s=d.time,qpos=d.qpos,qvel=d.qvel)
        save();raise
    finally:
        for n,handler in old.items():signal.signal(n,handler)
        report['wall_seconds']=time.monotonic()-started;save()


if __name__=='__main__':main()
