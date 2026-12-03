"""Run station walking and observed FTIR keys in one unchanged physical world.

This development run starts from the route's declared empty-hand posture. It
does not credit reference installation, preceding manipulation, or a complete
measurement. Key motion and actual switch events are checked separately.
"""
import argparse
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup
from observations import robot_joints
from sensor_rendering import depth_renderer
from station_key_controller import StationKeyController

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'station_key_controller.py','probe_station_step.py',
    'quasistatic_walking.py','quasistatic_station_route.py','quasistatic_turning.py',
    'balance.py','conic_balance.py','observations.py','dex3_ftir_actor.py',
    'dex3_ftir_hand.py','dex3_ftir_planning.py','ftir_hand.py','ftir_vision.py',
    'ftir_exterior_prior.py','source_proximity.py','joint_rrt.py',
    'robot_source_meshes.py','tool_approach_planning.py','sensor_rendering.py',
    'device_contact_scope.py','ftir_mount_audit.py','ftir_process_adapter.py','ftir_process.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}
LABELS=['SAMPLE','BACKGROUND','OK / ENTER','STOP']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','route_run','key_run','prior','output']:p.add_argument(name,type=Path)
    p.add_argument('--maximum-key-seconds',type=float,default=120.)
    p.add_argument('--refine-key-ik',action='store_true',help='Use bounded IK refinement when observing the actual terminal station')
    p.add_argument('--key-component-from',type=Path,
        help='Explicit diagnostic initialization from a recorded state; preceding walking/keys receive no continuity credit')
    p.add_argument('--key-component-time',type=float)
    p.add_argument('--key-component-label',choices=LABELS,default='OK / ENTER')
    a=p.parse_args();scene,route_run,key_run,prior,out=[getattr(a,n).resolve() for n in
        ['scene','route_run','key_run','prior','output']]
    binding=json.loads((scene/'binding.json').read_text())
    route_contract=json.loads((route_run/'contract.json').read_text())
    route_review=json.loads((route_run/'review.json').read_text())
    assert binding['world_sha256']==sha(scene/'world.xml') and not binding['collision_plugins']
    assert route_review['passed_development_diagnostic']
    assert route_review['trace_sha256']==sha(route_run/'trace.npz')
    assert route_contract['source_world_sha256']==binding['world_sha256']
    assert route_contract['robot_model_sha256']==sha(key_run/'controller_model/world.xml')
    assert route_contract['station_route']
    out.mkdir(parents=True,exist_ok=False)
    for name,contents in SOURCE_BYTES.items():(out/name).write_bytes(contents)
    tree=ET.parse(scene/'world.xml');tree.find('option').set('timestep','.0002')
    tree.write(out/'world.xml',encoding='unicode')
    shutil.copyfile(prior,out/'ftir_exterior_prior.npz')
    setup=json.loads((key_run/'policy_source/robot_setup.json').read_text())
    setup['exterior_prior_file']=str(out/'ftir_exterior_prior.npz')
    setup['refine_ik']=a.refine_key_ik
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(key_run/'controller_model/world.xml'))
    d.qpos[:]=route_contract['initial_qpos'];d.qvel[:]=route_contract['initial_qvel']
    component=None
    if a.key_component_from is not None:
        source=a.key_component_from.resolve();sc=json.loads((source/'contract.json').read_text());sr=json.loads((source/'review.json').read_text())
        assert sha(source/'world.xml')==sc['world_sha256']==sha(out/'world.xml')
        assert sr['contract_sha256']==sha(source/'contract.json') and sr['trace_sha256']==sha(source/'trace.npz')
        if a.key_component_time is None or not 0.<=a.key_component_time<sr['simulated_seconds']:
            raise ValueError('Component start must be inside the recorded trace')
        with np.load(source/'trace.npz') as z:
            rows=z['samples'];index=int(np.searchsorted(rows[:,0],a.key_component_time));row=rows[index].copy()
        d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
        setup.update(root_qpos=d.qpos[:7].tolist(),joints={m.joint(j).name:float(d.joint(j).qpos[0]) for j in robot_joints(m)},
            target_key_label=a.key_component_label,key_sequence=[a.key_component_label],com_target_mode='initial',com_lowering_m=0.)
        component=dict(source_contract_sha256=sha(source/'contract.json'),source_trace_sha256=sha(source/'trace.npz'),
            source_review_sha256=sha(source/'review.json'),recorded_time_s=float(row[0]),
            source_overall_passed=sr['passed_development_diagnostic'],source_success_transferred=False,
            initialization_only=True,preceding_walking_or_key_continuity_credited=False,
            initial_root_prior_from_recorded_state=True)
    (out/'key_setup_template.json').write_text(json.dumps(setup,indent=2)+'\n')
    mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,4)
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();qmap=[]
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
    controller=StationKeyController(cm,d.qpos[qmap],route_contract['station_route'],setup)
    if component is not None:
        from dex3_ftir_actor import Dex3FTIRActor
        controller.actor=Dex3FTIRActor(cm,setup);controller.phase='keys';controller.key_begin=0.
        controller.handoff_setup=setup
    names=[m.joint(j).name for j in robot_joints(m)]
    assert names==[cm.joint(j).name for j in robot_joints(cm)]
    limit=route_contract['maximum_duration_s']+a.maximum_key_seconds
    if component is not None:limit=a.maximum_key_seconds
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_world_sha256=binding['world_sha256'],
        source_route_contract_sha256=sha(route_run/'contract.json'),source_route_review_sha256=sha(route_run/'review.json'),
        source_key_setup_sha256=sha(key_run/'policy_source/robot_setup.json'),
        robot_model_sha256=sha(key_run/'controller_model/world.xml'),
        source_sha256={n:sha(out/n) for n in MODULES},initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        station_route=route_contract['station_route'],goal_xy_m=route_contract['goal_xy_m'],key_sequence=setup['key_sequence'],
        key_setup_template_sha256=sha(out/'key_setup_template.json'),prior_sha256=sha(out/'ftir_exterior_prior.npz'),
        physics_timestep_s=.0002,controller_period_s=.001,camera_period_s=.1,camera_resolution=[640,360],
        maximum_duration_s=limit,sensor_joint_order=names,
        motor_order=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]],
        plant_initializations=1,plant_resets_after_initialization=0,
        controller_inputs='native_encoders_IMU_RGBD_with_declared_initial_station_and_route',
        controller_process_isolated=False,qualified_complete_experiment=False)
    if component is not None:
        contract.update(scope='Stationary key component from an actual recorded pre-key state; no preceding walking or key continuity credit',
            key_component_initialization=component,station_route=None,
            goal_xy_m=np.mean([d.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0).tolist())
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    robot_geom=np.isin(m.geom_bodyid,list(robot));qa=m.jnt_qposadr[m.actuator_trnid[:,0]]
    ranges=m.jnt_range[m.actuator_trnid[:,0]]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    process=FTIRProcedureAudit();adapter=NativeInstrumentAdapter(m,NativeMountAudit(m))
    camera_dir=out/'camera_frames';camera_dir.mkdir()
    color=mujoco.Renderer(m,height=360,width=640,max_geom=m.ngeom+1000)
    depth=depth_renderer(m,360,640);option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    controls=[];samples=[];packets=[];cameras=[];active_keys=[];phases=[];failure=None;violations=[]
    peaks=dict(sole=0.,other=0.,intended=0.,tilt=0.,drop=0.,joint=0.)
    begun=time.monotonic();response={};active=-1
    try:
        for step in range(round(limit/.0002)):
            if step%5==0:
                packet=dict(time_s=float(d.time),
                    joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                rgb=z=None;frame_id=-1
                if controller.phase=='keys' and step%500==0:
                    color.update_scene(d,camera='head_rgb',scene_option=option);rgb=color.render().copy()
                    depth.update_scene(d,camera='head_depth',scene_option=option);z=depth.render().copy()
                    frame_id=len(cameras);file=camera_dir/f'{frame_id:05d}.npz'
                    np.savez_compressed(file,rgb=rgb,depth=z)
                    cameras.append(dict(id=frame_id,time_s=float(d.time),file=str(file.relative_to(out)),sha256=sha(file)))
                try:response=controller.update(dict(packet,rgb=rgb,depth=z))
                except (RuntimeError,ValueError) as error:failure=str(error);break
                d.ctrl[:]=response['torque'];label=response['active_key_label']
                active=-1 if label is None else LABELS.index(label)
                packets.append(dict(packet,camera_frame_id=frame_id))
            controls.append(d.ctrl.copy());active_keys.append(active)
            mujoco.mj_step(m,d)
            for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];g=list(map(int,contact.geom));parts=[m.geom(x).name for x in g]
                bodies=set(map(int,m.geom_bodyid[g]))
                sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
                intended=active>=0 and bodies=={m.body('right_hand_index_1_link').id,m.body('nicolet_key_'+str(active)).id}
                kind='sole' if sole else 'intended' if intended else 'other'
                peaks[kind]=max(peaks[kind],-float(contact.dist))
                bound=.001 if sole else .00025 if intended else .00002
                if contact.dist<-bound:violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
            peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
            peaks['drop']=max(peaks['drop'],float(initial_q[2]-d.qpos[2]))
            peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
            if step%25==0:process.update(adapter.observe(d,setup=Setup()))
            if step%5==0:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);phases.append(int(controller.phase=='keys'))
            if violations or peaks['tilt']>.2 or peaks['drop']>.05 or peaks['joint']>.01 or np.any(d.warning.number):
                failure='Private evaluator stopped a physical boundary violation';break
            if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='Unexpected external force';break
            if response.get('policy_complete'):break
            if step%10000==0:
                print(json.dumps(dict(time_s=float(d.time),phase=controller.phase,policy=response.get('policy_state'))),flush=True)
    finally:color.close();depth.close()
    np.savez_compressed(out/'trace.npz',samples=np.array(samples),motor_controls=np.array(controls),
        initial_qpos=initial_q,initial_qvel=initial_v,phase=np.array(phases),active_key=np.array(active_keys))
    np.savez_compressed(out/'sensors.npz',**({k:np.array([v[k] for v in packets]) for k in packets[0]} if packets else {}))
    (out/'camera_manifest.json').write_text(json.dumps(cameras,indent=2)+'\n')
    (out/'controller_record.json').write_text(json.dumps(controller.record(),indent=2)+'\n')
    (out/'device_process.json').write_text(json.dumps(dict(events=process.console.events,receipts=process.receipts,
        final_status=process.console.operator_status(),preparation_unknown=True),indent=2)+'\n')
    actual=[e['label'] for e in process.console.events if e['kind']=='physical_button']
    expected=['ENTER' if label=='OK / ENTER' else label for label in setup['key_sequence']]
    checks=dict(completed=bool(response.get('policy_complete')) and failure is None,
        walked_to_keys=len(controller.events)==1,actual_key_sequence=actual==expected,
        contacts=not violations,body_stable=peaks['tilt']<=.2 and peaks['drop']<=.05,
        joints=peaks['joint']<=.01,no_warnings=not np.any(d.warning.number),
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        unknown_preparation_not_credited=not process.receipts and not process.console.completed)
    if component is not None:checks.pop('walked_to_keys')
    report=dict(scope=contract['scope'],passed_development_diagnostic=bool(all(checks.values())),checks=checks,
        failure=failure,peaks=peaks,violations=violations[:10],simulated_seconds=float(d.time),
        wall_seconds=time.monotonic()-begun,actual_keys=actual,completed_steps=controller.walk.walker.steps,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        sensors_sha256=sha(out/'sensors.npz'),camera_manifest_sha256=sha(out/'camera_manifest.json'),
        controller_record_sha256=sha(out/'controller_record.json'),device_process_sha256=sha(out/'device_process.json'),
        qualified_complete_experiment=False,independent_replay_required=True)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
