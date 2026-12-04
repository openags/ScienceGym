"""Validate the paper-linked task definition, without physical execution credit."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil

from device_contact_scope import sha

ROOT=Path(__file__).resolve().parents[2]


def check(path):
    c=json.loads(path.read_text());errors=[]
    def require(condition,label):
        if not condition:errors.append(label)
    require(c['source_inventory_sha256']==sha(ROOT/'tasks/directional_cooling_operations_v3/source_inventory.json'),'source inventory changed')
    require(c['provenance_sha256']==sha(ROOT/'tasks/directional_cooling_operations_v3/provenance.json'),'paper provenance changed')
    actions=[a for s in c['stages'] for a in s['actions']]
    require(len(actions)==len({a['id'] for a in actions}),'duplicate action identity')
    states=deepcopy(c['expected_initial_states']);previous=None
    for a in actions:
        name=a['id'];require(a['requires_previous']==previous,name+': broken ordering')
        require(set(a['objects'])<=set(c['objects']),name+': unknown object')
        require(bool(a['evidence']) and set(a['evidence'])<=set(c['sources']),name+': missing source')
        require(bool(a['reconstruction']) and 'inferred' in a['reconstruction'],name+': inference not declared')
        require(not a['effects_write_plant_state'],name+': task effects may not mutate physics')
        for obj,fields in a['required_object_states'].items():
            require(obj in states and all(states[obj].get(k)==v for k,v in fields.items()),name+': inconsistent precondition '+obj)
        for obj,fields in a['expected_observed_effects'].items():
            require(obj in states,name+': effect has unknown object')
            if obj in states:states[obj].update(fields)
        for obj,fields in states.items():
            if fields.get('support'):
                require(fields['support'] in c['supports'],name+': undeclared support '+obj)
            if fields.get('holder'):
                require(fields['holder'] in c['objects'] or fields['holder']=='robot.right_hand',name+': unknown holder '+obj)
            require(not(fields.get('support') and fields.get('holder')),name+': ambiguous steady-state holder/support '+obj)
        previous=name
    require(states==c['expected_final_states'],'final state differs from chain effects')
    require(states['optical_witness_white']['support']=='ftir_support' and not states['optical_witness_white']['mounted'],'sample final support')
    require(states['pike_reference']['protected_by']=='pike_reference_cap','reference final protection')
    require(states['tweezer']['support']=='tool_tray' and states['nicolet_cover']['closed'],'tool/cover cleanup')
    require(states['nicolet']['sample_completed'] and states['robot']['clear_of_instrument'],'sample/exit final state')
    require(c['first_demo_acceptance']['independent_successful_starts_required']==2,'repetition requirement')
    require(c['device_process']['console_completion_is_task_success'] is False,'console acknowledgement cannot qualify physical procedure')
    require(not c['continuous_execution_qualified'] and c['first_demo_acceptance']['complete_runs_passed']==0,'unearned execution claim')
    return dict(passed=not errors,errors=errors,stages=len(c['stages']),actions=len(actions),
        supports=len(c['supports']),contract_sha256=sha(path),checker_sha256=sha(__file__),
        scope='Definition consistency only; no sensor, physical manipulation or completed mission credit',
        continuous_execution_qualified=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    result=check(ROOT/'tasks/directional_cooling_demo_v1/measurement_contract.json')
    shutil.copyfile(__file__,args.output/Path(__file__).name)
    shutil.copyfile(ROOT/'tasks/directional_cooling_demo_v1/measurement_contract.json',args.output/'measurement_contract.json')
    shutil.copyfile(Path(__file__).with_name('build_measurement_contract.py'),args.output/'build_measurement_contract.py')
    (args.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result));raise SystemExit(0 if result['passed'] else 1)
