"""Independently replay the retained-grasp rim experiment, including native sensors.

No controller or fixture outcome is reused as a physical success predicate.
This remains a development component; preceding pickup continuity and complete
experiment qualification are explicitly excluded.
"""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from observations import robot_joints
from verify_tool_grasp import recorded_camera_class

SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--diagnose-failed',action='store_true')
    a=parser.parse_args();run,out=a.run,a.output
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    if not r['passed_development_diagnostic'] and not a.diagnose_failed:
        raise ValueError('A failed development attempt cannot qualify; use explicit diagnosis only')
    for file,key in [('contract.json','contract_sha256'),('trace.npz','trace_sha256'),
                     ('sensors.npz','sensors_sha256'),('hand_feedback.npz','hand_feedback_sha256')]:
        assert sha(run/file)==r[key]
    assert sha(run/'world.xml')==c['world_sha256']
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest
    source=Path(c['source_run'])
    assert sha(source/'world.xml')==c['source_world_sha256']
    old_xml=ET.parse(source/'world.xml');new_xml=ET.parse(run/'world.xml')
    new_xml.find('option').set('timestep',old_xml.find('option').get('timestep'))
    if c.get('idle_reference_sleep_revision'):
        revision=c['idle_reference_sleep_revision']
        assert set(revision['bodies'])=={'pike_reference','pike_reference_cap'}
        assert revision['world_sha256']==c['world_sha256']
        for name in revision['bodies']:
            original=old_xml.find(f'.//body[@name="{name}"]');candidate=new_xml.find(f'.//body[@name="{name}"]')
            assert candidate.get('sleep')=='allowed'
            if original.get('sleep') is None:candidate.attrib.pop('sleep')
            else:candidate.set('sleep',original.get('sleep'))
    assert ET.tostring(old_xml.getroot())==ET.tostring(new_xml.getroot())
    assert sha(source/'trace.npz')==c['source_trace_sha256']
    with np.load(source/'trace.npz') as z:
        if c.get('source_is_unverified_approach_diagnostic'):
            source_review=json.loads((source/'review.json').read_text())
            assert source_review['passed_runtime_diagnostic'] and c['source_independent_sha256'] is None
            assert c['source_review_sha256']==sha(source/'review.json')
            previous=np.r_[source_review['simulated_seconds'],z['final_qpos'],z['final_qvel']]
        else:previous=z['samples'][-1]
    z=dict(np.load(run/'trace.npz'));s=dict(np.load(run/'sensors.npz'))
    with np.load(run/'hand_feedback.npz') as h:hand_samples=h['samples']
    out.mkdir(parents=True,exist_ok=False);(out/'source_snapshot').mkdir()
    for name in ['tool_cameras.py','sensor_rendering.py']:
        (out/'source_snapshot'/name).write_bytes((run/name).read_bytes())
    camera_class=recorded_camera_class(out,dict(camera_contract=dict(
        renderer_sha256=c['source_sha256']['tool_cameras.py'],
        depth_helper_sha256=c['source_sha256']['sensor_rendering.py'])))
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.neq==m.nmocap==m.nplugin==0 and m.opt.timestep==c['physics_timestep_s'] and m.opt.timestep in {.0002,.00005}
    stride=round(.001/m.opt.timestep)
    assert np.array_equal(z['initial_qpos'],c['initial_qpos']) and np.array_equal(z['initial_qvel'],c['initial_qvel'])
    initial_preserved=np.array_equal(z['initial_qpos'],previous[1:1+m.nq]) and np.array_equal(z['initial_qvel'],previous[1+m.nq:])
    d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel'];mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    cameras=camera_class(m)
    observed_return=c.get('observed_return')
    sample_camera=camera_class(m,height=720,width=1280) if observed_return else None
    if observed_return:
        assert observed_return['native_rgbd_mode']==[1280,720]
        assert sha(run/'sample_observations.json')==r['sample_observations_sha256']
        expected_sample_times=[v['time_s'] for v in json.loads((run/'sample_observations.json').read_text())]
        if observed_return.get('release_load_gate'):
            assert sha(run/'release_feedback.json')==r['release_feedback_sha256']
    else:expected_sample_times=[]
    sample_times=[];sample_rgb_error=sample_depth_error=0.
    assert sha(run/'initial_observation.npz')==c['initial_observation_sha256']
    with np.load(run/'initial_observation.npz') as raw:
        images=cameras.read(d)
        assert np.array_equal(images['head_rgb'],raw['head_rgb']) and np.array_equal(images['head_depth'],raw['head_depth'])
    frames=json.loads((run/'camera_frames/index.json').read_text())
    assert sha(run/'camera_frames/index.json')==r['camera_index_sha256']
    expected_times=np.arange(.5,len(z['motor_controls'])*m.opt.timestep-1e-8,.5)
    frame_clock=len(frames)==len(expected_times) and np.allclose([f['time_s'] for f in frames],expected_times,atol=1e-8,rtol=0.)
    def tree(name):
        bodies={m.body(name).id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in bodies:bodies.add(b)
        return bodies
    robot=tree('pelvis');tool=tree('tweezer');coupon=m.body('optical_witness_white').id
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    relevant=np.isin(m.geom_bodyid,list(robot|tool|{coupon}))
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(p['geom']).id for p in imported['parts'] if p['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];va=m.jnt_dofadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    names=[m.joint(j).name for j in robot_joints(m)]
    motor_names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    right_names=[n for n in motor_names if n.startswith('right_hand_')]
    urdf=Path(__file__).parent/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    force=np.zeros(6);qerror=verror=sensor_error=hand_error=depth_error=0.;compared=frame_index=0
    peak_force=peak_penetration=peak_lift=peak_drift=joint_excess=tilt=drop=0.
    speed=np.zeros(m.nu);effort=np.zeros(m.nu);paint=[];violations=[];foreign=[]
    external=False;held_s=grip_s=supported_s=0.;dt=float(m.opt.timestep)
    initial_sample=d.body(coupon).xpos.copy();root=d.qpos[:3].copy()
    w=d.body('right_wrist_yaw_link');relative=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
    try:
        for step,u in enumerate(z['motor_controls']):
            current_hand=np.r_[d.time,[d.sensor(n+'_encoder').data[0] for n in right_names],[d.sensor(n+'_velocity').data[0] for n in right_names]]
            hand_error=max(hand_error,float(np.max(abs(current_hand-hand_samples[step]))))
            if step%stride==0:
                packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                for name,value in packet.items():sensor_error=max(sensor_error,float(np.max(abs(value-s[name][compared]))))
                if frame_index<len(frames) and abs(d.time-frames[frame_index]['time_s'])<1e-8:
                    frame=frames[frame_index];path=run/'camera_frames'/frame['file']
                    assert path.parent==run/'camera_frames' and sha(path)==frame['sha256']
                    with np.load(path) as raw:
                        recorded=raw['head_depth']
                        if 'sample_head_depth' in raw:
                            assert sample_camera is not None and 'sample_head_rgb' in raw
                            sample_images=sample_camera.read(d)
                            sample_rgb_error=max(sample_rgb_error,float(np.max(abs(sample_images['head_rgb'].astype(float)-raw['sample_head_rgb']))))
                            sample_depth_error=max(sample_depth_error,float(np.max(abs(sample_images['head_depth']-raw['sample_head_depth']))))
                            sample_times.append(float(d.time))
                    depth_error=max(depth_error,float(np.max(abs(cameras.read(d)['head_depth']-recorded))));frame_index+=1
            d.ctrl[:]=u;mujoco.mj_step(m,d)
            if step%stride==0:
                row=z['samples'][compared];assert abs(d.time-row[0])<1e-8
                qerror=max(qerror,float(np.max(abs(d.qpos-row[1:1+m.nq]))))
                verror=max(verror,float(np.max(abs(d.qvel-row[1+m.nq:]))));compared+=1
            loads={b:0. for b in fingers};support=False;tool_contact=False
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];gs=list(map(int,contact.geom));bs=set(map(int,m.geom_bodyid[gs]));ns=[m.geom(g).name for g in gs]
                mujoco.mj_contactForce(m,d,int(ci),force)
                grip=bool(tool&bs and fingers&bs)
                sole=bool(floors&set(gs)) and any('ankle_roll_link_collision' in n for n in ns)
                if contact.dist<(-.001 if sole else -.00025 if grip else -.00002) and len(violations)<20:
                    violations.append(dict(time_s=float(d.time),parts=ns,depth_m=-float(contact.dist)))
                if grip:
                    for b in fingers&bs:loads[b]+=max(0.,float(force[0]))
                if coupon in bs:
                    peak_penetration=max(peak_penetration,-float(contact.dist))
                    if bool((robot|tool)&bs) and any(n.startswith('optical_paint_coat') for n in ns) and len(paint)<20:
                        paint.append(dict(time_s=float(d.time),parts=ns))
                    if force[0]>.001:
                        tool_contact|=bool(tool&bs);support|=bool(bs-{coupon}-tool)
                if tool&bs and not grip and len(tool&bs)==1 and coupon not in bs and force[0]>.05 and len(foreign)<20:
                    foreign.append(dict(time_s=float(d.time),parts=ns,force_n=float(force[0])))
            if min(loads.values())>.1:grip_s+=dt
            peak_force=max(peak_force,max(loads.values()))
            lift=float(d.body(coupon).xpos[2]-initial_sample[2]);peak_lift=max(peak_lift,lift)
            if tool_contact and not support and lift>.005:held_s+=dt
            if d.time>c['schedule_s']['end']-1. and support and not tool_contact:supported_s+=dt
            w=d.body('right_wrist_yaw_link');rel=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
            peak_drift=max(peak_drift,float(np.linalg.norm(rel-relative)))
            joint_excess=max(joint_excess,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
            tilt=max(tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))));drop=max(drop,float(root[2]-d.qpos[2]))
            speed=np.maximum(speed,abs(d.qvel[va]));effort=np.maximum(effort,abs(d.ctrl))
            external|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
            if step%25000==0:print(json.dumps(dict(time_s=float(d.time),qerror=qerror,verror=verror)),flush=True)
    finally:
        cameras.close()
        if sample_camera is not None:sample_camera.close()
    displacement=float(np.linalg.norm(d.body(coupon).xpos-initial_sample))
    checks=dict(runtime_completed=r['passed_development_diagnostic'],entire_initial_state_retained=bool(initial_preserved),
        exact_position_replay=qerror<1e-9,exact_velocity_replay=verror<1e-8,native_robot_sensor_replay=sensor_error<1e-8,
        native_hand_sensor_replay=hand_error<1e-8,native_camera_replay=bool(frame_clock and frame_index==len(frames) and depth_error==0.),
        all_states_compared=compared==len(z['samples'])==len(s['time_s']) and len(hand_samples)==len(z['motor_controls']),
        full_duration=abs(d.time-c['schedule_s']['end'])<1e-8,no_numerical_warning=not np.any(d.warning.number),
        three_finger_retention=grip_s>=.9*d.time,tool_slip_bound=peak_drift<=.003,
        copper_lift=peak_lift>.005,unsupported_tool_hold=held_s>=1.,returned_to_support=supported_s>=.5,
        return_position=displacement<.001,paint_untouched=not paint,contact_bounds=not violations,
        no_unintended_tool_support=not foreign,finger_force_bound=peak_force<=4.,joint_bounds=joint_excess<=.001,
        body_stable=tilt<=.2 and drop<=.05,no_external_forces=not external,
        final_state_replayed=bool(np.allclose(d.qpos,z['final_qpos'],atol=1e-9,rtol=0.) and np.allclose(d.qvel,z['final_qvel'],atol=1e-8,rtol=0.)),
        official_motor_limits=all(speed[i]<=float(limits[n]['velocity'])+1e-8 and effort[i]<=float(limits[n]['effort'])+1e-8 for i,n in enumerate(motor_names)))
    if observed_return:
        checks['native_held_sample_rgbd_replay']=bool(len(sample_times)>=2 and len(sample_times)==len(expected_sample_times)
            and np.allclose(sample_times,expected_sample_times,atol=1e-8,rtol=0.) and sample_rgb_error==sample_depth_error==0.)
        if observed_return.get('release_load_gate'):
            release=json.loads((run/'release_feedback.json').read_text());gate=observed_return['release_load_gate']
            checks['sensed_release_gate_recorded']=len(release)==1 and release[0]['maximum_load_error_n']<=gate['maximum_load_error_n'] and release[0]['time_s']-release[0]['stable_since_s']>=gate['stable_seconds']-1e-8
        if observed_return.get('grasp_load_gate'):
            assert sha(run/'grasp_feedback.json')==r['grasp_feedback_sha256']
            grasp=json.loads((run/'grasp_feedback.json').read_text());gate=observed_return['grasp_load_gate']
            checks['sensed_grasp_gate_recorded']=len(grasp)==1 and grasp[0]['maximum_load_error_n']<=gate['maximum_load_error_n'] and grasp[0]['time_s']-grasp[0]['stable_since_s']>=gate['stable_seconds']-1e-8 and gate['earliest_s']<=grasp[0]['lift_start_s']<=gate['deadline_s']+.0011
    result=dict(scope=__doc__,passed_independent_retained_specimen=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        source_review_sha256=sha(run/'review.json'),source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_world_sha256=sha(run/'world.xml'),verifier_sha256=hashlib.sha256(SOURCE_BYTES).hexdigest(),
        official_motor_source_sha256=sha(urdf),
        maximum_qpos_error=qerror,maximum_qvel_error=verror,maximum_sensor_error=sensor_error,maximum_hand_sensor_error=hand_error,
        maximum_depth_error=depth_error,compared_camera_frames=frame_index,maximum_finger_force_n=peak_force,
        compared_sample_rgbd_frames=len(sample_times),maximum_sample_rgb_error=sample_rgb_error,maximum_sample_depth_error=sample_depth_error,
        maximum_coupon_penetration_m=peak_penetration,maximum_coupon_lift_m=peak_lift,
        unsupported_tool_hold_s=held_s,three_finger_hold_s=grip_s,final_support_s=supported_s,
        final_sample_displacement_m=displacement,paint_contacts=paint,contact_violations=violations,foreign_contacts=foreign,
        complete_demo_qualified=False,preceding_continuity_credited=False)
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed_independent_retained_specimen'],checks=result['checks'])),flush=True)
    raise SystemExit(0 if result['passed_independent_retained_specimen'] else 1)


if __name__=='__main__':main()
