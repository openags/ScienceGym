"""Execute and audit supported placement after the retained-turn reviews pass.

Every run uses a frozen source bundle. Passing an initialized turn authorizes
this next initialized diagnostic; neither result provides route continuity.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['turn','turn_delivery','proposal','preparation','load_gate','audit_check','run','output']:
        p.add_argument(name,type=Path)
    a=p.parse_args();args={k:v.resolve() for k,v in vars(a).items()}
    root=Path(__file__).resolve().parent;out=args['output'];out.mkdir(parents=True,exist_ok=False)
    stage_root=out/'source';stage=stage_root/'simulation/g1_cooling_demo';stage.mkdir(parents=True)
    for file in root.glob('*.py'):shutil.copyfile(file,stage/file.name)
    for file in root.iterdir():
        if file.is_dir() and file.name!='__pycache__':(stage/file.name).symlink_to(file,target_is_directory=True)
    for name in ['assets','viewer','docs','tasks']:(stage_root/name).symlink_to(root.parents[1]/name,target_is_directory=True)
    manifest={file.name:sha(file) for file in stage.glob('*.py')}
    (stage_root/'source_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    fixed={str(args[k]):sha(args[k]) for k in ['proposal','preparation','load_gate','audit_check']}
    inputs=out/'public_hold_inputs'
    record=dict(scope=__doc__,status='waiting_for_verified_retained_turn',run=str(args['run']),
        prerequisite_run=str(args['turn']),prerequisite_delivery=str(args['turn_delivery']),
        source_stage=str(stage),source_manifest_sha256=sha(stage_root/'source_manifest.json'),
        inputs_sha256=fixed,commands=[],preceding_continuity_credited=False,complete_demo_qualified=False)
    def save():(out/'pipeline.json').write_text(json.dumps(record,indent=2)+'\n')
    def validate():
        for name,digest in manifest.items():assert sha(stage/name)==digest,name
        for name,digest in fixed.items():assert sha(name)==digest,name
    def execute(name,argv):
        validate();record['status']=name
        command=[sys.executable,str(stage/argv[0]),*[str(v) for v in argv[1:]]]
        item=dict(stage=name,argv=command);record['commands'].append(item);save()
        with (out/(name+'.log')).open('w') as log:
            process=subprocess.Popen(command,cwd=stage,stdout=log,stderr=subprocess.STDOUT)
            item['pid']=process.pid;save();item['exit_code']=process.wait()
        save();return item['exit_code']
    save()
    try:
        while True:
            runtime=args['turn']/'review.json';pipeline=args['turn_delivery']/'pipeline.json'
            if runtime.exists():
                result=json.loads(runtime.read_text());record['prerequisite_runtime_sha256']=sha(runtime)
                if not result['passed_runtime_diagnostic']:
                    record.update(status='not_started_prerequisite_failed',failure=result['failure']);save();return
            if pipeline.exists():
                state=json.loads(pipeline.read_text());record['prerequisite_status']=state['status'];save()
                if state['status']=='verified_initialized_turn':break
                if state['status'] in {'reviewed_failure','verifier_source_changed','runtime_exited_without_review'}:
                    record.update(status='not_started_prerequisite_failed',failure=state.get('failure',state['status']));save();return
            time.sleep(5.)
        c=json.loads((args['turn']/'contract.json').read_text());r=json.loads(runtime.read_text())
        checks=[args['turn']/'physical_review.json',args['turn_delivery']/'controller_replay/review.json']
        for path in checks:
            result=json.loads(path.read_text());assert result['passed']
            assert result['source_contract_sha256']==sha(args['turn']/'contract.json')
            assert result['source_trace_sha256']==r['trace_sha256']==sha(args['turn']/'trace.npz')
            assert result['source_review_sha256']==sha(runtime)
        for name,digest in c['source_sha256'].items():assert sha(stage/name)==digest,name
        record['prerequisite_reviews']={str(path):sha(path) for path in checks};save()
        if execute('public_export',['export_visual_refined_flip_hold.py',args['turn'],inputs])!=0:
            raise RuntimeError('Public retained-hold export failed; placement not started')
        execute('runtime',['probe_observed_support_placement.py',args['turn'],inputs,
            args['proposal'],args['preparation'],args['load_gate'],args['audit_check'],args['run']])
        if not (args['run']/'review.json').exists():raise RuntimeError('Placement exited without a runtime review')
        execute('controller_replay',['replay_observed_support_placement.py',args['run'],out/'controller_replay'])
        execute('native_replay',['verify_observed_support_placement.py',args['run']])
        result=json.loads((args['run']/'review.json').read_text())
        controller=out/'controller_replay/review.json';physics=args['run']/'physical_review.json'
        record.update(runtime_passed=result['passed_runtime_diagnostic'],runtime_failure=result['failure'],
            controller_passed=controller.exists() and json.loads(controller.read_text())['passed'],
            native_passed=physics.exists() and json.loads(physics.read_text())['passed'])
        record['status']=('verified_initialized_placement' if all(record[k] for k in
            ['runtime_passed','controller_passed','native_passed']) else 'reviewed_failure')
        save()
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise


if __name__=='__main__':main()
