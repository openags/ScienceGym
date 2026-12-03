"""Finish review of an already-running mapped corridor without restarting it."""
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
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['previous_pipeline','reviewer_revision','handoff_check','output']:p.add_argument(n,type=Path)
    p.add_argument('--runtime-pid',type=int,required=True);a=p.parse_args()
    previous=json.loads(a.previous_pipeline.read_text());old=json.loads((a.reviewer_revision/'previous_pipeline.json').read_text())
    assert previous['status']=='superseded' and old['status']=='fresh_mapped_flat_tool_corridor'
    assert old['commands'][-1]['pid']==a.runtime_pid==previous['native_runtime_pid']
    check=json.loads(a.handoff_check.read_text());assert check['passed'] and all(check['checks'].values())
    assert check['source_sha256']==sha(HERE/'station_entry_review.py')
    allowed='verify_tool_grasp.py'
    assert sha(a.reviewer_revision/'verify_tool_grasp_before.py')==old['source_sha256'][allowed]
    for n,digest in old['source_sha256'].items():
        if n!=allowed:assert sha(HERE/n)==digest,n
    run=Path(old['paths']['run']);prep=Path(old['paths']['preparation']);out=a.output.resolve()
    assert check['preparation_contract_sha256']==sha(prep/'contract.json')
    expected=json.loads((prep/'contract.json').read_text())
    sources={n:sha(HERE/n) for n in set(old['source_sha256'])|{'station_entry_review.py'}}
    out.mkdir(parents=True,exist_ok=False)
    for n in [Path(__file__).name,'station_entry_review.py','verify_tool_grasp.py']:(out/n).write_bytes((HERE/n).read_bytes())
    record=dict(scope=__doc__,status='fresh_mapped_flat_tool_corridor',run=str(run),runtime_pid=a.runtime_pid,
        source_sha256=sources,previous_pipeline_sha256=sha(a.previous_pipeline),
        old_verifier_sha256=old['source_sha256'][allowed],new_verifier_sha256=sources[allowed],
        handoff_check_sha256=sha(a.handoff_check),native_execution_restarted=False,
        controller_or_physics_sources_changed=False,physical_acceptance_changed=False,commands=[],qualified_complete_experiment=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    save()
    try:
        while not (run/'result.json').exists():
            try:os.kill(a.runtime_pid,0)
            except ProcessLookupError:raise RuntimeError('Native runtime ended without a result')
            time.sleep(5.)
        r=json.loads((run/'result.json').read_text());actual=json.loads((run/'contract.json').read_text())
        assert r['contract_sha256']==sha(run/'contract.json')
        for key in ['model_sha256','controller_prior_sha256','physical_acceptance','initial_qpos','initial_qvel']:
            assert actual[key]==expected[key],key
        if r['failure'] is not None:raise RuntimeError('Native route failed: '+str(r['failure']))
        for n,digest in sources.items():assert sha(HERE/n)==digest,n
        record['status']='independent_checks_and_video';record['result_sha256']=sha(run/'result.json');save()
        delivery=run.with_name(run.name+'_delivery')
        command=[sys.executable,str(HERE/'postprocess_pickup_transport.py'),str(run),str(delivery)]
        with (out/'postprocess.log').open('w') as log:
            child=subprocess.Popen(command,cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            item=dict(argv=command,pid=child.pid);record['commands'].append(item);save();item['exit_code']=child.wait();save()
        if item['exit_code']:raise RuntimeError('Independent mapped-route review failed; evidence retained')
        assert json.loads((delivery/'pipeline.json').read_text())['status']=='verified_and_rendered'
        record.update(status='verified_and_rendered',delivery=str(delivery),delivery_sha256=sha(delivery/'pipeline.json'))
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
