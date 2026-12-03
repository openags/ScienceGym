"""Compare a continuous active-inspection handoff with its public-input diagnostic.

Only the public robot, own controller estimate, native sensor packet, previous
command and unposed tool shape are read. No physical plant is integrated.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np
import trimesh

from active_inspection_sample_suffix import ActiveInspectionSampleSuffix
from active_pickup_sample_actor import ToolActor
from device_contact_scope import sha
from held_arm_approach import HeldArmApproach


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('diagnostic',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--sample-request',type=Path);a=p.parse_args()
    c=json.loads((a.diagnostic/'contract.json').read_text());source=Path(c['source_run'])
    sample_request=json.loads(a.sample_request.read_text()) if a.sample_request else c['sample_request']
    if sample_request is None:raise ValueError('A declared sample request is required for the live handoff')
    robot=source/'controller_model/world.xml';assert sha(robot)==c['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text());shape=source/'object_shape_source/tool_shape.glb'
    assert sha(shape)==prior['tool_shape_sha256'];prior=dict(prior,tool_shape_path=str(shape))
    model=mujoco.MjModel.from_xml_path(str(robot));own=mujoco.MjData(model)
    own.qpos[:]=c['initial_controller_qpos'];own.qvel[:]=c['initial_controller_qvel'];mujoco.mj_forward(model,own)
    q=own.qpos.copy();v=own.qvel.copy();u=np.asarray(c['initial_robot_torque'])
    with np.load(Path(c['source_observation'])/'inputs.npz') as z:
        observation={k:z[k].copy() for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    observation.update(time_s=500.,head_depth=None,head_rgb=None,sample_head_depth=None,sample_head_rgb=None)
    actor=ToolActor.__new__(ToolActor);actor.m=model;actor.arm=SimpleNamespace(d=own)
    actor.arm_prior=prior;actor.mesh=trimesh.load(shape,force='scene',process=False).to_geometry()
    actor.tool_mass=prior['known_tool_mass_kg'];actor.tool_com=prior['known_tool_com_in_wrist_m']
    actor.active_request=dict(c['request']);actor.stand_request=sample_request;actor.active_suffix=None
    actor.poses=[];actor.groot_started=100.;actor.fields=ToolActor.fields|{'sample_head_rgb','sample_head_depth'}
    preceding=[dict(kind='preceding_live_arm',time_s=500.)]
    actor.start_active_inspection(observation,u,preceding)
    with np.load(a.diagnostic/'paths.npz') as z:reference_path=z['path']
    initial=HeldArmApproach(model,q,v,u,None,None,actor.tool_mass,actor.tool_com,
        motion_seconds=c['request']['motion_seconds'],authored_path=reference_path,visual_map_feedback=True)
    reference=ActiveInspectionSampleSuffix(model,initial,prior,shape,sample_request)
    checks=dict(source_own_state_retained=np.array_equal(own.qpos,q) and np.array_equal(own.qvel,v),
        same_screened_path=np.max(abs(actor.active_suffix.inspection.path-reference_path))<1e-10,
        inherited_motor_command=np.array_equal(actor.active_suffix.inspection.body,u),
        inherited_events=actor.active_events[0]==preceding[0],live_clock_preserved=actor.active_started==500.)
    errors=[]
    try:
        for i in range(2):
            obs=dict(observation,time_s=500.+i*.001)
            response=actor.update(obs)
            packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
            packet.update(time_s=obs['time_s']-500.,depth=None)
            expected=reference.torque(packet);errors.append(float(np.max(abs(response['torque']-expected))))
            checks['correct_active_phase_'+str(i)]=response['phase']=='station_active_inspection' and not response['complete']
        checks['matching_motor_commands']=max(errors)<1e-10
        bad=dict(observation,object_pose=[0,0,0])
        try:actor.update(bad);checks['unexpected_object_input_rejected']=False
        except ValueError:checks['unexpected_object_input_rejected']=True
    finally:actor.active_suffix.close();reference.close()
    checks={k:bool(v) for k,v in checks.items()};result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        maximum_command_error_nm=max(errors),diagnostic_contract_sha256=sha(a.diagnostic/'contract.json'),
        public_model_sha256=sha(robot),actor_source_sha256=sha(Path(__file__).with_name('active_pickup_sample_actor.py')),
        sample_request_sha256=sha(a.sample_request) if a.sample_request else None,
        physical_execution=False,complete_route_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
