"""Run a short native sample trial from declared recorded positions/velocities.

The controller starts from separately replayed public handoff inputs. Restoring
the physical state starts a new initialized diagnostic; source sleep history,
route qualification and whole-episode continuity are not transferred.
"""
import argparse
import json
from pathlib import Path
import signal
import time
import zipfile

import mujoco
import numpy as np

from centered_grip_cycle import CenteredGripCycle
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from gravity_balanced_grip import GravityBalancedGrip
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from sample_cycle_monitor import SampleCycleMonitor
from settled_grasp_gate import SettledGraspGatedRimReturn
from tool_cameras import HeadDepthCamera, ToolCameras
from tool_contact_guard import ToolContactGuard


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ['run','inputs','output']:parser.add_argument(key,type=Path)
    parser.add_argument('--centering-request',type=Path)
    parser.add_argument('--maximum-seconds',type=float,default=82.)
    parser.add_argument('--cached-contact-checks',action='store_true')
    parser.add_argument('--wrench-balance',action='store_true')
    parser.add_argument('--adaptive-completion',action='store_true')
    parser.add_argument('--settling-request',type=Path)
    parser.add_argument('--tip-response-time',type=float)
    parser.add_argument('--mean-squeeze',type=float)
    parser.add_argument('--native-step',type=float,choices=[.00005,.000025,.0000125],default=.00005)
    parser.add_argument('--lift-native-step',type=float,choices=[.000025,.0000125])
    parser.add_argument('--require-observed-lift',action='store_true')
    parser.add_argument('--sleep-idle-pen',action='store_true')
    a=parser.parse_args();run=a.run.resolve();out=a.output.resolve()
    if a.mean_squeeze is not None and not a.wrench_balance:parser.error('Sample squeeze requires the wrench policy')
    if a.lift_native_step is not None and a.lift_native_step>=a.native_step:
        parser.error('The public lift decision may only refine the native step')
    if not 1.<=a.maximum_seconds<=82.:parser.error('Diagnostic horizon must be 1 to 82 seconds')
    c=json.loads((run/'contract.json').read_text());source_review=json.loads((run/'review.json').read_text())
    extracted=json.loads((a.inputs/'review.json').read_text());inputs=json.loads((a.inputs/'inputs.json').read_text())
    assert extracted['passed'] and extracted['source_contract_sha256']==sha(run/'contract.json')
    assert extracted['inputs_sha256']==sha(a.inputs/'inputs.json')
    assert source_review['trace_sha256']==sha(run/'trace.npz') and c['world_sha256']==sha(run/'world.xml')
    assert sha(extracted['public_model'])==extracted['public_model_sha256']
    policy_override=None
    if a.settling_request:
        from sample_cycle_policy_request import apply
        policy_override=json.loads(a.settling_request.read_text());inputs=apply(inputs,policy_override)
    files=[Path(__file__).name,'centered_grip_cycle.py','gravity_balanced_grip.py','settled_grasp_gate.py',
        'grasp_gated_rim_return.py','load_gated_rim_return.py','observed_rim_return.py','retained_rim_controller.py',
        'retained_grip_feedback.py','held_arm_approach.py','sample_cycle_monitor.py','tool_contact_guard.py',
        'tool_cameras.py','laboratory_actuation.py','observations.py','coupon_camera_observation.py',
        'optical_coupon_observation.py','rolling_foot_odometry.py','map_localization.py','balance.py',
        'conic_balance.py','robot_separation.py']
    if a.cached_contact_checks:files.append('sample_contact_checks.py')
    if a.wrench_balance:files.append('wrench_balanced_grip.py')
    if a.adaptive_completion:files.append('adaptive_cycle_completion.py')
    if policy_override is not None:files.append('sample_cycle_policy_request.py')
    if a.tip_response_time is not None:files.append('probe_tip_contact_response.py')
    if a.lift_native_step is not None:files.append('lift_period_transition.py')
    if a.require_observed_lift:files.append('observed_sample_lift_gate.py')
    if a.sleep_idle_pen:files.append('idle_pen_sleep.py')
    for name in files:
        if name in c['source_sha256']:assert sha(Path(__file__).with_name(name))==c['source_sha256'][name],name
    cm=mujoco.MjModel.from_xml_path(extracted['public_model']);own=mujoco.MjData(cm)
    own.qpos[:]=inputs['initial_own_qpos'];own.qvel[:]=inputs['initial_own_qvel'];mujoco.mj_forward(cm,own)
    actor=SettledGraspGatedRimReturn(cm,own,np.asarray(inputs['initial_torque']),inputs['prior'],inputs['memory'],None,**inputs['arguments'])
    actor.grip_feedback=GravityBalancedGrip.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'])
    if a.wrench_balance:
        from wrench_balanced_grip import WrenchBalancedGrip
        actor.grip_feedback=WrenchBalancedGrip.inherit(actor.grip_feedback,inputs['prior']['known_tool_mass_kg'],inputs['load_balance'],inputs['prior']['known_tool_com_in_wrist_m'],mean_squeeze=a.mean_squeeze)
    centering=None
    if a.centering_request:
        centering=json.loads(a.centering_request.read_text());actor=CenteredGripCycle.inherit(actor,centering)
    if a.adaptive_completion:
        from adaptive_cycle_completion import enable
        actor=enable(actor)
    if a.require_observed_lift:
        from observed_sample_lift_gate import enable as require_observed_lift
        actor=require_observed_lift(actor)
    out.mkdir(parents=True,exist_ok=False)
    contact_revision=None
    if a.tip_response_time is not None:
        from probe_tip_contact_response import contact_variant
        pairs=contact_variant(run/'world.xml',out/'world.xml',a.tip_response_time)
        contact_revision=dict(kind='terminal_copper_response',time_constant_s=a.tip_response_time,
            pairs=pairs,source_world_sha256=sha(run/'world.xml'),physical_bounds_changed=False,
            hardware_calibration_claimed=False,source_qualification_transferred=False)
    else:(out/'world.xml').write_bytes((run/'world.xml').read_bytes())
    pen_sleep_revision=None
    if a.sleep_idle_pen:
        from idle_pen_sleep import bind as bind_pen_sleep
        pen_sleep_revision=bind_pen_sleep(out/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));m.opt.timestep=a.native_step;d=mujoco.MjData(m)
    index=round(extracted['source_handoff_time_s']/.001)
    with zipfile.ZipFile(run/'trace.npz') as archive:row=rows(archive,'samples',index,index+1)[0]
    changes=json.loads((run/'physics_period_transitions.json').read_text())
    assert changes==source_review['period_transitions'] and len(changes)==1
    source_sample_step=float(changes[0]['selected_s'])
    assert abs(changes[0]['time_s']-extracted['source_handoff_time_s'])<1e-8
    assert source_sample_step in {.00005,.000025,.0000125}
    assert abs(row[0]-extracted['source_handoff_time_s']-source_sample_step)<1e-8
    q=row[1:1+m.nq].copy();v=row[1+m.nq:].copy()
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    source=Path(c['source_run']);physical_contract=json.loads((source/'contract.json').read_text())
    guard_type=ToolContactGuard;monitor_type=SampleCycleMonitor
    if a.cached_contact_checks:
        from sample_contact_checks import CachedToolContactGuard, CachedSampleCycleMonitor
        guard_type=CachedToolContactGuard;monitor_type=CachedSampleCycleMonitor
    guard=guard_type(m,dict(physical_contract,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    names=[cm.joint(j).name for j in robot_joints(cm)]
    def packet():
        return dict(time_s=float(d.time),depth=None,
            joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
    (out/'camera_frames').mkdir()
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    (out/'inputs.json').write_text(json.dumps(inputs,indent=2)+'\n')
    contract=dict(scope=__doc__,source_run=str(run),source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=source_review['trace_sha256'],source_inputs_review_sha256=sha(a.inputs/'review.json'),
        inputs_sha256=sha(out/'inputs.json'),world_sha256=sha(out/'world.xml'),
        public_model=extracted['public_model'],public_model_sha256=sha(extracted['public_model']),
        source_state_time_s=float(row[0]),source_controller_handoff_time_s=extracted['source_handoff_time_s'],
        initial_qpos=q.tolist(),initial_qvel=v.tolist(),all_initial_positions_and_velocities_retained=True,
        controller_inputs=inputs,policy_override=policy_override,contact_response_revision=contact_revision,
        source_inputs_path=str((a.inputs/'inputs.json').resolve()),source_inputs_sha256=sha(a.inputs/'inputs.json'),
        centering_request=centering,physical_acceptance=c['physical_acceptance'],
        laboratory_actuation=actuation.describe(),physics_timestep_s=float(m.opt.timestep),worker_threads=4,
        controller_period_s=.001,maximum_diagnostic_seconds=a.maximum_seconds,controller_schedule=actor.schedule(),
        source_sha256={name:sha(out/name) for name in files},plant_history_restored=False,
        cached_contact_checks=a.cached_contact_checks,wrench_balance=a.wrench_balance,adaptive_completion=a.adaptive_completion,
        mean_squeeze_request_n=a.mean_squeeze,
        require_observed_lift=a.require_observed_lift,
        idle_pen_sleep_revision=pen_sleep_revision,
        source_record_after_handoff_offset_s=source_sample_step,
        sample_period_revision=dict(original_s=source_sample_step,selected_s=a.native_step,control_period_s=.001,physical_bounds_changed=False),
        lift_period_refinement=None if a.lift_native_step is None else dict(selected_s=a.lift_native_step,
            trigger='public_controller_lift_decision',physical_bounds_changed=False),
        controller_isolated=False,native_object_state_input=False,source_qualification_transferred=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    monitor=monitor_type(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':actor.duration-1.})
    force=np.zeros(6);relevant=np.isin(m.geom_bodyid,list(guard.tool))
    wrist=d.body('right_wrist_yaw_link');initial_relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    physical_joints=m.actuator_trnid[actuation.motor_ids,0];qa=m.jnt_qposadr[physical_joints]
    ranges=m.jnt_range[physical_joints];initial_height=float(d.qpos[2])
    samples=[];commands=[];sensors=[];frames=[];loads_record=[];side_contacts=[]
    stride=round(.001/m.opt.timestep);next_camera=.5;next_progress=0.;step=0;until_control=0;transitions=[]
    started=time.monotonic();failure=violation=None;peak_load=peak_drift=0.;command=None
    stop={'signal':None};handlers={}
    for number in [signal.SIGINT,signal.SIGTERM]:
        handlers[number]=signal.signal(number,lambda number,frame:stop.update(signal=number))
    try:
        while d.time<min(actor.duration,a.maximum_seconds)+.0005:
            if stop['signal'] is not None:
                raise RuntimeError('Diagnostic interrupted by signal '+str(stop['signal'])+'; partial trace retained')
            control_tick=until_control==0
            if control_tick:
                obs=packet();images=None
                if d.time>=next_camera-1e-8:
                    obs['depth']=camera.read(d);saved=dict(head_depth=obs['depth'])
                    if actor.wants_sample_image(d.time):
                        images=sample_camera.read(d);saved.update(sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
                    name=f'{len(frames):05d}.npz';np.savez_compressed(out/'camera_frames'/name,**saved)
                    frames.append(dict(time_s=float(d.time),file=name,sha256=sha(out/'camera_frames'/name)));next_camera+=.5
                sensors.append({k:v for k,v in obs.items() if k!='depth'})
                command=actor.torque(obs)
                if images is not None:actor.observe_sample(float(d.time),images)
                if (a.lift_native_step is not None and not transitions and actor.lift_time is not None
                        and d.time>=actor.lift_time-1e-8):
                    transitions.append(dict(time_s=float(d.time),native_step=step,previous_s=float(m.opt.timestep),
                        selected_s=a.lift_native_step,trigger='public_controller_lift_decision',physical_state_reset=False))
                    m.opt.timestep=a.lift_native_step;stride=round(.001/m.opt.timestep)
                if actor.finished:break
                until_control=stride
            actuation.write_robot(d,command);actuation.idle_devices(d);commands.append(d.ctrl.copy())
            mujoco.mj_step(m,d)
            violation=guard.first_violation(d,float(d.time-m.opt.timestep))
            if violation:raise RuntimeError('Native contact boundary failed: '+str(violation))
            loads={body:0. for body in guard.allowed};sides={'negative':0.,'positive':0.}
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];bs=set(map(int,m.geom_bodyid[contact.geom]));mujoco.mj_contactForce(m,d,int(ci),force)
                if len(bs&guard.tool)==1:
                    for body in bs&guard.allowed:loads[body]+=max(0.,float(force[0]))
                    if not bs&guard.allowed and guard.coupon not in bs and force[0]>.05:raise RuntimeError('Unexpected tool support')
                if guard.coupon in bs:
                    for g in contact.geom:
                        for side in sides:
                            if m.geom(int(g)).name.startswith(side+'_steel_arm_'):sides[side]+=max(0.,float(force[0]))
            if a.adaptive_completion:monitor.final_window=actor.duration-1.
            error=monitor.update(d,float(d.time-m.opt.timestep),0.)
            if error:raise RuntimeError(error)
            wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
            peak_drift=max(peak_drift,float(np.linalg.norm(relative-initial_relative)));peak_load=max(peak_load,max(loads.values()))
            if peak_drift>.003 or peak_load>4.:raise RuntimeError('Original retained tool drift/load bound exceeded')
            if np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))>.001:raise RuntimeError('Official motor joint range exceeded')
            if d.body('pelvis').xmat[8]<np.cos(.2) or initial_height-d.qpos[2]>.05:raise RuntimeError('Standing balance boundary failed')
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number) or not np.isfinite(d.qpos).all():raise RuntimeError('External force or numerical failure')
            if control_tick:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);loads_record.append([d.time,peak_drift,*loads.values()])
                side_contacts.append([d.time,*sides.values()])
            if d.time>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(d.time),motion_clock_s=actor.motion_time(float(d.time)),
                    lift_start_s=actor.lift_time,load_gate=actor.settled_gate.last,
                    center_shift_m=None if centering is None else actor.centering.shift,
                    native_sample_jaw_loads_n=sides,private_jaw_loads_sent_to_controller=False,
                    maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load)),flush=True)
                next_progress+=.5
            step+=1;until_control-=1
    except (ValueError,RuntimeError) as error:failure=str(error)
    finally:
        actor.close();camera.close();sample_camera.close()
        for number,handler in handlers.items():signal.signal(number,handler)
    np.savez_compressed(out/'trace.npz',samples=np.asarray(samples),motor_controls=np.asarray(commands),
        initial_qpos=q,initial_qvel=v,final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy(),
        loads=np.asarray(loads_record),private_sample_jaw_loads=np.asarray(side_contacts))
    np.savez_compressed(out/'sensors.npz',**{k:np.array([p[k] for p in sensors]) for k in sensors[0]})
    np.savez_compressed(out/'grip_observer.npz',history=np.asarray(actor.grip_feedback.history),
        centering_history=np.asarray([] if centering is None else actor.centering.history))
    (out/'camera_frames/index.json').write_text(json.dumps(frames,indent=2)+'\n')
    events=dict(grasp=actor.grasp_events,release=actor.release_events,sample_observations=actor.observation_events,
        balance_reference=actor.grip_feedback.balance_reference)
    (out/'events.json').write_text(json.dumps(events,indent=2)+'\n')
    (out/'physics_period_transitions.json').write_text(json.dumps(transitions,indent=2)+'\n')
    sample=monitor.report(d);completed=bool(actor.finished)
    report=dict(scope=__doc__,passed_runtime_diagnostic=failure is None and completed and sample['passed'],
        failure=failure,violation=violation,reached_diagnostic_horizon=not completed and failure is None,
        controller_finished=completed,sample_cycle=sample,simulated_seconds=float(d.time),
        maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load,wall_seconds=time.monotonic()-started,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        sensors_sha256=sha(out/'sensors.npz'),source_qualification_transferred=False,
        period_transitions_sha256=sha(out/'physics_period_transitions.json'),
        preceding_continuity_credited=False,independent_replay_required=True,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
