"""Replay actual press states into the device service without inventing setup.

The physical key sequence comes from a verified native recording. Unknown
preparation remains unknown; pressing buttons cannot create setup evidence.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'ftir_process.py','ftir_process_adapter.py','frozen_collision_plugins.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--physical-review',default='physical_press_review.json')
    a=p.parse_args();run,out=a.run.resolve(),a.output.resolve()
    contract=json.loads((run/'contract.json').read_text());result=json.loads((run/'result.json').read_text())
    assert sha(run/'world.xml')==contract['model_sha256']
    assert sha(run/'trace.npz')==result['trace_sha256']
    physical=run/a.physical_review
    verified=json.loads(physical.read_text())
    assert verified['passed'] and verified['trace_sha256']==result['trace_sha256']
    assert verified['model_sha256']==contract['model_sha256']
    assert result['contract_sha256']==sha(run/'contract.json')
    load(contract['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    adapter=NativeInstrumentAdapter(m);audit=FTIRProcedureAudit();service=audit.console;packets=[]
    with np.load(run/'trace.npz') as z:
        times,q,v,u=z['time'],z['qpos'],z['qvel'],z['ctrl']
        warm=z['qacc_warmstart'] if 'qacc_warmstart' in z else None
    # Five-millisecond sampling resolves the existing 50 ms activation dwell.
    differences=np.diff(times)
    assert len(times)>1 and np.all(differences>0) and max(differences)<.005+1e-8
    stride=max(1,int(np.floor(.005/float(np.max(differences)))))
    for i in range(0,len(times),stride):
        d.time=float(times[i]);d.qpos[:]=q[i];d.qvel[:]=v[i];d.ctrl[:]=u[i]
        if warm is not None:d.qacc_warmstart[:]=warm[i]
        mujoco.mj_forward(m,d)
        observed=adapter.observe(d)
        status=audit.update(observed)
        if any(observed.key_contact):packets.append(dict(time_s=d.time,key_travel_m=observed.key_travel_m,key_contact=observed.key_contact))
    pressed=[e['label'] for e in service.events if e['kind']=='physical_button']
    intended=verified.get('intended_key_sequence')
    if intended is None:
        intended=[int(verified['target_key_joint'].rsplit('_',1)[1])]
    expected=[service.labels[i] for i in intended]
    checks=dict(actual_contact_sequence_detected=pressed==expected,
        missing_reference_and_setup_do_not_acquire=not service.completed,
        request_rejected=any(e.get('reason')=='instrument_not_ready' for e in service.events),
        no_false_completed_status=not status['sample_completed'])
    out.mkdir(parents=True,exist_ok=False)
    for name,contents in SOURCE_BYTES.items():(out/name).write_bytes(contents)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        source_trace_sha256=result['trace_sha256'],model_sha256=contract['model_sha256'],
        source_contract_sha256=sha(run/'contract.json'),physical_review_sha256=sha(physical),
        source_sha256={n:sha(out/n) for n in MODULES},expected_buttons=expected,
        detected_buttons=pressed,setup_evidence=None,actual_maximum_observation_gap_s=float(max(differences))*stride,
        events=service.events,contact_packets=packets,final_status=status,
        sampled_recording_not_fresh_execution=True,qualified_measurement=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=checks,events=service.events)))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
