"""Run an isolated full-G1 tool pickup attempt in the existing laboratory.

Starts at an explicitly authored posture. An observed-approach station enables
native cameras and a separate visual actor. Neither execution mode grants
task-branch or repeated-reliability qualification by itself.
"""
import argparse
import hashlib
import json
from pathlib import Path
import pickle
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from hand_touch import read as read_touch
from isolation import prepare
from observations import robot_joints

HERE = Path(__file__).resolve().parent


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def plain(value):
    if isinstance(value, np.ndarray): return value.tolist()
    if isinstance(value, np.generic): return value.item()
    raise TypeError(type(value).__name__)


def run(station, output, duration, close_timeout=6., thumb_force=.6, lift_force=.5, approach_feedforward=False, carry_distance=None, carry_thumb_force=None, prepare_only=False, carry_load_abort=None, carry_preload_before_lift=False, carry_command_excursion=None, carry_finger_load_compensation=False, carry_body_joint_damper=False, carry_prelift_dwell=None, carry_body_withdrawal=False, carry_support_inset=0., carry_proximal_preshape=0., contact_cone=None, contact_impratio=None, release_extra_opening=.04, release_driver_openings=None, release_load_feedback=False, observe_optical_coupon=False, release_clearance_height=0., release_preserve_posture=False, tool_lift_height=.03, register_optical_map=False, return_base_after_release=False, grip_force_deadband=0., loaded_hand_damping_scale=1., hand_contact_impedance=None, tool_squeeze_force=None, grasp_proximal_preshape=0., inspect_held_tool=False, grasp_driver_excursion=.15, resolve_tool_pose_ambiguity=False, release_compensation_decay=0., lower_clearance_height=0., tool_force_ramp=0., lower_xy_offset=None, tool_cartesian_fingers=False, tool_force_band=.15, tool_normal_gain=.0003, tool_index_fraction=.5, physics_timestep=None, physics_threads=0, sleep_idle_keys=False, loaded_station_route=None, groot_loaded_seconds=0., sole_contact_response=None, groot_handoff_seconds=2., groot_carry_com_change=.015, groot_carry_wrist_height=.30, groot_heading_gain=1.2, groot_navigation_route=None, carrying_station_goal=None, stationary_heading_target=False, carrying_station_arm=None, carrying_station_stand=None, sleep_idle_references=False, carry_raise_height=.05, carry_constrained_raise=False, groot_arm_alignment=None, contact_noslip_iterations=None, public_static_equipment_map=None, sample_tip_response_time=None):
    station, output = Path(station).resolve(), Path(output).resolve()
    if physics_timestep is not None and physics_timestep not in {.0001,.0002,.00025,.0005,.001}:
        raise ValueError('Physics step must divide the unchanged 1 ms control period')
    if physics_threads not in {0,2,4,8}:raise ValueError('Use zero, two, four or eight physics worker threads')
    if sample_tip_response_time is not None:
        if carrying_station_stand is None or not .0001<=sample_tip_response_time<=.001:
            raise ValueError('Terminal contact revision requires a declared sample task and 0.1 to 1 ms response')
        if not json.loads(Path(carrying_station_stand).read_text()).get('sample_approach',{}).get('retained_cycle'):
            raise ValueError('Terminal contact revision requires a retained specimen cycle')
    review = json.loads((station/'review.json').read_text())
    assert review['passed_initial_scene_checks']
    contract = json.loads((station/'contract.json').read_text())
    dex3 = contract.get('hand_kind') == 'unitree_three_finger'
    if hand_contact_impedance is not None and (not dex3 or not .95<=hand_contact_impedance<=.9999):
        raise ValueError('Fingertip/tool compliance trial requires Dex3 and impedance 0.95 to 0.9999')
    if not abs(grasp_proximal_preshape)<=.08 or (grasp_proximal_preshape and (not dex3 or carry_distance is not None)):
        raise ValueError('Supported grasp preshape requires a non-carry Dex3 task and at most 0.08 rad')
    if not .15<=grasp_driver_excursion<=.30 or (grasp_driver_excursion!=.15 and not grasp_proximal_preshape):
        raise ValueError('Extended grasp command envelope requires supported preshape and 0.15 to 0.30 rad')
    if tool_cartesian_fingers and tool_squeeze_force is None:
        raise ValueError('Coordinated fingers require a tool-stroke task')
    if not .03<=tool_force_band<=.15 or not .00015<=tool_normal_gain<=.0009 or not .4<=tool_index_fraction<=.6:
        raise ValueError('Tool-force band, gain or load distribution outside development bounds')
    if (tool_force_band!=.15 or tool_normal_gain!=.0003 or tool_index_fraction!=.5) and not tool_cartesian_fingers:
        raise ValueError('Revised tool-force tracking requires coordinated fingers')
    if tool_squeeze_force is not None and (not dex3 or carry_distance is not None or not thumb_force<tool_squeeze_force<4.):
        raise ValueError('Free-tool stroke requires Dex3, no carrying, and a larger force target below 4 N')
    visual = bool(contract.get('observed_approach',False))
    if visual: assert dex3
    if resolve_tool_pose_ambiguity and not visual:raise ValueError('Pose ambiguity resolution requires native visual pickup')
    if inspect_held_tool and (not visual or carry_distance is not None or tool_squeeze_force is not None):
        raise ValueError('Held-tool inspection requires the visual pickup task without carrying or tool stroke')
    if observe_optical_coupon and (not visual or not contract.get('optical_scene_binding')):
        raise ValueError('Coupon observation requires the bound visual optical station')
    if return_base_after_release and carry_distance is None:
        raise ValueError('Base return after release requires a carrying route')
    if register_optical_map and not observe_optical_coupon:
        raise ValueError('Static-map registration requires optical coupon observation')
    if approach_feedforward and not visual:raise ValueError('Approach feedforward requires a visual approach station')
    if carry_distance is not None and (not visual or not .02<=carry_distance<=.30):
        raise ValueError('Loaded stepping requires a visual station and 0.02 to 0.30 m distance')
    if carry_thumb_force is not None and (carry_distance is None or not thumb_force<=carry_thumb_force<4.):
        raise ValueError('Carrying force must be at least the pickup force and below the unchanged 4 N bound')
    if carry_load_abort is not None and (carry_distance is None or not .15<=carry_load_abort<=.7):
        raise ValueError('Carrying load observer bound must be 0.15 to 0.7 Nm; source motor bounds remain unchanged')
    if carry_constrained_raise and (carry_distance is None or not dex3):
        raise ValueError('Constrained loaded raise requires a Dex3 carrying task')
    if not .01<=carry_raise_height<=.08 or (carry_raise_height!=.05 and carry_distance is None):
        raise ValueError('Additional carrying lift requires a loaded route and 1 to 8 cm height')
    if carry_preload_before_lift and carry_distance is None:
        raise ValueError('Pre-lift carrying force requires a loaded route')
    if carry_command_excursion is not None and (carry_distance is None or not .15<=carry_command_excursion<=.30):
        raise ValueError('Carrying driver reference excursion must be 0.15 to 0.30 rad, inside source limits')
    if (carry_finger_load_compensation or carry_body_joint_damper or carry_body_withdrawal) and carry_distance is None:
        raise ValueError('Carrying feedback options require a loaded route')
    if carry_prelift_dwell is not None and (not carry_preload_before_lift or not .5<=carry_prelift_dwell<=2.):
        raise ValueError('Carrying pre-lift proxy dwell requires preloading and 0.5 to 2 seconds')
    if not 0.<=carry_support_inset<=.01 or (carry_support_inset and carry_distance is None):
        raise ValueError('Support inset requires a carrying route and 0 to 10 mm')
    if not abs(carry_proximal_preshape)<=.08 or (carry_proximal_preshape and not carry_preload_before_lift):
        raise ValueError('Finger preshape requires supported preload and magnitude at most 0.08 rad')
    if loaded_station_route is not None and (carry_distance is None or not carry_preload_before_lift):
        raise ValueError('Loaded station route requires visual carrying with supported preload')
    if not .25<=groot_carry_wrist_height<=.40 or not .6<=groot_heading_gain<=4.:raise ValueError('Invalid carrying height or heading gain')
    if not -.08<=groot_carry_com_change<=.02:raise ValueError('GR00T carrying COM change must be between -80 and 20 mm')
    if not 2.<=groot_handoff_seconds<=6. or (groot_loaded_seconds and groot_loaded_seconds-groot_handoff_seconds<4.):
        raise ValueError('GR00T handoff needs 2 to 6 seconds and at least 4 seconds remaining')
    if stationary_heading_target and groot_navigation_route is None:
        raise ValueError('Stationary heading target requires a carrying route')
    if carrying_station_stand is not None and carrying_station_arm is None:
        raise ValueError('Work-stance transition requires preceding carrying/arrival/inspection')
    if carrying_station_arm is not None and carrying_station_goal is None:
        raise ValueError('Inspection arm handoff requires continuous station arrival')
    if carrying_station_goal is not None and groot_navigation_route is None:
        raise ValueError('Fine station arrival requires a continuous carrying route')
    if groot_navigation_route is not None and not groot_loaded_seconds:
        raise ValueError('A navigation route requires the continuous GR00T carrying mode')
    if groot_loaded_seconds and (loaded_station_route is None or not 6.<=groot_loaded_seconds<=(300. if groot_navigation_route else 20.) or sole_contact_response is None):
        raise ValueError('GR00T carrying requires posture handoff, declared sole response and bounded duration')
    if contact_cone not in (None,'elliptic','pyramidal'):
        raise ValueError('Unknown contact cone')
    if contact_impratio is not None and (contact_cone!='elliptic' or not 1.<=contact_impratio<=100.):
        raise ValueError('Contact impedance ratio experiment requires elliptic cones and ratio 1 to 100')
    if contact_noslip_iterations is not None and contact_noslip_iterations not in {0,1,3}:
        raise ValueError('NoSlip diagnostic requires zero, one or three iterations')
    if groot_arm_alignment is not None and not groot_loaded_seconds:
        raise ValueError('Carrying arm alignment requires the continuous GR00T transport mode')
    if not 0. <= release_extra_opening <= .08:
        raise ValueError('Release opening must remain within the existing 0 to 0.08 rad controller range')
    if release_driver_openings is not None:
        release_driver_openings=np.asarray(release_driver_openings,dtype=float)
        if (not dex3 or release_driver_openings.shape!=(3,) or
                not np.isfinite(release_driver_openings).all() or
                np.any(release_driver_openings<0) or np.any(release_driver_openings>.08)):
            raise ValueError('Dex3 release requires three driver openings, each within 0 to 0.08 rad')
    if not .02<=tool_lift_height<=.06 or (tool_lift_height!=.03 and not dex3):
        raise ValueError('Requested Dex3 tool lift must be between 20 and 60 mm')
    if not 0<=grip_force_deadband<=.1 or (grip_force_deadband and not dex3):
        raise ValueError('Dex3 force-feedback deadband must be 0 to 0.1 N')
    if not 1<=loaded_hand_damping_scale<=2 or (loaded_hand_damping_scale!=1. and not dex3):
        raise ValueError('Loaded Dex3 hand damping scale must be 1 to 2')
    if dex3: assert 0 < lift_force < thumb_force < 4.
    if release_load_feedback and not dex3:
        raise ValueError('Release motor-load feedback is implemented only for the Dex3 actor')
    if not (release_compensation_decay==0. or .05<=release_compensation_decay<=.5) or (release_compensation_decay and not dex3):
        raise ValueError('Dex3 release compensation decay must be disabled or 0.05 to 0.5 seconds')
    if not 0.<=lower_clearance_height<=.004 or (lower_clearance_height and not dex3):
        raise ValueError('Dex3 lowering clearance must be 0 to 4 mm')
    if not (tool_force_ramp==0. or .25<=tool_force_ramp<=3.) or (tool_force_ramp and tool_squeeze_force is None):
        raise ValueError('Tool force ramp requires tool actuation and 0.25 to 3 seconds')
    if lower_xy_offset is not None:
        lower_xy_offset=np.asarray(lower_xy_offset,dtype=float)
        if not dex3 or lower_xy_offset.shape!=(2,) or not np.isfinite(lower_xy_offset).all() or np.linalg.norm(lower_xy_offset)>.006:
            raise ValueError('Dex3 lowering XY correction must stay within 6 mm')
    if release_preserve_posture and not dex3:
        raise ValueError('Preserving release posture requires the Dex3 actor')
    if not 0<=release_clearance_height<=.004 or (release_clearance_height and not dex3):
        raise ValueError('Dex3 release clearance height must be 0 to 4 mm')
    actor_module = 'dex3_tool_actor' if dex3 else 'tool_grasp_actor'
    if visual: actor_module='visual_tool_actor'
    if carry_distance is not None:actor_module='carry_tool_actor'
    if inspect_held_tool:actor_module='inspection_tool_actor'
    if loaded_station_route is not None:actor_module='pickup_transport_actor'
    if groot_loaded_seconds:actor_module='pickup_groot_actor'
    active_inspection=(None if carrying_station_stand is None else
        json.loads(Path(carrying_station_stand).read_text()).get('active_retained_inspection'))
    if active_inspection is not None:
        if not groot_loaded_seconds:raise ValueError('Active retained inspection requires the continuous carrying actor')
        actor_module='active_pickup_sample_actor'
    assert sha(station/'contract.json') == review['contract_sha256']
    assert sha(station/'world.xml') == contract['plant_sha256']
    assert sha(station/'robot_predictor.xml') == contract['predictor_sha256']
    inputs = json.loads((station/'model_inputs.json').read_text())
    assert sha(station/'model_inputs.json') == contract['inputs_sha256']
    for name, digest in inputs.items(): assert sha(name) == digest
    output.mkdir(parents=True, exist_ok=False)
    snapshot = output/'source_snapshot'; snapshot.mkdir()
    extra_modules=[actor_module+'.py','conic_balance.py']
    if active_inspection is not None:
        extra_modules.extend(['pickup_groot_actor.py','active_inspection_sample_suffix.py',
            'observed_distal_surfaces.py','settled_grasp_gate.py','gravity_balanced_grip.py','centered_grip_cycle.py',
            'wrench_balanced_grip.py','adaptive_cycle_completion.py','wrench_sample_actor.py','sample_completion_window.py',
            'retained_tool_opening.py','observed_sample_lift_gate.py'])
    if visual:extra_modules.extend(['dex3_tool_actor.py','tool_observation.py','tool_pose.py','tool_approach_planning.py',
        'ftir_hand.py','joint_rrt.py','robot_source_meshes.py','source_proximity.py','tool_cameras.py','sensor_rendering.py'])
    if carry_distance is not None:extra_modules.extend(['visual_tool_actor.py','quasistatic_walking.py'])
    if loaded_station_route is not None:
        extra_modules.extend(['carry_tool_actor.py','payload_station_controller.py','quasistatic_station_route.py',
            'quasistatic_turning.py','robot_separation.py'])
    if groot_loaded_seconds:
        extra_modules.extend(['pickup_transport_actor.py','groot_payload_controller.py','groot_walking_actor.py','walking_actor.py','odometry.py'])
    if groot_arm_alignment is not None:
        extra_modules.extend(['groot_alignment_controller.py','gravity_aligned_carry.py','held_arm_planning.py','device_contact_scope.py'])
    if groot_navigation_route is not None:
        extra_modules.extend(['groot_carry_navigation.py','carry_lateral_feedback.py','rolling_foot_odometry.py','groot_parking_controller.py'])
    if carrying_station_goal is not None:extra_modules.extend(['carry_station_localization.py','map_localization.py'])
    entry_preparation=(carrying_station_goal is not None and
        json.loads(Path(carrying_station_goal).read_text()).get('prepare_carried_arm_entry',False))
    if entry_preparation:
        if public_static_equipment_map is None:raise ValueError('Station-entry clearance requires the declared fixed-equipment map')
        extra_modules.extend(['station_entry_tuck.py','arrival_carry_clearance.py','held_arm_approach.py',
            'held_arm_planning.py','device_contact_scope.py'])
    if carrying_station_arm is not None:extra_modules.extend(['held_arm_approach.py','held_arm_planning.py','device_contact_scope.py'])
    if carrying_station_stand is not None:
        extra_modules.extend(['held_stance_planning.py','held_stance_transition.py'])
        if json.loads(Path(carrying_station_stand).read_text()).get('sample_approach') is not None:
            extra_modules.extend(['retained_sample_approach.py','observed_rim_planning.py','retained_rim_observation.py',
                'held_tool_observation.py','distal_tweezer_observation.py','optical_coupon_observation.py'])
            if json.loads(Path(carrying_station_stand).read_text())['sample_approach'].get('retained_cycle') is not None:
                extra_modules.extend(['observed_rim_alignment.py','observed_rim_return.py','coupon_camera_observation.py',
                    'retained_rim_controller.py','retained_grip_feedback.py'])
                if json.loads(Path(carrying_station_stand).read_text())['sample_approach']['retained_cycle'].get('load_gated_release'):
                    extra_modules.append('load_gated_rim_return.py')
                if json.loads(Path(carrying_station_stand).read_text())['sample_approach']['retained_cycle'].get('load_gated_lift'):
                    extra_modules.append('grasp_gated_rim_return.py')
    if inspect_held_tool:extra_modules.extend(['visual_tool_actor.py','carry_tool_actor.py','quasistatic_walking.py','held_tool_observation.py'])
    if contract.get('grasp_geometry',{}).get('own_robot_separation'):extra_modules.append('robot_separation.py')
    if observe_optical_coupon:extra_modules.append('optical_coupon_observation.py')
    if register_optical_map:extra_modules.append('map_localization.py')
    plugins = contract.get('collision_plugins', [])
    plant_modules = ['frozen_collision_plugins.py','process_tool_grasp_plugins.py',
                     'render_tool_grasp.py','verify_dex3_limits.py'] if plugins else []
    plant_modules.extend(['tool_replay_contacts.py','station_entry_review.py'])
    if contract.get('external_device_contacts'):plant_modules.append('laboratory_actuation.py')
    if contract.get('tool_physical_geometry'):plant_modules.append('tweezer_material_endpoints.py')
    if carrying_station_stand is not None and json.loads(Path(carrying_station_stand).read_text()).get('sample_approach',{}).get('retained_cycle') is not None:
        plant_modules.append('sample_cycle_monitor.py')
    if dex3:plant_modules.extend(['tool_contact_guard.py','sample_cycle_monitor.py','sample_contact_checks.py'])
    if hand_contact_impedance is not None:plant_modules.append('hand_tool_contact_compliance.py')
    if sample_tip_response_time is not None:plant_modules.extend(['sample_tip_response_revision.py','probe_tip_contact_response.py'])
    if sleep_idle_keys:plant_modules.append('idle_key_sleep.py')
    if sleep_idle_references:plant_modules.append('idle_object_sleep.py')
    if public_static_equipment_map is not None:
        plant_modules.extend(['public_equipment_map_boundary.py','build_public_static_equipment_map.py'])
    for name in sorted(set(['run_tool_grasp.py','verify_tool_grasp.py','balance.py','observations.py','hand_touch.py','isolation.py','isolation_probe.py',*extra_modules,*plant_modules])):
        shutil.copyfile(HERE/name, snapshot/name)
    if plugins or dex3:
        source_urdf = HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
        shutil.copyfile(source_urdf, snapshot/source_urdf.name)
    for name in ['world.xml', 'model_inputs.json']:
        shutil.copyfile(station/name, output/name)
    solver_revision=None
    if contact_cone is not None or physics_timestep is not None or contact_noslip_iterations is not None:
        xml=ET.parse(output/'world.xml');option=xml.getroot().find('option')
        before=dict(option.attrib)
        if contact_cone is not None:option.set('cone',contact_cone)
        if contact_noslip_iterations is not None:option.set('noslip_iterations',str(contact_noslip_iterations))
        if physics_timestep is not None:option.set('timestep',str(physics_timestep))
        if contact_impratio is not None:option.set('impratio',str(contact_impratio))
        xml.write(output/'world.xml',encoding='unicode')
        solver_revision=dict(source_model_sha256=contract['plant_sha256'],
            source_option_attributes=before,selected_option_attributes=dict(option.attrib),
            documentation='https://mujoco.readthedocs.io/en/stable/modeling.html#preventing-slip',
            purpose='Closed-loop physics sensitivity trial; friction, geometry, mass, controller period and acceptance limits are retained',
            qualification_transfer_allowed=False)
    shutil.copyfile(HERE/'runs/ftir_approach_11/laboratory_import.json', output/'laboratory_import.json')
    (output/'controller_model').mkdir()
    public_map_review=None;static_map_manifest=None
    if public_static_equipment_map is None:
        shutil.copyfile(station/'robot_predictor.xml', output/'controller_model/world.xml')
    else:
        public_map_path=Path(public_static_equipment_map).resolve()
        public_map_review=json.loads((public_map_path/'review.json').read_text())
        if public_map_review['public_input_sha256']!=sha(station/'robot_predictor.xml'):
            raise ValueError('Fixed equipment map starts from a different public robot')
        if public_map_review['world_sha256']!=sha(public_map_path/'world.xml'):
            raise ValueError('Declared equipment map bytes changed')
        shutil.copyfile(public_map_path/'world.xml',output/'controller_model/world.xml')
        static_map_manifest=output/'controller_model/static_equipment_manifest.json'
        shutil.copyfile(public_map_path/'review.json',static_map_manifest)
    if plugins:
        from frozen_collision_plugins import load, require_stateless
        load(plugins, sha(snapshot/'frozen_collision_plugins.py'))
    compliance_revision=None
    if hand_contact_impedance is not None:
        from hand_tool_contact_compliance import bind
        compliance_revision=bind(output/'world.xml',[r['body'] for r in contract['robot_contact_features']],hand_contact_impedance)
    sleep_revision=None
    if sleep_idle_keys:
        from idle_key_sleep import bind
        sleep_revision=bind(output/'world.xml')
    sole_revision=None
    if sole_contact_response:
        requested=json.loads(Path(sole_contact_response).read_text())
        xml=ET.parse(output/'world.xml')
        parts=json.loads((output/'laboratory_import.json').read_text())['parts']
        floors={v['geom'] for v in parts if v['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
        pairs={frozenset([v.get('geom1'),v.get('geom2')]):v for v in xml.findall('contact/pair')}
        for change in requested['changed']:
            names=change['geoms'];assert len(set(names)&floors)==1
            assert any(n.startswith(('left_ankle_roll_link_collision_','right_ankle_roll_link_collision_')) for n in names)
            pair=pairs[frozenset(names)]
            assert np.array_equal(np.fromstring(pair.get('solref'),sep=' '),np.fromstring(change['previous_solref'],sep=' '))
            assert change['candidate_solref']=='0.002 1'
            pair.set('solref',change['candidate_solref'])
        assert len(requested['changed'])==32
        xml.write(output/'world.xml',encoding='unicode')
        sole_revision=dict(source_revision_sha256=sha(sole_contact_response),changed=requested['changed'],
            geometry_masses_friction_and_actuators_unchanged=True,physical_response_changed=True,
            acceptance_changed=False,qualification_transfer_allowed=False,manufacturer_calibrated=False)
    reference_sleep_revision=None
    if sleep_idle_references:
        from idle_object_sleep import bind
        reference_sleep_revision=bind(output/'world.xml',bodies=['pike_reference','pike_reference_cap'])
    sample_tip_revision=None
    if sample_tip_response_time is not None:
        from sample_tip_response_revision import bind
        sample_tip_revision=bind(output,sample_tip_response_time)
    model = mujoco.MjModel.from_xml_path(str(output/'world.xml')); data = mujoco.MjData(model)
    if physics_threads:mujoco.mju_threadpool(data,physics_threads)
    if plugins: require_stateless(model)
    data.qpos[:] = contract['initial_qpos']; data.qvel[:] = contract['initial_qvel']
    mujoco.mj_forward(model, data)
    robot = mujoco.MjModel.from_xml_path(str(output/'controller_model/world.xml'))
    rd = mujoco.MjData(robot)
    for j in range(robot.njnt): rd.joint(robot.joint(j).name).qpos[:] = data.joint(robot.joint(j).name).qpos
    if public_map_review is not None:
        from public_equipment_map_boundary import validate
        validate(robot,output/'controller_model/world.xml',static_map_manifest)
        mujoco.mj_forward(robot,rd)
        for item in public_map_review['added_geometries']:
            actual=model.geom(item['geom']).id;public=robot.geom(item['geom']).id
            if (np.max(abs(data.geom_xpos[actual]-rd.geom_xpos[public]))>1e-10 or
                    np.max(abs(data.geom_xmat[actual]-rd.geom_xmat[public]))>1e-10):
                raise ValueError('Declared fixed equipment moved relative to its public map: '+item['geom'])
    actuation=None
    if contract.get('external_device_contacts'):
        if not dex3 or contract['external_device_contacts']!={'vacuum_pen_suction':'idle_only'}:
            raise ValueError('Tool trial permits only the explicitly idle external pen channel')
        from laboratory_actuation import LaboratoryActuation
        actuation=LaboratoryActuation(model,robot,vacuum_contact=True)
        assert robot.nu==43 and model.nu==44
        actuation.idle_devices(data)
    else:assert model.nu == robot.nu == (43 if dex3 else 41)
    prior_dir = output/'policy_source'; prior_dir.mkdir()
    prior_path = prior_dir/'tool_prior.json'
    prior = dict(initial_robot_qpos=rd.qpos.tolist(), close_timeout_s=close_timeout,
        scope='Authored robot initial posture and map origin only; no tool pose or plant object state',
        vision_and_approach_qualified=False)
    if dex3:
        prior.update({k: contract[k] for k in ['robot_contact_features','closing_drivers','closing_signs']})
        prior['hold_force_proxy_n']=[thumb_force,thumb_force/2,thumb_force/2]
        prior['lift_force_proxy_threshold_n']=[lift_force,lift_force/2,lift_force/2]
        prior['release_extra_opening_rad']=release_extra_opening
        if release_driver_openings is not None:
            prior['release_driver_openings_rad']=release_driver_openings.tolist()
        if release_load_feedback:
            prior['release_load_feedback']=True
        if release_preserve_posture:
            prior['release_preserve_posture']=True
        if release_compensation_decay:
            prior['release_compensation_decay_s']=release_compensation_decay
        if release_clearance_height:
            prior['release_clearance_height_m']=release_clearance_height
        prior['tool_lift_height_m']=tool_lift_height
        if lower_clearance_height:prior['lower_clearance_height_m']=lower_clearance_height
        if lower_xy_offset is not None:prior['lower_xy_offset_m']=lower_xy_offset.tolist()
        if grip_force_deadband:prior['grip_force_deadband_n']=grip_force_deadband
        if loaded_hand_damping_scale!=1.:prior['loaded_hand_damping_scale']=loaded_hand_damping_scale
        if tool_force_ramp:prior['tool_force_ramp_s']=tool_force_ramp
        if tool_cartesian_fingers:prior['tool_cartesian_fingers']=True
        if tool_squeeze_force is not None:
            prior['tool_squeeze_force_proxy_n']=[tool_squeeze_force,tool_squeeze_force*tool_index_fraction,
                                               tool_squeeze_force*(1-tool_index_fraction)]
        if tool_cartesian_fingers:
            prior['tool_force_relative_band']=tool_force_band
            prior['tool_cartesian_normal_gain_m_per_n_s']=tool_normal_gain
        if grasp_proximal_preshape:
            prior['grasp_proximal_preshape_rad']=grasp_proximal_preshape
            prior['grasp_driver_command_excursion_rad']=grasp_driver_excursion
        if inspect_held_tool:
            prior['tool_inspection']=dict(raise_m=.06,wrist_rotation_rad=.5,
                motion_duration_s=4.,observation_duration_s=2.,minimum_detected_frames=4)
        if resolve_tool_pose_ambiguity:prior['resolve_tool_pose_ambiguity']=True
        prior['post_release_withdrawal_m']=.02
        prior['scope'] += '; source material points on the robot hand, not object/contact observations'
    shapes=[]
    if visual:
        shape_dir=output/'object_shape_source';shape_dir.mkdir()
        shape=shape_dir/'tool_shape.glb'
        tool_shape=contract.get('unposed_tool_shape')
        source_shape=Path(tool_shape['path']) if tool_shape else HERE.parents[1]/'assets/idealtek_aa_sa_t6_v1/revisions/passive_07/rest_geometry.glb'
        if tool_shape and sha(source_shape)!=tool_shape['sha256']:
            raise ValueError('Declared unposed tool geometry changed')
        shutil.copyfile(source_shape,shape)
        shapes=[shape]
        prior.update(grasp_geometry=contract['grasp_geometry'],tool_shape_sha256=sha(shape),
            appearance_threshold_uint8=float(tool_shape['appearance_threshold_uint8']) if tool_shape else 24.,
            scope='Authored initial robot posture, public architecture and unposed tool/grasp geometry; no tool placement or arm path')
        if tool_shape and 'appearance_comparison' in tool_shape:
            prior['appearance_comparison']=tool_shape['appearance_comparison']
        if approach_feedforward:prior['approach_velocity_feedforward']=True
        if observe_optical_coupon:prior['observe_optical_coupon']=True
        if register_optical_map:prior['register_optical_static_map']=True
    if carry_distance is not None:prior['carry_distance_m']=carry_distance
    if return_base_after_release:prior['return_base_after_release']=True
    if carry_thumb_force is not None:prior['carry_hold_force_proxy_n']=[carry_thumb_force,carry_thumb_force/2,carry_thumb_force/2]
    if carry_raise_height!=.05:prior['carry_raise_height_m']=float(carry_raise_height)
    if carry_constrained_raise:prior['carry_constrained_raise']=True
    if carry_load_abort is not None:prior['carry_motor_load_abort_nm']=carry_load_abort
    if carry_preload_before_lift:prior['carry_preload_before_lift']=True
    if carry_command_excursion is not None:prior['carry_driver_command_excursion_rad']=carry_command_excursion
    if carry_finger_load_compensation:prior['carry_finger_load_compensation']=True
    if carry_body_joint_damper:prior['carry_body_joint_damper']=True
    if carry_body_withdrawal:prior['carry_body_withdrawal']=True
    if carry_support_inset:prior['carry_support_inset_m']=carry_support_inset
    if carry_proximal_preshape:prior['carry_proximal_preshape_rad']=carry_proximal_preshape
    if carry_prelift_dwell is not None:prior['carry_prelift_proxy_dwell_s']=carry_prelift_dwell
    if loaded_station_route is not None:
        from pickup_transport_actor import materialize_route
        from carry_tool_actor import public_support_prior
        request=json.loads(Path(loaded_station_route).read_text())
        materialize_route(request,np.zeros(2))
        prior['loaded_station_route']=request
        prior['carry_support_contacts']=public_support_prior(robot,
            json.loads((output/'laboratory_import.json').read_text()),.001)
        prior['carry_walk_body_posture_weight']=.1
        # Public model inertial properties at its default articulation; do not
        # expose the live tool position or infer a successful grasp here.
        canonical=mujoco.MjData(model);mujoco.mj_forward(model,canonical)
        tool=canonical.body('tweezer');tid=model.body('tweezer').id
        center=tool.xmat.reshape(3,3).T@(canonical.subtree_com[tid]-tool.xpos)
        if contract.get('unposed_tool_shape'):
            # The measured COM is root-local, while source_tool_from_wrist
            # maps into the unposed asset coordinates used by grasp fitting.
            origin=np.asarray(contract['unposed_tool_shape']['root_in_asset_m'],dtype=float)
            if origin.shape!=(3,) or not np.isfinite(origin).all():
                raise ValueError('Invalid declared tool root in source asset')
            center=center+origin
        wrist_from_tool=np.linalg.inv(np.asarray(prior['grasp_geometry']['source_tool_from_wrist']))
        prior['known_tool_mass_kg']=float(model.body_subtreemass[tid])
        prior['known_tool_com_in_wrist_m']=(wrist_from_tool[:3,:3]@center+wrist_from_tool[:3,3]).tolist()
    extra_policy_files=[];groot_policy_source=None
    if groot_loaded_seconds:
        directory=HERE/'locomotion_groot_policy'
        groot_policy_source=json.loads((directory/'SOURCE.json').read_text())
        for item in groot_policy_source['files']:
            file=directory/item['path'];assert sha(file)==item['sha256']
            extra_policy_files.append(file)
        prior['groot_loaded_transport']=dict(duration_s=groot_loaded_seconds,backward_speed_m_s=.1,handoff_seconds=groot_handoff_seconds,heading_gain=groot_heading_gain)
        if groot_arm_alignment is not None:
            from groot_alignment_controller import validate_request
            prior['groot_loaded_transport']['arm_alignment']=validate_request(json.loads(Path(groot_arm_alignment).read_text()))
        if groot_navigation_route is not None:
            from groot_carry_navigation import CarryNavigation
            navigation_request=json.loads(Path(groot_navigation_route).read_text())
            CarryNavigation(robot,mujoco.MjData(robot),np.zeros(2),np.array([1.,0.,0.,0.]),navigation_request)
            prior['groot_loaded_transport'].update(backward_speed_m_s=0.,navigation_request=navigation_request,
                heading_integral_gain=.5,contact_point_odometry=True,settle_position_feedback=True,stationary_support=True,stationary_heading_target=stationary_heading_target)
        if carrying_station_goal is not None:
            goal=json.loads(Path(carrying_station_goal).read_text())
            if not 0.<goal.get('timeout_s',180.)<=240.:raise ValueError('Invalid station arrival duration')
            prior['carrying_station_arrival']=goal
        if carrying_station_arm is not None:
            arm=json.loads(Path(carrying_station_arm).read_text())
            target=np.asarray(arm['authored_wrist_pose'],dtype=float)
            if target.shape!=(7,) or not np.isfinite(target).all() or abs(np.linalg.norm(target[3:])-1.)>1e-6:
                raise ValueError('Invalid authored inspection wrist pose')
            if not .03<=arm['height_above_target_m']<=.15 or abs(arm['inspection_roll_degrees'])>60. or not 6.<=arm['motion_seconds']<=30.:
                raise ValueError('Inspection motion outside declared approach limits')
            prior['carrying_station_arm']=arm
        if carrying_station_stand is not None:
            stand=json.loads(Path(carrying_station_stand).read_text())
            if active_inspection is not None:
                if stand.get('sample_approach') is None:raise ValueError('Active inspection requires a specimen request')
                shift=np.asarray(active_inspection['shift_world_m'],dtype=float)
                if shift.shape!=(3,) or not np.isfinite(shift).all() or np.linalg.norm(shift)>.12:
                    raise ValueError('Active inspection shift exceeds the 12 cm envelope')
                if not abs(active_inspection['roll_about_nominal_tool_axis_degrees'])<=30. or not 6.<=active_inspection['motion_seconds']<=20.:
                    raise ValueError('Active inspection rotation/duration exceeds its envelope')
            if not 0.<=stand['raise_m']<=.065 or not -.4<=stand['waist_pitch_rad']<=.4 or not 6.<=stand['motion_seconds']<=30.:
                raise ValueError('Work-stance request outside declared limits')
            if not 0.<=stand.get('base_shift_radius_m',0.)<=.05:
                raise ValueError('Work-stance translation exceeds declared limits')
            if stand['source_assembly']['public_model_sha256']!=sha(output/'controller_model/world.xml'):
                raise ValueError('Source ankle articulation classification is for a different public robot')
            sample_request=stand.get('sample_approach')
            if sample_request is not None:
                target=np.asarray(sample_request['authored_wrist_pose'],dtype=float)
                if target.shape!=(7,) or not np.isfinite(target).all() or abs(np.linalg.norm(target[3:])-1.)>1e-6:
                    raise ValueError('Invalid sample work wrist pose')
                if not .04<=sample_request['height_above_target_m']<=.12 or not .003<=sample_request['hover_m']<=.02:
                    raise ValueError('Sample approach heights exceed declared bounds')
                if any(not 6.<=sample_request[k]<=30. for k in ['work_motion_seconds','hover_motion_seconds']):
                    raise ValueError('Sample approach motion duration exceeds declared bounds')
                if not 0.<=float(sample_request.get('hover_waist_motion_limit_rad',0.))<=.05:
                    raise ValueError('Optional hover waist adjustment exceeds 0.05 rad')
                public=mujoco.MjModel.from_xml_path(str(output/'controller_model/world.xml'))
                gid=public.geom(sample_request['worktop_geom']).id
                if public.body(public.geom_bodyid[gid]).name!='lab_architecture':
                    raise ValueError('Observed specimen region must be a public architectural worktop')
                cycle=sample_request.get('retained_cycle')
                if cycle is not None:
                    closing_target=float(cycle.get('closed_thumb_target_n',3.3))
                    from retained_grip_feedback import closing_force_target
                    cycle_prior=prior if cycle.get('retained_grip_profile') is None else dict(
                        prior,retained_grip_profile=cycle['retained_grip_profile'])
                    closing_force_target(cycle_prior,closing_target)
                    if cycle.get('load_gated_lift') and not cycle.get('load_gated_release'):
                        raise ValueError('Lift load gate requires the observed return/release controller')
                    maximum_inset=.00165 if cycle.get('experimental_narrow_rim_margin') else .0015
                    if not .0003<=cycle['rim_inset_m']<=maximum_inset or not 0.<=cycle['closure_wrist_rise_m']<=.0007:
                        raise ValueError('Retained sample geometry request exceeds the original component bounds')
                    if not 0.<=float(cycle.get('closure_wrist_advance_m',0.))<=.0004:
                        raise ValueError('Late closure advance exceeds the declared 0.4 mm deformation compensation bound')
                    if not .00015<=cycle['grip_gain']<=.0009 or not .0001<=cycle['return_clearance_m']<=.0005:
                        raise ValueError('Retained sample feedback/return request exceeds the original bounds')
                    if cycle['physics_timestep_s'] not in {.00005,.000025,.0000125,float(model.opt.timestep)} or cycle['physics_timestep_s']>float(model.opt.timestep):
                        raise ValueError('The sample phase may retain the initial timestep or refine it to 50, 25 or 12.5 microseconds')
                    structure=cycle['planar_flexure_prior']
                    if structure['source_shape_sha256']!=prior['tool_shape_sha256'] or structure['source_hinge_count']!=46 or structure['native_joint_state_read'] is not False:
                        raise ValueError('The public planar source prior does not match the packaged unposed tool')
            prior['carrying_station_stand']=stand
        prior['carrying_com_height_change_m']=groot_carry_com_change
        prior['carrying_wrist_height_m']=groot_carry_wrist_height
        prior['groot_policy_directory']='/model/policy'
    prior_path.write_text(json.dumps(prior, indent=2)+'\n')
    command = [sys.executable, str(HERE/(actor_module+'.py')), '--model', str(output/'controller_model/world.xml')]
    command, environment, isolation = prepare(output, output/'controller_model/world.xml', command,
        extra_modules=extra_modules, policy_files=[prior_path,*extra_policy_files],shape_files=shapes,
        static_map_manifest=static_map_manifest)
    dt = float(model.opt.timestep); stride = round(.001/dt)
    assert abs(stride*dt-.001) < 1e-12
    run_contract = dict(scope=__doc__, station_review_sha256=sha(station/'review.json'),
        station_contract_sha256=sha(station/'contract.json'), model_sha256=sha(output/'world.xml'),
        model_inputs_sha256=sha(output/'model_inputs.json'), duration_limit_s=duration,
        laboratory_import_sha256=sha(output/'laboratory_import.json'),
        physics_period_s=dt, control_period_s=.001, balance_period_s=.01,
        physics_worker_threads=physics_threads,
        native_idle_key_sleep_revision=sleep_revision,
        native_idle_reference_sleep_revision=reference_sleep_revision,
        initial_qpos=data.qpos.tolist(), initial_qvel=data.qvel.tolist(),
        actor_access_isolated=isolation['passed'], controller_fields=sorted(set(__import__(actor_module).ToolActor.fields) |
            ({'sample_head_rgb','sample_head_depth'} if prior.get('carrying_station_stand',{}).get('sample_approach') else set())),
        actor_isolation_sha256=sha(output/'actor_isolation.json'), controller_prior_sha256=sha(prior_path),
        source_snapshot_sha256={p.name: sha(p) for p in snapshot.iterdir()},
        actor_module=actor_module, hand_kind='unitree_three_finger' if dex3 else 'inspire_ftp',
        task='pickup_hold_replace_release' if dex3 else 'pickup_closure_replace_release',
        actuator_count=model.nu,
        contact_solver_revision=solver_revision,
        hand_tool_compliance_revision=compliance_revision,
        sole_contact_response_candidate=sole_revision,
        sample_tip_contact_revision=sample_tip_revision,
        inferred_control=dict(release_extra_opening_rad=release_extra_opening, closure_speed_m_s=.0005, hold_force_proxy_n=.6, close_timeout_s=close_timeout,
            first_contact_force_proxy_n=.04, contact_entry_force_proxy_n=.05,
            lift_height_m=tool_lift_height, grip_force_deadband_n=grip_force_deadband, pinch_center_correction_limit_m=.02,
            pad_geometry_is_not_measured_pressure_centroid=True, hardware_force_calibration_claimed=False),
        physical_acceptance=dict(minimum_actual_tool_lift_m=.02, minimum_lift_hold_s=.5,
            minimum_bilateral_finger_load_n=.2, minimum_bilateral_contact_s=1.,
            maximum_hand_tool_penetration_m=.00025, maximum_passive_support_penetration_m=.00025,
            maximum_other_penetration_m=.00002, maximum_sole_penetration_m=.001,
            maximum_source_joint_limit_excess_rad=.001, minimum_pelvis_height_m=.6,
            minimum_upright_cosine=.85, maximum_normal_force_n=4., maximum_unintended_hand_tool_load_n=.05,
            minimum_loaded_tip_closure_m=.001, released_tip_gap_target_m=.008,
            released_tip_gap_tolerance_m=.0001, maximum_replay_error=1e-10,
            final_released_support_hold_s=1., minimum_final_tool_support_force_n=.15,
            maximum_released_finger_force_n=.02, maximum_final_tool_speed_m_s=.005),
        allowed_tool_contact_bodies=['right_index_force_sensor_2', 'right_index_force_sensor_3',
            'right_thumb_force_sensor_3', 'right_thumb_force_sensor_4', 'right_index_2', 'right_thumb_4'],
        qualified_grasp=False, qualified_paper_branch=False)
    if actuation is not None:
        run_contract['laboratory_actuation']=dict(actuation.describe(),device_mode='idle_only',
            source_sha256=sha(snapshot/'laboratory_actuation.py'))
    if contract.get('tool_physical_geometry'):
        geometry=contract['tool_physical_geometry']
        bodies={model.body('tweezer').id}
        for body in range(model.nbody):
            if int(model.body_parentid[body]) in bodies:bodies.add(body)
        mass=float(sum(model.body_mass[b] for b in bodies))
        if not np.isclose(mass,geometry['inferred_mass_kg'],rtol=1e-10,atol=1e-12):
            raise ValueError('New tool mass does not match its declared asset')
        if geometry['minimum_passive_support_weight_fraction']!=.8:
            raise ValueError('New tool release requires at least 80 percent of its own weight')
        run_contract['tool_physical_geometry']=dict(geometry,
            compiled_mass_kg=mass,weight_n=mass*float(np.linalg.norm(model.opt.gravity)),
            source_station_contract_sha256=sha(station/'contract.json'),
            historical_tool_qualification_transferred=False)
        run_contract['physical_acceptance'].update(
            minimum_final_tool_support_force_n=.8*run_contract['tool_physical_geometry']['weight_n'],
            released_tip_gap_target_m=geometry['unloaded_inner_tip_gap_m'])
    if resolve_tool_pose_ambiguity:
        run_contract['tool_pose_ambiguity_resolution']=dict(
            source='Independent native RGB-D CAD-fit hypotheses; no simulator object pose',
            fallback_only_after_primary_planning_failure=True,consistent_observation_frames=4,
            maximum_position_spread_m=.001,maximum_rotation_spread_rad=.015,
            maximum_surface_median_m=.0007,minimum_inlier_fraction=.90,
            maximum_score_excess_m2=4e-8,original_clearance_checks_unchanged=True,
            qualified_tool_pose=False)
    if inspect_held_tool:
        run_contract['task']='pickup_inspect_replace_release'
        run_contract['tool_inspection_contract']=dict(**prior['tool_inspection'],
            planning_inputs='Own encoders/IMU, observed pickup surfaces, public robot/tool geometry',
            camera_stream='Native head RGB-D during inspection motion and hold at 5 Hz',
            minimum_observation_frames=4,
            held_observation_method='depth_with_own_robot_surface_exclusion',
            nonclosing_joint_motor_residual_compensation=True,
            observation_does_not_certify_tip_pose=True,qualified_held_tool_inspection=False)
    if grasp_proximal_preshape:
        run_contract['supported_grasp_preshape']=dict(
            index_and_middle_proximal_offset_rad=grasp_proximal_preshape,
            ramp_duration_s=12.,source_joint_margin_rad=.01,
            driver_command_excursion_rad=grasp_driver_excursion,
            lift_requires_preshape_finished_and_fresh_load_dwell=True,
            nonclosing_joint_motor_residual_compensation=True,
            scope='Authored supported grasp adjustment; no grasp or tool-use qualification')
    if tool_squeeze_force is not None:
        run_contract['tool_actuation_contract']=dict(
            scope='Operate the free passive tweezer while maintaining the robot grasp; no specimen pickup credit',
            squeeze_force_proxy_n=prior['tool_squeeze_force_proxy_n'],
            reopen_force_proxy_n=prior['hold_force_proxy_n'],
            actor_inputs='Own encoders, IMU and inferred motor loads; no simulator tool pose or tip gap',
            minimum_open_tip_gap_m=.003,maximum_squeezed_tip_gap_m=.0005,
            maximum_tool_wrist_translation_drift_m=.01,
            force_target_relative_band=tool_force_band,force_target_dwell_s=.75,phase_timeout_s=20.,
            driver_command_excursion_rad=.25,source_joint_margin_rad=.01,
            physical_contact_and_motor_limits_unchanged=True,qualified_tool_actuation=False)
    if tool_cartesian_fingers:
        run_contract['tool_actuation_contract']['coordinated_fingers']=dict(
            frame='Unposed grasp axes transformed using own wrist encoders',
            load_observer='Two own-motor residuals per finger resolved into inward and tangent components; uncalibrated',
            normal_force_gain_m_per_n_s=tool_normal_gain,maximum_cartesian_speed_m_s=.0005,
            tangent_position_gain_per_s=2.,maximum_joint_reference_speed_rad_s=.03,
            maximum_jacobian_condition_number=100.,minimum_jacobian_singular_value_m_per_rad=.001,
            closure_guard='Active coordinated Jacobian; scalar lever guard applies only to single-joint control',
            tangent_reference='Own fingertip material points at squeeze entry',
            active_through_lowering=True,load_coordinates_retained_during_abort_and_release=True,
            opposing_index_load_fraction=tool_index_fraction,physical_acceptance_changed=False)
    if plugins:
        run_contract['collision_plugins'] = plugins
    if contract.get('measurement_scene_binding'):
        run_contract['measurement_scene_binding'] = contract['measurement_scene_binding']
        for name, digest in contract['measurement_scene_binding']['records_sha256'].items():
            assert Path(name).name == name and sha(station/name) == digest
            shutil.copyfile(station/name, output/name)
    if contract.get('optical_scene_binding'):
        run_contract['optical_scene_binding']=contract['optical_scene_binding']
        optical_records=['optical_scene_binding.json','optical_scene_support_review.json']
        if contract['optical_scene_binding'].get('support_velocity_review_sha256'):
            assert sha(station/'optical_support_velocity_review.json') == contract['optical_scene_binding']['support_velocity_review_sha256']
            optical_records.append('optical_support_velocity_review.json')
        for name in optical_records:
            shutil.copyfile(station/name,output/name)
        run_contract['optical_scene_records_sha256']={name:sha(output/name) for name in
            optical_records}
        run_contract['observed_optical_coupon_required_before_approach']=observe_optical_coupon
    if visual:
        run_contract.update(observed_approach=True,
            camera_contract=dict(names=['head_rgb','head_depth'],width=640,height=480,period_s=.2,
                depth_multisampling=False,capture_phase='observe',renderer_sha256=sha(snapshot/'tool_cameras.py'),
                depth_helper_sha256=sha(snapshot/'sensor_rendering.py')),
            tool_shape_sha256=sha(shapes[0]),qualified_approach=False)
        if approach_feedforward:
            run_contract['inferred_control']['approach_velocity_feedforward']='Mean commanded wrist translation and world rotation velocity over each 10 ms balance period; approach phase only'
    if dex3:
        run_contract['allowed_tool_contact_bodies']=[r['body'] for r in contract['robot_contact_features']]
        run_contract['inferred_control'].update(hold_force_proxy_n=prior['hold_force_proxy_n'],first_contact_force_proxy_n=.03,
            pickup_motor_load_observer_abort_nm=.3 if grasp_proximal_preshape else .15,
            lift_force_proxy_threshold_n=prior['lift_force_proxy_threshold_n'],lift_load_hold_s=.5,
            release_extra_opening_rad=prior['release_extra_opening_rad'],
            post_release_withdrawal_m=prior['post_release_withdrawal_m'],
            release_motor_load_gate_n=.015,release_clear_dwell_s=.1,
            hand_feedback_rule='Inertia eigenmodes: kp=min(3,0.25*I/dt^2); kd=min(2*sqrt(kp*I),0.4*scale*I/dt); scale applies only after load entry in loaded phases',
            loaded_hand_damping_scale=loaded_hand_damping_scale,
            startup_com_shift='Two-second smooth movement from initial COM toward support center',
            robot_contact_features=contract['robot_contact_features'])
        if release_driver_openings is not None:
            run_contract['inferred_control']['release_driver_openings_rad']=dict(
                zip(prior['closing_drivers'],prior['release_driver_openings_rad']))
        if release_load_feedback:
            run_contract['inferred_control']['release_load_feedback']=dict(
                inputs='Signed own-motor load estimates only', opening_rate_rad_s=.01,
                opening_bounds_rad=[0.,.08], enabled_after_initial_ramp_s=2.,
                release_gate_dwell_and_timeout_unchanged=True)
        if release_preserve_posture:
            run_contract['inferred_control']['release_preserve_posture']=dict(
                inputs='Own commanded non-closing hand joint angles at release entry',
                basis='Retain the supported grasp preshape while opening distal drivers; restoring proximal angles can push the fingertip into the tool',
                joint_limits_and_release_acceptance_unchanged=True)
        if release_compensation_decay:
            run_contract['inferred_control']['release_compensation_decay']=dict(
                duration_s=release_compensation_decay,profile='Cubic smoothstep decay to zero',
                inputs='Previous own non-closing-joint compensation command at release entry',
                command_bound='Unchanged half-source-effort compensation bound',
                source_limits_and_physical_acceptance_unchanged=True)
        if tool_force_ramp:
            run_contract['inferred_control']['tool_force_ramp']=dict(
                duration_s=tool_force_ramp,profile='Cubic smoothstep between own inferred-force targets',
                dwell_starts_only_after_full_target_reached=True,
                native_gap_grasp_and_source_motor_acceptance_unchanged=True)
        if lower_xy_offset is not None:
            run_contract['inferred_control']['lower_xy_correction']=dict(
                world_xy_offset_m=lower_xy_offset.tolist(),maximum_norm_m=.006,
                ramp_duration_s=2.,basis='Authored station-frame correction away from the tray rim; not online plant pose input',
                initial_scene_source_limits_and_physical_acceptance_unchanged=True)
        if lower_clearance_height:
            run_contract['inferred_control']['lower_clearance_motion']=dict(
                final_own_wrist_height_offset_m=lower_clearance_height,
                maximum_offset_m=.004,ramp_duration_s=2.,
                basis='Stop the commanded lowering before finger/tray contact; independent release checks must still establish passive support',
                initial_scene_source_limits_and_physical_acceptance_unchanged=True)
        if release_clearance_height:
            run_contract['inferred_control']['release_clearance_motion']=dict(
                upward_height_m=release_clearance_height,ramp_duration_s=.5,
                start_after_opening_ramp_s=2.,maximum_initial_force_proxy_n=.05,
                basis='Authored small upward retreat after opening and low motor loads; actual passive support and release remain independently evaluated',
                release_gate_dwell_and_timeout_unchanged=True)
        run_contract['physical_acceptance'].update(minimum_each_opposing_finger_load_n=.1,
            minimum_thumb_load_n=.2,minimum_three_finger_contact_s=1.,require_loaded_tool_closure=False)
    if carry_distance is not None:
        run_contract.update(task='visual_pickup_loaded_out_and_back_release',qualified_carry=False,
            carry_contract=dict(commanded_local_distance_m=carry_distance,
                minimum_actual_base_excursion_m=carry_distance*.75,
                minimum_each_sole_lift_m=.025,maximum_final_base_xy_error_m=.02,
                maximum_final_tool_position_error_m=.01,maximum_contiguous_lost_load_s=.20,
                maximum_tool_wrist_position_drift_m=.015,
                additional_raise_m=carry_raise_height,arm_withdrawal_m=0. if carry_body_withdrawal else .10,
                scope='Local loaded stepping and return to observed source; no cross-station or paper-branch qualification',
                collision_guard_scope='Right arm and rigid grasp hypothesis versus public map and observed surfaces; full plant assessed independently',
                online_slip_pose_observed=False))
        run_contract['carry_contract'].update(
            hold_force_proxy_n=prior.get('carry_hold_force_proxy_n',prior['hold_force_proxy_n']),
            preload_force_increase=bool(carry_thumb_force is not None and carry_thumb_force>thumb_force),
            motor_load_observer_abort_nm=prior.get('carry_motor_load_abort_nm',.15),
            motor_load_observer_bound_basis='Authored controller stop bound, at most half the unchanged source driver effort; not a physical acceptance limit',
            endpoint_arm_joint_margin_rad=.08)
        run_contract['carry_contract']['driver_command_excursion_rad']=prior.get('carry_driver_command_excursion_rad',.15)
        if carry_constrained_raise:
            run_contract['carry_contract']['raise_planner']=dict(method='Constrained own-robot inverse kinematics',
                own_separation=prior['grasp_geometry']['own_robot_separation'],
                endpoint_arm_joint_margin_rad=.08,source_geometry_changed=False,physical_acceptance_changed=False)
        run_contract['carry_contract'].update(
            finger_posture_load_compensation=carry_finger_load_compensation,
            body_joint_boundary_damping=carry_body_joint_damper,
            prelift_proxy_dwell_s=prior.get('carry_prelift_proxy_dwell_s',.5))
        run_contract['carry_contract']['stance_target_inset_m']=carry_support_inset
        run_contract['carry_contract'].update(proximal_preshape_rad=carry_proximal_preshape,
            proximal_preshape_duration_s=12. if carry_proximal_preshape else 0.,
            proximal_preshape_basis='Authored signed index/middle proximal offset while supported; existing distal force feedback, material friction and physical acceptance bounds retained')
        if carry_body_withdrawal:
            run_contract['carry_contract'].update(withdrawal_mode='body_translation',
                maximum_wrist_rotation_change_rad=.04,
                body_route_scope='Same physical out-and-back distance, two-foot stepping, retention and return requirements; no rotated arm withdrawal stage')
        if carry_preload_before_lift:
            run_contract['carry_contract'].update(preload_before_lift=True,
                lift_force_proxy_threshold_n=(.85*np.asarray(run_contract['carry_contract']['hold_force_proxy_n'])).tolist(),
                minimum_native_loaded_before_lift_s=.5,
                prelift_native_load_thresholds='Same independently measured thumb/opposing contact thresholds as physical_acceptance')
    if loaded_station_route is not None:
        run_contract.update(task='visual_pickup_loaded_station_route',
            loaded_station_route_contract=dict(request=prior['loaded_station_route'],
                origin='Own estimated feet at the continuous pickup/carry handoff',
                maximum_tool_wrist_position_drift_m=.003,
                minimum_held_fraction=.9,final_foot_center_tolerance_m=.02,
                handoff='Same isolated actor process and continuous native plant',
                tool_return_credited=False,qualified_loaded_navigation=False))
    if groot_loaded_seconds:
        run_contract['task']='visual_pickup_groot_transport'
        run_contract['loaded_station_route_contract']['scope']='Only the first eight-second carrying posture handoff is executed; GR00T replaces subsequent station steps'
        run_contract['groot_transport_contract']=dict(request=prior['groot_loaded_transport'],
            carrying_com_height_change_m=groot_carry_com_change,carrying_wrist_height_m=groot_carry_wrist_height,
            policy_source=groot_policy_source,maximum_tool_wrist_position_drift_m=.003,
            minimum_held_fraction=.9,minimum_retreat_m=.025*(groot_loaded_seconds-2.),
            maximum_final_heading_error_rad=.1,tool_return_credited=False,
            handoff='Same isolated actor and continuous native plant; native sensors and preceding own motor command')
        if groot_navigation_route is not None:
            run_contract['groot_transport_contract'].update(
                navigation_route_sha256=sha(Path(groot_navigation_route)),
                origin='Preceding encoder/IMU stance estimate',
                coarse_root_goal_tolerance_m=.1,maximum_final_heading_error_rad=.06,
                final_horizontal_speed_limit_m_s=.05,final_yaw_rate_limit_rad_s=.15,
                precise_manipulation_arrival_credited=False)
            del run_contract['groot_transport_contract']['minimum_retreat_m']
        if carrying_station_goal is not None:
            run_contract['camera_contract']['additional_capture_phases']=['station_localize']
            if entry_preparation:
                run_contract['camera_contract']['additional_capture_phases']+=['station_entry_tuck','station_entry_localize']
                run_contract['camera_contract']['station_entry_map_period_s']=.5
            run_contract['carrying_station_arrival_contract']=dict(request=prior['carrying_station_arrival'],
                request_sha256=sha(Path(carrying_station_goal)),foot_center_tolerance_m=.02,
                heading_tolerance_rad=.02,final_base_velocity_norm_limit=.03,
                inputs='Native head depth, encoders, IMU and public map after continuous carrying',
                physical_state_reset=False,object_pose_input=False)
        if carrying_station_arm is not None:
            run_contract['camera_contract']['additional_capture_phases'].append('station_arm_localize')
            run_contract['carrying_station_arm_contract']=dict(request=prior['carrying_station_arm'],
                request_sha256=sha(Path(carrying_station_arm)),position_tolerance_m=.003,rotation_tolerance_rad=.03,
                inputs='Native head depth, own sensors, retained holding command and public unposed tool CAD',
                physical_state_reset=False,object_pose_input=False,tool_return_credited=False,sample_operation_credited=False)
        if carrying_station_stand is not None:
            run_contract['camera_contract']['additional_capture_phases'].append('station_stand_localize')
            if active_inspection is not None:
                run_contract['camera_contract']['additional_capture_phases'].append('station_active_inspection')
                run_contract['active_retained_inspection_contract']=dict(request=active_inspection,
                    position_tolerance_m=.003,rotation_tolerance_rad=.03,observation_deadline_s=1.,
                    map_period_s=.5,physical_state_reset=False,object_pose_input=False)
            run_contract['camera_contract']['work_stance_map_period_s']=.5
            run_contract['carrying_station_stand_contract']=dict(request=prior['carrying_station_stand'],
                request_sha256=sha(Path(carrying_station_stand)),root_height_tolerance_m=.004,
                inputs='Native head depth, own sensors, inherited holding torque and current-state public geometry plan',
                physical_state_reset=False,object_pose_input=False,tool_return_credited=False,sample_operation_credited=False)
            if prior['carrying_station_stand'].get('sample_approach') is not None:
                opening=prior['carrying_station_stand']['sample_approach'].get('open_tool_before_observation')
                if opening is not None:
                    if active_inspection is None:raise ValueError('Retained opening requires the active inspection variant')
                    run_contract['camera_contract']['additional_capture_phases'].append('retained_tool_opening')
                    run_contract['retained_tool_opening_contract']=dict(request=opening,
                        public_motor_load_feedback=True,fresh_rgbd_gap_required=True,
                        physical_state_reset=False,object_pose_input=False,source_success_transferred=False)
                run_contract['carrying_sample_approach_contract']=dict(request=prior['carrying_station_stand']['sample_approach'],
                    native_rgbd_mode=[1280,720],observation_deadline_s=1.,map_period_s=.5,
                    position_tolerance_m=.003,rotation_tolerance_rad=.03,
                    requires_same_episode_observation=True,physical_state_reset=False,object_pose_input=False,
                    sample_pickup_credited=False,complete_demo_qualified=False)
                run_contract['camera_contract']['additional_capture_phases'].append('station_rim_observe')
                cycle=prior['carrying_station_stand']['sample_approach'].get('retained_cycle')
                if cycle is not None:
                    run_contract['retained_specimen_contract']=dict(request=cycle,body='optical_witness_white',
                        minimum_lift_m=.005,minimum_unsupported_hold_s=1.,minimum_final_support_s=.5,
                        maximum_return_position_error_m=.001,protected_coating_prefix='optical_paint_coat',
                        cycle_duration_s=62. if cycle.get('load_gated_lift') else 54. if cycle.get('load_gated_release') else 36.,
                        final_support_window_start_s=61. if cycle.get('load_gated_lift') else 53. if cycle.get('load_gated_release') else 35.,maximum_foreign_tool_support_n=.05,
                        same_episode_observation_required=True,private_object_input=False,complete_demo_qualified=False)
                    run_contract['integration_period_schedule']=dict(initial_period_s=dt,sample_period_s=cycle['physics_timestep_s'],
                        transition_event='sensor_based_sample_cycle_handoff',control_period_s=.001,
                        model_geometry_mass_and_contact_parameters_changed=False,plant_state_reset=False)
                    if cycle.get('load_settling') is not None:
                        if active_inspection is None:raise ValueError('Settled sample cycle requires the active inspection variant')
                        from settled_grasp_gate import SettledLoadGate
                        gate=SettledLoadGate(cycle['load_settling'])
                        duration_s=62.+gate.deadline-25.
                        run_contract['retained_specimen_contract'].update(cycle_duration_s=duration_s,
                            final_support_window_start_s=duration_s-1.)
    if return_base_after_release:
        run_contract['carry_contract']['empty_hand_base_return']=dict(
            target='Original declared initial base XY; proprioceptive robot estimate',
            commanded_transition_s=4.,observed_position_tolerance_m=.008,
            clearance='Observed arm/source meshes plus native source self-contact at the released encoder-derived finger pose',
            maximum_wait_s=12.,initial_pose_reset=False,physical_acceptance_unchanged=True)
    if register_optical_map:
        run_contract['static_map_registration']=dict(pixel_center=.5,depth_correspondence_gate_m=.004,
            huber_scale_m=.0002,inputs='Native depth, encoders, IMU and public static controller map',
            pose_truth_available_to_actor=False,qualified_localization=False)
    velocity_bounds=None
    if dex3:
        limits_tree=ET.parse(snapshot/source_urdf.name).getroot()
        motor_joints=model.actuator_trnid[actuation.motor_ids,0] if actuation is not None else model.actuator_trnid[:,0]
        velocity_bounds=np.array([float(limits_tree.find(f"joint[@name='{model.joint(int(j)).name}']/limit").get('velocity')) for j in motor_joints])
        motor_velocity_addresses=model.jnt_dofadr[motor_joints]
        run_contract['native_motor_velocity_guard']=dict(source_sha256=sha(snapshot/source_urdf.name),
            tolerance_rad_s=.001,checked_each_native_step=True,acceptance_changed=False)
    contact_guard=None
    if dex3:
        from sample_contact_checks import CachedToolContactGuard as ToolContactGuard
        contact_guard=ToolContactGuard(model,run_contract,json.loads((output/'laboratory_import.json').read_text()))
        run_contract['native_external_contact_guard']=dict(checked_each_native_step=True,
            source_sha256=sha(snapshot/'tool_contact_guard.py'),cached_reader_sha256=sha(snapshot/'sample_contact_checks.py'),acceptance_changed=False,
            actor_contact_input=False,independent_verification_required=True)
    if public_map_review is not None:
        run_contract['public_static_equipment_map']=dict(manifest_sha256=sha(static_map_manifest),
            public_model_sha256=sha(output/'controller_model/world.xml'),
            declared_fixed_equipment_bodies=public_map_review['declared_fixed_equipment_bodies'],
            source_public_model_sha256=public_map_review['public_input_sha256'],
            fixed_transforms_checked_against_this_plant=True,live_object_state_available=False)
    (output/'contract.json').write_text(json.dumps(run_contract, indent=2)+'\n')
    if prepare_only:
        prepared=dict(status='prepared_not_executed',contract_sha256=sha(output/'contract.json'),
            actor_access_isolated=isolation['passed'],qualified_grasp=False,qualified_paper_branch=False)
        (output/'preparation.json').write_text(json.dumps(prepared,indent=2)+'\n')
        print(json.dumps(prepared),flush=True);return prepared
    names = [model.joint(j).name for j in robot_joints(model)]
    records, sensors, responses = [], [], []
    cameras=None;sample_cameras=None;frame_index=[]
    sample_approach=run_contract.get('carrying_sample_approach_contract')
    if visual:
        from tool_cameras import ToolCameras
        cameras=ToolCameras(model);(output/'camera_frames').mkdir()
        if sample_approach:sample_cameras=ToolCameras(model,height=720,width=1280)
    failure = None; response = {}; retained_events = []; started = time.monotonic()
    stop = {'signal': None}
    previous_handlers = {}
    for signum in [signal.SIGINT, signal.SIGTERM]:
        previous_handlers[signum] = signal.signal(signum, lambda number, frame: stop.update(signal=number))
    tool_body = model.body('tweezer').id
    tool_bodies = {tool_body}
    for b in range(model.nbody):
        if model.body_parentid[b] in tool_bodies: tool_bodies.add(b)
    allowed_tool_bodies = {model.body(n).id for n in run_contract['allowed_tool_contact_bodies']}
    sample_monitor=None;cycle_start=None
    if run_contract.get('retained_specimen_contract'):
        from sample_contact_checks import CachedSampleCycleMonitor as SampleCycleMonitor
        sample_monitor=SampleCycleMonitor(model,data,tool_bodies,allowed_tool_bodies,run_contract['retained_specimen_contract'])
    period_transitions=[dict(native_step=0,time_s=float(data.time),period_s=dt)]
    cycle_period_applied=False;steps_until_control=0;control_index=0;i=0
    with (output/'actor_stderr.log').open('wb') as log, (output/'monitor.jsonl').open('w') as monitor, \
         (output/'physics_monitor.jsonl').open('w') as physics_monitor:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=environment)
        try:
            while data.time<duration-1e-8:
                if stop['signal'] is not None: raise RuntimeError('Run interrupted by signal '+str(stop['signal'])+'; partial trace retained')
                control_tick=steps_until_control==0
                if control_tick:
                    packet = dict(time_s=float(data.time),
                        joint_position=np.array([data.sensor(n+'_encoder').data[0] for n in names]),
                        joint_velocity=np.array([data.sensor(n+'_velocity').data[0] for n in names]),
                        imu_quaternion=data.sensor('imu_orientation').data.copy(),
                        imu_gyro=data.sensor('imu_angular_velocity').data.copy())
                    if not dex3: packet['right_touch_n']=read_touch(data)
                    retained=dict(packet)
                    if visual:
                        frame_id=-1
                        capture_standard=(control_index % 200==0 and
                            (response.get('phase','observe') in {'observe','station_localize','station_arm_localize','station_stand_localize','station_rim_observe'} or
                             (inspect_held_tool and response.get('phase') in {'inspect_move','inspect_hold','inspect_return'})))
                        capture_work_stance=(carrying_station_stand is not None and
                            response.get('phase') in {'station_active_inspection','retained_tool_opening','station_work_stance','sample_work_approach','sample_hover_approach','sample_rim_cycle'} and control_index % 500==0)
                        capture_entry=(entry_preparation and response.get('phase') in {'station_entry_tuck','station_entry_localize'} and control_index % 500==0)
                        if capture_standard or capture_work_stance or capture_entry:
                            frames=cameras.read(data);frame_id=len(frame_index)
                            if sample_cameras is not None and (response.get('phase')=='station_rim_observe' or response.get('sample_rgbd_requested',False)):
                                detail=sample_cameras.read(data)
                                frames.update(sample_head_rgb=detail['head_rgb'],sample_head_depth=detail['head_depth'])
                            path=output/'camera_frames'/f'{frame_id:05d}.npz'
                            np.savez_compressed(path,**frames)
                            frame_index.append(dict(id=frame_id,time_s=float(data.time),file=str(path.relative_to(output)),sha256=sha(path)))
                        else:frames=dict(head_rgb=None,head_depth=None)
                        if sample_approach:packet.update(sample_head_rgb=None,sample_head_depth=None)
                        packet.update(frames);retained['camera_frame_id']=frame_id
                    sensors.append(retained)
                    pickle.dump(packet, process.stdin, protocol=5); process.stdin.flush()
                    response = pickle.load(process.stdout)
                    if 'events' in response:
                        retained_events = response['events']
                    if sample_monitor is not None and cycle_start is None:
                        marks=[e for e in retained_events if e.get('kind')=='sensor_based_sample_cycle_handoff']
                        if marks:cycle_start=marks[0]['time_s']
                    if sample_monitor is not None and cycle_start is not None and run_contract['retained_specimen_contract']['request'].get('adaptive_completion'):
                        from sample_completion_window import end_from_release
                        sample_monitor.final_window=end_from_release(retained_events,
                            run_contract['retained_specimen_contract']['cycle_duration_s'])-1.
                    if cycle_start is not None and not cycle_period_applied:
                        dt=float(run_contract['integration_period_schedule']['sample_period_s'])
                        model.opt.timestep=dt;cycle_period_applied=True
                        period_transitions.append(dict(native_step=i,time_s=float(data.time),period_s=dt))
                    responses.append({k: v for k, v in response.items() if k != 'events'})
                    if response['error']: raise RuntimeError(response['error'])
                    if actuation is None:data.ctrl[:] = response['torque']
                    else:
                        actuation.write_robot(data,response['torque'])
                        actuation.idle_devices(data)
                    if control_index % 10 == 0:
                        monitor.write(json.dumps(dict(time_s=float(data.time), **{k: v for k, v in response.items()
                            if k not in {'torque', 'requested_joint_position', 'events'}}), default=plain)+'\n'); monitor.flush()
                    steps_until_control=round(.001/dt)
                records.append((float(data.time), data.qpos.copy(), data.qvel.copy(), data.ctrl.copy(), data.qacc_warmstart.copy()))
                if response.get('complete'): break
                mujoco.mj_step(model, data)
                if sample_monitor is not None and cycle_start is not None:
                    sample_failure=sample_monitor.update(data,float(data.time)-dt,cycle_start)
                    if sample_failure:raise RuntimeError(sample_failure)
                if contact_guard is not None:
                    violation=contact_guard.first_violation(data,float(data.time)-dt)
                    if violation is not None:
                        (output/'contact_abort.json').write_text(json.dumps(violation,indent=2)+'\n')
                        raise RuntimeError('External contact boundary exceeded: '+json.dumps(violation))
                if velocity_bounds is not None:
                    excess=abs(data.qvel[motor_velocity_addresses])-velocity_bounds
                    if np.any(excess>.001):
                        index=int(np.argmax(excess));name=model.joint(int(motor_joints[index])).name
                        raise RuntimeError(f'Official joint speed exceeded: {name} at {float(data.time):.6f}s, {abs(float(data.qvel[motor_velocity_addresses[index]])):.6f} > {velocity_bounds[index]:.6f} rad/s')
                if control_tick and control_index % 10 == 0:
                    forces = {'index': 0., 'thumb': 0., **({'middle': 0.} if dex3 else {})}; tool_support = 0.
                    for ci, contact in enumerate(data.contact):
                        bodies = [int(model.geom_bodyid[g]) for g in contact.geom]
                        if sum(b in tool_bodies for b in bodies) != 1: continue
                        other = next(b for b in bodies if b not in tool_bodies)
                        wrench = np.zeros(6); mujoco.mj_contactForce(model, data, ci, wrench)
                        if other in allowed_tool_bodies:
                            finger = next(f for f in forces if f in model.body(other).name)
                            forces[finger] += max(0., float(wrench[0]))
                        elif other == model.body('carrier_tray').id: tool_support += max(0., float(wrench[0]))
                    # mj_step's geometry and contact forces refer to the
                    # pre-integration time; keep this out of the actor bundle.
                    physics_monitor.write(json.dumps(dict(time_s=float(data.time-dt),
                        tool_position_m=data.body('tweezer').xpos.tolist(),
                        finger_normal_force_n=forces, tray_support_force_n=tool_support))+'\n'); physics_monitor.flush()
                if not np.isfinite(data.qpos).all() or np.any(data.warning.number): raise RuntimeError('Physics numerical failure')
                if data.qpos[2] < .6 or data.body('pelvis').xmat.reshape(3, 3)[2, 2] < .85: raise RuntimeError('Body support lost')
                if np.any(data.xfrc_applied) or np.any(data.qfrc_applied): raise RuntimeError('Unexpected external applied force')
                if control_tick and control_index % 500 == 0:
                    print('tool', round(float(data.time), 3), response.get('phase'),
                          'wall_s', round(time.monotonic()-started, 1), flush=True)
                if control_tick:control_index+=1
                steps_until_control-=1;i+=1
            if not response.get('complete'): failure = 'Duration exhausted before the attempt ended'
            elif response.get('failure'): failure = response['failure']
        except Exception as error:
            failure = str(error); print('failed', failure, flush=True)
        finally:
            process.stdin.close()
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
    for signum, handler in previous_handlers.items(): signal.signal(signum, handler)
    if cameras is not None:cameras.close()
    if sample_cameras is not None:sample_cameras.close()
    if sample_monitor is not None:
        sample_report=sample_monitor.report(data)
        (output/'retained_sample_review.json').write_text(json.dumps(sample_report,indent=2)+'\n')
        if not sample_report['passed'] and failure is None:failure='Retained sample cycle did not meet lift/support/return requirements'
    if not records or abs(records[-1][0]-data.time) > 1e-12:
        records.append((float(data.time), data.qpos.copy(), data.qvel.copy(), data.ctrl.copy(), data.qacc_warmstart.copy()))
    np.savez_compressed(output/'trace.npz', **{k: np.asarray([r[i] for r in records])
        for i, k in enumerate(['time', 'qpos', 'qvel', 'ctrl', 'qacc_warmstart'])})
    if sensors: np.savez_compressed(output/'sensors.npz', **{k: np.asarray([r[k] for r in sensors]) for k in sensors[0]})
    (output/'responses.pkl').write_bytes(pickle.dumps(responses, protocol=5))
    # An exception response can omit events. Keep the last actual controller
    # history instead of erasing the completed phases of a failed attempt.
    (output/'events.json').write_text(json.dumps(retained_events, indent=2)+'\n')
    if visual:(output/'camera_index.json').write_text(json.dumps(frame_index,indent=2)+'\n')
    if run_contract.get('integration_period_schedule'):
        (output/'integration_period_transitions.json').write_text(json.dumps(period_transitions,indent=2)+'\n')
    result = dict(scope=__doc__, status='failed' if failure else 'attempt_finished_pending_independent_verification',
        failure=failure, simulated_seconds=float(data.time), wall_seconds=time.monotonic()-started,
        environment='existing_complete_laboratory', contract_sha256=sha(output/'contract.json'),
        trace_sha256=sha(output/'trace.npz'), sensors_sha256=sha(output/'sensors.npz') if sensors else None,
        responses_sha256=sha(output/'responses.pkl'), events_sha256=sha(output/'events.json'),
        actor_access_isolated=isolation['passed'],
        physics_warning_counts=data.warning.number.tolist(), qualified_grasp=False, qualified_paper_branch=False)
    if visual:result.update(camera_index_sha256=sha(output/'camera_index.json'),camera_frames=len(frame_index),qualified_approach=False)
    if sample_monitor is not None:result['retained_sample_review_sha256']=sha(output/'retained_sample_review.json')
    if run_contract.get('integration_period_schedule'):result['integration_period_transitions_sha256']=sha(output/'integration_period_transitions.json')
    if carry_distance is not None:result['qualified_carry']=False
    (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('station'); p.add_argument('output')
    p.add_argument('--duration', type=float, default=20.)
    p.add_argument('--carrying-station-arm',type=Path,help='Plan and execute a sensor-only arm inspection after continuous carrying and station arrival')
    p.add_argument('--carrying-station-stand',type=Path,help='Continue into a newly planned sensor-only work stance without resetting the plant')
    p.add_argument('--close-timeout', type=float, default=6.)
    p.add_argument('--thumb-force', type=float, default=.6);p.add_argument('--lift-force',type=float,default=.5)
    p.add_argument('--approach-feedforward',action='store_true')
    p.add_argument('--resolve-tool-pose-ambiguity',action='store_true',help='Try separately observed stable CAD poses when the primary pose has no feasible approach')
    p.add_argument('--carry-distance',type=float)
    p.add_argument('--carry-thumb-force',type=float)
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--carry-load-abort',type=float)
    p.add_argument('--carry-preload-before-lift',action='store_true')
    p.add_argument('--carry-command-excursion',type=float)
    p.add_argument('--carry-finger-load-compensation',action='store_true')
    p.add_argument('--carry-body-joint-damper',action='store_true')
    p.add_argument('--carry-prelift-dwell',type=float)
    p.add_argument('--carry-body-withdrawal',action='store_true')
    p.add_argument('--carry-support-inset',type=float,default=0.)
    p.add_argument('--carry-proximal-preshape',type=float,default=0.)
    p.add_argument('--carry-raise-height',type=float,default=.05,help='Additional loaded lift before body withdrawal, 1 to 8 cm')
    p.add_argument('--carry-constrained-raise',action='store_true',help='Preserve declared own-wrist separation and endpoint source margin while planning the loaded raise')
    p.add_argument('--contact-cone',choices=['pyramidal','elliptic'])
    p.add_argument('--physics-timestep',type=float,
        help='Explicit step-size trial, at most 1 ms; controller rate and physical acceptance stay unchanged')
    p.add_argument('--physics-threads',type=int,choices=[0,2,4,8],default=0,
        help='Native MuJoCo worker threads; replay equivalence is independently checked')
    p.add_argument('--contact-impratio',type=float)
    p.add_argument('--contact-noslip-iterations',type=int,choices=[0,1,3],
                   help='Explicit friction-solver numerical trial; geometry, friction and acceptance bounds are retained')
    p.add_argument('--groot-arm-alignment',type=Path,
                   help='Optional public-geometry heel-down arm motion during continuous carrying')
    p.add_argument('--hand-contact-impedance',type=float,
        help='Uncalibrated fingertip/tool compliance sensitivity trial; physical bounds remain unchanged')
    p.add_argument('--tool-force-ramp',type=float,default=0.,
                   help='Smooth squeeze and reopen force targets over 0.25 to 3 s; final-target dwell unchanged')
    p.add_argument('--tool-cartesian-fingers',action='store_true',
                   help='Coordinate two own finger joints to regulate normal load while holding tangent position')
    p.add_argument('--tool-squeeze-force',type=float,
        help='After lifting, squeeze and reopen the passive tool using own-motor feedback')
    p.add_argument('--release-extra-opening',type=float,default=.04,
                   help='Additional driver opening at release, inside the existing 0.08 rad bound')
    p.add_argument('--release-driver-openings',type=float,nargs=3,
                   metavar=('THUMB','INDEX','MIDDLE'),
                   help='Optional per-driver release opening in rad; same 0.08 rad bound and release-load gate')
    p.add_argument('--release-load-feedback',action='store_true',
                   help='Adjust release opening from signed motor loads inside the unchanged opening envelope')
    p.add_argument('--observe-optical-coupon',action='store_true',
                   help='Require four stable native RGB-D coupon observations before tool approach')
    p.add_argument('--release-clearance-height',type=float,default=0.,
                   help='Small upward retreat during release after low motor loads, at most 4 mm')
    p.add_argument('--lower-xy-offset',type=float,nargs=2,
                   help='Authored world XY correction during lowering, at most 6 mm norm')
    p.add_argument('--lower-clearance-height',type=float,default=0.,
                   help='End lowering up to 4 mm above the original wrist reference; passive support must still pass')
    p.add_argument('--release-compensation-decay',type=float,default=0.,
                   help='Smoothly remove own finger-load compensation at release; disabled or 0.05 to 0.5 s')
    p.add_argument('--release-preserve-posture',action='store_true',
                   help='Keep non-closing finger joint references at their release-entry posture')
    p.add_argument('--tool-lift-height',type=float,default=.03,
                   help='Commanded tool lift in metres; 20 to 60 mm, unchanged physical acceptance')
    p.add_argument('--register-optical-map',action='store_true',
                   help='Register native depth to the static map before optical/tool observation')
    p.add_argument('--return-base-after-release',action='store_true',
                   help='Return the empty-handed robot to its original base position using motor control')
    p.add_argument('--grip-force-deadband',type=float,default=0.,
                   help='Stop position-reference integration within this observed force error (0 to 0.1 N)')
    p.add_argument('--loaded-hand-damping-scale',type=float,default=1.,
                   help='Increase own-velocity feedback during loaded phases (1 to 2); unchanged physical limits')
    p.add_argument('--grasp-proximal-preshape',type=float,default=0.,
                   help='Ramp index/middle proximal references while the tool is supported; at most 0.08 rad')
    p.add_argument('--grasp-driver-excursion',type=float,default=.15,
                   help='Supported grasp PD reference envelope (0.15 to 0.30 rad); source joint limits unchanged')
    p.add_argument('--inspect-held-tool',action='store_true',
                   help='Plan and execute a held-tool observation pose, acquire native RGB-D and return')
    p.add_argument('--tool-force-band',type=float,default=.15,
                   help='Relative observed-force tracking band; 0.03 to 0.15, tip-gap checks unchanged')
    p.add_argument('--tool-normal-gain',type=float,default=.0003,
                   help='Coordinated normal admittance gain in m/(N s); speed bounds unchanged')
    p.add_argument('--tool-index-fraction',type=float,default=.5,
                   help='Index share of opposing squeeze load; middle receives remainder, 0.4 to 0.6')
    p.add_argument('--loaded-station-route',type=Path,help='Continue visual pickup and initial retreat into a relative sensor-driven loaded route; ends holding the tool')
    p.add_argument('--groot-carry-com-change',type=float,default=.015,help='Motor-driven carrying posture COM change in metres before GR00T; no pose assignment')
    p.add_argument('--groot-handoff-seconds',type=float,default=2.,help='Declared 2 to 6 second lower-body torque transition; source limits remain unchanged')
    p.add_argument('--groot-loaded-seconds',type=float,default=0.,help='After real pickup and carrying-posture handoff, use official GR00T for a declared 6 to 20 second loaded retreat')
    p.add_argument('--groot-carry-wrist-height',type=float,default=.30,help='Wrist height relative to pelvis during the sensor-driven carrying transition')
    p.add_argument('--groot-navigation-route',type=Path,help='Continue actual visual pickup through encoder/IMU GR00T waypoints; duration is an upper bound, not a forced success time')
    p.add_argument('--groot-heading-gain',type=float,default=1.2,help='Heading feedback gain; existing yaw command bound remains unchanged')
    p.add_argument('--sole-contact-response',type=Path,help='Explicit source sole/floor response candidate, without geometry or acceptance changes')
    p.add_argument('--sleep-idle-keys',action='store_true',help='Candidate native contact-wake sleeping for idle FTIR keys')
    p.add_argument('--sleep-idle-references',action='store_true',help='Allow the idle gold reference and protective cup to sleep; native contact wakes them and no geometry is removed')
    p.add_argument('--carrying-station-goal',type=Path,help='After carrying, use native head depth and short sensor-driven steps to reach a declared work stance')
    p.add_argument('--stationary-heading-target',action='store_true',help='Track the declared heading while parking with bounded switching hysteresis')
    p.add_argument('--sample-tip-response-time',type=float,help='Declare a terminal steel/copper numerical contact candidate for a fresh sample chain')
    a = p.parse_args()
    if run(a.station, a.output, a.duration, a.close_timeout,a.thumb_force,a.lift_force,a.approach_feedforward,a.carry_distance,a.carry_thumb_force,a.prepare_only,a.carry_load_abort,a.carry_preload_before_lift,a.carry_command_excursion,a.carry_finger_load_compensation,a.carry_body_joint_damper,a.carry_prelift_dwell,a.carry_body_withdrawal,a.carry_support_inset,a.carry_proximal_preshape,a.contact_cone,a.contact_impratio,a.release_extra_opening,a.release_driver_openings,a.release_load_feedback,a.observe_optical_coupon,a.release_clearance_height,a.release_preserve_posture,a.tool_lift_height,a.register_optical_map,a.return_base_after_release,a.grip_force_deadband,a.loaded_hand_damping_scale,a.hand_contact_impedance,a.tool_squeeze_force,a.grasp_proximal_preshape,a.inspect_held_tool,a.grasp_driver_excursion,a.resolve_tool_pose_ambiguity,a.release_compensation_decay,a.lower_clearance_height,a.tool_force_ramp,a.lower_xy_offset,a.tool_cartesian_fingers,a.tool_force_band,a.tool_normal_gain,a.tool_index_fraction,physics_timestep=a.physics_timestep,physics_threads=a.physics_threads,sleep_idle_keys=a.sleep_idle_keys,loaded_station_route=a.loaded_station_route,groot_loaded_seconds=a.groot_loaded_seconds,sole_contact_response=a.sole_contact_response,groot_handoff_seconds=a.groot_handoff_seconds,groot_carry_com_change=a.groot_carry_com_change,groot_carry_wrist_height=a.groot_carry_wrist_height,groot_heading_gain=a.groot_heading_gain,groot_navigation_route=a.groot_navigation_route,carrying_station_goal=a.carrying_station_goal,stationary_heading_target=a.stationary_heading_target,carrying_station_arm=a.carrying_station_arm,carrying_station_stand=a.carrying_station_stand,sleep_idle_references=a.sleep_idle_references,carry_raise_height=a.carry_raise_height,carry_constrained_raise=a.carry_constrained_raise,groot_arm_alignment=a.groot_arm_alignment,contact_noslip_iterations=a.contact_noslip_iterations,sample_tip_response_time=a.sample_tip_response_time)['status'] == 'failed': raise SystemExit(1)
