"""Follow a native loaded-flip trial and always audit its preserved outcome."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--runtime-pid',type=int,required=True);p.add_argument('--runtime-log',type=Path,required=True)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve();root=Path(__file__).resolve().parent
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    files=['replay_visual_refined_flip.py','verify_visual_refined_flip.py'];digests={name:sha(root/name) for name in files}
    for name in files:(out/name).write_bytes((root/name).read_bytes())
    record=dict(scope=__doc__,status='runtime',run=str(run),runtime_pid=a.runtime_pid,
        source_sha256=digests,controller_replay=str(out/'controller_replay/review.json'),
        native_review=str(run/'physical_review.json'),source_qualification_transferred=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    def save():
        (out/'pipeline.json').write_text(json.dumps(record,indent=2)+'\n')
    def copy_log():
        if a.runtime_log.exists():
            content=a.runtime_log.read_bytes();(out/'runtime.log').write_bytes(content)
            for line in reversed(content.decode(errors='replace').splitlines()):
                try:value=json.loads(line)
                except json.JSONDecodeError:continue
                if 'time_s' in value:record['latest_runtime_progress']=value;break
    save()
    while not (run/'review.json').exists():
        copy_log()
        try:os.kill(a.runtime_pid,0)
        except ProcessLookupError:
            record.update(status='runtime_exited_without_review',failure='Runtime process exited before saving a review; inspect preserved files and runtime.log')
            save();return
        save();time.sleep(5.)
    copy_log();runtime=json.loads((run/'review.json').read_text());record['runtime_review_sha256']=sha(run/'review.json')
    record['runtime_passed']=runtime['passed_runtime_diagnostic'];record['runtime_failure']=runtime['failure']
    for name in files:
        if sha(root/name)!=digests[name]:
            record.update(status='verifier_source_changed',failure=name);save();return
    commands=[('controller_replay',[sys.executable,str(root/'replay_visual_refined_flip.py'),str(run),str(out/'controller_replay')]),
              ('native_replay',[sys.executable,str(root/'verify_visual_refined_flip.py'),str(run)])]
    for stage,command in commands:
        record['status']=stage;save()
        with (out/(stage+'.log')).open('w') as log:result=subprocess.run(command,cwd=root,stdout=log,stderr=subprocess.STDOUT)
        record[stage+'_exit_code']=result.returncode;save()
    controller=out/'controller_replay/review.json';physical=run/'physical_review.json'
    record['controller_passed']=controller.exists() and json.loads(controller.read_text())['passed']
    record['native_passed']=physical.exists() and json.loads(physical.read_text())['passed']
    record['status']=('verified_initialized_turn' if record['runtime_passed'] and record['controller_passed'] and record['native_passed']
        else 'reviewed_failure')
    save();print(json.dumps(record),flush=True)


if __name__=='__main__':main()
