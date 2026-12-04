"""Replay a bounded recorded prefix through a newly prepared isolated actor.

This verifies that the added rim-camera fields and delayed sample stages do
not change initial pickup commands. It is not a native rollout or full replay.
"""
import argparse
import json
from pathlib import Path
import pickle
import subprocess
import sys
import zipfile

import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['prepared','reference','output']:p.add_argument(n,type=Path)
    a=p.parse_args();c=json.loads((a.prepared/'contract.json').read_text())
    reference=json.loads((a.reference/'contract.json').read_text());result=json.loads((a.reference/'result.json').read_text())
    assert c['model_sha256']==reference['model_sha256']==sha(a.prepared/'world.xml')
    assert sha(a.reference/'sensors.npz')==result['sensors_sha256']
    assert sha(a.reference/'trace.npz')==result['trace_sha256']
    receipt=json.loads((a.prepared/'actor_isolation.json').read_text())
    assert sha(a.prepared/'actor_isolation.json')==c['actor_isolation_sha256']
    for name,digest in receipt['source_modules'].items():assert sha(a.prepared/'actor_bundle/code'/name)==digest
    assert sha(a.prepared/'actor_bundle/model/world.xml')==receipt['bundled_model_sha256']
    for item in receipt['input_files']:assert sha(a.prepared/item['path'])==item['sha256']
    count=2000
    with zipfile.ZipFile(a.reference/'sensors.npz') as z:
        sensor={name[:-4]:rows(z,name[:-4],0,count) for name in z.namelist()}
    dt=float(reference['contact_solver_revision']['selected_option_attributes']['timestep']);native_count=round((count-1)*.001/dt)+1
    with zipfile.ZipFile(a.reference/'trace.npz') as z:commands=rows(z,'ctrl',0,native_count)
    frames=json.loads((a.reference/'camera_index.json').read_text());a.output.mkdir(parents=True,exist_ok=False)
    command=receipt['command_prefix']+[sys.executable,'/actor/'+c['actor_module']+'.py','--model','/model/world.xml']
    maximum=0.;compared=0;failure=None
    with (a.output/'actor_stderr.log').open('wb') as log:
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,env=receipt['environment'])
        try:
            for i in range(count):
                packet={k:v[i] for k,v in sensor.items()};frame=int(packet.pop('camera_frame_id'))
                packet.update(head_rgb=None,head_depth=None,sample_head_rgb=None,sample_head_depth=None)
                if frame>=0:
                    entry=frames[frame];path=a.reference/entry['file'];assert sha(path)==entry['sha256']
                    with np.load(path) as z:packet.update({k:z[k] for k in z.files})
                pickle.dump(packet,process.stdin,protocol=5);process.stdin.flush();response=pickle.load(process.stdout)
                if response.get('error') or response.get('failure'):raise RuntimeError(response.get('error') or response.get('failure'))
                native=round(float(packet['time_s'])/dt)
                maximum=max(maximum,float(np.max(abs(np.asarray(response['torque'])-commands[native]))));compared+=1
                if maximum>1e-10:raise RuntimeError('Extension changed initial pickup motor commands')
        except Exception as error:failure=str(error)
        finally:
            process.stdin.close()
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    checks=dict(all_prefix_packets=compared==count,exact_motor_commands=maximum<=1e-10,no_failure=failure is None,isolated_actor_exit=process.returncode==0)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,compared_packets=compared,
        maximum_motor_error=maximum,prepared_contract_sha256=sha(a.prepared/'contract.json'),
        reference_trace_sha256=result['trace_sha256'],source_sha256=sha(Path(__file__)),
        native_execution_qualified=False,complete_demo_qualified=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
