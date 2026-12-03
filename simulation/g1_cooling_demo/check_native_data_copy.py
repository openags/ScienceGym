"""Check in-memory native-data copying before any failure-window attribution.

Unlike q/v initialization or Python serialization, this uses MuJoCo's native
data-copy function within one process. Both copies receive identical recorded
commands and must reproduce states, contacts and sensors exactly. This is a
bounded diagnostic, not a resumable demo or a controller handoff.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'review.json').read_text())
    assert sha(a.run/'trace.npz')==r['trace_sha256'] and sha(a.run/'contract.json')==r['contract_sha256']
    assert sha(a.run/'world.xml')==c['world_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));m.opt.timestep=c['physics_timestep_s'];d=mujoco.MjData(m)
    with np.load(a.run/'trace.npz') as z:q=z['initial_qpos'];v=z['initial_qvel'];expected=z['samples'][:126]
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    with zipfile.ZipFile(a.run/'trace.npz') as z:commands=rows(z,'motor_controls',0,10000)
    assert len(commands)==10000 and c['physics_timestep_s']==.0000125
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    source_q=source_v=0.;copy_q=copy_v=sensor=contact=0.;failure=None;count=0
    def source_error(index):
        nonlocal source_q,source_v
        if index%80==0:
            row=expected[index//80]
            assert abs(row[0]-d.time)<1e-8
            source_q=max(source_q,float(np.max(abs(row[1:1+m.nq]-d.qpos))))
            source_v=max(source_v,float(np.max(abs(row[1+m.nq:]-d.qvel))))
    try:
        for index,command in enumerate(commands[:8000]):d.ctrl[:]=command;mujoco.mj_step(m,d);source_error(index)
        clone=mujoco.MjData(m);mujoco.mj_copyData(clone,m,d);mujoco.mju_threadpool(clone,4)
        copied_time=float(clone.time)
        for index in range(8000,len(commands)):
            d.ctrl[:]=commands[index];clone.ctrl[:]=commands[index]
            mujoco.mj_step(m,d);mujoco.mj_step(m,clone);count+=1;source_error(index)
            copy_q=max(copy_q,float(np.max(abs(d.qpos-clone.qpos))))
            copy_v=max(copy_v,float(np.max(abs(d.qvel-clone.qvel))))
            sensor=max(sensor,float(np.max(abs(d.sensordata-clone.sensordata))))
            if d.ncon!=clone.ncon or not np.array_equal(d.contact.geom,clone.contact.geom):contact=float('inf')
            else:
                for field in ['dist','pos','frame']:
                    contact=max(contact,float(np.max(abs(getattr(d.contact,field)-getattr(clone.contact,field)),initial=0.)))
            if np.any(d.warning.number) or np.any(clone.warning.number):raise RuntimeError('Native warning after copy')
    except Exception as error:failure=str(error)
    checks=dict(source_prefix_reproduced=max(source_q,source_v)<1e-10,
        native_copy_positions=copy_q<1e-10,native_copy_velocities=copy_v<1e-10,
        native_copy_sensors=sensor==0.,native_copy_contacts=contact==0.,
        comparison_complete=count==2000,native_failure_absent=failure is None)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        prefix_native_steps=8000,copied_native_steps_compared=count,
        copy_time_s=copied_time if 'copied_time' in locals() else None,
        maximum_source_q_error=source_q,maximum_source_v_error=source_v,
        maximum_copy_q_error=copy_q,maximum_copy_v_error=copy_v,maximum_sensor_error=sensor,maximum_contact_error=contact,
        source_contract_sha256=sha(a.run/'contract.json'),source_trace_sha256=r['trace_sha256'],
        source_sha256=sha(a.output/Path(__file__).name),disk_checkpoint=False,full_failure_window_checked=False,
        complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
