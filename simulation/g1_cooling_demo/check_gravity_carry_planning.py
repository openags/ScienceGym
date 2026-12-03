"""Check public-state planning and motor-reference boundaries, not execution."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from evaluate_tool_actuation_recording import sha
from gravity_aligned_carry import GravityAlignedCarry
from walking_actor import SDK_JOINTS


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','handoff','output']:parser.add_argument(name,type=Path)
    args=parser.parse_args();run=args.run;handoff=args.handoff;out=args.output
    evidence=json.loads((handoff/'review.json').read_text())
    assert evidence['public_handoff_sha256']==sha(handoff/'public_handoff.npz')
    assert evidence['source_model_sha256']==sha(run/'controller_model/world.xml')
    assert evidence['maximum_prefix_response_error']==0.
    model=mujoco.MjModel.from_xml_path(str(run/'controller_model/world.xml'));data=mujoco.MjData(model)
    with np.load(handoff/'public_handoff.npz') as z:
        data.qpos[:]=z['estimated_qpos'];data.qvel[:]=z['estimated_qvel']
    mujoco.mj_forward(model,data);before=data.qpos.copy()
    prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    shape=run/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    mesh=trimesh.load(shape,force='scene',process=False).to_geometry()
    motors=np.array([i for i,j in enumerate(model.actuator_trnid[:,0]) if model.joint(int(j)).name not in SDK_JOINTS[:15]])
    target=data.qpos[model.jnt_qposadr[model.actuator_trnid[motors,0]]].copy()
    out.mkdir(parents=True,exist_ok=False)
    alignment=GravityAlignedCarry(model,data,prior,mesh,motors,target,tilt_degrees=90.)
    commands=np.array([alignment.target(t) for t in np.linspace(0.,12.,1201)])
    unchanged=np.setdiff1d(np.arange(len(motors)),alignment.slots)
    checks=dict(first_reference_unchanged=np.array_equal(alignment.target(0.),target),
        only_right_arm_reference_changed=np.array_equal(commands[:,unchanged],np.broadcast_to(target[unchanged],commands[:,unchanged].shape)),
        own_state_not_changed=np.array_equal(data.qpos,before),
        endpoint_margin=alignment.evidence['endpoint_source_joint_margin_rad']>=.08,
        finite_continuous_commands=bool(np.isfinite(commands).all() and np.max(abs(np.diff(commands,axis=0)))<.01),
        heel_down_target=alignment.evidence['proposed_tool_axis_z']<-.999,
        source_motor_limits=alignment.evidence['motor_targets_within_source_limits'])
    for name,t in [('negative_clock',-1.),('nonfinite_clock',float('nan'))]:
        try:alignment.target(t);checks[name+'_rejected']=False
        except ValueError:checks[name+'_rejected']=True
    try:
        GravityAlignedCarry(model,data,prior,mesh,[],[])
        checks['missing_arm_motors_rejected']=False
    except ValueError:checks['missing_arm_motors_rejected']=True
    plant=mujoco.MjModel.from_xml_path(str(run/'world.xml'));native=mujoco.MjData(plant)
    try:
        GravityAlignedCarry(plant,native,prior,mesh,motors,target)
        checks['plant_model_rejected']=False
    except ValueError:checks['plant_model_rejected']=True
    sources={}
    for name in [Path(__file__).name,'gravity_aligned_carry.py','held_arm_planning.py','ftir_hand.py']:
        path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());sources[name]=sha(path)
    report=dict(scope=__doc__,checks=checks,passed=all(checks.values()),source_sha256=sources,
        public_handoff_sha256=sha(handoff/'public_handoff.npz'),public_model_sha256=sha(run/'controller_model/world.xml'),
        planning=alignment.evidence,physical_execution=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(checks=checks,passed=report['passed'])))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
