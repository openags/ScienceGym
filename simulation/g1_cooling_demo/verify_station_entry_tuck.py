"""Independently replay every native motor step of an initialized station entry."""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from tool_cameras import HeadDepthCamera
from tool_contact_guard import ToolContactGuard


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['trace_sha256']==sha(run/'trace.npz') and r['contract_sha256']==sha(run/'contract.json')
    source=Path(c['source_run']);sc=json.loads((source/'contract.json').read_text())
    assert c['world_sha256']==sha(run/'world.xml')==sc['model_sha256']
    assert c['physical_acceptance']==sc['physical_acceptance']
    with np.load(run/'trace.npz') as z:trace={k:z[k] for k in z.files}
    with zipfile.ZipFile(source/'trace.npz') as z:
        assert c['source_trace_sha256']==sha(source/'trace.npz')
        times=rows(z,'time');i=int(np.argmin(abs(times-c['source_time_s'])))
        assert abs(times[i]-c['source_time_s'])<1e-8
        assert np.array_equal(trace['initial_qpos'],rows(z,'qpos',i,i+1)[0])
        assert np.array_equal(trace['initial_qvel'],rows(z,'qvel',i,i+1)[0])
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(c['public_model']);assert sha(c['public_model'])==c['public_model_sha256']
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True);motor_ids=actuation.motor_ids
    d.qpos[:]=trace['initial_qpos'];d.qvel[:]=trace['initial_qvel'];mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    guard=ToolContactGuard(m,sc,json.loads((source/'laboratory_import.json').read_text()))
    names=[cm.joint(j).name for j in robot_joints(cm)]
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());camera=HeadDepthCamera(m)
    samples=trace['samples'];fi=si=qi=0;qe=ve=se=de=0.;peak_drift=peak_force=held=0.;external=False
    violation=None;foreign=False;idle=True;tilt=drop=range_error=0.;force=np.zeros(6)
    joints=m.actuator_trnid[motor_ids,0];qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints]
    speed=np.zeros(len(joints));effort=speed.copy();relevant=np.isin(m.geom_bodyid,list(guard.tool))
    wrist=d.body('right_wrist_yaw_link');origin=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    xml=ET.parse('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf').getroot()
    limits={j.get('name'):j.find('limit').attrib for j in xml.findall('joint') if j.find('limit') is not None}
    def compare_packet():
        nonlocal si,fi,se,de
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for k,v in packet.items():se=max(se,float(np.max(abs(v-sensors[k][si]))))
        if fi<len(frames) and abs(d.time-frames[fi]['time_s'])<1e-8:
            f=frames[fi];path=run/'camera_frames'/f['file'];assert sha(path)==f['sha256']
            with np.load(path) as z:de=max(de,float(np.max(abs(camera.read(d)-z['head_depth']))))
            fi+=1
        si+=1
    started=time.monotonic();next_progress=0.
    for u in trace['motor_controls']:
        if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare_packet()
        idle &= all(u[i]==0. for i in actuation.device_ids.values())
        d.ctrl[:]=u;mujoco.mj_step(m,d)
        found=guard.first_violation(d,float(d.time-m.opt.timestep))
        if found and violation is None:violation=found
        loads={b:0. for b in guard.allowed}
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];bodies=set(map(int,m.geom_bodyid[contact.geom]))
            if len(bodies&guard.tool)!=1:continue
            mujoco.mj_contactForce(m,d,int(ci),force)
            for b in bodies&guard.allowed:loads[b]+=max(0.,float(force[0]))
            foreign |= not bool(bodies&guard.allowed) and force[0]>.05
        held+=float(m.opt.timestep)*all(load>(.2 if 'thumb' in m.body(b).name else .1) for b,load in loads.items())
        peak_force=max(peak_force,max(loads.values()));w=d.body('right_wrist_yaw_link')
        peak_drift=max(peak_drift,float(np.linalg.norm(w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)-origin)))
        speed=np.maximum(speed,abs(d.qvel[va]));effort=np.maximum(effort,abs(u[motor_ids]))
        tilt=max(tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))))
        drop=max(drop,float(trace['initial_qpos'][2]-d.qpos[2]))
        range_error=max(range_error,float(np.max(np.maximum(m.jnt_range[joints,0]-d.qpos[qa],d.qpos[qa]-m.jnt_range[joints,1]))))
        external |= bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied))
        if qi<len(samples) and abs(d.time-samples[qi,0])<1e-8:
            row=samples[qi];qi+=1;qe=max(qe,float(np.max(abs(d.qpos-row[1:1+m.nq]))));ve=max(ve,float(np.max(abs(d.qvel-row[1+m.nq:]))))
        if d.time>=next_progress-1e-8:
            print(json.dumps(dict(time_s=float(d.time),q_error=qe,v_error=ve)),flush=True);next_progress+=2.
    if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare_packet()
    camera.close();qe=max(qe,float(np.max(abs(d.qpos-trace['final_qpos']))));ve=max(ve,float(np.max(abs(d.qvel-trace['final_qvel']))))
    bounds=c['station_arrival_acceptance'];goal=bounds['request']
    feet=np.mean([d.site(s+'_sole').xpos[:2] for s in ['left','right']],axis=0);forward=d.body('pelvis').xmat.reshape(3,3)[:,0]
    yaw=float(np.arctan2(forward[1],forward[0]));heading=abs(float(np.arctan2(np.sin(yaw-goal['heading_rad']),np.cos(yaw-goal['heading_rad']))))
    foot=float(np.linalg.norm(feet-goal['foot_center_xy_m']))
    checks=dict(runtime_report_passed=r['passed_runtime_diagnostic'],source_initial_state_retained=True,
        all_native_recorded_states_replayed=qi==len(samples) and qe<1e-10 and ve<1e-10,
        all_sensor_packets_replayed=si==len(sensors['time_s']) and se<1e-10,
        all_camera_frames_replayed=fi==len(frames) and de==0.,original_contact_bound=violation is None,
        original_tool_drift_bound=peak_drift<=.003,original_finger_load_bound=peak_force<=4.,
        three_finger_retention=held/max(d.time,1e-12)>=.9,no_unintended_tool_support=not foreign,
        unused_device_channel_off=bool(idle),no_external_forces=not external,no_native_warnings=not np.any(d.warning.number),
        original_joint_bounds=range_error<=.001,standing_balance=tilt<=.2 and drop<=.05,
        official_motor_limits=all(speed[i]<=float(limits[m.joint(int(j)).name]['velocity'])+1e-8 and effort[i]<=float(limits[m.joint(int(j)).name]['effort'])+1e-8 for i,j in enumerate(joints)),
        station_position=foot<bounds['foot_center_tolerance_m'],station_heading=heading<bounds['heading_tolerance_rad'],
        station_settled=np.linalg.norm(d.qvel[:6])<bounds['final_base_velocity_norm_limit'])
    checks={k:bool(v) for k,v in checks.items()}
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,
        maximum_q_error=qe,maximum_v_error=ve,maximum_sensor_error=se,maximum_depth_error=de,compared_camera_frames=fi,
        compared_sensor_packets=si,maximum_tool_drift_m=peak_drift,maximum_finger_force_n=peak_force,first_contact_violation=violation,
        foot_center_error_m=foot,heading_error_rad=heading,source_contract_sha256=sha(run/'contract.json'),
        source_trace_sha256=sha(run/'trace.npz'),source_review_sha256=sha(run/'review.json'),source_world_sha256=sha(run/'world.xml'),
        verifier_sha256=sha(__file__),preceding_continuity_credited=False,controller_replay_required=True,complete_demo_qualified=False)
    (run/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (run/'physical_review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
