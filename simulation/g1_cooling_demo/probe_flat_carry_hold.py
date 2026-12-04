"""Compare initialized, sensor-driven carrying under declared contact numerics.

Reconstruct the frozen GR00T controller from its own recorded handoff and sensor
history, checking motor commands before the experiment. Restore physics once at
the requested time, then use live encoders/IMU and the original route. This is a
diagnostic suffix, not a fresh pickup or an exact native-history continuation.
"""
import argparse
import json
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from build_tool_station import absolve_assets
from evaluate_tool_actuation_recording import rows, sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--start',type=float,default=140.)
    p.add_argument('--seconds',type=float,default=10.)
    p.add_argument('--variant',choices=['source','elliptic_100','noslip_1','noslip_3'],required=True)
    p.add_argument('--noslip-tolerance',type=float,
                   help='Explicit NoSlip convergence check for the small tool wrench; default solver tolerance is otherwise retained')
    p.add_argument('--separate-hand-damping',type=float,choices=[1.,1.5,2.],
                   help='After reconstructing history, test the existing independent hand regulator with a continuous motor handoff')
    p.add_argument('--retained-hold-feedback',action='store_true',
                   help='Keep the initial own-motor load estimate and tangential fingertip references throughout carrying')
    p.add_argument('--gravity-aligned-tilt',type=float,
                   help='Screen and execute a sensor-only arm path towards a heel-down carrying orientation')
    p.add_argument('--arm-transition-seconds',type=float,default=12.)
    p.add_argument('--integrated-gravity-alignment',action='store_true',
                   help='Exercise the reusable carrying controller instead of the inline diagnostic arm reference')
    p.add_argument('--lateral-position-gain',type=float,
                   help='Use bounded independent lateral feedback on the long corridor waypoint only')
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve()
    if a.retained_hold_feedback and a.separate_hand_damping is None:
        p.error('Retained holding feedback requires the separate hand regulator')
    if a.integrated_gravity_alignment and a.gravity_aligned_tilt is None:
        p.error('Integrated carrying alignment requires an explicit tilt')
    if a.lateral_position_gain is not None and not .4<=a.lateral_position_gain<=1.2:
        p.error('Lateral gain must remain within 0.4–1.2 per second')
    if a.gravity_aligned_tilt is not None and (not 0.<a.gravity_aligned_tilt<=90. or
            not 8.<=a.arm_transition_seconds<=20. or a.seconds<=a.arm_transition_seconds):
        p.error('Gravity alignment requires a tilt up to 90 degrees and 8–20 seconds of transition followed by holding')
    if a.noslip_tolerance is not None and (not a.variant.startswith('noslip_') or
            not np.isfinite(a.noslip_tolerance) or not 0.<=a.noslip_tolerance<=1e-6):
        p.error('NoSlip tolerance requires a NoSlip variant and a finite value from zero to 1e-6')
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'result.json').read_text())
    assert sha(source/'contract.json')==r['contract_sha256']
    for name,key in [('world.xml','model_sha256'),('controller_model/world.xml',None)]:
        if key:assert sha(source/name)==c[key]
    for name,key in [('trace.npz','trace_sha256'),('sensors.npz','sensors_sha256'),('events.json','events_sha256')]:
        assert sha(source/name)==r[key]
    isolation=json.loads((source/'actor_isolation.json').read_text())
    assert sha(source/'actor_isolation.json')==c['actor_isolation_sha256']
    for name,digest in isolation['source_modules'].items():assert sha(source/'actor_bundle/code'/name)==digest
    # Import the actual frozen controller, not the current development version.
    sys.path.insert(0,str(source/'actor_bundle/code'))
    from groot_payload_controller import GrootPayloadController, HoldingHandController
    from observations import robot_joints
    from tool_contact_guard import ToolContactGuard
    events=json.loads((source/'events.json').read_text())
    handoff=next(e for e in events if e.get('kind')=='sensor_based_groot_loaded_handoff')
    begin=handoff['time_s'];request=handoff['request']
    with zipfile.ZipFile(source/'sensors.npz') as z:
        times=rows(z,'time_s');first=int(np.argmin(abs(times-begin)));last=int(np.argmin(abs(times-a.start)))
        assert last>first and abs(times[last]-a.start)<.00051
        sensors={name:rows(z,name,first,last+1) for name in
                 ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        st=times[first:last+1]
    with zipfile.ZipFile(source/'trace.npz') as z:
        times=rows(z,'time');i0=int(np.argmin(abs(times-begin)));i1=int(np.argmin(abs(times-st[-1])))
        stride=round(.001/c['physics_period_s'])
        commands=rows(z,'ctrl',i0,i1+1)[::stride]
        pair={name:rows(z,name,i1-1,i1+1) for name in ['qpos','qvel','qacc_warmstart']}
        initial={name:value[1] for name,value in pair.items()}
    assert len(commands)==len(st) and abs(times[i1]-st[-1])<1e-8
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    xml=ET.parse(source/'world.xml');absolve_assets(xml.getroot(),source/'world.xml')
    option=xml.find('option');before=dict(option.attrib)
    if a.variant=='elliptic_100':option.set('impratio','100')
    elif a.variant.startswith('noslip_'):option.set('noslip_iterations',a.variant.split('_')[1])
    if a.noslip_tolerance is not None:option.set('noslip_tolerance',str(a.noslip_tolerance))
    xml.write(out/'world.xml',encoding='unicode')
    cm=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
    motor_ids=np.array(c['laboratory_actuation']['robot_motor_ids'])
    def recorded_packet(k):
        return dict(time_s=float(st[k]-begin),depth=None,**{n:v[k] for n,v in sensors.items()})
    actor_class=GrootPayloadController;alignment_kwargs={};added_sources={}
    if a.integrated_gravity_alignment:
        from groot_alignment_controller import AlignedGrootPayloadController
        actor_class=AlignedGrootPayloadController
        alignment_prior=json.loads((source/'policy_source/tool_prior.json').read_text())
        alignment_prior['tool_shape_path']=str(source/'object_shape_source/tool_shape.glb')
        alignment_kwargs=dict(alignment_prior=alignment_prior,
            alignment_request=dict(tilt_degrees=a.gravity_aligned_tilt,
                motion_seconds=a.arm_transition_seconds,start_after_s=float(st[-1]-begin)))
        for name in ['groot_alignment_controller.py','gravity_aligned_carry.py']:
            path=Path(__file__).with_name(name);(out/name).write_bytes(path.read_bytes());added_sources[name]=sha(out/name)
    actor=actor_class(cm,source/'actor_bundle/model/policy',recorded_packet(0),commands[0,motor_ids],
        backward_speed=request['backward_speed_m_s'],duration=request['duration_s'],
        handoff_seconds=request['handoff_seconds'],heading_gain=request['heading_gain'],
        navigation_request=request['navigation_request'],initial_map_xy=handoff['estimated_origin_xy_m'],
        heading_integral_gain=request.get('heading_integral_gain',0.),
        contact_point_odometry=request.get('contact_point_odometry',False),
        settle_position_feedback=request.get('settle_position_feedback',False),
        stationary_support=request.get('stationary_support',False),
        stationary_heading_target=request.get('stationary_heading_target',False),**alignment_kwargs)
    prefix_error=0.
    for k in range(len(st)-1):
        u=actor.torque(recorded_packet(k))
        prefix_error=max(prefix_error,float(np.max(abs(u-commands[k,motor_ids]))))
        if k%5000==0:print('controller_prefix',k,'error',prefix_error,flush=True)
    if prefix_error>1e-7:raise RuntimeError('Frozen controller reconstruction differs: '+str(prefix_error))
    if a.lateral_position_gain is not None:
        import carry_lateral_feedback
        nav=actor.navigation
        if nav is None or len(nav.goals)<3:raise ValueError('Missing long corridor waypoint')
        nav.goals[2]['lateral_position_gain_per_s']=a.lateral_position_gain
        preceding_advance=nav.advance
        def advance(now,estimated_xy,heading,velocity):
            command=preceding_advance(now,estimated_xy,heading,velocity)
            goal=nav.goals[min(nav.index,len(nav.goals)-1)]
            return carry_lateral_feedback.corrected_command(command,goal,estimated_xy,heading,nav.phase)
        nav.advance=advance
        path=Path(carry_lateral_feedback.__file__);(out/path.name).write_bytes(path.read_bytes())
        added_sources[path.name]=sha(out/path.name)
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    mujoco.mju_threadpool(d,int(c['physics_worker_threads']))
    d.qpos[:]=initial['qpos'];d.qvel[:]=initial['qvel'];d.time=float(st[-1])
    d.ctrl[:]=commands[-1];mujoco.mj_forward(m,d);d.qacc_warmstart[:]=initial['qacc_warmstart']
    names=[cm.joint(j).name for j in robot_joints(cm)]
    def packet(data=d):
        return dict(time_s=float(data.time-begin),depth=None,
            joint_position=np.array([data.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([data.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=data.sensor('imu_orientation').data.copy(),
            imu_gyro=data.sensor('imu_angular_velocity').data.copy())
    # mj_step records sensors before integration. Reconstruct that previous
    # native state to verify the first sensor packet, without changing q/v.
    sensor_state=mujoco.MjData(m)
    sensor_state.qpos[:]=pair['qpos'][0];sensor_state.qvel[:]=pair['qvel'][0]
    mujoco.mj_forward(m,sensor_state);actual=packet(sensor_state)
    initial_sensor_error=max(float(np.max(abs(actual[n]-v[-1]))) for n,v in sensors.items())
    assert initial_sensor_error<1e-8
    guard=ToolContactGuard(m,c,json.loads((source/'laboratory_import.json').read_text()))
    root=m.body('tweezer').id;wrist=m.body('right_wrist_yaw_link').id
    def relative():
        R=d.xmat[wrist].reshape(3,3)
        return R.T@(d.xpos[root]-d.xpos[wrist]),R.T@d.xmat[root].reshape(3,3)
    origin,rotation0=relative();origin=origin.copy();rotation0=rotation0.copy()
    fingers={m.body(n).id:next(f for f in ['thumb','index','middle'] if f in n)
             for n in c['allowed_tool_contact_bodies']}
    report=dict(scope=__doc__,variant=a.variant,source_result_sha256=sha(source/'result.json'),
        source_contract_sha256=sha(source/'contract.json'),source_trace_sha256=r['trace_sha256'],
        source_controller_modules=isolation['source_modules'],source_sha256=sha(out/Path(__file__).name),
        source_options=before,selected_options=dict(option.attrib),model_sha256=sha(out/'world.xml'),
        controller_prefix_packets=len(st)-1,controller_prefix_max_command_error_nm=prefix_error,
        initial_sensor_error=initial_sensor_error,initial_state_time_s=float(d.time),requested_seconds=a.seconds,
        first_sensor_packet='Recorded pre-integration sensors, checked against the preceding native state; subsequent sensors are live',
        exact_native_continuation=False,sleeping_history_restored=False,qualified_carry=False,
        controller_receives_object_state=False,controller_isolation_enforced=False,
        separate_hand_damping=a.separate_hand_damping,
        retained_hold_feedback=a.retained_hold_feedback,
        gravity_aligned_tilt_degrees=a.gravity_aligned_tilt,
        integrated_alignment_controller=a.integrated_gravity_alignment,
        lateral_position_gain_per_s=a.lateral_position_gain,
        added_controller_sources=added_sources,
        independent_diagnostic_only=True,physical_acceptance=c['physical_acceptance'])
    (out/'contract.json').write_text(json.dumps(report,indent=2)+'\n')
    start=time.monotonic();failure=None;samples=[];controls=[];states=[];peak_drift=0.;external=False
    feedback=None;right_slots=None;feedback_data=None
    arm_path=None;arm_slots=None;arm_reference=None
    try:
        with (out/'monitor.jsonl').open('w') as monitor:
            for k in range(round(a.seconds/.001)):
                if arm_path is not None:
                    fraction=float(np.clip(k*.001/a.arm_transition_seconds,0.,1.))
                    fraction=fraction*fraction*(3.-2.*fraction)
                    point=fraction*(len(arm_path)-1);lo=min(int(point),len(arm_path)-2)
                    goal=arm_path[lo]+(point-lo)*(arm_path[lo+1]-arm_path[lo])
                    actor.actor.posture_target[arm_slots]=arm_reference+goal-arm_path[0]
                u=actor.torque(recorded_packet(-1) if k==0 else packet())
                if k==0 and a.gravity_aligned_tilt is not None and not a.integrated_gravity_alignment:
                    from scipy.spatial.transform import Rotation
                    import trimesh
                    from held_arm_planning import screen_paths
                    from ftir_hand import ArmIK
                    own=mujoco.MjData(cm);own.qpos[:]=actor.actor.d.qpos;own.qvel[:]=actor.actor.d.qvel
                    if actor.navigation is not None:
                        own.qpos[:3]=actor.navigation.odometry.d.qpos[:3]
                        own.qvel[:3]=actor.navigation.odometry.d.qvel[:3]
                    mujoco.mj_forward(cm,own)
                    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
                    own_wrist=own.site('right_wrist_reference');R=own_wrist.xmat.reshape(3,3).copy()
                    axis=(R@np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3])[:,0]
                    align,_=Rotation.align_vectors(np.array([[0.,0.,-1.]]),axis[None])
                    turn=align.as_rotvec();angle=np.linalg.norm(turn)
                    if angle<1e-8:raise RuntimeError('Tool prior is already gravity aligned')
                    turn*=min(1.,np.radians(a.gravity_aligned_tilt)/angle)
                    final_R=Rotation.from_rotvec(turn).as_matrix()@R
                    target=np.r_[own_wrist.xpos.copy(),Rotation.from_matrix(final_R).as_quat(scalar_first=True)]
                    mesh=trimesh.load(source/'object_shape_source/tool_shape.glb',force='scene',process=False).to_geometry()
                    paths,checks=screen_paths(cm,own,prior,mesh,target,heights=(0.,),joint_space=True)
                    planning=dict(checks=checks,requested_tilt_degrees=a.gravity_aligned_tilt,
                        transition_seconds=a.arm_transition_seconds,object_state_input=False,
                        target_wrist_pose=target.tolist(),proposed_tool_axis_z=float((Rotation.from_rotvec(turn).as_matrix()@axis)[2]),
                        controller_only_prediction=True,physical_execution_qualified=False)
                    if paths:
                        ik=ArmIK(cm);path=next(iter(paths.values()))[:,ik.qa]
                        margin=float(np.min(np.minimum(path[-1]-cm.jnt_range[ik.joints,0],cm.jnt_range[ik.joints,1]-path[-1])))
                        planning['endpoint_source_joint_margin_rad']=margin
                        motors=cm.actuator_trnid[actor.actor.posture_motors,0]
                        arm_slots=np.array([int(np.flatnonzero(motors==j)[0]) for j in ik.joints])
                        arm_reference=actor.actor.posture_target[arm_slots].copy()
                        command_path=arm_reference+path-path[0]
                        planning['motor_targets_within_source_limits']=bool(np.all(command_path>=cm.jnt_range[ik.joints,0]) and np.all(command_path<=cm.jnt_range[ik.joints,1]))
                        np.save(out/'public_arm_path.npy',path)
                        planning['path_sha256']=sha(out/'public_arm_path.npy')
                        if margin>=.08 and planning['motor_targets_within_source_limits']:arm_path=path
                    (out/'arm_planning.json').write_text(json.dumps(planning,indent=2)+'\n')
                    report['arm_planning_sha256']=sha(out/'arm_planning.json')
                    if arm_path is None:raise RuntimeError('No clear gravity-aligned arm route with the original endpoint margin')
                if k==0 and a.separate_hand_damping is not None:
                    actor.hand_control=HoldingHandController(cm,actor.actor.d,u,a.separate_hand_damping)
                    hand_error=float(np.max(abs(actor.hand_control.torque()-u[actor.hand_control.motors])))
                    report['separate_hand_handoff_error_nm']=hand_error
                    if hand_error>1e-8:raise RuntimeError('Independent hand handoff is discontinuous')
                    if a.retained_hold_feedback:
                        import retained_grip_feedback as feedback_module
                        prior=json.loads((source/'policy_source/tool_prior.json').read_text())
                        right=np.array([i for i,j in enumerate(cm.actuator_trnid[:,0])
                                        if cm.joint(int(j)).name.startswith('right_hand_')])
                        right_slots=np.array([int(np.flatnonzero(actor.hand_control.motors==i)[0]) for i in right])
                        feedback=feedback_module.RetainedGripFeedback(cm,prior,
                            actor.hand_control.target[right_slots],u)
                        feedback_data=mujoco.MjData(cm)
                        path=Path(feedback_module.__file__)
                        (out/path.name).write_bytes(path.read_bytes())
                        report['retained_feedback_source_sha256']=sha(out/path.name)
                        report['retained_feedback_scope']='Own estimated dynamics and motor commands; constant initial holding load, no squeeze/release schedule'
                if feedback is not None:
                    if feedback.initial_force is not None:
                        feedback.closed_force_target=feedback.initial_force.copy()
                    # Navigation returns after a kinematics-only root update;
                    # its dynamics/Jacobian buffers are not a refreshed whole-
                    # robot state. Combine encoders with odometry and forward
                    # the public model before using hand loads and Jacobians.
                    own=feedback_data;own.qpos[:]=actor.actor.d.qpos;own.qvel[:]=actor.actor.d.qvel
                    if actor.navigation is not None:
                        own.qpos[:3]=actor.navigation.odometry.d.qpos[:3]
                        own.qvel[:3]=actor.navigation.odometry.d.qvel[:3]
                    mujoco.mj_forward(cm,own)
                    actor.hand_control.target[right_slots]=feedback.update(own,k*.001)
                    feedback.previous_torque=u[feedback.right].copy()
                d.ctrl[:]=0.;d.ctrl[motor_ids]=u
                controls.append(d.ctrl.copy())
                for _ in range(stride):
                    before_time=float(d.time);mujoco.mj_step(m,d)
                    violation=guard.first_violation(d,before_time)
                    external|=bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied))
                    if violation:raise RuntimeError('External contact boundary exceeded: '+json.dumps(violation))
                    if np.any(d.warning.number):raise RuntimeError('Native warning')
                if k%10==0:
                    mujoco.mj_kinematics(m,d);position,rotation=relative()
                    force=dict.fromkeys(['thumb','index','middle'],0.);wrench=np.zeros(6)
                    for ci,contact in enumerate(d.contact):
                        bs=set(map(int,m.geom_bodyid[contact.geom]));other=bs&fingers.keys()
                        if not (other and bs&guard.tool):continue
                        mujoco.mj_contactForce(m,d,ci,wrench);force[fingers[next(iter(other))]]+=float(wrench[0])
                    drift=float(np.linalg.norm(position-origin));peak_drift=max(peak_drift,drift)
                    row=dict(time_s=float(d.time),tool_drift_m=drift,tool_in_wrist_m=position.tolist(),
                        tool_rotation_rad=float(np.arccos(np.clip((np.trace(rotation0.T@rotation)-1)/2,-1,1))),
                        tool_longitudinal_axis_world=d.xmat[root].reshape(3,3)[:,0].tolist(),
                        finger_normal_force_n=force,pelvis_height_m=float(d.qpos[2]))
                    if actor.navigation is not None:
                        row.update(controller_estimated_xy_m=actor.navigation.position.tolist(),
                            private_actual_xy_m=d.qpos[:2].tolist(),navigation_phase=actor.navigation.phase,
                            waypoint_index=int(actor.navigation.index))
                    samples.append(row);states.append(np.r_[d.time,d.qpos,d.qvel])
                    if k%1000==0:
                        monitor.write(json.dumps(row)+'\n');monitor.flush()
                        print(a.variant,'elapsed_s',round(k*.001,3),'drift_mm',round(1000*drift,6),flush=True)
    except Exception as error:
        import traceback
        failure=str(error)
        report['failure_traceback']=traceback.format_exc()
    report.update(end_time_s=float(d.time),wall_seconds=time.monotonic()-start,failure=failure,
        maximum_tool_drift_m=peak_drift,final_sample=samples[-1] if samples else None,
        warnings=d.warning.number.tolist(),external_force_observed=external,
        completed_requested_interval=bool(failure is None and abs(d.time-st[-1]-a.seconds)<1e-7))
    if a.integrated_gravity_alignment:report['integrated_alignment_event']=actor.alignment_event
    (out/'samples.json').write_text(json.dumps(samples,indent=2)+'\n')
    if feedback is not None:
        np.save(out/'own_grip_feedback.npy',np.asarray(feedback.history))
        report['own_grip_feedback_sha256']=sha(out/'own_grip_feedback.npy')
    np.savez_compressed(out/'trace.npz',samples=np.array(states),motor_controls=np.array(controls),
                        initial_qpos=initial['qpos'],initial_qvel=initial['qvel'])
    report['trace_sha256']=sha(out/'trace.npz')
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['variant','failure','completed_requested_interval','maximum_tool_drift_m','final_sample']}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
