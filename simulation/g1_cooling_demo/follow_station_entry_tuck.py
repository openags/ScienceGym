"""Track actual station-entry execution and verify only a completed success."""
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
    for n in ['run','runtime_log','output']:p.add_argument(n,type=Path)
    p.add_argument('--runtime-pid',type=int,required=True);a=p.parse_args()
    run=a.run.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    scripts=[Path(__file__).with_name(n) for n in ['verify_station_entry_tuck.py','replay_station_entry_tuck.py']]
    hashes={f.name:sha(f) for f in scripts}
    for f in [Path(__file__),*scripts]:(out/f.name).write_bytes(f.read_bytes())
    record=dict(scope=__doc__,status='continuous_station_entry_tuck',runtime_pid=a.runtime_pid,run=str(run),
        verifier_sources=hashes,preceding_continuity_credited=False,qualified_complete_experiment=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
        if a.runtime_log.exists():
            temp=out/'runtime.tmp';temp.write_bytes(a.runtime_log.read_bytes());temp.replace(out/'runtime.log')
    save()
    try:
        while not (run/'review.json').exists():
            try:os.kill(a.runtime_pid,0)
            except ProcessLookupError:raise RuntimeError('Runtime ended without a final review')
            save();time.sleep(5.)
        review=json.loads((run/'review.json').read_text());record['runtime_review_sha256']=sha(run/'review.json')
        if not review['passed_runtime_diagnostic']:raise RuntimeError('Runtime failed: '+str(review['failure']))
        if any(sha(f)!=hashes[f.name] for f in scripts):raise RuntimeError('Queued verifier source changed')
        record['status']='independent_checks';save();children=[]
        for f in scripts:
            log=(out/(f.stem+'.log')).open('w')
            child=subprocess.Popen([sys.executable,str(f.resolve()),str(run)],cwd=f.parent,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy())
            children.append((child,log));record[f.stem+'_pid']=child.pid
        save();codes=[]
        for child,log in children:codes.append(child.wait());log.close()
        record['verification_exit_codes']=codes
        if any(codes):raise RuntimeError('Independent station-entry review failed; evidence retained')
        record['status']='verified_initialized_station_entry'
        record['physical_review_sha256']=sha(run/'physical_review.json');record['controller_replay_sha256']=sha(run/'controller_replay.json')
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps(record),flush=True)
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
