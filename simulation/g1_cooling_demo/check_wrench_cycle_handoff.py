"""Check the live factory against the independently initialized public-input cycle.

Only the public robot, preceding own estimate, images' recorded observation
and previous motor command are used. No physical plant is loaded or advanced.
"""
import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import mujoco
import numpy as np

from adaptive_cycle_completion import enable
from centered_grip_cycle import CenteredGripCycle
from device_contact_scope import sha
from observations import robot_joints
from sample_completion_window import end_from_release
from sample_cycle_policy_request import apply
from settled_grasp_gate import SettledGraspGatedRimReturn
from wrench_balanced_grip import WrenchBalancedGrip
from wrench_sample_actor import WrenchSampleActor


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','inputs','request','output']:p.add_argument(key,type=Path)
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text())
    extracted=json.loads((a.inputs/'review.json').read_text());original=json.loads((a.inputs/'inputs.json').read_text())
    assert sha(a.inputs/'inputs.json')==extracted['inputs_sha256']
    selected=json.loads(a.request.read_text());request=selected['sample_approach']['retained_cycle']
    inputs=apply(original,request['load_settling'])
    m=mujoco.MjModel.from_xml_path(extracted['public_model']);d=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    d.qpos[:]=inputs['initial_own_qpos'];d.qvel[:]=inputs['initial_own_qvel'];mujoco.mj_forward(m,d)
    q=d.qpos.copy();v=d.qvel.copy();u=np.asarray(inputs['initial_torque'])
    prior=dict(inputs['prior'],tool_shape_path=str(Path(c['source_run'])/'object_shape_source/tool_shape.glb'))
    events=json.loads((a.run/'events.json').read_text())
    observation=next(e['observation'] for e in events if e.get('kind')=='sensor_based_active_rim_observation')
    actor=WrenchSampleActor.__new__(WrenchSampleActor)
    actor.m=m;actor.arm_prior=prior;actor.rim_request=selected['sample_approach']
    actor.sample_approach=SimpleNamespace(d=d);actor.rim_memory=inputs['memory'];actor.rim_event=dict(observation=observation)
    actor.sample_cycle=None;actor.poses=[];actor.groot_started=None
    reference=SettledGraspGatedRimReturn(m,d,u,prior,inputs['memory'],None,**inputs['arguments'])
    reference.grip_feedback=WrenchBalancedGrip.inherit(reference.grip_feedback,prior['known_tool_mass_kg'],inputs['load_balance'],prior['known_tool_com_in_wrist_m'],mean_squeeze=request.get('mean_squeeze_n'))
    reference=enable(CenteredGripCycle.inherit(reference,request['closure_centering']))
    if request.get('require_observed_lift') is True:
        from observed_sample_lift_gate import enable as require_lift
        reference=require_lift(reference)
    joints=robot_joints(m)
    packet=dict(joint_position=d.qpos[m.jnt_qposadr[joints]].copy(),joint_velocity=d.qvel[m.jnt_dofadr[joints]].copy(),
        imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
    checks={};maximum=0.;response=None
    try:
        for i in range(3):
            now=i*.001
            obs=dict(packet,time_s=500.+now,head_depth=None,sample_head_rgb=None,sample_head_depth=None)
            response=actor.cycle_update(obs,u,[dict(kind='preceding_approach',time_s=500.)])
            target=reference.torque(dict(packet,time_s=now,depth=None))
            maximum=max(maximum,float(np.max(abs(response['torque']-target))))
        mark=next(e for e in response['events'] if e.get('kind')=='sensor_based_sample_cycle_handoff')
        checks.update(identical_first_three_motor_commands=maximum<1e-10,
            inherited_clock=actor.sample_cycle_started==500.,inherited_request=mark['request']==request,
            same_schedule=mark['schedule_s']==reference.schedule(),
            public_own_state_not_overwritten=np.array_equal(q,d.qpos) and np.array_equal(v,d.qvel),
            no_plant_reset=mark['plant_reset'] is False and mark['object_pose_input'] is False,
            retained_previous_event=response['events'][0]['kind']=='preceding_approach',
            correct_cycle_phase=response['phase']=='sample_rim_cycle' and not response['complete'])
        if request.get('mean_squeeze_n') is not None:
            checks['declared_squeeze_reaches_factory']=actor.sample_cycle.grip_feedback.sample_squeeze_request==request['mean_squeeze_n']
            checks['free_tool_reference_preserved']=np.array_equal(actor.sample_cycle.grip_feedback.nominal_closed_force,
                inputs['prior']['retained_grip_profile']['closed_force_target_n'])
        if request.get('require_observed_lift') is True:
            from observed_sample_lift_gate import ObservedLiftRequired
            checks['observed_lift_gate_reaches_live_factory']=isinstance(actor.sample_cycle,ObservedLiftRequired)
            checks['gate_declared_in_public_handoff']=mark['schedule_s']['observed_lift_required_before_return']['minimum_lift_m']==.005
    finally:
        reference.close()
        if actor.sample_cycle is not None:actor.sample_cycle.close()
    valid=dict(kind='sensor_based_release_feedback',retreat_start_s=39.,native_contact_input=False)
    checks['no_release_does_not_shorten_timeout']=end_from_release([],82.)==82.
    checks['full_retreat_and_settle_preserved']=end_from_release([valid],82.)==46.
    for name,fixture in [('duplicate_release',[valid,valid]),('private_contact_input',[dict(valid,native_contact_input=True)]),
                         ('past_maximum',[dict(valid,retreat_start_s=80.)]),('nonfinite_clock',[dict(valid,retreat_start_s=float('nan'))])]:
        try:end_from_release(fixture,82.);checks[name+'_rejected']=False
        except ValueError:checks[name+'_rejected']=True
    checks={k:bool(v) for k,v in checks.items()}
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,maximum_command_error_nm=maximum,
        public_model_sha256=sha(extracted['public_model']),source_inputs_sha256=sha(a.inputs/'inputs.json'),
        request_sha256=sha(a.request),source_sha256={n:sha(Path(__file__).with_name(n)) for n in
            [Path(__file__).name,'wrench_sample_actor.py','sample_completion_window.py','sample_cycle_policy_request.py']},
        physical_plant_loaded=False,physical_execution=False,complete_demo_qualified=False)
    a.output.mkdir(exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
