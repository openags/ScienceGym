"""Build the evidence-linked first-measurement contract, without execution credit."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    old=json.loads((ROOT/'viewer/cooling_concept_v2/single_measurement_demo.json').read_text())
    provenance=ROOT/'tasks/directional_cooling_operations_v3/provenance.json'
    inventory=ROOT/'tasks/directional_cooling_operations_v3/source_inventory.json'
    sources=json.loads(inventory.read_text())['sources']
    wanted=['MAIN_PDF','SI','FTIR_MANUAL','PIKE_DTGS_MANUAL']
    evidence={s['id']:{k:s.get(k) for k in ['url','sha256','retrieved_file_name','redistributed']}
              for s in sources if s['id'] in wanted}
    assert set(evidence)==set(wanted)
    evidence['MAIN_PDF']['locator']='Methods: Optical property measurement; Figure 2c (E_OPT)'
    evidence['SI']['locator']='Note 2, PDF p13 (emitter material and coatings; witness size remains inferred)'
    evidence['FTIR_MANUAL']['locator']='Printed pp52–53: SAMPLE, BACKGROUND, OK/ENTER; OMNIC readiness'
    evidence['PIKE_DTGS_MANUAL']['locator']='Printed pp4–5: gold reference, substitution, sample placement, protective cap'
    # Each operation describes a required outcome, never a fabricated observation.
    groups=[
        ('preflight',[('inspect_initial_conditions',[],'All declared preparation conditions inspected')]),
        ('collect_tool',[('approach_tool',['tweezer'],'Observed reachable tool approach'),('grasp_tool',['tweezer'],'Tool held by actual hand contact')]),
        ('to_materials',[('walk_to_materials',['tweezer'],'Arrived at material station while retaining tool')]),
        ('collect_specimen',[('observe_specimen',['optical_witness_white'],'Unique sample identity and accessible uncoated rim'),('pick_specimen',['tweezer','optical_witness_white'],'Sample lifted by tip contact without touching its coated face')]),
        ('to_ftir',[('carry_specimen_to_ftir',['tweezer','optical_witness_white'],'Loaded interstation transfer completed')]),
        ('stage_objects',[('stage_specimen',['optical_witness_white'],'Sample stably supported in declared clean location'),('stage_tool',['tweezer'],'Tool supported and free hand available')]),
        ('reference_setup',[('open_cover',['nicolet_cover'],'Cover stably open and robot clear'),('uncover_reference',['pike_reference','pike_reference_cap'],'Reference lifted out of its supported protective cap by a non-optical grasp'),('install_reference',['pike_reference'],'Reference supported in its proper measurement position'),('close_reference_cover',['nicolet_cover'],'Cover closed without obstruction')]),
        ('background',[('press_background',['background_key'],'Physical BACKGROUND activation'),('confirm_background',['enter_key'],'Physical ENTER activates a valid background request'),('wait_background',['nicolet'],'Background process completes with configuration-bound receipt')]),
        ('exchange',[('open_for_exchange',['nicolet_cover'],'Cover stably open'),('remove_reference',['pike_reference'],'Reference lifted from port with a non-optical grasp'),('protect_reference',['pike_reference','pike_reference_cap'],'Reference placed back into its supported protective cap and released'),('retrieve_tool',['tweezer'],'Tool reacquired'),('retrieve_specimen',['optical_witness_white','tweezer'],'Staged sample reacquired'),('mount_specimen',['optical_witness_white','tweezer'],'Correct sample supported and oriented at port'),('park_tool',['tweezer'],'Tool released to stable staging support'),('close_sample_cover',['nicolet_cover'],'Cover closed without obstruction')]),
        ('sample',[('press_sample',['sample_key'],'Physical SAMPLE activation with valid background'),('confirm_sample',['enter_key'],'Physical ENTER starts valid sample acquisition'),('wait_sample',['nicolet'],'Sample process completes and links original background receipt')]),
        ('unload',[('open_for_unload',['nicolet_cover'],'Cover open'),('collect_tool_for_unload',['tweezer'],'Tool reacquired'),('unload_specimen',['optical_witness_white','tweezer'],'Measured specimen removed without identity reset'),('store_specimen',['optical_witness_white'],'Specimen rests on assigned clean support')]),
        ('cleanup',[('return_tool',['tweezer'],'Tool released in its assigned return region'),('close_final_cover',['nicolet_cover'],'Sample compartment closed'),('exit_and_check',['robot'],'Robot clear; final object and device state checks pass')])]
    manual_stages={'reference_setup','background','exchange','sample','unload','cleanup'}
    stages=[];previous=None
    for stage,items in groups:
        actions=[]
        for ident,objects,goal in items:
            actions.append(dict(id=ident,objects=objects,requires_previous=previous,
                evidence=['MAIN_PDF']+(['FTIR_MANUAL','PIKE_DTGS_MANUAL'] if stage in manual_stages else []),
                reconstruction='Robot motion, grasp, station route and support choices are inferred; source documents establish measurement and instrument-use requirements.',
                outcome=goal,success_requires='Observed completion plus independent physical/object-state check',
                failure_policy='Reobserve and replan only while objects remain supported and identifiable; otherwise stop and retain failure',
                execution_status='not_executed_as_continuous_episode'))
            previous=ident
        stages.append(dict(id=stage,actions=actions))
    objects={name:dict(runtime_name=name,kind=kind) for name,kind in [
        ('tweezer','ordinary_tool'),('optical_witness_white','coated_copper_sample'),
        ('pike_reference','gold_reference'),('pike_reference_cap','protective_cap'),
        ('nicolet_cover','hinged_access'),('nicolet','instrument'),('robot','G1_Dex3'),
        ('background_key','push_button'),('sample_key','push_button'),('enter_key','push_button')]}
    objects['nicolet']['runtime_name']='lab_nicolet';objects['robot']['runtime_name']='pelvis'
    for name,i in [('background_key',1),('sample_key',0),('enter_key',2)]:objects[name]['runtime_name']='nicolet_key_'+str(i)
    for obj in objects.values():obj['binding_status']='requires_selected_full_episode_model_check'
    supports={
        'tool_tray':dict(runtime_name='carrier_tray',kind='existing_tool_support'),
        'materials_support':dict(runtime_name='materials_glass_slide',kind='ordinary_sourced_glass_slide'),
        'ftir_support':dict(runtime_name='ftir_glass_slide',kind='ordinary_sourced_glass_slide'),
        'reference_storage':dict(runtime_name='pike_reference_cap',kind='protective_cap_nonoptical_seat'),
        'cap_storage':dict(runtime_name='lab_part_1514',binding_type='geom',kind='declared_region_on_existing_ftir_worktop'),
        'measurement_port':dict(runtime_name='installed_pike_panel_source_frame',kind='accessory_sample_port')}
    for value in supports.values():value['binding_status']='pending_continuous_episode_initial_inspection'
    states={
        'tweezer':dict(holder=None,support='tool_tray',station='ftir'),
        'optical_witness_white':dict(holder=None,support='materials_support',station='materials',mounted=False,face='up'),
        'pike_reference':dict(holder=None,support='reference_storage',station='ftir',mounted=False,protected_by='pike_reference_cap'),
        'pike_reference_cap':dict(holder=None,support='cap_storage',station='ftir',protecting='pike_reference'),
        'nicolet_cover':dict(closed=True),
        'nicolet':dict(ready=False,phase='idle',background_available=False,sample_completed=False),
        'robot':dict(station='tool_approach',right_hand=None,clear_of_instrument=False)}
    # Expected effects specify what observations must establish. They never
    # mutate physics or substitute commanded poses for measured state.
    changes={
        'inspect_initial_conditions':{'nicolet':dict(ready=True)},
        'approach_tool':{'robot':dict(station='ftir')},
        'grasp_tool':{'tweezer':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='tweezer')},
        'walk_to_materials':{'robot':dict(station='materials'),'tweezer':dict(station='materials')},
        'pick_specimen':{'optical_witness_white':dict(holder='tweezer',support=None)},
        'carry_specimen_to_ftir':{'robot':dict(station='ftir'),'tweezer':dict(station='ftir'),'optical_witness_white':dict(station='ftir')},
        'stage_specimen':{'optical_witness_white':dict(holder=None,support='ftir_support',face='up')},
        'stage_tool':{'tweezer':dict(holder=None,support='tool_tray'),'robot':dict(right_hand=None)},
        'open_cover':{'nicolet_cover':dict(closed=False)},
        'uncover_reference':{'pike_reference':dict(holder='robot.right_hand',support=None,protected_by=None),'pike_reference_cap':dict(protecting=None),'robot':dict(right_hand='pike_reference')},
        'install_reference':{'pike_reference':dict(holder=None,support='measurement_port',mounted=True),'robot':dict(right_hand=None)},
        'close_reference_cover':{'nicolet_cover':dict(closed=True)},
        'press_background':{'nicolet':dict(phase='armed_background')},
        'confirm_background':{'nicolet':dict(phase='acquiring_background')},
        'wait_background':{'nicolet':dict(phase='background_ready',background_available=True)},
        'open_for_exchange':{'nicolet_cover':dict(closed=False)},
        'remove_reference':{'pike_reference':dict(holder='robot.right_hand',support=None,mounted=False),'robot':dict(right_hand='pike_reference')},
        'protect_reference':{'pike_reference':dict(holder=None,support='reference_storage',protected_by='pike_reference_cap'),'pike_reference_cap':dict(protecting='pike_reference'),'robot':dict(right_hand=None)},
        'retrieve_tool':{'tweezer':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='tweezer')},
        'retrieve_specimen':{'optical_witness_white':dict(holder='tweezer',support=None)},
        'mount_specimen':{'optical_witness_white':dict(holder=None,support='measurement_port',mounted=True,face='down')},
        'park_tool':{'tweezer':dict(holder=None,support='tool_tray'),'robot':dict(right_hand=None)},
        'close_sample_cover':{'nicolet_cover':dict(closed=True)},
        'press_sample':{'nicolet':dict(phase='armed_sample')},
        'confirm_sample':{'nicolet':dict(phase='acquiring_sample')},
        'wait_sample':{'nicolet':dict(phase='complete',sample_completed=True)},
        'open_for_unload':{'nicolet_cover':dict(closed=False)},
        'collect_tool_for_unload':{'tweezer':dict(holder='robot.right_hand',support=None),'robot':dict(right_hand='tweezer')},
        'unload_specimen':{'optical_witness_white':dict(holder='tweezer',support=None,mounted=False)},
        'store_specimen':{'optical_witness_white':dict(holder=None,support='ftir_support',face='up')},
        'return_tool':{'tweezer':dict(holder=None,support='tool_tray'),'robot':dict(right_hand=None)},
        'close_final_cover':{'nicolet_cover':dict(closed=True)},
        'exit_and_check':{'robot':dict(station='exit',clear_of_instrument=True)}}
    initial_expected=json.loads(json.dumps(states))
    for stage in stages:
        for action in stage['actions']:
            ident=action['id'];effects=changes.get(ident,{})
            relevant=set(action['objects'])|set(effects)|{'robot','nicolet','nicolet_cover'}
            action['required_object_states']={key:dict(states[key]) for key in sorted(relevant) if key in states}
            action['required_initial_inspection']=ident!='inspect_initial_conditions'
            action['expected_observed_effects']=effects
            action['effects_write_plant_state']=False
            action['required_evidence_types']=['continuous_sensor_trace','independent_contact_and_identity_check']
            for key,delta in effects.items():states[key].update(delta)
            if ident in {'uncover_reference','install_reference','remove_reference','protect_reference','mount_specimen','unload_specimen'}:
                action['required_manipulation_substeps']=['observe_and_identify','approach','establish_contact',
                    'lift_or_release_from_source','transfer_or_reorient','establish_destination_hold_or_support',
                    'release_and_withdraw','verify_identity_support_and_surface_clearance']
    return dict(schema_version='sciencegym.first_measurement.v1',visibility='author_and_evaluator_only',
        paper_doi='10.1038/s41467-018-07293-9',robot='Unitree G1 29DoF rev1.0 + official Dex3',
        scope='One white-witness FTIR substitution measurement with transport and cleanup',
        sources=evidence,source_inventory_sha256=sha(inventory),provenance_sha256=sha(provenance),
        objects=objects,supports=supports,expected_initial_states=initial_expected,expected_final_states=states,
        object_state_fields=['id','holder','support','station','mounted','protected_by','orientation_valid','last_observed_at_s'],
        object_invariants=['Every transfer has a measured source and destination; identities never change',
            'Holder and support transitions are observed, never applied to plant poses',
            'No sample or tool attachment equality; support/grasps require contact evidence',
            'Measurement receipts bind specimen and configuration; background changes invalidate dependent requests'],
        initial_conditions=[dict(condition=s,status='pending_runtime_inspection') for s in old['initial_conditions']],
        stages=stages,final_conditions=old['final_conditions']+['Robot safely clear of the instrument'],
        device_process=dict(module='ftir_process.py',observation_source='plant_adapter_only',
            actor_feedback='FTIRProcess.operator_status; powered/software/configuration and physical keys only',
            private_evaluator='FTIRProcedureAudit.receipts; never an actor observation',
            private_mount_classifier='ftir_mount_audit.NativeMountAudit; contact support and settling dwell, not instrument feedback',
            cover_and_mount_are_task_conditions_not_claimed_instrument_sensors=True,
            console_completion_is_task_success=False,
            task_success_requires='Correct reference/sample, mount, cover, selector and configuration throughout acquisition, checked independently',
            acquisition_wait_s=12.,wait_basis='Compressed development interval, not reported instrument performance',
            scientific_spectra_generated=False,manual_actions_hidden=False),
        first_demo_acceptance=dict(independent_successful_starts_required=2,complete_runs_passed=0,
            benchmark_qualification_transferred=False,full_paper_branches_passed=0),
        geometry_selection=dict(specimen='Bare 25 mm coupon; diameter, masked rim and paint thickness are inferred',
            staging='Sourced ordinary glass supports, with inferred placement; component clearance passed, whole-body execution remains pending',
            staging_candidate='simulation/g1_cooling_demo/analysis/measurement_scene_09/binding.json',
            collision_revision='External native supports; optical recess and aperture retained. Geometry and passive support checks do not qualify manipulation.',
            inferred_annular_holder_adopted=False),
        surface_contact_policy=dict(tool_on_specimen='Uncoated copper only',
            specimen_staging='Uncoated back supported; painted face points up',
            specimen_mounting='Reconstructed flat-specimen support may contact peripheral paint outside the 18 mm measurement aperture; mounting must be independently validated',
            measurement_aperture='No loaded contact inside the physical aperture; support on its outer rim is allowed',
            reference='No loaded contact on the gold optical face, including collision-envelope contacts inside its footprint'),
        continuous_execution_qualified=False)


if __name__=='__main__':
    path=ROOT/'tasks/directional_cooling_demo_v1/measurement_contract.json'
    path.parent.mkdir(exist_ok=True)
    result=build();path.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(stages=len(result['stages']),actions=sum(len(s['actions']) for s in result['stages']),qualified=False)))
