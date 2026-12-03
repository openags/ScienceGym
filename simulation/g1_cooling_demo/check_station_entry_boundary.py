"""Exercise the new continuous actor's entry boundary inside its public namespace.

Recorded encoders, IMU, native depth, the previous command and previous map
estimate are the inputs. No physical integration or route qualification occurs.
"""
import argparse
import json
from pathlib import Path
import pickle
import shutil
import subprocess
import sys

import numpy as np

from device_contact_scope import sha
from isolation import namespace_prefix

ACTOR_CHECK='''import json,pickle,sys
from pathlib import Path
from types import SimpleNamespace
import mujoco
import numpy as np
from pickup_groot_actor import ToolActor
x=pickle.load(sys.stdin.buffer)
model=mujoco.MjModel.from_xml_path('/model/world.xml')
prior=json.loads(Path('/model/policy/tool_prior.json').read_text())
actor=ToolActor(model,prior)
actor.groot=SimpleNamespace(navigation=SimpleNamespace(position=np.asarray(x['map_seed'])))
actor.groot_started=0.
obs=x['observation'];events=[dict(kind='boundary_test_preceding_command',time_s=obs['time_s'])]
r=actor.arrival_update(obs,np.asarray(x['preceding_torque']),events)
plan=next(e for e in r['events'] if e.get('kind')=='sensor_based_station_entry_arm_plan')
checks=dict(entered_tuck=r['phase']=='station_entry_tuck',not_prematurely_complete=not r['complete'],
    finite_official_motor_command=np.asarray(r['torque']).shape==(43,) and bool(np.isfinite(r['torque']).all()),
    planned_with_equipment=plan['plan']['required'] and not plan['plan']['baseline']['passed'],
    selected_clear_path=plan['plan']['selected']['route_sweep']['passed'],
    inherited_event_preserved=r['events'][0]==events[0],
    sensor_only_entry=not plan['plant_reset'] and not plan['object_pose_input'],
    held_arm_created=actor.entry_arm is not None and actor.arrival is None)
# Exercise the next update dispatch without advancing a physical plant.
following={name:None for name in actor.fields};following.update(obs);following['time_s']+=.001
following['head_depth']=None
next_response=actor.update(following)
checks['next_packet_dispatch']=next_response['phase']=='station_entry_tuck' and not next_response['complete']
checks['next_motor_command_finite']=bool(np.isfinite(next_response['torque']).all())
pickle.dump(dict(checks=checks,passed=all(checks.values()),
    selected_shift_in_pelvis_m=plan['plan']['selected']['shift_in_pelvis_m']),sys.stdout.buffer,protocol=5)
'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['preparation','plan','entry_run','output']:p.add_argument(name,type=Path)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    prep=a.preparation.resolve();pr=json.loads((a.plan/'review.json').read_text())
    c=json.loads((a.entry_run/'contract.json').read_text())
    assert pr['public_robot_sha256']==sha(prep/'controller_model/world.xml')==c['public_model_sha256']
    prior=json.loads((prep/'policy_source/tool_prior.json').read_text())
    assert prior['carrying_station_arrival']['prepare_carried_arm_entry']
    with np.load(a.plan/'inputs.npz') as z:
        obs={k:z[k].copy() for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro','head_depth']}
    obs['time_s']=pr['source_time_s']
    packet=dict(observation=obs,preceding_torque=c['initial_robot_torque'],
        map_seed=pr['localization']['initial_estimated_position_m'][:2])
    code=out/'actor_code';shutil.copytree(prep/'actor_bundle/code',code)
    (code/'check_entry.py').write_text(ACTOR_CHECK)
    isolation=json.loads((prep/'actor_isolation.json').read_text())
    command=namespace_prefix(code,prep/'actor_bundle/model')+[sys.executable,'/actor/check_entry.py']
    completed=subprocess.run(command,input=pickle.dumps(packet,protocol=5),capture_output=True,
        env=isolation['environment'],timeout=180)
    (out/'stderr.log').write_bytes(completed.stderr);(out/'response.pkl').write_bytes(completed.stdout)
    if completed.returncode:raise RuntimeError('Entry boundary failed; inspect stderr.log')
    review=pickle.loads(completed.stdout)
    review.update(scope=__doc__,preparation_contract_sha256=sha(prep/'contract.json'),
        source_plan_review_sha256=sha(a.plan/'review.json'),source_entry_contract_sha256=sha(a.entry_run/'contract.json'),
        input_sha256=__import__('hashlib').sha256(pickle.dumps(packet,protocol=5)).hexdigest(),
        checker_sha256=sha(Path(__file__)),actor_source_sha256=isolation['source_modules'],
        physical_execution=False,qualified_carry=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(review,indent=2)+'\n')
    print(json.dumps(review),flush=True)
    if not review['passed']:raise SystemExit(1)


if __name__=='__main__':main()
