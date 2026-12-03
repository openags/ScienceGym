"""Independently replay a passive-tool GR00T holding or transport diagnostic."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from observations import robot_joints

HERE=Path(__file__).resolve().parent
SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    run,out=a.run.resolve(),a.output.resolve();c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and r['sensors_sha256']==sha(run/'sensors.npz')
    for n,digest in c['source_sha256'].items():assert sha(run/n)==digest
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==43 and m.neq==m.nmocap==m.nplugin==0
    z=dict(np.load(run/'trace.npz'));s=dict(np.load(run/'sensors.npz'))
    d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel'];mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    assert np.array_equal(d.qpos,c['initial_qpos']) and np.array_equal(d.qvel,c['initial_qvel'])
    localization_verified=None
    if c.get('station_localization'):
        record=c['station_localization']
        assert sha(run/'station_localization.json')==c['station_localization_sha256']
        assert record==json.loads((run/'station_localization.json').read_text())
        assert sha(run/'station_localization_inputs.npz')==record['sensor_inputs_sha256']
        assert sha(run/'station_goal.json')==record['station_goal_sha256']
        from tool_cameras import ToolCameras
        camera=ToolCameras(m)
        try:frames=camera.read(d)
        finally:camera.close()
        with np.load(run/'station_localization_inputs.npz') as raw:
            assert np.array_equal(raw['head_depth'],frames['head_depth'])
            assert np.array_equal(raw['head_rgb'],frames['head_rgb'])
            for name in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']:
                assert np.array_equal(raw[name],s[name][0])
        assert record['registration']['accepted'] and record['translation_axes']==[0,1]
        assert not record['physical_state_reset'] and not record['object_pose_input']
        assert record['generated_route']==c['station_route']
        goal=json.loads((run/'station_goal.json').read_text())
        assert np.array_equal(goal['foot_center_xy_m'],c['station_route'][-1]['goal_xy_m'])
        localization_verified=True
    robot={m.body('pelvis').id};tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
    fingers={m.body('right_hand_'+name).id for name in ['thumb_2_link','index_1_link','middle_1_link']}
    relevant=np.isin(m.geom_bodyid,list(robot|tool))
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];va=m.jnt_dofadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    source=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(source).getroot().findall('joint') if j.find('limit') is not None}
    joint_names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    names=tuple(m.joint(j).name for j in robot_joints(m))
    peak_velocity=np.zeros(m.nu);peak_effort=np.zeros(m.nu);root=d.qpos[:3].copy()
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    peaks=dict(other=0.,grip=0.,sole=0.,finger_force=0.,tool_wrist_drift=0.,joint=0.,tilt=0.,drop=0.)
    violations=[];foreign_contacts=[];held_seconds=0.;force=np.zeros(6);external=False
    qerror=verror=sensor_error=0.;compared=0;dt=float(m.opt.timestep)
    assert dt==c['physics_timestep_s']==.0002
    arm_camera=None;arm_frames=[];arm_frame_index=0;arm_depth_error=0.
    if c.get('arm_inspection',{}).get('native_map_feedback'):
        from tool_cameras import HeadDepthCamera
        assert r['arm_inspection']['camera_index_sha256']==sha(run/'arm_camera_frames/index.json')
        arm_frames=json.loads((run/'arm_camera_frames/index.json').read_text())
        expected=np.arange(.5,len(z['motor_controls'])*dt-1e-8,.5)
        assert len(arm_frames)==len(expected)
        assert np.allclose([f['time_s'] for f in arm_frames],expected,atol=1e-8,rtol=0.)
        assert all(f['registration']['accepted'] for f in arm_frames)
        arm_camera=HeadDepthCamera(m)
    for step,u in enumerate(z['motor_controls']):
        if step%5==0:
            packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            for name,value in packet.items():sensor_error=max(sensor_error,float(np.max(abs(value-s[name][compared]))))
            if arm_frame_index<len(arm_frames) and abs(d.time-arm_frames[arm_frame_index]['time_s'])<1e-8:
                frame=arm_frames[arm_frame_index];path=run/'arm_camera_frames'/frame['file']
                assert path.parent==run/'arm_camera_frames' and sha(path)==frame['sha256']
                assert frame['sensor_index']==compared
                with np.load(path) as raw:recorded_depth=raw['head_depth']
                arm_depth_error=max(arm_depth_error,float(np.max(abs(arm_camera.read(d)-recorded_depth))))
                arm_frame_index+=1
        d.ctrl[:]=u;mujoco.mj_step(m,d)
        if step%5==0:
            row=z['samples'][compared];assert abs(row[0]-d.time)<1e-8
            qerror=max(qerror,float(np.max(abs(row[1:1+m.nq]-d.qpos))))
            verror=max(verror,float(np.max(abs(row[1+m.nq:]-d.qvel))));compared+=1
        loads={b:0. for b in fingers};foreign=False
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));bodies=set(map(int,m.geom_bodyid[g]));parts=[m.geom(x).name for x in g]
            tool_touch=bool(tool.intersection(bodies));grip=tool_touch and bool(fingers.intersection(bodies))
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            kind='sole' if sole else 'grip' if grip else 'other';peaks[kind]=max(peaks[kind],-float(contact.dist))
            if contact.dist<(-.001 if sole else -.00025 if grip else -.00002) and len(violations)<20:
                violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
            mujoco.mj_contactForce(m,d,int(ci),force)
            if grip:
                for b in fingers.intersection(bodies):loads[b]+=max(0.,float(force[0]))
            elif tool_touch and len(bodies&tool)==1 and force[0]>.05:
                foreign=True
                if len(foreign_contacts)<20:foreign_contacts.append(dict(time_s=float(d.time),parts=parts,force_n=float(force[0])))
        if min(loads.values())>.1 and not foreign:held_seconds+=dt
        peaks['finger_force']=max(peaks['finger_force'],max(loads.values()))
        wrist=d.body('right_wrist_yaw_link');current=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
        peaks['tool_wrist_drift']=max(peaks['tool_wrist_drift'],float(np.linalg.norm(current-relative)))
        peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],float(root[2]-d.qpos[2]))
        peak_velocity=np.maximum(peak_velocity,abs(d.qvel[va]));peak_effort=np.maximum(peak_effort,abs(d.ctrl))
        external|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
    if arm_camera is not None:arm_camera.close()
    motors=[dict(joint=n,maximum_velocity_rad_s=float(peak_velocity[i]),velocity_limit_rad_s=float(limits[n]['velocity']),
        maximum_effort_nm=float(peak_effort[i]),effort_limit_nm=float(limits[n]['effort'])) for i,n in enumerate(joint_names)]
    checks=dict(source_completed=r['passed_development_diagnostic'],exact_position_replay=qerror<1e-9,
        exact_velocity_replay=verror<1e-8,native_sensor_replay=sensor_error<1e-8,
        all_states_compared=compared==len(z['samples'])==len(s['time_s']),
        continuous_physics_clock=abs(d.time-len(z['motor_controls'])*dt)<1e-8,
        held_three_fingers=held_seconds>=.9*float(d.time),passive_tool_retained=peaks['tool_wrist_drift']<=.003,
        no_unintended_tool_support=not foreign_contacts,contact_bounds=not violations,
        finger_forces=peaks['finger_force']<=4.,joint_limits=peaks['joint']<=.001,
        source_motor_limits=all(v['maximum_velocity_rad_s']<=v['velocity_limit_rad_s']+1e-8 and v['maximum_effort_nm']<=v['effort_limit_nm']+1e-8 for v in motors),
        body_stable=peaks['tilt']<=.2 and peaks['drop']<=.05,no_external_forces=not external,
        no_numerical_warning=not np.any(d.warning.number))
    if c.get('minimum_retreat_m',0.)>0.:
        checks['commanded_retreat_achieved']=-float(np.dot(d.qpos[:2]-root[:2],c['initial_horizontal_heading']))>=c['minimum_retreat_m']
    if c.get('station_route'):
        feet=np.mean([d.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0)
        checks['station_goal_reached']=bool(np.linalg.norm(feet-c['station_route'][-1]['goal_xy_m'])<.02)
        def yaw(q):return float(np.arctan2(2*(q[0]*q[3]+q[1]*q[2]),1-2*(q[2]*q[2]+q[3]*q[3])))
        target=yaw(z['initial_qpos'][3:7])+sum(s['relative_yaw_rad'] for s in c['station_route'] if s['kind']=='turn')
        heading_error=abs(np.arctan2(np.sin(yaw(d.qpos[3:7])-target),np.cos(yaw(d.qpos[3:7])-target)))
        checks['final_heading']=bool(heading_error<.02)
        checks['settled_after_route']=bool(np.linalg.norm(d.qvel[:6])<.03)
        if localization_verified:
            checks['native_station_localization_inputs']=True
    if c.get('groot_waypoints'):
        assert c['groot_route_request_sha256']==sha(run/'groot_route_request.json')
        assert r['navigation_record_sha256']==sha(run/'navigation_record.json')
        record=json.loads((run/'navigation_record.json').read_text())
        goal=c['groot_waypoints'][-1]
        w,x,y,zq=d.qpos[3:7]
        yaw_value=float(np.arctan2(2*(w*zq+x*y),1-2*(y*y+zq*zq)))
        heading_error=abs(np.arctan2(np.sin(yaw_value-goal['yaw_rad']),np.cos(yaw_value-goal['yaw_rad'])))
        checks['coarse_root_goal_reached']=np.linalg.norm(d.qpos[:2]-goal['xy_m'])<c['coarse_root_goal_tolerance_m']
        checks['coarse_final_heading']=heading_error<c['coarse_final_heading_tolerance_rad']
        checks['all_coarse_waypoints_recorded']=record['finished'] and [event['index'] for event in record['events']]==list(range(len(c['groot_waypoints'])))
        checks['settled_after_route']=np.linalg.norm(d.qvel[:2])<c['final_horizontal_speed_limit_m_s'] and abs(d.qvel[5])<c['final_yaw_rate_limit_rad_s']
    arm_metrics=None
    if c.get('arm_inspection'):
        from scipy.spatial.transform import Rotation
        request=c['arm_inspection'];wrist=d.site('right_wrist_reference')
        position_error=float(np.linalg.norm(wrist.xpos-request['target_position_m']))
        rotation_error=float(np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@np.array(request['target_rotation']).T).as_rotvec()))
        assert r['arm_inspection']['tracking_sha256']==sha(run/'arm_tracking.npz')
        checks.update(arm_target_reached=position_error<request['final_position_tolerance_m'] and rotation_error<request['final_rotation_tolerance_rad'],
            complete_arm_duration=abs(d.time-request['duration_s'])<1e-8)
        arm_metrics=dict(final_position_error_m=position_error,final_rotation_error_rad=rotation_error)
        if request.get('native_map_feedback'):
            checks['native_arm_depth_replay']=arm_frame_index==len(arm_frames) and arm_depth_error==0.
            arm_metrics.update(camera_frames_compared=arm_frame_index,maximum_depth_error_m=arm_depth_error,
                camera_index_sha256=r['arm_inspection']['camera_index_sha256'])
        if request.get('whole_body_path'):
            height_error=abs(float(d.qpos[2])-request['target_root_height_m'])
            checks['working_stance_height']=height_error<request['root_height_tolerance_m']
            arm_metrics['root_height_error_m']=height_error
    checks={name:bool(value) for name,value in checks.items()}
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    result=dict(scope=__doc__,passed_independent_payload=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        native_steps=len(z['motor_controls']),states_compared=compared,simulated_seconds=float(d.time),
        maximum_q_error=qerror,maximum_v_error=verror,maximum_sensor_error=sensor_error,
        held_seconds=held_seconds,peaks=peaks,violations=violations,unintended_tool_contacts=foreign_contacts,
        root_translation_m=(d.qpos[:3]-root).tolist(),motor_limits=motors,
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_trace_sha256=sha(run/'trace.npz'),source_world_sha256=sha(run/'world.xml'),
        verifier_sha256=sha(out/Path(__file__).name),source_urdf_sha256=sha(source),
        controller_isolation_qualified=False,tool_acquisition_credited=False,qualified_complete_experiment=False)
    if arm_metrics is not None:result['arm_inspection']=arm_metrics
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(passed=result['passed_independent_payload'],checks=checks)),flush=True)
    raise SystemExit(0 if result['passed_independent_payload'] else 1)


if __name__=='__main__':main()
