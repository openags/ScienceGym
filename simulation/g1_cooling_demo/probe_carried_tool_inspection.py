"""Try an active inspection motion from a declared recorded state.

This initialized diagnostic keeps all recorded object/robot positions and
velocities. Only the public robot, own sensors and source CAD enter planning
and control. It neither continues the source physics history nor transfers
its qualification. Native contact/retention limits are kept unchanged.
"""
import argparse
import json
from pathlib import Path
import signal
import time
import zipfile

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from held_arm_approach import HeldArmApproach
from held_arm_planning import screen_paths
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from tool_cameras import HeadDepthCamera
from sample_contact_checks import CachedToolContactGuard as ToolContactGuard


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['source','observation','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--shift',nargs=3,type=float,required=True)
    parser.add_argument('--roll-degrees',type=float,default=0.)
    parser.add_argument('--motion-seconds',type=float,default=12.)
    parser.add_argument('--sample-request',type=Path,help='Continue live observation, stance and sample cycle in this same initialized plant')
    parser.add_argument('--tip-response-time',type=float)
    args=parser.parse_args();source=args.source.resolve();out=args.output.resolve()
    shift=np.asarray(args.shift)
    if np.linalg.norm(shift)>.12 or abs(args.roll_degrees)>30.:
        parser.error('Inspection correction exceeds its 12 cm / 30 degree search envelope')
    if not 6.<=args.motion_seconds<=20.:parser.error('Motion must lie in [6, 20] seconds')
    c=json.loads((source/'contract.json').read_text())
    r=json.loads((source/'result.json').read_text())
    observed=json.loads((args.observation/'review.json').read_text())
    assert r['trace_sha256']==observed['source_trace_sha256']==sha(source/'trace.npz')
    assert c['model_sha256']==observed['source_world_sha256']==sha(source/'world.xml')
    assert observed['inputs_sha256']==sha(args.observation/'inputs.npz')
    robot=source/'controller_model/world.xml'
    assert observed['public_robot_sha256']==sha(robot)
    with np.load(args.observation/'inputs.npz') as z:inputs={name:z[name] for name in z.files}
    with zipfile.ZipFile(source/'trace.npz') as archive:
        times=rows(archive,'time');index=int(np.argmin(abs(times-observed['selected_record_time_s'])))
        assert abs(times[index]-observed['selected_record_time_s'])<1e-8
        q=rows(archive,'qpos',index,index+1)[0];v=rows(archive,'qvel',index,index+1)[0]
        u=rows(archive,'ctrl',index,index+1)[0]
    out.mkdir(parents=True,exist_ok=False)
    contact_revision=None
    if args.tip_response_time is not None:
        if args.sample_request is None:parser.error('Terminal contact response requires a declared sample cycle')
        from probe_tip_contact_response import contact_variant
        pairs=contact_variant(source/'world.xml',out/'world.xml',args.tip_response_time)
        contact_revision=dict(kind='terminal_copper_response',time_constant_s=args.tip_response_time,
            pairs=pairs,source_world_sha256=sha(source/'world.xml'),physical_bounds_changed=False,
            hardware_calibration_claimed=False,source_qualification_transferred=False)
    else:(out/'world.xml').write_bytes((source/'world.xml').read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    cm=mujoco.MjModel.from_xml_path(str(robot))
    names=[cm.joint(j).name for j in robot_joints(cm)]
    def packet():
        return dict(time_s=float(d.time),depth=None,
            joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),
            imu_gyro=d.sensor('imu_angular_velocity').data.copy())
    first=packet()
    assert all(np.array_equal(first[k],inputs[k]) for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro'])
    own,localization=localize_station(cm,first,inputs['map_head_depth'],inputs['estimated_xy_m'])
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    sample_request=None
    if args.sample_request:
        sample_request=json.loads(args.sample_request.read_text())
        planar=sample_request['sample_approach']['retained_cycle']['planar_flexure_prior']
        assert planar['source_shape_sha256']==sha(shape)
        assert {k:v for k,v in sample_request.items() if k!='sample_approach'}==prior['carrying_station_stand']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    wrist=own.site('right_wrist_reference');rotation=wrist.xmat.reshape(3,3).copy()
    relative=np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])
    axis=rotation@relative[:3,0]
    target_rotation=Rotation.from_rotvec(np.deg2rad(args.roll_degrees)*axis).as_matrix()@rotation
    target=np.r_[wrist.xpos+shift,Rotation.from_matrix(target_rotation).as_quat(scalar_first=True)]
    initial_own_q=own.qpos.copy();initial_own_v=own.qvel.copy()
    paths,planning=screen_paths(cm,own,prior,tool,target,heights=(0.,),joint_space=True)
    (out/'planning.json').write_text(json.dumps(planning,indent=2)+'\n')
    if not paths:
        (out/'review.json').write_text(json.dumps(dict(scope=__doc__,passed_runtime_diagnostic=False,
            failure='No source-clear active inspection path',physical_execution=False,
            preceding_continuity_credited=False,complete_demo_qualified=False),indent=2)+'\n')
        raise SystemExit(1)
    path=paths['0.000'];joints=cm.actuator_trnid[:,0];qa=cm.jnt_qposadr[joints]
    arm=[i for i,j in enumerate(joints) if cm.joint(j).name.startswith('right_') and '_hand_' not in cm.joint(j).name]
    margin=float(np.min(np.minimum(path[-1,qa[arm]]-cm.jnt_range[joints[arm],0],
        cm.jnt_range[joints[arm],1]-path[-1,qa[arm]])))
    if margin<.08:raise RuntimeError('Inspection endpoint is too close to an original arm joint limit')
    np.savez_compressed(out/'paths.npz',path=path)
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    assert all(u[i]==0. for i in actuation.device_ids.values())
    # The same declared payload mass/COM used by the production station actor.
    mass=prior['known_tool_mass_kg'];com=np.asarray(prior['known_tool_com_in_wrist_m'])
    files=[Path(__file__).name,'held_arm_approach.py','held_arm_planning.py','laboratory_actuation.py',
        'carry_station_localization.py','evaluate_tool_actuation_recording.py','tool_contact_guard.py','sample_contact_checks.py','sample_cycle_monitor.py']
    if sample_request:
        files+=['active_inspection_sample_suffix.py','observed_distal_surfaces.py','distal_tweezer_observation.py',
            'retained_rim_observation.py','held_tool_observation.py','optical_coupon_observation.py',
            'pickup_groot_actor.py','held_stance_transition.py','held_stance_planning.py',
            'retained_sample_approach.py','observed_rim_planning.py','observed_rim_alignment.py',
            'observed_rim_return.py','retained_rim_controller.py','retained_grip_feedback.py',
            'load_gated_rim_return.py','grasp_gated_rim_return.py','sample_cycle_monitor.py']
        if sample_request['sample_approach']['retained_cycle'].get('load_settling') is not None:
            files.append('settled_grasp_gate.py')
        if sample_request['sample_approach']['retained_cycle'].get('load_balance') is not None:
            files.append('gravity_balanced_grip.py')
        if sample_request['sample_approach']['retained_cycle'].get('closure_centering') is not None:
            files.append('centered_grip_cycle.py')
        if sample_request['sample_approach']['retained_cycle'].get('wrench_balance'):
            files.extend(['centered_grip_cycle.py','wrench_balanced_grip.py','adaptive_cycle_completion.py','wrench_sample_actor.py','sample_completion_window.py'])
        if sample_request['sample_approach'].get('open_tool_before_observation') is not None:
            files.append('retained_tool_opening.py')
        (out/'sample_request.json').write_bytes(args.sample_request.read_bytes())
    if contact_revision is not None:files.append('probe_tip_contact_response.py')
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    contract=dict(scope=__doc__,source_run=str(source),source_trace_sha256=r['trace_sha256'],
        source_result_sha256=sha(source/'result.json'),source_observation_sha256=sha(args.observation/'review.json'),
        source_world_sha256=c['model_sha256'],world_sha256=sha(out/'world.xml'),public_robot_sha256=sha(robot),
        source_state_time_s=float(times[index]),initial_qpos=q.tolist(),initial_qvel=v.tolist(),
        contact_response_revision=contact_revision,
        all_initial_positions_and_velocities_retained=True,preceding_continuity_credited=False,
        source_qualification_transferred=False,controller_isolated=False,native_object_state_input=False,
        request=dict(shift_world_m=shift.tolist(),roll_about_nominal_tool_axis_degrees=args.roll_degrees,
            motion_seconds=args.motion_seconds),target_wrist=target.tolist(),
        minimum_endpoint_joint_margin_rad=margin,localization=localization,
        physical_acceptance=c['physical_acceptance'],tool_physical_geometry=c.get('tool_physical_geometry'),
        source_sha256={name:sha(out/name) for name in files},sample_request=sample_request,
        source_observation=str(args.observation.resolve()),initial_controller_qpos=initial_own_q.tolist(),
        initial_controller_qvel=initial_own_v.tolist(),initial_robot_torque=u[actuation.motor_ids].tolist(),
        physics_timestep_s=float(m.opt.timestep),complete_demo_qualified=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    actor=HeldArmApproach(cm,initial_own_q,initial_own_v,u[actuation.motor_ids],None,None,mass,com,
        motion_seconds=args.motion_seconds,authored_path=path,visual_map_feedback=True)
    if sample_request:
        from active_inspection_sample_suffix import ActiveInspectionSampleSuffix
        actor=ActiveInspectionSampleSuffix(cm,actor,prior,shape,sample_request)
    guard=ToolContactGuard(m,dict(c,retained_specimen_contract={'guard_only':True}) if sample_request else c,
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    camera=HeadDepthCamera(m);force=np.zeros(6);relevant=np.isin(m.geom_bodyid,list(guard.tool))
    wrist=d.body('right_wrist_yaw_link')
    initial_relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    motor_joints=m.actuator_trnid[actuation.motor_ids,0];physical_qa=m.jnt_qposadr[motor_joints]
    ranges=m.jnt_range[motor_joints];initial_height=float(d.qpos[2])
    samples=[];commands=[];sensors=[];frames=[];load_history=[]
    sample_camera=None;monitor=None;cycle_start=None;transitions=[];stages=[]
    if sample_request:
        from tool_cameras import ToolCameras
        from sample_contact_checks import CachedSampleCycleMonitor as SampleCycleMonitor
        sample_camera=ToolCameras(m,height=720,width=1280)
        monitor=SampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':61.})
    (out/'camera_frames').mkdir();next_camera=.5;next_progress=0.;stride=round(.001/m.opt.timestep)
    started=time.monotonic();failure=violation=None;peak_load=peak_drift=0.;step=0;until_control=0
    stop={'signal':None};handlers={}
    for number in [signal.SIGINT,signal.SIGTERM]:
        handlers[number]=signal.signal(number,lambda number,frame:stop.update(signal=number))
    observation_saved=False
    try:
        while d.time<actor.duration+.002:
            if stop['signal'] is not None:
                raise RuntimeError('Diagnostic interrupted by signal '+str(stop['signal'])+'; partial trace retained')
            control_tick=until_control==0
            if control_tick:
                obs=packet();images=None
                if d.time>=next_camera-1e-8:
                    obs['depth']=camera.read(d);name=f'{len(frames):05d}.npz'
                    saved=dict(head_depth=obs['depth'])
                    if sample_camera is not None and actor.sample_rgbd_requested:
                        images=sample_camera.read(d)
                        saved.update(sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
                    np.savez_compressed(out/'camera_frames'/name,**saved)
                    frames.append(dict(time_s=float(d.time),file=name,sha256=sha(out/'camera_frames'/name)))
                    next_camera+=.5
                # Preserve the attempted packet even when the controller rejects it.
                sensors.append({k:v for k,v in obs.items() if k!='depth'})
                command=actor.torque(obs,images) if sample_request else actor.torque(obs)
                if sample_request and actor.observation is not None and not observation_saved:
                    (out/'live_rim_observation.json').write_text(json.dumps(actor.observation,indent=2)+'\n')
                    np.savez_compressed(out/'live_rim_inputs.npz',**actor.observation_inputs)
                    np.savez_compressed(out/'live_rim_surface.npz',points=actor.observation_points,pixels=actor.observation_pixels)
                    observation_saved=True
                stages.append(dict(time_s=float(d.time),phase=actor.stage if sample_request else 'active_tool_inspection'))
                if sample_request and cycle_start is None and actor.cycle is not None:
                    cycle_start=float(d.time)
                    event=next(e for e in actor.events if e['kind']=='sensor_based_observed_rim_handoff')
                    hover=np.asarray(event['plan']['target_wrist']);w=d.site('right_wrist_reference')
                    pe=float(np.linalg.norm(w.xpos-hover[:3]))
                    re=float(np.linalg.norm(Rotation.from_matrix(w.xmat.reshape(3,3)@
                        Rotation.from_quat(hover[3:],scalar_first=True).as_matrix().T).as_rotvec()))
                    if pe>=.003 or re>=.03:raise RuntimeError('Actual sample hover exceeded original position/rotation bound')
                    dt=float(sample_request['sample_approach']['retained_cycle']['physics_timestep_s'])
                    assert dt in {.00005,.000025,.0000125,float(m.opt.timestep)} and dt<=m.opt.timestep
                    transitions.append(dict(time_s=cycle_start,native_step=step,previous_s=float(m.opt.timestep),
                        selected_s=dt,physical_state_reset=False,controller_relocalized=False))
                    m.opt.timestep=dt;stride=round(.001/dt)
                if monitor is not None and actor.cycle is not None:
                    monitor.final_window=actor.cycle.duration-1.
                if actor.finished:break
                until_control=stride
            actuation.write_robot(d,command);actuation.idle_devices(d);commands.append(d.ctrl.copy())
            mujoco.mj_step(m,d)
            violation=guard.first_violation(d,float(d.time-m.opt.timestep))
            if violation:raise RuntimeError('Native contact boundary failed: '+str(violation))
            loads={body:0. for body in guard.allowed}
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];bodies=set(map(int,m.geom_bodyid[contact.geom]))
                if len(bodies&guard.tool)!=1:continue
                mujoco.mj_contactForce(m,d,int(ci),force)
                for body in bodies&guard.allowed:loads[body]+=max(0.,float(force[0]))
                if not bodies&guard.allowed and force[0]>.05 and not(cycle_start is not None and guard.coupon in bodies):
                    raise RuntimeError('Unexpected tool support')
            if cycle_start is not None:
                error=monitor.update(d,float(d.time-m.opt.timestep),cycle_start)
                if error:raise RuntimeError(error)
            wrist=d.body('right_wrist_yaw_link')
            relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
            drift=float(np.linalg.norm(relative-initial_relative));peak_drift=max(peak_drift,drift)
            peak_load=max(peak_load,max(loads.values()))
            if peak_drift>.003 or peak_load>4.:raise RuntimeError('Original retained tool drift/load bound exceeded')
            if np.max(np.maximum(ranges[:,0]-d.qpos[physical_qa],d.qpos[physical_qa]-ranges[:,1]))>.001:
                raise RuntimeError('Official motor joint range exceeded')
            if d.body('pelvis').xmat[8]<np.cos(.2) or initial_height-d.qpos[2]>.05:
                raise RuntimeError('Standing balance boundary failed')
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number) or not np.isfinite(d.qpos).all():
                raise RuntimeError('External force or numerical failure')
            if control_tick:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);load_history.append([d.time,drift,*loads.values()])
            if d.time>=next_progress-1e-8:
                progress=dict(time_s=float(d.time),phase=actor.stage if sample_request else 'active_tool_inspection',
                    maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load)
                if sample_request and actor.cycle is not None:
                    progress['sample_motion_clock_s']=actor.cycle.motion_time(float(d.time)-cycle_start)
                    progress['lift_command_started_s']=getattr(actor.cycle,'lift_time',None)
                    gate=getattr(actor.cycle,'settled_gate',None)
                    if gate is not None:progress['closing_load_observation']=gate.last
                    progress['load_gate_is_not_sample_contact_proof']=True
                print(json.dumps(progress),flush=True);next_progress+=.5
            step+=1;until_control-=1
        if not actor.finished:raise RuntimeError('Inspection motion did not finish')
    except (ValueError,RuntimeError) as error:failure=str(error)
    finally:
        actor.close();camera.close()
        if sample_camera is not None:sample_camera.close()
        for number,handler in handlers.items():signal.signal(number,handler)
    np.savez_compressed(out/'trace.npz',initial_qpos=q,initial_qvel=v,samples=np.asarray(samples),
        motor_controls=np.asarray(commands),final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy(),
        loads=np.asarray(load_history))
    np.savez_compressed(out/'sensors.npz',**{k:np.array([p[k] for p in sensors]) for k in sensors[0]})
    (out/'camera_frames/index.json').write_text(json.dumps(frames,indent=2)+'\n')
    (out/'stage_clock.json').write_text(json.dumps(stages,indent=2)+'\n')
    (out/'physics_period_transitions.json').write_text(json.dumps(transitions,indent=2)+'\n')
    sample_report=None
    if sample_request:
        (out/'events.json').write_text(json.dumps(actor.events,indent=2)+'\n')
        sample_report=monitor.report(d)
        (out/'sample_cycle_review.json').write_text(json.dumps(sample_report,indent=2)+'\n')
        if actor.observation is not None:
            (out/'live_rim_observation.json').write_text(json.dumps(actor.observation,indent=2)+'\n')
            np.savez_compressed(out/'live_rim_inputs.npz',**actor.observation_inputs)
            np.savez_compressed(out/'live_rim_surface.npz',points=actor.observation_points,pixels=actor.observation_pixels)
        if failure is None and not sample_report['passed']:failure='Original sample-cycle acceptance failed'
    report=dict(scope=__doc__,passed_runtime_diagnostic=failure is None and actor.finished,failure=failure,
        violation=violation,simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,
        maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load,source_state_time_s=float(times[index]),
        final_controller_estimated_xy_m=actor.d.qpos[:2].tolist(),
        sample_cycle=sample_report,period_transitions=transitions,
        final_wrist_position_error_m=float(np.linalg.norm(d.site('right_wrist_reference').xpos-target[:3])),
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        source_qualification_transferred=False,preceding_continuity_credited=False,
        independent_replay_required=True,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
