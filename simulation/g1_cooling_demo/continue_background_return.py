"""Continue a physically replayed background sequence with a live return route.

The prefix is replayed from its original initialization using motor commands.
Only after its independent checks pass does the encoder/IMU walking controller
take over the same MjData. No terminal pose is loaded or plant state reset.
This establishes scripted physical continuity, not a fresh autonomous prefix.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from ftir_process_adapter import NativeInstrumentAdapter
from observations import robot_joints
from partial_trajectory import PartialTrajectory
from probe_station_step import EmptyHandWalker
from verify_cover_reference_sequence import verify_run

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'verify_cover_reference_sequence.py','probe_station_step.py',
    'quasistatic_walking.py','quasistatic_station_route.py','quasistatic_turning.py',
    'balance.py','conic_balance.py','observations.py','ftir_mount_audit.py',
    'ftir_process_adapter.py','ftir_process.py','device_contact_scope.py','partial_trajectory.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def continue_return(state, out, robot_model, route, maximum_seconds, recover_reference=False):
    m,d=state['model'],state['data'];source=state['source_run'];z=state['trace']
    original_contract=state['contract'];original_review=state['source_review']
    if not original_contract.get('background_continuation') or not original_review['background_completed']:
        raise ValueError('A verified background acquisition must precede the return')
    if state['process'] is None or not state['process'].background:
        raise ValueError('The native process has no qualified background')
    if sha(robot_model)!=original_contract['robot_model_sha256']:
        raise ValueError('Return robot differs from the prefix robot')
    if original_contract.get('return_route'):
        raise ValueError('Do not append another return route')
    # Files below remain the exact, independently checked prefix artifacts.
    for name in ['world.xml','opening_contract.json','opening_screen.json','reference_contract.json',
        'bridge_review.json','operating_scene_binding.json','closing_contract.json','closing_screen.json',
        'closing_bridge_review.json','walk_bridge_review.json','station_route_contract.json',
        'key_setup_template.json','ftir_exterior_prior.npz','controller_paths.npz',
        'prepared_setup_review.json','station_sensors.npz','station_controller_record.json','camera_manifest.json']:
        shutil.copyfile(source/name,out/name)
    shutil.copytree(source/'camera_frames',out/'camera_frames')
    if original_contract.get('slider_friction_response_candidate'):
        shutil.copyfile(source/'slider_retention_review.json',out/'slider_retention_review.json')
    for name in original_contract['source_sha256']:
        shutil.copyfile(source/name,out/name)
    continuation=out/'continuation_source';continuation.mkdir()
    for name,content in SOURCE_BYTES.items():(continuation/name).write_bytes(content)
    cm=mujoco.MjModel.from_xml_path(str(robot_model));qmap=[]
    for j in range(cm.njnt):
        joint=m.joint(cm.joint(j).name)
        width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(joint.qposadr[0],joint.qposadr[0]+width))
    # Own root pose is an explicit diagnostic initial prior. Objects are absent
    # from the walking model and from every subsequent observation packet.
    controller=EmptyHandWalker(cm,d.qpos[qmap],route[-1]['goal_xy_m'],route=route)
    sensor_names=tuple(m.joint(j).name for j in robot_joints(m))
    assert sensor_names==tuple(cm.joint(j).name for j in robot_joints(cm))
    initial_return_q=d.qpos.copy()
    elapsed_us=round(float(d.time)*1e6)
    begin_us=((elapsed_us+999)//1000)*1000
    end_us=begin_us+round(maximum_seconds*1e6)
    contract=deepcopy(original_contract)
    contract['phases'][-1]['end_s']=begin_us/1e6
    contract['phases'].append(dict(name='return_walk',begin_s=begin_us/1e6,end_s=end_us/1e6))
    contract.update(planned_duration_s=end_us/1e6,return_route=route,
        return_sensor_joint_order=list(sensor_names),return_controller_time_origin_s=begin_us/1e6,
        prefix_execution='Native motor replay followed by live sensor-based return walking',
        fresh_closed_loop_prefix=False,return_initial_own_root_prior=True,
        prefix_contract_sha256=sha(source/'contract.json'),prefix_trace_sha256=sha(source/'trace.npz'),
        prefix_review_sha256=sha(source/'review.json'),
        prefix_independent_review_sha256=sha(state['independent_review']),
        continuation_source_sha256={n:sha(continuation/n) for n in SOURCE_BYTES})
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    # Recovery appends stages to contract.json later. Bind partial return
    # evidence to a separate immutable contract snapshot, never a restart.
    shutil.copyfile(out/'contract.json',out/'return_partial_contract.json')
    journal=PartialTrajectory(out/'return_partial_trace',sha(out/'return_partial_contract.json'))
    robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    robot_geom=np.isin(m.geom_bodyid,list(robot))
    ref=m.body('pike_reference').id;relevant=robot_geom|(m.geom_bodyid==ref)
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];va=m.jnt_dofadr[m.actuator_trnid[:,0]]
    ranges=m.jnt_range[m.actuator_trnid[:,0]]
    source_urdf=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    source_limits={j.get('name'):j.find('limit').attrib for j in ET.parse(source_urdf).getroot().findall('joint') if j.find('limit') is not None}
    motor_names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    velocity_bounds=np.array([float(source_limits[n]['velocity']) for n in motor_names])
    effort_bounds=np.array([float(source_limits[n]['effort']) for n in motor_names])
    audit=state['mount_audit'];process=state['process'];setup=state['setup'];adapter=NativeInstrumentAdapter(m)
    controls=[];samples=[];phases=[];packets=[];violations=[];failure=None;completed=False
    mounts=[];speeds=np.zeros(m.nu);efforts=np.zeros(m.nu)
    peaks=dict(other=0.,sole=0.,joint=0.,tilt=0.,drop=0.)
    phase_index=len(contract['phases'])-1;begun=time.monotonic();publication=-2.
    next_journal_time=float(d.time)+5.
    while elapsed_us<end_us:
        control_tick=elapsed_us%1000==0
        active=elapsed_us>=begin_us
        if active and control_tick:
            packet=dict(time_s=float(d.time)-begin_us/1e6,
                joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in sensor_names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in sensor_names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),
                imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            packets.append(dict(packet,absolute_time_s=float(d.time)))
            try:d.ctrl[:]=controller.torque(dict(packet,depth=None))
            except (ValueError,RuntimeError) as error:failure=str(error);break
        dt=float(m.opt.timestep)
        if abs(dt-.0002)>1e-12:raise ValueError('Expected unchanged 200 microsecond return integration')
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        if control_tick:
            samples.append(np.r_[d.time,d.qpos,d.qvel]);phases.append(phase_index if active else phase_index-1)
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));parts=[m.geom(x).name for x in g]
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            kind='sole' if sole else 'other';peaks[kind]=max(peaks[kind],-float(contact.dist))
            if contact.dist<(-.001 if sole else -.00002):violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
        if elapsed_us%5000==0:
            mount=audit.observe(d);process.update(adapter.observe(d,setup=setup,mount=mount))
            mounts.append(mount.valid and mount.object_id=='pike_reference')
            if not mounts[-1]:failure='Reference lost installation during return'
        if abs(float(d.joint('nicolet_cover_hinge').qpos[0]))>=.01:failure='Sample bay opened during return'
        if abs(float(d.joint('nicolet_door_slide').qpos[0]))>=.001:failure='Sample window opened during return'
        speeds=np.maximum(speeds,abs(d.qvel[va]));efforts=np.maximum(efforts,abs(d.ctrl))
        peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],float(original_contract['initial_qpos'][2]-d.qpos[2]))
        if violations or peaks['joint']>.01 or peaks['tilt']>.2 or peaks['drop']>.05 or np.any(d.warning.number):failure=failure or 'Return physical boundary violation'
        if np.any(speeds>velocity_bounds+1e-8) or np.any(efforts>effort_bounds+1e-8):failure=failure or 'Official motor limit exceeded'
        if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='External force was applied'
        elapsed_us+=round(dt*1e6)
        if float(d.time)>=next_journal_time:
            journal.flush(samples,controls,[.0002]*len(controls),phases,[-1]*len(controls),packets,d.time)
            next_journal_time=float(d.time)+5.
        if failure:break
        local=float(d.time)-begin_us/1e6
        if controller.walker.finished and local-controller.walker.parking_time>=2.:
            completed=True;break
        if local-publication>=2.:
            print(json.dumps(dict(time_s=float(d.time),phase='return_walk',walking=controller.walker.phase)),flush=True);publication=local
    journal.flush(samples,controls,[.0002]*len(controls),phases,[-1]*len(controls),packets,d.time)
    feet=np.array([d.site(s+'_sole').xpos for s in ['left','right']])
    error=float(np.linalg.norm(feet[:,:2].mean(0)-route[-1]['goal_xy_m']))
    root_error=float(np.linalg.norm(d.qpos[:2]-route[-1]['root_goal_xy_m']))
    return_checks=dict(completed=completed and failure is None,arrived_at_bay_station=error<.02,
        root_arrived_at_bay_station=root_error<.02,
        reference_stable=bool(mounts) and all(mounts),contacts=not violations,
        original_background_preserved=bool(process.background) and len(process.receipts)==1,
        only_original_buttons=[e['label'] for e in process.console.events if e['kind']=='physical_button']==['BACKGROUND','ENTER'])
    extra_controls=np.asarray(controls).reshape((-1,m.nu))
    extra_samples=np.asarray(samples).reshape((-1,1+m.nq+m.nv))
    extra_phases=np.asarray(phases,dtype=int);extra_timesteps=np.full(len(controls),.0002)
    walking_seconds=float(d.time)-begin_us/1e6
    recovery=None
    if recover_reference and all(return_checks.values()):
        from reference_recovery_suffix import execute
        recovery=execute(state,out,cm,qmap,contract)
        extra_controls=np.concatenate([extra_controls,recovery['controls']])
        extra_samples=np.concatenate([extra_samples,recovery['samples']])
        extra_phases=np.r_[extra_phases,recovery['phases']]
        extra_timesteps=np.r_[extra_timesteps,recovery['timesteps']]
        failure=recovery['report']['failure']
        contract['reference_recovery_review_sha256']=sha(out/'reference_recovery.json')
        (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    np.savez_compressed(out/'trace.npz',
        samples=np.concatenate([z['samples'],extra_samples]),
        motor_controls=np.concatenate([z['motor_controls'],extra_controls]),
        phase=np.concatenate([z['phase'],extra_phases]),
        native_timestep_s=np.r_[z['native_timestep_s'],extra_timesteps],
        active_key=np.r_[z['active_key'],np.full(len(extra_controls),-1,dtype=int)],
        initial_qpos=z['initial_qpos'],initial_qvel=z['initial_qvel'])
    np.savez_compressed(out/'return_sensors.npz',**({k:np.array([p[k] for p in packets]) for k in packets[0]} if packets else {}))
    (out/'return_controller_record.json').write_text(json.dumps(dict(events=controller.walker.events,
        completed_steps=controller.walker.steps,initial_own_root_prior=initial_return_q[:7].tolist(),
        plant_reset=False,reference_pose_observed_by_controller=False),indent=2)+'\n')
    (out/'device_process.json').write_text(json.dumps(dict(events=process.console.events,receipts=process.receipts,
        final_status=process.console.operator_status(),configuration_id=setup.configuration_id,
        prepared_initial_condition=True,real_OMNIC_executed=False,scientific_spectra_generated=False),indent=2)+'\n')
    report=deepcopy(original_review)
    report.update(passed_development_diagnostic=bool(all(return_checks.values())),failure=failure,
        simulated_seconds=float(d.time),return_seconds=walking_seconds,
        continuation_seconds=float(d.time)-begin_us/1e6,
        return_wall_seconds=time.monotonic()-begun,return_checks=return_checks,return_peaks=peaks,
        return_violations=violations[:10],return_foot_center_goal_error_m=error,
        return_root_goal_error_m=root_error,
        return_mount_samples=len(mounts),contract_sha256=sha(out/'contract.json'),
        trace_sha256=sha(out/'trace.npz'),device_process_sha256=sha(out/'device_process.json'),
        return_sensors_sha256=sha(out/'return_sensors.npz'),
        return_controller_record_sha256=sha(out/'return_controller_record.json'),
        prefix_motor_replay=True,qualified_complete_experiment=False,independent_replay_required=True)
    report['checks'].update({'return_'+k:bool(v) for k,v in return_checks.items()})
    report['events'].append(dict(time_s=begin_us/1e6,phase='return_walk',plant_reset=False))
    if recover_reference:
        report['checks']['reference_recovery_completed']=recovery is not None and recovery['report']['passed']
        report['checks']['cover_closed_for_background']=report['checks'].pop('cover_closed_with_reference')
        report['checks']['reference_installed_through_background']=report['checks'].pop('reference_stays_installed')
        report['passed_development_diagnostic']=bool(all(report['checks'].values()))
        if recovery is not None:
            report['events'].extend(recovery['events'])
            report['reference_recovery']=recovery['report']
            report['replacement_error_m']=recovery['report']['replacement_error_m']
    report['final_mount_audit']=audit.diagnostics
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_development_diagnostic'],return_checks=return_checks,failure=failure)),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['source','robot_model','route','output']:p.add_argument(n,type=Path)
    p.add_argument('--maximum-seconds',type=float,default=260.)
    p.add_argument('--recover-reference',action='store_true',
        help='After returning, plan and execute opening and reference recovery in the same plant')
    a=p.parse_args()
    if not 0.<a.maximum_seconds<=600.:p.error('Return duration must be in (0, 600] seconds')
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    route=json.loads(a.route.read_text())
    root_goal=np.asarray(route[-1]['root_goal_xy_m'])
    if root_goal.shape!=(2,) or not np.isfinite(root_goal).all():p.error('Return route requires a finite terminal root goal')
    result=verify_run(a.source,out/'prefix_replay',
        on_verified_state=lambda state:continue_return(state,out,a.robot_model,route,a.maximum_seconds,a.recover_reference))
    passed=result['passed_independent_cover_reference'] and json.loads((out/'review.json').read_text())['passed_development_diagnostic']
    raise SystemExit(0 if passed else 1)


if __name__=='__main__':main()
