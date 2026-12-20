"""Fail closed on broken references, missing roles and invalid symbolic plans."""
import json
import hashlib
import math
import struct
import jsonschema
from pathlib import Path
import planner
import episode_inputs
from validate_manipulation import artifact_path, asset_directory, checked_scene_parts, review_digest, validate_contract, RTD_PORTS

HERE=Path(__file__).resolve().parent
def check(ok,message):
    if not ok:raise ValueError(message)

def validate_bath(card,probe,parts,row):
    bath=card['bath_fluid_and_fill_range']
    drawing=card['copper_block_hole_drawing']
    root=row['root']+'__'
    def near(a,b):
        return abs(a-b)<1e-6
    def size(name,target):
        return all(near(a,b) for a,b in zip(parts[root+name]['bounds_m'],target,strict=True))
    check(row['block']==root+'calibration_copper_block' and row['probe']==root+'immersion_RTD'
          and size('calibration_copper_block',drawing['block_m'])
          and size('immersion_RTD',[probe['diameter_m']]*2+[probe['selected_sheath_m']])
          and near(parts[root+'immersion_spacer']['bounds_m'][2],drawing['RTD_spacer_m'])
          and near(row['RTD_insert_m'],drawing['RTD_insert_m']),
          'Calibration block, P-M envelope or insertion stop differs from the drawing')
    holes=row['holes']
    check(set(holes)==set(drawing['positions_xy_m']), 'Missing calibration bore')
    for name,xy in drawing['positions_xy_m'].items():
        h=holes[name]
        kind='RTD' if name=='REF_RTD' else 'TC'
        check(math.dist(xy,h['xy_m'])<1e-6 and near(h['depth_m'],drawing[kind+'_depth_m'])
              and near(h['diameter_m'],drawing[kind+'_bore_m']), 'Incorrect bore '+name)
    floor=row['bath_floor_z_m']
    top=row['block_top_z_m']
    level=row['water_z_m']
    check(row['supported_geometry']
          and set(row['basket_supports'])=={root+'basket_support_'+s for s in ('left','right')}
          and near(row['basket_top_z_m']-floor,bath['basket_top_above_floor_m'])
          and near(top-row['basket_top_z_m'],drawing['block_m'][2])
          and near(row['bath_rim_z_m']-floor,bath['selected_reservoir_depth_m'])
          and near(level-floor,bath['selected_nominal_depth_m']) and near(level-floor,row['water_depth_m'])
          and top<level and row['thread_above_water_m']>0
          and near(row['thread_above_water_m'],top+drawing['RTD_spacer_m']-level),
          'Invalid basket, loaded water level or thread shoulder clearance')
    check(row['terminal_fit'] and set(row['terminal_axis_clearance_m'])=={'KEITHLEY_2000','MCC_USB_TC'}
          and bath['electrical_terminals_above_fluid_m_min']<=row['minimum_terminal_clearance_m']
          <=min(row['terminal_axis_clearance_m'].values()), 'Insufficient dry calibration terminal clearance')


def validate_stock(mount,parts,checks):
    specs=mount['specimens']
    check(len(checks)==len(specs) and {row['identity'] for row in checks}==set(specs),
          'incomplete uncut stock allocation')
    for row in checks:
        wid=row['identity']
        box=planner.witness_stock(wid)
        spec=specs[wid]
        check(row['root']==box['root'] and row['label']==box['root']+'__label'
              and row['lot']==box['stock_lot'] and row['supported_geometry']
              and set(row['sheets'])==set(box['sheet_to_cut_part']), 'incorrect stock box or sheet lot '+wid)
        check(abs(row['cut_margin_m']-mount['cut_margin_m'])<1e-6
              and abs(row['protected_diameter_m']-mount['stock_protected_diameter_m'])<1e-6,
              'uncut stock protection must cover the whole coupon '+wid)
        if 'layers' in spec:
            check(row['layer_clearance_m']>0 and len(row['separators'])==2 and len(row['frames'])==16,
                  'film layers require separate supports '+wid)
        for sheet in row['sheets']:
            dims=parts[sheet]['bounds_m']
            check(math.dist(dims[:2],mount['stock_xy_m'])<1e-6
                  and abs(dims[2]-spec.get('sheet_m',spec.get('thickness_m')))<1e-7,
                  'uncut stock size mismatch '+sheet)


def validate_witnesses(mount,bindings,parts,checks):
    specs=mount['specimens']
    check(len(checks)==len(specs) and {row['identity'] for row in checks}==set(specs),
          'incomplete witness set')
    for row in checks:
        name=row['identity']
        spec=specs[name]
        root='HOLDER_'+name
        holder=bindings['holders'][root]
        check(row['root']==root and row['slot']==holder['slot'] and row['supported_geometry']
              and set(row['sample_parts'])==set(holder['specimen'])
              and set([row['seat'],*row['ears'],*row['latches']])==set(holder['retainer'][:5]),
              'incorrect witness parts or slot '+name)
        for field,selected in [('coupon_diameter_m','coupon_diameter_m'),('holder_outer_diameter_m','holder_outer_m'),
                               ('holder_aperture_m','holder_aperture_m'),('protected_diameter_m','protected_diameter_m')]:
            check(abs(row[field]-mount[selected])<1e-6,'witness geometry mismatch '+field)
        def thickness(suffix):
            return parts[root+'__'+suffix]['bounds_m'][2]
        if 'layers' in spec:
            check(abs(row['film_gap_m']-spec['spacer_m'])<1e-6
                  and all(abs(thickness('layer_'+side)-spec['sheet_m'])<1e-7 for side in ('lower','upper')),
                  'missing or incorrect film pair '+name)
        else:
            check(abs(thickness('blank')-spec['thickness_m'])<1e-7,'incorrect metal thickness '+name)
            if spec['coats']:
                paint=mount['paint_geometry']
                check(abs(row['masked_rim_m']-paint['masked_radial_rim_m'])<1e-6
                      and all(abs(thickness('coat_'+str(i))-paint['estimated_layer_m'])<1e-7 for i in (1,2,3)),
                      'incorrect reconstructed coating or edge margin '+name)


def validate():
    selected=episode_inputs.load()['selected_parameter_cards']
    scene=asset_directory()
    package=planner.read('package');roles=package['artifact_roles']
    required={'narrative','source_inventory','coverage','resources','initial_state','operations','dependencies','branches_and_loops','reconstruction_inferences','lineage','controls_and_repeats','recovery','episode_inputs','asset_bindings','actor_projection','evaluator','unknown_inputs','verification'}
    check({r['role'] for r in roles}==required and len(roles)==18,'incomplete or duplicate artifact roles')
    for r in roles:
        check((HERE/r['path']).is_file(),'missing role file '+r['path'])
    for path in package.get('supporting_artifacts',{}).values():
        check(artifact_path(path).is_file(),'missing supporting artifact '+str(artifact_path(path)))
    jsonschema.Draft202012Validator(planner.read('operations.schema')).validate(planner.read('operations'))
    ops=planner.read('operations')['operations'];byid={o['id']:o for o in ops}
    check(len(byid)==len(ops),'duplicate operation id')
    evidence=planner.read('provenance')['evidence'];unknown={u['id'] for u in planner.read('unknown_parameters')['unknowns']}
    inferences={i['id'] for i in planner.read('reconstruction_inferences')['inferences']}
    station_ids={s['id'] for s in planner.read('station_contracts')['stations']}
    stepids=set()
    for o in ops:
        check(o['location_id'] in station_ids,'unknown station '+o['id'])
        check(bool(o['preconditions']) and bool(o['postconditions']),'empty state predicates '+o['id'])
        check(bool(o['manipulated_objects']) and bool(o['tools_or_interfaces']),'missing resources '+o['id'])
        check(set(o['evidence_ids'])<=set(evidence),'unknown evidence '+o['id'])
        check(set(o['unknown_parameter_ids'])<=unknown,'unknown operating-input group')
        for s in o['reference_steps']:
            check(s['id'] not in stepids,'duplicate step id '+s['id']);stepids.add(s['id'])
            check(bool(s['action']) and bool(s['completion_observation']),'missing action observation')
            if s['basis']=='reconstruction_inference':check(s['inference_id'] in inferences,'untraced inference')
            else:check(s['source_id'] in planner.read('provenance')['source_ids'],'untraced external supplement')
        check(set(o['depends_on'])<=set(byid),'dangling dependency')
        for loop in o.get('iteration_contracts',[]):
            step_order=[s['id'] for s in o['reference_steps']]
            body=loop['body_step_ids']
            check(body and len(body)==len(set(body)) and set(body)<=set(step_order),'invalid iteration body')
            check([step_order.index(s) for s in body]==sorted(step_order.index(s) for s in body),'unordered iteration body')
    visiting=set();visited=set()
    def visit(i):
        check(i not in visiting,'cyclic operation dependency '+i)
        if i in visited:return
        visiting.add(i)
        for p in byid[i]['depends_on']:visit(p)
        visiting.remove(i);visited.add(i)
    for i in byid:visit(i)
    edges=planner.read('dependencies')['edges']
    check({(x['from'],x['to']) for x in edges}=={(p,o['id']) for o in ops for p in o['depends_on']},'stale dependency artifact')
    branches=planner.read('branches')['branches'];branchids={b['id'] for b in branches}
    check(len(branches)==11 and len(branchids)==11,'branch denominator changed without review')
    for b in branches:check(set(b['operation_ids'])<=set(byid),'dangling branch operation')
    covered=set()
    for item in planner.read('coverage_matrix')['items']:
        check(item['evidence_id'] in evidence,'missing coverage source')
        check(set(item['branch_ids'])<=branchids,'unknown coverage branch');covered.update(item['branch_ids'])
    check(covered==branchids,'physical branch not covered by source inventory')
    counts=planner.read('coverage_matrix')['denominators']
    check(counts['operation_definitions']==len(ops) and counts['reference_substeps']==len(stepids),'stale counts')
    check(not package['scope']['whole_paper_execution_validated'],'unearned execution claim')
    p=planner.read('reference_plan');result=planner.verify_plan(p)
    for e in p['occurrences']:
        check(e['operation_id'] in byid,'unknown planned operation')
        check(e['required_step_ids']==planner.required_steps(byid[e['operation_id']],e['payload_ids']),'missing occurrence step obligations')
    parts=checked_scene_parts();partids={p['id'] for p in parts}
    manipulation=validate_contract(ops,planner.read('interaction_contracts'),planner.read('asset_bindings'),
        planner.read('daq_terminal_contract'),planner.read('sensor_installation'),parts,planner.read('manipulation_coverage'))
    dmm=next(e for e in planner.read('resources')['equipment'] if e['id']=='DMM')
    check('KEITHLEY_2000' in dmm['scene_roots'] and 'DMM_MANUAL' in dmm['researched_source_ids']
          and any(s['id']=='DMM_MANUAL' and s.get('sha256') for s in planner.read('source_inventory')['sources']),
          'RTD meter is missing its front panel or manual reference')
    calibration=planner.read('selected_reconstruction')['cards']['calibration_card']
    check(calibration['reference_id']['value'] and calibration['fit_method']['origin']=='inferred_selection',
          'bind the reference RTD and distinguish the selected four-wire fit from reported methods')
    check(len(parts)==len(partids),'duplicate geometry part id')
    check(all(all(math.isfinite(v) for v in p['bounds_m']+p['local_position_m']) for p in parts),'nonfinite geometry')
    glb=(scene/'geometry/cooling_pilot.glb').read_bytes();magic,version,length=struct.unpack('<4sII',glb[:12])
    check(magic==b'glTF' and version==2 and length==len(glb),'invalid glTF container')
    n,t=struct.unpack('<II',glb[12:20]);g=json.loads(glb[20:20+n]);nodes={x.get('name') for x in g['nodes']}
    binary_start=28+n;binary=glb[binary_start:]
    components={5120:(1,'b'),5121:(1,'B'),5122:(2,'h'),5123:(2,'H'),5125:(4,'I'),5126:(4,'f')}
    arities={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT2':4,'MAT3':9,'MAT4':16}
    for v in g['bufferViews']:
        check(v.get('buffer',0)==0 and v.get('byteOffset',0)+v['byteLength']<=len(binary),'buffer view outside binary')
    for a in g['accessors']:
        v=g['bufferViews'][a['bufferView']];size,fmt=components[a['componentType']]
        width=size*arities[a['type']];stride=v.get('byteStride',width)
        check(a.get('byteOffset',0)+max(0,a['count']-1)*stride+width<=v['byteLength'],'accessor exceeds view')
        if a['componentType']==5126:
            start=v.get('byteOffset',0)+a.get('byteOffset',0)
            check(all(math.isfinite(x) for i in range(a['count']) for x in struct.unpack_from('<'+fmt*arities[a['type']],binary,start+i*stride)),'nonfinite exported attribute')
    for mesh in g['meshes']:
        for primitive in mesh['primitives']:
            positions=g['accessors'][primitive['attributes']['POSITION']]
            if 'indices' in primitive:
                a=g['accessors'][primitive['indices']];v=g['bufferViews'][a['bufferView']];size,fmt=components[a['componentType']]
                start=v.get('byteOffset',0)+a.get('byteOffset',0)
                check(a['type']=='SCALAR' and a['componentType'] in (5121,5123,5125),'invalid index accessor')
                check(max(struct.unpack_from('<'+fmt*a['count'],binary,start),default=0)<positions['count'],'mesh index outside positions')
    roots={p['root'] for p in parts};check(roots<=nodes,'missing exported root')
    exported_meshes={x.get('name') for x in g['nodes'] if 'mesh' in x}
    check(partids<=exported_meshes,'export dropped authored geometry (including wires/labels): '+str(sorted(partids-exported_meshes)[:5]))
    bypart={p['id']:p for p in parts}
    ray_receipt=json.loads((scene/'geometry/interaction_checks.json').read_bytes())
    check(ray_receipt['native_sha256']==hashlib.sha256((scene/'geometry/cooling_pilot.blend').read_bytes()).hexdigest(),'geometry ray check belongs to another scene')
    check(ray_receipt['passed'] and ray_receipt['usb_shell_open'],'failed authored cavity checks')
    ring=next(i for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='angle_controls')['polarizer']
    short_um,long_um=selected['optical_card']['spectral_windows']['FTIR_um']
    low,high=ring['range_cm_1']
    check(low<=1e4/long_um and high>=1e4/short_um and
          any(s['id']==ring['source_id'] and s.get('sha256') for s in planner.read('source_inventory')['sources']),
          'polarizer requires a source and coverage of the selected FTIR window')
    polarizer=ray_receipt['polarizer_check']
    check(polarizer['root']=='HARRICK_PWG_U1R' and polarizer['aperture_axis_open']
          and abs(polarizer['clear_aperture_m']-ring['clear_aperture_mm']/1000)<1e-5
          and 0<polarizer['ring_exposed_m']<math.inf, 'missing polarizer opening or ring exposure')
    optics=next(i for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='optical_sample')
    validate_stock(selected['optical_card']['sample_mount'],bypart,ray_receipt['stock_checks'])
    validate_witnesses(selected['optical_card']['sample_mount'],optics,bypart,ray_receipt['witness_checks'])
    direct=optics['pike_direct']
    rim=ray_receipt['integratir_check']
    sample=selected['optical_card']['sample_mount']
    check(rim['supported_geometry'] and rim['port']==direct['port']==planner.PIKE_PORT
          and rim['coupon']==direct['coupon']=='HOLDER_W_aluminum__blank'
          and rim['holder']==direct['holder']=='HOLDER_W_aluminum'
          and rim['measurement_face']==direct['measurement_face']=='-Z'
          and math.dist(rim['holder_staging_m'],direct['holder_staging_m'])<1e-6
          and abs(rim['port_diameter_m']-sample['port_diameter_m']['PIKE_IntegratIR'])<1e-6
          and abs(rim['coupon_diameter_m']-sample['coupon_diameter_m'])<1e-6
          and abs(rim['coupon_thickness_m']-sample['specimens']['W_aluminum']['thickness_m'])<1e-7
          and rim['coverage_margin_m']>0 and (scene/direct['component']).is_file(),
          'PIKE aluminum sample or staging geometry mismatch')
    carrier=ray_receipt['carrier_check']
    dock=selected['scene_card']['docks']
    check(carrier['root']=='RETAINED_CARRIER' and carrier['dock']=='CARRIER_DOCK'
          and carrier['supported_geometry'] and carrier['hook_overlap_m']>0
          and math.dist(carrier['outer_m'],dock['carrier_outer_m'])<1e-6
          and abs(carrier['rail_pair_mass_kg']-.536112)<1e-6
          and set(carrier['seat_ids'])=={'CARRIER_DOCK__seat_'+s for s in ('left','right','rear')}
          and set(carrier['latch_ids'])=={'CARRIER_DOCK__latch_'+s for s in ('left','right')}
          and set(carrier['grip_ids'])=={'RETAINED_CARRIER__handle_'+s for s in ('front','back')}
          and set(carrier['keeper_ids'])=={f'RETAINED_CARRIER__keeper_{s}_{e}' for s in ('left','right') for e in ('front','back')},
          'carrier supports, latches, handles or rail fixture differ from the selected design')
    air=next(i['air_probe'] for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='ambient_mount')
    probes={e['id']:e for e in planner.read('resources')['equipment']}
    check(air['equipment_id']=='AMB_RTD' and probes['AMB_RTD']['identity']=='Omega P-L-A-1/4-6-1/4-T-6'
          and probes['REF_RTD']['identity'].startswith('Omega P-M-') and not air['thread_engaged']
          and air['grip']==planner.AIR_GRIP and air['support']==planner.AIR_FORK,
          'air probe identity or mechanical support differs from the selected fixture')
    immersion=next(i['immersion_probe'] for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='cal_block')
    check(probes['REF_RTD']['identity']=='Omega '+immersion['model']
          and immersion['source_ids']==probes['REF_RTD']['researched_source_ids'], 'Incorrect P-M reference')
    validate_bath(selected['calibration_card'],immersion,bypart,ray_receipt['calibration_check'])
    paint=next(i['paint'] for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='coating')
    stations=ray_receipt['coating_checks']
    check(len(stations)==2 and 'COLORMASTER_CATALOG' in probes['COATING']['researched_source_ids'],
          'missing coating support or catalog')
    for color in paint['selected_skus']:
        job=planner.coating_job(color)
        row=next((r for r in stations if r['root']==job['can']),None)
        check(row and row['blank']==job['blank'] and row['support']==job['support']
              and row['label']=='COATING_FIXTURE__label_'+color
              and all(row[k]==job['can']+'__'+k for k in ('body','cap','nozzle','outlet'))
              and abs(row['diameter_m']-.05)<1e-5 and abs(row['thickness_m']-.0005)<1e-5
              and row['supported_geometry'] and 0<row['backing_radius_m']<.025
              and min(row['cap_clearance_m'],row['fixture_clearance_m'])>0,
              'incomplete coating geometry for '+color)
    slots=planner.read('interaction_contracts')['pe_staging']['slots']
    rack=ray_receipt['pe_storage_checks']
    check(len(rack)==2 and {r['tube'] for r in rack}=={s['tube'] for s in slots.values()},'missing PE tube')
    for slot in slots.values():
        r=next(row for row in rack if row['tube']==slot['tube'])
        check(all(r[key]==slot[key] for key in ('locator','label','base')) and r['supported_geometry']
              and abs(r['inner_diameter_m']-.076)<1e-5 and abs(r['outer_diameter_m']-.102)<1e-5
              and abs(r['height_m']-.057)<1e-5 and r['wrapped_diameter_m']>r['outer_diameter_m']
              and r['radial_clearance_m']>0 and 0<r['locator_height_m']<r['height_m'],
              'wrong or obstructed PE tube staging slot')
    mount=next(i['attachment'] for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='heater')
    heaters=ray_receipt['heater_checks']
    pairs={p['root']:p['emitter'] for p in mount['pairs'].values()}
    check(len(heaters)==2 and {h['root']:h['emitter'] for h in heaters}==pairs
          and set(pairs)==set(probes['HEATER']['scene_roots']), 'incomplete heater pair')
    for h in heaters:
        for key,field in [('diameter_m','diameter_m'),('thickness_m','max_film_thickness_m'),
                          ('copper_diameter_m','copper_diameter_m'),('radial_overhang_m','radial_overhang_m')]:
            check(abs(h[key]-mount[field])<1e-6, 'heater geometry mismatch '+key)
        unsupported=math.pi*(h['diameter_m']**2-h['copper_diameter_m']**2)/4
        check(h['fit'] is False and unsupported>0 and abs(h['unsupported_area_m2']-unsupported)<1e-9
              and len(h['lead_lengths_m'])==2 and all(abs(x-mount['lead_length_m'])<1e-6 for x in h['lead_lengths_m']),
              'invalid heater support or radial lead geometry')
    logger=next(i['logger'] for i in planner.read('interaction_contracts')['interfaces'] if i['id']=='weather_mount')
    wx=ray_receipt['weather_logger_check']
    check(wx['root']==logger['root'] and [wx['root']]==probes['WEATHER']['scene_roots']
          and logger['basis']=='inferred_selection' and logger['source_id'] in probes['WEATHER']['researched_source_ids']
          and logger['cadence_s']==300 and air['readout'] is None and air['cadence_s'] is None,
          'weather station selection or ambient readout conflated')
    check(wx['primary_open'] and wx['secondary_open'] and len(wx['ports'])==logger['smart_sensor_jacks']==5
          and {p['port'] for p in wx['ports']}=={wx['root']+'__rj12_'+str(n) for n in range(1,6)}
          and all(p['keyed_open'] and p['depth_m']>0 for p in wx['ports']), 'blocked U30 sensor entries')
    probe=ray_receipt['ambient_probe_check']
    check([probe[k] for k in ('root','shield','fixture')]==probes['AMB_RTD']['scene_roots']
          and probe['open_core'] and probe['vent_count']>0 and probe['supported']
          and abs(probe['shoulder_gap_m'])<1e-5, 'unsupported or obstructed ambient probe')
    for key,target in [('sensing_height_m',1.524),('diameter_m',.00635),('probe_length_m',.1524)]:
        check(air[key]==target and abs(probe[key]-target)<1e-5,'ambient probe geometry mismatch '+key)
    lids=ray_receipt['metal_lid_checks']
    check(len(lids)==2 and {r['root'] for r in lids}=={'COOLER_WHITE','COOLER_BLACK'},'missing paired lids')
    for r in lids:
        root=r['root']+'__'
        check(r['lid']==root+'baseline_lid' and r['support']==root+'aperture_plate'
              and r['stand']==root+'lid_stand' and r['supported'] and abs(r['stand_gap_m'])<1e-5
              and abs(r['diameter_m']-.08)<1e-5 and abs(r['thickness_m']-.004)<1e-5
              and abs(r['aperture_m']-.05)<1e-5 and r['overlap_m']>0,
              'invalid lid or support for '+r['root'])
    jacks=ray_receipt['rtd_terminal_checks']
    check(len(jacks)==4 and {j['terminal'] for j in jacks}==set(RTD_PORTS) and
          all(j['bore_axis_open'] and 0<j['bore_depth_m']<math.inf for j in jacks),
          'incomplete four-wire RTD jack checks')
    signals={t['pin']:t['signal'] for t in planner.read('daq_terminal_contract')['terminals']}
    check({c['pin']:c['signal'] for c in ray_receipt['terminal_checks']}==signals,'cavity receipt pin map mismatch')
    check(len(ray_receipt['terminal_checks'])==52 and all(c['wire_entry_axis_open'] and c['driver_slot_recess_m']>0 for c in ray_receipt['terminal_checks']),'incomplete authored terminal cavity checks')
    for ident,expected in {
        'COOLER_WHITE__emitter_copper':[.05,.05,.0005],
        'COOLER_WHITE__film_spacer':[.127,.127,.0064],
        'COOLER_WHITE__radiation_shield':[.152,.152,.057],
        'KEITHLEY_2425__chassis':[.213,.370,.089],
        'MCC_USB_TC__case':[.12852,.08839,.03556],
        'COOLER_FIXED_BAND__cover_lower':[.127,.127,.000050],
        'COOLER_FIXED_BAND__cover_upper':[.127,.127,.000050],
    }.items():check(all(abs(a-b)<1e-5 for a,b in zip(bypart[ident]['bounds_m'],expected)),'source dimension mismatch '+ident)
    # 10 micrometres accommodates beveled polygon bounds; not a manufacturing tolerance.
    for b in planner.read('asset_bindings')['bindings']:
        for part in b['part_selection']:
            check(part in partids,'dangling or ambiguous part binding '+part)
    review=planner.read('review');check(len(review['gates'])==8,'missing review gate')
    check({g['id'] for g in review['gates']}=={'PTR-%02d'%i for i in range(1,9)},'duplicate review gate')
    check(all(g['status'] in {'not_reviewed','pass','changes_required','not_applicable'} for g in review['gates']),'nonstandard review status')
    check(not review['accepted_as_gold_standard'],'open gates cannot certify gold standard')
    for path,expected in review['reviewed_inputs_sha256'].items():
        check(review_digest(path)==expected,'review input changed: '+path)
    return {'package_roles':len(roles),'operations':len(ops),'reference_steps':len(stepids),'branches':len(branches),
            'planned_occurrences':result['planned_occurrences'],'asset_parts':len(parts),'export_roots':len(roots),
            'physical_successes':0,'equipment_fidelity_accepted':False,**manipulation}

if __name__=='__main__':print(json.dumps(validate(),indent=2))
