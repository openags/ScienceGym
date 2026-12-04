"""Try a rim pickup/return from an actually retained grasp and observed geometry.

Development experiment, not complete-demo credit. The full recorded plant state
is preserved at initialization. RGB-D memory supplies the stationary specimen
and tip locations; only robot sensors and public geometry drive motor commands.
The previous fixture supplies relative finger commands, never replacement poses.
Native object truth is used solely by the private failure/acceptance monitor.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from carry_station_localization import localize_station
from device_contact_scope import sha
from retained_rim_controller import RimCycle
from observations import robot_joints
from tool_cameras import ToolCameras, HeadDepthCamera



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['source', 'independent', 'robot', 'grasp', 'memory', 'observation', 'recipe', 'output']:
        parser.add_argument(name, type=Path)
    parser.add_argument('--grip-feedback',action='store_true',help='Use encoder/motor load feedback with tangential finger retention instead of prerecorded closing increments')
    parser.add_argument('--load-gated-lift',action='store_true',help='Wait for the original closing-force targets before lifting; no stronger force target')
    parser.add_argument('--rim-inset-m',type=float,default=.0004,help='Declared entry depth within the source-inferred 1.7 mm uncoated copper rim')
    parser.add_argument('--experimental-narrow-rim-margin',action='store_true',
        help='Explicit alternate grasp target up to 1.65 mm inside the 1.7 mm bare rim; coating contact remains forbidden')
    parser.add_argument('--lift-start-s',type=float,default=20.,help='Lift after rim engagement; omit the post-closure squeeze dwell when it loads the slide')
    parser.add_argument('--physics-timestep',type=float,choices=[.0002,.00005],default=.0002,
                        help='Explicit native timestep candidate; 50 microseconds resolves the authored 100 microsecond tip-contact time constant')
    parser.add_argument('--closure-wrist-rise-m',type=float,default=0.,help='Declared sub-millimetre wrist compensation for asymmetric tweezer closure; no live object-state feedback')
    parser.add_argument('--grip-gain',type=float,default=None,help='Explicit closing-phase load feedback gain; bounded by the original tool actor range, separate from carrying defaults')
    parser.add_argument('--closed-thumb-target-n',type=float,default=3.3,
        help='Closing effort target candidate, 2.4–3.3 N; finger contact acceptance remains 4 N')
    parser.add_argument('--closure-wrist-advance-m',type=float,default=0.,help='Late-closing spring/entry compensation hypothesis, bounded to 0.4 mm; native coating/contact acceptance remains unchanged')
    parser.add_argument('--observed-clamp-plane',action='store_true',help='Align the midplane of the two observed distal CAD faces before entering the rim; no native object-state feedback')
    parser.add_argument('--planar-flexure-prior',type=Path,help='Unposed matching source CAD and planar hinge declaration; constrains relative twist in partial surface fits')
    parser.add_argument('--observed-return',action='store_true',help='Observe the lifted coupon, level it, reobserve and plan replacement from its wrist-relative pose')
    parser.add_argument('--return-clearance-m',type=float,default=.0002)
    parser.add_argument('--load-gated-release',action='store_true',help='Keep the landed coupon still until own finger load estimates converge before retreat')
    parser.add_argument('--unverified-approach-source',action='store_true',help='Use a fresh-state work/hover runtime diagnostic without transferring qualification; independent argument must be -')
    parser.add_argument('--sleep-idle-references',action='store_true',help='Candidate native contact-wake sleep for the unattended gold reference and protective cup')
    a = parser.parse_args()
    max_inset=.00165 if a.experimental_narrow_rim_margin else .0015
    if not 2.4<=a.closed_thumb_target_n<=3.3:parser.error('Closing effort target must be 2.4–3.3 N')
    if a.closed_thumb_target_n!=3.3 and (not a.grip_feedback or a.load_gated_lift):
        parser.error('Alternate closing target requires live feedback and the ungated lift candidate')
    if not .0003<=a.rim_inset_m<=max_inset:parser.error('Rim target exceeds the declared nominal margin')
    if a.load_gated_lift and not (a.load_gated_release and a.observed_return and a.grip_feedback):
        parser.error('Lift feedback requires the sensed-grip, observed-return and release-load-gate controllers')
    if not 16.<=a.lift_start_s<=20. or (a.lift_start_s!=20. and not a.grip_feedback):parser.error('An earlier lift requires live grip feedback and a 16–20 second start')
    if not 0.<=a.closure_wrist_rise_m<=.0007:parser.error('Closure compensation must not exceed the original component 0.7 mm rise')
    if a.grip_gain is not None and (not a.grip_feedback or not .00015<=a.grip_gain<=.0009):parser.error('Closing gain requires grip feedback and the original 0.00015–0.0009 range')
    if not 0.<=a.closure_wrist_advance_m<=.0004:parser.error('Late-closing advance must be between 0 and 0.4 mm')
    if a.planar_flexure_prior and not a.observed_clamp_plane:parser.error('Planar prior requires observed clamp-plane alignment')
    if a.observed_return and (not a.grip_feedback or a.lift_start_s!=17.):parser.error('Observed return requires live grip feedback and the 17 s lift')
    if not .0001<=a.return_clearance_m<=.0005:parser.error('Observed return clearance must be 0.1 to 0.5 mm')
    if a.load_gated_release and not a.observed_return:parser.error('Load-gated release requires observed return')
    if a.unverified_approach_source != (str(a.independent)=='-'):
        parser.error('An independently unverified approach source must explicitly use --unverified-approach-source and - as its independent report')
    out = a.output; out.mkdir(parents=True, exist_ok=False)
    c = json.loads((a.source/'contract.json').read_text()); r = json.loads((a.source/'review.json').read_text())
    if a.unverified_approach_source:
        assert r['passed_runtime_diagnostic'] and r['failure'] is None
        assert r['contract_sha256']==sha(a.source/'contract.json')
        assert r['trace_sha256']==sha(a.source/'trace.npz') and c['world_sha256']==sha(a.source/'world.xml')
        source_independent_sha256=None
    else:
        independent = json.loads((a.independent/'review.json').read_text())
        assert r['passed_development_diagnostic'] and independent['passed_independent_payload']
        assert independent['source_review_sha256'] == sha(a.source/'review.json')
        assert independent['source_trace_sha256'] == r['trace_sha256'] == sha(a.source/'trace.npz')
        assert independent['source_world_sha256'] == c['world_sha256'] == sha(a.source/'world.xml')
        source_independent_sha256=sha(a.independent/'review.json')
    memory = json.loads((a.memory/'review.json').read_text())
    observed = json.loads((a.observation/'review.json').read_text())
    assert memory['observed_review_sha256'] == sha(a.observation/'review.json')
    assert observed['distal_observation']['both_visible'] and observed['specimen_observation']['candidate_found']
    source_robot_sha256=c['public_model_sha256'] if a.unverified_approach_source else c['station_localization']['public_model_sha256']
    assert sha(a.robot) == memory['public_robot_sha256'] == source_robot_sha256
    if a.unverified_approach_source:
        assert c['memory_observation_sha256']==sha(a.observation/'review.json')
    memory['observed_specimen_normal'] = observed['specimen_observation']['candidate']['normal_toward_camera']
    recipe_review = json.loads((a.recipe/'review.json').read_text())
    assert recipe_review['passed_component'] and recipe_review['component_trace_sha256'] == sha(a.recipe/'component_trace.npz')
    with np.load(a.recipe/'component_trace.npz') as z: recipe = z['own_hand_feedback']
    (out/'world.xml').write_bytes((a.source/'world.xml').read_bytes())
    if a.physics_timestep!=c['physics_timestep_s']:
        xml=ET.parse(out/'world.xml');xml.find('option').set('timestep',str(a.physics_timestep));xml.write(out/'world.xml',encoding='unicode')
    reference_sleep_revision=None
    if a.sleep_idle_references:
        from idle_object_sleep import bind
        reference_sleep_revision=bind(out/'world.xml',bodies=['pike_reference','pike_reference_cap'])
    m = mujoco.MjModel.from_xml_path(str(out/'world.xml')); d = mujoco.MjData(m)
    with np.load(a.source/'trace.npz') as z:
        row = np.r_[r['simulated_seconds'],z['final_qpos'],z['final_qvel']] if a.unverified_approach_source else z['samples'][-1]
        initial_q = row[1:1+m.nq].copy(); initial_v = row[1+m.nq:].copy()
        original_time = float(row[0]); native_index = round(original_time/c['physics_timestep_s'])-1
        u0 = z['motor_controls'][native_index].copy()
    d.qpos[:] = initial_q; d.qvel[:] = initial_v; mujoco.mj_forward(m, d)
    assert m.neq == m.nmocap == m.nplugin == 0 and m.opt.timestep == a.physics_timestep
    stride=round(.001/m.opt.timestep)
    cm = mujoco.MjModel.from_xml_path(str(a.robot))
    names = [cm.joint(j).name for j in robot_joints(cm)]
    def packet():
        return dict(time_s=float(d.time), joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(), imu_gyro=d.sensor('imu_angular_velocity').data.copy(), depth=None)
    camera = ToolCameras(m)
    try: images = camera.read(d)
    finally: camera.close()
    source_localization=c['localization'] if a.unverified_approach_source else c['station_localization']
    initial_xy = np.array(source_localization['corrected_estimated_position_m'][:2])
    own, localization = localize_station(cm, packet(), images['head_depth'], initial_xy)
    prior = json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    alignment=None
    if a.observed_clamp_plane:
        from observed_rim_alignment import infer_alignment, planar_flexure_prior
        shape=a.grasp/'object_shape_source/tool_shape.glb'
        assert sha(shape)==prior['tool_shape_sha256']==observed['source_shape_sha256']
        planar=planar_flexure_prior(a.planar_flexure_prior,shape) if a.planar_flexure_prior else None
        alignment=infer_alignment(observed,shape,own.site('right_wrist_reference').xmat.reshape(3,3),planar)
        if planar is not None:
            (out/'public_unposed_tool.xml').write_bytes((a.planar_flexure_prior/'tool.xml').read_bytes())
    actor_type=RimCycle;extra={}
    if a.observed_return:
        from observed_rim_return import ObservedRimReturn
        actor_type=ObservedRimReturn
        if a.load_gated_release:
            from load_gated_rim_return import LoadGatedRimReturn
            actor_type=LoadGatedRimReturn
        if a.load_gated_lift:
            from grasp_gated_rim_return import GraspGatedRimReturn
            actor_type=GraspGatedRimReturn
        parts=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
        extra=dict(worktop_geom=next(p['geom'] for p in parts if p['source_part']=='cary_bench_worktop'),
            return_clearance_m=a.return_clearance_m)
    actor = actor_type(cm, own, u0, prior, memory, recipe,grip_feedback=a.grip_feedback,rim_inset_m=a.rim_inset_m,lift_start_s=a.lift_start_s,closure_wrist_rise_m=a.closure_wrist_rise_m,grip_gain=a.grip_gain,closure_wrist_advance_m=a.closure_wrist_advance_m,plane_alignment=alignment,closed_thumb_target_n=a.closed_thumb_target_n,**extra)
    np.savez_compressed(out/'initial_observation.npz', **images, **{k:v for k,v in packet().items() if k != 'depth'})
    files = [Path(__file__).name, 'retained_rim_controller.py', 'held_arm_approach.py', 'balance.py', 'conic_balance.py', 'robot_separation.py',
             'rolling_foot_odometry.py', 'odometry.py', 'observations.py', 'carry_station_localization.py',
             'map_localization.py', 'tool_cameras.py', 'sensor_rendering.py']
    if a.grip_feedback:files.append('retained_grip_feedback.py')
    if a.observed_clamp_plane:files.append('observed_rim_alignment.py')
    if a.observed_return:files.extend(['observed_rim_return.py','coupon_camera_observation.py','optical_coupon_observation.py'])
    if a.load_gated_release:files.append('load_gated_rim_return.py')
    if a.load_gated_lift:files.append('grasp_gated_rim_return.py')
    if a.sleep_idle_references:files.append('idle_object_sleep.py')
    for name in files: (out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    contract = dict(scope=__doc__, world_sha256=sha(out/'world.xml'), source_run=str(a.source.resolve()),
        source_review_sha256=sha(a.source/'review.json'), source_independent_sha256=source_independent_sha256,
        source_is_unverified_approach_diagnostic=bool(a.unverified_approach_source),source_qualification_transferred=False,
        idle_reference_sleep_revision=reference_sleep_revision,
        source_trace_sha256=sha(a.source/'trace.npz'), retained_state_time_s=original_time,
        source_world_sha256=c['world_sha256'], all_initial_positions_and_velocities_retained=True,
        initial_qpos=initial_q.tolist(), initial_qvel=initial_v.tolist(), physics_timestep_s=float(m.opt.timestep),
        timestep_revision=dict(previous_s=c['physics_timestep_s'],candidate_s=float(m.opt.timestep),
            geometry_mass_friction_and_contact_parameters_unchanged=True,qualification_transferred=False,
            selected_scene_changed=False,source='https://mujoco.readthedocs.io/en/stable/computation/'),
        initial_observation_sha256=sha(out/'initial_observation.npz'), localization=localization,
        memory_sha256=sha(a.memory/'review.json'), observation_sha256=sha(a.observation/'review.json'),
        recipe_sha256=sha(a.recipe/'component_trace.npz'), recipe_use='Not used; own-hand load feedback' if a.grip_feedback else 'Relative finger-command increments only',
        hand_control='Encoder/motor effort normal-load feedback and tangential retention' if a.grip_feedback else 'Recorded relative closing increments with inertia-bounded motor feedback',
        declared_rim_inset_m=a.rim_inset_m,source_inferred_uncoated_rim_width_m=.0017,
        nominal_coating_clearance_before_compensation_m=.0017-a.rim_inset_m,
        experimental_narrow_rim_margin=bool(a.experimental_narrow_rim_margin),
        grasp_target_changed_not_contact_acceptance=bool(a.experimental_narrow_rim_margin),
        coating_clearance_is_not_a_perception_error_bound=True,
        inferred_closure_wrist_rise_m=a.closure_wrist_rise_m,
        inferred_late_closure_wrist_advance_m=a.closure_wrist_advance_m,
        compensation_assumption='Late closing retracts the effective bite; hand translation is a development feedforward hypothesis, not live sample tracking',
        maximum_wrist_command_equivalent_inset_m=a.rim_inset_m+a.closure_wrist_advance_m,
        observed_plane_alignment=alignment,
        closing_load_feedback_gain_m_per_n_s=actor.grip_feedback.gain if actor.grip_feedback is not None else None,
        closed_thumb_target_n=a.closed_thumb_target_n,
        closing_force_targets_n=actor.grip_feedback.closed_force_target.tolist() if actor.grip_feedback is not None else None,
        reference_closing_prior_sha256=sha(a.recipe/'tool_prior.json'),
        schedule_s=dict(lower_outside=[1.,5.],insert=[5.,7.],close=[8.,17.],lift=[a.lift_start_s,a.lift_start_s+3.],
                        replace=[a.lift_start_s+4.5,a.lift_start_s+7.5],open=[a.lift_start_s+7.5,a.lift_start_s+9.5],
                        withdraw=[a.lift_start_s+10.,a.lift_start_s+12.],raise_clear=[a.lift_start_s+12.,a.lift_start_s+15.],end=actor.duration),
        insertion_offset_m=actor.insertion.tolist(), native_object_state_input=False, controller_isolated=False,
        stationary_specimen_and_retained_tip_memory_are_hypotheses=True,
        source_sha256={n:sha(out/n) for n in files}, resets_after_initialization=0,
        preceding_continuity_credited=False, complete_demo_qualified=False)
    contract['observed_return']=dict(native_rgbd_mode=[1280,720],camera_sampling_period_s=.5,
        observation_after_own_sensor_update=True,worktop_geom=extra['worktop_geom'],
        inferred_release_clearance_m=a.return_clearance_m,maximum_normal_correction_rad=.2,
        original_geometric_perception_gates_retained=True,private_pose_input=False) if a.observed_return else None
    if a.observed_return:contract['schedule_s']=actor.schedule()
    if a.load_gated_release:contract['observed_return']['release_load_gate']=dict(maximum_load_error_n=.04,stable_seconds=.5,deadline_s=47.,native_contact_input=False)
    if a.load_gated_lift:contract['observed_return']['grasp_load_gate']=dict(maximum_load_error_n=.08,stable_seconds=.3,earliest_s=17.,deadline_s=25.,target_force_proxy_n=[3.3,1.485,1.815],native_contact_input=False)
    (out/'contract.json').write_text(json.dumps(contract, indent=2)+'\n')
    def tree(name):
        ids = {m.body(name).id}
        for b in range(m.nbody):
            if m.body_parentid[b] in ids: ids.add(b)
        return ids
    robot, tool = tree('pelvis'), tree('tweezer'); coupon = m.body('optical_witness_white').id
    fingers = {m.body(x['body']).id for x in prior['robot_contact_features']}
    relevant = np.isin(m.geom_bodyid, list(robot|tool|{coupon}))
    imported = json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    initial_sample = d.body(coupon).xpos.copy(); force = np.zeros(6)
    qa = m.jnt_qposadr[m.actuator_trnid[:,0]]; ranges = m.jnt_range[m.actuator_trnid[:,0]]
    hand_names=[m.joint(int(m.actuator_trnid[i,0])).name for i in actor.right]
    controls=[]; samples=[]; packets=[]; hand_feedback=[]; camera_frames=[]; failure=None
    peaks=dict(coupon_penetration_m=0., finger_load_n=0., coupon_lift_m=0., tool_drift_m=0.)
    held_s=supported_s=0.; violations=[]; next_camera=.5; started=time.monotonic()
    w=d.body('right_wrist_yaw_link'); tool_relative=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
    camera=HeadDepthCamera(m)
    sample_camera=ToolCameras(m,height=720,width=1280) if a.observed_return else None
    (out/'camera_frames').mkdir(); mujoco.mju_threadpool(d,4)
    try:
        for step in range(round(actor.duration/m.opt.timestep)):
            if step%stride == 0:
                obs=packet();sample_images=None
                if d.time >= next_camera-1e-8:
                    obs['depth']=camera.read(d); name=f'{len(camera_frames):05d}.npz'
                    saved=dict(head_depth=obs['depth'])
                    if sample_camera is not None and actor.wants_sample_image(float(d.time)):
                        sample_images=sample_camera.read(d)
                        saved.update(sample_head_rgb=sample_images['head_rgb'],sample_head_depth=sample_images['head_depth'])
                    np.savez_compressed(out/'camera_frames'/name,**saved)
                    camera_frames.append(dict(file=name, sha256=sha(out/'camera_frames'/name), time_s=float(d.time)))
                    next_camera+=.5
                try:
                    command=actor.torque(obs)
                    if sample_images is not None:actor.observe_sample(float(d.time),sample_images)
                except (ValueError, RuntimeError) as error:failure=str(error);break
                packets.append({k:v for k,v in obs.items() if k!='depth'})
            # Native encoder/velocity sensor values at every physics step.
            positions=np.array([d.sensor(n+'_encoder').data[0] for n in hand_names])
            velocities=np.array([d.sensor(n+'_velocity').data[0] for n in hand_names])
            hand_feedback.append(np.r_[d.time,positions,velocities]);d.ctrl[:]=command;controls.append(command.copy())
            mujoco.mj_step(m,d); loads={b:0. for b in fingers}; support=False; tool_contact=False
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)]; gs=list(map(int,contact.geom)); bodies=set(map(int,m.geom_bodyid[gs])); ns=[m.geom(g).name for g in gs]
                mujoco.mj_contactForce(m,d,int(ci),force)
                grip=bool(tool&bodies and fingers&bodies)
                sole=bool(floors&set(gs)) and any('ankle_roll_link_collision' in n for n in ns)
                if contact.dist < (-.001 if sole else -.00025 if grip else -.00002):
                    violations.append(dict(time_s=float(d.time),parts=ns,depth_m=-float(contact.dist)))
                if grip:
                    for b in fingers&bodies:loads[b]+=max(0.,float(force[0]))
                if coupon in bodies:
                    peaks['coupon_penetration_m']=max(peaks['coupon_penetration_m'],-float(contact.dist))
                    if any(n.startswith('optical_paint_coat') for n in ns) and bool((robot|tool)&bodies):
                        failure='Tool or robot touched the painted face'
                    if force[0]>.001:
                        tool_contact|=bool(tool&bodies);support|=bool(bodies-{coupon}-tool)
                if tool&bodies and not grip and len(tool&bodies)==1 and coupon not in bodies and force[0]>.05:
                    failure='Unintended tool support'
            peaks['finger_load_n']=max(peaks['finger_load_n'],max(loads.values()))
            lift=float(d.body(coupon).xpos[2]-initial_sample[2]);peaks['coupon_lift_m']=max(peaks['coupon_lift_m'],lift)
            if tool_contact and not support and lift>.005:held_s+=m.opt.timestep
            if d.time>actor.duration-1. and support and not tool_contact:supported_s+=m.opt.timestep
            w=d.body('right_wrist_yaw_link');rel=w.xmat.reshape(3,3).T@(d.body('tweezer').xpos-w.xpos)
            peaks['tool_drift_m']=max(peaks['tool_drift_m'],float(np.linalg.norm(rel-tool_relative)))
            joint_excess=float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1])))
            if violations or peaks['finger_load_n']>4. or peaks['tool_drift_m']>.003 or joint_excess>.001:
                failure=failure or 'Native contact, grip, slip or joint limit failed'
            if np.any(d.xfrc_applied) or np.any(d.qfrc_applied) or np.any(d.warning.number):failure='External force or numerical warning'
            if d.body('pelvis').xmat[8]<np.cos(.2) or initial_q[2]-d.qpos[2]>.05:failure='Body balance boundary failed'
            if step%stride==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
            if failure:break
            if step%round(1./m.opt.timestep)==0:print(json.dumps(dict(time_s=float(d.time),**peaks)),flush=True)
    finally:
        camera.close();actor.close()
        if sample_camera is not None:sample_camera.close()
    np.savez_compressed(out/'trace.npz',initial_qpos=initial_q,initial_qvel=initial_v,
                        final_qpos=d.qpos.copy(),final_qvel=d.qvel.copy(),samples=np.array(samples),motor_controls=np.array(controls))
    np.savez_compressed(out/'sensors.npz',**{k:np.array([v[k] for v in packets]) for k in packets[0]})
    np.savez_compressed(out/'hand_feedback.npz',samples=np.array(hand_feedback))
    if actor.grip_feedback is not None:np.savez_compressed(out/'grip_observer.npz',samples=np.array(actor.grip_feedback.history))
    (out/'camera_frames/index.json').write_text(json.dumps(camera_frames,indent=2)+'\n')
    if a.observed_return:(out/'sample_observations.json').write_text(json.dumps(actor.observation_events,indent=2)+'\n')
    if a.load_gated_release:(out/'release_feedback.json').write_text(json.dumps(actor.release_events,indent=2)+'\n')
    if a.load_gated_lift:(out/'grasp_feedback.json').write_text(json.dumps(actor.grasp_events,indent=2)+'\n')
    displacement=float(np.linalg.norm(d.body(coupon).xpos-initial_sample))
    checks=dict(completed=failure is None and d.time>=actor.duration-1e-8,lifted=peaks['coupon_lift_m']>.005,
        unsupported_tool_hold=held_s>=1.,returned_to_support=supported_s>=.5,return_position=displacement<.001,
        physical_bounds=failure is None)
    if a.observed_return:checks['observed_return_plans']=actor.level_plan is not None and actor.return_plan is not None
    if a.load_gated_release:checks['release_load_converged']=actor.release_time is not None
    if a.load_gated_lift:checks['grasp_load_converged_before_lift']=actor.lift_time is not None
    report=dict(passed_development_diagnostic=all(checks.values()),checks=checks,failure=failure,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,peaks=peaks,
        unsupported_tool_hold_s=held_s,final_supported_s=supported_s,sample_displacement_m=displacement,
        violations=violations[:10],contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),
        sensors_sha256=sha(out/'sensors.npz'),hand_feedback_sha256=sha(out/'hand_feedback.npz'),
        camera_index_sha256=sha(out/'camera_frames/index.json'),independent_replay_required=True,complete_demo_qualified=False)
    if a.observed_return:report['sample_observations_sha256']=sha(out/'sample_observations.json')
    if a.load_gated_release:report['release_feedback_sha256']=sha(out/'release_feedback.json')
    if a.load_gated_lift:report['grasp_feedback_sha256']=sha(out/'grasp_feedback.json')
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed_development_diagnostic','checks','failure','simulated_seconds','peaks']}),flush=True)
    raise SystemExit(0 if report['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
