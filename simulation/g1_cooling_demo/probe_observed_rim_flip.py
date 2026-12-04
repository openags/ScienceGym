"""Execute an initialized loaded flip in the original full laboratory.

Physical positions/velocities initialize a separate native trial. Public
controller inputs come from a reproduced sensor/command prefix. No route
continuity, source sleep history, release or full experiment is credited.
"""
import argparse
import json
from pathlib import Path
import signal
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from ftir_mount_audit import NativeMountAudit
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from observed_rim_flip_controller import ObservedRimFlip,ObservedRimFlipWithObservation
from sample_contact_checks import CachedToolContactGuard,CachedSampleCycleMonitor
from tool_cameras import HeadDepthCamera,ToolCameras


def original_guard_contract(source):
    visited=set()
    while source.resolve() not in visited:
        visited.add(source.resolve());c=json.loads((source/'contract.json').read_text())
        if 'allowed_tool_contact_bodies' in c:return c
        source=Path(c['source_run'])
    raise ValueError('Original contact contract is missing')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','inputs','recipe','screen','geometry','balance','output']:p.add_argument(name,type=Path)
    p.add_argument('--motion-seconds',type=float,default=44.)
    p.add_argument('--require-back-observation',action='store_true')
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve()
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'review.json').read_text())
    exported=json.loads((a.inputs/'inputs.json').read_text());er=json.loads((a.inputs/'review.json').read_text())
    screen=json.loads((a.screen/'review.json').read_text());geometry=json.loads((a.geometry/'review.json').read_text())
    balance=json.loads((a.balance/'review.json').read_text());recipe=json.loads(a.recipe.read_text())
    assert er['passed'] and er['source_contract_sha256']==sha(source/'contract.json')
    assert er['source_trace_sha256']==r['trace_sha256']==sha(source/'trace.npz')
    assert er['inputs_sha256']==sha(a.inputs/'inputs.json') and er['own_state_sha256']==sha(a.inputs/'own_state.npz')
    assert c['world_sha256']==sha(source/'world.xml') and er['public_model_sha256']==sha(er['public_model'])
    assert screen['passed_public_planning'] and screen['request_sha256']==sha(a.recipe)
    assert screen['paths_sha256']==sha(a.screen/'paths.npz') and screen['public_model_sha256']==er['public_model_sha256']
    assert geometry['passed_dense_geometry'] and geometry['source_screen_sha256']==sha(a.screen/'review.json')
    assert geometry['source_trace_sha256']==r['trace_sha256'] and geometry['source_world_sha256']==c['world_sha256']
    assert balance['passed_static_equilibrium'] and balance['source_path_review_sha256']==sha(a.geometry/'review.json')
    assert balance['public_robot_sha256']==er['public_model_sha256']
    cm=mujoco.MjModel.from_xml_path(er['public_model']);own=mujoco.MjData(cm)
    with np.load(a.inputs/'own_state.npz') as z:
        own.qpos[:]=z['qpos'];own.qvel[:]=z['qvel'];initial_torque=z['torque'].copy()
    mujoco.mj_forward(cm,own);q_before=own.qpos.copy();v_before=own.qvel.copy()
    # Compile both immutable models before the policy creates rendering
    # resources. The copied XML below is hash-identical to this source file.
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));m.opt.timestep=.0000125;d=mujoco.MjData(m)
    actor_type=ObservedRimFlipWithObservation if a.require_back_observation else ObservedRimFlip
    actor=actor_type(cm,own,initial_torque,exported,recipe,a.motion_seconds)
    with np.load(a.screen/'paths.npz') as z:
        assert np.array_equal(actor.path,z['own_path']) and np.array_equal(actor.planned_wrists,z['wrist_targets'])
    assert np.array_equal(own.qpos,q_before) and np.array_equal(own.qvel,v_before)
    physical=original_guard_contract(source);assert physical['physical_acceptance']==c['physical_acceptance']
    out.mkdir(parents=True,exist_ok=False);(out/'world.xml').write_bytes((source/'world.xml').read_bytes())
    assert sha(out/'world.xml')==c['world_sha256']
    index=round(er['source_time_s']/.001)
    with zipfile.ZipFile(source/'trace.npz') as archive:state=rows(archive,'samples',index,index+1)[0]
    assert abs(state[0]-er['source_time_s']-.0000125)<1e-8
    q=state[1:1+m.nq].copy();v=state[1+m.nq:].copy();d.qpos[:]=q;d.qvel[:]=v
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    monitor=CachedSampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':actor.duration+1.})
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    names=[cm.joint(j).name for j in robot_joints(cm)];joints=m.actuator_trnid[actuation.motor_ids,0]
    qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints];ranges=m.jnt_range[joints]
    urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf')
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    speeds=np.array([float(limits[m.joint(int(j)).name]['velocity']) for j in joints])
    efforts=np.array([float(limits[m.joint(int(j)).name]['effort']) for j in joints])
    files=[Path(__file__).name,'observed_rim_flip_controller.py','observed_rim_flip_planning.py',
        'held_arm_approach.py','retained_grip_feedback.py','wrench_balanced_grip.py','gravity_balanced_grip.py',
        'rolling_foot_odometry.py','map_localization.py','balance.py','conic_balance.py','robot_separation.py',
        'sample_contact_checks.py','sample_cycle_monitor.py','tool_contact_guard.py','tool_cameras.py',
        'laboratory_actuation.py','observations.py','observed_sample_lift_gate.py','carry_tool_actor.py',
        'ftir_mount_audit.py']
    if a.require_back_observation:files+=['copper_back_observation.py','coupon_camera_observation.py','optical_coupon_observation.py','observed_pose_dwell.py']
    for name in files:
        file=Path(__file__).with_name(name)
        if name in c['source_sha256']:assert sha(file)==c['source_sha256'][name],name
        (out/name).write_bytes(file.read_bytes())
    (out/'inputs.json').write_bytes((a.inputs/'inputs.json').read_bytes());(out/'recipe.json').write_bytes(a.recipe.read_bytes())
    np.savez_compressed(out/'public_path.npz',qpos=actor.path,wrist_targets=actor.planned_wrists,
                        initial_own_qpos=own.qpos,initial_own_qvel=own.qvel,initial_torque=initial_torque)
    contract=dict(scope=__doc__,source_run=str(source),source_contract_sha256=sha(source/'contract.json'),
        source_trace_sha256=r['trace_sha256'],source_inputs_review_sha256=sha(a.inputs/'review.json'),
        source_state_time_s=float(state[0]),source_controller_time_s=er['source_time_s'],
        source_state_after_controller_offset_s=.0000125,initial_qpos=q.tolist(),initial_qvel=v.tolist(),
        public_model=er['public_model'],public_model_sha256=er['public_model_sha256'],
        inputs_sha256=sha(out/'inputs.json'),recipe_sha256=sha(out/'recipe.json'),public_path_sha256=sha(out/'public_path.npz'),
        screen_review_sha256=sha(a.screen/'review.json'),geometry_review_sha256=sha(a.geometry/'review.json'),
        balance_review_sha256=sha(a.balance/'review.json'),world_sha256=sha(out/'world.xml'),
        physical_acceptance=c['physical_acceptance'],original_guard_contract=physical,
        physics_timestep_s=float(m.opt.timestep),worker_threads=4,controller_period_s=.001,
        motion_seconds=a.motion_seconds,duration_s=actor.duration,laboratory_actuation=actuation.describe(),
        required_back_observation=a.require_back_observation,
        back_observation_recipe=(dict(raised_turn_seconds=actor.turn_seconds,maximum_wait_s=8.,minimum_pose_dwell_s=.5,
            maximum_center_difference_m=.001,maximum_normal_angle_rad=.03,known_copper_thickness_m=.0005)
            if a.require_back_observation else None),
        source_sha256={name:sha(out/name) for name in files},
        task_bounds=dict(maximum_tool_drift_m=.003,maximum_finger_load_n=4.,minimum_three_finger_fraction=.9,
            maximum_pelvis_tilt_rad=.2,maximum_height_error_from_declared_crouch_m=.05,
            maximum_sole_translation_m=.02,maximum_final_wrist_position_error_m=.003,
            maximum_final_wrist_angle_error_rad=.03,minimum_sample_tool_contact_fraction=.9,
            maximum_final_face_position_error_m=.001,maximum_final_face_angle_error_rad=.03),
        planned_crouch_m=recipe['crouch_on_lower_m'],plant_history_restored=False,
        controller_isolated=False,native_object_state_input=False,initialization_only=True,
        source_qualification_transferred=False,preceding_continuity_credited=False,
        release_executed=False,complete_demo_qualified=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n');(out/'camera_frames').mkdir()
    camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    feet={s:d.site(s+'_sole').xpos.copy() for s in ['left','right']}
    samples=[];commands=[];sensors=[];frames=[];loads=[];step=0
    maximum_load=maximum_drift=maximum_sole=0.;finger_time=sample_time=0.
    failure=violation=None;next_camera=.5;next_progress=0.;started=time.monotonic();command=initial_torque.copy()
    stop={'signal':None};handlers={n:signal.signal(n,lambda n,f:stop.update(signal=n)) for n in [signal.SIGINT,signal.SIGTERM]}
    try:
        while d.time<actor.duration-.0005:
            if stop['signal'] is not None:raise RuntimeError('Interrupted; partial trace retained, signal '+str(stop['signal']))
            control=step%80==0
            if control:
                images=None
                packet=dict(time_s=float(d.time),depth=None,
                    joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                if d.time>=next_camera-1e-8:
                    packet['depth']=camera.read(d);images=sample_camera.read(d);name=f'{len(frames):05d}.npz'
                    np.savez_compressed(out/'camera_frames'/name,head_depth=packet['depth'],sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
                    frames.append(dict(time_s=float(d.time),file=name,sha256=sha(out/'camera_frames'/name)));next_camera+=.5
                sensors.append({k:value for k,value in packet.items() if k!='depth'});command=actor.torque(packet)
                if a.require_back_observation and images is not None:actor.observe_back(float(d.time),images)
            actuation.write_robot(d,command);actuation.idle_devices(d);commands.append(d.ctrl.copy());mujoco.mj_step(m,d)
            violation=guard.first_violation(d,float(d.time-m.opt.timestep))
            if violation:raise RuntimeError('Original native contact boundary failed: '+str(violation))
            problem=monitor.update(d,float(d.time-m.opt.timestep),0.)
            if problem:raise RuntimeError(problem)
            if np.any(monitor.paint_geoms[d.contact.geom]):raise RuntimeError('Protected sample coating touched another object')
            maximum_load=max(maximum_load,max(monitor.loads.values()))
            if all(load>(.2 if 'thumb' in m.body(body).name else .1) for body,load in monitor.loads.items()):finger_time+=m.opt.timestep
            if min(monitor.jaw_loads.values())>.001:sample_time+=m.opt.timestep
            wrist=d.body('right_wrist_yaw_link');now=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
            maximum_drift=max(maximum_drift,float(np.linalg.norm(now-relative)))
            maximum_sole=max(maximum_sole,max(float(np.linalg.norm(d.site(s+'_sole').xpos-pos)) for s,pos in feet.items()))
            if maximum_drift>.003 or maximum_load>4.:raise RuntimeError('Original retained tool drift/load limit exceeded')
            if np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))>.001:raise RuntimeError('Official joint range exceeded')
            if np.any(abs(d.qvel[va])>speeds+1e-8) or np.any(abs(command)>efforts+1e-8):raise RuntimeError('Official motor speed/effort limit exceeded')
            # The declared path crouches intentionally. Keep the same 5 cm
            # posture tolerance around that target, rather than its start height.
            target_height=actor.planning.qpos[2]
            if d.body('pelvis').xmat[8]<np.cos(.2) or abs(d.qpos[2]-target_height)>.05 or maximum_sole>.02:
                raise RuntimeError('Planned support/balance boundary failed')
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number) or not np.isfinite(d.qpos).all():
                raise RuntimeError('External force or numerical failure')
            if control:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);loads.append([d.time,maximum_drift,*monitor.loads.values(),*monitor.jaw_loads.values()])
            if d.time>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(d.time),maximum_tool_drift_m=maximum_drift,maximum_finger_load_n=maximum_load,
                    bilateral_sample_contact_s=sample_time,controller_tracking=actor.tracking[-1] if actor.tracking else None)),flush=True)
                next_progress+=.5
            step+=1
    except (ValueError,RuntimeError) as error:failure=str(error)
    finally:
        actor.close();camera.close();sample_camera.close()
        for number,handler in handlers.items():signal.signal(number,handler)
    np.savez_compressed(out/'trace.npz',samples=np.asarray(samples),motor_controls=np.asarray(commands),
        initial_qpos=q,initial_qvel=v,final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy(),loads=np.asarray(loads))
    np.savez_compressed(out/'sensors.npz',**{k:np.array([packet[k] for packet in sensors]) for k in sensors[0]})
    np.savez_compressed(out/'controller_history.npz',tracking=np.asarray(actor.tracking),grip=np.asarray(actor.grip_feedback.history),
        path_clock=np.asarray(actor.clock_records if a.require_back_observation else []))
    (out/'camera_frames/index.json').write_text(json.dumps(frames,indent=2)+'\n')
    (out/'map_events.json').write_text(json.dumps(actor.map_events,indent=2)+'\n')
    (out/'back_observation_events.json').write_text(json.dumps(actor.back_events if a.require_back_observation else [],indent=2)+'\n')
    end_error=actor.tracking[-1][1:] if actor.tracking else [float('inf'),float('inf')]
    audit=NativeMountAudit(m);copper=audit._local_vertices(m.geom('optical_copper_witness').id)
    face_local=copper.mean(0);face_local[2]=copper[:,2].min()
    evaluation=mujoco.MjData(m);evaluation.qpos[:]=d.qpos;mujoco.mj_fwdPosition(m,evaluation)
    coupon=evaluation.body('optical_witness_white');rotation=coupon.xmat.reshape(3,3)
    face=coupon.xpos+rotation@face_local
    face_error=float(np.linalg.norm(face-np.asarray(recipe['target_copper_paint_side_face_center_m'])))
    angle_error=float(np.arccos(np.clip(rotation[:,2]@np.asarray(recipe['support_normal_work']),-1.,1.)))
    checks=dict(completed=failure is None and abs(d.time-actor.duration)<.0011,
        original_contact_boundary=violation is None,three_finger_retention=finger_time/max(d.time,1e-12)>=.9,
        bilateral_sample_retention=sample_time/max(d.time,1e-12)>=.9,
        final_bilateral_contact=min(monitor.jaw_loads.values())>.001,
        final_sample_face=face_error<=.001 and angle_error<=.03,
        final_wrist_tracking=end_error[0]<=.003 and end_error[1]<=.03,
        no_coating_or_foreign_contact=not monitor.paint and not monitor.foreign)
    if a.require_back_observation:checks['back_observation_before_lowering']=actor.back_observation is not None
    report=dict(scope=__doc__,passed_runtime_diagnostic=all(checks.values()),checks=checks,failure=failure,violation=violation,
        simulated_seconds=float(d.time),maximum_tool_drift_m=maximum_drift,maximum_finger_load_n=maximum_load,
        controller_duration_s=actor.duration,back_observation_events_sha256=sha(out/'back_observation_events.json'),
        controller_history_sha256=sha(out/'controller_history.npz'),
        maximum_sole_translation_m=maximum_sole,three_finger_retention_s=finger_time,bilateral_sample_contact_s=sample_time,
        final_wrist_tracking_error=end_error,wall_seconds=time.monotonic()-started,
        final_native_face_position_m=face.tolist(),final_native_face_position_error_m=face_error,
        final_native_face_angle_error_rad=angle_error,native_face_metrics_sent_to_controller=False,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),sensors_sha256=sha(out/'sensors.npz'),
        source_qualification_transferred=False,preceding_continuity_credited=False,release_executed=False,
        independent_replay_required=True,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed_runtime_diagnostic']:raise SystemExit(1)


if __name__=='__main__':main()
