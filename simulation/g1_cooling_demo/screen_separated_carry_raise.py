"""Screen a constrained arm raise from the reproduced public handoff.

The saved handoff is the preceding controller's estimate, not native object
or root truth. Reproduce the rejected plan first, then change planning only.
"""
import argparse
import json
from pathlib import Path
import pickle

import mujoco
import numpy as np

from carry_tool_actor import CarryClearance,plan_carry_arm
from device_contact_scope import sha
from pickup_groot_actor import ToolActor
from verify_tool_grasp import difference


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','handoff','output']:p.add_argument(n,type=Path)
    a=p.parse_args();run=a.run.resolve();source=a.handoff.resolve();out=a.output.resolve()
    review=json.loads((source/'review.json').read_text());assert review['maximum_prefix_response_error']==0.
    assert review['source_result_sha256']==sha(run/'result.json') and review['public_handoff_sha256']==sha(source/'public_handoff.npz')
    prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    prior.update(tool_shape_path=str(run/'object_shape_source/tool_shape.glb'),groot_policy_directory=str(run/'policy_source'))
    m=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));actor=ToolActor(m,prior)
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with (run/'responses.pkl').open('rb') as stream:responses=pickle.load(stream)
    index=json.loads((run/'camera_index.json').read_text())
    for i,expected in enumerate(responses):
        obs={k:v[i] for k,v in sensors.items()};frame=int(obs.pop('camera_frame_id'))
        if frame>=0:
            row=index[frame];assert sha(run/row['file'])==row['sha256']
            with np.load(run/row['file']) as z:obs.update({k:z[k] for k in z.files})
        else:obs.update(head_rgb=None,head_depth=None)
        result=actor.update(obs);assert difference(expected,{k:result[k] for k in expected})==0.
        if getattr(actor,'planner',None) is not None:break
    with np.load(source/'public_handoff.npz') as saved:
        actor.d.qpos[:]=saved['estimated_qpos'];actor.d.qvel[:]=saved['estimated_qvel']
        for n in ['return_wrist','return_rotation','center_offset','withdraw_delta']:setattr(actor,n,saved[n].copy())
        actor.lift_height=float(saved['lift_height'])
    mujoco.mj_forward(m,actor.d);actor.guard=CarryClearance(actor)
    original=plan_carry_arm(actor);error=difference(review['original_plan'],original)
    assert error<1e-10
    out.mkdir(parents=True,exist_ok=False);names=[Path(__file__).name,'carry_tool_actor.py','ftir_hand.py']
    for n in names:(out/n).write_bytes(Path(__file__).with_name(n).read_bytes())
    actor.constrained_raise=True;candidates=[]
    for height in [.05,.03,.02,.01]:
        actor.carry_raise_height=height;plan=plan_carry_arm(actor)
        item=dict(additional_raise_m=height,plan=plan);candidates.append(item)
        if plan['planned']:
            distances=[]
            pair=[m.geom(n).id for n in prior['grasp_geometry']['own_robot_separation']['pairs'][0]]
            d=mujoco.MjData(m)
            for segment in ['raise','retract']:
                for joints in plan[segment+'_path']['joint_path']:
                    d.qpos[:]=actor.d.qpos;d.qpos[actor.guard.ik.qa]=joints;mujoco.mj_forward(m,d)
                    distances.append(float(mujoco.mj_geomDistance(m,d,*pair,.01,None)))
            item['minimum_declared_self_distance_m']=min(distances)
        detail=plan.get('detail',[])
        print(json.dumps(dict(height=height,planned=plan['planned'],minimum_gap_m=item.get('minimum_declared_self_distance_m'),
            reason=plan.get('reason'),last_failed_sample=detail[-1] if detail else None)),flush=True)
        if plan['planned']:break
    report=dict(scope=__doc__,source_handoff_review_sha256=sha(source/'review.json'),source_result_sha256=sha(run/'result.json'),
        original_failed_plan_reproduction_error=error,candidates=candidates,
        any_candidate_passed=any(c['plan']['planned'] for c in candidates),
        source_sha256={n:sha(out/n) for n in names},physical_execution=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
