"""Publish an initialized suffix's records and independently replay a success."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','runtime_log','output']:p.add_argument(name,type=Path)
    p.add_argument('--runtime-pid',type=int,required=True)
    p.add_argument('--standalone-cycle',action='store_true');a=p.parse_args()
    run=a.run.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    verifier=Path(__file__).with_name('verify_initialized_sample_cycle.py' if a.standalone_cycle else 'verify_active_tool_inspection.py').resolve();digest=sha(verifier)
    helpers={name:sha(Path(__file__).with_name(name)) for name in
        ['sample_contact_checks.py','sample_cycle_monitor.py','tool_contact_guard.py','tool_cameras.py','laboratory_actuation.py','observations.py']} if a.standalone_cycle else {}
    (out/verifier.name).write_bytes(verifier.read_bytes())
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='continuous_initialized_sample_cycle' if a.standalone_cycle else 'continuous_active_inspection_sample',run=str(run),runtime_pid=a.runtime_pid,
        verifier_sha256=digest,helper_sha256=helpers,preceding_continuity_credited=False,qualified_complete_experiment=False)
    def save():
        tmp=out/'pipeline.tmp';tmp.write_text(json.dumps(record,indent=2)+'\n');tmp.replace(out/'pipeline.json')
    def log_copy():
        if a.runtime_log.exists():
            tmp=out/'runtime.tmp';tmp.write_bytes(a.runtime_log.read_bytes());tmp.replace(out/'runtime.log')
    save()
    try:
        while not (run/'review.json').exists():
            log_copy()
            try:os.kill(a.runtime_pid,0)
            except ProcessLookupError:raise RuntimeError('Runtime process ended without a completed review; existing artifacts retained')
            time.sleep(5.)
        log_copy();result=json.loads((run/'review.json').read_text())
        record['runtime_review_sha256']=sha(run/'review.json');save()
        if not result['passed_runtime_diagnostic']:raise RuntimeError('Runtime diagnostic failed: '+str(result.get('failure')))
        if sha(verifier)!=digest:raise RuntimeError('Queued verifier changed; source snapshot retained')
        for name,digest in helpers.items():
            if sha(Path(__file__).with_name(name))!=digest:raise RuntimeError('Queued verifier helper changed: '+name)
        record['status']='independent_native_replay';save()
        argv=[sys.executable,str(verifier),str(run)];record['argv']=argv;save()
        with (out/'physics.log').open('w') as log:
            child=subprocess.Popen(argv,cwd=verifier.parent,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
            record['verification_pid']=child.pid;save();code=child.wait()
        record['verification_exit_code']=code
        if code:raise RuntimeError('Independent initialized-suffix replay failed; evidence retained')
        review=json.loads((run/'physical_review.json').read_text());assert review['passed']
        record.update(status='verified_initialized_sample_cycle' if a.standalone_cycle else 'verified_initialized_inspection_sample',physical_review_sha256=sha(run/'physical_review.json'))
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps(record),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
