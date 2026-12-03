"""Attribute short-cycle compute cost without changing any live task model."""
import argparse
import json
from pathlib import Path
import time
import zipfile

import mujoco
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from sample_cycle_monitor import SampleCycleMonitor
from tool_contact_guard import ToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','output']:p.add_argument(key,type=Path)
    a=p.parse_args();run=a.run;out=a.output
    c=json.loads((run/'contract.json').read_text());assert c['world_sha256']==sha(run/'world.xml')
    original=Path(c['source_run']);prior=json.loads((original/'contract.json').read_text())
    transition=json.loads((run/'physics_period_transitions.json').read_text())[0]
    with zipfile.ZipFile(run/'trace.npz') as z:
        state=rows(z,'samples',round(transition['time_s']/.001),round(transition['time_s']/.001)+1)[0]
        commands=rows(z,'motor_controls',transition['native_step']+1,transition['native_step']+1001)
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=transition['selected_s'];records=[]
    for threads in [0,4]:
        d=mujoco.MjData(m);d.qpos[:]=state[1:1+m.nq];d.qvel[:]=state[1+m.nq:];mujoco.mj_forward(m,d)
        if threads:mujoco.mju_threadpool(d,threads)
        guard=ToolContactGuard(m,dict(prior,retained_specimen_contract={'guard_only':True}),
            json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
        monitor=SampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':81.})
        native=checking=0.;maximum_contacts=0
        for command in commands:
            d.ctrl[:]=command;start=time.perf_counter();mujoco.mj_step(m,d);native+=time.perf_counter()-start
            start=time.perf_counter();guard.first_violation(d,float(d.time-m.opt.timestep));monitor.update(d,float(d.time-m.opt.timestep),0.)
            checking+=time.perf_counter()-start;maximum_contacts=max(maximum_contacts,int(d.ncon))
        row=dict(worker_threads=threads,native_step_wall_s=native,guard_monitor_wall_s=checking,
            steps=len(commands),simulated_seconds=float(d.time),maximum_contacts=maximum_contacts,
            warning_counts=d.warning.number.tolist())
        records.append(row);print(json.dumps(row),flush=True);del d
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,cases=records,source_world_sha256=sha(run/'world.xml'),
        source_trace_sha256=sha(run/'trace.npz'),source_sha256=sha(Path(__file__)),
        controls_replayed_open_loop=True,controller_cost_included=False,source_native_sleep_history_restored=False,
        live_task_model_changed=False,physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
