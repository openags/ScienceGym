"""Independently replay one uninterrupted cover/reference motor trajectory."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process_adapter import NativeInstrumentAdapter,Setup
from ftir_process import FTIRProcedureAudit

HERE=Path(__file__).resolve().parent
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in [Path(__file__).name,'ftir_mount_audit.py','ftir_process_adapter.py','ftir_process.py']}


def verify_run(run, out, on_verified_state=None):
    """Replay from the sole initial state, optionally continue the same plant.

    The callback is only invoked after all independent checks pass. It receives
    the live plant reached by native integration, never an imported end pose.
    This is a motor-replay prefix, not a new closed-loop policy execution.
    """
    run,out=Path(run).resolve(),Path(out).resolve();c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    rc=json.loads((run/'reference_contract.json').read_text())
    assert c['world_sha256']==sha(run/'world.xml') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['contract_sha256']==sha(run/'contract.json') and c['source_reference_contract_sha256']==sha(run/'reference_contract.json')
    assert c['plant_initializations']==1 and c['plant_resets_after_initialization']==0
    assert c.get('physical_model_changes_after_initialization',c.get('model_changes_after_initialization'))==0
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest
    background_mode=bool(c.get('background_continuation'))
    station_sensors=None;station_compared=0;station_sensor_error=0.;station_record=None
    return_mode=bool(c.get('return_route'))
    recovery_mode=bool(c.get('reference_recovery_continuation'))
    if recovery_mode:
        assert return_mode
        assert c['reference_recovery_review_sha256']==sha(run/'reference_recovery.json')
        for name,digest in c['recovery_source_sha256'].items():assert sha(run/'recovery_source'/name)==digest
    return_sensors=None;return_compared=0;return_sensor_error=0.
    return_error=return_root_error=None;previous_phase_name=None
    if return_mode:
        assert background_mode
        for stem in ['return_sensors','return_controller_record']:
            extension='.npz' if stem=='return_sensors' else '.json'
            assert r[stem+'_sha256']==sha(run/(stem+extension))
        for name,digest in c['continuation_source_sha256'].items():
            assert sha(run/'continuation_source'/name)==digest
        assert c['prefix_independent_review_sha256']==sha(run/'prefix_replay/review.json')
        prefix=json.loads((run/'prefix_replay/review.json').read_text())
        assert prefix['passed_independent_cover_reference']
        assert prefix['source_contract_sha256']==c['prefix_contract_sha256']
        assert prefix['source_trace_sha256']==c['prefix_trace_sha256']
        return_sensors=dict(np.load(run/'return_sensors.npz'))
    if background_mode:
        for stem in ['station_sensors','station_controller_record','camera_manifest']:
            extension='.npz' if stem=='station_sensors' else '.json'
            assert r[stem+'_sha256']==sha(run/(stem+extension))
        for field,file in [('source_walk_bridge_review_sha256','walk_bridge_review.json'),
                           ('source_station_route_contract_sha256','station_route_contract.json'),
                           ('key_setup_template_sha256','key_setup_template.json'),
                           ('exterior_prior_sha256','ftir_exterior_prior.npz')]:assert c[field]==sha(run/file)
        station_sensors=dict(np.load(run/'station_sensors.npz'))
        station_record=json.loads((run/'station_controller_record.json').read_text())
        camera_manifest=json.loads((run/'camera_manifest.json').read_text())
        for frame in camera_manifest:assert frame['sha256']==sha(run/frame['file'])
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==43 and m.neq==0 and m.nplugin==0
    if c.get('slider_friction_response_candidate'):
        revision=c['slider_friction_response_candidate']
        assert revision['review_sha256']==sha(run/'slider_retention_review.json')
        retention=json.loads((run/'slider_retention_review.json').read_text())
        assert retention['passed_passive_retention'] and retention['source_world_sha256']==c['source_world_sha256']
        dof=int(m.joint('nicolet_door_slide').dofadr[0])
        assert np.array_equal(m.dof_solref[dof],[.002,1.])
        assert np.array_equal(m.dof_solimp[dof],[.9999,.9999,.0001,.5,2.])
        assert m.dof_frictionloss[dof]==float(revision['source_attributes']['frictionloss'])
    z=dict(np.load(run/'trace.npz'));samples=z['samples'];controls=z['motor_controls']
    d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel'];mujoco.mj_forward(m,d)
    assert np.array_equal(d.qpos,c['initial_qpos']) and np.array_equal(d.qvel,c['initial_qvel'])
    ref=m.body('pike_reference').id;cup=m.body('pike_reference_cap').id;start=d.body(ref).xpos.copy();root_z=float(d.qpos[2])
    robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    robot_geom=np.isin(m.geom_bodyid,list(robot));relevant=robot_geom|(m.geom_bodyid==ref)
    fingers={m.body(n).id for n in c['reference_finger_bodies']};opening_fingers={m.body(n).id for n in c['opening_finger_bodies']}
    opening_parts={m.geom(n).id for n in c['opening_intended_parts']}
    closing_mode=c.get('reference_cycle')=='install_then_close'
    closing_fingers={m.body(n).id for n in c.get('closing_finger_bodies',[])}
    closing_parts={m.geom(n).id for n in c.get('closing_intended_parts',[])}
    if closing_mode:
        assert c['source_closing_contract_sha256']==sha(run/'closing_contract.json')
        assert c['source_closing_bridge_review_sha256']==sha(run/'closing_bridge_review.json')
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    source=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(source).getroot().findall('joint') if j.find('limit') is not None}
    joint_names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]];qa=m.jnt_qposadr[m.actuator_trnid[:,0]];va=m.jnt_dofadr[m.actuator_trnid[:,0]]
    peak_speed=np.zeros(m.nu);peak_effort=np.zeros(m.nu);maximum_q_error=maximum_v_error=0.;compared=0
    maximum_joint_excess=maximum_tilt=maximum_drop=maximum_finger_force=maximum_cover_force=0.
    contacts=[];optical=[];force=np.zeros(6);external=False;mount_tail=[];cup_tail=[];hold=return_hold=0.
    cover_opened=0.;cover_retained=True;cover_closed_retained=True;phase_match=True;mount=NativeMountAudit(m)
    installed_tail=[];process=adapter=setup=None
    if c.get('device_process_enabled'):
        assert c['prepared_setup_review_sha256']==sha(run/'prepared_setup_review.json')
        prepared=json.loads((run/'prepared_setup_review.json').read_text())
        assert prepared['passed_prepared_initial_conditions'] and all(prepared['checks'].values())
        assert prepared['scene_sha256']['world.xml']==c['source_world_sha256']
        setup=Setup(**prepared['setup']);adapter=NativeInstrumentAdapter(m);process=FTIRProcedureAudit()
    base_dt=float(m.opt.timestep);reference_begin=c['phases'][2]['begin_s']
    windows=c.get('numerical_timestep_schedule',[]);elapsed_us=0
    timesteps=z.get('native_timestep_s',np.full(len(controls),base_dt))
    assert len(timesteps)==len(controls)
    mujoco.mju_threadpool(d,4)
    for step,u in enumerate(controls):
        dt=base_dt
        for window in windows:
            if window['begin_us']<=elapsed_us<window['end_us']:dt=window['timestep_s']
        assert timesteps[step]==dt and dt<=base_dt and abs(round(.001/dt)*dt-.001)<1e-12
        m.opt.timestep=dt
        time_s=float(d.time)
        phase=next(i for i in reversed(range(len(c['phases']))) if elapsed_us>=round(c['phases'][i]['begin_s']*1e6))
        control_tick=elapsed_us%1000==0;audit_tick=elapsed_us%5000==0;public_tick=elapsed_us%5000000==0
        phase_name=c['phases'][phase]['name']
        if return_mode and previous_phase_name=='return_walk' and phase_name!='return_walk':
            feet=np.array([d.site(s+'_sole').xpos for s in ['left','right']])
            return_error=float(np.linalg.norm(feet[:,:2].mean(0)-c['return_route'][-1]['goal_xy_m']))
            return_root_error=float(np.linalg.norm(d.qpos[:2]-c['return_route'][-1]['root_goal_xy_m']))
        previous_phase_name=phase_name
        if background_mode and phase_name=='station_keys' and control_tick:
            names=c['station_sensor_joint_order']
            native=dict(absolute_time_s=time_s,time_s=time_s-c['phases'][phase]['begin_s'],
                joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            for name,value in native.items():
                station_sensor_error=max(station_sensor_error,float(np.max(abs(value-station_sensors[name][station_compared]))))
            station_compared+=1
        if return_mode and phase_name=='return_walk' and control_tick:
            sensor_names=c['return_sensor_joint_order']
            native=dict(absolute_time_s=time_s,time_s=time_s-c['return_controller_time_origin_s'],
                joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in sensor_names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in sensor_names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            for name,value in native.items():
                return_sensor_error=max(return_sensor_error,float(np.max(abs(value-return_sensors[name][return_compared]))))
            return_compared+=1
        d.ctrl[:]=u;mujoco.mj_step(m,d)
        elapsed_us+=round(dt*1e6)
        if control_tick:
            if compared>=len(samples):raise ValueError('Trace lacks a saved control-tick state')
            row=samples[compared]
            assert abs(row[0]-d.time)<1e-8
            maximum_q_error=max(maximum_q_error,float(np.max(abs(row[1:1+m.nq]-d.qpos))))
            maximum_v_error=max(maximum_v_error,float(np.max(abs(row[1+m.nq:]-d.qvel))))
            phase_match&=int(z['phase'][compared])==phase;compared+=1
        held=supported=False;loads={b:0. for b in fingers};cover_load=0.
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));bs=set(map(int,m.geom_bodyid[g]));names=[m.geom(x).name for x in g]
            mujoco.mj_contactForce(m,d,int(ci),force)
            if ref in bs and force[0]>.001:
                held|=bool(fingers.intersection(bs));supported|=cup in bs
                if 'pike_reference_optical_face' in names:optical.append(float(d.time))
                for b in fingers.intersection(bs):loads[b]+=float(force[0])
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in names)
            cover_touch=phase_name in ['open','reopen'] and bool(opening_parts.intersection(g)) and bool(opening_fingers.intersection(bs))
            cover_touch|=closing_mode and phase==4 and bool(closing_parts.intersection(g)) and bool(closing_fingers.intersection(bs))
            ref_touch=phase_name in ['reference','retrieve_reference'] and 'pike_reference_holder' in names and bool(fingers.intersection(bs))
            active=int(z['active_key'][step]) if background_mode else -1
            assert -1<=active<4 and (active<0 or phase_name=='station_keys')
            key_touch=active>=0 and bs=={m.body('right_hand_index_1_link').id,m.body('nicolet_key_'+str(active)).id}
            bound=.001 if sole else .00025 if cover_touch or ref_touch or key_touch else .00002
            if contact.dist<-bound and len(contacts)<20:contacts.append(dict(time_s=float(d.time),parts=names,depth_m=-float(contact.dist)))
            if cover_touch:cover_load+=max(0.,float(force[0]))
        maximum_finger_force=max(maximum_finger_force,max(loads.values()));maximum_cover_force=max(maximum_cover_force,cover_load)
        peak_speed=np.maximum(peak_speed,abs(d.qvel[va]));peak_effort=np.maximum(peak_effort,abs(u))
        ranges=m.jnt_range[m.actuator_trnid[:,0]]
        maximum_joint_excess=max(maximum_joint_excess,float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        maximum_tilt=max(maximum_tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        maximum_drop=max(maximum_drop,root_z-float(d.qpos[2]));external|=bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied))
        angle=float(d.joint('nicolet_cover_hinge').qpos[0]);cover_opened=max(cover_opened,-angle)
        if phase_name in ['handoff','reference','close_handoff','retrieval_handoff','retrieve_reference']:cover_retained&=angle<=-.95
        if phase_name in ['walk_handoff','station_keys','return_walk']:
            cover_closed_retained&=(abs(angle)<.01 and abs(float(d.joint('nicolet_door_slide').qpos[0]))<.001)
        local=time_s-reference_begin
        t=local if local<=4. else 4.+(local-4.)*2./rc['closing_duration_s'] if local<4.+rc['closing_duration_s'] else local-(rc['closing_duration_s']-2.)
        if audit_tick:
            observation=mount.observe(d)
            if process:process.update(adapter.observe(d,setup=setup,mount=observation))
            if phase==2 and rc['retreat_begin_s']+2.<t<rc['return_schedule']['reapproach_s']:
                mount_tail.append(observation.valid and observation.object_id=='pike_reference')
            if closing_mode and phase_name in ['close_handoff','close','walk_handoff','station_keys','return_walk',
                                              'reopen_handoff','reopen','retrieval_handoff']:
                installed_tail.append(observation.valid and observation.object_id=='pike_reference')
        if phase==2:
            if 7.<t<rc['settle_begin_s'] and held and not supported:hold+=dt
            if rc['return_schedule']['return_begin_s']+1.<t<rc['return_schedule']['cup_settle_s'] and held and not supported:return_hold+=dt
            if t>rc['return_schedule']['cup_retreat_s']+2.:cup_tail.append(supported and not held)
        if recovery_mode and phase_name=='retrieve_reference':
            local=time_s-c['phases'][phase]['begin_s']+c['retrieval_controller_time_origin_s']
            t=local-(rc['closing_duration_s']-2.)
            if rc['return_schedule']['return_begin_s']+1.<t<rc['return_schedule']['cup_settle_s'] and held and not supported:return_hold+=dt
            if t>rc['return_schedule']['cup_retreat_s']+2.:cup_tail.append(supported and not held)
        if public_tick:print(json.dumps(dict(time_s=float(d.time),maximum_q_error=maximum_q_error)),flush=True)
    motor_rows=[dict(joint=n,maximum_speed_rad_s=float(peak_speed[i]),speed_limit_rad_s=float(limits[n]['velocity']),
        maximum_effort_nm=float(peak_effort[i]),effort_limit_nm=float(limits[n]['effort'])) for i,n in enumerate(joint_names)]
    motor_ok=all(x['maximum_speed_rad_s']<=x['speed_limit_rad_s']+1e-8 and x['maximum_effort_nm']<=x['effort_limit_nm']+1e-8 for x in motor_rows)
    error=float(np.linalg.norm(d.body(ref).xpos-start))
    checks=dict(complete_execution=r['passed_development_diagnostic'] and abs(d.time-c['planned_duration_s'])<1e-8,
        all_saved_states_compared=compared==len(samples),exact_position_replay=maximum_q_error<1e-9,exact_velocity_replay=maximum_v_error<1e-8,
        continuous_phase_order=phase_match,cover_opened=cover_opened>=.9,cover_retained=cover_retained,
        native_reference_mount=bool(mount_tail) and all(mount_tail),native_reference_carry=hold>1. and return_hold>1.,
        native_reference_return=bool(cup_tail) and all(cup_tail) and error<.002,no_optical_face_contact=not optical,
        no_excess_contact=not contacts,finger_forces=maximum_finger_force<=4. and maximum_cover_force<=4.,
        source_motor_limits=motor_ok,joint_limits=maximum_joint_excess<=.01,body_stable=maximum_tilt<=.2 and maximum_drop<=.05,
        no_external_forces=not external,no_numerical_warning=not np.any(d.warning.number))
    if closing_mode:
        checks.pop('native_reference_return')
        checks['native_reference_carry']=hold>1.
        checks['native_reference_stays_installed']=bool(installed_tail) and all(installed_tail)
        checks['cover_closed_with_reference']=abs(float(d.joint('nicolet_cover_hinge').qpos[0]))<.01
        checks['sample_window_closed_with_reference']=abs(float(d.joint('nicolet_door_slide').qpos[0]))<.001
        if recovery_mode:
            checks.pop('cover_closed_with_reference')
            checks.pop('sample_window_closed_with_reference')
            checks['native_reference_recovered']=bool(cup_tail) and all(cup_tail) and error<.002 and return_hold>1.
            checks['cover_reopened_for_recovery']=float(d.joint('nicolet_cover_hinge').qpos[0])<=-.95
    if process:
        assert r['device_process_sha256']==sha(run/'device_process.json')
        recorded=json.loads((run/'device_process.json').read_text())
        checks['native_process_replay']=(recorded['events']==process.console.events and recorded['receipts']==process.receipts
            and recorded['final_status']==process.console.operator_status() and recorded['configuration_id']==setup.configuration_id)
        checks['no_unrequested_acquisition']=not process.receipts and not process.console.completed
        checks['no_unrequested_buttons']=not any(e['kind']=='physical_button' for e in process.console.events)
        if background_mode:
            checks.pop('no_unrequested_acquisition');checks.pop('no_unrequested_buttons')
            checks.update(complete_execution=r['passed_development_diagnostic'] and r['background_completed'] and
                abs(d.time-r['simulated_seconds'])<1e-8 and d.time<=c['planned_duration_s']+1e-8,
                actual_background_enter=[e['label'] for e in process.console.events if e['kind']=='physical_button']==['BACKGROUND','ENTER'],
                background_physically_qualified=len(process.receipts)==1 and bool(process.background),
                cover_remained_closed_during_station_route=cover_closed_retained,
                native_station_sensors=station_compared==len(station_sensors['time_s']) and station_sensor_error<1e-8,
                walking_to_key_handoff=len(station_record['handoff_events'])==1 and not station_record['handoff_events'][0]['plant_reset'],
                all_keys_released=all(abs(float(d.joint('nicolet_key_slide_'+str(i)).qpos[0]))<.00005 for i in range(4)))
    if return_mode:
        if return_error is None:
            feet=np.array([d.site(s+'_sole').xpos for s in ['left','right']])
            return_error=float(np.linalg.norm(feet[:,:2].mean(0)-c['return_route'][-1]['goal_xy_m']))
            return_root_error=float(np.linalg.norm(d.qpos[:2]-c['return_route'][-1]['root_goal_xy_m']))
        record=json.loads((run/'return_controller_record.json').read_text())
        checks.update(native_return_sensors=return_compared==len(return_sensors['time_s']) and return_sensor_error<1e-8,
            return_station_arrival=return_error<.02,return_without_plant_reset=record['plant_reset'] is False,
            return_root_arrival=return_root_error<.02,
            native_return_execution=bool(r['return_checks']) and all(r['return_checks'].values()))
    out.mkdir(parents=True,exist_ok=False)
    for name,contents in SOURCE_BYTES.items():(out/name).write_bytes(contents)
    result=dict(scope=__doc__,passed_independent_cover_reference=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        replayed_native_steps=len(controls),saved_states_compared=compared,maximum_q_error=maximum_q_error,maximum_v_error=maximum_v_error,
        native_mount_samples=len(mount_tail),hold_s=hold,return_hold_s=return_hold,replacement_error_m=error,
        maximum_finger_force_n=maximum_finger_force,maximum_cover_force_n=maximum_cover_force,
        contact_violations=contacts,motor_limits=motor_rows,source_urdf_sha256=sha(source),
        source_review_sha256=sha(run/'review.json'),source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_world_sha256=sha(run/'world.xml'),source_sha256={name:sha(out/name) for name in SOURCE_BYTES},
        numerical_timestep_schedule_verified=True,
        reference_cycle=c.get('reference_cycle','cup_port_cup'),installation_during_closing_samples=len(installed_tail),
        sensor_isolation_qualified=False,qualified_complete_experiment=False)
    if background_mode:result.update(background_continuation=True,maximum_station_sensor_error=station_sensor_error,
        station_sensor_packets_compared=station_compared,camera_images_independently_rerendered=False)
    if return_mode:result.update(return_route=True,return_sensor_packets_compared=return_compared,
        maximum_return_sensor_error=return_sensor_error,return_foot_center_goal_error_m=return_error,
        return_root_goal_error_m=return_root_error,
        prefix_motor_replay=True,fresh_closed_loop_prefix=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(dict(passed=result['passed_independent_cover_reference'],checks=checks)),flush=True)
    if result['passed_independent_cover_reference'] and on_verified_state is not None:
        on_verified_state(dict(model=m,data=d,contract=c,source_review=r,trace=z,
            process=process,setup=setup,mount_audit=mount,source_run=run,
            independent_review=out/'review.json'))
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    result=verify_run(a.run,a.output)
    raise SystemExit(0 if result['passed_independent_cover_reference'] else 1)


if __name__=='__main__':main()
