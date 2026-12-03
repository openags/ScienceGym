"""Replay every recorded native step and independently audit loaded turning.

This evaluator reads native states only for initialization and comparison.
It never evaluates the controller and never feeds contact or object truth to
it. A passed initialized turn still does not qualify placement or continuity.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from ftir_mount_audit import NativeMountAudit
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from sample_contact_checks import CachedToolContactGuard,CachedSampleCycleMonitor
from tool_cameras import HeadDepthCamera,ToolCameras


def error(a,b):
    a=np.asarray(a);b=np.asarray(b)
    if a.shape!=b.shape:return float('inf')
    if np.array_equal(a,b):return 0.
    delta=np.abs(a.astype(float)-b.astype(float))
    return float(delta.max()) if np.isfinite(delta).all() else float('inf')


def main():
    source_code=Path(__file__).read_bytes()
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('--wait',action='store_true')
    a=p.parse_args();run=a.run
    if a.wait:
        while not (run/'review.json').exists():time.sleep(5.)
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and c['public_model_sha256']==sha(c['public_model'])
    assert r['sensors_sha256']==sha(run/'sensors.npz') and c['public_path_sha256']==sha(run/'public_path.npz')
    assert c['recipe_sha256']==sha(run/'recipe.json') and c['physics_timestep_s']==.0000125
    source=Path(c['source_run']);sc=json.loads((source/'contract.json').read_text())
    assert c['source_contract_sha256']==sha(source/'contract.json') and c['source_trace_sha256']==sha(source/'trace.npz')
    assert c['world_sha256']==sc['world_sha256'] and c['physical_acceptance']==sc['physical_acceptance']
    for name in ['sample_contact_checks.py','sample_cycle_monitor.py','tool_contact_guard.py','laboratory_actuation.py','tool_cameras.py','observations.py','ftir_mount_audit.py']:
        assert c['source_sha256'][name]==sha(Path(__file__).with_name(name)),name
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=c['physics_timestep_s'];d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(c['public_model']);planning=mujoco.MjData(cm)
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True);assert actuation.describe()==c['laboratory_actuation']
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];q=z['initial_qpos'];v=z['initial_qvel'];fq=z['final_qpos'];fv=z['final_qvel']
    assert np.array_equal(q,c['initial_qpos']) and np.array_equal(v,c['initial_qvel'])
    with zipfile.ZipFile(source/'trace.npz') as archive:
        i=round(c['source_controller_time_s']/.001);state=rows(archive,'samples',i,i+1)[0]
    initial_preserved=np.array_equal(q,state[1:1+m.nq]) and np.array_equal(v,state[1+m.nq:])
    assert abs(state[0]-c['source_state_time_s'])<1e-8 and abs(state[0]-c['source_controller_time_s']-.0000125)<1e-8
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,c['worker_threads'])
    guard=CachedToolContactGuard(m,dict(c['original_guard_contract'],retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    assert c['original_guard_contract']['physical_acceptance']==c['physical_acceptance']
    monitor=CachedSampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':c['duration_s']+1.})
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    feet={s:d.site(s+'_sole').xpos.copy() for s in ['left','right']}
    with np.load(run/'public_path.npz') as z:path=z['qpos'].copy()
    clock_records=None;clock_index=0
    if c.get('required_back_observation'):
        assert r['controller_history_sha256']==sha(run/'controller_history.npz')
        assert r['back_observation_events_sha256']==sha(run/'back_observation_events.json')
        with np.load(run/'controller_history.npz') as z:clock_records=z['path_clock']
        assert clock_records.ndim==2 and clock_records.shape[1]==3 and np.isfinite(clock_records).all()
        assert np.all(np.diff(clock_records[:,0])>0.) and np.all(np.diff(clock_records[:,2])>=-1e-8)
        assert np.all((clock_records[:,2]>=0.)&(clock_records[:,2]<=80.))
    recipe=json.loads((run/'recipe.json').read_text());planning.qpos[:]=path[0]
    names=[cm.joint(j).name for j in robot_joints(cm)];joints=m.actuator_trnid[actuation.motor_ids,0]
    qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints];ranges=m.jnt_range[joints]
    urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf')
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    with np.load(run/'sensors.npz') as z:sensors={key:z[key] for key in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    si=fi=qi=0;qerror=verror=sensor_error=depth_error=rgb_error=0.
    peak_load=peak_drift=peak_sole=peak_tilt=height_error=range_error=0.;finger_time=sample_time=0.
    speed=np.zeros(len(joints));effort=speed.copy();contact_failure=sample_failure=None;paint=False;external=False;device_idle=True
    next_target=.001;last_wrist_error=[float('inf'),float('inf')];target_height=float(path[0,2]);started=time.monotonic();next_progress=0.;steps=0
    def compare():
        nonlocal si,fi,sensor_error,depth_error,rgb_error
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for key,value in packet.items():sensor_error=max(sensor_error,error(value,sensors[key][si]))
        if fi<len(frames) and abs(d.time-frames[fi]['time_s'])<1e-8:
            file=run/'camera_frames'/frames[fi]['file'];assert sha(file)==frames[fi]['sha256']
            with np.load(file) as z:
                depth_error=max(depth_error,error(camera.read(d),z['head_depth']))
                images=sample_camera.read(d)
                depth_error=max(depth_error,error(images['head_depth'],z['sample_head_depth']))
                rgb_error=max(rgb_error,error(images['head_rgb'],z['sample_head_rgb']))
            fi+=1
        si+=1
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran and shape[1]==m.nu
            for step in range(shape[0]):
                if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
                if step%80==0 and d.time>=next_target-1e-8:
                    if clock_records is not None:
                        assert clock_index<len(clock_records) and abs(clock_records[clock_index,0]-d.time)<1e-8
                        index=float(clock_records[clock_index,2]);clock_index+=1
                    else:
                        u=float(np.clip((d.time-2.)/c['motion_seconds'],0.,1.));u=u**3*(10.+u*(-15.+6.*u))
                        index=u*(len(path)-1)
                    j=min(int(index),len(path)-2)
                    planning.qpos[:]=path[j]+(index-j)*(path[j+1]-path[j]);mujoco.mj_kinematics(cm,planning)
                    target_height=float(planning.qpos[2]);target=planning.site('right_wrist_reference');actual=d.site('right_wrist_reference')
                    last_wrist_error=[float(np.linalg.norm(target.xpos-actual.xpos)),float(np.linalg.norm(Rotation.from_matrix(target.xmat.reshape(3,3)@actual.xmat.reshape(3,3).T).as_rotvec()))]
                    next_target=d.time+.01
                command=np.frombuffer(stream.read(dtype.itemsize*m.nu),dtype=dtype);assert len(command)==m.nu
                d.ctrl[:]=command;mujoco.mj_step(m,d);steps+=1
                violation=guard.first_violation(d,float(d.time-m.opt.timestep))
                if contact_failure is None and violation is not None:contact_failure=violation
                problem=monitor.update(d,float(d.time-m.opt.timestep),0.)
                if sample_failure is None and problem is not None:sample_failure=problem
                paint|=bool(np.any(monitor.paint_geoms[d.contact.geom]))
                peak_load=max(peak_load,max(monitor.loads.values()))
                if all(load>(.2 if 'thumb' in m.body(body).name else .1) for body,load in monitor.loads.items()):finger_time+=m.opt.timestep
                if min(monitor.jaw_loads.values())>.001:sample_time+=m.opt.timestep
                wrist=d.body('right_wrist_yaw_link');observed=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
                peak_drift=max(peak_drift,float(np.linalg.norm(observed-relative)))
                peak_sole=max(peak_sole,max(float(np.linalg.norm(d.site(s+'_sole').xpos-pos)) for s,pos in feet.items()))
                peak_tilt=max(peak_tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))))
                height_error=max(height_error,abs(float(d.qpos[2])-target_height))
                range_error=max(range_error,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
                speed=np.maximum(speed,abs(d.qvel[va]));effort=np.maximum(effort,abs(command[actuation.motor_ids]))
                external|=bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied));device_idle &= all(command[i]==0. for i in actuation.device_ids.values())
                if qi<len(samples) and abs(d.time-samples[qi,0])<1e-8:
                    qerror=max(qerror,error(d.qpos,samples[qi,1:1+m.nq]));verror=max(verror,error(d.qvel,samples[qi,1+m.nq:]));qi+=1
                if d.time>=next_progress-1e-8:
                    print(json.dumps(dict(time_s=float(d.time),maximum_q_error=qerror,maximum_v_error=verror)),flush=True);next_progress+=2.
        if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
    finally:camera.close();sample_camera.close()
    qerror=max(qerror,error(d.qpos,fq));verror=max(verror,error(d.qvel,fv))
    audit=NativeMountAudit(m);vertices=audit._local_vertices(m.geom('optical_copper_witness').id)
    local=vertices.mean(0);local[2]=vertices[:,2].min();mujoco.mj_fwdPosition(m,d)
    coupon=d.body('optical_witness_white');rotation=coupon.xmat.reshape(3,3);face=coupon.xpos+rotation@local
    face_error=float(np.linalg.norm(face-np.asarray(recipe['target_copper_paint_side_face_center_m'])))
    angle_error=float(np.arccos(np.clip(rotation[:,2]@np.asarray(recipe['support_normal_work']),-1.,1.)))
    checks=dict(runtime_completed=r['passed_runtime_diagnostic'],initial_state_preserved=initial_preserved,
        all_recorded_states_replayed=qi==len(samples),native_position_replay=qerror<1e-10,native_velocity_replay=verror<1e-10,
        all_sensor_packets_replayed=si==len(sensors['time_s']) and sensor_error<1e-10,
        all_camera_frames_replayed=fi==len(frames) and depth_error==rgb_error==0.,
        original_contact_bound=contact_failure is None,original_tool_drift=peak_drift<=.003,original_finger_load=peak_load<=4.,
        three_finger_retention=finger_time/max(d.time,1e-12)>=.9,bilateral_sample_retention=sample_time/max(d.time,1e-12)>=.9,
        final_bilateral_contact=min(monitor.jaw_loads.values())>.001,
        planned_balance=peak_tilt<=.2 and height_error<=.05 and peak_sole<=.02,
        official_joint_ranges=range_error<=.001,
        official_motor_limits=all(speed[i]<=float(limits[m.joint(int(j)).name]['velocity'])+1e-8 and effort[i]<=float(limits[m.joint(int(j)).name]['effort'])+1e-8 for i,j in enumerate(joints)),
        native_final_wrist_tracking=last_wrist_error[0]<=.003 and last_wrist_error[1]<=.03,
        native_final_face_pose=face_error<=.001 and angle_error<=.03,
        no_coating_contact=not paint,no_unintended_tool_support=sample_failure is None,
        unused_device_channels_off=device_idle,no_external_forces=not external,no_native_warnings=not np.any(d.warning.number))
    checks={k:bool(v) for k,v in checks.items()}
    if clock_records is not None:
        events=json.loads((run/'back_observation_events.json').read_text())
        checks['public_back_observation_recorded']=any(event['accepted'] for event in events)
        checks['gated_path_clock_consumed']=(clock_index==len(clock_records) or
            clock_index+1==len(clock_records) and abs(clock_records[-1,0]-d.time)<1e-8)
    copied=run/'verify_observed_rim_flip.py';copied.write_bytes(source_code)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_steps_replayed=steps,simulated_seconds=float(d.time),
        maximum_q_error=qerror,maximum_v_error=verror,maximum_sensor_error=sensor_error,maximum_depth_error=depth_error,maximum_rgb_error=rgb_error,
        maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load,maximum_sole_translation_m=peak_sole,
        maximum_pelvis_tilt_rad=peak_tilt,maximum_height_error_from_declared_crouch_m=height_error,
        three_finger_retention_s=finger_time,bilateral_sample_contact_s=sample_time,
        final_native_face_position_error_m=face_error,final_native_face_angle_error_rad=angle_error,
        final_native_wrist_tracking_error=last_wrist_error,contact_failure=contact_failure,sample_failure=sample_failure,
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),source_trace_sha256=r['trace_sha256'],
        source_sha256=sha(copied),wall_seconds=time.monotonic()-started,release_executed=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (run/'physical_review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
