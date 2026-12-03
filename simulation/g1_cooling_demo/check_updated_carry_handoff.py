"""Feed the failed episode's sensors through the new isolated carry actor.

The pickup prefix must be identical. After the revised raise starts, replayed
observations only diagnose controller execution; they are not a new physical
trajectory and cannot qualify carrying. The formerly failing walking handoff
must now return a finite motor command with no actor error.
"""
import argparse
import json
from pathlib import Path
import pickle
import subprocess
import sys

import numpy as np

from device_contact_scope import sha
from verify_tool_grasp import difference


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['source','actor_run','output']:p.add_argument(n,type=Path)
    a=p.parse_args();source=a.source.resolve();run=a.actor_run.resolve();out=a.output.resolve()
    result=json.loads((source/'result.json').read_text());contract=json.loads((run/'contract.json').read_text())
    receipt=json.loads((run/'actor_isolation.json').read_text())
    assert result['failure']=="'NoneType' object has no attribute 'self_separation_constraints'" and receipt['passed']
    for file,key in [('sensors.npz','sensors_sha256'),('responses.pkl','responses_sha256'),('camera_index.json','camera_index_sha256')]:
        assert sha(source/file)==result[key]
    for n,h in receipt['source_modules'].items():assert sha(run/'actor_bundle/code'/n)==h
    events=json.loads((source/'events.json').read_text())
    changed_at=next(e['time_s'] for e in events if e.get('kind')=='carry_arm_plan')
    with np.load(source/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    responses=pickle.loads((source/'responses.pkl').read_bytes())
    images=json.loads((source/'camera_index.json').read_text())
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    command=receipt['command_prefix']+[sys.executable,'/actor/'+contract['actor_module']+'.py','--model','/model/world.xml']
    maximum=0.;prefix=0;compared=0;last=None;failure=None
    with (out/'actor_stderr.log').open('w') as log:
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,env=receipt['environment'])
        try:
            for i,expected in enumerate(responses):
                obs={k:v[i] for k,v in sensors.items()};frame=int(obs.pop('camera_frame_id'))
                if frame>=0:
                    item=images[frame];assert sha(source/item['file'])==item['sha256']
                    with np.load(source/item['file']) as z:obs.update({k:z[k] for k in z.files})
                else:obs.update(head_rgb=None,head_depth=None)
                pickle.dump(obs,process.stdin,protocol=5);process.stdin.flush();last=pickle.load(process.stdout)
                compared+=1
                if last.get('error') or last.get('failure'):raise RuntimeError(last.get('error') or last['failure'])
                if float(obs['time_s'])<changed_at-1e-8:
                    error=difference(expected,{k:last[k] for k in expected});maximum=max(maximum,error);prefix+=1
                    if error>1e-10:raise RuntimeError('Pickup prefix changed at '+str(i))
                if i%10000==0:print(json.dumps(dict(packets=compared,time_s=float(obs['time_s']),prefix_error=maximum)),flush=True)
        except Exception as error:failure=str(error)
        finally:
            process.stdin.close()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
    checks=dict(all_original_packets_processed=compared==len(responses),unchanged_pickup_prefix=maximum<=1e-10 and prefix>0,
        no_actor_exception=failure is None,
        first_walking_command_returned=last is not None and last.get('phase')=='carry_walk_out' and last.get('walk_phase')=='settle',
        finite_motor_command=last is not None and np.asarray(last['torque']).shape==(43,) and bool(np.isfinite(last['torque']).all()))
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        compared_packets=compared,unchanged_prefix_packets=prefix,maximum_prefix_response_error=maximum,
        revised_raise_start_s=changed_at,final_phase=None if last is None else last.get('phase'),
        source_result_sha256=sha(source/'result.json'),actor_contract_sha256=sha(run/'contract.json'),
        actor_source_sha256=receipt['source_modules'],native_physics_execution=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['passed','checks','failure']}),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
