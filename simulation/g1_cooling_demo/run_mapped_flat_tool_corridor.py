"""Re-run the failed corridor with a declared equipment map and planned entry.

The original plant, initial q/v, tool grip, contact numerics and limits are
retained. Public-map changes and online entry planning require fresh evidence;
no successful prior component is treated as this route's qualification.
"""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha
from run_tool_grasp import run


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['source','station','arguments','equipment_map','tool_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
    source=a.source.resolve();out=a.output.resolve();equipment=a.equipment_map.resolve()
    c=json.loads((source/'contract.json').read_text());prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    assert c['model_sha256']==sha(source/'world.xml') and c['controller_prior_sha256']==sha(source/'policy_source/tool_prior.json')
    map_review=json.loads((equipment/'review.json').read_text())
    assert map_review['passed'] and map_review['public_input_sha256']==sha(source/'controller_model/world.xml')
    assert map_review['world_sha256']==sha(equipment/'world.xml')
    tc=json.loads((a.tool_run/'contract.json').read_text());tr=json.loads((a.tool_run/'result.json').read_text())
    assert tr['failure'] is None and tr['contract_sha256']==sha(a.tool_run/'contract.json')
    component_reviews={}
    for name in ['physical_review.json','controller_replay.json','source_limit_review.json']:
        review=json.loads((a.tool_run/name).read_text());assert review['passed'];component_reviews[name]=sha(a.tool_run/name)
    assert tc['station_contract_sha256']==sha(a.station/'contract.json')==c['station_contract_sha256']
    kwargs=json.loads(a.arguments.read_text());inputs=out.with_name(out.name+'_inputs');inputs.mkdir(parents=True,exist_ok=False)
    (inputs/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    def save(name,value):
        path=inputs/(name+'.json');path.write_text(json.dumps(value,indent=2)+'\n');return path
    goal=json.loads(Path(kwargs['carrying_station_goal']).read_text())
    assert goal==prior['carrying_station_arrival'];goal['prepare_carried_arm_entry']=True
    kwargs['carrying_station_goal']=save('arrival',goal)
    stance=json.loads(Path(kwargs['carrying_station_stand']).read_text())
    assert stance==prior['carrying_station_stand']
    assembly=stance['source_assembly'];assert assembly['public_model_sha256']==map_review['public_input_sha256']
    assembly['previous_public_model_sha256']=assembly['public_model_sha256']
    assembly['public_model_sha256']=map_review['world_sha256']
    assembly['public_static_map_manifest_sha256']=sha(equipment/'review.json')
    assembly['rebinding_basis']='The declared static map preserves the original robot joints, body inertias and unchanged source robot XML; only fixed equipment is added.'
    kwargs['carrying_station_stand']=save('stance',stance)
    kwargs['public_static_equipment_map']=equipment
    save('selected_arguments',{k:str(v) if isinstance(v,Path) else v for k,v in kwargs.items()})
    result=run(a.station,out,prepare_only=a.prepare_only,**kwargs)
    actual=json.loads((out/'contract.json').read_text());ap=json.loads((out/'policy_source/tool_prior.json').read_text())
    old=dict(prior);new=json.loads(json.dumps(ap))
    new['carrying_station_arrival'].pop('prepare_carried_arm_entry')
    new['carrying_station_stand']['source_assembly']=old['carrying_station_stand']['source_assembly']
    checks=dict(same_plant=actual['model_sha256']==c['model_sha256'],same_initial_positions=actual['initial_qpos']==c['initial_qpos'],
        same_initial_velocities=actual['initial_qvel']==c['initial_qvel'],same_physical_limits=actual['physical_acceptance']==c['physical_acceptance'],
        only_declared_policy_changes=new==old,public_map_bound=actual['public_static_equipment_map']['public_model_sha256']==map_review['world_sha256'],
        fixed_geometry_bound=actual['public_static_equipment_map']['fixed_transforms_checked_against_this_plant'],
        official_motor_count=actual['laboratory_actuation']['robot_motor_count']==43,
        actor_isolation=json.loads((out/'actor_isolation.json').read_text())['passed'])
    report=dict(scope=__doc__,passed_preparation=all(checks.values()),checks=checks,prepared_only=a.prepare_only,
        source_contract_sha256=sha(source/'contract.json'),source_arguments_sha256=sha(a.arguments),
        contract_sha256=sha(out/'contract.json'),equipment_manifest_sha256=sha(equipment/'review.json'),
        prior_tool_component_reviews=component_reviews,source_route_qualification_transferred=False,
        result_sha256=sha(out/('preparation.json' if a.prepare_only else 'result.json')),complete_demo_qualified=False)
    save('preparation_review',report);print(json.dumps(report),flush=True)
    if not all(checks.values()) or (not a.prepare_only and result['failure'] is not None):raise SystemExit(1)


if __name__=='__main__':main()
