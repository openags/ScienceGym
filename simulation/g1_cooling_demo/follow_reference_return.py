"""Gate the reference-station return on actual key and background runs.

A terminal-state return probe is a component diagnostic only. The longer run
then replays its background prefix by native integration and continues the same
plant. Failed prerequisites stop this pipeline and retain all outputs.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    names=['scene','key_source','background_source','robot_model','route',
           'return_probe','continuous_run','replay','video','record']
    for name in names:
        parser.add_argument(name,type=Path)
    parser.add_argument('--recover-reference',action='store_true')
    parser.add_argument('--existing-return-probe',action='store_true',
        help='Reuse an already completed, hash-bound route diagnostic; the full continuation still executes and verifies its own return')
    a=parser.parse_args()
    paths={name:getattr(a,name).resolve() for name in names}
    record=paths['record'];record.mkdir(parents=True,exist_ok=False)
    (record/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    manifest=dict(scope=__doc__,status='waiting_for_actual_key_terminal',commands=[],
        route_sha256=sha(paths['route']),recover_reference=a.recover_reference,qualified_complete_experiment=False)
    def save():
        (record/'pipeline.json').write_text(json.dumps(manifest,indent=2)+'\n')
    def wait_run(folder):
        manifest['status']='waiting_for_'+folder.name;save()
        while not (folder/'review.json').exists():
            if (folder/'interruption.json').exists():raise RuntimeError(folder.name+' was interrupted')
            time.sleep(5.)
        review=json.loads((folder/'review.json').read_text())
        if not review['passed_development_diagnostic']:raise RuntimeError(folder.name+' failed')
        manifest.setdefault('prerequisites',{})[folder.name]=sha(folder/'review.json');save()
    def execute(stage,argv):
        manifest['status']=stage
        item=dict(argv=[sys.executable,*map(str,argv)],source_sha256=sha(HERE/argv[0]))
        manifest['commands'].append(item);save()
        with (record/(stage+'.log')).open('w') as log:
            result=subprocess.run(item['argv'],cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
        item['exit_code']=result.returncode;save()
        if result.returncode:raise RuntimeError(stage+' failed; inspect its retained log')
    save()
    try:
        wait_run(paths['key_source'])
        if a.existing_return_probe:
            probe=paths['return_probe'];pc=json.loads((probe/'contract.json').read_text())
            pr=json.loads((probe/'review.json').read_text())
            assert pr['passed_development_diagnostic']
            assert pr['contract_sha256']==sha(probe/'contract.json') and pr['trace_sha256']==sha(probe/'trace.npz')
            assert pc['world_sha256']==sha(probe/'world.xml')
            assert pc['source_world_sha256']==sha(paths['scene']/'world.xml')
            assert pc['robot_model_sha256']==sha(paths['robot_model'])
            assert pc['station_route']==json.loads(paths['route'].read_text())
            for key,file in [('source_contract_sha256','contract.json'),('source_trace_sha256','trace.npz'),('source_review_sha256','review.json')]:
                assert pc['terminal_state_initialization'][key]==sha(paths['key_source']/file)
            manifest['reused_return_diagnostic']=dict(review_sha256=sha(probe/'review.json'),
                preceding_execution_credited=False,full_continuation_still_required=True);save()
        else:
            execute('return_component',[ 'probe_station_step.py',paths['scene'],
                HERE/'runs/measurement_ftir_background_enter_sequence_01',paths['return_probe'],
                '--terminal-run',paths['key_source'],'--route',paths['route'],'--duration','260'])
        wait_run(paths['background_source'])
        execute('continuous_background_return',['continue_background_return.py',paths['background_source'],
            paths['robot_model'],paths['route'],paths['continuous_run']]+(['--recover-reference'] if a.recover_reference else []))
        execute('independent_replay_and_render',['postprocess_measurement_run.py',paths['continuous_run'],
            paths['replay'],paths['video'],record/'postprocess','--subject','cover_reference'])
        manifest['status']='verified_background_and_station_return';save()
    except Exception as error:
        manifest.update(status='failed',failure=str(error));save();raise


if __name__=='__main__':main()
