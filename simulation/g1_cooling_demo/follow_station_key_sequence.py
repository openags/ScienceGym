"""Continue a pending station route through terminal screening and live keys.

Each transition requires the preceding result. The live run repeats walking
from its declared initial condition and then operates the keys in the same
plant; no terminal frame is used as a new successful episode initialization.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

from device_contact_scope import sha

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','route','key_source','prior','screen','run','replay','output']:p.add_argument(n,type=Path)
    p.add_argument('--reuse-screen',action='store_true',help='Reuse an unchanged, hash-bound terminal geometry screen')
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_route',commands=[],complete_demo_qualified=False)
    def save():(out/'pipeline.json').write_text(json.dumps(record,indent=2)+'\n')
    def execute(name,argv):
        record['status']=name
        item=dict(argv=[sys.executable,*map(str,argv)],script_sha256=sha(HERE/argv[0]))
        record['commands'].append(item);save()
        with (out/(name+'.log')).open('w') as log:
            result=subprocess.run(item['argv'],cwd=HERE,stdout=log,stderr=subprocess.STDOUT)
        item['exit_code']=result.returncode;save()
        if result.returncode:raise RuntimeError(name+' failed; source output and log retained')
    save()
    try:
        while not (a.route/'review.json').exists():time.sleep(5.)
        route=json.loads((a.route/'review.json').read_text())
        record['route_review_sha256']=sha(a.route/'review.json')
        if not route['passed_development_diagnostic']:raise RuntimeError('Route failed before key screening')
        if not a.reuse_screen:
            execute('terminal_key_screen',['screen_station_key_view.py',a.scene,a.key_source,a.prior,a.screen,
                '--terminal-run',a.route,'--refine-ik'])
        screen=json.loads((a.screen/'review.json').read_text())
        if a.reuse_screen:
            terminal=screen['terminal_run_inspection']
            assert terminal['source_terminal_pose_preserved']
            assert terminal['source_review_sha256']==sha(a.route/'review.json')
            assert terminal['source_trace_sha256']==sha(a.route/'trace.npz')
            assert screen['world_sha256']==sha(a.scene/'world.xml')
            assert screen['robot_model_sha256']==sha(a.key_source/'controller_model/world.xml')
            assert screen['source_setup_sha256']==sha(a.key_source/'policy_source/robot_setup.json')
            assert screen['prior_sha256']==sha(a.prior)
            record['existing_terminal_screen_reused']=True
        if screen['passed_candidates']!=1:raise RuntimeError('Actual terminal pose does not admit all requested key paths')
        record['screen_review_sha256']=sha(a.screen/'review.json')
        execute('continuous_walk_keys',['run_station_key_sequence.py',a.scene,a.route,a.key_source,a.prior,a.run,'--refine-key-ik'])
        execute('independent_native_replay',['verify_station_step.py',a.run,a.replay])
        replay=json.loads((a.replay/'review.json').read_text())
        if not replay['passed_independent_station_key_sequence']:raise RuntimeError('Independent station/key check failed')
        record.update(status='station_keys_verified',replay_review_sha256=sha(a.replay/'review.json'))
    except Exception as error:
        record.update(status='failed',failure=str(error));save();raise
    save();print(json.dumps(record),flush=True)


if __name__=='__main__':main()
