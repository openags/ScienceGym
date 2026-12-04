"""Verify the continuous visual pickup/loaded-route run before rendering it.

Independent controller, native-physics and source-motor checks have separate
outputs. A successful component ends holding the tool; no full demo is credited.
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
    parser.add_argument('run',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--reuse-reports-from',type=Path,
        help='Reuse completed matching checks, binding an older pipeline for controller-review provenance')
    parser.add_argument('--diagnose-failed-execution',action='store_true',
        help='Explicitly replay a failed attempt for diagnosis; it still cannot qualify or render as a success')
    parser.add_argument('--physics-report',default='physical_review.json',
        help='A separately named native review, preserving earlier failed attempts')
    a=parser.parse_args();run=a.run.resolve();out=a.output.resolve()
    if Path(a.physics_report).name!=a.physics_report or not a.physics_report.endswith('.json'):
        parser.error('Physics report must be a JSON filename inside the recording')
    out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_execution',run=str(run),commands=[],qualified_complete_experiment=False)
    def save():(out/'pipeline.json').write_text(json.dumps(record,indent=2)+'\n')
    save()
    try:
        while not (run/'result.json').exists():
            if (run/'interruption.json').exists():raise RuntimeError('Execution was interrupted')
            time.sleep(5.)
        contract=json.loads((run/'contract.json').read_text());result=json.loads((run/'result.json').read_text())
        assert contract['task'] in {'visual_pickup_loaded_station_route','visual_pickup_groot_transport'}
        assert result['contract_sha256']==sha(run/'contract.json') and result['trace_sha256']==sha(run/'trace.npz')
        record['execution_result_sha256']=sha(run/'result.json')
        if result['failure'] and not a.diagnose_failed_execution:
            record.update(independent_checks_started=False,
                independent_checks_skip_reason='Execution already failed; full native replay is reserved for successful attempts or an explicit diagnostic request.')
            raise RuntimeError('Execution failed: '+result['failure'])
        record['status']='independent_checks';save()
        jobs=[];checks={}
        for stage,script,flags,report in [
            ('controller','verify_tool_grasp.py',['--controller-only'],'controller_replay.json'),
            ('physics','verify_tool_grasp.py',['--physics-only','--physics-report',a.physics_report],a.physics_report),
            ('source_limits','verify_dex3_limits.py',[],'source_limit_review.json')]:
            if stage=='physics' and contract.get('tool_physical_geometry'):
                flags=[*flags,'--material-tip-endpoints']
            if (run/report).exists():
                if a.reuse_reports_from is None:raise RuntimeError('Existing independent output: '+report)
                review=json.loads((run/report).read_text())
                if not review['passed']:raise RuntimeError('Cannot reuse a failed check: '+report)
                if stage=='controller':
                    previous=json.loads((a.reuse_reports_from/'pipeline.json').read_text())
                    assert Path(previous['run']).resolve()==run and previous['execution_result_sha256']==sha(run/'result.json')
                    item=next(c for c in previous['commands'] if c['stage']==stage)
                    assert item['exit_code']==0 and item['report_sha256']==sha(run/report)
                    assert review['event_history_sha256']==sha(run/'events.json')
                elif stage=='physics':
                    assert review['source_trace_sha256']==sha(run/'trace.npz') and review['source_model_sha256']==sha(run/'world.xml')
                else:
                    assert review['trace_sha256']==sha(run/'trace.npz') and review['world_sha256']==sha(run/'world.xml')
                record['commands'].append(dict(stage=stage,reused_completed_review=True,report_sha256=sha(run/report),
                    verifier_sha256=review['verifier_sha256'],exit_code=0,additional_execution_credited=False))
                checks[report]=True
                continue
            command=[sys.executable,script,str(run),*flags]
            item=dict(stage=stage,argv=command,source_sha256=sha(HERE/script));record['commands'].append(item)
            log=(out/(stage+'.log')).open('w')
            process=subprocess.Popen(command,cwd=HERE,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
            jobs.append((process,log,item,report))
        save()
        for process,log,item,report in jobs:
            item['exit_code']=process.wait();log.close()
            path=run/report
            passed=item['exit_code']==0 and path.exists() and json.loads(path.read_text())['passed']
            checks[report]=bool(passed)
            if path.exists():item['report_sha256']=sha(path)
            record['checks']=checks;save()
        record['checks']=checks;save()
        if len(checks)!=3:raise RuntimeError('Missing an independent check')
        if result['failure'] or not all(checks.values()):raise RuntimeError('Execution or independent check failed; all outputs retained')
        record['status']='render';save()
        command=[sys.executable,'render_tool_grasp.py',str(run),'--movie']
        item=dict(stage='render',argv=command,source_sha256=sha(HERE/'render_tool_grasp.py'));record['commands'].append(item);save()
        with (out/'render.log').open('w') as log:
            item['exit_code']=subprocess.run(command,cwd=HERE,stdout=log,stderr=subprocess.STDOUT).returncode
        if item['exit_code']:raise RuntimeError('Rendering failed')
        record.update(status='verified_and_rendered',render_receipt_sha256=sha(run/'render_receipt.json'))
        save()
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise


if __name__=='__main__':main()
