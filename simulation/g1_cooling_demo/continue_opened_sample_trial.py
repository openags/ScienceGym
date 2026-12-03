"""Run and independently review a trial from the actual opened-tool arrival.

The verified public-input handoff is required. This is an initialized sample
diagnostic, never a concatenation with the source route or a complete demo.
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
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['source','inputs','run','output']:p.add_argument(key,type=Path)
    p.add_argument('--native-step',type=float,choices=[.000025,.0000125],default=.000025)
    p.add_argument('--mean-squeeze',type=float,choices=[3.,3.3],default=3.3)
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    source=a.source.resolve();inputs=a.inputs.resolve();run=a.run.resolve()
    request=json.loads((source/'sample_request.json').read_text())['sample_approach']['retained_cycle']
    for key in ['closure_centering','load_settling']:(out/(key+'.json')).write_text(json.dumps(request[key],indent=2)+'\n')
    names=['probe_initialized_sample_cycle.py','replay_observed_sample_cycle.py','verify_observed_sample_cycle.py',
        'observed_sample_lift_gate.py','idle_pen_sleep.py','lift_period_transition.py',
        'centered_grip_cycle.py','wrench_balanced_grip.py','sample_contact_checks.py','sample_cycle_monitor.py',
        'held_arm_approach.py','retained_rim_controller.py','observed_rim_return.py','load_gated_rim_return.py',
        'settled_grasp_gate.py','grasp_gated_rim_return.py','retained_grip_feedback.py','adaptive_cycle_completion.py']
    snapshots=out/'source_snapshot';snapshots.mkdir()
    for n in [Path(__file__).name,*names]:(snapshots/n).write_bytes((HERE/n).read_bytes())
    hashes={n:sha(HERE/n) for n in names}
    record=dict(scope=__doc__,status='waiting_for_public_handoff',source=str(source),inputs=str(inputs),run=str(run),
        changes=dict(mean_squeeze_n=a.mean_squeeze,initial_native_period_s=a.native_step,lift_native_period_s=.0000125,
            visual_lift_required=True,idle_pen_contact_wake_sleep=True),
        source_sha256=hashes,commands=[],qualified_complete_experiment=False,preceding_continuity_credited=False)
    def save():
        temp=out/'pipeline.tmp';temp.write_text(json.dumps(record,indent=2)+'\n');temp.replace(out/'pipeline.json')
    def command(stage,script,*args):
        for n,digest in hashes.items():
            if sha(HERE/n)!=digest:raise RuntimeError('Queued trial dependency changed: '+n)
        record['status']=stage;entry=dict(stage=stage,argv=[sys.executable,str(HERE/script),*map(str,args)])
        record['commands'].append(entry);save()
        with (out/(stage+'.log')).open('w') as log:
            child=subprocess.Popen(entry['argv'],cwd=HERE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
            entry['pid']=child.pid;save();entry['exit_code']=child.wait();save()
        return entry['exit_code']
    save()
    try:
        while not (inputs/'review.json').exists():time.sleep(5.)
        extracted=json.loads((inputs/'review.json').read_text());assert extracted['passed']
        assert extracted['source_contract_sha256']==sha(source/'contract.json')
        assert extracted['inputs_sha256']==sha(inputs/'inputs.json')
        record['public_handoff_review_sha256']=sha(inputs/'review.json');save()
        refinement=['--lift-native-step','.0000125'] if a.native_step>.0000125 else []
        command('runtime','probe_initialized_sample_cycle.py',source,inputs,run,
            '--centering-request',out/'closure_centering.json','--settling-request',out/'load_settling.json',
            '--cached-contact-checks','--wrench-balance','--adaptive-completion','--mean-squeeze',str(a.mean_squeeze),
            '--native-step',str(a.native_step),*refinement,'--require-observed-lift','--sleep-idle-pen')
        runtime=json.loads((run/'review.json').read_text());record['runtime_review_sha256']=sha(run/'review.json')
        controller=run.with_name(run.name+'_controller')
        command('controller_replay','replay_observed_sample_cycle.py',run,controller)
        command('native_replay','verify_observed_sample_cycle.py',run)
        cr=json.loads((controller/'review.json').read_text());nr=json.loads((run/'physical_review.json').read_text())
        record.update(status='verified_initialized_component' if runtime['passed_runtime_diagnostic'] and cr['passed'] and nr['passed'] else 'reviewed_failure',
            controller_review_sha256=sha(controller/'review.json'),native_review_sha256=sha(run/'physical_review.json'),
            runtime_passed=runtime['passed_runtime_diagnostic'],controller_passed=cr['passed'],native_passed=nr['passed'])
    except Exception as error:record.update(status='failed',failure=str(error));save();raise
    save();print(json.dumps(record),flush=True)


if __name__=='__main__':main()
