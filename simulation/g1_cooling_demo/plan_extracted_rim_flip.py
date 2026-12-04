"""Run the public flip planner on a verified, freshly observed lift packet."""
import argparse
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from device_contact_scope import sha
from observed_rim_flip_planning import plan


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['inputs','request','output']:p.add_argument(key,type=Path)
    p.add_argument('--wait',action='store_true');a=p.parse_args()
    if a.wait:
        while not (a.inputs/'review.json').exists():time.sleep(5.)
    r=json.loads((a.inputs/'review.json').read_text());assert r['passed']
    assert r['inputs_sha256']==sha(a.inputs/'inputs.json') and r['own_state_sha256']==sha(a.inputs/'own_state.npz')
    assert r['public_model_sha256']==sha(r['public_model'])
    inputs=json.loads((a.inputs/'inputs.json').read_text());event=inputs['current_observation_event']
    if abs(event['time_s']-inputs['source_time_s'])>1e-8 or abs(inputs['latest_sample_image']['time_s']-event['time_s'])>1e-8:
        raise ValueError('The public flip plan requires the current observation')
    request=json.loads(a.request.read_text());m=mujoco.MjModel.from_xml_path(r['public_model']);d=mujoco.MjData(m)
    with np.load(a.inputs/'own_state.npz') as z:d.qpos[:]=z['qpos'];d.qvel[:]=z['qvel']
    mujoco.mj_forward(m,d);q=d.qpos.copy();v=d.qvel.copy()
    result=plan(m,d,inputs['prior'],inputs['observed_memory'],inputs['current_observation'],request)
    a.output.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(a.output/'paths.npz',own_path=result.pop('own_path'),wrist_targets=result.pop('wrist_targets'))
    for name in [Path(__file__).name,'observed_rim_flip_planning.py']:
        (a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    unchanged=np.array_equal(q,d.qpos) and np.array_equal(v,d.qvel)
    report=dict(scope=__doc__,passed_public_planning=result['passed_robot_path'] and unchanged,
        result=result,caller_own_state_unchanged=unchanged,source_input_review_sha256=sha(a.inputs/'review.json'),
        request_sha256=sha(a.request),public_model_sha256=r['public_model_sha256'],paths_sha256=sha(a.output/'paths.npz'),
        source_sha256={name:sha(a.output/name) for name in [Path(__file__).name,'observed_rim_flip_planning.py']},
        physical_plant_loaded=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_public_planning'],failure=result['failure'],states=len(result['records']))),flush=True)
    if not report['passed_public_planning']:raise SystemExit(1)


if __name__=='__main__':main()
