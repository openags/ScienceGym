"""Check live flip handoff after reproducing an actual public command prefix.

Only sensor packets, images, declared public policy inputs and archived motor
commands are read. Native physical poses and the laboratory world are not
loaded. This validates controller continuity, not physical task completion.
"""
import argparse
import importlib
import json
from pathlib import Path
import sys
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from observed_sample_flip_handoff import start,same


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','recipe','output']:p.add_argument(name,type=Path)
    p.add_argument('--time',type=float,required=True)
    p.add_argument('--through-active-suffix',action='store_true');a=p.parse_args();run=a.run.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['sensors_sha256']==sha(run/'sensors.npz') and c['inputs_sha256']==sha(run/'inputs.json')
    assert c['public_model_sha256']==sha(c['public_model'])
    for name,digest in c['source_sha256'].items():
        assert sha(run/name)==digest
        loaded=sys.modules.get(Path(name).stem)
        if loaded is not None and getattr(loaded,'__file__',None):assert sha(loaded.__file__)==digest,name
    sys.path.insert(0,str(run));module=lambda name:importlib.import_module(name)
    transition=module('lift_period_transition').read(run,c,r) if c.get('lift_period_refinement') else None
    inputs=json.loads((run/'inputs.json').read_text());m=mujoco.MjModel.from_xml_path(c['public_model']);own=mujoco.MjData(m)
    own.qpos[:]=inputs['initial_own_qpos'];own.qvel[:]=inputs['initial_own_qvel'];mujoco.mj_forward(m,own)
    actor=module('settled_grasp_gate').SettledGraspGatedRimReturn(m,own,np.asarray(inputs['initial_torque']),inputs['prior'],inputs['memory'],None,**inputs['arguments'])
    actor.grip_feedback=module('wrench_balanced_grip').WrenchBalancedGrip.inherit(actor.grip_feedback,
        inputs['prior']['known_tool_mass_kg'],inputs['load_balance'],inputs['prior']['known_tool_com_in_wrist_m'],
        mean_squeeze=c.get('mean_squeeze_request_n'))
    if c.get('centering_request') is not None:actor=module('centered_grip_cycle').CenteredGripCycle.inherit(actor,c['centering_request'])
    if c.get('adaptive_completion'):actor=module('adaptive_cycle_completion').enable(actor)
    if c.get('require_observed_lift'):actor=module('observed_sample_lift_gate').enable(actor)
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=count=0;maximum=0.;child=None;checks={};handoff=None
    recipe=json.loads(a.recipe.read_text());outer=None
    if a.through_active_suffix:
        from active_inspection_sample_suffix import ActiveInspectionSampleSuffix
        from active_pickup_flip_actor import ToolActor as FullActor
        from observed_flip_sample_suffix import ObservedFlipSampleSuffix
        from pickup_groot_actor import ToolActor as CycleActor
        # Rebase both outer clocks to catch lost/doubled time offsets. The
        # preceding source controller is still reconstructed from raw sensors.
        middle=CycleActor.__new__(CycleActor)
        middle.sample_cycle=actor;middle.sample_cycle_started=100.;middle.sample_cycle_events=[]
        middle.poses=[];middle.groot_started=None;middle.arm_prior=inputs['prior'];middle.rim_memory=inputs['memory']
        suffix=ActiveInspectionSampleSuffix.__new__(ActiveInspectionSampleSuffix)
        suffix.actor=middle;suffix.duration=160.;suffix.stage='sample_rim_cycle';suffix.events=[];suffix.finished=False
        suffix.sample_rgbd_requested=False
        outer=FullActor.__new__(FullActor);outer.active_suffix=ObservedFlipSampleSuffix(suffix,recipe)
        outer.active_started=200.;outer.active_events=[];outer.poses=[];outer.groot_started=None
        def routed(packet,images):
            obs={k:packet[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
            obs.update(time_s=float(packet['time_s'])+300.,head_depth=packet['depth'],
                sample_head_rgb=None if images is None else images['head_rgb'],
                sample_head_depth=None if images is None else images['head_depth'])
            return outer.active_update(obs)
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,t in enumerate(sensors['time_s']):
                if t>a.time+1e-8:break
                packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(t-frames[fi]['time_s'])<1e-8:
                    path=run/'camera_frames'/frames[fi]['file'];assert sha(path)==frames[fi]['sha256']
                    with np.load(path) as z:
                        packet['depth']=z['head_depth'].copy()
                        if 'sample_head_depth' in z:images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                    fi+=1
                if outer is not None and abs(t-a.time)<1e-8:
                    routed_response=routed(packet,images);command=routed_response['torque']
                else:
                    command=actor.torque(packet)
                    if images is not None:actor.observe_sample(float(t),images)
                step=(module('lift_period_transition').command_step(float(t),c['physics_timestep_s'],transition)
                    if transition is not None else round(float(t)/c['physics_timestep_s']))
                assert cursor<=step<shape[0];stream.read((step-cursor)*stride)
                recorded=np.frombuffer(stream.read(stride),dtype=dtype)[c['laboratory_actuation']['robot_motor_ids']];cursor=step+1
                maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1
                if i%10000==0:print(json.dumps(dict(time_s=float(t),maximum_command_error_nm=maximum)),flush=True)
                if abs(t-a.time)<1e-8:
                    if outer is None:child,first=start(actor,packet,command,inputs['prior'],inputs['memory'],recipe)
                    else:
                        child=outer.active_suffix.flip;first=command
                        if child is None:raise ValueError('Active suffix did not hand off on the fresh lift packet')
                    checks=child.handoff_report['checks'];handoff=child.handoff_report
                    old_q=actor.d.qpos.copy();old_v=actor.d.qvel.copy();old_command=actor.grip_feedback.command.copy()
                    old_filtered=actor.grip_feedback.filtered.copy();old_events=list(actor.observation_events)
                    next_packet={k:sensors[k][i+1] for k in sensors};next_packet.update(time_s=.001,depth=None)
                    if outer is None:next_command=child.torque(next_packet)
                    else:
                        next_source={k:sensors[k][i+1] for k in sensors};next_source['depth']=None
                        next_response=routed(next_source,None);next_command=next_response['torque']
                        marks=[e for e in next_response['events'] if e.get('kind')=='sensor_based_observed_flip_handoff']
                        checks.update(active_suffix_handoff_exactly_once=len(marks)==1,
                            global_handoff_time_rebased=len(marks)==1 and abs(marks[0]['time_s']-(float(t)+300.))<1e-8,
                            suffix_requests_fresh_images=next_response['sample_rgbd_requested'],
                            suffix_does_not_claim_completion=not next_response['complete'],
                            suffix_routes_to_turn=next_response['phase']=='sample_observed_flip',
                            suffix_exposes_live_turn_own_state=outer.active_suffix.d is child.d)
                    checks.update(complete_prefix_reproduced=maximum<1e-8,first_output_exact=np.array_equal(first,command),
                        next_command_finite_and_bounded=np.isfinite(next_command).all() and np.all(next_command>=m.actuator_ctrlrange[:,0]) and np.all(next_command<=m.actuator_ctrlrange[:,1]),
                        source_actor_unchanged_by_child_update=np.array_equal(old_q,actor.d.qpos) and np.array_equal(old_v,actor.d.qvel)
                            and np.array_equal(old_command,actor.grip_feedback.command) and np.array_equal(old_filtered,actor.grip_feedback.filtered)
                            and same(old_events,actor.observation_events),
                        child_odometry_clock_advanced=abs(child.estimate.previous_time-.001)<1e-10,
                        source_odometry_clock_unchanged=abs(actor.estimate.previous_time-float(t))<1e-8,
                        source_grip_history_retained=len(actor.grip_feedback.history)==count,
                        child_grip_history_separate=len(child.grip_feedback.history)==1)
                    break
    finally:
        actor.close()
        if child is not None:child.close()
    if handoff is None:raise ValueError('Requested handoff packet was not reached')
    checks={key:bool(value) for key,value in checks.items()};handoff=dict(handoff,checks=checks)
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'observed_sample_flip_handoff.py','observed_rim_flip_controller.py','observed_rim_flip_planning.py','observed_pose_dwell.py']
    if outer is not None:files+=['observed_flip_sample_suffix.py','active_pickup_flip_actor.py',
        'active_inspection_sample_suffix.py','active_pickup_sample_actor.py','pickup_groot_actor.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,source_time_s=float(t),
        replayed_prefix_commands=count,maximum_prefix_command_error_nm=maximum,source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=r['trace_sha256'],source_sensors_sha256=r['sensors_sha256'],recipe_sha256=sha(a.recipe),
        source_sha256={name:sha(a.output/name) for name in files},handoff=handoff,
        active_suffix_routing_checked=outer is not None,
        rebased_routing_packets_checked=2 if outer is not None else 0,
        physical_plant_loaded=False,continuous_physics_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(passed=report['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v])),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
