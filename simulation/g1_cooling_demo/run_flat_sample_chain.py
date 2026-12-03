"""Extend this flat-tool corridor with same-episode sample manipulation.

Preparation checks the initial state and preceding controller configuration,
plus either the unchanged plant or an explicitly declared two-pair contact
response revision. Actual execution requires the new tool and corridor's own
independent reviews. No initialized sample diagnostic is spliced into the run.
"""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha
from run_tool_grasp import run

SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['station','corridor','tool_run','stroke','request','output']:p.add_argument(name,type=Path)
    p.add_argument('--prepare-only',action='store_true')
    p.add_argument('--tip-response-time',type=float)
    a=p.parse_args()
    paths={n:getattr(a,n).resolve() for n in ['station','corridor','tool_run','stroke','request','output']}
    station,reference,tool,stroke,request,out=[paths[n] for n in paths]
    c=json.loads((reference/'contract.json').read_text());prior=json.loads((reference/'policy_source/tool_prior.json').read_text())
    assert sha(reference/'policy_source/tool_prior.json')==c['controller_prior_sha256']
    assert sha(reference/'world.xml')==c['model_sha256'] and sha(station/'contract.json')==c['station_contract_sha256']
    tr=json.loads((tool/'result.json').read_text());ts=json.loads((stroke/'review.json').read_text())
    assert tr['failure'] is None and tr['contract_sha256']==sha(tool/'contract.json')
    assert ts['passed_recorded_tool_stroke'] and ts['source_trace_sha256']==tr['trace_sha256']==sha(tool/'trace.npz')
    for name in ['physical_review.json','controller_replay.json','source_limit_review.json']:
        assert json.loads((tool/name).read_text())['passed']
        if not a.prepare_only:assert json.loads((reference/name).read_text())['passed']
    if not a.prepare_only:
        rr=json.loads((reference/'result.json').read_text())
        assert rr['failure'] is None and rr['contract_sha256']==sha(reference/'contract.json')
        assert rr['trace_sha256']==sha(reference/'trace.npz')
    selected=json.loads(request.read_text());cycle=selected['sample_approach']['retained_cycle']
    profile=cycle['retained_grip_profile'];tool_prior=json.loads((tool/'policy_source/tool_prior.json').read_text())
    assert profile['source_tool_contract_sha256']==sha(tool/'contract.json')
    assert profile['source_stroke_review_sha256']==sha(stroke/'review.json')
    assert profile['tool_shape_sha256']==prior['tool_shape_sha256']==tool_prior['tool_shape_sha256']
    assert profile['closed_force_target_n']==tool_prior['tool_squeeze_force_proxy_n']
    assert {k:v for k,v in selected.items() if k not in {'sample_approach','active_retained_inspection'}}==prior['carrying_station_stand']
    if selected.get('active_retained_inspection') is not None:
        assert cycle.get('load_settling') is not None and cycle.get('load_balance') is not None
    inputs=out.with_name(out.name+'_inputs');inputs.mkdir(parents=True,exist_ok=False)
    (inputs/Path(__file__).name).write_bytes(SOURCE_BYTES)
    source_args=reference.with_name(reference.name+'_inputs')/'selected_arguments.json'
    kwargs=json.loads(source_args.read_text())
    # The corridor's old wall-clock horizon must not cut off newly declared
    # manipulation phases. This remains a maximum; success ends on live events.
    duration_basis=None
    opening=selected['sample_approach'].get('open_tool_before_observation')
    if opening is not None:
        reference_result=json.loads((reference/'result.json').read_text())
        inspection=selected['active_retained_inspection']
        work=selected['sample_approach']
        cycle_limit=62.+float(cycle['load_settling']['deadline_s'])-25.
        extra=(float(inspection['motion_seconds'])+5.+float(opening['load_settling']['deadline_s'])+1.
            +float(selected['motion_seconds'])+4.+float(work['work_motion_seconds'])+4.
            +float(work['hover_motion_seconds'])+4.+cycle_limit+2.)
        previous=float(kwargs['duration'])
        kwargs['duration']=max(previous,float(reference_result['simulated_seconds'])+extra)
        duration_basis=dict(original_upper_bound_s=previous,selected_upper_bound_s=kwargs['duration'],
            source_corridor_record_s=reference_result['simulated_seconds'],declared_suffix_upper_bound_s=extra,
            forced_success_time=False,physical_acceptance_changed=False)
    if a.tip_response_time is not None:kwargs['sample_tip_response_time']=a.tip_response_time
    file_keys=['loaded_station_route','groot_navigation_route','sole_contact_response',
               'carrying_station_goal','carrying_station_arm','carrying_station_stand']
    if kwargs.get('groot_arm_alignment') is not None:file_keys.append('groot_arm_alignment')
    for key in file_keys:
        src=request if key=='carrying_station_stand' else Path(kwargs[key])
        dest=inputs/(key+'.json');dest.write_bytes(src.read_bytes());kwargs[key]=dest
    prepared=out.with_name(out.name+'_preparation')
    run(station,prepared,prepare_only=True,**kwargs)
    pc=json.loads((prepared/'contract.json').read_text());pp=json.loads((prepared/'policy_source/tool_prior.json').read_text())
    plant_matches=pc['model_sha256']==c['model_sha256']
    if a.tip_response_time is not None:
        from sample_tip_response_revision import verify
        verify(prepared,pc)
        plant_matches=pc['sample_tip_contact_revision']['source_world_sha256']==c['model_sha256']
    checks=dict(plant_matches_declared_model=plant_matches,same_initial_qpos=pc['initial_qpos']==c['initial_qpos'],
        same_initial_qvel=pc['initial_qvel']==c['initial_qvel'],same_public_robot=sha(prepared/'controller_model/world.xml')==sha(reference/'controller_model/world.xml'),
        preceding_controller_unchanged={k:v for k,v in pp.items() if k!='carrying_station_stand'}=={k:v for k,v in prior.items() if k!='carrying_station_stand'},
        declared_sample_request=pp['carrying_station_stand']==selected,
        original_physical_limits=pc['physical_acceptance']==c['physical_acceptance'],
        original_native_motor_mapping=pc['laboratory_actuation']==c['laboratory_actuation'],
        new_sample_contract_present=bool(pc.get('retained_specimen_contract')),
        physical_state_reset_disabled=pc['integration_period_schedule']['plant_state_reset'] is False)
    report=dict(scope=__doc__,checks=checks,passed_preparation=all(checks.values()),prepared_only=a.prepare_only,
        source_corridor_contract_sha256=sha(reference/'contract.json'),preparation_contract_sha256=sha(prepared/'contract.json'),
        source_arguments_sha256=sha(source_args),request_sha256=sha(request),tool_contract_sha256=sha(tool/'contract.json'),
        stroke_review_sha256=sha(stroke/'review.json'),source_success_transferred=False,
        duration_guard=duration_basis,
        same_plant=pc['model_sha256']==c['model_sha256'],declared_tip_response_time_s=a.tip_response_time,complete_demo_qualified=False)
    (inputs/'preparation_review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(preparation_passed=all(checks.values()),checks=checks)),flush=True)
    if not all(checks.values()):raise SystemExit(1)
    if not a.prepare_only:
        result=run(station,out,**kwargs)
        actual=json.loads((out/'contract.json').read_text())
        assert actual['controller_prior_sha256']==pc['controller_prior_sha256']
        assert actual['model_sha256']==pc['model_sha256']
        if result['failure'] is not None:raise SystemExit(1)


if __name__=='__main__':main()
