"""Repeat fresh pickup/corridor and append a work stance and requested sample stages.

A separate preparation gate requires an identical plant, initial state and
preceding controller prior. The extension is a new attempt, not inherited
success. Optional same-episode sample stages require their own physical and
controller checks; the launcher never credits a complete experiment.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np

from device_contact_scope import sha
from run_tool_grasp import run


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['station','reference','request','output']:p.add_argument(name,type=Path)
    p.add_argument('--physics-report',default='physical_review_frozen_camera.json')
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--sleep-idle-references',action='store_true',
        help='Allow only the passive gold reference and its cap to sleep and wake through native contact')
    a=p.parse_args()
    if Path(a.physics_report).name!=a.physics_report:p.error('Physics report must be local to the reference run')
    station,reference,request,output=[getattr(a,n).resolve() for n in ['station','reference','request','output']]
    c=json.loads((reference/'contract.json').read_text())
    r=json.loads((reference/'result.json').read_text())
    prior=json.loads((reference/'policy_source/tool_prior.json').read_text())
    physics=json.loads((reference/a.physics_report).read_text())
    assert physics['passed'] and r['failure'] is None
    assert physics['source_trace_sha256']==r['trace_sha256']==sha(reference/'trace.npz')
    assert physics['source_model_sha256']==c['model_sha256']==sha(reference/'world.xml')
    assert r['contract_sha256']==sha(reference/'contract.json')
    assert sha(reference/'policy_source/tool_prior.json')==c['controller_prior_sha256']
    for name in ['controller_replay.json','source_limit_review.json']:
        assert json.loads((reference/name).read_text())['passed']
    assert sha(station/'contract.json')==c['station_contract_sha256']
    assert sha(station/'review.json')==c['station_review_sha256']
    preparation=output.with_name(output.name+'_preparation')
    inputs=output.with_name(output.name+'_inputs');inputs.mkdir(parents=True,exist_ok=False)
    (inputs/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    def save(name,value):
        path=inputs/(name+'.json');path.write_text(json.dumps(value,indent=2)+'\n');return path
    route=prior['groot_loaded_transport']
    solver=c['contact_solver_revision']['selected_option_attributes']
    kwargs=dict(duration=c['duration_limit_s'],close_timeout=prior['close_timeout_s'],
        thumb_force=prior['hold_force_proxy_n'][0],lift_force=prior['lift_force_proxy_threshold_n'][0],
        approach_feedforward=prior['approach_velocity_feedforward'],
        carry_distance=prior['carry_distance_m'],carry_thumb_force=prior['carry_hold_force_proxy_n'][0],
        carry_load_abort=prior['carry_motor_load_abort_nm'],carry_preload_before_lift=prior['carry_preload_before_lift'],
        carry_command_excursion=prior['carry_driver_command_excursion_rad'],
        carry_finger_load_compensation=prior['carry_finger_load_compensation'],
        carry_body_joint_damper=prior['carry_body_joint_damper'],carry_prelift_dwell=prior['carry_prelift_proxy_dwell_s'],
        carry_body_withdrawal=prior['carry_body_withdrawal'],carry_support_inset=prior['carry_support_inset_m'],
        carry_proximal_preshape=prior['carry_proximal_preshape_rad'],
        contact_cone=solver['cone'],contact_impratio=float(solver['impratio']),
        tool_lift_height=prior['tool_lift_height_m'],resolve_tool_pose_ambiguity=prior['resolve_tool_pose_ambiguity'],
        release_extra_opening=prior['release_extra_opening_rad'],
        physics_timestep=float(solver['timestep']),physics_threads=c['physics_worker_threads'],
        sleep_idle_keys=c['native_idle_key_sleep_revision'] is not None,
        sleep_idle_references=a.sleep_idle_references,
        loaded_station_route=save('loaded_station_route',prior['loaded_station_route']),
        groot_loaded_seconds=route['duration_s'],groot_handoff_seconds=route['handoff_seconds'],
        groot_carry_com_change=prior['carrying_com_height_change_m'],groot_carry_wrist_height=prior['carrying_wrist_height_m'],
        groot_heading_gain=route['heading_gain'],groot_navigation_route=save('navigation',route['navigation_request']),
        sole_contact_response=save('sole_response',c['sole_contact_response_candidate']),
        carrying_station_goal=save('arrival',prior['carrying_station_arrival']),
        stationary_heading_target=route['stationary_heading_target'],
        carrying_station_arm=save('inspection',prior['carrying_station_arm']),carrying_station_stand=request)
    save('selected_arguments',{k:str(v) if isinstance(v,Path) else v for k,v in kwargs.items()})
    run(station,preparation,prepare_only=True,**kwargs)
    actual=json.loads((preparation/'policy_source/tool_prior.json').read_text())
    prepared=json.loads((preparation/'contract.json').read_text())
    equality={k:actual.get(k)==v for k,v in prior.items()}
    unchanged_plant=sha(preparation/'world.xml')==c['model_sha256']
    sleep_revision=prepared.get('native_idle_reference_sleep_revision')
    if a.sleep_idle_references:
        assert sleep_revision and sleep_revision['source_world_sha256']==c['model_sha256']
        assert sleep_revision['world_sha256']==sha(preparation/'world.xml')
        assert sleep_revision['bodies']==['pike_reference','pike_reference_cap']
        candidate=ET.parse(preparation/'world.xml');original=ET.parse(reference/'world.xml')
        for name in sleep_revision['bodies']:
            new=candidate.find(".//body[@name='"+name+"']")
            old=original.find(".//body[@name='"+name+"']")
            assert new.get('sleep')=='allowed'
            if old.get('sleep') is None:new.attrib.pop('sleep')
            else:new.set('sleep',old.get('sleep'))
        unchanged_plant=ET.tostring(candidate.getroot())==ET.tostring(original.getroot())
    checks=dict(preceding_prior_unchanged=all(equality.values()),
        only_requested_prior_added=set(actual)-set(prior)=={'carrying_station_stand'},
        extension_request_bound=actual.get('carrying_station_stand')==json.loads(request.read_text()),
        initial_qpos_unchanged=np.array_equal(prepared['initial_qpos'],c['initial_qpos']),
        initial_qvel_unchanged=np.array_equal(prepared['initial_qvel'],c['initial_qvel']),
        public_robot_unchanged=sha(preparation/'controller_model/world.xml')==sha(reference/'controller_model/world.xml'))
    checks['plant_unchanged_except_declared_native_sleep' if a.sleep_idle_references else 'plant_bytes_unchanged']=unchanged_plant
    report=dict(scope=__doc__,passed=all(checks.values()),checks={k:bool(v) for k,v in checks.items()},
        preceding_prior_comparison=equality,reference_contract_sha256=sha(reference/'contract.json'),
        preparation_contract_sha256=sha(preparation/'contract.json'),request_sha256=sha(request),
        launcher_sha256=sha(inputs/Path(__file__).name),native_idle_reference_sleep_revision=sleep_revision,
        qualification_transferred=False,complete_demo_qualified=False)
    save('preparation_review',report)
    print(json.dumps(dict(preparation_passed=report['passed'],checks=report['checks'])),flush=True)
    if not report['passed']:raise SystemExit(1)
    if a.prepare_only:return
    result=run(station,output,**kwargs)
    save('execution_receipt',dict(preparation_review_sha256=sha(inputs/'preparation_review.json'),
        result_sha256=sha(output/'result.json'),status=result['status'],complete_demo_qualified=False))
    raise SystemExit(0 if result['failure'] is None else 1)


if __name__=='__main__':main()
