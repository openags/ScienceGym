"""Compile explicit action/interface/source links and a readable review guide."""
from validate_manipulation import checked_scene_parts, review_digest, RTD_PARTS, POLARIZER_PARTS, AIR_PARTS, WEATHER_ROOT, WEATHER_PARTS, HEATER_ROOTS, HEATER_PARTS, COATING_PARTS, BATH_ROOT, BATH_PARTS, PROBE_PARTS, TABLE_TOPS, CARRIER_PARTS, COOLER_RAILS, tray_part_ids, witness_parts, SPHERE_PORTS, STOCK_PARTS
import json
import sys
from pathlib import Path
from manipulation_refinement import INTERFACES
from planner import PE_STEPS, pe_slot, PAINT_CANDIDATES, WITNESS_STEPS, WITNESS_LOTS, STOCK_STEPS, STOCK_LOT_KEYS, witness_stock, PIKE_PORT, PIKE_GOLD, PIKE_CAP, PIKE

HERE = Path(__file__).resolve().parent
ASSET_SOURCE = HERE.parents[1] / 'assets/cooling_scene_assets_v2'
sys.path.insert(0, str(ASSET_SOURCE))
from interaction_geometry import TC_CHANNEL_PINS, PIN_SIGNALS, SENSOR_LAYOUT


def read(name, base=HERE):
    return json.loads((base / (name + '.json')).read_bytes())


def write(name, value, base=HERE):
    (base / (name + '.json')).write_text(json.dumps(value, indent=2) + '\n')


# Selectors are explicit per-interface, restricted to named instance roots.
# A geometry selection is a review link, not an executable grasp binding.
COOLERS = ['COOLER_WHITE', 'COOLER_BLACK', 'COOLER_FIXED_BAND', 'COOLER_THERMAL_MAP']
SELECT = {
    'stock': [([root],names) for root,names in STOCK_PARTS.items()],
    'carrier': [([root],parts) for root,parts in CARRIER_PARTS.items()],
    'coating': COATING_PARTS,
    'base': [(COOLERS, ['acrylic_base', 'foam_1', 'foam_2'])],
    'emitter': [(COOLERS, ['emitter_copper', 'PE_support'])],
    'film': [(COOLERS, ['film_spacer', 'cover_lower', 'cover_upper'])],
    'shield': [(COOLERS, ['radiation_shield', 'aperture_plate', 'mylar_base'])],
    'reflector': [(COOLERS, ['reflector_track', 'reflector_carriage', 'solar_reflector', 'fixed_reflector_band'])],
    'bath_lid': [(['THERMO_A25_AC150_HYPOTHESIS'], ['removable_lid', 'lid_handle'])],
    'bath_fill': [([BATH_ROOT], BATH_PARTS), (['CALIBRATION_TABLES'], TABLE_TOPS)],
    'cal_block': [([BATH_ROOT], BATH_PARTS+PROBE_PARTS)],
    'bath_ui': [(['THERMO_A25_AC150_HYPOTHESIS'], ['controller_key', 'controller_key.001', 'controller_key.002', 'controller_key.003', 'controller_key.004'])],
    'angle_controls': [(['HARRICK_PWG_U1R'], POLARIZER_PARTS)],
    'metal_lids': [(['COOLER_WHITE','COOLER_BLACK'], ['baseline_lid','aperture_plate','lid_stand'])],
    'weather_mount': [([WEATHER_ROOT], WEATHER_PARTS)],
    'ambient_mount': [([root], parts) for root,parts in AIR_PARTS.items()],
    'rtd_meter': [(['KEITHLEY_2000'], RTD_PARTS)],
    'daq_terminals': [(['MCC_USB_TC'], ['pin_%02d'%n for pair in TC_CHANNEL_PINS for n in pair] + ['pin_%02d_wire_entry'%n for pair in TC_CHANNEL_PINS for n in pair] + ['pin_%02d_screw'%n for pair in TC_CHANNEL_PINS for n in pair])],
    'probe_attachment': [(['COOLER_THERMAL_MAP'], ['probe_contact_'+s[0] for s in SENSOR_LAYOUT])],
    'optical_access': [(['AGILENT_CARY_5000'], ['sample_lid','sample_front_door']), (['THERMO_NICOLET_6700'], ['sample_bay_lid'])],
    'optical_accessory': [(['AGILENT_CARY_5000'], ['sample_floor','DRA2500_body']), (['THERMO_NICOLET_6700'], ['sample_compartment_floor','IntegratIR_base'])],
    'ftir_connections': [(['THERMO_NICOLET_6700'], ['IntegratIR_detector_connector','IntegratIR_detector_cable','IntegratIR_purge_port'])],
    'optical_reference': [(['AGILENT_CARY_5000'], ['DRA2500_port_plug']), (['THERMO_NICOLET_6700'], ['IntegratIR_gold_reference','IntegratIR_reference_cap','IntegratIR_selector'])],
    'optical_sample': [(['AGILENT_CARY_5000'], ['DRA2500_sample_port']), (['THERMO_NICOLET_6700'], ['IntegratIR_18mm_sample_port'])],
    'solar_mount': [(['EKO_STR_32G'], ['selected_mount_plate','azimuth_mount','elevation_flange_-0.145','elevation_flange_0.145'])],
    'heater': [(HEATER_ROOTS, HEATER_PARTS)],
    'heater_wiring': [(['KEITHLEY_2425'], ['sense','sense.001','force','force.001'])],
    'smu_ui': [(['KEITHLEY_2425'], ['output_button','power'])],
    'daq_box': [(['MCC_USB_TC'], ['case','USB_B'])],
}

MISSING = {
    'carrier': 'Preset corner keepers and one dock prototype. Remaining work includes initial rail loading, full cooler mass and stability, paired lift tooling, installed station docks, transport and general stock holders. Witness stock and cut parts have separate selectors.',
    'stock': 'Five preloaded witness boxes only. General stock, replacements, opening retainers, removing sheets and cutting remain unmodeled.',
    'cutting': 'Selected cutting machines, stock fixtures, cutting paths and finishing tools need geometry; map recesses are a thermal-path-changing hypothesis.',
    'machine_ui': 'Water-jet model and actual control interface are unselected.',
    'coating': 'Only the emitter fixture, loose cap, can and tip are represented. Masking, cleaning, witness coating fixture, cap retention and actuator forces remain unqualified. No deposition, thickness, cure or optical result is inferred.',
    'base': 'Exact framing fastener and jig interfaces remain inferred.',
    'emitter': 'Edge gripper and reversible jig have not been fitted to the 0.5 mm copper disk.',
    'film': 'Ring jig, attachment tooling and membrane load-bearing qualification are absent.',
    'shield': 'Lead clearance and fasteners are not metrology qualified.',
    'reflector': 'Site/date track, actual locking mechanism and fastener fit remain unresolved.',
    'bath_lid': 'Actual lid handling clearance needs checking against installed controller.',
    'bath_fill': 'Water height is a loaded design datum. Drain, pouring, displacement measurement and circulation are unverified.',
    'cal_block': 'Selected basket, spacer and nine blind bores. Check the actual probe length, TC seating, fixture capacity, cable routing and thermal equilibrium before use.',
    'bath_ui': 'AC150 controller is a selected variant; installed head is not historically established.',
    'daq_terminals': 'Terminal pitch is inferred; fine-wire transition and its retention/CJC effects require qualification.',
    'rtd_meter': 'DMM_MANUAL Figures 2-1 and 2-6 support the selected four-wire layout. Plug compatibility, flexible leads, strain relief, live mode selection and resistance conversion remain unqualified.',
    'probe_attachment': 'Contact markers are inferred locations, not attachment/thermal qualification; insulation recesses and lead channels are not cut into the mesh.',
    'optical_access': 'Commercial cover hinge axes, travel limits and grasp regions require dimensional verification.',
    'optical_accessory': 'Exact holders/locators and all angular accessories remain unqualified or absent.',
    'ftir_connections': 'Selected DTGS detector interface and purge arrangement need actual-model checks.',
    'optical_reference': 'Angular reference/holder and DRA reference layout require verification.',
    'optical_sample': 'PIKE direct support is modeled only for the bare aluminum coupon. Paint contact and the recessed film plane need separate checks. Cary and angular fixture fit remain unknown.',
    'angle_controls': 'Only the PWG-U1R ring and slide plate are modeled. Joint fit and clearance on the Nicolet 6700, incidence-angle hardware and the ring-to-polarization calibration are unresolved. The ERA-12G product title says 12 degrees but its specification lists 12.5 degrees.',
    'acquisition_ui': 'Per-instrument software/button interface and input tool are not implemented.',
    'ambient_mount': 'The bottom-entry fork is a reconstruction fixture. The 1/4 NPT envelope is not a threaded connection. Lead routing, radiation shielding, airflow and sensing performance remain unverified.',
    'weather_mount': 'Five-port NRC is a reconstruction choice. Sensor models, mounts, channel assignments, plugs, power and weatherproofing remain unverified. Cable entries are shown without sealing inserts.',
    'solar_mount': 'MS-56/MS-402 sensor bodies, mounts and qualified tracker joints are absent.',
    'daq_box': 'Reflective enclosure, cable exits, mounting and strain relief are absent.',
    'metal_lids': 'Aluminum lids cover the apertures, not the PE films. Diameter, thickness, rim grasp and stands are reconstruction choices. Fit on other configurations, cable clearance and thermal effects remain unverified.',
    'heater': 'Standalone heaters only. A centered 50.8 mm outline leaves a 0.4 mm unsupported rim on 50 mm copper. Full contact, rear probe clearance, exit thickness, inactive margin and film grip remain unresolved. The catalog example and availability table conflict.',
    'heater_wiring': 'Four-wire nodes/terminations and second independently controlled instrument instance require binding.',
    'smu_ui': 'Exact 2425 panel/actuation and per-channel controller interfaces are not qualified.',
    'storage': 'The cut PE tube rack covers temporary staging only. Material containers, general storage and tool racks remain unmodeled.',
}


def build():
    ops = read('operations')['operations']
    parts = {v['id']: v for v in checked_scene_parts()}
    interfaces = []
    for iid, (target, region, tool, support, constraint, recovery) in INTERFACES.items():
        variants = []
        for roots, suffixes in SELECT.get(iid, []):
            for root in roots:
                selected = [root+'__'+s for s in suffixes if root+'__'+s in parts]
                if selected:
                    variants.append(dict(root_id=root, part_ids=selected, instance_selection='Bind the current payload/instrument configuration; never choose all variants at once'))
        interfaces.append(dict(id=iid, target_role=target, contact_region=region, tool_role=tool,
            support_transition=support, preserve=constraint, recovery=recovery, asset_variants=variants,
            geometry_status='partial_named_geometry' if variants else 'unmodeled', remaining=MISSING[iid],
            execution_qualified=False))
    byid={i['id']:i for i in interfaces}
    for variant in byid['stock']['asset_variants']:
        variant['instance_selection']='For allocated witness stock use only the assigned box and the current end of STOCK_DOCK.'
    byid['stock'].update(boxes={w:witness_stock(w) for w in WITNESS_LOTS},
        lot_keys=STOCK_LOT_KEYS,lot_table='allocation_card.lots',
        scope='Separate mother sheets for five witnesses. The assigned color identifies a future finish. Each film pair has two framed sheets. No coating or cutting is credited.',
        transfer='Take both ears after checking the retainers. Transfer from the source rails to both destination rails before unloading the handling tool.')
    for variant in byid['carrier']['asset_variants']:
        variant['instance_selection']='Use the tray together with the current station dock for cooler_tray only. Allocate a separate retained tray for each concurrent cooler.'
    byid['carrier'].update(rail_pairs=COOLER_RAILS, full_load_qualified=False,
        unresolved_roles=['stock_holder without stock_box'],
        basis='Reconstructed fixture. The 0.536112 kg aluminum rail pair represents only the two base sections.',
        frame='Tray bottom center in metres, +x right, +y rearward, +z up.',
        handle_undersides_m=[[0,-.175,.017],[0,.175,.017]],
        latch_release='With both handles supported, push left toward -x and right toward +x until both hooks clear. Keep rail keepers installed.',
        handoff='Confirm identity, three occupied seats and both dock hooks engaged before unloading the lift tool. Leave the dock at its station.')
    byid['optical_sample'].update(
        holders={'HOLDER_'+w:witness_parts(w) for w in WITNESS_LOTS},
        rack_rails=['OPTICAL_WITNESS_RACK__rail_'+s for s in ('front','back')],
        sphere_ports=SPHERE_PORTS,angular_port=None,instrument_fit_verified=False,
        selection='Use the holder matching the cut specimen. For copper before coating use only the blank in witness_blanks.xml. Use witness_holders.xml for finished specimens. Never spray in the holder.',
        handling='Support the ears before lifting from both rack rails. Open both slides with the specimen supported. Handle only the outer bare metal margin or rigid film frame. Verify lip retention and park at the matching label.',
        port_rule='Only OPT_HEMISPHERICAL uses sphere ports. The 20 mm holder opening does not establish instrument fit.',
        pike_direct=dict(source='PIKE_DTGS_MANUAL pp. 1, 4–5',port=PIKE_PORT,coupon='HOLDER_W_aluminum__blank',
            holder='HOLDER_W_aluminum',holder_staging_m=[-.0325,-.233,.074],measurement_face='-Z',
            configuration='WS_FTIR / OPT_HEMISPHERICAL',component='geometry/integratir_aluminum.xml',
            handling='At the selected local staging spot remove the coupon from its tray. Keep the measured face down and the tray off the 18 mm opening. Confirm flat, centered gravity support with the tool unloaded. Lift the coupon by the outer edge and restore it to its own tray.',
            limitations='Only the opening and horizontal placement follow the manual. The pose, metal thickness and rim profile are reconstruction choices. No window, weight, factory latch or optical performance assumed.'))
    byid['optical_reference']['pike']=dict(standard=PIKE_GOLD,protective_cap=PIKE_CAP,selector=PIKE+'selector',
        substitution='Uncap and place the gold standard at SAMPLE. After background, cap and store the removed standard and substitute the specimen at SAMPLE.',
        Taylor='Keep the specimen mounted, take background at REFERENCE and switch to SAMPLE for the scan.')
    byid['cal_block']['immersion_probe']=dict(
        equipment_id='REF_RTD', model='P-M-A-1/4-3-1/2-PS-12', element='4-wire Pt100 Class A',
        diameter_m=.00635, selected_sheath_m=.0762, historical_sheath_m=None,
        length_basis='3 in by ordering code. Legacy exact SKU description gives 6 in (150 mm).',
        mounting_thread='1/2 NPT', thread_engaged=False, cable='PS shielded PVC', cable_length_m=3.6576,
        source_ids=['OMEGA_PL','OMEGA_PL_ORDER','OMEGA_PM_ORDER'])
    byid['ambient_mount']['air_probe']=dict(
        equipment_id='AMB_RTD', sensing_height_m=1.524, height_basis='SI Note 4 p. 15, approximately five feet',
        diameter_m=.00635, probe_length_m=.1524, source_ids=['OMEGA_PL','OMEGA_PL_ORDER'],
        support='AMBIENT_FIXTURE__support_fork', grip='AMBIENT_RTD__tail_grip',
        mounting_basis='inferred_selection', thread_engaged=False, readout=None, cadence_s=None)
    byid['coating']['paint']=dict(
        source_ids=['SI','COLORMASTER_CATALOG'], paper_finish='Krylon ColorMaster flat white or flat black',
        selected_skus=PAINT_CANDIDATES, sku_basis='inferred_selection', layers_per_top_face=3,
        lot_roles={'white_paint_lot':'allocation_card.lots.white_paint','black_paint_lot':'allocation_card.lots.black_paint'},
        cap_state='loosened and gravity seated', actuator='EZ Touch conical tip, estimated travel',
        press_proves_deposition=False, witness_support_modeled=False,
        binding='Match the can to the assigned finish. The corresponding backing and edge stops serve only the 50 mm copper emitter. A separate optical witness retains its own blank and needs its own fixture.',
        evidence='Each layer requires its own face, lot, application and readiness record. Assess final coverage and cure separately.')
    byid['heater']['attachment']=dict(
        pairs={color:dict(root='KHR_2_2_P_'+color.upper(),emitter='COOLER_'+color.upper()+'__emitter_copper')
               for color in ('white','black')},
        source_ids=['HEATER_CATALOG','HEATER_MANUAL'], basis='two-inch catalog outline and maximum film thickness',
        diameter_m=.0508, max_film_thickness_m=.000254, lead_length_m=.3048, lead_direction='radial',
        copper_diameter_m=.05, radial_overhang_m=.0004, fit=False, requires_full_contact=True,
        cutting_allowed=False, rating_resolved=False, inactive_margin_m=None, exit_thickness_m=None,
        blocked_at='HEATER_ATTACH.07')
    byid['weather_mount']['logger']=dict(
        equipment_id='WEATHER', paper_model='HOBO U30', source_id='U30_NRC_MANUAL',
        root=WEATHER_ROOT, basis='inferred_selection', smart_sensor_jacks=5,
        entry=WEATHER_ROOT+'__primary_entry', port_order='left to right in the reconstruction only',
        sensor_to_port_map=None, cadence_s=300, cadence_basis='SI Note 7 p. 20',
        use='Retain the installed station across sample exchanges. Inspect without rewiring if already connected.')
    byid['metal_lids']['device_roots']={'white':'COOLER_WHITE','black':'COOLER_BLACK'}
    byid['angle_controls']['polarizer'] = dict(
        step_id='ANGLE_MOUNT.07', basis='inferred_selection', source_id='PWG_U1R_SHEET',
        range_cm_1=[285,5000], clear_aperture_mm=22, mechanical_range_deg=[0,360],
        incidence_plane_calibration=None, installed_clearance_verified=False)
    byid['rtd_meter']['four_wire'] = dict(
        basis='inferred_selection', source_id='DMM_MANUAL', locator='Figures 2-1 and 2-6',
        reference='calibration_card.reference_id', mode='front_four_wire_resistance',
        ends=[['input_hi','sense_hi'],['input_lo','sense_lo']])
    staging=dict(slots={color:pe_slot(color) for color in ('white','black')},
        source='SI Note 2 p. 13 gives 76 mm bore, 102 mm outside diameter and aluminized Mylar on the curved PE surface.',
        basis='The fixed two-place rack, 57 mm PE height and wrap thickness are reconstruction choices.',
        transfer='At WS_ASSEMBLY select the matching vacant locator, guide it inside the bore and verify lower rim support on the base before release. Lift clear before lateral travel.',
        recovery='Keep the tube supported if the label, clearance, wrap or seating is uncertain. Reconcile at RESET from the handover records.',
        execution_qualified=False)
    write('interaction_contracts', dict(pe_staging=staging, schema_version='sciencegym.cooling.manipulation.v1',
        visibility='trusted_author_evaluator', selection_semantics='Role templates must bind actual instance IDs. Reference actions are not observed outcomes.',
        interfaces=interfaces, parameter_card='manipulation_card', step_contract='operations.schema.json#/$defs/interaction'))
    bindings=[]
    for o in ops:
        ids=o['manipulation_interface_ids']
        selected=sorted({p for i in ids for v in byid[i]['asset_variants'] for p in v['part_ids']})
        if o['id']=='STOCK':
            selected=[]
        if 'optical_reference' in ids:
            selected=sorted(set(selected)-{p for v in byid['optical_reference']['asset_variants'] for p in v['part_ids']})
        if 'optical_sample' in ids:
            selected=sorted(set(selected)-set(SPHERE_PORTS.values()))
        if o['id'] in ('MOVE','UNMOUNT'):
            selected=sorted(set(selected)-tray_part_ids())
        bindings.append(dict(operation_id=o['id'], interface_ids=ids, part_selection=selected,
            binding_status='partial_review_links' if ids else 'nonmanual_context',
            unmodeled_interface_ids=[i for i in ids if not byid[i]['asset_variants']],
            robot_controller_implemented=False, collision_and_reachability_validated=False))
        if o['id']=='STOCK':
            bindings[-1].update(binding_status='unimplemented',unmodeled_interface_ids=['stock'])
        if 'optical_reference' in ids:
            bindings[-1]['reference_by_station_when']='OPT_HEMISPHERICAL' if o['id']!='ANGLE_REFERENCE' else None
        if o['id'] in STOCK_STEPS:
            bindings[-1]['witness_stock']=dict(
                selector='stock_boxes' if o['id']=='WITNESS_PREP' else 'stock_box',
                steps=[o['id']+'.'+step for step in STOCK_STEPS[o['id']]])
        if o['id'] in WITNESS_STEPS:
            bindings[-1]['witness']=dict(selector='witness_holder',
                steps=[o['id']+'.'+step for step in WITNESS_STEPS[o['id']]],
                port_by_station_when='OPT_HEMISPHERICAL' if o['id'] in ('OPT_MOUNT','OPT_UNLOAD') else None)
        if 'carrier' in ids:
            bindings[-1]['cooler_tray']=dict(
                steps=[s['id'] for s in o['reference_steps'] if s.get('interaction',{}).get('interface_id')=='carrier'])
            if o['id'] in ('MOVE','UNMOUNT'):
                bindings[-1]['cooler_tray'].update(
                    selector='transfer_support' if o['id']=='MOVE' else 'support_roles[payload_id]',
                    required_role='cooler_tray',part_selection=sorted(tray_part_ids()))
        if o['id'] in PE_STEPS:
            bindings[-1]['pe_staging']={o['id']+'.'+step:action for step,action in PE_STEPS[o['id']]}
            if o['id']!='RESET':
                bindings[-1]['part_selection']=sorted(set(selected).union(*(v.values() for v in staging['slots'].values())))
        if o['id']=='UNMOUNT':
            bindings[-1]['conditional_interface']=dict(step_id='UNMOUNT.02',interface_id='ambient_mount',
                when='ambient.action == remove',part_selection=sorted(
                    p for v in byid['ambient_mount']['asset_variants'] for p in v['part_ids']))
    write('asset_bindings', dict(schema_version='sciencegym.directional_cooling.v3', asset_package='../../assets/cooling_scene_assets_v2',
        interfaces='interaction_contracts.json', selector_rule='Only exact part IDs and explicitly enumerated variant roots; exploded display root is excluded',bindings=bindings))

    pinout=dict(source_id='USB_TC_MANUAL', source_locator='Rev10A Figure2 p8 and Table14 p17',
        wire_gauge_AWG_range=[16,30], probe_wire_AWG=36, probe_source_id='TC_DATASHEET',
        direct_probe_clamp_qualified=False, selected_reconstruction='Qualified K-compatible fine-wire transition to supported terminal-size extension; calibrate the complete path',
        terminals=[dict(pin=n,signal=s,part_id='MCC_USB_TC__pin_%02d'%n,wire_entry_part_id='MCC_USB_TC__pin_%02d_wire_entry'%n,screw_part_id='MCC_USB_TC__pin_%02d_screw'%n) for n,s in PIN_SIGNALS.items()],
        channels=[dict(channel=i,positive_pin=plus,negative_pin=minus) for i,(plus,minus) in enumerate(TC_CHANNEL_PINS)],
        geometry_basis='Figure/table pin topology; spacing and port shape are inferred, not manufacturer CAD',
        source_discrepancy='p8 prose says four rows with 26 connections each; Figure2 and Table14 enumerate 52 pins. Geometry follows the numbered diagram/table, with a CJC gap after pin10/36.')
    write('daq_terminal_contract',pinout)
    sensors=[]
    for probe,target,point,region,basis in SENSOR_LAYOUT:
        sensors.append(dict(probe_role=probe,target_part_id='COOLER_THERMAL_MAP__'+target,
            contact_part_id='COOLER_THERMAL_MAP__probe_contact_'+probe,region=region,
            position_from_insulation_bottom_m=list(point),position_in_asset_root_m=[point[0],point[1],point[2]+.0705],
            position_basis=basis,source_locator='SI Figure5 p6 / Note5 pp16-17',
            insertion_or_attachment_qualified=False))
    write('sensor_installation',dict(schema_version='sciencegym.cooling.sensor_installation.v1',
        source_geometry='Two-dimensional source cross section; azimuth, exact coordinates and attachment procedure are inferred',
        geometry_frame='COOLER_THERMAL_MAP; local X follows source cross section and Z points up; insulation bottom z=0.0705 m',
        sensor_count=7,sensors=sensors,
        warning='Contact markers do not qualify access, recess geometry, adhesive or lead heat conduction; the cutaway render removes front halves for inspection only.'))

    coverage=read('coverage_matrix')['items']
    branches=read('branches')['branches']
    from planner import compile_reference, fixture
    plan=compile_reference(fixture())
    routes=[]
    for b in branches:
        # Include stateful campaign transitions omitted from legacy membership.
        ids=list(dict.fromkeys(e['operation_id'] for e in plan['occurrences'] if e['branch_id']==b['id'])) or b['operation_ids']
        used=[o for o in ops if o['id'] in ids]
        routes.append(dict(branch_id=b['id'],source_obligation_ids=[v['id'] for v in coverage if b['id'] in v['branch_ids']],
            declared_operation_ids=b['operation_ids'], reference_campaign_operation_ids=ids,
            manipulation_step_ids=[s['id'] for o in used for s in o['reference_steps'] if 'interaction' in s],
            context_step_ids=[s['id'] for o in used for s in o['reference_steps'] if 'interaction' not in s],
            interface_ids=sorted({i for o in used for i in o['manipulation_interface_ids']})))
    write('manipulation_coverage',dict(schema_version='sciencegym.cooling.manipulation.v1',
        unit='step definitions, not attempts or independent experiments',
        branches=routes,operations=[dict(operation_id=o['id'],source_evidence_ids=o['evidence_ids'],
            manipulation_step_ids=[s['id'] for s in o['reference_steps'] if 'interaction' in s],
            scientific_context_step_ids=[s['id'] for s in o['reference_steps'] if 'interaction' not in s]) for o in ops]))

    # Readable complete action dossier; source locators and gaps remain next to
    # the task, rather than hidden behind aggregate step-count claims.
    prov=read('provenance')['evidence']
    lines=['# Cooling paper: manipulation review dossier','',
        'The full experimental sequence is retained. Manipulation steps describe physical work; perception, planning, waiting and analysis provide its conditions and checks. This is a reference design with zero execution observations.','',
        'Generated by `build_manipulation_contract.py` from authored JSON. Read [source inventory](source_inventory.json), [geometry gaps](interaction_contracts.json), [terminal map](daq_terminal_contract.json) and [sensor installation](sensor_installation.json).','',
        '## Experimental routes','']
    for r in routes:
        lines += ['- **'+r['branch_id']+'**: '+' → '.join('['+i+'](#'+i.lower().replace('_','-')+')' for i in r['reference_campaign_operation_ids'])]
    for o in ops:
        lines += ['', '## '+o['id'].replace('_',' '), '', '**'+o['title']+'**', '',
            'Station: `'+o['location_id']+'`. Prerequisites: '+(', '.join(o['depends_on']) or 'work-order inputs')+'.','',
            'Evidence: '+('; '.join(e+': '+prov[e]['locator'] for e in o['evidence_ids']) or 'Authored enabling work; no direct paper procedure is claimed')+'.','']
        for s in o['reference_steps']:
            lines += ['- **'+s['id']+' · '+s['capability']+'** — '+s['action'],
                '  Basis: `'+s['basis']+'`'+(' · `'+s['inference_id']+'`' if s.get('inference_id') else '')+'.',
                '  Completion observation: '+s['completion_observation']]
            if 'condition' in s:lines += ['  Applies when: '+s['condition']+'. Otherwise record an evidenced nonapplicable disposition.']
            if 'interaction' in s:
                d=s['interaction']
                lines += ['  Contact: '+d['contact_region']+'. Tool: '+d['tool_role']+'.',
                    '  Support: '+d['support_transition']+'.', '  Preserve: '+d['preserve']+'.',
                    '  Recovery: '+d['recovery']+'.']
        if o['manipulation_interface_ids']:
            lines += ['', '**Unresolved interaction geometry:**','']
            lines += ['- `'+i+'`: '+MISSING[i] for i in o['manipulation_interface_ids']]
        for loop in o.get('iteration_contracts',[]):
            lines += ['', 'Iteration `'+loop['id']+'`: '+loop['items']+'. Body: '+', '.join(loop['body_step_ids'])+'. '+loop['rule']+'.']
    (HERE/'MANIPULATION_REVIEW.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    update_revision_metadata()
    return dict(interfaces=len(interfaces),manual_steps=sum('interaction' in s for o in ops for s in o['reference_steps']),
        interfaces_with_partial_geometry=sum(bool(i['asset_variants']) for i in interfaces),
        interfaces_without_geometry=sum(not i['asset_variants'] for i in interfaces))


def update_revision_metadata():
    inputs=read('episode_input_contract')
    inputs['implemented_loader']=True
    inputs['loader']='episode_inputs.load'
    inputs['selected_simulation_profile']='selected_reconstruction.json'
    inputs['loader_scope']='Explicit inferred simulation choices with per-field provenance; no hardware qualification or physical-success receipts'
    inputs['cards']=[c for c in inputs['cards'] if c['id']!='manipulation_card']
    inputs['cards'].append(dict(id='manipulation_card',defaults=None,required_fields=[
        'object_instance_map','interface_to_instance_map','tool_and_fixture_ids',
        'contact_regions_and_approach_frames','support_and_retention_checks',
        'force_torque_clearance_limits','conditional_step_dispositions','bounded_recovery_policy']))
    for card in inputs['cards']:
        if card['id']=='calibration_card':
            card['required_fields']=list(dict.fromkeys(card['required_fields']+[
                'copper_block_hole_drawing','bath_fluid_and_fill_range','probe_to_channel_map',
                'probe_to_hole_map','fine_wire_transition_and_qualification','complete_connection_path_id']))
    inputs['source_temporal_constants']['scope_notes']['stagnation_lid_initial_s']='Figure 3 tracked stagnation, inherited by fixed-band stagnation in SI Note 6. Timing for power and single-white mapping is inferred.'
    write('episode_input_contract',inputs)
    resources=read('resources')
    resources['manipulation_interfaces']='interaction_contracts.json'
    resources['additional_reconstructed_materials']=[
        dict(id='baseline_lids',purpose='Cover each allocated aperture independently and return each lid to its own stand',
             source_basis='E_STAG and E_FIXED. The 80 mm diameter, 4 mm thickness and stands are inferred.'),
        dict(id='calibration_block_stock',purpose='Fabricate probe holes explicitly through CAL_BLOCK_PREP',source_basis='E_CAL; dimensions and tooling inferred'),
        dict(id='fine_wire_transition',purpose='Join 36 AWG K probes to qualified DAQ-compatible conductors with strain relief',source_basis='E_TC_WIRE and E_DAQ_MANUAL; selected hardware remains a reconstruction input'),
        dict(id='bath_water_and_fill_vessel',purpose='Fill stationary bath with block displacement accounted for',source_basis='E_CAL and E_BATH_FILL'),
        dict(id='reversible_emitter_jig',purpose='Retain thin emitter during underside probe/heater work',source_basis='Reconstructed manipulation fixture; dimensions/load qualification required'),
    ]
    write('resources',resources)
    package=read('package')
    package['supporting_artifacts']['authored_cavity_checks']='../../assets/cooling_scene_assets_v2/geometry/interaction_checks.json'
    package['reconstruction_revision']='2026-10-17.manipulation.1'
    package['scope']['core_deliverable']='Full paper-derived experimental task chain with explicit manipulation and scientific conditions'
    package['scope']['context_steps']='Perception, planning, instrument processes, waits and data handling retain causal conditions; they are not credited as physical hand actions'
    package['scope']['scientific_result_agreement_required_for_manipulation_design']=False
    package['conversion_review']['status']='changes_required'
    write('package',package)
    review=read('review')
    review.update(date='2026-10-17',reconstruction_revision=package['reconstruction_revision'],
        base_commit='f7137685961e3828ad32bf7d399cefa8824b1d62',
        supersedes='review_history/2026-10-15/review.json',
        scope='Manipulation reconstruction and static interface consistency; no robot execution or scientific-result replication claim')
    messages={
        'PTR-01':('pass','Inspected source corpus and declared physical scope are traceable. Reused source reviews are pinned by byte hashes. Unavailable historical raw data limits result replication, not the task-chain scope.'),
        'PTR-02':('changes_required','Calibration block production, underside access and conditional accessory handling are explicit. Concrete fixture/tool selection and fine-grained component resource allocation remain incomplete.'),
        'PTR-03':('pass','Fixture walkthrough retains all 11 branches, explicit loops and configuration-bound angular references; invented fixture repeats remain distinct from historical repetitions.'),
        'PTR-04':('changes_required','Every manipulation step has a contact/tool/support/observation/recovery contract. Remaining interface-specific fixture and geometry decisions are enumerated; design does not require pre-existing joint trajectories.'),
        'PTR-05':('changes_required','Symbolic replay rejects omitted steps, stale references and invalid assembly revisions. Support, retention and contact predicates still need scene/instance qualification.'),
        'PTR-06':('pass','18 artifact roles plus explicit supporting manipulation artifacts resolve; exact step/interface/part links have schema and semantic checks.'),
        'PTR-07':('changes_required','Actor projection excludes reference manipulation artifacts. Observation evaluation and bounded alternative/recovery execution remain unimplemented.'),
        'PTR-08':('changes_required','Rebuilt source-topology terminals, LDPE thickness and seven inferred map contacts are reviewable. Missing fixture/equipment geometry and frozen explorer integration remain open.'),
    }
    for g in review['gates']:
        g['status'],g['remaining']=messages[g['id']]
        if g['id'] in ('PTR-02','PTR-04','PTR-06','PTR-08'):
            g['evidence']=list(dict.fromkeys(g['evidence']+['interaction_contracts.json','manipulation_coverage.json','MANIPULATION_REVIEW.md']))
    review['accepted_as_manipulation_template']=False
    inputs_to_pin=['operations.json','operations.schema.json','interaction_contracts.json','asset_bindings.json','daq_terminal_contract.json','sensor_installation.json','manipulation_coverage.json','source_inventory.json','episode_input_contract.json','package.json','../../assets/cooling_scene_assets_v2/parts.json']
    review['reviewed_inputs_sha256']={name:review_digest(name) for name in inputs_to_pin}
    write('review',review)


if __name__=='__main__':
    print(json.dumps(build(),indent=2))
