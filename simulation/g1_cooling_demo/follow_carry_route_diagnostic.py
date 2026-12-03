"""Start a fresh corridor only after its initialized route diagnostic finishes.

The diagnostic merely gates a new attempt. Its state and qualification are
never transferred to the fresh plant or to the independent delivery review.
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
    for name in ['diagnostic','tool_delivery','preparation','carry_reference','station','run','advance','output']:
        parser.add_argument(name,type=Path)
    args=parser.parse_args();paths={k:v.resolve() for k,v in vars(args).items()};out=paths['output']
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    record=dict(scope=__doc__,status='waiting_for_initialized_route_diagnostic',
        paths={k:str(v) for k,v in paths.items()},qualified_carry=False,qualified_complete_experiment=False)
    def save():
        tmp=out/'pipeline.tmp';tmp.write_text(json.dumps(record,indent=2)+'\n');tmp.replace(out/'pipeline.json')
    save()
    try:
        source=paths['diagnostic']/'review.json'
        while not source.exists():time.sleep(5.)
        review=json.loads(source.read_text())
        contract=json.loads((paths['preparation']/'contract.json').read_text())
        request=contract['groot_transport_contract']['request']
        checks=dict(diagnostic_completed=review['completed_requested_interval'] and review['failure'] is None,
            enough_route_observed=review['requested_seconds']>=80.,
            original_solver=review['variant']=='source',
            native_contact_guard_kept=review['physical_acceptance']==contract['physical_acceptance'],
            original_retention_bound=review['maximum_tool_drift_m']<=contract['groot_transport_contract']['maximum_tool_wrist_position_drift_m'],
            no_native_warnings=not any(review['warnings']),no_external_forces=not review['external_force_observed'],
            same_lateral_feedback=review['lateral_position_gain_per_s']==request['navigation_request'][2]['lateral_position_gain_per_s'],
            same_alignment_tilt=review['gravity_aligned_tilt_degrees']==request['arm_alignment']['tilt_degrees'])
        record.update(checks=checks,diagnostic_review_sha256=sha(source),
            preparation_contract_sha256=sha(paths['preparation']/'contract.json'))
        if not all(checks.values()):raise RuntimeError('Initialized route diagnostic did not pass the fresh-attempt gate')
        script=Path(__file__).with_name('follow_flat_tool_to_materials.py')
        argv=[sys.executable,str(script),*[str(paths[k]) for k in ['tool_delivery','preparation','carry_reference','station','run','advance']]]
        record.update(status='fresh_corridor_after_route_diagnostic',argv=argv,follower_sha256=sha(script));save()
        with (out/'fresh_corridor.log').open('w') as log:
            process=subprocess.Popen(argv,stdout=log,stderr=subprocess.STDOUT,env=os.environ.copy(),cwd=script.parent)
            record['pid']=process.pid;save();record['exit_code']=process.wait()
        if record['exit_code']:raise RuntimeError('Fresh corridor pipeline failed; all evidence retained')
        delivery=json.loads((paths['advance']/'pipeline.json').read_text())
        if delivery['status']!='verified_and_rendered':raise RuntimeError('Fresh corridor delivery did not finish')
        record.update(status='verified_and_rendered',delivery_pipeline_sha256=sha(paths['advance']/'pipeline.json'))
    except Exception as error:record.update(status='failed',failure=str(error))
    save();print(json.dumps({k:record.get(k) for k in ['status','failure']}))
    if record['status']=='failed':raise SystemExit(1)


if __name__=='__main__':main()
