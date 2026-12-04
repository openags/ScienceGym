"""Reproduce the failed sensor-based carry handoff and screen lift heights.

No physical state is reset or advanced here. The original recorded sensor
stream reconstructs the controller, with zero-error prefix comparison before
changing the authored extra lift. Every candidate retains native self-contact,
tool/environment clearance and source joint-margin checks.
"""
import argparse
import json
from pathlib import Path
import pickle

import mujoco
import numpy as np

from carry_tool_actor import plan_carry_arm
from device_contact_scope import sha
from pickup_groot_actor import ToolActor
from verify_tool_grasp import difference


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','output']:p.add_argument(n,type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    names=[Path(__file__).name,'carry_tool_actor.py','pickup_groot_actor.py','ftir_hand.py']
    for n in names:(out/n).write_bytes(Path(__file__).with_name(n).read_bytes())
    result=json.loads((run/'result.json').read_text());prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    for name,key in [('sensors.npz','sensors_sha256'),('responses.pkl','responses_sha256'),('camera_index.json','camera_index_sha256')]:
        assert sha(run/name)==result[key]
    prior['tool_shape_path']=str(run/'object_shape_source/tool_shape.glb')
    prior['groot_policy_directory']=str(run/'policy_source')
    model=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));actor=ToolActor(model,prior)
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with (run/'responses.pkl').open('rb') as stream:responses=pickle.load(stream)
    camera=json.loads((run/'camera_index.json').read_text());maximum=0.;compared=0
    for i,expected in enumerate(responses):
        obs={k:v[i] for k,v in sensors.items()};frame=int(obs.pop('camera_frame_id'))
        if frame>=0:
            row=camera[frame];assert sha(run/row['file'])==row['sha256']
            with np.load(run/row['file']) as z:obs.update({k:z[k] for k in z.files})
        else:obs.update(head_rgb=None,head_depth=None)
        response=actor.update(obs);error=difference(expected,{k:response[k] for k in expected})
        maximum=max(maximum,error);compared+=1
        if error>1e-10:raise RuntimeError('Pre-exit controller changed at packet '+str(i))
        if i%5000==0:print(json.dumps(dict(sensor_time_s=float(obs['time_s']),compared=compared,maximum_error=maximum)),flush=True)
        if actor.guard is not None:break
    assert actor.guard is not None and actor.carry_plan['planned'] is False
    original=actor.carry_plan;candidates=[]
    np.savez_compressed(out/'public_handoff.npz',estimated_qpos=actor.d.qpos,estimated_qvel=actor.d.qvel,
        return_wrist=actor.return_wrist,return_rotation=actor.return_rotation,center_offset=actor.center_offset,
        lift_height=actor.lift_height,withdraw_delta=actor.withdraw_delta)
    for height in [.04,.03,.025,.02,.015,.01]:
        actor.carry_raise_height=height
        actor.raised_wrist=actor.return_wrist+np.array([0.,0.,height])
        actor.retracted_wrist=actor.raised_wrist+actor.withdraw_delta
        plan=plan_carry_arm(actor);row=dict(additional_raise_m=height,plan=plan);candidates.append(row)
        detail=plan.get('detail',[])
        print(json.dumps(dict(height=height,planned=plan['planned'],reason=plan.get('reason'),last_failed_sample=detail[-1] if detail else None)),flush=True)
    report=dict(scope=__doc__,source_result_sha256=sha(run/'result.json'),source_sensor_sha256=result['sensors_sha256'],
        source_response_sha256=result['responses_sha256'],source_model_sha256=sha(run/'controller_model/world.xml'),
        compared_sensor_packets=compared,maximum_prefix_response_error=maximum,original_plan=original,
        candidates=candidates,public_handoff_sha256=sha(out/'public_handoff.npz'),
        source_sha256={n:sha(out/n) for n in names},qualified_carry=False,physical_execution=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
