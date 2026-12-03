"""Cache exact native states for bounded diagnostic continuations.

Replays recorded motor commands from the original initial state, including
MuJoCo sleeping history. Saved states are for diagnostics only; they do not
count as fresh autonomous pickup or independent task qualification.
"""
import argparse
import json
from pathlib import Path
import pickle
import time
import zipfile

import mujoco
import numpy as np

from evaluate_tool_actuation_recording import rows, sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('recording',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--phases',nargs='+',default=['hold','lower'])
    a=p.parse_args();run,out=a.recording.resolve(),a.output.resolve()
    result=json.loads((run/'result.json').read_text());contract=json.loads((run/'contract.json').read_text())
    assert sha(run/'contract.json')==result['contract_sha256']
    assert sha(run/'trace.npz')==result['trace_sha256']
    assert sha(run/'world.xml')==contract['model_sha256']
    if contract.get('collision_plugins') or contract.get('integration_period_schedule'):
        raise ValueError('This cache requires the declared fixed-period native model without plugins')
    changes=json.loads((run/'events.json').read_text())
    selected={phase:next(e['time_s'] for e in changes if e.get('phase')==phase) for phase in a.phases}
    with zipfile.ZipFile(run/'trace.npz') as z:
        times=rows(z,'time');indices={p:int(np.argmin(abs(times-t))) for p,t in selected.items()}
        stop=max(indices.values())+1
        if stop>=len(times):raise ValueError('Checkpoint must have a recorded next step for resume validation')
        q,v,warm,commands=[rows(z,n,0,stop+1) for n in ['qpos','qvel','qacc_warmstart','ctrl']]
    out.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'evaluate_tool_actuation_recording.py']:
        (out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    workers=int(contract.get('physics_worker_threads',0))
    if workers:mujoco.mju_threadpool(d,workers)
    d.qpos[:]=q[0];d.qvel[:]=v[0];d.time=float(times[0]);mujoco.mj_forward(m,d);d.qacc_warmstart[:]=warm[0]
    report=dict(scope=__doc__,status='replaying',source_result_sha256=sha(run/'result.json'),
        source_contract_sha256=sha(run/'contract.json'),source_model_sha256=contract['model_sha256'],
        source_trace_sha256=result['trace_sha256'],source_events_sha256=sha(run/'events.json'),
        source_sha256={n:sha(out/n) for n in [Path(__file__).name,'evaluate_tool_actuation_recording.py']},
        requested_phases=selected,checkpoints={},physics_worker_threads=workers,
        fresh_autonomous_execution=False,qualified_paper_branch=False)
    def save():
        temp=out/'review.tmp';temp.write_text(json.dumps(report,indent=2)+'\n');temp.replace(out/'review.json')
    save();started=time.monotonic();qe=ve=0.
    try:
        for i in range(stop):
            qe=max(qe,float(np.max(abs(d.qpos-q[i]))));ve=max(ve,float(np.max(abs(d.qvel-v[i]))))
            if max(qe,ve)>contract['physical_acceptance']['maximum_replay_error']:
                raise RuntimeError('Native replay mismatch at '+str(times[i]))
            for phase,index in indices.items():
                if i!=index:continue
                path=out/(phase+'.pkl');path.write_bytes(pickle.dumps(d,protocol=5))
                # Deserialize and execute the next source step to check that
                # the cache actually retains integration/sleeping state.
                restored=pickle.loads(path.read_bytes())
                restored_q_error=float(np.max(abs(restored.qpos-d.qpos)))
                restored_v_error=float(np.max(abs(restored.qvel-d.qvel)))
                assert restored_q_error==restored_v_error==0.
                item=dict(file=path.name,sha256=sha(path),time_s=float(d.time),native_steps=i,
                          max_q_replay_error=qe,max_v_replay_error=ve,
                          sleeping_trees=int(np.count_nonzero(d.tree_asleep>=0)),
                          restored_q_error=restored_q_error,restored_v_error=restored_v_error)
                # Equal stored positions and velocities are insufficient:
                # derived sleeping/contact caches must also survive storage.
                try:
                    if workers:mujoco.mju_threadpool(restored,workers)
                    restored.ctrl[:]=commands[i];mujoco.mj_step(m,restored)
                    item['resumed_next_step_q_error']=float(np.max(abs(restored.qpos-q[i+1])))
                    item['resumed_next_step_v_error']=float(np.max(abs(restored.qvel-v[i+1])))
                    item['resumable']=max(item['resumed_next_step_q_error'],item['resumed_next_step_v_error'])<=contract['physical_acceptance']['maximum_replay_error']
                except Exception as error:
                    item.update(resumable=False,resume_error=str(error))
                report['checkpoints'][phase]=item;save()
                if not item['resumable']:
                    raise RuntimeError('Serialized checkpoint cannot reproduce the next recorded native step')
            if i==stop-1:break
            d.ctrl[:]=commands[i];mujoco.mj_step(m,d)
            if np.any(d.warning.number) or np.any(d.xfrc_applied) or np.any(d.qfrc_applied):
                raise RuntimeError('Native numerical warning or external applied force')
            if i%round(5./m.opt.timestep)==0:
                report.update(time_s=float(d.time),wall_seconds=time.monotonic()-started);save()
                print('native_checkpoint_prefix',round(float(d.time),3),flush=True)
        report.update(status='exact_native_checkpoints_saved',passed=True,max_q_replay_error=qe,max_v_replay_error=ve)
    except Exception as error:
        report.update(status='failed',passed=False,failure=str(error))
    report['wall_seconds']=time.monotonic()-started;save()
    print(json.dumps({k:report.get(k) for k in ['status','failure','wall_seconds']}),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
