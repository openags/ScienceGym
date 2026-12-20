"""Inspectable occurrence expansion and symbolic invariants, NOT a robot runtime.

The compiler emits obligations and expected states, never observation receipts.
The included work order is explicitly a software test fixture. Its invented
setpoints, repeats and dates are not qualified operating inputs.
"""
from __future__ import annotations
import copy
import json
import math
from pathlib import Path

HERE=Path(__file__).resolve().parent
def read(name):return json.loads((HERE/(name+'.json')).read_bytes())

# Supplementary Figure 2 and Note 3. These are coverage labels for
# deriving emissivity, not a spectrometer scan range or acceptance limits.
ANGLES_DEG=(12,30,40,50,60,70,80)
ANGULAR_WITNESSES=('W_white','W_black')
WITNESS_LOTS={'W_white':['copper_stock_lot','white_paint_lot'],'W_black':['copper_stock_lot','black_paint_lot'],
              'W_aluminum':['reflector_aluminum_lot'],'W_nanoporous_PE':['Targray_film_lot'],'W_LDPE':['LDPE_film_lot']}
STOCK_LOT_KEYS={'copper_stock_lot':'copper','reflector_aluminum_lot':'aluminum',
                'Targray_film_lot':'nanoporous_PE','LDPE_film_lot':'LDPE'}
STOCK_STEPS={'WITNESS_PREP':('02','03'),'MOVE':('02','04'),'WITNESS_CUT':('01','02','03')}


def witness_stock(wid):
    root='STOCK_'+wid
    holder='HOLDER_'+wid
    if wid in ('W_nanoporous_PE','W_LDPE'):
        cuts={root+'__sheet_'+s:holder+'__layer_'+s for s in ('lower','upper')}
    else:
        cuts={root+'__sheet':holder+'__blank'}
    return dict(root=root,stock_lot=WITNESS_LOTS[wid][0],sheet_to_cut_part=cuts)


WITNESS_STEPS={
    'WITNESS_CUT':('04',),'COAT_LOAD':('02','03'),'COAT_UNLOAD':('03',),
    'MOVE':('02','04'),'OPT_MOUNT':('04','05','06'),'ANGLE_MOUNT':('05',),
    'ANGLE_REFERENCE':('02','09'),'OPT_UNLOAD':('03','04'),'UNMOUNT':('02',),'ARCHIVE':('02',)}
PIKE='THERMO_NICOLET_6700__IntegratIR_'
PIKE_PORT=PIKE+'18mm_sample_port'
PIKE_GOLD=PIKE+'gold_reference'
PIKE_CAP=PIKE+'reference_cap'


def pike_configuration(event,method):
    if (event['station_id']!='WS_FTIR' or event['branch_id']!='OPT_HEMISPHERICAL'
            or event['operation_id'] not in ('OPT_REFERENCE','OPT_MOUNT','OPT_SCAN','OPT_UNLOAD')):
        return None
    oid=event['operation_id']
    reference=oid=='OPT_REFERENCE'
    gold=reference and method=='substitution'
    payload=event['payload_ids']
    require(len(payload)==(0 if gold else 1),'PIKE port occupancy differs from the reference method')
    setup=dict(method=method,port=PIKE_PORT,on_port=PIKE_GOLD if gold else payload[0])
    if gold:setup['cap_removed']=PIKE_CAP
    if reference or oid=='OPT_SCAN':
        setup['selector']='REFERENCE' if reference and not gold else 'SAMPLE'
    return setup


SPHERE_STATIONS={'WS_UVVIS':'UVVIS','WS_FTIR':'FTIR'}
AIR_GRIP='AMBIENT_RTD__tail_grip'
AIR_FORK='AMBIENT_FIXTURE__support_fork'
WEATHER_CHANNELS=('GHI','weather_air_temperature','dew_point','relative_humidity')


# A slot is selected by build identity, independent of hand or approach path.
PE_STEPS = {
    'LAYOUT': (('02','stage'),),
    'EMITTER': (('03','retrieve'),),
    'TC_ATTACH': (('06','stage'),('15','retrieve')),
    'HEATER_ATTACH': (('06','stage'),('13','retrieve')),
    'HEATER_REMOVE': (('06','stage'),('10','retrieve')),
    'RESET': (('01','reconcile'),),
}


# A shared MOVE definition also covers raw stock and optical witnesses.
def carrier_roles(states,payload):
    roles={}
    for pid in payload:
        require(pid in states,'unknown carrier payload')
        if pid.startswith('W_'):
            roles[pid]='stock_holder' if states[pid]['configuration']=='witness_stock' else 'optical_holder'
        elif states[pid]['configuration']=='raw':
            roles[pid]='stock_holder'
        else:
            roles[pid]='cooler_tray'
    return roles


def witness_binding(oid,payload,states):
    if oid not in WITNESS_STEPS or len(payload)!=1 or payload[0] not in WITNESS_LOTS:
        return {}
    wid=payload[0]
    if oid=='MOVE' and states[wid]['configuration']=='witness_stock':
        return {'stock_box':witness_stock(wid)}
    result={'witness_holder':'HOLDER_'+wid}
    if oid=='WITNESS_CUT':
        result['stock_box']=witness_stock(wid)
    if wid in ANGULAR_WITNESSES and oid!='COAT_UNLOAD' and not states[wid]['specimen_ready']:
        result['bare_blank']='HOLDER_'+wid+'__blank'
    return result


PAINT_CANDIDATES={'white':'K05150202','black':'K05160202'}
COAT_PHASES=('COAT_LOAD','COAT_RUN','COAT_UNLOAD')


def coating_job(payload):
    color=payload.removeprefix('W_')
    witness=payload.startswith('W_')
    return dict(finish='flat '+color,can='COLORMASTER_'+color.upper(),paint_lot=color+'_paint_lot',
                blank=payload if witness else 'COOLER_'+color.upper()+'__emitter_copper',
                support=None if witness else 'COATING_FIXTURE__support_'+color)


def layer_plan(payload):
    return [dict(coat_index=i,layer_id=f'{payload}.top.{i}',apply_step='COAT_RUN.02',
                 wait_step='COAT_RUN.03',record_kind='planned_suboccurrence') for i in (1,2,3)]


def pe_slot(color):
    tube='COOLER_'+color.upper()+'__PE_support'
    return dict(tube=tube,wrap=tube+'_mylar',base='PE_STORAGE__base',
                locator='PE_STORAGE__locator_'+color,label='PE_STORAGE__label_'+color)


def weather_log():
    return dict(logger='WEATHER',cadence_s=300,channels=list(WEATHER_CHANNELS))


def ambient_action(action):
    record=dict(probe='AMB_RTD',action=action)
    if action=='log':
        record.update(channel='shielded_air_temperature',readout=None,cadence_s=None)
    if action in ('install','remove'):
        record['supports']=[AIR_GRIP,AIR_FORK] if action=='install' else [AIR_FORK,AIR_GRIP]
    return record


def required_steps(op,payload):
    # Second lid removal only applies to a two-device session.
    return [s['id'] for s in op['reference_steps']
            if s['id']!='LID_REMOVE.03' or len(payload)==2]


def lid_transfer(device,remove):
    root='COOLER_'+device.upper()+'__'
    stand=root+'lid_stand'
    # Device identity survives assembly revisions. A named aperture is a
    # required support role, not proof of fit on a rebuilt cooler.
    aperture=device+':aperture'
    return dict(device=device,lid=root+'baseline_lid',from_support=aperture if remove else stand,
                to_support=stand if remove else aperture)


def lid_basis(branch):
    if branch=='TRACKED_STAGNATION':return 'E_STAG'
    if branch=='FIXED_LDPE':return 'E_FIXED_inherits_E_STAG'
    return 'test_fixture_inference_requires_qualified_branch_timing'

class PlanError(ValueError):pass

def require(condition,message):
    if not condition:raise PlanError(message)

def actor_projection(episode):
    allowed=read('agent_visible')['allowed_input_fields']
    # Filter named trusted fields recursively. Qualified cards still require a
    # trusted origin; this is not a sanitizer for arbitrary free-text payloads.
    forbidden=set(read('agent_visible')['excluded_fields'])
    def clean(v):
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items() if k not in forbidden}
        if isinstance(v,list):return [clean(x) for x in v]
        return copy.deepcopy(v)
    return {k:clean(episode[k]) for k in allowed if k in episode}

def scientific_metrics(voltage,current,diameter_m,gti,dni,solar_frame):
    require(all(math.isfinite(x) for x in (voltage,current,diameter_m,gti,dni)),'nonfinite measurement')
    require(diameter_m>0,'nonpositive emitter diameter')
    require(solar_frame=='sun_normal','GTI-DNI needs common sun-normal geometry')
    return {'heater_power_W_m2':voltage*current/(math.pi*(diameter_m/2)**2),
            'diffuse_W_m2':gti-dni}

def validate_state(s,acquisition=False):
    require(s['supported'],'payload is unsupported')
    require(s['film_layers'] in (0,2),'cover must have two distinct layers')
    if acquisition:
        require(s['location']=='WS_OUTDOOR','outdoor acquisition at wrong station')
        require(s['qc_revision']==s['assembly_revision'],'stale assembly inspection')
        require(s['film_layers']==2,'missing cover')
        require(s['probe_calibration'] is not None,'missing probe calibration')

def initial_states():return {x['id']:copy.deepcopy(x) for x in read('initial_state')['objects']}

def witness_state(wid,parents):
    return {'id':wid,'location':'WS_STOCK','supported':True,'configuration':'witness_stock',
            'assembly_revision':0,'qc_revision':None,'film_layers':0,'heater_output':False,
            'probe_calibration':None,'parent_material_lots':list(parents),'specimen_ready':False}

def transition(states,event):
    """Advance expected symbolic state only. Evidence validation is not implemented."""
    oid=event['operation_id'];payloads=event.get('payload_ids',[])
    for pid in payloads:
        require(pid in states,'unknown payload '+pid)
        s=states[pid];validate_state(s)
        if oid=='MOVE':
            require(s['location']==event['origin'],'transfer origin mismatch')
            require(not s['heater_output'],'cannot move an energized assembly')
            require(event['destination']!=event['origin'],'empty transfer')
            s['location']=event['destination'];continue
        station=event['station_id']
        require(station in ('WS_RECORDS','WS_ACTIVE') or station==s['location'],'payload teleported to station')
        if oid in ('FILM','FIXED_SWAP','RESTORE_TRACKED','HEATER_ATTACH','MAP_ATTACH','TC_ATTACH'):
            s['assembly_revision']+=1;s['qc_revision']=None
        if oid=='FILM':s['film_layers']=2;s['configuration']='tracked_nanoporous'
        if oid=='FIXED_SWAP':s['film_layers']=2;s['configuration']='fixed_LDPE'
        if oid=='RESTORE_TRACKED':s['film_layers']=2;s['configuration']='tracked_nanoporous'
        if oid in ('ASSEMBLY_QC','FIXED_QC'):
            require(s['film_layers']==2,'cannot accept incomplete cover')
            s['qc_revision']=s['assembly_revision']
        if oid=='TC_ATTACH':
            require(event.get('calibration_id'),'calibration identity missing')
            s['probe_calibration']=event['calibration_id']
        if oid=='WITNESS_CUT':
            require(s['configuration']=='witness_stock','witness already cut')
            s['configuration']='witness_'+pid[2:]
            s['specimen_ready']=pid not in ('W_white','W_black')
            if pid in ('W_nanoporous_PE','W_LDPE'):s['film_layers']=2
        if oid=='COAT_UNLOAD' and pid.startswith('W_'):s['specimen_ready']=True
        if oid in ('OPT_SCAN','ANGLE_SCAN'):require(s.get('specimen_ready',False),'optical specimen not physically prepared')
        if oid in ('LID_BASELINE','STAG_LOG','PID_STEP','MAP_LOG','TRACK_ADJUST','BAND_CHECK'):
            validate_state(s,True)
        if oid=='TRACK_ADJUST':require(s['configuration']=='tracked_nanoporous','fixed band cannot be tracked')
        if oid=='BAND_CHECK':require(s['configuration']=='fixed_LDPE','fixed-band configuration missing')
        if oid=='PID_STEP':
            require(s.get('heater_installed',False),'heater not installed')
            require(event.get('duration_s')==300,'PID plateau must be 300 s')
            s['heater_output']=True
        if oid in ('HEATER_OFF','STOP_SAFE'):s['heater_output']=False
        if oid=='HEATER_ATTACH':s['heater_installed']=True
        if oid=='HEATER_REMOVE':
            require(not s['heater_output'],'heater removal requires output off')
            s['heater_installed']=False;s['assembly_revision']+=1;s['qc_revision']=None
        if oid=='MAP_LOG':
            require(not s.get('heater_installed',False),'mapping includes an unreported heater')
            require(s['configuration']=='tracked_nanoporous','map uses wrong assembly configuration')
            sensors=event.get('sensor_ids',[])
            require(len(sensors)==7 and len(set(sensors))==7,'map needs seven distinct sensor identities')
            require(event.get('duration_s')==3600,'map window must be one hour')
        validate_state(s)

def fixture():
    return {'record_kind':'symbolic_planner_test_fixture_not_qualified_episode',
        'optical_repeats':1,'pike_method':'substitution','calibration_setpoints_C':[0,10,20],
        'pid_targets_K_relative_ambient':[-1,0,1],
        'tracking_occurrences_per_day_session':2,
        'note':'These numbers exercise nonempty loops only. They are not extracted from the paper and must not be used to run hardware.',
        'qualified_for_execution':False}

def compile_reference(order):
    require(order.get('record_kind')=='symbolic_planner_test_fixture_not_qualified_episode','compiler accepts explicitly labeled test work orders only')
    require(not order.get('qualified_for_execution',True),'fixture cannot certify execution')
    method=order.get('pike_method','substitution')
    require(method in ('substitution','Taylor'),'unknown PIKE background method')
    for name in ('optical_repeats','tracking_occurrences_per_day_session'):
        require(type(order.get(name)) is int and order[name]>0,'empty or invalid loop '+name)
    for name in ('calibration_setpoints_C','pid_targets_K_relative_ambient'):
        v=order.get(name);require(isinstance(v,list) and len(v)>0,'empty loop '+name)
        require(all(type(x) in (int,float) and math.isfinite(x) for x in v),'invalid target')
    require(order['pid_targets_K_relative_ambient']==sorted(set(order['pid_targets_K_relative_ambient'])),'PID targets must be distinct and increasing')
    ops={o['id']:o for o in read('operations')['operations']}
    states=initial_states();events=[];leaf='BUILD_PAIR';session='construction'
    def emit(oid,payload=(),station=None,**params):
        nonlocal events
        op=ops[oid];station=station or op['location_id'];payload=list(payload)
        if station=='WS_OPTICAL_ACTIVE':station='WS_FTIR'
        if station not in ('WS_RECORDS','WS_ACTIVE','WS_TRANSFER'):
            for pid in payload:
                origin=states[pid]['location']
                if origin!=station:
                    emit('MOVE',[pid],'WS_TRANSFER',origin=origin,destination=station,
                         transfer_support=carrier_roles(states,[pid])[pid],condition='support and isolation observed before release')
        event={'id':'OCC-%04d'%(len(events)+1),'operation_id':oid,'branch_id':leaf,
               'session_id':session,'payload_ids':payload,'station_id':station,
               'record_kind':'planned_obligation_not_observation','attempts':[],
               'required_step_ids':required_steps(op,payload),**params}
        event['required_iteration_contracts']=copy.deepcopy(op.get('iteration_contracts',[]))
        if oid=='UNMOUNT':
            event['support_roles']=carrier_roles(states,payload)
        event.update(witness_binding(oid,payload,states))
        pike=pike_configuration(event,method)
        if pike:event['pike']=pike
        if oid in COAT_PHASES:
            event['coating']=coating_job(payload[0])
            if oid=='COAT_RUN':
                event['coat_iterations']=layer_plan(payload[0])
        if oid in PE_STEPS and oid!='RESET':
            event['pe_slot']=pe_slot(payload[0])
        transition(states,event);events.append(event)
        return event
    emit('PLAN');emit('STOCK',['white','black']);emit('TRACK_DESIGN')
    for pid in ('white','black'):
        for oid in ('MACHINE_PARTS','FAB_LOAD','FAB_RUN','FAB_UNLOAD','COAT_LOAD'):emit(oid,[pid])
        # One COAT_RUN occurrence contains three apply/wait sub-occurrences;
        # do not repeat its complete three-coat procedure three times.
        emit('COAT_RUN',[pid])
        for oid in ('COAT_UNLOAD','LAYOUT','BASE','EMITTER','FILM','SHIELD','REFLECTOR','ASSEMBLY_QC'):emit(oid,[pid])
    leaf='CALIBRATE';session='calibration'
    emit('CAL_BLOCK_PREP',block_id='CAL_BLOCK',hole_roles=['REF_RTD','TC_W','TC_B']+['TC_MAP_%d'%i for i in range(1,7)])
    emit('CAL_MOUNT',probe_ids=['TC_W','TC_B']+['TC_MAP_%d'%i for i in range(1,7)])
    for i,value in enumerate(order['calibration_setpoints_C']):emit('CAL_ACQUIRE',setpoint_C=value,setpoint_index=i)
    emit('CAL_FIT');emit('CAL_UNLOAD')
    for pid in ('white','black'):
        emit('TC_ATTACH',[pid],calibration_id='PLANNED_CAL_'+pid);emit('ASSEMBLY_QC',[pid])
    leaf='OPT_HEMISPHERICAL';session='optical'
    parents=copy.deepcopy(WITNESS_LOTS)
    emit('WITNESS_PREP',witness_ids=list(parents),parent_material_lots=parents,
         stock_boxes={wid:witness_stock(wid) for wid in parents})
    # Witnesses are new retained payloads, never renamed whole cooler assemblies.
    for material in ('white','black','aluminum','nanoporous_PE','LDPE'):
        wid='W_'+material
        states[wid]=witness_state(wid,parents[wid])
        emit('WITNESS_CUT',[wid])
        if material in ('white','black'):
            emit('COAT_LOAD',[wid]);emit('COAT_RUN',[wid]);emit('COAT_UNLOAD',[wid])
        for instrument,station in [('UVVIS','WS_UVVIS'),('FTIR','WS_FTIR')]:
            config=instrument+'_hemispherical'
            taylor=instrument=='FTIR' and method=='Taylor'
            if not taylor:
                emit('OPT_REFERENCE',station=station,instrument=instrument,configuration_id=config)
            for rep in range(order['optical_repeats']):
                emit('OPT_MOUNT',[wid],station,configuration_id=config)
                if taylor:
                    emit('OPT_REFERENCE',[wid],station,instrument=instrument,configuration_id=config)
                emit('OPT_SCAN',[wid],station,configuration_id=config,reference_configuration_id=config,repeat_index=rep)
                emit('OPT_UNLOAD',[wid],station)
    emit('OPT_SUMMARY')
    leaf='OPT_ANGULAR';session='angular'
    for material in ('white','black'):
        wid='W_'+material
        for angle in ANGLES_DEG:
            for polarization in ('s','p'):
                config='Harrick12' if angle==12 else 'SpectraTechVariable'
                config+='_%d_%s'%(angle,polarization)
                emit('ANGLE_MOUNT',[wid],configuration_id=config,angle_deg=angle,polarization=polarization)
                emit('ANGLE_REFERENCE',[wid],station='WS_FTIR',configuration_id=config,angle_deg=angle,polarization=polarization)
                for rep in range(order['optical_repeats']):emit('ANGLE_SCAN',[wid],configuration_id=config,reference_configuration_id=config,angle_deg=angle,polarization=polarization,repeat_index=rep)
                emit('OPT_UNLOAD',[wid],station='WS_FTIR')
    # Link by condition keys, not occurrence positions. Independent scans can
    # move in the plan without renumbering or changing the reported groups.
    emit('OPT_SUMMARY',emissivity_window_um=[8,13],average_polarizations=['s','p'],
         angular_groups=[dict(witness_id=wid,angle_deg=angle)
                         for wid in ANGULAR_WITNESSES for angle in ANGLES_DEG])
    leaf='ENVIRONMENT';session='environment_setup'
    emit('ENV_SETUP',ambient=ambient_action('install'),weather='connect_or_inspect');emit('SYNC')
    emit('ENV_LOG',ambient=ambient_action('log'),weather=weather_log(),other_cadences='required_inputs')

    def outdoor_start(ids,night=False,fixed=False):
        emit('SITE_SETUP',ids)
        emit('ENV_SETUP',ids,ambient=ambient_action('inspect'),weather='inspect')
        emit('SYNC',ids)
        emit('ENV_LOG',ids,ambient=ambient_action('log'),weather=weather_log())
        if fixed:emit('BAND_CHECK',ids)
        emit('LID_BASELINE',ids,duration_s=300,within_session_interval=session,
             timing_basis=lid_basis(leaf),lid_transfers=[lid_transfer(i,False) for i in ids])
        emit('LID_REMOVE',ids,lid_transfers=[lid_transfer(i,True) for i in ids])
        if not night and not fixed:
            emit('TRACK_ADJUST',ids,scope='within_acquisition',iterations=order['tracking_occurrences_per_day_session'],
                 timing='fixture count only; event-driven times require qualified solar schedule')

    def close_session(ids,end_ambient=False):
        stop=emit('STOP_SAFE',ids,station='WS_OUTDOOR')
        unload=emit('UNMOUNT',ids,station='WS_OUTDOOR')
        if end_ambient:
            stop['ambient']=ambient_action('stop')
            unload['ambient']=ambient_action('remove')

    leaf='TRACKED_STAGNATION';session='tracked_stagnation'
    outdoor_start(['white','black']);emit('STAG_LOG',['white','black'],duration_s=14400,baseline_included=True);close_session(['white','black'])
    leaf='PID_POWER';session='power'
    for pid in ('white','black'):emit('HEATER_ATTACH',[pid]);emit('ASSEMBLY_QC',[pid])
    outdoor_start(['white','black'])
    for oid in ('POWER_CHECK','PID_CONFIG','POWER_BASELINE'):emit(oid,['white','black'])
    for i,target in enumerate(order['pid_targets_K_relative_ambient']):
        emit('PID_STEP',['white','black'],target_index=i,target_K_relative_ambient=target,duration_s=300,independent_controller_ids=['SMU_W','SMU_B'])
        emit('STEP_SUMMARY',target_index=i,last_s=120)
    emit('HEATER_OFF',['white','black']);close_session(['white','black'])
    leaf='FIXED_LDPE';session='fixed_LDPE'
    for pid in ('white','black'):
        emit('HEATER_REMOVE',[pid]);emit('FIXED_SWAP',[pid]);emit('FIXED_QC',[pid])
    outdoor_start(['white','black'],fixed=True);emit('STAG_LOG',['white','black'],duration_s=14400,baseline_included=True,duration_basis='reconstruction_fixture_requires_qualified_fixed_run_window');close_session(['white','black'])
    leaf='MAP_CLEAR_DAY';session='restore_for_mapping'
    emit('RESTORE_TRACKED',['white']);emit('ASSEMBLY_QC',['white']);emit('MAP_ATTACH',['white']);emit('ASSEMBLY_QC',['white'])
    for leaf,night in [('MAP_CLEAR_DAY',False),('MAP_CLEAR_NIGHT',True),('MAP_HAZY_NOON',False)]:
        session=leaf.lower();outdoor_start(['white'],night=night)
        emit('MAP_CONDITION',['white'],condition=leaf)
        emit('MAP_LOG',['white'],duration_s=3600,baseline_included=True,sensor_ids=['TC_W']+['TC_MAP_%d'%i for i in range(1,7)])
        emit('MAP_SUMMARY',condition=leaf);close_session(['white'],end_ambient=leaf=='MAP_HAZY_NOON')
    session='campaign_closeout'
    emit('COMPARE')
    for pid in list(states):
        emit('STOP_SAFE',[pid],station=states[pid]['location']);emit('UNMOUNT',[pid],station=states[pid]['location']);emit('ARCHIVE',[pid])
    emit('RESET');emit('REPORT')
    return {'schema_version':'sciencegym.directional_cooling.v3','record_kind':'symbolic_reference_plan_not_execution',
            'input':order,'occurrences':events,'expected_final_state':states,
            'counts':{'operation_definitions_used':len({e['operation_id'] for e in events}),'planned_occurrences':len(events),'physical_attempts':0,'physical_successes':0},
            'plan_limitations':['Transport is bound for registered payloads; tool and fixture micro-transfers still require robot-level binding','Tracking iterations are overlapping obligations, not a timed continuous controller','The plan checker does not validate contact mechanics, optical processing or scientific observations']}

def verify_plan(plan):
    require(plan['record_kind']=='symbolic_reference_plan_not_execution','execution claim in symbolic plan')
    states=initial_states();ids=set();branches=set();seen=set()
    ops={o['id']:o for o in read('operations')['operations']}
    mounted={};references={};summaries=set()
    covered=set();opened=set();lid_session=None
    lid_roots=next(i['device_roots'] for i in read('interaction_contracts')['interfaces'] if i['id']=='metal_lids')
    lid_stands={r+'__baseline_lid':r+'__lid_stand' for r in lid_roots.values()}
    lid_supports=lid_stands.copy()
    air_support=AIR_GRIP
    ambient_active=False
    weather_ready=False
    prepared_blanks=set()
    coat_next={pid:0 for pid in ('white','black','W_white','W_black')}
    tube_state={'white':'fabricated','black':'fabricated'}
    method=plan['input'].get('pike_method','substitution')
    require(method in ('substitution','Taylor'),'unknown PIKE background method')
    repeats=plan['input']['optical_repeats']
    require(type(repeats) is int and repeats>0,'empty or invalid optical repeat count')
    expected={
        'OPT_HEMISPHERICAL':{(wid,station,r) for wid in
            ('W_white','W_black','W_aluminum','W_nanoporous_PE','W_LDPE')
            for station in SPHERE_STATIONS for r in range(repeats)},
        'OPT_ANGULAR':{(wid,a,p,r) for wid in ANGULAR_WITNESSES for a in ANGLES_DEG
            for p in ('s','p') for r in range(repeats)}}
    acquired={branch:set() for branch in expected}
    for event in plan['occurrences']:
        require(event['id'] not in ids,'duplicate occurrence');ids.add(event['id'])
        oid=event['operation_id'];branches.add(event['branch_id']);seen.add(oid)
        require(oid in ops,'unknown operation')
        require(event.get('required_step_ids')==required_steps(ops[oid],event['payload_ids']), 'omitted, duplicated or reordered step obligations')
        require(event.get('required_iteration_contracts')==ops[oid].get('iteration_contracts',[]), 'missing or changed manual iteration scope')
        require(event.get('attempts')==[],'plan includes fabricated attempts')
        if oid in PE_STEPS and oid!='RESET':
            payload=event['payload_ids']
            require(len(payload)==1 and payload[0] in tube_state,'identify one PE tube')
            color=payload[0]
            require(event.get('pe_slot')==pe_slot(color),'wrong tube, wrap or staging locator')
            for _,action in PE_STEPS[oid]:
                prior='fabricated' if oid=='LAYOUT' else ('installed' if action=='stage' else 'staged')
                require(tube_state[color]==prior,'PE tube not at the required support')
                tube_state[color]='staged' if action=='stage' else 'installed'
        else:
            require('pe_slot' not in event,'unexpected use of the cut tube rack')
        if oid=='RESET':
            require(all(v=='installed' for v in tube_state.values()),'staged PE tube unaccounted for')
        if oid=='ENV_SETUP':
            require(event.get('weather') in ('connect_or_inspect','inspect'), 'missing weather station setup')
            weather_ready=True
        if oid=='ENV_LOG':
            wx=event.get('weather',{})
            require(weather_ready and isinstance(wx,dict) and wx.get('logger')=='WEATHER'
                    and wx.get('cadence_s')==300 and sorted(wx.get('channels',[]))==sorted(WEATHER_CHANNELS),
                    'missing independent five-minute weather record')
        # The air probe belongs to a separate stream. Ordinary sample shutdown
        # and removal leave this stream and its support untouched.
        if oid in ('ENV_SETUP','ENV_LOG') or 'ambient' in event:
            air=event.get('ambient',{})
            require(event['station_id']=='WS_OUTDOOR' and air.get('probe')=='AMB_RTD',
                    'outdoor stream requires the P-L air probe')
            action=air.get('action')
            if oid=='ENV_SETUP' and action=='install':
                require(not ambient_active and air_support==AIR_GRIP
                        and air.get('supports')==[AIR_GRIP,AIR_FORK],'invalid air probe installation')
                air_support=AIR_FORK
            elif oid=='UNMOUNT' and action=='remove':
                require(not ambient_active and air_support==AIR_FORK
                        and air.get('supports')==[AIR_FORK,AIR_GRIP],'air probe still active or lacks handover')
                air_support=AIR_GRIP
            else:
                require(air_support==AIR_FORK and 'supports' not in air,'air probe not retained on its fork')
                if oid=='ENV_LOG' and action=='log':
                    require(air==ambient_action('log'),'P-L channel requires its own unresolved readout and timing')
                    ambient_active=True
                elif oid=='STOP_SAFE' and action=='stop' and ambient_active:
                    ambient_active=False
                else:
                    require(oid=='ENV_SETUP' and action=='inspect','incorrect air probe operation')
        if oid in ('LID_BASELINE','STAG_LOG','PID_STEP','MAP_LOG'):
            require(ambient_active,'outdoor measurement lacks a live ambient stream')
        if oid in ('LID_BASELINE','LID_REMOVE','STAG_LOG','MAP_LOG','POWER_BASELINE'):
            session=(event['branch_id'],event['session_id'])
            devices={'white'} if session[0].startswith('MAP_') else {'white','black'}
            payloads=event['payload_ids']
            require(len(payloads)==len(devices) and set(payloads)==devices and event['station_id']=='WS_OUTDOOR',
                    'wrong covered device allocation')
            if oid in ('LID_BASELINE','LID_REMOVE'):
                moves=event.get('lid_transfers',[])
                require(len(moves)==len(devices) and {m.get('device') for m in moves}==devices,
                        'each active device needs its own lid')
                for move in moves:
                    device=move['device']
                    lid=lid_roots[device]+'__baseline_lid'
                    destination=lid_stands[lid] if oid=='LID_REMOVE' else device+':aperture'
                    require(move.get('lid')==lid and move.get('from_support')==lid_supports[lid]
                            and move.get('to_support')==destination and lid_supports[lid]!=destination,
                            'wrong lid, origin or destination support')
                    lid_supports[lid]=destination
                if oid=='LID_BASELINE':
                    require(not covered and session[1] and event.get('within_session_interval')==session[1],
                            'baseline must start from supported lids in this session')
                    require(event.get('timing_basis')==lid_basis(session[0]),'incorrect lid timing provenance')
                    duration=event.get('duration_s')
                    require(type(duration) in (float,int) and math.isfinite(duration) and duration>0,
                            'missing covered duration')
                    if session[0] in ('TRACKED_STAGNATION','FIXED_LDPE'):
                        require(duration==300,'stagnation requires the first five minutes covered')
                    covered=devices
                    lid_session=session
                else:
                    require(lid_session==session and covered==devices,'removing a lid not on this device in this session')
                    covered=set()
                    opened.add(session)
            else:
                require(not covered and session in opened,'missing covered interval or lids not returned')
        if covered and oid in ('MOVE','UNMOUNT','STOP_SAFE'):
            require(covered.isdisjoint(event['payload_ids']),'covered device moved or session ended before lid removal')
        if oid=='WITNESS_PREP':
            require(set(event['witness_ids'])==set(WITNESS_LOTS) and
                    event.get('stock_boxes')=={w:witness_stock(w) for w in WITNESS_LOTS},
                    'missing, shared or misallocated witness stock')
            for wid in event['witness_ids']:
                require(wid not in states,'witness identity reused')
                require(event.get('parent_material_lots',{}).get(wid),'missing witness material parents')
                lots=event['parent_material_lots'][wid]
                require(wid in WITNESS_LOTS and sorted(lots)==sorted(WITNESS_LOTS[wid]),
                        'witness material or paint lot mismatch')
                states[wid]=witness_state(wid,lots)
        if oid in ('FAB_UNLOAD','WITNESS_CUT'):
            for pid in event['payload_ids']:
                if pid in coat_next:
                    require((oid=='WITNESS_CUT')==pid.startswith('W_'),'wrong blank preparation route')
                    prepared_blanks.add(pid)
        if oid in COAT_PHASES:
            targets=event['payload_ids']
            require(len(targets)==1 and targets[0] in coat_next,'unknown coating target')
            pid=targets[0]
            require(pid in prepared_blanks,'missing preparation of this coating blank')
            require(coat_next[pid]==COAT_PHASES.index(oid),'missing coating support, application or release')
            require(event.get('coating')==coating_job(pid),'wrong can, finish, blank or backing for coating')
            if oid=='COAT_RUN':
                require(event.get('coat_iterations')==layer_plan(pid),'three distinct layers on the assigned face required')
            coat_next[pid]+=1
        station=event['station_id']
        payload=tuple(event.get('payload_ids',[]))
        pike=pike_configuration(event,method)
        require(event.get('pike')==pike,'wrong PIKE target, port, method or selector')
        if oid in WITNESS_STEPS:
            require(all(p in states for p in payload),'unknown support payload')
            bound={k:event[k] for k in ('stock_box','witness_holder','bare_blank') if k in event}
            require(bound==witness_binding(oid,payload,states),'wrong optical carrier or preparation state')
            if oid in ('OPT_MOUNT','ANGLE_MOUNT'):
                require(len(payload)==1 and states[payload[0]].get('specimen_ready')
                        and (oid!='ANGLE_MOUNT' or payload[0] in ANGULAR_WITNESSES),
                        'optical mount requires the prepared specimen for this accessory')
        if oid=='WITNESS_CUT':
            require(len(payload)==1 and payload[0] in WITNESS_LOTS and station=='WS_FAB',
                    'cut one allocated witness at the fabrication station')
        if oid=='MOVE':
            require(not any(p in payload for p,_ in mounted.values()),'moving a mounted witness')
            require(len(payload)==1 and event.get('transfer_support')==carrier_roles(states,payload)[payload[0]],
                    'transfer support does not match preparation state or specimen')
        if oid=='UNMOUNT':
            require(payload and event.get('support_roles')==carrier_roles(states,payload),
                    'unmount requires the correct support for each payload')
        if oid in ('OPT_MOUNT','ANGLE_MOUNT','OPT_REFERENCE','ANGLE_REFERENCE','OPT_SCAN','ANGLE_SCAN'):
            angular=oid.startswith('ANGLE_')
            branch='OPT_ANGULAR' if angular else 'OPT_HEMISPHERICAL'
            require(event['branch_id']==branch and station in SPHERE_STATIONS,'incorrect optical branch or station')
            config=event.get('configuration_id')
            require(isinstance(config,str) and config,'unidentified optical configuration')
            setup=(branch,config)
            if angular:
                require(station=='WS_FTIR','angular fixture requires FTIR')
                setup+=(event.get('angle_deg'),event.get('polarization'))
            if oid.endswith('_MOUNT'):
                require(len(payload)==1 and station not in mounted,'invalid optical mount or occupied station')
                if pike and method=='substitution':
                    require(references.get(station)==setup,'acquire gold background before substituting the specimen')
                mounted[station]=(payload[0],setup)
                if references.get(station)!=setup:
                    references.pop(station,None)
            elif oid=='ANGLE_REFERENCE':
                require(len(payload)==1 and mounted.get(station)==(payload[0],setup),
                        'angular substitution must restore the same witness and setup')
                references[station]=setup
            elif oid=='OPT_REFERENCE':
                if pike and method=='Taylor':
                    require(mounted.get(station)==(payload[0],setup),'Taylor background requires the same mounted witness')
                elif pike:
                    require(station not in mounted,'remove the specimen before placing gold on the port')
                require(event.get('instrument')==SPHERE_STATIONS[station] and (station not in mounted or mounted[station][1]==setup),
                        'sphere reference differs from instrument or mounted setup')
                references[station]=setup
            else:
                require(len(payload)==1 and mounted.get(station)==(payload[0],setup),'scan differs from mounted witness or optical setup')
                require(references.get(station)==setup and event.get('reference_configuration_id')==config,
                        'missing or stale optical reference')
                key=(payload[0],)+(setup[2:] if angular else (station,))+(event.get('repeat_index'),)
                require(key in expected[branch] and key not in acquired[branch],'unknown or duplicate optical condition')
                acquired[branch].add(key)
        if oid=='OPT_UNLOAD':
            require(station in mounted and payload==(mounted[station][0],),'unload differs from mounted witness')
            require(event['branch_id']==mounted[station][1][0],'wrong optical removal interface')
            if pike and method=='Taylor':references.pop(station,None)
            del mounted[station]
        if oid=='OPT_SUMMARY':
            branch=event['branch_id']
            require(branch in expected and acquired[branch]==expected[branch],'summary lacks its reference-linked scans')
            if branch=='OPT_ANGULAR':
                require(event.get('emissivity_window_um')==[8,13],'incorrect atmospheric window in micrometres')
                require(event.get('average_polarizations') in (['s','p'],['p','s']),'both polarizations required')
                groups=event.get('angular_groups',[])
                keys={(g['witness_id'],g['angle_deg']) for g in groups}
                require(len(keys)==len(groups) and keys=={k[:2] for k in acquired[branch]},
                        'angular summary must keep each witness and angle separate')
            summaries.add(branch)
        transition(states,event)
    require(branches=={b['id'] for b in read('branches')['branches']},'missing selected physical branch')
    require(seen=={o['id'] for o in read('operations')['operations']},'operation omitted from walkthrough')
    require(not mounted,'optical station still occupied')
    require(not covered and lid_supports==lid_stands,'lid left off its stand')
    require(not ambient_active and air_support==AIR_GRIP,'ambient stream not stopped or air probe not retrieved')
    require(summaries==set(acquired),'missing optical summary')
    require(all(n==len(COAT_PHASES) for n in coat_next.values()),'incomplete emitter or witness coating plan')
    maps=[e['branch_id'] for e in plan['occurrences'] if e['operation_id']=='MAP_LOG']
    require(sorted(maps)==sorted(['MAP_CLEAR_DAY','MAP_CLEAR_NIGHT','MAP_HAZY_NOON']),'missing or duplicated map condition')
    plateaus=[e for e in plan['occurrences'] if e['operation_id']=='PID_STEP']
    require([e['target_K_relative_ambient'] for e in plateaus]==plan['input']['pid_targets_K_relative_ambient'],'missing or reordered PID plateau')
    require(all(set(e['payload_ids'])=={'white','black'} and len(set(e['independent_controller_ids']))==2 for e in plateaus),'paired power requires separate controllers')
    require(states==plan['expected_final_state'],'final state differs from replay')
    require(all(not s['heater_output'] and s['supported'] and s['location']=='WS_ARCHIVE' for s in states.values()),'incomplete closeout')
    return {'passed':True,'kind':'symbolic_checks_only','planned_occurrences':len(ids),'physical_successes':0}

if __name__=='__main__':
    p=compile_reference(fixture());result=verify_plan(p)
    (HERE/'reference_plan.json').write_text(json.dumps(p,indent=2)+'\n')
    print(json.dumps(result))
