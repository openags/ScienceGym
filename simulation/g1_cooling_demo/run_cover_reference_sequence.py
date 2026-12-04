"""Open the bay and handle the reference in one continuous physical plant.

Optional stages close the installed reference, walk to the keys, and request
background acquisition through real switch contact. Authoring and initial
station priors are explicit. Own-root feedback in the manipulation stages is
privileged; this diagnostic does not qualify the isolated policy or full demo.
"""
import argparse
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from cover_opening_controller import CoverOpeningController
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from motor_handoff_controller import MotorHandoffController
from reference_controller import ReferenceController,make_recipe
from run_cover_sequence import ClosingSequenceController
from prepared_ftir_setup import load_setup
from ftir_process_adapter import NativeInstrumentAdapter
from ftir_process import FTIRProcedureAudit
from station_key_controller import StationKeyController
from observations import robot_joints
from sensor_rendering import depth_renderer
from continuous_contact_audit import ContinuousContactAudit
from partial_trajectory import PartialTrajectory

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'cover_opening_controller.py','reference_controller.py',
    'motor_handoff_controller.py','balance.py','conic_balance.py','dex3_ftir_hand.py',
    'ftir_hand.py','robot_source_meshes.py','ftir_mount_audit.py','ftir_process_adapter.py','ftir_process.py',
    'device_contact_scope.py','run_cover_sequence.py','frozen_collision_plugins.py','prepared_ftir_setup.py',
    'station_key_controller.py','probe_station_step.py','quasistatic_walking.py',
    'quasistatic_turning.py','quasistatic_station_route.py','observations.py','sensor_rendering.py',
    'dex3_ftir_actor.py','dex3_ftir_planning.py','ftir_vision.py','ftir_exterior_prior.py',
    'source_proximity.py','joint_rrt.py','tool_approach_planning.py','continuous_contact_audit.py','partial_trajectory.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','opening','opening_screen','reference','reach','bridge','robot_model','output']:
        p.add_argument(n,type=Path)
    p.add_argument('--physics-timestep',type=float,choices=[.00005,.0001,.0002,.0005],default=.0002)
    p.add_argument('--release-timestep',type=float,choices=[.00005,.0001,.0002,.0005],
        help='Predetermined finer integration around port and cup support transfer; all physical parameters stay fixed')
    p.add_argument('--integrator',choices=['implicitfast'],
        help='Explicit numerical candidate, with independent qualification and possible solver time-constant clamping differences')
    p.add_argument('--slider-retention-review',type=Path,
        help='Passed source-bound passive retention study for an explicit friction-response candidate')
    p.add_argument('--retain-release-timestep',action='store_true',
        help='Keep the declared fine step throughout reference retrieval and replacement')
    p.add_argument('--closing',type=Path,help='Instead of retrieving the installed reference, finish by closing the bay')
    p.add_argument('--closing-screen',type=Path)
    p.add_argument('--closing-bridge',type=Path)
    p.add_argument('--reference-placement-seconds',type=float,default=46.989)
    p.add_argument('--prepared-setup',type=Path,help='Frozen simulation preflight for the source scene')
    p.add_argument('--station-route',type=Path,help='Passed route run to continue from closing toward the keys')
    p.add_argument('--walk-bridge',type=Path,help='Screened path from actual closing termination to walking posture')
    p.add_argument('--key-run',type=Path,help='Source of sensor-only BACKGROUND/ENTER control settings')
    p.add_argument('--exterior-prior',type=Path)
    p.add_argument('--refine-key-ik',action='store_true')
    a=p.parse_args();paths={n:getattr(a,n).resolve() for n in
        ['scene','opening','opening_screen','reference','reach','bridge','robot_model','output']}
    background_mode=a.station_route is not None
    station_arguments=[a.station_route,a.walk_bridge,a.key_run,a.exterior_prior]
    if any(x is not None for x in station_arguments) and not all(x is not None for x in station_arguments):
        p.error('Background continuation needs a route, walking bridge, key run and exterior prior')
    if background_mode and (a.closing is None or a.prepared_setup is None):
        p.error('Background continuation requires reference closing and prepared services')
    scene,opening,screen,reference,reach,bridge,robot,out=[paths[n] for n in paths]
    binding=json.loads((scene/'binding.json').read_text())
    prepared_setup=load_setup(scene,a.prepared_setup) if a.prepared_setup else None
    oc=json.loads((opening/'contract.json').read_text());sc=json.loads((screen/'review.json').read_text())
    rc=json.loads((reference/'contract.json').read_text());br=json.loads((bridge/'review.json').read_text())
    assert not binding['collision_plugins'] and binding['world_sha256']==sha(scene/'world.xml')
    assert json.loads((opening/'review.json').read_text())['passed_development_diagnostic']
    assert oc['screen_review_sha256']==sha(screen/'review.json') and sc['paths_sha256']==sha(screen/'authored_paths.npz')
    assert oc['robot_model_sha256']==rc['robot_model_sha256']==sha(robot)
    assert br['passed_geometry'] and br['world_sha256']==binding['world_sha256']
    assert br['source_opening_contract_sha256']==sha(opening/'contract.json')
    assert br['source_closing_contract_sha256']==sha(reference/'contract.json')
    assert br['path_sha256']==sha(bridge/'path.npz')
    assert rc['source_reach_sha256']==sha(reach/'review.json') and rc['return_schedule']
    assert rc['transfer_paths_sha256']==sha(reference/'transfer_paths.npz')
    out.mkdir(parents=True,exist_ok=False)
    tree=ET.parse(scene/'world.xml');option=tree.find('option');source_options=dict(option.attrib)
    option.set('timestep',str(a.physics_timestep))
    if a.integrator:option.set('integrator',a.integrator)
    slider_revision=None
    if a.slider_retention_review:
        retention=json.loads(a.slider_retention_review.read_text())
        assert retention['passed_passive_retention'] and retention['duration_s']>=600.
        assert retention['source_world_sha256']==binding['world_sha256']
        assert retention['traces_sha256']==sha(a.slider_retention_review.parent/'traces.npz')
        joint=tree.find(".//joint[@name='nicolet_door_slide']")
        before=dict(joint.attrib)
        joint.set('solreffriction','.002 1');joint.set('solimpfriction','.9999 .9999 .0001')
        assert all(c['friction_solref']==[.002,1.] and c['friction_solimp']==[.9999,.9999,.0001,.5,2.]
                   for c in retention['cases'] if c['model']=='candidate')
        slider_revision=dict(joint='nicolet_door_slide',source_attributes=before,selected_attributes=dict(joint.attrib),
            review_sha256=sha(a.slider_retention_review),friction_bound_n_unchanged=True,
            source_qualification_transferred=False,selected_scene_unchanged=True,manufacturer_calibrated=False)
        shutil.copyfile(a.slider_retention_review,out/'slider_retention_review.json')
    tree.write(out/'world.xml',encoding='unicode')
    for n,contents in SOURCE_BYTES.items():(out/n).write_bytes(contents)
    for name,source in [('opening_contract.json',opening/'contract.json'),('opening_screen.json',screen/'review.json'),
        ('reference_contract.json',reference/'contract.json'),('bridge_review.json',bridge/'review.json'),
        ('operating_scene_binding.json',scene/'binding.json')]:shutil.copyfile(source,out/name)
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));qmap=[];vmap=[]
    assert m.nu==cm.nu==43 and m.neq==0 and m.nplugin==0
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
        vmap.extend(range(source.dofadr[0],source.dofadr[0]+(6 if width==7 else 1)))
    with np.load(screen/'authored_paths.npz') as z:opening_path=z[str(oc['candidate']['candidate'])][:,qmap].copy()
    with np.load(reach/'authored_paths.npz') as z:reference_approach=z[str(rc['candidate'])][:,qmap].copy()
    with np.load(reference/'transfer_paths.npz') as z:transfer_path=z[str(rc['candidate'])][:,qmap].copy()
    with np.load(bridge/'path.npz') as z:bridge_path=z['qpos'][:,qmap].copy()
    d.qpos[:]=oc['initial_qpos'];d.qvel[:]=oc['initial_qvel'];mujoco.mj_forward(m,d)
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();mujoco.mju_threadpool(d,4)
    opening_controller=CoverOpeningController(cm,d.qpos[qmap],opening_path,sc,oc)
    bridge_duration=MotorHandoffController(cm,bridge_path[0],bridge_path).duration
    bridge_begin=float(oc['planned_duration_s']);reference_begin=bridge_begin+np.ceil(bridge_duration/.001)*.001
    duration=reference_begin+np.ceil(rc['planned_duration_s']/.001)*.001
    close_handoff_path=closing_path=None;cc=cs=cb=None
    closing_mode=a.closing is not None
    if closing_mode != (a.closing_screen is not None and a.closing_bridge is not None):
        p.error('Closing requires its reviewed screen and bridge')
    phase_specs=[dict(name='open',begin_s=0.,end_s=bridge_begin),
        dict(name='handoff',begin_s=bridge_begin,end_s=float(reference_begin)),
        dict(name='reference',begin_s=float(reference_begin),end_s=float(duration))]
    if closing_mode:
        cc=json.loads((a.closing/'contract.json').read_text());cs=json.loads((a.closing_screen/'review.json').read_text())
        cb=json.loads((a.closing_bridge/'review.json').read_text())
        assert json.loads((a.closing/'review.json').read_text())['passed_development_diagnostic']
        assert cc['motion']=='closing' and cc['screen_review_sha256']==sha(a.closing_screen/'review.json')
        assert cb['passed_geometry'] and cb['world_sha256']==binding['world_sha256']
        assert cb['source_closing_contract_sha256']==sha(a.closing/'contract.json')
        assert cb['path_sha256']==sha(a.closing_bridge/'path.npz')
        assert cs['paths_sha256']==sha(a.closing_screen/'authored_paths.npz')
        assert abs(a.reference_placement_seconds-(rc['return_schedule']['reapproach_s']+rc['closing_duration_s']-2.))<.001
        with np.load(a.closing_bridge/'path.npz') as z:close_handoff_path=z['qpos'][:,qmap].copy()
        with np.load(a.closing_screen/'authored_paths.npz') as z:full_closing_path=z[str(cc['candidate']['candidate'])].copy()
        closing_path=full_closing_path[:,qmap]
        authored=mujoco.MjData(m);authored.qpos[:]=full_closing_path[0];mujoco.mj_kinematics(m,authored)
        cs=dict(cs,hinge_pivot_work_m=authored.xanchor[m.joint('nicolet_cover_hinge').id].tolist())
        close_handoff_begin=reference_begin+a.reference_placement_seconds
        close_handoff_duration=MotorHandoffController(cm,close_handoff_path[0],close_handoff_path).duration
        close_begin=close_handoff_begin+np.ceil(close_handoff_duration/.001)*.001
        duration=close_begin+1.+float(cc['planned_duration_s'])
        phase_specs[-1]['end_s']=float(close_handoff_begin)
        phase_specs += [dict(name='close_handoff',begin_s=float(close_handoff_begin),end_s=float(close_begin)),
                        dict(name='close',begin_s=float(close_begin),end_s=float(duration))]
        for name,folder,file in [('closing_contract.json',a.closing,'contract.json'),
            ('closing_screen.json',a.closing_screen,'review.json'),('closing_bridge_review.json',a.closing_bridge,'review.json')]:
            shutil.copyfile(folder/file,out/name)
    walk_path=key_setup=route_contract=None
    if background_mode:
        route_contract=json.loads((a.station_route/'contract.json').read_text())
        route_review=json.loads((a.station_route/'review.json').read_text())
        walk_review=json.loads((a.walk_bridge/'review.json').read_text())
        assert route_review['passed_development_diagnostic'] and route_review['contract_sha256']==sha(a.station_route/'contract.json')
        assert route_contract['source_world_sha256']==binding['world_sha256']
        assert route_contract['robot_model_sha256']==sha(robot)==sha(a.key_run/'controller_model/world.xml')
        assert walk_review['passed_geometry'] and walk_review['source_attempt_passed']
        assert walk_review['world_sha256']==binding['world_sha256'] and walk_review['path_sha256']==sha(a.walk_bridge/'path.npz')
        assert walk_review['source_closing_contract_sha256']==sha(a.station_route/'contract.json')
        with np.load(a.walk_bridge/'path.npz') as z:walk_path=z['qpos'][:,qmap].copy()
        key_setup=json.loads((a.key_run/'policy_source/robot_setup.json').read_text())
        assert key_setup['key_sequence']==['BACKGROUND','OK / ENTER']
        shutil.copyfile(a.exterior_prior,out/'ftir_exterior_prior.npz')
        key_setup['exterior_prior_file']=str(out/'ftir_exterior_prior.npz')
        key_setup['refine_ik']=a.refine_key_ik
        (out/'key_setup_template.json').write_text(json.dumps(key_setup,indent=2)+'\n')
        walk_handoff_begin=duration
        walk_duration=MotorHandoffController(cm,walk_path[0],walk_path).duration
        station_begin=walk_handoff_begin+np.ceil(walk_duration/.001)*.001
        duration=station_begin+route_contract['maximum_duration_s']+135.
        phase_specs += [dict(name='walk_handoff',begin_s=float(walk_handoff_begin),end_s=float(station_begin)),
                        dict(name='station_keys',begin_s=float(station_begin),end_s=float(duration))]
        shutil.copyfile(a.walk_bridge/'review.json',out/'walk_bridge_review.json')
        shutil.copyfile(a.station_route/'contract.json',out/'station_route_contract.json')
    windows=[]
    if a.release_timestep is not None:
        if a.release_timestep>a.physics_timestep:p.error('Release integration must be at least as fine as the base step')
        offset=rc['closing_duration_s']-2.
        for name,start,end in [('port_support_release_regrasp',rc['settle_begin_s']-.5,
                rc['return_schedule']['return_begin_s']+1.),
                ('cup_support_release',rc['return_schedule']['cup_settle_s']-.5,rc['planned_duration_s']-offset)]:
            windows.append(dict(name=name,begin_us=int(np.floor((reference_begin+start+offset)*1000))*1000,
                end_us=min(round(duration*1e6),int(np.ceil((reference_begin+end+offset)*1000))*1000),
                timestep_s=a.release_timestep))
        if a.retain_release_timestep:
            windows=[dict(windows[0],name='port_release_through_reference_return',end_us=round(duration*1e6))]
    elif a.retain_release_timestep:p.error('Retaining a fine step requires --release-timestep')
    if closing_mode:
        windows=[dict(windows[0],name='reference_port_release',end_us=round(close_handoff_begin*1e6))] if windows else []
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_world_sha256=binding['world_sha256'],
        source_sha256={n:sha(out/n) for n in MODULES},robot_model_sha256=sha(robot),
        source_opening_contract_sha256=sha(opening/'contract.json'),source_reference_contract_sha256=sha(reference/'contract.json'),
        source_bridge_review_sha256=sha(bridge/'review.json'),initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        controller_period_s=.001,physics_timestep_s=float(m.opt.timestep),planned_duration_s=float(duration),
        phases=phase_specs,reference_cycle='install_then_close' if closing_mode else 'cup_port_cup',
        plant_initializations=1,plant_resets_after_initialization=0,physical_model_changes_after_initialization=0,
        fixed_geometry_contact_mass_and_actuator_parameters=True,
        numerical_timestep_schedule=windows,
        numerical_integrator_candidate=None if a.integrator is None else dict(
            source_options=source_options,selected_options=dict(option.attrib),
            solver_safety_time_constant_clamping_may_differ=True,
            source_qualification_transferred=False,selected_scene_unchanged=True),
        slider_friction_response_candidate=slider_revision,
        collision_plugins=[],device_actuation=background_mode,controller_inputs='Own qpos/qvel including privileged root in manipulation; native encoders/IMU/RGB-D in station walking and keys; frozen geometry recipes',
        thresholds=rc['thresholds'],opening_intended_parts=[p['geom'] for p in oc['intended_source_parts']],
        opening_finger_bodies=oc['lifting_finger_bodies'],reference_finger_bodies=[c['part'] for c in rc['proposal']['contacts']],
        complete_measurement_qualified=False)
    task_contract=HERE.parent.parent/'tasks/directional_cooling_demo_v1/measurement_contract.json'
    contract['paper_task_contract_sha256']=sha(task_contract)
    contract['paper_task_contract_file']='tasks/directional_cooling_demo_v1/measurement_contract.json'
    contract['candidate_task_nodes']=['open_cover','uncover_reference','install_reference']+(
        ['close_reference_cover'] if closing_mode else ['remove_reference','protect_reference'])+(
        ['press_background','confirm_background','wait_background'] if background_mode else [])
    contract['prior_tool_specimen_and_transport_stages_executed']=False
    path_data=dict(opening=opening_path,bridge=bridge_path,reference_approach=reference_approach,reference_transfer=transfer_path)
    if closing_mode:
        path_data.update(closing_bridge=close_handoff_path,closing=closing_path)
        contract.update(source_closing_contract_sha256=sha(a.closing/'contract.json'),
            source_closing_bridge_review_sha256=sha(a.closing_bridge/'review.json'),
            closing_intended_parts=[x['geom'] for x in cc['intended_source_parts']],
            closing_finger_bodies=cc['lifting_finger_bodies'])
    if background_mode:
        path_data['walking_bridge']=walk_path
        contract.update(background_continuation=True,
            termination_condition='Actor returned after BACKGROUND/ENTER and public background_ready status',
            source_walk_bridge_review_sha256=sha(out/'walk_bridge_review.json'),
            source_station_route_contract_sha256=sha(out/'station_route_contract.json'),
            key_setup_template_sha256=sha(out/'key_setup_template.json'),
            exterior_prior_sha256=sha(out/'ftir_exterior_prior.npz'),
            station_sensor_joint_order=[m.joint(j).name for j in robot_joints(m)])
    np.savez_compressed(out/'controller_paths.npz',**path_data)
    contract['controller_paths_sha256']=sha(out/'controller_paths.npz')
    if a.prepared_setup:
        shutil.copyfile(a.prepared_setup/'review.json',out/'prepared_setup_review.json')
        contract['prepared_setup_review_sha256']=sha(out/'prepared_setup_review.json')
        contract['device_process_enabled']=True
        contract['device_process_configuration_id']=prepared_setup.configuration_id
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    robot_bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:robot_bodies.add(b)
    robot_geoms=np.isin(m.geom_bodyid,list(robot_bodies));ref=m.body('pike_reference').id;cup=m.body('pike_reference_cap').id
    reference_initial=d.body(ref).xpos.copy();fingers={m.body(n).id for n in contract['reference_finger_bodies']}
    opening_fingers={m.body(n).id for n in oc['lifting_finger_bodies']};parts={m.geom(n).id for n in contract['opening_intended_parts']}
    closing_fingers={m.body(n).id for n in contract.get('closing_finger_bodies',[])}
    closing_parts={m.geom(n).id for n in contract.get('closing_intended_parts',[])}
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    contact_audit=ContinuousContactAudit(m,robot_geoms,ref,cup,fingers,floors,parts,opening_fingers,
        closing_parts,closing_fingers)
    audit=NativeMountAudit(m);mount_tail=[];cup_tail=[];installed_tail=[];violations=[];events=[];samples=[];controls=[];phase_samples=[]
    adapter=NativeInstrumentAdapter(m) if prepared_setup else None
    process=FTIRProcedureAudit() if prepared_setup else None
    peaks=dict(other=0.,intended=0.,sole=0.,reference_environment=0.,finger_force=0.,cover_force=0.,tilt=0.,drop=0.,joint=0.)
    root_z=float(d.qpos[2]);cover_angle_peak=0.;hold=return_hold=0.;failure=None;port_checked=False
    controller=opening_controller;phase='open';phase_start=0.;begun=time.monotonic();last_publication=-2.
    elapsed_us=0;end_us=round(duration*1e6);native_steps=[];timestep_events=[]
    station_controller=None;key_response={};active_key=-1;active_keys=[];station_sensors=[];cameras=[]
    color=depth=option=None;background_finished=False
    journal=PartialTrajectory(out/'partial_trace',sha(out/'contract.json'))
    sensor_joint_names=tuple(m.joint(j).name for j in robot_joints(m))
    if background_mode:
        # Resolve native sensor names before the long manipulation sequence.
        # Contact geometry labels must never replace the encoder name order.
        for joint_name in sensor_joint_names:
            m.sensor(joint_name+'_encoder');m.sensor(joint_name+'_velocity')
        assert sensor_joint_names==tuple(cm.joint(j).name for j in robot_joints(cm))
    if background_mode:
        (out/'camera_frames').mkdir()
        color=mujoco.Renderer(m,height=360,width=640,max_geom=m.ngeom+1000)
        depth=depth_renderer(m,360,640);option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    while elapsed_us<end_us:
        dt=a.physics_timestep
        for window in windows:
            if window['begin_us']<=elapsed_us<window['end_us']:dt=window['timestep_s']
        if m.opt.timestep!=dt:
            timestep_events.append(dict(time_s=float(d.time),previous_s=float(m.opt.timestep),next_s=dt))
            m.opt.timestep=dt
        time_s=float(d.time)
        control_tick=elapsed_us%1000==0
        audit_tick=elapsed_us%5000==0
        if control_tick:
            requested=next(spec['name'] for spec in reversed(phase_specs) if elapsed_us>=round(spec['begin_s']*1e6))
            if requested!=phase:
                try:
                    if requested=='handoff':controller=MotorHandoffController(cm,d.qpos[qmap],bridge_path)
                    elif requested=='reference':controller=ReferenceController(cm,d.qpos[qmap],reference_approach,make_recipe(rc),transfer_path)
                    elif requested=='close_handoff':
                        if not mount_tail or not all(mount_tail):raise ValueError('Reference installation failed before closing handoff')
                        controller=MotorHandoffController(cm,d.qpos[qmap],close_handoff_path)
                    elif requested=='close':
                        # One-second hold at the actual own state, then live closing.
                        controller=ClosingSequenceController(cm,d.qpos[qmap][None,:].copy(),np.array([0.]),closing_path,cs,cc)
                    elif requested=='walk_handoff':
                        if abs(float(d.joint('nicolet_door_slide').qpos[0]))>=.001:
                            raise ValueError('Sliding sample window remains open before station departure')
                        controller=MotorHandoffController(cm,d.qpos[qmap],walk_path)
                    elif requested=='station_keys':
                        station_controller=StationKeyController(cm,d.qpos[qmap],route_contract['station_route'],key_setup)
                        controller=station_controller
                    else:raise ValueError('Unknown continuous task phase')
                except (ValueError,RuntimeError) as error:failure=str(error);break
                phase=requested;phase_start=time_s
                events.append(dict(time_s=time_s,phase=phase,plant_reset=False))
            try:
                if phase=='station_keys':
                    packet=dict(time_s=time_s-phase_start,
                        joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in sensor_joint_names]),
                        joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in sensor_joint_names]),
                        imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                    rgb=z=None;frame_id=-1
                    if station_controller.phase=='keys' and elapsed_us%100000==0:
                        color.update_scene(d,camera='head_rgb',scene_option=option);rgb=color.render().copy()
                        depth.update_scene(d,camera='head_depth',scene_option=option);z=depth.render().copy()
                        frame_id=len(cameras);file=out/'camera_frames'/f'{frame_id:05d}.npz'
                        np.savez_compressed(file,rgb=rgb,depth=z)
                        cameras.append(dict(id=frame_id,time_s=time_s,file=str(file.relative_to(out)),sha256=sha(file)))
                    key_response=station_controller.update(dict(packet,rgb=rgb,depth=z))
                    d.ctrl[:]=key_response['torque'];label=key_response['active_key_label']
                    active_key=-1 if label is None else ['SAMPLE','BACKGROUND','OK / ENTER','STOP'].index(label)
                    station_sensors.append(dict(packet,absolute_time_s=time_s,camera_frame_id=frame_id))
                else:d.ctrl[:]=controller.torque(d.qpos[qmap],d.qvel[vmap],time_s-phase_start)
            except (ValueError,RuntimeError) as error:failure=str(error);break
        controls.append(d.ctrl.copy());native_steps.append(dt);active_keys.append(active_key)
        mujoco.mj_step(m,d);elapsed_us+=round(dt*1e6)
        contacts=contact_audit.observe(d,phase,active_key)
        for name,value in contacts['peaks'].items():peaks[name]=max(peaks[name],value)
        violations.extend(contacts['violations']);held=contacts['held'];supported=contacts['supported']
        if contacts['optical_contact']:failure='Optical reference face contacted'
        peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],root_z-float(d.qpos[2]))
        cover_angle=float(d.joint('nicolet_cover_hinge').qpos[0]);cover_angle_peak=max(cover_angle_peak,-cover_angle)
        if phase in ['handoff','reference','close_handoff'] and cover_angle>-.95:failure='Sample bay did not remain open'
        if phase in ['walk_handoff','station_keys'] and abs(cover_angle)>=.01:failure='Reference sample bay did not remain closed'
        if phase in ['walk_handoff','station_keys'] and abs(float(d.joint('nicolet_door_slide').qpos[0]))>=.001:
            failure='Sliding sample window did not remain closed'
        if audit_tick:
            mount=audit.observe(d)
            if process:process.update(adapter.observe(d,setup=prepared_setup,mount=mount))
            if phase=='reference':
                t=controller.motion_time(time_s-phase_start);schedule=rc['return_schedule']
                if rc['retreat_begin_s']+2.<t<schedule['reapproach_s']:mount_tail.append(mount.valid and mount.object_id=='pike_reference')
            if phase in ['close_handoff','close','walk_handoff','station_keys']:
                installed_tail.append(mount.valid and mount.object_id=='pike_reference')
                if not installed_tail[-1]:failure='Installed reference lost stable support during closing'
        if phase=='reference':
            t=controller.motion_time(time_s-phase_start);schedule=rc['return_schedule']
            if 7.<t<rc['settle_begin_s'] and held and not supported:hold+=m.opt.timestep
            if schedule['return_begin_s']+1.<t<schedule['cup_settle_s'] and held and not supported:return_hold+=m.opt.timestep
            if t>schedule['cup_retreat_s']+2.:cup_tail.append(supported and not held)
            if t>=schedule['reapproach_s'] and not port_checked:
                port_checked=True
                if not mount_tail or not all(mount_tail):failure='Reference was not stably mounted before retrieval'
        if control_tick:
            samples.append(np.r_[d.time,d.qpos,d.qvel]);phase_samples.append([s['name'] for s in phase_specs].index(phase))
        if elapsed_us%5000000==0:
            journal.flush(samples,controls,native_steps,phase_samples,active_keys,station_sensors,d.time)
        if violations or peaks['finger_force']>4. or peaks['cover_force']>4. or peaks['joint']>.01 or peaks['tilt']>.2 or peaks['drop']>.05 or np.any(d.warning.number):
            failure=failure or 'Private evaluator stopped a physical boundary violation'
        if failure:break
        if phase=='station_keys' and key_response.get('policy_complete'):
            public_status=process.console.operator_status()
            if public_status['fault']:failure='Instrument reported a fault';break
            if public_status['background_available'] and not public_status['busy']:
                background_finished=True;break
        if time_s-last_publication>=2.:
            print(json.dumps(dict(time_s=time_s,phase=phase,cover_angle_rad=cover_angle,maximum_reference_force_n=peaks['finger_force'])),flush=True);last_publication=time_s
    if color:color.close();depth.close()
    journal.flush(samples,controls,native_steps,phase_samples,active_keys,station_sensors,d.time)
    np.savez_compressed(out/'trace.npz',samples=np.array(samples),motor_controls=np.array(controls),
        phase=np.array(phase_samples),native_timestep_s=np.array(native_steps),active_key=np.array(active_keys),
        initial_qpos=initial_q,initial_qvel=initial_v)
    replacement=float(np.linalg.norm(d.body(ref).xpos-reference_initial))
    checks=dict(completed=failure is None and d.time>=duration-1e-8,cover_opened=cover_angle_peak>=.9,
        reference_mounted=bool(mount_tail) and all(mount_tail),reference_carried=hold>1. and return_hold>1.,
        reference_returned=bool(cup_tail) and all(cup_tail) and replacement<.002,
        contacts=not violations,forces=peaks['finger_force']<=4. and peaks['cover_force']<=4.,
        joint_limits=peaks['joint']<=.01,body_stable=peaks['tilt']<=.2 and peaks['drop']<=.05,
        no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),no_warnings=not np.any(d.warning.number))
    if closing_mode:
        checks.pop('reference_returned')
        checks['reference_carried']=hold>1.
        checks['reference_stays_installed']=bool(installed_tail) and all(installed_tail)
        checks['cover_closed_with_reference']=abs(float(d.joint('nicolet_cover_hinge').qpos[0]))<.01
        checks['sample_window_closed_with_reference']=abs(float(d.joint('nicolet_door_slide').qpos[0]))<.001
    if process:
        checks['no_unrequested_acquisition']=not process.receipts and not process.console.completed
        checks['no_unrequested_buttons']=not any(e['kind']=='physical_button' for e in process.console.events)
        if background_mode:
            checks.pop('no_unrequested_acquisition');checks.pop('no_unrequested_buttons')
            checks['completed']=failure is None and background_finished
            checks['actual_background_enter']=[e['label'] for e in process.console.events if e['kind']=='physical_button']==['BACKGROUND','ENTER']
            checks['background_physically_qualified']=len(process.receipts)==1 and bool(process.background)
            checks['walking_to_key_handoff']=station_controller is not None and len(station_controller.events)==1
        (out/'device_process.json').write_text(json.dumps(dict(events=process.console.events,receipts=process.receipts,
            final_status=process.console.operator_status(),configuration_id=prepared_setup.configuration_id,
            prepared_initial_condition=True,real_OMNIC_executed=False,scientific_spectra_generated=False),indent=2)+'\n')
    report=dict(scope=__doc__,passed_development_diagnostic=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        failure=failure,simulated_seconds=float(d.time),wall_seconds=time.monotonic()-begun,events=events,peaks=peaks,
        violations=violations[:10],replacement_error_m=replacement,hold_s=hold,return_hold_s=return_hold,
        intermediate_port_audit_samples=len(mount_tail),final_mount_audit=audit.diagnostics,
        installation_during_closing_samples=len(installed_tail),reference_cycle=contract['reference_cycle'],
        numerical_timestep_changes=timestep_events,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        qualified_complete_experiment=False,qualified_reference_installation=False,independent_replay_required=True)
    if process:report['device_process_sha256']=sha(out/'device_process.json')
    if background_mode:
        np.savez_compressed(out/'station_sensors.npz',**({k:np.array([v[k] for v in station_sensors]) for k in station_sensors[0]} if station_sensors else {}))
        (out/'station_controller_record.json').write_text(json.dumps(station_controller.record() if station_controller else {},indent=2)+'\n')
        (out/'camera_manifest.json').write_text(json.dumps(cameras,indent=2)+'\n')
        report.update(station_sensors_sha256=sha(out/'station_sensors.npz'),
            station_controller_record_sha256=sha(out/'station_controller_record.json'),camera_manifest_sha256=sha(out/'camera_manifest.json'),
            background_continuation=True,background_completed=background_finished)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
