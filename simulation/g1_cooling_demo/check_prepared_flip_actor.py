"""Start the isolated continuous-turn bundle on original recorded sensor packets.

Checks real imports and constructor behavior, unchanged initial commands and
rejection of object-state fields. No physical scene or state is provided to
the isolated actor; this is a launch check, not a continuous turn execution.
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
    for name in ['prepared','reference','output']:p.add_argument(name,type=Path)
    a=p.parse_args();c=json.loads((a.prepared/'contract.json').read_text())
    preparation=json.loads((a.prepared/'preparation.json').read_text())
    isolation=json.loads((a.prepared/'actor_isolation.json').read_text())
    reference=json.loads((a.reference/'result.json').read_text());rc=json.loads((a.reference/'contract.json').read_text())
    assert preparation['contract_sha256']==sha(a.prepared/'contract.json') and isolation['passed']
    assert c['actor_module']=='active_pickup_flip_actor' and c['retained_observed_flip_contract']['placement_credited'] is False
    assert c['initial_qpos']==rc['initial_qpos'] and c['initial_qvel']==rc['initial_qvel']
    assert reference['trace_sha256']==sha(a.reference/'trace.npz') and reference['sensors_sha256']==sha(a.reference/'sensors.npz')
    assert c['actor_isolation_sha256']==sha(a.prepared/'actor_isolation.json')
    for name,digest in isolation['source_modules'].items():assert sha(a.prepared/'actor_bundle/code'/name)==digest
    count=6;keys=['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro','camera_frame_id']
    with zipfile.ZipFile(a.reference/'sensors.npz') as z:sensors={key:rows(z,key,0,count) for key in keys}
    frames=json.loads((a.reference/'camera_index.json').read_text());stride=round(rc['control_period_s']/rc['physics_period_s'])
    with zipfile.ZipFile(a.reference/'trace.npz') as z:commands=rows(z,'ctrl',0,count*stride)[::stride]
    motor=rc['laboratory_actuation']['robot_motor_ids']
    command=isolation['command_prefix']+[sys.executable,'/actor/active_pickup_flip_actor.py','--model','/model/world.xml']
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    responses=[];errors=[];returncode=None
    with (a.output/'stderr.log').open('wb') as log:
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log,env=isolation['environment'])
        try:
            for index in range(count):
                packet={key:sensors[key][index] for key in keys if key!='camera_frame_id'}
                packet.update(head_rgb=None,head_depth=None,sample_head_rgb=None,sample_head_depth=None)
                frame=int(sensors['camera_frame_id'][index])
                if frame>=0:
                    item=frames[frame];file=a.reference/item['file'];assert sha(file)==item['sha256']
                    with np.load(file) as z:packet.update({key:z[key].copy() for key in ['head_rgb','head_depth']})
                pickle.dump(packet,process.stdin,protocol=5);process.stdin.flush();response=pickle.load(process.stdout)
                responses.append(response)
                if response.get('error'):break
                errors.append(float(np.max(abs(np.asarray(response['torque'])-commands[index,motor]))))
            bad=dict(packet,time_s=float(packet['time_s'])+.001,object_pose=[0.,0.,0.])
            pickle.dump(bad,process.stdin,protocol=5);process.stdin.flush();rejected=pickle.load(process.stdout)
        finally:
            process.stdin.close()
            try:returncode=process.wait(timeout=30)
            except subprocess.TimeoutExpired:process.kill();process.wait();raise
    checks=dict(isolated_actor_exited_cleanly=returncode==0,six_packets_consumed=len(errors)==count,
        original_commands_preserved=bool(errors) and max(errors)<1e-10,
        official_motor_shape=all(np.shape(item['torque'])==(43,) for item in responses),
        initial_observation_phase=all(item.get('phase')=='observe' and not item.get('complete') for item in responses),
        no_initial_controller_error=all(item.get('error') is None for item in responses),
        private_object_state_rejected=rejected.get('error')=='Unexpected sensor fields')
    checks={key:bool(value) for key,value in checks.items()}
    (a.output/'responses.pkl').write_bytes(pickle.dumps(responses+[rejected],protocol=5))
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,maximum_command_error_nm=max(errors,default=None),
        source_contract_sha256=sha(a.prepared/'contract.json'),isolation_sha256=sha(a.prepared/'actor_isolation.json'),
        reference_contract_sha256=sha(a.reference/'contract.json'),reference_sensors_sha256=reference['sensors_sha256'],
        source_sha256=sha(a.output/Path(__file__).name),responses_sha256=sha(a.output/'responses.pkl'),
        physical_execution=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
