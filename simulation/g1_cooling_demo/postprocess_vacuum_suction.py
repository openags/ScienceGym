"""Finish independent replay and clean local videos after a suction run passes.

Failed runs retain their result and do not receive a video-delivery success.
All commands and process outcomes are retained in the dedicated job folder.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','replay','video','delivery','job']:parser.add_argument(name,type=Path)
    parser.add_argument('--pickup',action='store_true',help='Process pen pickup/return without a suction task')
    parser.add_argument('--existing-replay',action='store_true',help='Wait for an already running independent replay')
    parser.add_argument('--apparatus-source',type=Path)
    args=parser.parse_args();run,replay,video,delivery,job=[getattr(args,n).resolve() for n in ['run','replay','video','delivery','job']]
    job.mkdir(parents=True,exist_ok=False);(job/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    status=dict(stage='waiting_for_runtime',run=str(run),commands=[],qualified_complete_experiment=False)
    def save():
        pending=job/'status.tmp';pending.write_text(json.dumps(status,indent=2)+'\n');pending.replace(job/'status.json')
        print(json.dumps(status),flush=True)
    save()
    while not (run/'review.json').exists():time.sleep(5.)
    result=json.loads((run/'review.json').read_text())
    runtime_key='passed_development_component' if args.pickup else 'passed_development_suction_cycle'
    native_key='passed_independent_full_body_probe' if args.pickup else 'passed_independent_suction_cycle'
    if result.get(runtime_key) is not True:
        status.update(stage='runtime_failed',failure=result.get('failure'),checks=result.get('checks'));save();return
    mode=[] if args.pickup else ['--suction-cycle']
    native_args=mode+(['--apparatus-source',str(args.apparatus_source.resolve())] if args.apparatus_source else [])
    if args.existing_replay:
        status['stage']='waiting_for_independent_replay';save()
        while not (replay/'review.json').exists():time.sleep(5.)
        if json.loads((replay/'review.json').read_text()).get(native_key) is not True:
            status.update(stage='failed',failed_stage='independent_replay');save();return
    commands=[] if args.existing_replay else [('independent_replay',['verify_vacuum_pen_whole_g1.py',str(run),str(replay),*native_args])]
    commands.extend([
        ('render',['render_measurement_probe.py',str(run),str(replay),str(video),'--subject','vacuum_pen' if args.pickup else 'vacuum_pen_suction','--azimuth','25','--contact-azimuth','25']),
        ('delivery',['publish_pen_component.py',str(run),str(replay),str(video),str(delivery),*mode])])
    env=os.environ.copy();env.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='2',MUJOCO_GL='egl',MUJOCO_EGL_DEVICE_ID='9')
    for stage,command in commands:
        status['stage']=stage;save();record=dict(stage=stage,command=[sys.executable,*command]);status['commands'].append(record)
        with (job/(stage+'.log')).open('w') as log:
            process=subprocess.Popen(record['command'],cwd=Path(__file__).parent,env=env,stdout=log,stderr=subprocess.STDOUT)
            record['pid']=process.pid;save();record['returncode']=process.wait()
        if record['returncode']:
            status.update(stage='failed',failed_stage=stage);save();return
    status['stage']='verified_and_rendered';save()


if __name__=='__main__':main()
