"""Compare native periods over an active-arrival recording's contact window.

Only the recorded motor commands are replayed, for their original duration.
The initialized state retains qpos/qvel, not native history. This diagnostic
does not rerun a controller or establish any continuous manipulation result.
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


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','output']:p.add_argument(key,type=Path)
    p.add_argument('--start',type=float,required=True)
    p.add_argument('--substeps',type=int,choices=[1,2,4],required=True)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert c['world_sha256']==sha(run/'world.xml') and r['trace_sha256']==sha(run/'trace.npz')
    transitions=json.loads((run/'physics_period_transitions.json').read_text())
    assert transitions==r['period_transitions'] and len(transitions)==1
    change=transitions[0];period=float(change['selected_s']);assert a.start>=change['time_s']
    assert not change['physical_state_reset'] and not change['controller_relocalized']
    with zipfile.ZipFile(run/'trace.npz') as z:
        row=rows(z,'samples',round(a.start/.001),round(a.start/.001)+1)[0]
        assert abs(row[0]-a.start-period)<1e-8
        begin=change['native_step']+round((row[0]-change['time_s'])/period)
        commands=rows(z,'motor_controls',begin,None)
    assert 0.<len(commands)*period<=1.
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=period/a.substeps
    d=mujoco.MjData(m);d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    copper=m.geom('optical_copper_witness').id;tips={m.geom(s+'_steel_arm_22').id for s in ['negative','positive']}
    peak=0.;first=None;records=[];started=time.perf_counter()
    for command in commands:
        d.ctrl[:]=command
        for _ in range(a.substeps):
            mujoco.mj_step(m,d);depth=0.
            for ci in np.flatnonzero(np.any(d.contact.geom==copper,axis=1)):
                contact=d.contact[int(ci)]
                if set(map(int,contact.geom))&tips:depth=max(depth,-float(contact.dist))
            peak=max(peak,depth)
            if depth>.00002 and first is None:first=dict(source_time_s=float(row[0]+d.time-m.opt.timestep),depth_m=depth)
            if np.any(d.warning.number) or not np.isfinite(d.qpos).all():raise RuntimeError('Native numerical failure')
        records.append([row[0]+d.time,depth])
    report=dict(scope=__doc__,source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_world_sha256=sha(run/'world.xml'),source_period_record_sha256=sha(run/'physics_period_transitions.json'),
        source_start_s=float(row[0]),first_command_native_index=int(begin),recorded_command_count=len(commands),
        source_native_period_s=period,substeps=a.substeps,selected_native_period_s=float(m.opt.timestep),
        simulated_seconds=float(d.time),wall_seconds=time.perf_counter()-started,
        maximum_terminal_contact_depth_m=peak,first_original_bound_violation=first,original_depth_bound_m=.00002,
        warning_counts=d.warning.number.tolist(),source_sha256=sha(__file__),
        original_control_duration_preserved=True,initial_positions_and_velocities_retained=True,
        native_history_restored=False,controller_reexecuted=False,complete_demo_qualified=False)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(out/'contacts.npz',records=np.asarray(records),final_qpos=d.qpos,final_qvel=d.qvel)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
