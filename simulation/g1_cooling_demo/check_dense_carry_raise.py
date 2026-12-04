"""Densely check a planned carry raise using public source collision shapes.

This checks interpolation of the actual proposed joint path, independently of
the IK solver. It is geometric evidence only, not a native execution outcome.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from carry_tool_actor import declared_sole_support
from device_contact_scope import sha
from ftir_hand import ArmIK


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','handoff','plan','output']:p.add_argument(n,type=Path)
    a=p.parse_args();run=a.run.resolve();h=a.handoff.resolve();plan=a.plan.resolve();out=a.output.resolve()
    proof=json.loads((plan/'review.json').read_text());assert proof['any_candidate_passed']
    assert proof['source_handoff_review_sha256']==sha(h/'review.json')
    previous=json.loads((h/'review.json').read_text());assert previous['public_handoff_sha256']==sha(h/'public_handoff.npz')
    candidate=next(c for c in proof['candidates'] if c['plan']['planned']);paths=candidate['plan']
    prior=json.loads((run/'policy_source/tool_prior.json').read_text());separation=prior['grasp_geometry']['own_robot_separation']
    m=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));m.opt.disableflags &= ~int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    d=mujoco.MjData(m);ik=ArmIK(m);pairs=[(m.geom(x).id,m.geom(y).id) for x,y in separation['pairs']]
    with np.load(h/'public_handoff.npz') as source:initial=source['estimated_qpos'].copy()
    samples=0;minimum=float('inf');violations=[];joint_excess=0.
    for name in ['raise','retract']:
        nodes=np.asarray(paths[name+'_path']['joint_path'])
        for i in range(len(nodes)-1):
            for fraction in np.linspace(0.,1.,11):
                q=nodes[i]+fraction*(nodes[i+1]-nodes[i]);d.qpos[:]=initial;d.qpos[ik.qa]=q
                mujoco.mj_kinematics(m,d);mujoco.mj_comPos(m,d);mujoco.mj_collision(m,d);samples+=1
                for pair in pairs:minimum=min(minimum,float(mujoco.mj_geomDistance(m,d,*pair,.01,None)))
                joint_excess=max(joint_excess,float(np.max(np.maximum(ik.low-q,q-ik.high))))
                bad=[dict(parts=[m.geom(g).name for g in c.geom],distance_m=float(c.dist)) for c in d.contact
                     if c.dist<0. and not declared_sole_support(m,c,prior['carry_support_contacts'])]
                if bad:violations.append(dict(segment=name,node=i,fraction=float(fraction),contacts=bad))
    final=np.asarray(paths['retract_path']['joint_path'][-1]);margin=float(np.min(np.minimum(final-ik.low,ik.high-final)))
    start_jump=float(np.max(abs(np.asarray(paths['raise_path']['joint_path'][0])-initial[ik.qa])))
    checks=dict(no_unpermitted_source_contact=not violations,declared_wrist_margin=minimum>=separation['margin_m']-1e-7,
        original_joint_bounds=joint_excess<=1e-10,original_endpoint_margin=margin>=.08,
        bounded_first_reference_change=start_jump<.002)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,samples=samples,
        minimum_wrist_gap_m=minimum,maximum_joint_limit_excess_rad=joint_excess,endpoint_joint_margin_rad=margin,
        first_reference_maximum_change_rad=start_jump,violations=violations,source_plan_sha256=sha(plan/'review.json'),
        public_model_sha256=sha(run/'controller_model/world.xml'),native_physics_execution=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
