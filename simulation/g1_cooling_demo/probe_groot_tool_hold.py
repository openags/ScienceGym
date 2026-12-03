"""Test the pinned GR00T body policy while retaining an executed Dex3 grasp.

This component begins from a recorded held-tool pose. It does not execute or
credit tool pickup. Upper-body joint targets preserve the recorded holding
torques at initialization; only native encoders and IMU drive subsequent motor
commands. The tool remains passive and full-plant contacts are privately checked.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load
from groot_walking_actor import GrootWalkingActor
from observations import robot_joints
from walking_actor import SDK_JOINTS

HERE=Path(__file__).resolve().parent


def descendants(model,name):
    bodies={model.body(name).id}
    for b in range(model.nbody):
        if int(model.body_parentid[b]) in bodies:bodies.add(b)
    return bodies


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','tool_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--recorded-time',type=float,default=55.5)
    p.add_argument('--duration',type=float,default=6.)
    p.add_argument('--heading-gain',type=float,default=1.2)
    p.add_argument('--heading-integral-gain',type=float,default=0.)
    p.add_argument('--contact-point-odometry',action='store_true',help='Estimate base velocity from source foot spheres and encoders/IMU; no native contact feedback')
    p.add_argument('--settle-position-feedback',action='store_true',help='Bounded estimated-position correction during GR00T parking')
    p.add_argument('--stationary-support',action='store_true',help='Blend to constrained motor standing when estimated feet are level at a coarse waypoint')
    p.add_argument('--stationary-heading-target',action='store_true',help='Constrained parking tracks the declared heading; bounded hysteresis prevents motor-controller chatter')
    p.add_argument('--backward-speed',type=float,default=0.)
    p.add_argument('--station-route',type=Path,
        help='Use the encoder/IMU constrained station walker instead of GR00T; grasp initialization remains explicitly preheld')
    p.add_argument('--station-depth-goal',type=Path,
        help='Localize from native head depth after a verified carrying route, then step to a public work pose')
    p.add_argument('--station-arm-plan',type=Path,help='Execute a screened inspection arm path after a verified held-station source; no preceding continuity credit')
    p.add_argument('--station-arm-candidate',default='0.090')
    p.add_argument('--station-arm-position-integral',action='store_true',help='Bounded 2 mm own-wrist position feedback integral; no object pose input')
    p.add_argument('--station-arm-visual-map',action='store_true',help='Correct own XY from native head depth at 2 Hz while moving the held tool')
    p.add_argument('--station-arm-heading-integral',action='store_true',help='Bounded IMU yaw feedback during the arm move; preserve the original final heading limit')
    p.add_argument('--groot-route',type=Path,
        help='Encoder/IMU coarse waypoints with official GR00T legs; final manipulation positioning is not credited')
    p.add_argument('--carrying-posture',action='store_true',
        help='Use an eight-second motor-driven transition into a wrist-beside-torso carrying pose before stepping')
    p.add_argument('--friction-impedance-ratio',type=float,choices=[10.,100.],
        help='Explicit alternate elliptic friction solver configuration; no geometry, friction coefficient or acceptance change and no prior qualification transfer')
    p.add_argument('--source-carry-prefix',action='store_true',
        help='Use the verified carrying pause before a later tool-return-position failure; no source success is transferred')
    p.add_argument('--held-station-source',type=Path,
        help='Initialize from the last saved posture of an independently replayed loaded station component; still no pickup credit')
    p.add_argument('--held-station-replay',type=Path)
    p.add_argument('--sole-contact-response',type=Path,
        help='Explicit source sole/floor numerical response candidate; unchanged geometry and 1 mm acceptance bound')
    p.add_argument('--hold-waist',action='store_true',
        help='Use motor position feedback to retain the manipulation waist posture while GR00T drives the legs')
    a=p.parse_args()
    if not 0.<a.duration<=(300. if a.station_route or a.groot_route or a.station_depth_goal else 20.) or not 0.<=a.backward_speed<=.15:p.error('Invalid hold/retreat diagnostic bounds')
    if a.station_arm_plan and (not a.held_station_source or a.station_route or a.groot_route or a.station_depth_goal or a.backward_speed or a.hold_waist or a.carrying_posture):p.error('Arm inspection requires only a verified held-station source and an arm plan')
    if a.station_arm_position_integral and not a.station_arm_plan:p.error('Wrist position integral requires a screened arm plan')
    if a.station_arm_visual_map and not a.station_arm_plan:p.error('Arm map feedback requires a screened arm plan')
    if a.station_arm_heading_integral and not a.station_arm_plan:p.error('Arm heading feedback requires a screened arm plan')
    if a.station_depth_goal and (not a.held_station_source or a.station_route or a.groot_route or a.backward_speed or a.hold_waist or a.carrying_posture):
        p.error('Depth station arrival requires only a verified held route source and a public station goal')
    if a.groot_route and (a.station_route or a.backward_speed or a.hold_waist):p.error('GR00T route uses its own velocity and waist commands')
    if a.contact_point_odometry and not a.groot_route:p.error('Contact-point odometry is currently scoped to the GR00T route')
    if a.settle_position_feedback and not a.groot_route:p.error('Position parking is currently scoped to the GR00T route')
    if a.stationary_support and not (a.groot_route and a.contact_point_odometry):p.error('Stationary support requires contact-point route odometry')
    if a.stationary_heading_target and not a.stationary_support:p.error('Parking heading requires stationary support')
    if a.station_route and (a.backward_speed or a.hold_waist):p.error('Station route uses its own constrained body controller')
    if a.carrying_posture and not a.station_route:p.error('Carrying posture requires the station controller')
    if (a.held_station_source is None)!=(a.held_station_replay is None):
        p.error('A held station source requires its independent replay')
    scene,source,out=a.scene.resolve(),a.tool_run.resolve(),a.output.resolve()
    binding=json.loads((scene/'binding.json').read_text());c=json.loads((source/'contract.json').read_text())
    assert not binding['collision_plugins'] and binding['world_sha256']==sha(scene/'world.xml')
    physical=json.loads((source/'physical_review.json').read_text())
    if a.source_carry_prefix:
        assert [name for name,passed in physical['checks'].items() if not passed]==['returned_tool']
        events=json.loads((source/'events.json').read_text())
        begin=next(e['time_s'] for e in events if e.get('phase')=='carry_pause')
        end=next(e['time_s'] for e in events if e.get('phase')=='carry_walk_back')
        if not begin<=a.recorded_time<end:raise ValueError('Only the recorded carrying pause may seed this diagnostic')
    else:assert physical['passed']
    assert json.loads((source/'controller_replay.json').read_text())['passed']
    load(c.get('collision_plugins',[]),sha(HERE/'frozen_collision_plugins.py'))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));m.opt.timestep=.0002
    original_impratio=float(m.opt.impratio)
    if a.friction_impedance_ratio is not None:
        assert m.opt.cone==mujoco.mjtCone.mjCONE_ELLIPTIC
        m.opt.impratio=a.friction_impedance_ratio
    sole_revision=None
    if a.sole_contact_response:
        request=json.loads(a.sole_contact_response.read_text())
        import_parts=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
        floor_names={v['geom'] for v in import_parts if v['source_part'] in
            {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
        pair_map={frozenset([m.geom(int(m.pair_geom1[i])).name,m.geom(int(m.pair_geom2[i])).name]):i for i in range(m.npair)}
        changes=[]
        for change in request['changed']:
            names=change['geoms']
            assert len(names)==2 and len(set(names)&floor_names)==1
            assert any(n.startswith(('left_ankle_roll_link_collision_','right_ankle_roll_link_collision_')) for n in names)
            index=pair_map[frozenset(names)]
            previous=np.fromstring(change['previous_solref'],sep=' ')
            selected=np.fromstring(change['candidate_solref'],sep=' ')
            assert np.array_equal(m.pair_solref[index],previous)
            assert np.array_equal(selected,[.002,1.])
            m.pair_solref[index]=selected;changes.append(change)
        assert len(changes)==32
        sole_revision=dict(source_revision_sha256=sha(a.sole_contact_response),changed=changes,
            geometry_masses_friction_and_actuators_unchanged=True,physical_response_changed=True,
            acceptance_changed=False,qualification_transfer_allowed=False,manufacturer_calibrated=False)
    d=mujoco.MjData(m)
    state=json.loads((scene/'initial_state.json').read_text());d.qpos[:]=state['qpos'];d.qvel[:]=state['qvel']
    with np.load(source/'trace.npz') as z:
        index=int(np.searchsorted(z['time'],a.recorded_time));source_time=float(z['time'][index])
        q=z['qpos'][index].copy();v=z['qvel'][index].copy();u0=z['ctrl'][index].copy()
    held_record=None
    if a.held_station_source:
        held=a.held_station_source.resolve();replay=a.held_station_replay.resolve()
        hc=json.loads((held/'contract.json').read_text());hr=json.loads((held/'review.json').read_text())
        ir=json.loads((replay/'review.json').read_text())
        assert hr['passed_development_diagnostic'] and ir['passed_independent_payload']
        assert ir['source_contract_sha256']==hr['contract_sha256']==sha(held/'contract.json')
        assert ir['source_review_sha256']==sha(held/'review.json')
        assert ir['source_trace_sha256']==hr['trace_sha256']==sha(held/'trace.npz')
        assert ir['source_world_sha256']==hc['world_sha256']==sha(held/'world.xml')
        assert hc['source_tool_contract_sha256']==sha(source/'contract.json')
        assert hc['source_scene_sha256']==binding['world_sha256']
        old=mujoco.MjModel.from_xml_path(str(held/'world.xml'))
        with np.load(held/'trace.npz') as z:
            row=z['samples'][-1];source_time=float(row[0]);q=row[1:1+old.nq].copy();v=row[1+old.nq:].copy()
            native_index=round(source_time/hc['physics_timestep_s'])-1
            assert abs((native_index+1)*hc['physics_timestep_s']-source_time)<1e-8
            u0=z['motor_controls'][native_index].copy()
        held_record=dict(run=str(held),review_sha256=sha(held/'review.json'),
            independent_review_sha256=sha(replay/'review.json'),trace_sha256=sha(held/'trace.npz'),
            source_world_sha256=sha(held/'world.xml'),saved_state_time_s=source_time,
            native_control_index=native_index,preceding_continuity_credited=False)
    robot=descendants(m,'pelvis');tool=descendants(m,'tweezer')
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) not in robot|tool:continue
        name=m.joint(j).name;previous=old.joint(name);free=m.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE
        d.joint(name).qpos[:]=q[previous.qposadr[0]:previous.qposadr[0]+(7 if free else 1)]
        d.joint(name).qvel[:]=v[previous.dofadr[0]:previous.dofadr[0]+(6 if free else 1)]
    mujoco.mj_forward(m,d)
    cm=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
    assert [m.joint(int(j)).name for j in m.actuator_trnid[:,0]]==[old.joint(int(j)).name for j in old.actuator_trnid[:,0]]
    prior=dict(control_period_s=.001,speed_m_s=-a.backward_speed,stop_at_s=max(2.,a.duration-2.),
        target_body_pose_rad=[float(d.joint(n).qpos[0]) for n in SDK_JOINTS],
        hand_pose={cm.joint(j).name:float(d.joint(cm.joint(j).name).qpos[0]) for j in robot_joints(cm) if '_hand_' in cm.joint(j).name})
    policy=HERE/'locomotion_groot_policy';policy_source=json.loads((policy/'SOURCE.json').read_text())
    for item in policy_source['files']:assert sha(policy/item['path'])==item['sha256']
    actor=GrootWalkingActor(cm,policy,prior)
    names=tuple(m.joint(j).name for j in robot_joints(m))
    def observation():
        return dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy(),depth=None)
    obs=observation();baseline,_=actor.torque(obs)
    mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,actor.d,mass)
    effective=np.linalg.inv(actor.selector.T@np.linalg.solve(mass,actor.selector));values,axes=np.linalg.eigh(effective)
    root=(axes*np.sqrt(values))@axes.T;inverse=(axes/np.sqrt(values))@axes.T
    frequencies,modes=np.linalg.eigh(inverse@np.diag(actor.posture_stiffness)@inverse)
    frequencies=np.minimum(np.maximum(frequencies,0.),.25/.001**2)
    stiffness=root@(modes*frequencies)@modes.T@root
    correction=np.linalg.solve(stiffness,u0[actor.posture_motors]-baseline[actor.posture_motors])
    actor.posture_target+=correction
    posture_joints=cm.actuator_trnid[actor.posture_motors,0]
    if np.any(actor.posture_target<cm.jnt_range[posture_joints,0]) or np.any(actor.posture_target>cm.jnt_range[posture_joints,1]):
        raise ValueError('Holding targets exceed the official joint range')
    calibrated,_=actor.torque(obs);calibration_error=float(np.max(abs(calibrated[actor.posture_motors]-u0[actor.posture_motors])))
    if calibration_error>1e-8:raise ValueError('Initial holding torques cannot be retained within source motor bounds')
    hand_prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    fingers={m.body(x['body']).id for x in hand_prior['robot_contact_features']}
    robot_geom=np.isin(m.geom_bodyid,list(robot));tool_geom=np.isin(m.geom_bodyid,list(tool))
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    out.mkdir(parents=True,exist_ok=False)
    xml=ET.parse(scene/'world.xml');xml.find('option').set('timestep','.0002')
    if a.friction_impedance_ratio is not None:xml.find('option').set('impratio',str(a.friction_impedance_ratio))
    if sole_revision:
        pair_map={frozenset([v.get('geom1'),v.get('geom2')]):v for v in xml.findall('contact/pair')}
        for change in sole_revision['changed']:
            pair_map[frozenset(change['geoms'])].set('solref',change['candidate_solref'])
    xml.write(out/'world.xml',encoding='unicode')
    # The XML serialization freezes the selected source model; no parameter is
    # changed during this attempt, including contact properties and actuator limits.
    source_files=[Path(__file__),HERE/'groot_walking_actor.py',HERE/'observations.py',HERE/'walking_actor.py',HERE/'odometry.py']
    route=None;route_actor=None;groot_route_actor=None;localization_record=None;arm_actor=None;arm_record=None
    if a.station_arm_plan:
        from held_arm_approach import HeldArmApproach
        from carry_station_localization import localize_station
        from tool_cameras import ToolCameras
        plan_review=json.loads((a.station_arm_plan/'review.json').read_text())
        assert plan_review['public_robot_sha256']==sha(source/'controller_model/world.xml')
        assert plan_review['initial_estimate_sha256']==sha(a.station_arm_plan/'initial_estimate.npz')
        with np.load(a.station_arm_plan/'initial_estimate.npz') as z:initial_xy=z['qpos'][:2].copy()
        camera=ToolCameras(m)
        try:images=camera.read(d)
        finally:camera.close()
        own,localization_record=localize_station(cm,obs,images['head_depth'],initial_xy)
        tool_mass=float(hand_prior['known_tool_mass_kg']);tool_com=np.array(hand_prior['known_tool_com_in_wrist_m'])
        arm_actor=HeldArmApproach(cm,own.qpos.copy(),own.qvel.copy(),u0,a.station_arm_plan,
            a.station_arm_candidate,tool_mass,tool_com,motion_seconds=a.duration-4.,position_integral_gain=2. if a.station_arm_position_integral else 0.,visual_map_feedback=a.station_arm_visual_map,heading_integral_gain=.5 if a.station_arm_heading_integral else 0.)
        feet=np.mean([own.site(s+'_sole').xpos[:2] for s in ['left','right']],axis=0)
        forward=own.body('pelvis').xmat.reshape(3,3)[:,0]
        goal=dict(foot_center_xy_m=feet.tolist(),heading_rad=float(np.arctan2(forward[1],forward[0])))
        route=[dict(kind='walk',goal_xy_m=feet.tolist(),step_length_m=.04)]
        np.savez_compressed(out/'station_localization_inputs.npz',**images,**{k:v for k,v in obs.items() if k!='depth'},initial_estimated_xy_m=initial_xy)
        (out/'station_goal.json').write_text(json.dumps(goal,indent=2)+'\n')
        localization_record.update(sensor_inputs_sha256=sha(out/'station_localization_inputs.npz'),
            station_goal_sha256=sha(out/'station_goal.json'),public_model_sha256=sha(source/'controller_model/world.xml'),
            public_tool_mass_kg=tool_mass,public_tool_com_in_wrist_m=tool_com.tolist(),
            generated_route=route,preceding_route_independently_verified=True)
        (out/'station_localization.json').write_text(json.dumps(localization_record,indent=2)+'\n')
        arm_actor.planning.qpos[:]=arm_actor.path[-1];mujoco.mj_kinematics(cm,arm_actor.planning)
        target=arm_actor.planning.site('right_wrist_reference')
        arm_record=dict(plan=str(a.station_arm_plan.resolve()),plan_review_sha256=sha(a.station_arm_plan/'review.json'),
            candidate=a.station_arm_candidate,paths_sha256=sha(a.station_arm_plan/'paths.npz'),
            duration_s=a.duration,target_position_m=target.xpos.tolist(),target_rotation=target.xmat.reshape(3,3).tolist(),
            final_position_tolerance_m=.003,final_rotation_tolerance_rad=.03,handed_tool_tip_pose_qualified=False,
            position_integral_gain_s=arm_actor.position_integral_gain,position_integral_limit_m=.002,
            heading_integral_gain_s=arm_actor.heading_integral_gain,heading_integral_limit_rad=.03,
            native_map_feedback=a.station_arm_visual_map,camera_period_s=.5 if a.station_arm_visual_map else None)
        if arm_actor.whole_body_path:
            arm_record.update(whole_body_path=True,target_root_height_m=float(arm_actor.path[-1,2]),
                root_height_tolerance_m=.004,posture_source='Public model path from observed own state; both feet and held right wrist constrained; empty left arm follows the torso')
        source_files.extend(HERE/n for n in ['held_arm_approach.py','carry_station_localization.py','map_localization.py',
            'rolling_foot_odometry.py','tool_cameras.py','sensor_rendering.py','map_localization.py','balance.py','conic_balance.py','robot_separation.py'])
    if a.station_route or a.station_depth_goal:
        from payload_station_controller import PayloadStationController
        if a.station_depth_goal:
            from carry_station_localization import localize_station,station_route
            from tool_cameras import ToolCameras
            camera=ToolCameras(m)
            try:images=camera.read(d)
            finally:camera.close()
            own,localization_record=localize_station(cm,obs,images['head_depth'],hr['navigation']['last_estimated_xy_m'])
            goal=json.loads(a.station_depth_goal.read_text());route=station_route(cm,own,goal)
            cq=own.qpos.copy();cv=own.qvel.copy()
            tool_mass=float(hand_prior['known_tool_mass_kg']);tool_com=np.array(hand_prior['known_tool_com_in_wrist_m'])
            np.savez_compressed(out/'station_localization_inputs.npz',head_depth=images['head_depth'],
                head_rgb=images['head_rgb'],**{k:v for k,v in obs.items() if k!='depth'},
                initial_estimated_xy_m=hr['navigation']['last_estimated_xy_m'])
            (out/'station_goal.json').write_bytes(a.station_depth_goal.read_bytes())
            localization_record.update(sensor_inputs_sha256=sha(out/'station_localization_inputs.npz'),
                station_goal_sha256=sha(out/'station_goal.json'),public_model_sha256=sha(source/'controller_model/world.xml'),
                public_tool_mass_kg=tool_mass,public_tool_com_in_wrist_m=tool_com.tolist(),
                generated_route=route,preceding_route_independently_verified=True)
            (out/'station_localization.json').write_text(json.dumps(localization_record,indent=2)+'\n')
            source_files.extend(HERE/n for n in ['carry_station_localization.py','map_localization.py',
                'rolling_foot_odometry.py','tool_cameras.py','sensor_rendering.py'])
        else:
            route=json.loads(a.station_route.read_text())
            cq=np.zeros(cm.nq);cv=np.zeros(cm.nv)
            for j in range(cm.njnt):
                name=cm.joint(j).name;free=cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE
                cq[cm.jnt_qposadr[j]:cm.jnt_qposadr[j]+(7 if free else 1)]=d.joint(name).qpos
                cv[cm.jnt_dofadr[j]:cm.jnt_dofadr[j]+(6 if free else 1)]=d.joint(name).qvel
            wrist=d.body('right_wrist_yaw_link')
            tool_com=wrist.xmat.reshape(3,3).T@(d.subtree_com[m.body('tweezer').id]-wrist.xpos)
            tool_mass=float(m.body_subtreemass[m.body('tweezer').id])
        route_actor=PayloadStationController(cm,cq,cv,u0,route,tool_mass,tool_com,a.carrying_posture)
        source_files.extend(HERE/n for n in ['payload_station_controller.py','quasistatic_station_route.py',
            'quasistatic_turning.py','quasistatic_walking.py','balance.py','conic_balance.py','robot_separation.py'])
    if a.groot_route:
        from groot_payload_controller import GrootPayloadController
        groot_route_actor=GrootPayloadController(cm,policy,obs,u0,backward_speed=0.,duration=a.duration,
            navigation_request=json.loads(a.groot_route.read_text()),initial_map_xy=d.qpos[:2],
            heading_gain=a.heading_gain,heading_integral_gain=a.heading_integral_gain,
            contact_point_odometry=a.contact_point_odometry,settle_position_feedback=a.settle_position_feedback,
            stationary_support=a.stationary_support,stationary_heading_target=a.stationary_heading_target)
        source_files.extend(HERE/n for n in ['groot_payload_controller.py','groot_carry_navigation.py','rolling_foot_odometry.py'])
        if a.stationary_support:source_files.extend(HERE/n for n in ['groot_parking_controller.py','balance.py','conic_balance.py'])
        if a.stationary_heading_target:source_files.extend(HERE/n for n in ['quasistatic_turning.py','quasistatic_walking.py'])
    for file in source_files:(out/file.name).write_bytes(file.read_bytes())
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();initial_root=d.qpos[:3].copy()
    heading=d.body('pelvis').xmat.reshape(3,3)[:2,0].copy();heading/=np.linalg.norm(heading)
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_scene_sha256=sha(scene/'world.xml'),
        source_tool_contract_sha256=sha(source/'contract.json'),source_tool_trace_sha256=sha(source/'trace.npz'),
        source_recorded_time_s=source_time,source_sha256={f.name:sha(out/f.name) for f in source_files},
        source_overall_physical_passed=physical['passed'],source_carry_prefix=a.source_carry_prefix,
        source_success_transferred=False,
        held_station_initialization=held_record,
        sole_contact_response_candidate=sole_revision,
        policy_source=policy_source,prior=prior,initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        upper_target_correction_rad=correction.tolist(),initial_holding_torque_error_nm=calibration_error,
        preheld_tool_initialization=True,tool_acquisition_credited=False,physics_timestep_s=.0002,
        body_transition_s=2.,body_transition_feedback='Native encoders with official policy gains around recorded own-joint holding pose and motor torques',
        minimum_retreat_m=.1 if a.backward_speed>0. else 0.,initial_horizontal_heading=heading.tolist(),
        waist_control='Recorded own-joint posture with motor feedback' if a.hold_waist else 'Official GR00T output',
        plant_resets_after_initialization=0,qualified_complete_experiment=False)
    contract.update(controller_kind='quasistatic_loaded_station' if route else 'groot_legs_with_posture',station_route=route)
    if localization_record is not None:
        contract.update(station_localization_sha256=sha(out/'station_localization.json'),
            initial_map_pose_source='Native head depth registered against the public map after preceding estimated XY',
            station_localization=localization_record)
    if groot_route_actor is not None:
        contract.update(controller_kind='groot_coarse_carrying_route',
            heading_gain=a.heading_gain,heading_integral_gain=a.heading_integral_gain,
            contact_point_odometry=a.contact_point_odometry,
            settle_position_feedback=a.settle_position_feedback,
            stationary_support=a.stationary_support,
            stationary_heading_target=a.stationary_heading_target,
            groot_waypoints=groot_route_actor.navigation.goals,groot_route_request_sha256=sha(a.groot_route),
            coarse_root_goal_tolerance_m=.10,coarse_final_heading_tolerance_rad=.06,
            final_horizontal_speed_limit_m_s=.05,final_yaw_rate_limit_rad_s=.15,
            initial_map_pose_source='Explicit native-pose prior for this preheld diagnostic only',
            precise_manipulation_arrival_credited=False,
            carrying_handoff=groot_route_actor.handoff)
        (out/'groot_route_request.json').write_bytes(a.groot_route.read_bytes())
    if a.friction_impedance_ratio is not None:
        contract['numerical_friction_revision']=dict(previous_impratio=original_impratio,
            candidate_impratio=a.friction_impedance_ratio,geometry_mass_friction_coefficients_unchanged=True,
            physical_acceptance_unchanged=True,qualification_transfer_allowed=False,
            selected_scene_unchanged=True,
            rationale='Test suppression of soft-constraint tangential creep before long carried manipulation; exact sticking is not assumed.',
            source='https://mujoco.readthedocs.io/en/stable/modeling.html#preventing-slip')
    if a.carrying_posture:
        contract['carrying_posture_transition']=dict(duration_s=8.,wrist_offset_in_initial_heading_m=[.28,-.22,.30],
            waist_target_rad=[0.,0.,0.],com_height_change_m=.015,execution='Native motors, sensors and passive tool contacts',
            joint_planning_margin_rad=.03,joint_planning_frequency_rad_s=20.,physical_acceptance_unchanged=True)
    if route:
        contract.update(scope='Preheld-tool component: native sensor-based station route with constrained body control; no pickup or preceding continuity credit',
            body_transition_s=0.,body_transition_feedback='Constrained full-body motor control',waist_control='Constrained full-body motor control')
        contract['policy_source']=None
    if arm_record is not None:contract.update(scope='Preheld-tool arm inspection after native camera localization; no pickup, preceding route continuity or sample manipulation credit',
        controller_kind='held_arm_inspection',arm_inspection=arm_record)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    controls=[];samples=[];packets=[];violations=[];failure=None;held_seconds=0.;force=np.zeros(6)
    peaks=dict(other=0.,grip=0.,sole=0.,finger_force=0.,tool_wrist_drift=0.,joint=0.,tilt=0.,drop=0.)
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    begun=time.monotonic();mujoco.mju_threadpool(d,4)
    body_initial_position=obs['joint_position'][actor.body_encoders[:15]].copy()
    body_initial_velocity=obs['joint_velocity'][actor.body_encoders[:15]].copy()
    arm_camera=None;camera_frames=[];next_camera_time=.5
    if a.station_arm_visual_map:
        from tool_cameras import HeadDepthCamera
        arm_camera=HeadDepthCamera(m);(out/'arm_camera_frames').mkdir()
    for step in range(round(a.duration/.0002)):
        if step%5==0:
            obs=observation()
            if arm_camera is not None and obs['time_s']>=next_camera_time-1e-8:
                obs['depth']=arm_camera.read(d);name=f'{len(camera_frames):05d}.npz'
                np.savez_compressed(out/'arm_camera_frames'/name,head_depth=obs['depth'])
                camera_frames.append(dict(time_s=obs['time_s'],sensor_index=len(packets),file=name,sha256=sha(out/'arm_camera_frames'/name)))
                next_camera_time=obs['time_s']+.5
            if arm_actor is not None:
                try:command=arm_actor.torque(obs)
                except (ValueError,RuntimeError) as error:failure=str(error);break
            elif groot_route_actor is not None:
                try:command=groot_route_actor.torque(obs)
                except (ValueError,RuntimeError) as error:failure=str(error);break
            elif route_actor is not None:
                try:command=route_actor.torque(obs)
                except (ValueError,RuntimeError) as error:failure=str(error);break
            else:
                command,_=actor.torque(obs);x=float(np.clip(d.time/2.,0.,1.));blend=x*x*(3-2*x)
                lower=actor.body_motors[:15]
                hold=u0[lower]+actor.kp*(body_initial_position-obs['joint_position'][actor.body_encoders[:15]])-actor.kd*(obs['joint_velocity'][actor.body_encoders[:15]]-body_initial_velocity)
                command[lower]=(1.-blend)*hold+blend*command[lower]
                if a.hold_waist:command[lower[12:15]]=hold[12:15]
            command=np.clip(command,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
            d.ctrl[:]=command;packets.append({k:val for k,val in obs.items() if k!='depth'})
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        loads={b:0. for b in fingers};foreign=False
        for ci in np.flatnonzero(np.any((robot_geom|tool_geom)[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));bodies=set(map(int,m.geom_bodyid[g]));parts=[m.geom(x).name for x in g]
            tool_touch=bool(tool.intersection(bodies));grip=tool_touch and bool(fingers.intersection(bodies))
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            kind='sole' if sole else 'grip' if grip else 'other';peaks[kind]=max(peaks[kind],-float(contact.dist))
            if contact.dist<(-.001 if sole else -.00025 if grip else -.00002):violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
            mujoco.mj_contactForce(m,d,int(ci),force)
            if grip:
                for body in fingers.intersection(bodies):loads[body]+=max(0.,float(force[0]))
            elif tool_touch and len(bodies&tool)==1 and force[0]>.05:foreign=True
        if min(loads.values())>.1 and not foreign:held_seconds+=.0002
        peaks['finger_force']=max(peaks['finger_force'],max(loads.values()))
        wrist=d.body('right_wrist_yaw_link');current=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
        peaks['tool_wrist_drift']=max(peaks['tool_wrist_drift'],float(np.linalg.norm(current-relative)))
        peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],float(initial_root[2]-d.qpos[2]))
        if step%5==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
        if violations or peaks['finger_force']>4. or peaks['joint']>.001 or peaks['tilt']>.2 or peaks['drop']>.05 or peaks['tool_wrist_drift']>.003 or foreign or np.any(d.warning.number):
            failure='Physical holding, collision, motor position or body boundary failed';break
        if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='External force detected';break
        if route_actor is not None and route_actor.walker.finished and d.time-route_actor.walker.parking_time>=2.:break
        if groot_route_actor is not None and groot_route_actor.navigation.finished:break
        if step%5000==0:
            progress=dict(time_s=float(d.time),held_seconds=held_seconds,drift_m=peaks['tool_wrist_drift'])
            if groot_route_actor is not None:progress.update(navigation_phase=groot_route_actor.navigation.phase,waypoint_index=groot_route_actor.navigation.index)
            print(json.dumps(progress),flush=True)
    if arm_camera is not None:
        arm_camera.close()
        for record,event in zip(camera_frames,arm_actor.map_events):record.update(event)
        (out/'arm_camera_frames/index.json').write_text(json.dumps(camera_frames,indent=2)+'\n')
        arm_record['camera_index_sha256']=sha(out/'arm_camera_frames/index.json')
    if arm_actor is not None:arm_actor.close()
    np.savez_compressed(out/'trace.npz',samples=np.array(samples),motor_controls=np.array(controls),initial_qpos=initial_q,initial_qvel=initial_v)
    np.savez_compressed(out/'sensors.npz',**{k:np.array([v[k] for v in packets]) for k in packets[0]})
    retreat=-float(np.dot(d.qpos[:2]-initial_root[:2],heading))
    checks=dict(completed=failure is None and d.time>=a.duration-1e-8,held_three_fingers=held_seconds>=.9*a.duration,
        collision_bounds=not violations,passive_tool_retained=peaks['tool_wrist_drift']<=.003,
        commanded_retreat_achieved=retreat>=contract['minimum_retreat_m'] if a.backward_speed>0. else True)
    foot_error=None;navigation_record=None
    if arm_actor is not None:
        from scipy.spatial.transform import Rotation
        wrist=d.site('right_wrist_reference')
        position_error=float(np.linalg.norm(wrist.xpos-arm_record['target_position_m']))
        rotation_error=float(np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@np.array(arm_record['target_rotation']).T).as_rotvec()))
        checks.update(arm_target_reached=position_error<arm_record['final_position_tolerance_m'] and rotation_error<arm_record['final_rotation_tolerance_rad'])
        if arm_record.get('whole_body_path'):
            checks['working_stance_height']=abs(float(d.qpos[2])-arm_record['target_root_height_m'])<arm_record['root_height_tolerance_m']
        np.savez_compressed(out/'arm_tracking.npz',tracking=np.array(arm_actor.tracking))
        arm_record=dict(arm_record,final_position_error_m=position_error,final_rotation_error_rad=rotation_error,
            tracking_sha256=sha(out/'arm_tracking.npz'))
    if route_actor is not None:
        feet=np.mean([d.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0)
        foot_error=float(np.linalg.norm(feet-route[-1]['goal_xy_m']))
        checks.update(completed=failure is None and route_actor.walker.finished and foot_error<.02,
            held_three_fingers=held_seconds>=.9*d.time)
    if groot_route_actor is not None:
        from groot_carry_navigation import yaw,wrap
        nav=groot_route_actor.navigation;goal=nav.goals[-1]
        root_error=float(np.linalg.norm(d.qpos[:2]-goal['xy_m']))
        heading_error=abs(wrap(yaw(d.qpos[3:7])-goal['yaw_rad']))
        checks.update(completed=failure is None and nav.finished,
            held_three_fingers=held_seconds>=.9*d.time,
            coarse_root_goal_reached=root_error<contract['coarse_root_goal_tolerance_m'],
            coarse_final_heading=heading_error<contract['coarse_final_heading_tolerance_rad'],
            settled_after_route=np.linalg.norm(d.qvel[:2])<contract['final_horizontal_speed_limit_m_s'] and
                abs(d.qvel[5])<contract['final_yaw_rate_limit_rad_s'])
        navigation_record=dict(events=nav.events,finished=nav.finished,phase=nav.phase,
            last_estimated_xy_m=nav.position.tolist(),native_final_xy_m=d.qpos[:2].tolist(),
            final_odometry_error_m=float(np.linalg.norm(nav.position-d.qpos[:2])),
            native_root_goal_error_m=root_error,native_heading_error_rad=heading_error,
            precise_manipulation_arrival_credited=False)
        if groot_route_actor.parking is not None:navigation_record['stationary_support_events']=groot_route_actor.parking.events
        (out/'navigation_record.json').write_text(json.dumps(navigation_record,indent=2)+'\n')
    review=dict(scope=contract['scope'],passed_development_diagnostic=bool(all(checks.values())),checks=checks,failure=failure,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-begun,peaks=peaks,violations=violations[:10],
        held_seconds=held_seconds,root_translation_m=(d.qpos[:3]-initial_root).tolist(),
        measured_retreat_m=retreat,
        foot_center_goal_error_m=foot_error,route_events=[] if route_actor is None else route_actor.walker.events,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),sensors_sha256=sha(out/'sensors.npz'),
        independent_replay_required=True,qualified_loaded_navigation=False,qualified_complete_experiment=False)
    if navigation_record is not None:
        review.update(navigation=navigation_record,navigation_record_sha256=sha(out/'navigation_record.json'))
    if arm_record is not None:review['arm_inspection']=arm_record
    review['checks']={name:bool(value) for name,value in review['checks'].items()}
    (out/'review.json').write_text(json.dumps(review,indent=2)+'\n');print(json.dumps(review),flush=True)
    raise SystemExit(0 if review['passed_development_diagnostic'] else 1)


if __name__=='__main__':main()
