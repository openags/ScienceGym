"""Check the revised host loop against two seconds of the original native run.

The intentionally truncated run must retain every original state and command.
An expected duration stop is not a failed manipulation attempt or a complete
task; the appended sample stages are not executed by this compatibility check.
"""
import argparse
import json
from pathlib import Path
import zipfile

import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from run_tool_grasp import run


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['station','reference','prepared_inputs','output']:p.add_argument(n,type=Path)
    p.add_argument('--evaluate-only',action='store_true')
    p.add_argument('--report',default='compatibility_review.json')
    a=p.parse_args();kwargs=json.loads((a.prepared_inputs/'selected_arguments.json').read_text())
    if Path(a.report).name!=a.report:p.error('Report must be local to the run')
    if (a.output/a.report).exists():p.error('Preserve the existing comparison and choose a new report name')
    for name in ['loaded_station_route','groot_navigation_route','sole_contact_response','carrying_station_goal','carrying_station_arm','carrying_station_stand']:
        kwargs[name]=Path(kwargs[name])
    kwargs['duration']=2.
    result=json.loads((a.output/'result.json').read_text()) if a.evaluate_only else run(a.station.resolve(),a.output.resolve(),**kwargs)
    assert sha(a.output/'trace.npz')==result['trace_sha256']
    reference=json.loads((a.reference/'result.json').read_text());assert sha(a.reference/'trace.npz')==reference['trace_sha256']
    with np.load(a.output/'trace.npz') as z:actual={k:z[k] for k in z.files}
    errors={}
    with zipfile.ZipFile(a.reference/'trace.npz') as archive:
        for name,value in actual.items():
            expected=rows(archive,name,0,len(value))
            # The truncated run stops before the next 2 s controller update.
            # Its terminal command is never applied; compare every executed
            # command and all terminal physical/warmstart state values.
            if name=='ctrl':value=value[:-1];expected=expected[:-1]
            errors[name]=float(np.max(abs(value-expected)))
    old=json.loads((a.reference/'contract.json').read_text());current=json.loads((a.output/'contract.json').read_text())
    checks=dict(expected_duration_stop=result['failure']=='Duration exhausted before the attempt ended',
        model_unchanged=old['model_sha256']==current['model_sha256'],two_seconds_recorded=abs(result['simulated_seconds']-2.)<1e-8,
        original_states_and_commands_exact=all(v==0. for v in errors.values()),isolated_actor=result['actor_access_isolated'])
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,maximum_errors=errors,
        source_result_sha256=sha(a.reference/'result.json'),new_trace_sha256=result['trace_sha256'],
        source_sha256=sha(Path(__file__)),native_steps_compared=len(actual['time'])-1,
        terminal_unexecuted_command_excluded=True,additional_native_execution=not a.evaluate_only,
        sample_operation_qualified=False,complete_demo_qualified=False)
    (a.output/(Path(__file__).stem+'_'+report['source_sha256'][:12]+'.py')).write_bytes(Path(__file__).read_bytes())
    (a.output/a.report).write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True);raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
