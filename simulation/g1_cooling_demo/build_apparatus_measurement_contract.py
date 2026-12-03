"""Define the complete two-tool manipulation route for the apparatus candidate.

This definition does not select or accept the candidate scene. All state effects
are expected observations; no effect writes simulator state. The vacuum pen
handles only the uncoated back, and bridge supports contact only the copper rim.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from build_measurement_contract import build, ROOT, sha


def candidate_contract(candidate):
    base=build();old={a['id']:a for s in base['stages'] for a in s['actions']}
    binding=json.loads((candidate/'review.json').read_text())
    assert binding['world_sha256']==sha(candidate/'world.xml')
    sources=deepcopy(base['sources'])
    for key,path in [('VACUUM_PEN','assets/idealtek_uvo_draft_v1/source.json'),('GLASS_SLIDE','assets/fisherbrand_12550a3_v1/source.json')]:
        sources[key]=dict(local_reference=path,sha256=sha(ROOT/path),paper_reported=False,
                          role='Inferred external handling apparatus; not a reported paper method')
    objects=deepcopy(base['objects']);objects['vacuum_pen']=dict(runtime_name='vacuum_pen',kind='ordinary_vacuum_tool',binding_status='candidate_only')
    supports=deepcopy(base['supports'])
    supports.update(materials_bridge=dict(runtime_names=['staging_slide_a','staging_slide_b'],kind='two_ordinary_glass_supports'),
        unload_bridge=dict(runtime_names=['unload_slide_a','unload_slide_b'],kind='two_ordinary_glass_supports'),
        materials_tool_rest=dict(runtime_name='lab_part_429',binding_type='geom',kind='inferred_clean_materials_worktop_region'),
        pen_origin=dict(runtime_name='lab_part_429',binding_type='geom',kind='source_candidate_pen_return_region'))
    if ET.parse(candidate/'world.xml').find(".//body[@name='pen_parking_rest']") is not None:
        supports['pen_origin']=dict(runtime_name='pen_parking_rest',binding_type='body',kind='authored_passive_bored_parking_rest')
        sources['PEN_REST']=dict(local_reference=str((candidate/'pen_rest_source.json').relative_to(ROOT)),
            sha256=sha(candidate/'pen_rest_source.json'),paper_reported=False,
            role='Explicitly authored laboratory parking rest; not a manufacturer accessory')
    states=deepcopy(base['expected_initial_states'])
    states['vacuum_pen']=dict(holder=None,support='pen_origin',station='materials',suction='released')
    states['robot']['left_hand']=None
    initial=deepcopy(states);rows=[]
    def original(stage,name):
        a=deepcopy(old[name]);rows.append((stage,a))
    def action(stage,name,objects_,outcome,effects,manual=False):
        rows.append((stage,dict(id=name,objects=objects_,outcome=outcome,
            expected_observed_effects=effects,evidence=['MAIN_PDF','VACUUM_PEN','GLASS_SLIDE']+(['FTIR_MANUAL','PIKE_DTGS_MANUAL'] if manual else []),
            reconstruction='Robot trajectory, two-tool exchange, suction handling and glass-support locations are inferred, and require physical validation.',
            success_requires='Observed completion and independent native contact, surface and identity checks',
            failure_policy='Stop motion and preserve the scene on lost load, ambiguous identity, painted-face contact or excessive penetration; recover only from a supported identifiable state',
            required_evidence_types=['continuous_sensor_trace','independent_contact_and_identity_check'],
            execution_status='not_executed_as_continuous_episode')))
    for stage,name in [('preflight','inspect_initial_conditions'),('collect_tool','approach_tool'),('collect_tool','grasp_tool'),
                       ('to_materials','walk_to_materials'),('prepare_specimen','observe_specimen'),('prepare_specimen','pick_specimen')]:original(stage,name)
    action('prepare_specimen','flip_to_materials_bridge',['tweezer','optical_witness_white'],
        'Rotate the actual copper sample to coating-down and release on the two glass supports through uncoated rim contact',
        {'optical_witness_white':dict(holder=None,support='materials_bridge',face='down')})
    action('exchange_tools','park_tweezer_at_materials',['tweezer'],'Release the tweezer to its clean material-station rest',
        {'tweezer':dict(holder=None,support='materials_tool_rest'),'robot':dict(right_hand=None)})
    action('exchange_tools','pick_vacuum_pen',['vacuum_pen'],'Acquire the pen from its original support with the robot hand',
        {'vacuum_pen':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='vacuum_pen')})
    action('collect_with_pen','suction_pick_specimen',['vacuum_pen','optical_witness_white'],
        'Contact the exposed copper back, operate the pen button, establish a seal and lift through a measured load-bearing cup interface',
        {'vacuum_pen':dict(suction='holding'),'optical_witness_white':dict(holder='vacuum_pen',support=None)})
    action('to_ftir','carry_pen_specimen_to_ftir',['vacuum_pen','optical_witness_white'],
        'Carry the same specimen to the FTIR station while retaining hand grasp and cup contact',
        {'robot':dict(station='ftir'),'vacuum_pen':dict(station='ftir'),'optical_witness_white':dict(station='ftir')})
    action('stage_objects','release_to_unload_bridge',['vacuum_pen','optical_witness_white'],
        'Support the uncoated outer rim on the unload bridge, vent the cup, and withdraw without contacting paint',
        {'vacuum_pen':dict(suction='released'),'optical_witness_white':dict(holder=None,support='unload_bridge',face='down')})
    action('stage_objects','park_pen_for_reference',['vacuum_pen'],'Release the pen to the empty original tool tray',
        {'vacuum_pen':dict(holder=None,support='tool_tray'),'robot':dict(right_hand=None)})
    for stage,names in [('reference_setup',['open_cover','uncover_reference','install_reference','close_reference_cover']),
                        ('background',['press_background','confirm_background','wait_background']),
                        ('exchange',['open_for_exchange','remove_reference','protect_reference'])]:
        for name in names:original(stage,name)
    action('exchange','retrieve_pen_for_mount',['vacuum_pen'],'Reacquire the staged pen',
        {'vacuum_pen':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='vacuum_pen')})
    action('exchange','reacquire_sample_back',['vacuum_pen','optical_witness_white'],'Suction on the uncoated back and lift the same staged specimen',
        {'vacuum_pen':dict(suction='holding'),'optical_witness_white':dict(holder='vacuum_pen',support=None)})
    action('exchange','mount_specimen_with_pen',['vacuum_pen','optical_witness_white'],
        'Place coating-down on the original port, establish support, vent the cup and withdraw; keep the measurement aperture clear',
        {'vacuum_pen':dict(suction='released'),'optical_witness_white':dict(holder=None,support='measurement_port',mounted=True,face='down')},manual=True)
    action('exchange','park_pen_for_acquisition',['vacuum_pen'],'Return the pen to the tray and free the operating hand',
        {'vacuum_pen':dict(holder=None,support='tool_tray'),'robot':dict(right_hand=None)})
    for stage,names in [('exchange',['close_sample_cover']),('sample',['press_sample','confirm_sample','wait_sample']),('unload',['open_for_unload'])]:
        for name in names:original(stage,name)
    action('unload','retrieve_pen_for_unload',['vacuum_pen'],'Reacquire the pen after opening the sample compartment',
        {'vacuum_pen':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='vacuum_pen')})
    action('unload','remove_sample_with_pen',['vacuum_pen','optical_witness_white'],'Contact the copper back and lift the measured original specimen from the port',
        {'vacuum_pen':dict(suction='holding'),'optical_witness_white':dict(holder='vacuum_pen',support=None,mounted=False)},manual=True)
    action('unload','stage_measured_sample',['vacuum_pen','optical_witness_white'],'Release the copper rim onto the unload bridge, with paint clear of both glass supports',
        {'vacuum_pen':dict(suction='released'),'optical_witness_white':dict(holder=None,support='unload_bridge',face='down')})
    action('restore_tools','return_pen_to_materials',['vacuum_pen'],'Carry the held pen back to its original material station',
        {'vacuum_pen':dict(station='materials'),'robot':dict(station='materials')})
    action('restore_tools','release_pen_at_origin',['vacuum_pen'],'Replace and release the pen in its assigned starting region',
        {'vacuum_pen':dict(holder=None,support='pen_origin'),'robot':dict(right_hand=None)})
    action('restore_tools','retrieve_materials_tweezer',['tweezer'],'Reacquire the original tweezer from its material-station rest',
        {'tweezer':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='tweezer')})
    action('restore_tools','carry_tweezer_to_ftir',['tweezer'],'Return to the FTIR station holding the same tweezer',
        {'tweezer':dict(station='ftir'),'robot':dict(station='ftir')})
    action('store_sample','rim_grasp_measured_sample',['tweezer','optical_witness_white'],'Grasp only the copper rim and lift from the bridge',
        {'optical_witness_white':dict(holder='tweezer',support=None)})
    action('store_sample','flip_and_store_sample',['tweezer','optical_witness_white'],'Turn coating-up, place the copper back on the original FTIR glass slide, release and withdraw',
        {'optical_witness_white':dict(holder=None,support='ftir_support',face='up')})
    for name in ['return_tool','close_final_cover','exit_and_check']:original('cleanup',name)
    stages=[];previous=None
    for stage,a in rows:
        if not stages or stages[-1]['id']!=stage:stages.append(dict(id=stage,actions=[]))
        a.update(requires_previous=previous,required_object_states=deepcopy(states),
                 required_initial_inspection=previous is not None,effects_write_plant_state=False)
        for obj,delta in a['expected_observed_effects'].items():states[obj].update(delta)
        stages[-1]['actions'].append(a);previous=a['id']
    base.update(schema_version='sciencegym.first_measurement.apparatus_candidate.v1',
        route_status='candidate_only_not_selected_or_owner_accepted',sources=sources,objects=objects,supports=supports,
        expected_initial_states=initial,expected_final_states=states,stages=stages,
        apparatus_candidate=dict(path=str(candidate.relative_to(ROOT)),world_sha256=sha(candidate/'world.xml'),
                                 initial_state_sha256=sha(candidate/'initial_state.json'),owner_accepted=False),
        preparation_credit='Glass supports and pen are prepared initial conditions; robot placement is not credited',
        vacuum_interface_scope='External cup contact, button actuation, seal, load retention and venting only; no internal pump dynamics',
        source_builder_sha256=sha(Path(__file__)))
    base['surface_contact_policy']['specimen_staging']='Coating-down bridge supports may touch the exposed copper rim only; final storage supports the copper back with coating up'
    base['geometry_selection']['staging_candidate']=str(candidate.relative_to(ROOT))
    base['geometry_selection']['staging']='Four sourced ordinary glass supports in a candidate layout; neither owner acceptance nor whole-chain execution is credited'
    xml=ET.parse(candidate/'world.xml')
    bodies={n.get('name') for n in xml.findall('.//body')};geoms={n.get('name') for n in xml.findall('.//geom')}
    for item in list(objects.values())+list(supports.values()):
        names=item.get('runtime_names',[item.get('runtime_name')])
        if not set(names)<=(geoms if item.get('binding_type')=='geom' else bodies):
            raise ValueError('Candidate runtime binding missing: '+str(names))
        item['binding_status']='present_in_candidate_xml_not_accepted_or_executed'
    return base


def validate(c):
    errors=[];states=deepcopy(c['expected_initial_states']);previous=None;seen=set()
    for stage in c['stages']:
        for a in stage['actions']:
            name=a['id']
            if name in seen or a['requires_previous']!=previous:errors.append(name+': broken identity/order')
            if a['required_object_states']!=states:errors.append(name+': stale preconditions')
            if a['effects_write_plant_state']:errors.append(name+': direct physics effect')
            if not set(a['objects'])<=set(c['objects']) or not set(a['evidence'])<=set(c['sources']):errors.append(name+': unbound object/source')
            for obj,delta in a['expected_observed_effects'].items():states[obj].update(delta)
            held=[obj for obj,s in states.items() if s.get('holder')=='robot.right_hand']
            if held!=([states['robot']['right_hand']] if states['robot']['right_hand'] else []):errors.append(name+': conflicting hand ownership')
            for obj,s in states.items():
                if s.get('holder') and s.get('support'):errors.append(name+': ambiguous support '+obj)
                if s.get('support') and s['support'] not in c['supports']:errors.append(name+': unbound support '+obj)
                if s.get('holder') in {'tweezer','vacuum_pen'}:
                    parent=states[s['holder']]
                    if parent.get('holder')!='robot.right_hand' or parent['station']!=s['station']:errors.append(name+': unsupported carried chain '+obj)
            previous=name;seen.add(name)
    if states!=c['expected_final_states']:errors.append('Final states do not match')
    if not (states['optical_witness_white']['support']=='ftir_support' and states['optical_witness_white']['face']=='up' and
            states['vacuum_pen']['support']=='pen_origin' and states['tweezer']['support']=='tool_tray' and
            states['pike_reference']['protected_by']=='pike_reference_cap' and states['nicolet']['sample_completed'] and
            states['nicolet_cover']['closed'] and states['robot']['clear_of_instrument']):errors.append('Incomplete cleanup')
    return errors


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('candidate',type=Path);parser.add_argument('output',type=Path)
    a=parser.parse_args();c=candidate_contract(a.candidate.resolve());errors=validate(c)
    if errors:raise ValueError(errors)
    bad=deepcopy(c);bad['stages'][2]['actions'][0]['expected_observed_effects']['robot']['right_hand']='vacuum_pen'
    if not validate(bad):raise AssertionError('Conflicting hand ownership was not rejected')
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/'measurement_contract.json').write_text(json.dumps(c,indent=2)+'\n')
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(passed_definition_check=True,actions=sum(len(s['actions']) for s in c['stages']),stages=len(c['stages']),
                runtime_object_and_support_names_resolved=True,
                conflicting_hand_negative_control_rejected=True,contract_sha256=sha(a.output/'measurement_contract.json'),
                selected_scene_changed=False,execution_qualified=False,owner_accepted=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
