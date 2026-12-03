"""Replay a continuous work/hover/sample suffix from its recorded initialization.

This verifies only the initialized suffix. No preceding pickup continuity,
second fresh experiment, or complete-paper qualification is transferred.
"""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from observations import robot_joints
from tool_contact_guard import ToolContactGuard
from verify_tool_grasp import recorded_camera_class

SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path);parser.add_argument('output',type=Path);a=parser.parse_args()
    run,out=a.run,a.output;c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['passed_runtime_diagnostic'] and c['retained_cycle_enabled']
    for name,key in [('contract.json','contract_sha256'),('trace.npz','trace_sha256'),
                     ('sensors.npz','sensors_sha256'),('events.json','events_sha256'),
                     ('camera_frames/index.json','camera_index_sha256'),
                     ('physics_period_transitions.json','physics_period_transitions_sha256')]:
        assert sha(run/name)==r[key],name
    assert sha(run/'world.xml')==c['world_sha256']
    source=Path(c['source_run']);sc=json.loads((source/'contract.json').read_text())
    sr=json.loads((source/'result.json').read_text())
    assert sha(source/'result.json')==c['source_result_sha256'] and sr['failure'] is None
    assert sha(source/'trace.npz')==sr['trace_sha256']==c['source_trace_sha256']
    old=ET.parse(source/'world.xml');new=ET.parse(run/'world.xml')
    if c.get('native_idle_reference_sleep_revision'):
        revision=c['native_idle_reference_sleep_revision']
        assert revision['bodies']==['pike_reference','pike_reference_cap']
        assert revision['source_world_sha256']==sha(source/'world.xml') and revision['world_sha256']==c['world_sha256']
        for name in revision['bodies']:
            before=old.find(".//body[@name='"+name+"']");after=new.find(".//body[@name='"+name+"']")
            assert after.get('sleep')=='allowed'
            if before.get('sleep') is None:after.attrib.pop('sleep')
            else:after.set('sleep',before.get('sleep'))
    assert ET.tostring(old.getroot())==ET.tostring(new.getroot())
    with np.load(run/'trace.npz') as z:trace={k:z[k] for k in z.files}
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with zipfile.ZipFile(source/'trace.npz') as z:
        times=rows(z,'time');index=len(times)-1
        assert abs(times[index]-c['source_state_time_s'])<1e-8
        assert np.array_equal(trace['initial_qpos'],rows(z,'qpos',index,index+1)[0])
        assert np.array_equal(trace['initial_qvel'],rows(z,'qvel',index,index+1)[0])
        assert np.array_equal(trace['initial_torque'],rows(z,'ctrl',index,index+1)[0])
    transitions=json.loads((run/'physics_period_transitions.json').read_text())
    assert len(transitions)==1
    transition=transitions[0];start=transition['time_s']
    assert transition['selected_s'] in {.00005,transition['previous_s']} and not transition['physical_state_reset']
    events=json.loads((run/'events.json').read_text())
    handoffs=[e for e in events if e.get('kind')=='sensor_based_sample_cycle_handoff']
    assert len(handoffs)==1 and abs(handoffs[0]['time_s']-start)<1e-8
    assert handoffs[0]['request']==c['request']['retained_cycle']
    out.mkdir(parents=True,exist_ok=False);(out/'source_snapshot').mkdir()
    for name in ['tool_cameras.py','sensor_rendering.py']:
        assert sha(run/name)==c['source_sha256'][name]
        (out/'source_snapshot'/name).write_bytes((run/name).read_bytes())
    camera_class=recorded_camera_class(out,dict(camera_contract=dict(renderer_sha256=c['source_sha256']['tool_cameras.py'],depth_helper_sha256=c['source_sha256']['sensor_rendering.py'])))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.neq==m.nmocap==m.nplugin==0
    actuation=None;motor_ids=np.arange(m.nu);device_idle=True
    if c.get('laboratory_actuation'):
        from laboratory_actuation import LaboratoryActuation
        assert c['laboratory_actuation']['device_mode']=='idle_only'
        assert sha(run/'laboratory_actuation.py')==c['laboratory_actuation']['source_sha256']
        public=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
        assert sha(source/'controller_model/world.xml')==c['public_model_sha256']
        actuation=LaboratoryActuation(m,public,vacuum_contact=True);motor_ids=actuation.motor_ids
        assert motor_ids.tolist()==c['laboratory_actuation']['robot_motor_ids']
        assert actuation.device_ids==c['laboratory_actuation']['device_contact_channels']
    else:assert m.nu==43
    d.qpos[:]=trace['initial_qpos'];d.qvel[:]=trace['initial_qvel'];mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    cameras=camera_class(m);sample_camera=camera_class(m,height=720,width=1280)
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;sample_times=[]
    qi=si=0;qerr=verr=serr=derr=rgb_error=sample_depth_error=0.
    joint_names=[m.joint(j).name for j in robot_joints(m)]
    imported=json.loads((source/'laboratory_import.json').read_text())
    guard=ToolContactGuard(m,dict(sc,retained_specimen_contract={'guard_only':True}),imported)
    relevant=np.isin(m.geom_bodyid,list(guard.tool|{guard.coupon}));force=np.zeros(6)
    initial_sample=d.body(guard.coupon).xpos.copy();w=d.body('right_wrist_yaw_link')
    relative=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
    peak_lift=held=final_support=grip_time=peak_force=peak_slip=joint_excess=tilt=drop=0.
    external=False;violations=[];foreign=[]
    motor_joints=m.actuator_trnid[motor_ids,0]
    qa=m.jnt_qposadr[motor_joints];va=m.jnt_dofadr[motor_joints];ranges=m.jnt_range[motor_joints]
    speed=np.zeros(len(motor_ids));effort=np.zeros(len(motor_ids))
    def compare_packet():
        nonlocal si,fi,serr,derr,rgb_error,sample_depth_error
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in joint_names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in joint_names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for key,value in packet.items():serr=max(serr,float(np.max(abs(value-sensors[key][si]))))
        if fi<len(frames) and abs(frames[fi]['time_s']-d.time)<1e-8:
            frame=frames[fi];path=run/'camera_frames'/frame['file'];assert path.parent==run/'camera_frames' and sha(path)==frame['sha256']
            with np.load(path) as z:
                derr=max(derr,float(np.max(abs(cameras.read(d)['head_depth']-z['head_depth']))))
                if 'sample_head_depth' in z:
                    images=sample_camera.read(d);sample_times.append(float(d.time))
                    sample_depth_error=max(sample_depth_error,float(np.max(abs(images['head_depth']-z['sample_head_depth']))))
                    rgb_error=max(rgb_error,float(np.max(abs(images['head_rgb'].astype(float)-z['sample_head_rgb']))))
            fi+=1
        si+=1
    try:
        for step,u in enumerate(trace['motor_controls']):
            if step==transition['native_step']:
                assert abs(d.time-start)<1e-8 and abs(m.opt.timestep-transition['previous_s'])<1e-12
                m.opt.timestep=transition['selected_s']
            control=si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8
            if control:compare_packet()
            before=float(d.time);d.ctrl[:]=u;mujoco.mj_step(m,d)
            if actuation is not None:device_idle &= all(u[i]==0. for i in actuation.device_ids.values())
            if control:
                row=trace['samples'][qi];assert abs(row[0]-d.time)<1e-8
                qerr=max(qerr,float(np.max(abs(d.qpos-row[1:1+m.nq]))));verr=max(verr,float(np.max(abs(d.qvel-row[1+m.nq:]))));qi+=1
            violation=guard.first_violation(d,before)
            if violation and len(violations)<10:violations.append(violation)
            loads={b:0. for b in guard.allowed};supported=touched=False
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];bodies=list(map(int,m.geom_bodyid[contact.geom]));bs=set(bodies)
                mujoco.mj_contactForce(m,d,int(ci),force)
                if sum(b in guard.tool for b in bodies)==1:
                    for b in bs&guard.allowed:loads[b]+=max(0.,float(force[0]))
                    if not bs&guard.allowed and guard.coupon not in bs and force[0]>.05 and len(foreign)<10:
                        foreign.append(dict(time_s=before,geoms=[m.geom(int(g)).name for g in contact.geom],force_n=float(force[0])))
                if guard.coupon in bs and force[0]>.001:
                    touched|=bool(bs&guard.tool);supported|=bool(bs-{guard.coupon}-guard.tool)
            peak_force=max(peak_force,max(loads.values()))
            if min(loads.values())>.1:grip_time+=m.opt.timestep
            if before>=start-1e-8:
                lift=float(d.body(guard.coupon).xpos[2]-initial_sample[2]);peak_lift=max(peak_lift,lift)
                if lift>.005 and touched and not supported:held+=m.opt.timestep
                if before>=r['simulated_seconds']-1.-1e-8 and supported and not touched:final_support+=m.opt.timestep
            w=d.body('right_wrist_yaw_link');now=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
            peak_slip=max(peak_slip,float(np.linalg.norm(now-relative)))
            joint_excess=max(joint_excess,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
            speed=np.maximum(speed,abs(d.qvel[va]));effort=np.maximum(effort,abs(d.ctrl[motor_ids]))
            tilt=max(tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))));drop=max(drop,float(trace['initial_qpos'][2]-d.qpos[2]))
            external|=bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied))
            if step%100000==0:print(json.dumps(dict(time_s=float(d.time),maximum_q_error=qerr,maximum_v_error=verr)),flush=True)
        if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare_packet()
    finally:cameras.close();sample_camera.close()
    urdf=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    observed=[e for e in events if e.get('kind')=='sensor_based_held_sample_observation']
    displacement=float(np.linalg.norm(d.body(guard.coupon).xpos-initial_sample))
    checks=dict(runtime_complete=r['failure'] is None,initial_source_state_preserved=True,only_robot_actuators=all(int(m.jnt_bodyid[j]) in guard.robot for j in motor_joints),
        exact_position_replay=qerr<1e-9,exact_velocity_replay=verr<1e-8,all_states_replayed=qi==len(trace['samples']),
        final_state_replayed=np.allclose(d.qpos,trace['final_qpos'],rtol=0.,atol=1e-9) and np.allclose(d.qvel,trace['final_qvel'],rtol=0.,atol=1e-8),
        all_sensors_replayed=si==len(sensors['time_s']) and serr<1e-8,all_map_frames_replayed=fi==len(frames) and derr==0.,
        held_sample_rgbd_replayed=len(sample_times)==len(observed)>=2 and np.allclose(sample_times,[e['time_s'] for e in observed],rtol=0.,atol=1e-8) and rgb_error==sample_depth_error==0.,
        duration=abs(d.time-r['simulated_seconds'])<1e-8,contact_and_coating_bounds=not violations,no_foreign_support=not foreign,
        three_finger_retention=grip_time>=.9*d.time,tool_slip=peak_slip<=.003,finger_load=peak_force<=4.,
        joint_limits=joint_excess<=.001,body_stability=tilt<=.2 and drop<=.05,no_external_forces=not external,
        no_numerical_warning=not np.any(d.warning.number),sample_lift=peak_lift>.005,unsupported_hold=held>=1.,
        released_on_support=final_support>=.5,return_position=displacement<.001,
        official_motor_limits=all(speed[i]<=float(limits[m.joint(int(j)).name]['velocity'])+1e-8 and effort[i]<=float(limits[m.joint(int(j)).name]['effort'])+1e-8 for i,j in enumerate(motor_joints)))
    if actuation is not None:
        checks['only_robot_motor_commands']=checks.pop('only_robot_actuators')
        checks['unused_vacuum_channel_stays_off']=bool(device_idle)
    for kind,bound,stable in [('grasp',.08,.3),('release',.04,.5)]:
        if kind=='grasp' and not c['request']['retained_cycle'].get('load_gated_lift'):continue
        marks=[e for e in events if e.get('kind')=='sensor_based_'+kind+'_feedback']
        checks[kind+'_sensed_gate']=len(marks)==1 and marks[0]['maximum_load_error_n']<=bound and marks[0]['time_s']-start-marks[0]['stable_since_s']>=stable-1e-8 and marks[0]['native_contact_input'] is False
    result=dict(scope=__doc__,passed_independent_fresh_sample_suffix=all(checks.values()),checks={k:bool(v) for k,v in checks.items()},
        source_review_sha256=sha(run/'review.json'),source_trace_sha256=r['trace_sha256'],source_world_sha256=c['world_sha256'],
        source_contract_sha256=r['contract_sha256'],verifier_sha256=hashlib.sha256(SOURCE_BYTES).hexdigest(),
        maximum_qpos_error=qerr,maximum_qvel_error=verr,maximum_sensor_error=serr,maximum_depth_error=derr,
        maximum_finger_force_n=peak_force,maximum_tool_slip_m=peak_slip,maximum_coupon_lift_m=peak_lift,
        unsupported_hold_s=held,final_support_s=final_support,return_displacement_m=displacement,
        contact_violations=violations,foreign_contacts=foreign,preceding_continuity_credited=False,complete_demo_qualified=False)
    if actuation is not None:
        result['laboratory_actuation']=dict(actuation.describe(),device_mode='idle_only',
            helper_sha256=sha(Path(__file__).with_name('laboratory_actuation.py')))
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES);(out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed_independent_fresh_sample_suffix'],checks=result['checks'])),flush=True)
    raise SystemExit(0 if result['passed_independent_fresh_sample_suffix'] else 1)


if __name__=='__main__':main()
