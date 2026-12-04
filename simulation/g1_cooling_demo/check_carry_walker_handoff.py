"""Check first and subsequent loaded walking solves with public robot state.

This is a controller lifecycle regression. The torque solver is intercepted
to inspect its constraints, so these calls grant no physical execution credit.
"""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

import mujoco
import numpy as np

from balance import Balance
from carry_tool_actor import LoadedWalker, ToolActor
from device_contact_scope import sha
from observations import robot_joints
from quasistatic_walking import StanceEstimate
from robot_separation import RobotSeparation


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','handoff','output']:parser.add_argument(name,type=Path)
    a=parser.parse_args();run=a.run.resolve();handoff=a.handoff.resolve();out=a.output.resolve()
    evidence=json.loads((handoff/'review.json').read_text())
    assert evidence['maximum_prefix_response_error']==0.
    assert evidence['public_handoff_sha256']==sha(handoff/'public_handoff.npz')
    m=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'))
    prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    d=mujoco.MjData(m)
    with np.load(handoff/'public_handoff.npz') as z:
        d.qpos[:]=z['estimated_qpos'];d.qvel[:]=z['estimated_qvel']
    mujoco.mj_forward(m,d)
    actor=ToolActor.__new__(ToolActor);actor.m=m;actor.d=d
    actor.names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    actor.base_return_target=None;actor.body_joint_damper=True;actor.phase='carry_walk_out'
    actor.previous_balance_time=None;actor.walk_body_posture_weight=None;actor.support_inset_m=0.
    actor.last_time=0.;actor.estimate=StanceEstimate(m,d,d.qpos[:2].copy())
    joints=m.actuator_trnid[:,0];qa=m.jnt_qposadr[joints]
    sensors=robot_joints(m)
    packet=dict(time_s=0.,joint_position=d.qpos[m.jnt_qposadr[sensors]].copy(),joint_velocity=d.qvel[m.jnt_dofadr[sensors]].copy(),
        imu_quaternion=d.qpos[3:7].copy(),imu_gyro=d.qvel[3:6].copy())
    actor.estimate.update(dict(packet,depth=None))
    actor.balance=Balance(m,d)
    spec=prior['grasp_geometry']['own_robot_separation']
    actor.own_separation=RobotSeparation(m,spec['pairs'],margin=spec['margin_m'],
        activation=spec['activation_m'],frequency=spec['frequency_rad_s'])
    actor.carry_com_height=float(d.subtree_com[m.body('pelvis').id,2])
    actor.carry_pelvis_rotation=d.body('pelvis').xmat.reshape(3,3).copy()
    wrist=d.site('right_wrist_reference');actor.wrist_rotation=wrist.xmat.reshape(3,3).copy()
    target=wrist.xpos.copy();posture=d.qpos[qa].copy();calls=[]
    actor.walker=LoadedWalker(actor,d.qpos[:2]-[.06,0.])
    lazy=actor.walker.balance is None

    def solve(balance,**kwargs):
        constraints=getattr(balance,'self_separation_constraints',None)
        calls.append(dict(time_s=actor.carry_observation['time_s'],
            fresh_constraints=constraints is actor.balance.self_separation_constraints,
            constrained=bool(constraints),wrist_target_preserved=bool(np.array_equal(kwargs['targets']['right'],target)),
            source_body_limit_margin=balance.joint_limit_margin_rad==.01))
        balance.last_solver_attempts=[dict(status='intercepted_for_regression')]
        return np.zeros(m.nu)

    with patch.object(Balance,'torque',solve):
        for t in [0.,.01]:
            actor.carry_observation=dict(packet,time_s=t)
            actor.balance.self_separation_constraints=actor.own_separation.constraints(d,t)
            torque=actor.balance_torque(target,posture,{})
            assert torque.shape==(43,) and np.isfinite(torque).all()
    checks=dict(lazy_balance_exercised=lazy,two_constrained_solves=len(calls)==2,
        constraints_present_before_first_solve=all(x['constrained'] for x in calls),
        constraints_refreshed_each_solve=all(x['fresh_constraints'] for x in calls),
        wrist_task_preserved=all(x['wrist_target_preserved'] for x in calls),
        source_body_limit_margin_preserved=all(x['source_body_limit_margin'] for x in calls))
    out.mkdir(parents=True,exist_ok=False)
    names=[Path(__file__).name,'carry_tool_actor.py','quasistatic_walking.py','robot_separation.py']
    for n in names:(out/n).write_bytes(Path(__file__).with_name(n).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,solves=calls,
        source_handoff_sha256=sha(handoff/'public_handoff.npz'),source_sha256={n:sha(out/n) for n in names},
        physical_execution=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
