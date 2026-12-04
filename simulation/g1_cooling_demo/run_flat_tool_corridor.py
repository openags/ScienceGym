"""Adapt the verified corridor/work-stance route to the declared flat tool.

Preparation is allowed while tool release verification is pending. Execution
requires the flat tool's own native, controller, motor and stroke reviews.
Old tool carrying success never transfers to this new physical attempt.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from device_contact_scope import sha
from run_tool_grasp import run

SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['station','tool_run','tool_actuation','carry_reference','output']:p.add_argument(n,type=Path)
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--carry-raise-height',type=float,default=.05)
    p.add_argument('--carry-thumb-force',type=float,
                   help='Declared transport preload before lifting; preserves the existing force-feedback controller')
    p.add_argument('--groot-arm-alignment',type=Path)
    p.add_argument('--contact-noslip-iterations',type=int,choices=[0,1,3])
    p.add_argument('--corridor-lateral-gain',type=float,
                   help='Optional bounded lateral position gain for the long corridor waypoint')
    p.add_argument('--corridor-timeout',type=float,
                   help='Declared long-segment controller deadline, within the existing 240-second bound')
    p.add_argument('--carry-constrained-raise',action='store_true');a=p.parse_args()
    station,tool,stroke,reference,out=[getattr(a,n).resolve() for n in ['station','tool_run','tool_actuation','carry_reference','output']]
    tc=json.loads((tool/'contract.json').read_text());tp=json.loads((tool/'policy_source/tool_prior.json').read_text())
    cc=json.loads((reference/'contract.json').read_text());cp=json.loads((reference/'policy_source/tool_prior.json').read_text())
    cr=json.loads((reference/'result.json').read_text())
    assert cr['failure'] is None and cr['contract_sha256']==sha(reference/'contract.json')
    assert sha(tool/'policy_source/tool_prior.json')==tc['controller_prior_sha256']
    assert sha(reference/'policy_source/tool_prior.json')==cc['controller_prior_sha256']
    for name in ['physical_review.json','controller_replay.json','source_limit_review.json']:
        assert json.loads((reference/name).read_text())['passed']
    assert sha(station/'contract.json')==tc['station_contract_sha256']
    assert sha(station/'robot_predictor.xml')==sha(reference/'controller_model/world.xml')
    assert tc['tool_physical_geometry']['root_in_asset_m']==[.12,0.,.005]
    qualification={}
    if not a.prepare_only:
        tr=json.loads((tool/'result.json').read_text())
        assert tr['failure'] is None and tr['contract_sha256']==sha(tool/'contract.json')
        for name in ['physical_review.json','controller_replay.json','source_limit_review.json']:
            review=json.loads((tool/name).read_text());assert review['passed'];qualification[name]=sha(tool/name)
        review=json.loads((stroke/'review.json').read_text())
        assert review['passed_recorded_tool_stroke'] and review['source_trace_sha256']==tr['trace_sha256']==sha(tool/'trace.npz')
        qualification['stroke_review']=sha(stroke/'review.json')
    inputs=out.with_name(out.name+'_inputs');inputs.mkdir(parents=True,exist_ok=False)
    (inputs/Path(__file__).name).write_bytes(SOURCE_BYTES)
    def save(name,value):
        path=inputs/(name+'.json');path.write_text(json.dumps(value,indent=2)+'\n');return path
    route=cp['groot_loaded_transport'];solver=tc['contact_solver_revision']['selected_option_attributes']
    navigation=json.loads(json.dumps(route['navigation_request']))
    if a.corridor_lateral_gain is not None:
        if not .4<=a.corridor_lateral_gain<=1.2:raise ValueError('Invalid bounded corridor lateral gain')
        if len(navigation)<3 or np.linalg.norm(np.asarray(navigation[2]['goal_in_initial_heading_m'])-navigation[1]['goal_in_initial_heading_m'])<3.:
            raise ValueError('The declared long corridor segment is absent')
        navigation[2]['lateral_position_gain_per_s']=a.corridor_lateral_gain
    if a.corridor_timeout is not None:
        if not 5.<=a.corridor_timeout<=240. or len(navigation)<3:raise ValueError('Invalid corridor segment deadline')
        navigation[2]['timeout_s']=a.corridor_timeout
    inspection=dict(cp['carrying_station_arm'])
    alignment=None
    if a.groot_arm_alignment is not None:
        from groot_alignment_controller import validate_request
        alignment=validate_request(json.loads(a.groot_arm_alignment.read_text()))
        inspection['restore_pre_alignment_orientation']=True
    carry_force=tp['hold_force_proxy_n'][0] if a.carry_thumb_force is None else a.carry_thumb_force
    if not np.isfinite(carry_force) or not tp['hold_force_proxy_n'][0]<=carry_force<tp['tool_squeeze_force_proxy_n'][0]:
        raise ValueError('Carrying preload must stay between this tool holding force and its free-closing target')
    assert cp['carry_proximal_preshape_rad']==tp['grasp_proximal_preshape_rad']
    assert cp['carry_driver_command_excursion_rad']==tp['grasp_driver_command_excursion_rad']
    kwargs=dict(duration=cc['duration_limit_s'],close_timeout=tp['close_timeout_s'],
        thumb_force=tp['hold_force_proxy_n'][0],lift_force=tp['lift_force_proxy_threshold_n'][0],
        approach_feedforward=tp['approach_velocity_feedforward'],
        carry_distance=cp['carry_distance_m'],carry_thumb_force=carry_force,
        carry_load_abort=cp['carry_motor_load_abort_nm'],carry_preload_before_lift=True,
        carry_command_excursion=cp['carry_driver_command_excursion_rad'],
        carry_finger_load_compensation=cp['carry_finger_load_compensation'],
        carry_body_joint_damper=cp['carry_body_joint_damper'],carry_prelift_dwell=cp['carry_prelift_proxy_dwell_s'],
        carry_body_withdrawal=cp['carry_body_withdrawal'],carry_support_inset=cp['carry_support_inset_m'],
        carry_raise_height=a.carry_raise_height,carry_constrained_raise=a.carry_constrained_raise,
        carry_proximal_preshape=cp['carry_proximal_preshape_rad'],
        contact_cone=solver['cone'],contact_impratio=float(solver['impratio']),
        hand_contact_impedance=tc['hand_tool_compliance_revision']['selected_impedance'],
        tool_lift_height=tp['tool_lift_height_m'],resolve_tool_pose_ambiguity=tp['resolve_tool_pose_ambiguity'],
        release_extra_opening=tp['release_extra_opening_rad'],
        release_driver_openings=tp.get('release_driver_openings_rad'),
        release_preserve_posture=tp.get('release_preserve_posture',False),
        lower_xy_offset=tp['lower_xy_offset_m'],
        physics_timestep=float(solver['timestep']),physics_threads=tc['physics_worker_threads'],
        sleep_idle_keys=tc['native_idle_key_sleep_revision'] is not None,
        sleep_idle_references=tc['native_idle_reference_sleep_revision'] is not None,
        loaded_station_route=save('loaded_station_route',cp['loaded_station_route']),
        groot_loaded_seconds=route['duration_s'],groot_handoff_seconds=route['handoff_seconds'],
        groot_carry_com_change=cp['carrying_com_height_change_m'],groot_carry_wrist_height=cp['carrying_wrist_height_m'],
        groot_heading_gain=route['heading_gain'],groot_navigation_route=save('navigation',navigation),
        sole_contact_response=save('sole_response',cc['sole_contact_response_candidate']),
        carrying_station_goal=save('arrival',cp['carrying_station_arrival']),
        stationary_heading_target=route['stationary_heading_target'],
        carrying_station_arm=save('inspection',inspection),
        carrying_station_stand=save('stance',cp['carrying_station_stand']))
    if alignment is not None:kwargs['groot_arm_alignment']=save('arm_alignment',alignment)
    if a.contact_noslip_iterations is not None:kwargs['contact_noslip_iterations']=a.contact_noslip_iterations
    save('selected_arguments',{k:str(v) if isinstance(v,Path) else v for k,v in kwargs.items()})
    result=run(station,out,prepare_only=a.prepare_only,**kwargs)
    actual=json.loads((out/'policy_source/tool_prior.json').read_text());contract=json.loads((out/'contract.json').read_text())
    checks=dict(new_tool_shape=actual['tool_shape_sha256']==tp['tool_shape_sha256'],
        new_tool_grasp=actual['grasp_geometry']==tp['grasp_geometry'],
        new_tool_holding_force=actual['hold_force_proxy_n']==tp['hold_force_proxy_n'],
        declared_transport_preload=actual['carry_hold_force_proxy_n']==[carry_force,.5*carry_force,.5*carry_force],
        transport_preload_before_lift=actual['carry_preload_before_lift'] is True,
        correct_tool_mass=actual['known_tool_mass_kg']==tc['tool_physical_geometry']['compiled_mass_kg'],
        same_initial_positions=contract['initial_qpos']==tc['initial_qpos'],
        same_initial_velocities=contract['initial_qvel']==tc['initial_qvel'],
        official_motor_count=contract['laboratory_actuation']['robot_motor_count']==43,
        native_device_idle=contract['laboratory_actuation']['device_mode']=='idle_only',
        source_own_wrist_clearance=actual['grasp_geometry'].get('own_robot_separation')==tp['grasp_geometry']['own_robot_separation'],
        declared_additional_raise=actual.get('carry_raise_height_m',.05)==a.carry_raise_height,
        declared_raise_planner=actual.get('carry_constrained_raise',False)==a.carry_constrained_raise)
    if alignment is not None:
        checks['declared_carry_alignment']=actual['groot_loaded_transport'].get('arm_alignment')==alignment
        checks['restore_inspection_orientation']=actual['carrying_station_arm'].get('restore_pre_alignment_orientation') is True
    if a.contact_noslip_iterations is not None:
        checks['declared_friction_solver']=int(contract['contact_solver_revision']['selected_option_attributes']['noslip_iterations'])==a.contact_noslip_iterations
    if a.corridor_lateral_gain is not None:
        checks['declared_corridor_lateral_feedback']=actual['groot_loaded_transport']['navigation_request']==navigation
    if a.corridor_timeout is not None:
        checks['declared_corridor_deadline']=actual['groot_loaded_transport']['navigation_request'][2]['timeout_s']==a.corridor_timeout
    # Independently locate the declared unposed COM relative to the grasp.
    import mujoco
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    body=m.body('tweezer').id;root=d.xpos[body];R=d.xmat[body].reshape(3,3)
    cad_com=R.T@(d.subtree_com[body]-root)+np.array(tc['tool_physical_geometry']['root_in_asset_m'])
    transform=np.array(actual['grasp_geometry']['source_tool_from_wrist'])
    mapped=transform[:3,:3]@actual['known_tool_com_in_wrist_m']+transform[:3,3]
    checks['source_com_frame_consistent']=bool(np.max(abs(mapped-cad_com))<1e-12)
    report=dict(scope=__doc__,checks=checks,passed_preparation=all(checks.values()),
        prepared_only=a.prepare_only,tool_reference_contract_sha256=sha(tool/'contract.json'),
        carry_reference_contract_sha256=sha(reference/'contract.json'),contract_sha256=sha(out/'contract.json'),
        preceding_tool_reviews=qualification,known_tool_com_in_wrist_m=actual['known_tool_com_in_wrist_m'],
        old_carry_force_n=cp['carry_hold_force_proxy_n'],new_carry_force_n=actual['carry_hold_force_proxy_n'],
        carry_force_basis='Declared engineering trial, not hardware calibration; increase before lifting, below the verified free-closing command',
        arm_alignment_request=alignment,noslip_iterations=a.contact_noslip_iterations,
        launcher_sha256=sha(inputs/Path(__file__).name),old_tool_success_transferred=False,
        qualified_carry=False,complete_demo_qualified=False,
        result_sha256=sha(out/('preparation.json' if a.prepare_only else 'result.json')))
    save('preparation_review',report)
    print(json.dumps(dict(passed=all(checks.values()),checks=checks)),flush=True)
    if not all(checks.values()) or (not a.prepare_only and result['failure'] is not None):raise SystemExit(1)


if __name__=='__main__':main()
