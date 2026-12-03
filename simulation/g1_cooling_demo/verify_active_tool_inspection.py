"""Independently replay an initialized active-inspection diagnostic's motors.

This verifies only the declared initialized motion. It gives no preceding
continuity, complete-experiment, sensor hardware or sample-handling credit.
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
from tool_contact_guard import ToolContactGuard
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml')
    source=Path(c['source_run']);source_contract=json.loads((source/'contract.json').read_text())
    assert c['source_world_sha256']==source_contract['model_sha256']
    if c.get('contact_response_revision') is None:
        assert c['world_sha256']==c['source_world_sha256']
    else:
        import tempfile
        from probe_tip_contact_response import contact_variant
        revision=c['contact_response_revision']
        assert revision['kind']=='terminal_copper_response' and revision['source_world_sha256']==c['source_world_sha256']
        assert sha(Path(__file__).with_name('probe_tip_contact_response.py'))==c['source_sha256']['probe_tip_contact_response.py']
        assert revision['physical_bounds_changed'] is False and revision['source_qualification_transferred'] is False
        with tempfile.TemporaryDirectory() as temporary:
            expected=Path(temporary)/'world.xml'
            pairs=contact_variant(source/'world.xml',expected,revision['time_constant_s'])
            assert pairs==revision['pairs'] and sha(expected)==c['world_sha256']
    assert c['physical_acceptance']==source_contract['physical_acceptance']
    sample=bool(c.get('sample_request'))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];controls=z['motor_controls'];q=z['initial_qpos'];v=z['initial_qvel']
        finalq=z['final_qpos'];finalv=z['final_qvel']
    assert np.array_equal(q,c['initial_qpos']) and np.array_equal(v,c['initial_qvel'])
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    guard=ToolContactGuard(m,dict(source_contract,retained_specimen_contract={'guard_only':True}) if sample else source_contract,
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    relevant=np.isin(m.geom_bodyid,list(guard.tool));force=np.zeros(6)
    wrist=d.body('right_wrist_yaw_link')
    relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    maximum_q_error=maximum_v_error=maximum_drift=maximum_force=0.;samples_checked=0
    contact_failure=None;held_seconds=0.;steps=0;next_progress=0.;started=time.monotonic()
    maximum_tilt=maximum_drop=0.;external=False
    body_names={body:m.body(body).name for body in guard.allowed}
    monitor=None;transition=None;cycle_begin=None;sample_camera=map_camera=None;frames=[];sensors=None
    frame_index=sensor_index=0;maximum_sensor_error=maximum_depth_error=maximum_rgb_error=0.
    official_limits=None;maximum_joint_excess=0.;device_idle=True;source_initial_preserved=True
    source_files={};motor_ids=np.arange(m.nu);maximum_speed=maximum_effort=None
    if sample:
        from laboratory_actuation import LaboratoryActuation
        from observations import robot_joints
        from sample_cycle_monitor import SampleCycleMonitor
        from tool_cameras import ToolCameras
        assert sha(source/'trace.npz')==c['source_trace_sha256']
        with zipfile.ZipFile(source/'trace.npz') as archive:
            times=rows(archive,'time');index=int(np.argmin(abs(times-c['source_state_time_s'])))
            assert abs(times[index]-c['source_state_time_s'])<1e-8
            source_initial_preserved=bool(np.array_equal(q,rows(archive,'qpos',index,index+1)[0]) and
                np.array_equal(v,rows(archive,'qvel',index,index+1)[0]))
            source_command=rows(archive,'ctrl',index,index+1)[0]
        cm=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
        assert sha(source/'controller_model/world.xml')==c['public_robot_sha256']
        actuation=LaboratoryActuation(m,cm,vacuum_contact=True);motor_ids=actuation.motor_ids
        assert np.array_equal(source_command[motor_ids],c['initial_robot_torque'])
        joint_ids=m.actuator_trnid[motor_ids,0];qa=m.jnt_qposadr[joint_ids];va=m.jnt_dofadr[joint_ids]
        ranges=m.jnt_range[joint_ids];maximum_speed=np.zeros(len(motor_ids));maximum_effort=maximum_speed.copy()
        urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf')
        official_limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
        transitions=json.loads((run/'physics_period_transitions.json').read_text());assert len(transitions)==1
        transition=transitions[0];cycle_begin=transition['time_s']
        assert transition['selected_s'] in {.00005,.000025,.0000125,transition['previous_s']} and not transition['physical_state_reset']
        assert not transition['controller_relocalized']
        events=json.loads((run/'events.json').read_text())
        handoffs=[e for e in events if e.get('kind')=='sensor_based_sample_cycle_handoff'];assert len(handoffs)==1
        assert abs(handoffs[0]['time_s']-cycle_begin)<1e-8
        assert handoffs[0]['request']==c['sample_request']['sample_approach']['retained_cycle']
        expected_cycle_end=float(handoffs[0]['schedule_s']['end'])
        if handoffs[0]['request'].get('adaptive_completion'):
            from sample_completion_window import end_from_release
            expected_cycle_end=end_from_release(events,expected_cycle_end)
        monitor=SampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':expected_cycle_end-1.})
        with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
        joint_names=[cm.joint(j).name for j in robot_joints(cm)]
        frames=json.loads((run/'camera_frames/index.json').read_text())
        map_camera=ToolCameras(m);sample_camera=ToolCameras(m,height=720,width=1280)
        for name in ['sensors.npz','events.json','camera_frames/index.json','physics_period_transitions.json',
                     'live_rim_observation.json','live_rim_inputs.npz','live_rim_surface.npz']:
            source_files[name]=sha(run/name)
    def compare_sensors():
        nonlocal sensor_index,frame_index,maximum_sensor_error,maximum_depth_error,maximum_rgb_error
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in joint_names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in joint_names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for key,value in packet.items():maximum_sensor_error=max(maximum_sensor_error,float(np.max(abs(value-sensors[key][sensor_index]))))
        if frame_index<len(frames) and abs(d.time-frames[frame_index]['time_s'])<1e-8:
            frame=frames[frame_index];path=run/'camera_frames'/frame['file'];assert sha(path)==frame['sha256']
            with np.load(path) as z:
                maximum_depth_error=max(maximum_depth_error,float(np.max(abs(map_camera.read(d)['head_depth']-z['head_depth']))))
                if 'sample_head_depth' in z:
                    images=sample_camera.read(d)
                    maximum_depth_error=max(maximum_depth_error,float(np.max(abs(images['head_depth']-z['sample_head_depth']))))
                    maximum_rgb_error=max(maximum_rgb_error,float(np.max(abs(images['head_rgb'].astype(float)-z['sample_head_rgb']))))
            frame_index+=1
        sensor_index+=1
    sample_failure=None
    for step,command in enumerate(controls):
        if sample:
            if step==transition['native_step']:
                assert abs(d.time-cycle_begin)<1e-8 and abs(m.opt.timestep-transition['previous_s'])<1e-12
                m.opt.timestep=transition['selected_s']
            if sensor_index<len(sensors['time_s']) and abs(d.time-sensors['time_s'][sensor_index])<1e-8:compare_sensors()
        d.ctrl[:]=command;mujoco.mj_step(m,d);steps+=1
        violation=guard.first_violation(d,float(d.time-m.opt.timestep))
        if violation and contact_failure is None:contact_failure=violation
        loads={body:0. for body in guard.allowed}
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];bodies=set(map(int,m.geom_bodyid[contact.geom]))
            if len(bodies&guard.tool)!=1:continue
            mujoco.mj_contactForce(m,d,int(ci),force)
            for body in bodies&guard.allowed:loads[body]+=max(0.,float(force[0]))
        if all(loads[body]>(.2 if 'thumb' in name else .1) for body,name in body_names.items()):held_seconds+=float(m.opt.timestep)
        maximum_tilt=max(maximum_tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))))
        maximum_drop=max(maximum_drop,float(q[2]-d.qpos[2]))
        external |= bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied))
        maximum_force=max(maximum_force,max(loads.values()))
        wrist=d.body('right_wrist_yaw_link')
        observed=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
        maximum_drift=max(maximum_drift,float(np.linalg.norm(observed-relative)))
        if sample:
            device_idle &= all(command[i]==0. for i in actuation.device_ids.values())
            maximum_speed=np.maximum(maximum_speed,abs(d.qvel[va]));maximum_effort=np.maximum(maximum_effort,abs(command[motor_ids]))
            maximum_joint_excess=max(maximum_joint_excess,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
            if step>=transition['native_step']:
                error=monitor.update(d,float(d.time-m.opt.timestep),cycle_begin)
                if error and sample_failure is None:sample_failure=error
        if samples_checked<len(samples) and abs(d.time-samples[samples_checked,0])<1e-8:
            recorded_state=samples[samples_checked];samples_checked+=1
            maximum_q_error=max(maximum_q_error,float(np.max(abs(d.qpos-recorded_state[1:1+m.nq]))))
            maximum_v_error=max(maximum_v_error,float(np.max(abs(d.qvel-recorded_state[1+m.nq:]))))
        if d.time>=next_progress-1e-8:
            print(json.dumps(dict(time_s=float(d.time),q_error=maximum_q_error,v_error=maximum_v_error)),flush=True)
            next_progress+=2.
    if sample:
        if sensor_index<len(sensors['time_s']) and abs(d.time-sensors['time_s'][sensor_index])<1e-8:compare_sensors()
        map_camera.close();sample_camera.close()
    maximum_q_error=max(maximum_q_error,float(np.max(abs(d.qpos-finalq))))
    maximum_v_error=max(maximum_v_error,float(np.max(abs(d.qvel-finalv))))
    target=np.asarray(c['target_wrist']);wrist=d.site('right_wrist_reference')
    pe=float(np.linalg.norm(wrist.xpos-target[:3]))
    re=float(np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@
        Rotation.from_quat(target[3:],scalar_first=True).as_matrix().T).as_rotvec()))
    checks=dict(source_run_completed=r['passed_runtime_diagnostic'],all_recorded_samples_checked=samples_checked==len(samples),
        native_position_replay=maximum_q_error<1e-10,native_velocity_replay=maximum_v_error<1e-10,
        original_contact_bound=contact_failure is None,original_retained_drift_bound=maximum_drift<=.003,
        original_force_bound=maximum_force<=4.,three_finger_retention=held_seconds/max(float(d.time),1e-12)>=.9,
        inspection_position_reached=pe<.003,inspection_rotation_reached=re<.03,
        no_native_warnings=not np.any(d.warning.number),no_external_forces=not external)
    sample_report=None
    if sample:
        checks.pop('inspection_position_reached');checks.pop('inspection_rotation_reached')
        sample_report=monitor.report(d)
        checks.update(source_initial_state_preserved=source_initial_preserved,
            all_sensor_packets_replayed=sensor_index==len(sensors['time_s']) and maximum_sensor_error<1e-10,
            all_native_camera_frames_replayed=frame_index==len(frames) and maximum_depth_error==maximum_rgb_error==0.,
            only_robot_motor_commands=all(int(m.jnt_bodyid[j]) in guard.robot for j in joint_ids),
            unused_device_channel_off=bool(device_idle),official_joint_ranges=maximum_joint_excess<=.001,
            standing_balance=maximum_tilt<=.2 and maximum_drop<=.05,
            official_motor_limits=all(maximum_speed[i]<=float(official_limits[m.joint(int(j)).name]['velocity'])+1e-8 and
                maximum_effort[i]<=float(official_limits[m.joint(int(j)).name]['effort'])+1e-8 for i,j in enumerate(joint_ids)),
            sample_cycle=sample_failure is None and sample_report['passed'],
            complete_sample_cycle_duration=abs(r['simulated_seconds']-cycle_begin-expected_cycle_end)<.002,
            one_continuous_cycle_handoff=True,all_original_sample_checks=sample_report['passed'])
    checks={k:bool(v) for k,v in checks.items()}
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,simulated_seconds=float(d.time),
        wall_seconds=time.monotonic()-started,maximum_q_error=maximum_q_error,maximum_v_error=maximum_v_error,
        maximum_tool_drift_m=maximum_drift,maximum_finger_force_n=maximum_force,three_finger_held_fraction=held_seconds/max(float(d.time),1e-12),
        final_wrist_position_error_m=None if sample else pe,final_wrist_rotation_error_rad=None if sample else re,first_contact_violation=contact_failure,
        source_trace_sha256=sha(run/'trace.npz'),source_contract_sha256=sha(run/'contract.json'),
        source_world_sha256=sha(run/'world.xml'),source_review_sha256=sha(run/'review.json'),
        source_additional_files_sha256=source_files,sample_cycle=sample_report,sample_failure=sample_failure,
        maximum_sensor_error=maximum_sensor_error,maximum_depth_error=maximum_depth_error,
        maximum_rgb_error=maximum_rgb_error,compared_sensor_packets=sensor_index,compared_camera_frames=frame_index,
        verifier_sha256=sha(Path(__file__)),preceding_continuity_credited=False,
        complete_demo_qualified=False,qualified_sample_handling=False)
    (run/'physical_review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    (run/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
