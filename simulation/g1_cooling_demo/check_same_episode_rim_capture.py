"""Check online rim capture using a fresh-prefix native sensor recording.

Only the public robot and recorded sensor images enter the actor. No physics
is advanced; this interface check does not qualify a new continuous episode.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np

from carry_station_localization import localize_station
from device_contact_scope import sha
from observed_rim_planning import observed_memory
from pickup_groot_actor import ToolActor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['observation','source','request','output']:p.add_argument(n,type=Path)
    a=p.parse_args();reference=json.loads((a.observation/'review.json').read_text())
    assert reference['inputs_sha256']==sha(a.observation/'inputs.npz')
    robot=a.source/'controller_model/world.xml';assert reference['public_robot_sha256']==sha(robot)
    with np.load(a.observation/'inputs.npz') as z:raw={k:z[k] for k in z.files}
    packet={k:raw[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=None)
    model=mujoco.MjModel.from_xml_path(str(robot))
    own,_=localize_station(model,packet,raw['map_head_depth'],raw['estimated_xy_m'])
    actor=ToolActor.__new__(ToolActor);actor.m=model;actor.arm=SimpleNamespace(d=own)
    actor.arm_prior=json.loads((a.source/'policy_source/tool_prior.json').read_text())
    assert reference['source_grasp_prior_sha256']==sha(a.source/'policy_source/tool_prior.json')
    shape=a.source/'object_shape_source/tool_shape.glb';assert sha(shape)==actor.arm_prior['tool_shape_sha256']
    actor.arm_prior['tool_shape_path']=str(shape.resolve())
    actor.rim_request=json.loads(a.request.read_text())['sample_approach']
    actor.rim_memory=None;actor.rim_event=None;actor.rim_wait_started=None
    obs=dict(packet,time_s=100.,head_depth=None,sample_head_rgb=None,sample_head_depth=None)
    checks=dict(wait_without_image=actor.observe_rim(obs) is False and actor.rim_memory is None)
    obs.update(time_s=100.2,head_depth=raw['map_head_depth'],sample_head_rgb=np.zeros_like(raw['head_rgb']),sample_head_depth=raw['head_depth'])
    checks['blank_image_rejected']=actor.observe_rim(obs) is False and actor.rim_memory is None
    obs.update(time_s=100.4,sample_head_rgb=raw['head_rgb'])
    checks['native_image_accepted']=actor.observe_rim(obs) is True
    checks['exact_sensor_memory']=actor.rim_memory==observed_memory(reference)
    checks['current_frame_time_bound']=actor.rim_event['time_s']==obs['time_s']
    checks['no_object_truth_input']=actor.rim_event['object_pose_input'] is False and all(model.body(b).name not in {'tweezer','optical_witness_white'} for b in range(model.nbody))
    checks['no_plant_reset']=actor.rim_event['plant_reset'] is False
    obs.update(time_s=101.01)
    try:actor.observe_rim(obs)
    except RuntimeError:checks['unresolved_observation_deadline_stops']=True
    else:checks['unresolved_observation_deadline_stops']=False
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'pickup_groot_actor.py','retained_rim_observation.py','observed_rim_planning.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks={k:bool(v) for k,v in checks.items()},
        source_observation_sha256=sha(a.observation/'review.json'),source_inputs_sha256=sha(a.observation/'inputs.npz'),
        source_request_sha256=sha(a.request),source_sha256={n:sha(a.output/n) for n in files},
        physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True);raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
