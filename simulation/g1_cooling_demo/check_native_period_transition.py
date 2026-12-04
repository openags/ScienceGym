"""Exercise a contact-phase timestep refinement in the actual native laboratory.

An off-grid transition keeps the 1 ms command clock. An independent native
replay must match every state; a one-step mistimed transition must be detected.
This short numerical check does not qualify any sample manipulation.
"""
import argparse
import json
import zipfile
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--sample-period',type=float,choices=[.00005,.000025,.0000125],default=.00005)
    p.add_argument('--initial-period',type=float,choices=[.0002,.00005,.000025],default=.0002);a=p.parse_args()
    if a.sample_period>=a.initial_period:p.error('This check requires a strict refinement')
    c=json.loads((a.source/'contract.json').read_text());r=json.loads((a.source/'review.json').read_text())
    assert c['world_sha256']==sha(a.source/'world.xml') and r['trace_sha256']==sha(a.source/'trace.npz')
    with np.load(a.source/'trace.npz') as z:
        initial_q=z['initial_qpos'];initial_v=z['initial_qvel']
    with zipfile.ZipFile(a.source/'trace.npz') as z:commands=rows(z,'motor_controls',0,round(.4/c['physics_timestep_s']))
    def plant():
        m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
        m.opt.timestep=a.initial_period;d.qpos[:]=initial_q;d.qvel[:]=initial_v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
        return m,d
    m,d=plant();left=0;control_index=0;transition=None;records=[];clocks=[];controls=[]
    while d.time<.4-1e-8:
        if left==0:
            if control_index==137:
                transition=dict(native_step=len(records),time_s=float(d.time),period_s=a.sample_period)
                m.opt.timestep=a.sample_period
            clocks.append(float(d.time));command=commands[round(float(d.time)/c['physics_timestep_s'])]
            left=round(.001/m.opt.timestep);control_index+=1
        records.append(np.r_[d.time,d.qpos,d.qvel]);controls.append(command.copy())
        d.ctrl[:]=command;mujoco.mj_step(m,d);left-=1
    final=np.r_[d.time,d.qpos,d.qvel];records=np.asarray(records);controls=np.asarray(controls)
    def replay(offset):
        model,state=plant();maximum=0.
        for i,u in enumerate(controls):
            if i==transition['native_step']+offset:model.opt.timestep=a.sample_period
            maximum=max(maximum,float(np.max(abs(np.r_[state.time,state.qpos,state.qvel]-records[i]))))
            state.ctrl[:]=u;mujoco.mj_step(model,state)
        maximum=max(maximum,float(np.max(abs(np.r_[state.time,state.qpos,state.qvel]-final))))
        return maximum
    error=replay(0);mistimed=replay(1)
    checks=dict(off_grid_transition=transition['native_step']%round(.001/a.sample_period)!=0,
        consecutive_1ms_control=len(clocks)==400 and bool(np.allclose(np.diff(clocks),.001,atol=1e-10,rtol=0.)),
        duration_preserved=abs(d.time-.4)<1e-10,all_native_states_reproduced=error<1e-9,
        mistimed_transition_rejected=mistimed>1e-8,no_numerical_warning=not bool(np.any(d.warning.number)))
    a.output.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(a.output/'trace.npz',states=records,controls=controls,final_state=final,control_times=clocks)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,transition=transition,native_steps=len(records),
        maximum_replay_error=error,mistimed_transition_error=mistimed,source_world_sha256=c['world_sha256'],
        source_trace_sha256=r['trace_sha256'],source_sha256=sha(Path(__file__)),
        initial_timestep_override_s=a.initial_period,sample_operation_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
