"""Diagnose live work/hover handoffs from a fresh pickup's recorded final state.

This is an explicitly initialized suffix diagnostic. All source object and
robot positions/velocities are retained, but preceding continuity and source
qualification are not transferred. The controller sees only own sensors,
native depth and earlier RGB-D memory from that same source recording.
"""
import argparse
import json
from pathlib import Path
import time
import zipfile
from types import SimpleNamespace

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from observed_rim_planning import observed_memory
from observations import robot_joints
from retained_sample_approach import RetainedSampleApproach
from tool_cameras import HeadDepthCamera
from tool_contact_guard import ToolContactGuard


class ContinuousSampleSuffix:
    """Use the production actor's actual approach/cycle transition, without re-localizing."""
    def __init__(self,model,own,torque,prior,tool,memory,observation,request,shape):
        from pickup_groot_actor import ToolActor
        self.actor=ToolActor.__new__(ToolActor)
        a=self.actor;a.m=model;a.arm_prior=dict(prior,tool_shape_path=str(shape))
        a.mesh=tool;a.rim_memory=memory;a.rim_event=dict(observation=observation);a.rim_request=request
        a.stand=SimpleNamespace(d=own);a.sample_approach=None;a.sample_started=None;a.sample_events=[]
        a.sample_cycle=None;a.sample_cycle_started=None;a.sample_cycle_events=[];a.poses=[];a.groot_started=None
        self.initial_torque=torque.copy();self.finished=False;self.events=[];self.stage='work'
        self.sample_rgbd_requested=False

    def torque(self,packet,images=None):
        obs={k:packet[k] for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        obs.update(head_depth=packet['depth'],sample_head_rgb=None,sample_head_depth=None)
        if images is not None:obs.update(sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
        a=self.actor
        result=a.sample_update(obs,self.initial_torque,[]) if a.sample_cycle is None else a.cycle_update(obs,None,None)
        self.finished=result['complete'];self.events=result['events'];self.stage=result['phase']
        self.sample_rgbd_requested=result.get('sample_rgbd_requested',False)
        return result['torque']

    def close(self):
        if self.actor.sample_approach is not None:self.actor.sample_approach.close()
        if self.actor.sample_cycle is not None:self.actor.sample_cycle.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','current','memory','request','output']:p.add_argument(name,type=Path)
    p.add_argument('--retained-cycle',action='store_true',help='Execute the production work/hover/cycle handoff in this initialized suffix')
    p.add_argument('--sleep-idle-references',action='store_true')
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve()
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'result.json').read_text())
    assert r['failure'] is None and r['contract_sha256']==sha(source/'contract.json')
    assert c['model_sha256']==sha(source/'world.xml') and r['trace_sha256']==sha(source/'trace.npz')
    current=json.loads((a.current/'review.json').read_text());memory=json.loads((a.memory/'review.json').read_text())
    robot=source/'controller_model/world.xml'
    for folder,record in [(a.current,current),(a.memory,memory)]:
        assert record['source_trace_sha256']==r['trace_sha256'] and record['source_world_sha256']==c['model_sha256']
        assert record['inputs_sha256']==sha(folder/'inputs.npz') and record['public_robot_sha256']==sha(robot)
    assert current['selected_record_time_s']>=memory['selected_record_time_s']
    observed=observed_memory(memory)
    with np.load(a.current/'inputs.npz') as raw:initial_sensors={k:raw[k] for k in raw.files}
    out.mkdir(parents=True,exist_ok=False);(out/'world.xml').write_bytes((source/'world.xml').read_bytes())
    sleep_revision=None
    if a.sleep_idle_references:
        from idle_object_sleep import bind
        sleep_revision=bind(out/'world.xml',bodies=['pike_reference','pike_reference_cap'])
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    with zipfile.ZipFile(source/'trace.npz') as archive:
        times=rows(archive,'time');last=len(times)-1
        assert abs(current['selected_record_time_s']-times[last])<1e-8
        q=rows(archive,'qpos',last,last+1)[0];v=rows(archive,'qvel',last,last+1)[0]
        u0=rows(archive,'ctrl',last,last+1)[0]
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    cm=mujoco.MjModel.from_xml_path(str(robot));names=[cm.joint(j).name for j in robot_joints(cm)]
    actuation=None;motor_ids=np.arange(m.nu);initial_robot_torque=u0
    if c.get('laboratory_actuation'):
        from laboratory_actuation import LaboratoryActuation
        assert c['laboratory_actuation']['device_mode']=='idle_only'
        actuation=LaboratoryActuation(m,cm,vacuum_contact=True);motor_ids=actuation.motor_ids
        assert all(u0[i]==0. for i in actuation.device_ids.values())
        initial_robot_torque=u0[motor_ids].copy()
    else:assert m.nu==cm.nu==43
    def packet():
        return dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy(),depth=None)
    first=packet()
    assert all(np.array_equal(first[k],initial_sensors[k]) for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro'])
    own,localization=localize_station(cm,first,initial_sensors['map_head_depth'],initial_sensors['estimated_xy_m'])
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    request=json.loads(a.request.read_text())['sample_approach']
    files=[Path(__file__).name,'retained_sample_approach.py','observed_rim_planning.py','held_arm_planning.py',
        'held_arm_approach.py','joint_rrt.py','source_proximity.py','robot_source_meshes.py','ftir_hand.py',
        'balance.py','conic_balance.py','robot_separation.py','rolling_foot_odometry.py','odometry.py',
        'observations.py','carry_station_localization.py','map_localization.py','tool_cameras.py','sensor_rendering.py',
        'tool_contact_guard.py','evaluate_tool_actuation_recording.py']
    if a.retained_cycle:
        if request.get('retained_cycle') is None:p.error('A retained-cycle request is required')
        files+=['pickup_groot_actor.py','observed_rim_alignment.py','observed_rim_return.py',
            'retained_rim_controller.py','retained_grip_feedback.py','load_gated_rim_return.py',
            'sample_cycle_monitor.py','coupon_camera_observation.py','optical_coupon_observation.py']
        if request['retained_cycle'].get('load_gated_lift'):files.append('grasp_gated_rim_return.py')
    if a.sleep_idle_references:files.append('idle_object_sleep.py')
    if actuation is not None:files.append('laboratory_actuation.py')
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    contract=dict(scope=__doc__,source_run=str(source),source_result_sha256=sha(source/'result.json'),
        source_trace_sha256=r['trace_sha256'],source_world_sha256=c['model_sha256'],world_sha256=sha(out/'world.xml'),
        current_observation_sha256=sha(a.current/'review.json'),memory_observation_sha256=sha(a.memory/'review.json'),
        request_sha256=sha(a.request),request=request,localization=localization,public_model_sha256=sha(robot),
        initial_qpos=q.tolist(),initial_qvel=v.tolist(),physics_timestep_s=float(m.opt.timestep),
        source_state_time_s=float(times[last]),source_memory_time_s=memory['selected_record_time_s'],
        all_initial_positions_and_velocities_retained=True,source_qualification_transferred=False,
        preceding_continuity_credited=False,controller_isolated=False,native_object_state_input=False,
        source_sha256={n:sha(out/n) for n in files},physical_acceptance=c['physical_acceptance'],
        retained_cycle_enabled=a.retained_cycle,native_idle_reference_sleep_revision=sleep_revision,
        controller_relocalized_at_cycle_handoff=False,plant_reset_at_cycle_handoff=False,complete_demo_qualified=False)
    if actuation is not None:
        contract['laboratory_actuation']=dict(actuation.describe(),device_mode='idle_only',
            source_sha256=sha(out/'laboratory_actuation.py'))
    if c.get('tool_physical_geometry'):
        contract['tool_physical_geometry']=c['tool_physical_geometry']
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    imported=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    guard=ToolContactGuard(m,dict(c,retained_specimen_contract={'guard_only':True}),imported)
    force=np.zeros(6);finger_ids=guard.allowed;relevant=np.isin(m.geom_bodyid,list(guard.tool))
    motor_joints=m.actuator_trnid[motor_ids,0]
    qa=m.jnt_qposadr[motor_joints];ranges=m.jnt_range[motor_joints]
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    camera=HeadDepthCamera(m);actor=None;failure=None;violation=None;sample_camera=None
    monitor=None;cycle_start=None;transitions=[];hover_position_error=hover_rotation_error=None
    if a.retained_cycle:
        from sample_cycle_monitor import SampleCycleMonitor
        from tool_cameras import ToolCameras
        sample_camera=ToolCameras(m,height=720,width=1280)
        cycle_duration=62. if request['retained_cycle'].get('load_gated_lift') else 54.
        monitor=SampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':cycle_duration-1.})
    samples=[];controls=[];packets=[];frames=[];tracking=[];peak_load=peak_drift=0.;next_camera=.5
    (out/'camera_frames').mkdir();stride=round(.001/m.opt.timestep);started=time.monotonic()
    try:
        actor=(ContinuousSampleSuffix(cm,own,initial_robot_torque,prior,tool,observed,memory,request,shape) if a.retained_cycle
            else RetainedSampleApproach(cm,own,initial_robot_torque,prior,tool,observed,request))
        duration=request['work_motion_seconds']+request['hover_motion_seconds']+8.
        if a.retained_cycle:duration+=cycle_duration
        step=0;until_control=0;next_progress=0.
        while d.time<duration+.002:
            control_tick=until_control==0
            if control_tick:
                obs=packet();sample_images=None
                if d.time>=next_camera-1e-8:
                    obs['depth']=camera.read(d);name=f'{len(frames):05d}.npz'
                    saved=dict(head_depth=obs['depth'])
                    if sample_camera is not None and actor.sample_rgbd_requested:
                        sample_images=sample_camera.read(d)
                        saved.update(sample_head_rgb=sample_images['head_rgb'],sample_head_depth=sample_images['head_depth'])
                    np.savez_compressed(out/'camera_frames'/name,**saved)
                    frames.append(dict(file=name,time_s=float(d.time),sha256=sha(out/'camera_frames'/name)))
                    next_camera+=.5
                command=actor.torque(obs,sample_images) if a.retained_cycle else actor.torque(obs)
                if a.retained_cycle and cycle_start is None and actor.actor.sample_cycle is not None:
                    cycle_start=float(d.time)
                    mark=next(e for e in actor.events if e['kind']=='sensor_based_observed_rim_handoff')
                    target=np.asarray(mark['plan']['target_wrist']);w=d.site('right_wrist_reference')
                    hover_position_error=float(np.linalg.norm(w.xpos-target[:3]))
                    hover_rotation_error=float(np.linalg.norm(Rotation.from_matrix(w.xmat.reshape(3,3)@Rotation.from_quat(target[3:],scalar_first=True).as_matrix().T).as_rotvec()))
                    if hover_position_error>=.003 or hover_rotation_error>=.03:
                        raise RuntimeError('Actual hover did not meet its unchanged position/rotation bound')
                    dt=float(request['retained_cycle']['physics_timestep_s'])
                    assert dt in {.00005,float(m.opt.timestep)} and dt<=m.opt.timestep
                    transitions.append(dict(time_s=cycle_start,native_step=step,previous_s=float(m.opt.timestep),selected_s=dt,
                        physical_state_reset=False,controller_relocalized=False))
                    m.opt.timestep=dt;stride=round(.001/dt)
                packets.append({k:v for k,v in obs.items() if k!='depth'})
                tracking.append(dict(time_s=float(d.time),stage=actor.stage))
                if actor.finished:break
                until_control=stride
            if actuation is None:d.ctrl[:]=command
            else:
                actuation.write_robot(d,command);actuation.idle_devices(d)
            controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
            violation=guard.first_violation(d,float(d.time-m.opt.timestep))
            if violation:raise RuntimeError('Native contact boundary failed: '+str(violation))
            loads={body:0. for body in finger_ids}
            for index in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(index)];bodies=set(map(int,m.geom_bodyid[contact.geom]))
                if len(bodies&guard.tool)!=1:continue
                mujoco.mj_contactForce(m,d,int(index),force)
                for body in bodies&finger_ids:loads[body]+=max(0.,float(force[0]))
                if not bodies&finger_ids and force[0]>.05 and not (cycle_start is not None and guard.coupon in bodies):
                    raise RuntimeError('Unexpected support or specimen contact during the hover approach')
            if cycle_start is not None:
                error=monitor.update(d,float(d.time-m.opt.timestep),cycle_start)
                if error:raise RuntimeError(error)
            peak_load=max(peak_load,max(loads.values()))
            wrist=d.body('right_wrist_yaw_link');held=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
            peak_drift=max(peak_drift,float(np.linalg.norm(held-relative)))
            if peak_load>4. or peak_drift>.003:raise RuntimeError('Retained grasp load or slip bound failed')
            excess=np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))
            if excess>.001:raise RuntimeError('Official joint range exceeded')
            if d.body('pelvis').xmat[8]<np.cos(.2) or q[2]-d.qpos[2]>.05:raise RuntimeError('Body balance boundary failed')
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number) or not np.isfinite(d.qpos).all():
                raise RuntimeError('External force or numerical failure')
            if control_tick:samples.append(np.r_[d.time,d.qpos,d.qvel])
            if d.time>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(d.time),phase=actor.stage,maximum_finger_load_n=peak_load,maximum_tool_drift_m=peak_drift)),flush=True)
                next_progress+=.5
            step+=1;until_control-=1
        if not actor.finished:raise RuntimeError('Approach duration exhausted')
    except (ValueError,RuntimeError) as error:failure=str(error)
    finally:
        camera.close()
        if sample_camera is not None:sample_camera.close()
        if actor is not None:actor.close()
    np.savez_compressed(out/'trace.npz',initial_qpos=q,initial_qvel=v,initial_torque=u0,
        samples=np.asarray(samples),motor_controls=np.asarray(controls),final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy())
    if packets:np.savez_compressed(out/'sensors.npz',**{k:np.array([r[k] for r in packets]) for k in packets[0]})
    (out/'camera_frames/index.json').write_text(json.dumps(frames,indent=2)+'\n')
    events=[] if actor is None else actor.events
    (out/'events.json').write_text(json.dumps(events,indent=2)+'\n')
    (out/'stage_clock.json').write_text(json.dumps(tracking,indent=2)+'\n')
    (out/'physics_period_transitions.json').write_text(json.dumps(transitions,indent=2)+'\n')
    hover=next((e for e in events if e['kind']=='sensor_based_observed_rim_handoff'),None)
    position_error=rotation_error=None
    if a.retained_cycle:
        position_error=hover_position_error;rotation_error=hover_rotation_error
    elif hover:
        target=np.asarray(hover['plan']['target_wrist']);w=d.site('right_wrist_reference')
        position_error=float(np.linalg.norm(w.xpos-target[:3]))
        rotation_error=float(np.linalg.norm(Rotation.from_matrix(w.xmat.reshape(3,3)@Rotation.from_quat(target[3:],scalar_first=True).as_matrix().T).as_rotvec()))
    checks=dict(completed=failure is None and actor is not None and actor.finished,
        hover_position_reached=position_error is not None and position_error<.003,
        hover_rotation_reached=rotation_error is not None and rotation_error<.03,
        physical_bounds=failure is None,work_and_hover_handoffs=sum(e['kind'] in {
            'sensor_based_sample_work_handoff','sensor_based_observed_rim_handoff'} for e in events if 'kind' in e)==2)
    sample_report=None
    if a.retained_cycle:
        sample_report=monitor.report(d)
        checks.update(sample_cycle_completed=sample_report['passed'],single_continuous_cycle_handoff=len(transitions)==1)
        (out/'sample_cycle_review.json').write_text(json.dumps(sample_report,indent=2)+'\n')
    report=dict(scope=__doc__,passed_runtime_diagnostic=all(checks.values()),checks=checks,failure=failure,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,maximum_finger_load_n=peak_load,
        maximum_tool_drift_m=peak_drift,final_hover_position_error_m=position_error,final_hover_rotation_error_rad=rotation_error,
        violation=violation,sample_cycle=sample_report,contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        physics_period_transitions_sha256=sha(out/'physics_period_transitions.json'),
        events_sha256=sha(out/'events.json'),camera_index_sha256=sha(out/'camera_frames/index.json'),
        sensors_sha256=sha(out/'sensors.npz') if packets else None,independent_replay_required=True,
        preceding_continuity_credited=False,sample_pickup_qualified=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True);raise SystemExit(0 if report['passed_runtime_diagnostic'] else 1)


if __name__=='__main__':main()
