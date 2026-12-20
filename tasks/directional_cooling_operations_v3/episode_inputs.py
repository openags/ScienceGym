"""Load explicit simulation selections without turning them into evidence."""
from pathlib import Path
from planner import ANGLES_DEG, STOCK_LOT_KEYS
import copy
import hashlib
import json
import math

HERE=Path(__file__).resolve().parent

class InputError(ValueError):pass

def require(value,message):
    if not value:raise InputError(message)

def validate(profile):
    require(profile.get('schema_version')=='sciencegym.selected_reconstruction.v1','Unknown input schema')
    require(profile.get('hardware_qualified') is False,'Selected simulation inputs are not hardware qualification')
    require(profile.get('whole_paper_physics_validated') is False,'Input cards cannot certify execution')
    require(profile.get('inferred_values_are_source_facts') is False,'Inferences must remain distinct from source facts')
    contract=json.loads((HERE/'episode_input_contract.json').read_bytes())
    required={c['id']:set(c['required_fields']) for c in contract['cards']}
    cards=profile.get('cards',{});require(set(cards)==set(required),'Missing or unknown input card')
    def finite(value,path):
        if isinstance(value,float):require(math.isfinite(value),'Nonfinite value: '+path)
        elif isinstance(value,dict):
            for k,v in value.items():finite(v,path+'.'+k)
        elif isinstance(value,list):
            for i,v in enumerate(value):finite(v,path+'.'+str(i))
    for name,fields in required.items():
        require(set(cards[name])==fields,'Card fields differ from contract: '+name)
        for field,row in cards[name].items():
            label=name+'.'+field
            require(isinstance(row,dict) and row.get('value') is not None,'Missing selected value: '+label)
            require(row.get('origin') in {'source','inferred_selection'},'Unknown provenance: '+label)
            require(bool(row.get('rationale')),'Missing rationale: '+label)
            if row['origin']=='source':require(bool(row.get('source_locator')),'Source fact needs a locator: '+label)
            else:require(row.get('source_locator') is None,'Inferred selection mislabeled with a source locator: '+label)
            require(row.get('status')=='selected_for_simulation' and row.get('hardware_qualified') is False,'Input qualification claim: '+label)
            finite(row['value'],label)
    values={name:{key:copy.deepcopy(row['value']) for key,row in entries.items()} for name,entries in cards.items()}
    channel=values['calibration_card']['probe_to_channel_map']
    require(set(channel)=={'TC_W','TC_B',*['TC_MAP_'+str(i) for i in range(1,7)]},'Missing probe channel')
    require(set(channel.values())==set(range(8)),'Duplicate or invalid DAQ channel')
    require(values['acquisition_card']['channel_map']==channel,'Acquisition and calibration channel identities differ')
    optical=values['optical_card']
    require(optical['spectral_windows']['FTIR_um']==[2.5,25],
            'The selected FTIR scan covers 2.5 to 25 um, distinct from the 8 to 13 um summary')
    reference=optical['reference']
    require(reference['FTIR']=='diffuse gold reference' and reference['FTIR_method'] in ('substitution','Taylor'),
            'Use the PIKE gold standard for substitution or the Taylor selector sequence')
    mount=optical['sample_mount']
    require(mount['instrument_fit_verified'] is False and mount['port_diameter_m']==
            {'PIKE_IntegratIR':.018,'Cary_DRA2500':None,'angular_accessories':None},
            'Only the PIKE sphere port has an assigned diameter')
    lots=values['allocation_card']['lots']
    stock_lots=[lots.get(k) for k in STOCK_LOT_KEYS.values()]
    require(all(stock_lots) and len(set(stock_lots))==len(stock_lots),'Missing or cross-material witness stock lot')
    require(mount['stock_xy_m']==[.040,.040] and mount['stock_protected_diameter_m']==mount['coupon_diameter_m']
            and abs((min(mount['stock_xy_m'])-mount['coupon_diameter_m'])/2-mount['cut_margin_m'])<1e-9,
            'Selected stock must retain the full cut profile and nominal edge allowance')
    specs=mount['specimens']
    require(set(specs)=={'W_white','W_black','W_aluminum','W_nanoporous_PE','W_LDPE'}
            and mount['protected_diameter_m']==.018<mount['holder_aperture_m']<mount['coupon_diameter_m']==.025,
            'Check witness identity, protected region and carrier aperture')
    for wid,thickness in [('W_nanoporous_PE',.000016),('W_LDPE',.000050)]:
        spec=specs[wid]
        require(spec['layers']==2 and spec['sheet_m']==thickness and spec['spacer_m']==.0064,
                'Check both sheets and witness spacer for '+wid)
    for color in ('white','black'):
        spec=specs['W_'+color]
        require(spec['substrate']=='copper' and spec['finish']=='flat '+color and spec['coats']==3,
                'Check witness substrate and finish')
    require(specs['W_aluminum']['substrate']=='polished aluminum' and specs['W_aluminum']['coats']==0,
            'Reflector witness must stay unpainted')
    angles=optical['angles']
    require(isinstance(angles,list) and all(type(a) in (int,float) for a in angles)
            and set(angles)==set(ANGLES_DEG),'The complete optical card needs all reported incidence angles')
    require(optical['polarizations'] in (['s','p'],['p','s']),
            'Specify s and p relative to the plane of incidence, not mechanical dial settings')
    fabrication=values['fabrication_card']
    emitter=fabrication['part_manifest']['copper_emitter']
    require(emitter['coat_count']==fabrication['coating_cure']['coat_count']==3
            and set(emitter['coat_options'])=={'flat_white','flat_black'},
            'Emitter and coating card must preserve three flat white or flat black coats')
    geometry=fabrication['actual_dimensions']
    require(geometry['RTD_bore_mm']>6.35,'Commercial RTD cannot fit the selected bore')
    require(abs(geometry['heater_diameter_mm']-50.8)<1e-8,'Commercial heater was silently resized')
    unresolved=values['geometry_card']['selected_geometry_and_unresolved_conflict_record']
    mount=values['heater_card']['mount_receipt']
    require(unresolved['heater_overhang_radial_m']==.0004 and mount.get('fit') is False
            and mount.get('receipt') is None,'Unsupported heater rim cannot supply an installation receipt')
    bath=values['calibration_card']['bath_fluid_and_fill_range']
    require(bath.get('fill_reference')=='selected reservoir floor','Bath fill depth needs a physical datum')
    depth=bath['selected_reservoir_depth_m'];below=bath['manufacturer_below_rim_m'];water=bath['fill_depth_m']
    require(len(below)==2 and below==[.022,.057] and depth==.200,'Selected A25/AC150 dimensions differ from the declared manual revision')
    require(len(water)==2 and all(abs(a-b)<1e-9 for a,b in zip(water,[depth-below[1],depth-below[0]])),
            'Bath fill range contradicts the manufacturer below-rim limits')
    require(water[0]<=bath['selected_nominal_depth_m']<=water[1],'Nominal bath level lies outside the selected operating range')
    cal=values['calibration_card']
    drawing=cal['copper_block_hole_drawing']
    holes=drawing['positions_xy_m']
    require(set(holes)=={'REF_RTD',*channel} and cal['probe_to_hole_map']=={p:p for p in holes},
            'Each probe needs its own identified bore')
    require(drawing['block_m']==[.08]*3 and geometry['copper_block_mm']==[80]*3
            and drawing['RTD_bore_m']*1000==geometry['RTD_bore_mm']==6.6
            and drawing['RTD_depth_m']*1000==geometry['RTD_bore_depth_mm']==78,
            'Calibration stock and drilled block drawing disagree')
    insert=drawing['RTD_insert_m']
    require(drawing['RTD_sheath_m']==.0762 and 0<insert<drawing['RTD_depth_m']
            and abs(insert+drawing['RTD_spacer_m']-drawing['RTD_sheath_m'])<1e-9,
            'P-M insertion must clear the bore floor and match the selected stop')
    top=bath['basket_top_above_floor_m']+drawing['block_m'][2]
    require(bath['level_condition']=='basket_block_and_probes_installed'
            and top<bath['selected_nominal_depth_m']<top+drawing['RTD_spacer_m']
            and bath['electrical_terminals_above_fluid_m_min']>=.03,
            'Check the loaded water level against block top, dry thread shoulder and separate terminal requirement')
    require(values['manipulation_card']['bounded_recovery_policy']['max_retries']>=0,'Negative retry limit')
    return values

def load(path=None,include_solar=True):
    path=Path(path or HERE/'selected_reconstruction.json');profile=json.loads(path.read_bytes());values=validate(profile)
    packet=dict(record_kind='selected_simulation_inputs_not_observations',profile_id=profile['id'],
        profile_sha256=hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest(),selected_parameter_cards=values,
        provenance=copy.deepcopy(profile['cards']),physical_success_receipts=[],hardware_qualified=False)
    if include_solar:
        solar_path=HERE/'selected_solar_path.json';solar=json.loads(solar_path.read_bytes())
        require(solar['inputs_sha256']['selected_reconstruction.json']==packet['profile_sha256'],'Solar path uses stale selected inputs')
        require(solar['geometry_checks']['passed'],'Selected track fails geometric shadow checks')
        require(solar['physical_tracking_validated'] is False,'Planning artifact cannot claim physical tracking')
        packet['selected_solar_path']=solar
    return packet

if __name__=='__main__':
    result=load();print(json.dumps(dict(profile=result['profile_id'],cards=len(result['selected_parameter_cards']),
        fields=sum(map(len,result['selected_parameter_cards'].values())),solar_commands=result['selected_solar_path']['command_count'],
        hardware_qualified=False,physical_success_receipts=0),indent=2))
