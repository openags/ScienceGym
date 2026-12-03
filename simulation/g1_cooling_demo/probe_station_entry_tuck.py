"""Execute a planned inward arm shift then precise arrival in one native plant.

All source object/robot q/v are retained once at initialization. This is not
an exact continuation of sleeping bodies or a qualification of the prefix.
Control uses the public static CAD map, live encoders/IMU and native depth.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from carry_station_localization import localize_station, station_route
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from held_arm_approach import HeldArmApproach
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from payload_station_controller import PayloadStationController
from tool_cameras import HeadDepthCamera
from tool_contact_guard import ToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','plan','output']:p.add_argument(name,type=Path)
    a=p.parse_args();source=a.source.resolve();plan=a.plan.resolve();out=a.output.resolve()
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'result.json').read_text())
    pr=json.loads((plan/'review.json').read_text())
    assert pr['path_available'] and pr['selected']['route_sweep']['passed']
    assert pr['source_trace_sha256']==r['trace_sha256']==sha(source/'trace.npz')
    assert c['model_sha256']==sha(source/'world.xml')
    robot=Path(pr['public_model']);assert sha(robot)==pr['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    with np.load(plan/'inputs.npz') as z:ownq=z['initial_controller_qpos'];ownv=z['initial_controller_qvel']
    with np.load(plan/'paths.npz') as z:path=z['path']
    with zipfile.ZipFile(source/'trace.npz') as archive:
        times=rows(archive,'time');i=int(np.argmin(abs(times-pr['source_time_s'])))
        assert abs(times[i]-pr['source_time_s'])<1e-8
        q=rows(archive,'qpos',i,i+1)[0];v=rows(archive,'qvel',i,i+1)[0];u=rows(archive,'ctrl',i,i+1)[0]
    out.mkdir(parents=True,exist_ok=False);(out/'world.xml').write_bytes((source/'world.xml').read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    cm=mujoco.MjModel.from_xml_path(str(robot));actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    guard=ToolContactGuard(m,c,json.loads((source/'laboratory_import.json').read_text()))
    names=[cm.joint(j).name for j in robot_joints(cm)]
    arm=HeldArmApproach(cm,ownq,ownv,u[actuation.motor_ids],None,None,
        prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],authored_path=path,
        motion_seconds=12.,visual_map_feedback=True)
    arrival=None;arrival_start=None;arrival_evidence=None;finished=False
    camera=HeadDepthCamera(m);frames=[];(out/'camera_frames').mkdir()
    request=prior['carrying_station_arrival'];limits=c['carrying_station_arrival_contract']
    joints=m.actuator_trnid[actuation.motor_ids,0];qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints]
    urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf');xml=ET.parse(urdf).getroot()
    speeds=np.array([float(xml.find(f"joint[@name='{m.joint(int(j)).name}']/limit").get('velocity')) for j in joints])
    def relative():
        wrist=d.body('right_wrist_yaw_link')
        return wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    origin=relative().copy();height=float(d.qpos[2]);force=np.zeros(6);relevant=np.isin(m.geom_bodyid,list(guard.tool))
    modules=[Path(__file__).name,'held_arm_approach.py','payload_station_controller.py','carry_station_localization.py',
        'quasistatic_station_route.py','quasistatic_turning.py','quasistatic_walking.py','tool_contact_guard.py',
        'laboratory_actuation.py','map_localization.py','rolling_foot_odometry.py','balance.py','conic_balance.py']
    for name in modules:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    contract=dict(scope=__doc__,source_run=str(source),source_time_s=float(times[i]),
        source_trace_sha256=r['trace_sha256'],world_sha256=sha(out/'world.xml'),public_model=str(robot),
        public_model_sha256=sha(robot),plan=str(plan),plan_review_sha256=sha(plan/'review.json'),
        initial_qpos=q.tolist(),initial_qvel=v.tolist(),initial_controller_qpos=ownq.tolist(),
        initial_controller_qvel=ownv.tolist(),initial_robot_torque=u[actuation.motor_ids].tolist(),
        source_sha256={name:sha(out/name) for name in modules},physics_period_s=float(m.opt.timestep),
        physical_acceptance=c['physical_acceptance'],station_arrival_acceptance=limits,
        source_qualification_transferred=False,exact_native_history_continuation=False,
        native_object_state_input=False,controller_isolated=False,protect_retained_wrist=True,complete_demo_qualified=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    stride=round(.001/m.opt.timestep);commands=[];samples=[];sensors=[];loads_history=[]
    peak_drift=peak_load=held_seconds=0.;next_camera=next_progress=0.;failure=violation=None
    started=time.monotonic();phase='arrival_arm_tuck'
    try:
        for step in range(round((arm.duration+request.get('timeout_s',180.)) / m.opt.timestep)):
            if step%stride==0:
                packet=dict(time_s=float(d.time),depth=None,
                    joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                if arrival is None and d.time>=next_camera-1e-8:
                    packet['depth']=camera.read(d);name=f'{len(frames):05d}.npz'
                    np.savez_compressed(out/'camera_frames'/name,head_depth=packet['depth'])
                    frames.append(dict(time_s=float(d.time),file=name,sha256=sha(out/'camera_frames'/name)));next_camera+=.5
                if arrival is None:
                    command=arm.torque(packet)
                    if arm.finished:
                        if packet['depth'] is None:raise RuntimeError('Missing live camera at entry handoff')
                        own,localization=localize_station(cm,dict(packet,time_s=0.,depth=None),packet['depth'],arm.d.qpos[:2])
                        route=station_route(cm,own,request)
                        arrival=PayloadStationController(cm,own.qpos.copy(),own.qvel.copy(),command,route,
                            prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],protect_retained_wrist=True)
                        arrival_start=float(d.time);phase='station_arrival'
                        arrival_evidence=dict(time_s=arrival_start,localization=localization,route=route,
                            inherited_torque=command.tolist(),initial_controller_qpos=own.qpos.tolist(),
                            initial_controller_qvel=own.qvel.tolist(),plant_reset=False,object_pose_input=False)
                if arrival is not None:
                    command=arrival.torque(dict(packet,time_s=float(d.time-arrival_start),depth=None))
                    finished=bool(arrival.walker.finished and d.time-arrival_start-arrival.walker.parking_time>=2.)
                sensors.append({k:v for k,v in packet.items() if k!='depth'})
                if finished:break
            actuation.write_robot(d,command);actuation.idle_devices(d);commands.append(d.ctrl.copy());mujoco.mj_step(m,d)
            violation=guard.first_violation(d,float(d.time-m.opt.timestep))
            if violation:raise RuntimeError('Native contact boundary failed: '+str(violation))
            loads={body:0. for body in guard.allowed}
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];bodies=set(map(int,m.geom_bodyid[contact.geom]))
                if len(bodies&guard.tool)!=1:continue
                mujoco.mj_contactForce(m,d,int(ci),force)
                for body in bodies&guard.allowed:loads[body]+=max(0.,float(force[0]))
                if not bodies&guard.allowed and force[0]>.05:raise RuntimeError('Unexpected tool support')
            held=all(load>(.2 if 'thumb' in m.body(body).name else .1) for body,load in loads.items())
            held_seconds+=float(m.opt.timestep)*held
            drift=float(np.linalg.norm(relative()-origin));peak_drift=max(peak_drift,drift);peak_load=max(peak_load,max(loads.values()))
            if peak_drift>.003 or peak_load>4.:raise RuntimeError('Original retained tool drift/load limit exceeded')
            if np.max(np.maximum(m.jnt_range[joints,0]-d.qpos[qa],d.qpos[qa]-m.jnt_range[joints,1]))>.001:
                raise RuntimeError('Official joint range exceeded')
            if np.any(abs(d.qvel[va])>speeds+.001):raise RuntimeError('Official motor velocity exceeded')
            if d.body('pelvis').xmat[8]<np.cos(.2) or height-d.qpos[2]>.05:raise RuntimeError('Standing balance boundary failed')
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number) or not np.isfinite(d.qpos).all():
                raise RuntimeError('External force or numerical failure')
            if step%stride==0:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);loads_history.append([d.time,drift,*loads.values()])
            if d.time>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(d.time),phase=phase,maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load)),flush=True);next_progress+=.5
        if not finished:raise RuntimeError('Station entry did not finish within its declared control budget')
    except Exception as error:failure=type(error).__name__+': '+str(error)
    finally:arm.close();camera.close()
    feet=np.mean([d.site(s+'_sole').xpos[:2] for s in ['left','right']],axis=0)
    forward=d.body('pelvis').xmat.reshape(3,3)[:,0];yaw=float(np.arctan2(forward[1],forward[0]))
    foot_error=float(np.linalg.norm(feet-request['foot_center_xy_m']))
    heading_error=abs(float(np.arctan2(np.sin(yaw-request['heading_rad']),np.cos(yaw-request['heading_rad']))))
    checks=dict(runtime_completed=finished and failure is None,original_contacts_preserved=violation is None,
        three_finger_retention=held_seconds/max(d.time,1e-12)>=.9,foot_center=foot_error<limits['foot_center_tolerance_m'],
        heading=heading_error<limits['heading_tolerance_rad'],settled=float(np.linalg.norm(d.qvel[:6]))<limits['final_base_velocity_norm_limit'])
    np.savez_compressed(out/'trace.npz',initial_qpos=q,initial_qvel=v,samples=np.asarray(samples),motor_controls=np.asarray(commands),
        final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy(),loads=np.asarray(loads_history))
    np.savez_compressed(out/'sensors.npz',**{k:np.array([p[k] for p in sensors]) for k in sensors[0]})
    (out/'camera_frames/index.json').write_text(json.dumps(frames,indent=2)+'\n')
    (out/'arrival_handoff.json').write_text(json.dumps(arrival_evidence,indent=2)+'\n')
    report=dict(scope=__doc__,passed_runtime_diagnostic=all(checks.values()),checks=checks,failure=failure,violation=violation,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,maximum_tool_drift_m=peak_drift,
        maximum_finger_load_n=peak_load,three_finger_held_fraction=held_seconds/max(d.time,1e-12),
        foot_center_error_m=foot_error,heading_error_rad=heading_error,contract_sha256=sha(out/'contract.json'),
        trace_sha256=sha(out/'trace.npz'),preceding_continuity_credited=False,independent_replay_required=True,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed_runtime_diagnostic']:raise SystemExit(1)


if __name__=='__main__':main()
