"""Check a fresh flat-tool trial and render only after all independent gates pass.

No source-tool qualification is transferred. The four independent outputs are
native full-body replay, frozen controller replay, public motor limits and
actual material-tip opening/closing. This never qualifies specimen handling.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','actuation','output']:parser.add_argument(name,type=Path)
    args=parser.parse_args();run,actuation,out=[getattr(args,n).resolve() for n in ['run','actuation','output']]
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_execution',run=str(run),commands=[],
                qualified_complete_experiment=False,qualified_specimen_handling=False)
    def save():
        temporary=out/'pipeline.tmp';temporary.write_text(json.dumps(record,indent=2)+'\n');temporary.replace(out/'pipeline.json')
    save()
    try:
        while not (run/'result.json').exists():
            if (run/'failure.json').exists():raise RuntimeError('Trial initialization failed')
            time.sleep(5.)
        result=json.loads((run/'result.json').read_text())
        if result['failure']:raise RuntimeError('Physical execution failed: '+result['failure'])
        # The launcher writes its explicit changed-profile receipt immediately
        # after the execution result. It is not the old tool's exact profile.
        for _ in range(12):
            if (run/'profile_reuse.json').exists():break
            time.sleep(5.)
        profile=json.loads((run/'profile_reuse.json').read_text())
        assert profile['passed_declared_profile'] and profile['reference_success_transferred'] is False
        assert profile['result_sha256']==sha(run/'result.json')
        contract=json.loads((run/'contract.json').read_text())
        assert result['contract_sha256']==sha(run/'contract.json') and result['trace_sha256']==sha(run/'trace.npz')
        record.update(status='independent_checks',execution_result_sha256=sha(run/'result.json'),
                      declared_profile_sha256=sha(run/'profile_reuse.json'));save()
        checks={};jobs=[]
        for stage,script,flags,report in [
            ('physics','verify_tool_grasp.py',[str(run),'--physics-only','--material-tip-endpoints'],run/'physical_review.json'),
            ('controller','verify_tool_grasp.py',[str(run),'--controller-only'],run/'controller_replay.json'),
            ('source_limits','verify_dex3_limits.py',[str(run)],run/'source_limit_review.json'),
            ('tool_actuation','evaluate_tool_actuation_recording.py',[str(run),str(actuation),'--replay-prefix','--material-tip-endpoints'],actuation/'review.json')]:
            if report.exists():raise RuntimeError('Refusing to replace independent evidence: '+str(report))
            command=[sys.executable,script,*flags]
            entry=dict(stage=stage,argv=command,source_sha256=sha(script));record['commands'].append(entry)
            log=(out/(stage+'.log')).open('w')
            process=subprocess.Popen(command,cwd=Path(__file__).parent,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            entry['pid']=process.pid;jobs.append((process,log,entry,report))
        save()
        for process,log,entry,report in jobs:
            entry['exit_code']=process.wait();log.close()
            if report.exists():
                review=json.loads(report.read_text());entry['report_sha256']=sha(report)
                key='passed_recorded_tool_stroke' if entry['stage']=='tool_actuation' else 'passed'
                passed=entry['exit_code']==0 and review.get(key) is True
            else:passed=False
            checks[report.name if entry['stage']!='tool_actuation' else 'tool_actuation']=passed
            record['checks']=checks;save()
        if not all(checks.values()):raise RuntimeError('Independent component check failed; evidence retained')
        native=json.loads((run/'physical_review.json').read_text());stroke=json.loads((actuation/'review.json').read_text())
        assert native['source_trace_sha256']==stroke['source_trace_sha256']==result['trace_sha256']
        assert native['source_model_sha256']==contract['model_sha256']
        assert native['material_tip_measurement'] and stroke['material_tip_measurement']
        record.update(status='render',actuation_review=str(actuation/'review.json'));save()
        command=[sys.executable,'render_tool_grasp.py',str(run),'--movie']
        entry=dict(stage='render',argv=command,source_sha256=sha('render_tool_grasp.py'));record['commands'].append(entry);save()
        with (out/'render.log').open('w') as log:
            entry['exit_code']=subprocess.run(command,cwd=Path(__file__).parent,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT).returncode
        if entry['exit_code']:raise RuntimeError('Rendering failed')
        record.update(status='verified_and_rendered',render_receipt_sha256=sha(run/'render_receipt.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error))
    save();print(json.dumps(dict(status=record['status'],checks=record.get('checks'),failure=record.get('failure'))),flush=True)
    raise SystemExit(0 if record['status']=='verified_and_rendered' else 1)


if __name__=='__main__':main()
