"""Validate manipulation design links and supplied terminal configuration.

This checks authored contracts, not sensor observations or robot success.
"""
import planner
import hashlib
import json
import math
import os
from pathlib import Path


HERE = Path(__file__).resolve().parent
ASSET_PACKAGE = Path('../../assets/cooling_scene_assets_v2')
RTD_PORTS = ('input_hi','sense_hi','input_lo','sense_lo')
RTD_PARTS = ['inputs_front','ohm4'] + [
    port+suffix for port in RTD_PORTS for suffix in ('','_plug','_grip')]
POLARIZER_PARTS = ('slide_plate','rotation_ring','scale','index')
LID_PARTS = ('baseline_lid','aperture_plate','lid_stand')
COATING_CANS = ('body','cap','cap_top','nozzle','outlet')
COATING_PARTS = [
    (['COLORMASTER_WHITE','COLORMASTER_BLACK'], COATING_CANS),
    (['COATING_FIXTURE'], ('base','support_white','support_black','label_white','label_black',
                           *(f'stop_{color}_{i}' for color in ('white','black') for i in range(3)))),
    (['COOLER_WHITE','COOLER_BLACK'], ['emitter_copper'])]


def coating_part_ids():
    return {root+'__'+p for roots,names in COATING_PARTS for root in roots for p in names}


STOCK_PARTS={'STOCK_DOCK':('source_front','source_back','destination_front','destination_back')}
for wid in planner.WITNESS_LOTS:
    names=('ear_left','ear_right','label','lot','support_front','support_back','retainer_front','retainer_back')
    if wid in ('W_nanoporous_PE','W_LDPE'):
        names+=('sheet_lower','sheet_upper','separator_front','separator_back',
                *(f'frame_{layer}{top}_{edge}' for layer in ('lower','upper')
                  for top in ('','_top') for edge in ('front','back','left','right')))
    else:
        names+=('sheet',)
    STOCK_PARTS['STOCK_'+wid]=names


SPHERE_PORTS={'WS_UVVIS':'AGILENT_CARY_5000__DRA2500_sample_port',
              'WS_FTIR':'THERMO_NICOLET_6700__IntegratIR_18mm_sample_port'}


def witness_parts(wid):
    root='HOLDER_'+wid+'__'
    parts=['seat','ear_left','ear_right','latch_front','latch_back','lip_front','lip_back']
    if wid in planner.ANGULAR_WITNESSES:
        sample=['blank','coat_1','coat_2','coat_3']
    elif wid=='W_aluminum':
        sample=['blank']
    else:
        sample=['rim_lower','layer_lower','spacer','layer_upper','rim_upper']
    return dict(retainer=[root+p for p in parts],specimen=[root+p for p in sample],
                slot='OPTICAL_WITNESS_RACK__slot_'+wid)


CARRIER_PARTS = {
    'RETAINED_CARRIER': ('deck','handle_front','handle_back',
                         *(f'{p}_{side}_{end}' for p in ('corner','end','keeper')
                           for side in ('left','right') for end in ('front','back'))),
    'CARRIER_DOCK': ('base','seat_left','seat_right','seat_rear','latch_left','latch_right','hook_left','hook_right'),
}
COOLER_RAILS = {color:[f'COOLER_{color.upper()}__rail_{x}_core' for x in (-.1625,.1625)]
                for color in ('white','black')}


def tray_part_ids():
    return {root+'__'+part for root,names in CARRIER_PARTS.items() for part in names}


BATH_ROOT = 'THERMO_A25_AC150_HYPOTHESIS'
BATH_PARTS = ('calibration_copper_block','basket_support_left','basket_support_right',
              'basket_stop_front','basket_stop_back','basket_stop_left','basket_stop_right')
PROBE_PARTS = ('immersion_RTD','immersion_spacer','immersion_NPT','immersion_hex','immersion_tail')
TABLE_TOPS = ('bench_meter','bench_daq')
HEATER_ROOTS = ('KHR_2_2_P_WHITE','KHR_2_2_P_BLACK')
HEATER_PARTS = ('foil','lead_exit','lead_a','lead_b','support')
WEATHER_ROOT = 'HOBO_U30_NRC'
WEATHER_PORTS = tuple(f'rj12_{i}' for i in range(1,6))
WEATHER_PARTS = ('back','door','primary_entry','secondary_entry',*WEATHER_PORTS,
                 *(piece+'_'+side for side in ('upper','lower')
                   for piece in ('latch','catch','tab','keeper','eye','moving_eye')))
AIR_PARTS = {
    'AMBIENT_RTD': ('sheath','vented_tip','tip_end','thread_envelope','hex_shoulder','tail_grip'),
    'AMBIENT_SHIELD': ('mast','shield_clamp','lower_plate','roof',
                       *(f'rod_{i}' for i in range(3)),*(f'louver_{i}' for i in range(6))),
    'AMBIENT_FIXTURE': ('support_fork','guide','guide_post_-1','guide_post_1'),
}


def air_part_ids():
    return {root+'__'+part for root,names in AIR_PARTS.items() for part in names}


def asset_directory():
    """Resolve the whole scene together. Never mix external and bundled files."""
    root = os.environ.get('SCIENCEGYM_ASSET_BUILD_ROOT',
                          str(HERE.parents[2] / 'ScienceGym_hub' / 'asset_builds'))
    if not root.strip():
        raise ValueError('SCIENCEGYM_ASSET_BUILD_ROOT must name the parent of cooling_scene_assets_v2')
    scene = Path(root).expanduser().resolve() / ASSET_PACKAGE.name
    if scene == (HERE / ASSET_PACKAGE).resolve():
        raise ValueError('Choose an external SCIENCEGYM_ASSET_BUILD_ROOT for generated artifacts')
    return scene


def artifact_path(name):
    path = Path(name)
    if path.is_relative_to(ASSET_PACKAGE):
        return asset_directory() / path.relative_to(ASSET_PACKAGE)
    return HERE / path


def review_digest(name):
    # Text pins use the repository LF representation on all checkout platforms.
    data = artifact_path(name).read_bytes()
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def checked_scene_parts():
    """Check shipped identities before rebuilding selectors that omit absent parts."""
    scene = asset_directory()
    parts = json.loads((scene / 'parts.json').read_bytes())['parts']
    ids = {p['id'] for p in parts}
    check(len(ids) == len(parts), 'duplicate part in ' + str(scene))
    interfaces = json.loads((HERE / 'interaction_contracts.json').read_bytes())['interfaces']
    required = {p for i in interfaces for v in i['asset_variants'] for p in v['part_ids']}
    required.update('KEITHLEY_2000__'+part for part in RTD_PARTS)
    required.update('HARRICK_PWG_U1R__'+part for part in POLARIZER_PARTS)
    required.update(root+'__'+part for root in ('COOLER_WHITE','COOLER_BLACK') for part in LID_PARTS)
    required.update(root+'__'+part for root in HEATER_ROOTS for part in HEATER_PARTS)
    required.update(BATH_ROOT+'__'+s for s in BATH_PARTS+PROBE_PARTS)
    required.update('CALIBRATION_TABLES__'+s for s in TABLE_TOPS)
    for wid in planner.WITNESS_LOTS:
        holder=witness_parts(wid)
        required.update(holder['retainer']+holder['specimen']+[holder['slot']])
    required.update('OPTICAL_WITNESS_RACK__rail_'+s for s in ('front','back'))
    required.update(root+'__'+s for root,names in STOCK_PARTS.items() for s in names)
    required.update(tray_part_ids())
    required.update(p for pair in COOLER_RAILS.values() for p in pair)
    required.update(air_part_ids())
    required.update(coating_part_ids())
    for color in ('white','black'):
        required.update(planner.pe_slot(color).values())
    required.update(WEATHER_ROOT+'__'+name for name in WEATHER_PARTS)
    required.update('MCC_USB_TC__pin_%02d%s' % (pin, suffix)
                    for pin in range(1, 53) for suffix in ('', '_wire_entry', '_screw'))
    missing = required - ids
    check(not missing, f'{scene}: {len(missing)} missing geometry IDs {sorted(missing)[:3]}')
    for name in ('interaction_checks.json', 'cooling_pilot.blend', 'cooling_pilot.glb'):
        path = scene / 'geometry' / name
        check(path.is_file(), 'missing scene artifact ' + str(path))
    return parts


def check(condition, message):
    if not condition:
        raise ValueError(message)


def validate_terminal_connection(connection, terminal_contract):
    """Reject polarity/compatibility shortcuts in a proposed connection card."""
    channels={v['channel']:v for v in terminal_contract['channels']}
    channel=connection.get('channel')
    check(type(channel) is int and channel in channels, 'unknown thermocouple channel')
    c=channels[channel]
    check((connection.get('positive_pin'),connection.get('negative_pin'))==(c['positive_pin'],c['negative_pin']), 'thermocouple polarity or pin assignment mismatch')
    gauge=connection.get('terminal_wire_AWG')
    lo,hi=terminal_contract['wire_gauge_AWG_range']
    check(type(gauge) is int and lo<=gauge<=hi, 'wire outside declared terminal gauge range')
    if connection.get('probe_wire_AWG')!=gauge:
        check(bool(connection.get('transition_id')) and bool(connection.get('transition_qualification_id')), 'fine-wire transition not qualified')
    check(bool(connection.get('calibrated_connection_path_id')), 'complete connection path has no calibration binding')
    return True


def validate_contract(ops, interface_doc, binding_doc, terminal_doc, sensor_doc, parts, coverage):
    interfaces=interface_doc['interfaces'];byid={v['id']:v for v in interfaces}
    check(len(byid)==len(interfaces), 'duplicate interaction interface')
    partbyid={v['id']:v for v in parts}
    bindings=binding_doc['bindings'];byop={v['operation_id']:v for v in bindings}
    check(len(byop)==len(bindings) and set(byop)=={o['id'] for o in ops}, 'incomplete or duplicate operation bindings')
    for i in interfaces:
        check(i['remaining'] and not i['execution_qualified'], 'unearned interaction qualification')
        for variant in i['asset_variants']:
            check(variant['root_id']!='COOLER_EXPLODED','display-only exploded root used for manipulation')
            for pid in variant['part_ids']:
                check(pid in partbyid, 'missing exact part '+pid)
                check(partbyid[pid]['root']==variant['root_id'], 'cross-root part binding')
    stock=byid['stock']
    check(stock['boxes']=={w:planner.witness_stock(w) for w in planner.WITNESS_LOTS}
          and stock['lot_keys']==planner.STOCK_LOT_KEYS
          and {p for v in stock['asset_variants'] for p in v['part_ids']}==
              {root+'__'+s for root,names in STOCK_PARTS.items() for s in names},
          'incomplete witness stock support or sheet lineage')
    optics=byid['optical_sample']
    check(optics['holders']=={'HOLDER_'+w:witness_parts(w) for w in planner.WITNESS_LOTS}
          and optics['sphere_ports']==SPHERE_PORTS and optics['instrument_fit_verified'] is False
          and optics['angular_port'] is None, 'witness holder identity or port scope changed')
    ref=byid['optical_reference']['pike']
    check(ref['standard']==planner.PIKE_GOLD and ref['protective_cap']==planner.PIKE_CAP
          and ref['selector']==planner.PIKE+'selector' and all(ref[k] in partbyid for k in ('standard','protective_cap','selector')),
          'PIKE standard, protective cap or selector is missing')
    tray=byid['carrier']
    check({p for v in tray['asset_variants'] for p in v['part_ids']}==tray_part_ids()
          and tray['rail_pairs']==COOLER_RAILS and tray['full_load_qualified'] is False,
          'cooler tray requires its matching rail, keeper, support and latch geometry')
    probe=byid['cal_block']['immersion_probe']
    check(probe['equipment_id']=='REF_RTD' and probe['diameter_m']==.00635
          and probe['selected_sheath_m']==.0762 and probe['historical_sheath_m'] is None
          and probe['mounting_thread']=='1/2 NPT' and not probe['thread_engaged']
          and probe['cable']=='PS shielded PVC' and probe['cable_length_m']==3.6576,
          'P-M sheath, thread and cable have separate ordering codes')
    check({p for v in byid['cal_block']['asset_variants'] for p in v['part_ids']}
          =={BATH_ROOT+'__'+s for s in BATH_PARTS+PROBE_PARTS},'incomplete calibration assembly')
    staging=interface_doc['pe_staging']
    check(staging['slots']=={c:planner.pe_slot(c) for c in ('white','black')}
          and all(pid in partbyid for slot in staging['slots'].values() for pid in slot.values()),
          'missing labeled PE support or wrong tube')
    coat=byid['coating']
    check({p for v in coat['asset_variants'] for p in v['part_ids']}==coating_part_ids(),
          'incomplete spray can or emitter backing')
    spray=coat['paint']
    check(spray['sku_basis']=='inferred_selection' and spray['selected_skus']==planner.PAINT_CANDIDATES
          and not spray['press_proves_deposition'] and not spray['witness_support_modeled']
          and spray['layers_per_top_face']==3, 'unjustified coating or specimen claim')
    heater=byid['heater']
    check({p for v in heater['asset_variants'] for p in v['part_ids']}==
          {root+'__'+part for root in HEATER_ROOTS for part in HEATER_PARTS},
          'missing standalone heater or lead/support binding')
    mount=heater['attachment']
    check(mount['fit'] is False and mount['requires_full_contact'] and not mount['cutting_allowed']
          and mount['rating_resolved'] is False, 'unsupported heater mounting or rating claim')
    for color in ('white','black'):
        check(mount['pairs'][color]==dict(root='KHR_2_2_P_'+color.upper(),
              emitter='COOLER_'+color.upper()+'__emitter_copper'), 'wrong heater or copper emitter')
    weather=byid['weather_mount']
    check({p for v in weather['asset_variants'] for p in v['part_ids']}==
          {WEATHER_ROOT+'__'+name for name in WEATHER_PARTS} and
          'weather_mount' in byop['ENV_SETUP']['interface_ids'], 'missing U30 door, latches or Smart Sensor interfaces')
    logger=weather['logger']
    check(logger['root']==WEATHER_ROOT and logger['entry']==WEATHER_ROOT+'__primary_entry'
          and logger['sensor_to_port_map'] is None, 'unverified U30 wiring assignment')
    air=byid['ambient_mount']
    check({p for v in air['asset_variants'] for p in v['part_ids']}==air_part_ids()
          and 'ambient_mount' in byop['ENV_SETUP']['interface_ids'], 'missing ambient installation hardware')
    removal=byop['UNMOUNT']['conditional_interface']
    check(removal['step_id']=='UNMOUNT.02' and removal['interface_id']=='ambient_mount'
          and removal['when']=='ambient.action == remove' and set(removal['part_selection'])==air_part_ids()
          and 'ambient_mount' not in byop['UNMOUNT']['interface_ids'],
          'ambient retrieval must be independent of ordinary sample removal')
    lids=byid['metal_lids']
    check(lids['device_roots']=={'white':'COOLER_WHITE','black':'COOLER_BLACK'},'mismatched baseline device')
    for root in lids['device_roots'].values():
        check(any(v['root_id']==root and set(v['part_ids'])=={root+'__'+part for part in LID_PARTS}
                  for v in lids['asset_variants']), 'missing lid, aperture or storage support')
    controls=byid['angle_controls']
    ring=controls['polarizer']
    step=next(s for op in ops if op['id']=='ANGLE_MOUNT' for s in op['reference_steps'] if s['id']=='ANGLE_MOUNT.07')
    check(step['interaction']['interface_id']=='angle_controls' and ring['step_id']==step['id']
          and ring['source_id']=='PWG_U1R_SHEET' and ring['basis']=='inferred_selection'
          and ring['incidence_plane_calibration'] is None and ring['installed_clearance_verified'] is False,
          'standalone polarizer does not establish incidence, s/p alignment or installed clearance')
    required={'HARRICK_PWG_U1R__'+part for part in POLARIZER_PARTS}
    check(any(v['root_id']=='HARRICK_PWG_U1R' and set(v['part_ids'])==required
              for v in controls['asset_variants']), 'incomplete polarizer binding')
    meter=byid['rtd_meter']
    wiring=meter['four_wire']
    check(wiring['basis']=='inferred_selection' and wiring['source_id']=='DMM_MANUAL'
          and wiring['reference']=='calibration_card.reference_id'
          and wiring['mode']=='front_four_wire_resistance', 'wrong reference RTD setup')
    ends=wiring['ends']
    check(len(ends)==2 and all(len(end)==2 for end in ends)
          and {frozenset(end) for end in ends}=={frozenset(('input_hi','sense_hi')),frozenset(('input_lo','sense_lo'))},
          'INPUT and SENSE must meet at the same RTD end')
    meter_parts={'KEITHLEY_2000__'+part for part in RTD_PARTS}
    check(any(v['root_id']=='KEITHLEY_2000' and set(v['part_ids'])==meter_parts
              for v in meter['asset_variants']), 'incomplete meter or plug binding')
    for op in ('CAL_MOUNT','CAL_UNLOAD'):
        check('rtd_meter' in byop[op]['interface_ids'], 'missing reference RTD handling in '+op)
    manual=0
    for o in ops:
        ids=set()
        for s in o['reference_steps']:
            if s['capability']=='manipulation':
                manual+=1
                d=s.get('interaction',{})
                check(d.get('interface_id') in byid, 'manual step has no declared interface')
                ids.add(d['interface_id'])
                for key in ('target_role','contact_region','tool_role','support_transition','preserve','recovery','pose_basis','completion_evidence'):
                    check(isinstance(d.get(key),str) and bool(d[key].strip()), 'missing interaction field '+key)
                check(d['completion_evidence']==s['completion_observation'], 'stale manipulation completion predicate')
            else:
                check('interaction' not in s, 'nonmanual context credited as manipulation')
        check(ids==set(o['manipulation_interface_ids'])==set(byop[o['id']]['interface_ids']), 'stale operation/interface mapping')
        expected={p for i in ids for v in byid[i]['asset_variants'] for p in v['part_ids']}
        if o['id']=='STOCK':
            expected.clear()
            check(byop['STOCK']['unmodeled_interface_ids']==['stock'],'general inventory is not a witness box')
        if o['id'] in planner.STOCK_STEPS:
            binding=byop[o['id']]['witness_stock']
            check(binding['selector']==('stock_boxes' if o['id']=='WITNESS_PREP' else 'stock_box')
                  and binding['steps']==[o['id']+'.'+step for step in planner.STOCK_STEPS[o['id']]],
                  'incorrect witness stock handoff')
        steps=planner.WITNESS_STEPS.get(o['id'])
        if steps:
            binding=byop[o['id']]['witness']
            check(binding['steps']==[o['id']+'.'+step for step in steps]
                  and binding['selector']=='witness_holder' and binding['port_by_station_when']==
                  ('OPT_HEMISPHERICAL' if o['id'] in ('OPT_MOUNT','OPT_UNLOAD') else None), 'incorrect witness handoff or port')
        if 'optical_reference' in ids:
            expected.difference_update(p for v in byid['optical_reference']['asset_variants'] for p in v['part_ids'])
            check(byop[o['id']]['reference_by_station_when']==('OPT_HEMISPHERICAL' if o['id']!='ANGLE_REFERENCE' else None),
                  'sphere reference bound to angular setup')
        if 'optical_sample' in ids:
            expected.difference_update(SPHERE_PORTS.values())
        if 'carrier' in ids:
            binding=byop[o['id']]['cooler_tray']
            steps=[s['id'] for s in o['reference_steps'] if s.get('interaction',{}).get('interface_id')=='carrier']
            check(binding['steps']==steps,'incorrect carrier handoff steps')
            if o['id'] in ('MOVE','UNMOUNT'):
                selector='transfer_support' if o['id']=='MOVE' else 'support_roles[payload_id]'
                check(binding['selector']==selector and binding['required_role']=='cooler_tray'
                      and set(binding['part_selection'])==tray_part_ids(),'incorrect conditional carrier binding')
                expected.difference_update(tray_part_ids())
        staging_steps={o['id']+'.'+step:action for step,action in planner.PE_STEPS.get(o['id'],())}
        check(byop[o['id']].get('pe_staging',{})==staging_steps
              and set(staging_steps)<={s['id'] for s in o['reference_steps']},
              'wrong PE staging steps')
        if staging_steps and o['id']!='RESET':
            expected.update(p for slot in staging['slots'].values() for p in slot.values())
        check(set(byop[o['id']]['part_selection'])==expected, 'stale or ambiguous geometry selection')
        check(set(byop[o['id']]['part_selection'])<=set(partbyid), 'part suffix cannot substitute for exact identity')
    terminals=terminal_doc['terminals'];pins={v['pin']:v for v in terminals}
    check(len(terminals)==52 and set(pins)==set(range(1,53)), 'incomplete physical terminal map')
    check(len(terminal_doc['channels'])==8 and {c['channel'] for c in terminal_doc['channels']}==set(range(8)), 'incomplete channel map')
    for n,t in pins.items():
        for key,suffix in (('part_id',''),('wire_entry_part_id','_wire_entry'),('screw_part_id','_screw')):
            check(t[key]=='MCC_USB_TC__pin_%02d%s'%(n,suffix) and t[key] in partbyid,
                  'missing or mismatched terminal geometry '+t[key])
        part=partbyid[t['part_id']]
        check(part['pin_number']==n and part['signal']==t['signal'], 'pin identity differs from geometry')
    for c in terminal_doc['channels']:
        check(pins[c['positive_pin']]['signal']=='C%dH'%c['channel'] and pins[c['negative_pin']]['signal']=='C%dL'%c['channel'], 'reversed channel polarity')
    check(terminal_doc['wire_gauge_AWG_range']==[16,30] and terminal_doc['probe_wire_AWG']==36, 'changed source wire-gauge constraint')
    sensors=sensor_doc['sensors']
    check(len(sensors)==7 and len({s['probe_role'] for s in sensors})==7, 'incomplete or duplicate map probe identities')
    check(len({tuple(s['position_in_asset_root_m']) for s in sensors})==7,'duplicated map locations')
    for s in sensors:
        check(s['target_part_id'] in partbyid and s['contact_part_id'] in partbyid, 'sensor target/contact missing')
        contact=partbyid[s['contact_part_id']]
        check(contact['contact_target']==s['target_part_id'],'sensor marker points to another component')
        q=s['position_in_asset_root_m']
        check(len(q)==3 and all(type(v) in (int,float) and math.isfinite(v) for v in q),'invalid sensor position')
        check(all(abs(a-b)<1e-6 for a,b in zip(q,contact['local_position_m'])),'sensor position differs from scene')
    cmap={o['operation_id']:o for o in coverage['operations']}
    check(set(cmap)==set(byop) and len(cmap)==len(coverage['operations']), 'incomplete source-to-action coverage')
    for o in ops:
        check(cmap[o['id']]['source_evidence_ids']==o['evidence_ids'],'stale action source links')
        check(cmap[o['id']]['manipulation_step_ids']==[s['id'] for s in o['reference_steps'] if 'interaction' in s],'stale manual-step coverage')
    return dict(manipulation_steps=manual,interaction_interfaces=len(interfaces),
        interfaces_with_partial_geometry=sum(bool(i['asset_variants']) for i in interfaces),
        interfaces_without_geometry=sum(not i['asset_variants'] for i in interfaces))
