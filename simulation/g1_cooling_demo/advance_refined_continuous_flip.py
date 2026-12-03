"""Execute the original-start continuous turn only after its loaded prerequisite passes.

The initialized turn's qualification is a prerequisite, never a spliced state
or transferred route success. The new trial starts from the original tool-area
initial state, then runs separate controller/native/motor reviews and rendering.
The component ends in retained hover and cannot complete the experiment.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['stage','turn','turn_delivery','prepared','launch_review','outcome_review',
                 'handoff_review','station','corridor','tool','stroke','request','run','output']:p.add_argument(name,type=Path)
    a=p.parse_args();args={key:value.resolve() for key,value in vars(a).items()}
    stage=args['stage'];out=args['output'];out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    manifest_path=stage.parents[1]/'source_manifest.json';manifest=json.loads(manifest_path.read_text())
    prepared=json.loads((args['prepared']/'contract.json').read_text())
    launch=json.loads(args['launch_review'].read_text());outcome=json.loads(args['outcome_review'].read_text())
    assert launch['passed'] and launch['source_contract_sha256']==sha(args['prepared']/'contract.json')
    assert outcome['passed'] and outcome['source_sha256']['retained_flip_outcome.py']==sha(stage/'retained_flip_outcome.py')
    assert prepared['actor_module']=='active_pickup_flip_actor'
    response_s=float(prepared['sample_tip_contact_revision']['time_constant_s'])
    turn_contract=json.loads((args['turn']/'contract.json').read_text())
    handoff=json.loads(args['handoff_review'].read_text())
    assert handoff['passed'] and handoff['active_suffix_routing_checked']
    for name,digest in handoff['source_sha256'].items():assert sha(stage/name)==digest,name
    assert turn_contract['visual_refinement'] and turn_contract['additional_final_crouch_m']==.005
    assert prepared['retained_observed_flip_contract']['visual_refinement']['additional_final_crouch_m']==.005
    parent=Path(turn_contract['source_run']);parent_contract=json.loads((parent/'contract.json').read_text())
    assert turn_contract['source_contract_sha256']==sha(parent/'contract.json')
    assert turn_contract['world_sha256']==parent_contract['world_sha256']==sha(parent/'world.xml')
    turn_revision=parent_contract.get('terminal_contact_response_revision')
    if turn_revision is not None:
        assert response_s==turn_revision['time_constant_s']
    elif response_s!=.0002:
        raise ValueError('A revised continuous contact model needs the matching declared prerequisite')
    recipe=json.loads(args['request'].read_text())['sample_approach']['observed_flip']
    assert recipe==prepared['retained_observed_flip_contract']['request']==json.loads((args['turn']/'recipe.json').read_text())
    immutable={str(path):sha(path) for path in [manifest_path,args['request'],args['launch_review'],args['outcome_review'],args['handoff_review'],args['prepared']/'contract.json']}
    record=dict(scope=__doc__,status='waiting_for_loaded_turn_reviews',run=str(args['run']),
        prerequisite_run=str(args['turn']),prerequisite_delivery=str(args['turn_delivery']),
        prepared_contract_sha256=sha(args['prepared']/'contract.json'),source_stage=str(stage),
        declared_tip_response_time_s=response_s,
        inputs_sha256=immutable,commands=[],native_state_initialization_from_prerequisite=False,
        source_success_transferred=False,placement_qualified=False,complete_demo_qualified=False)
    def save():(out/'pipeline.json').write_text(json.dumps(record,indent=2)+'\n')
    def validate():
        for path,digest in immutable.items():
            if sha(path)!=digest:raise ValueError('Changed prepared input: '+path)
        for name,digest in manifest['selected_sha256'].items():
            if sha(stage/name)!=digest:raise ValueError('Changed isolated-stage source: '+name)
    save()
    try:
        validate()
        while True:
            runtime=args['turn']/'review.json';pipeline=args['turn_delivery']/'pipeline.json'
            if runtime.exists():
                result=json.loads(runtime.read_text());record['prerequisite_runtime_review_sha256']=sha(runtime)
                if not result['passed_runtime_diagnostic']:
                    record.update(status='not_started_prerequisite_failed',failure=result['failure']);save();return
            if pipeline.exists():
                status=json.loads(pipeline.read_text())
                record['prerequisite_status']=status['status'];save()
                if status['status']=='verified_initialized_turn':break
                if status['status'] in {'reviewed_failure','verifier_source_changed','runtime_exited_without_review'}:
                    record.update(status='not_started_prerequisite_failed',failure=status.get('failure',status['status']));save();return
            time.sleep(5.)
        runtime=json.loads((args['turn']/'review.json').read_text())
        physics=json.loads((args['turn']/'physical_review.json').read_text())
        controller=json.loads((args['turn_delivery']/'controller_replay/review.json').read_text())
        assert physics['passed'] and controller['passed']
        assert physics['source_trace_sha256']==runtime['trace_sha256']==sha(args['turn']/'trace.npz')
        assert physics['source_review_sha256']==sha(args['turn']/'review.json')
        record['prerequisite_reviews']={name:sha(path) for name,path in [
            ('physics',args['turn']/'physical_review.json'),('controller',args['turn_delivery']/'controller_replay/review.json')]}
        validate();record['status']='continuous_original_start_execution';save()
        command=[sys.executable,str(stage/'run_flat_sample_chain.py'),*[str(args[name]) for name in
            ['station','corridor','tool','stroke','request','run']],'--tip-response-time',str(response_s)]
        item=dict(stage='runtime',argv=command);record['commands'].append(item);save()
        with (out/'runtime.log').open('w') as log:
            process=subprocess.Popen(command,cwd=stage,stdout=log,stderr=subprocess.STDOUT)
            item['pid']=process.pid;save();item['exit_code']=process.wait()
        save();validate();record['status']='independent_checks_and_render';save()
        command=[sys.executable,str(stage/'postprocess_pickup_transport.py'),str(args['run']),str(out/'delivery')]
        item=dict(stage='postprocess',argv=command);record['commands'].append(item);save()
        with (out/'postprocess.log').open('w') as log:item['exit_code']=subprocess.run(command,cwd=stage,stdout=log,stderr=subprocess.STDOUT).returncode
        record['status']='verified_retained_hover_component' if item['exit_code']==0 else 'continuous_trial_or_review_failed'
        save()
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise


if __name__=='__main__':main()
