"""Declare a specimen-cycle candidate using this tool's verified free stroke.

Free closure provides a conservative control starting point, not a calibrated
specimen gripping force or evidence that sample manipulation has succeeded.
The original collision, coating, slip, support and return limits stay fixed.
"""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha
from observed_rim_alignment import planar_flexure_prior


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['tool_run','stroke','tool_asset','reference_request','output']:p.add_argument(name,type=Path)
    a=p.parse_args();run=a.tool_run.resolve();out=a.output.resolve()
    contract=json.loads((run/'contract.json').read_text());result=json.loads((run/'result.json').read_text())
    prior=json.loads((run/'policy_source/tool_prior.json').read_text())
    stroke=json.loads((a.stroke/'review.json').read_text())
    assert result['failure'] is None and result['contract_sha256']==sha(run/'contract.json')
    assert sha(run/'policy_source/tool_prior.json')==contract['controller_prior_sha256']
    assert stroke['passed_recorded_tool_stroke'] and stroke['source_trace_sha256']==result['trace_sha256']==sha(run/'trace.npz')
    for name in ['physical_review.json','controller_replay.json','source_limit_review.json']:
        assert json.loads((run/name).read_text())['passed']
    shape=run/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    request=json.loads(a.reference_request.read_text());cycle=request['sample_approach']['retained_cycle']
    profile=dict(tool_shape_sha256=sha(shape),closed_force_target_n=prior['tool_squeeze_force_proxy_n'],
        source_tool_contract_sha256=sha(run/'contract.json'),source_stroke_review_sha256=sha(a.stroke/'review.json'),
        basis='Same commanded force as this tool free closure; specimen grip remains an untested candidate',
        hardware_force_calibrated=False,specimen_contact_qualified=False)
    cycle.update(closed_thumb_target_n=profile['closed_force_target_n'][0],retained_grip_profile=profile,
        planar_flexure_prior=planar_flexure_prior(a.tool_asset.resolve(),shape),
        closure_wrist_rise_m=0.,closure_wrist_advance_m=0.,load_gated_lift=True)
    out.mkdir(parents=True,exist_ok=False)
    (out/'request.json').write_text(json.dumps(request,indent=2)+'\n')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(dict(scope=__doc__,request_sha256=sha(out/'request.json'),
        reference_request_sha256=sha(a.reference_request),profile=profile,
        changed_controller_settings=['tool-specific closing profile','new tool planar flexure prior',
            'load-convergence gate before lift','zero uncalibrated legacy wrist-rise compensation'],
        controller_request_prepared=True,physical_execution_qualified=False,complete_demo_qualified=False),indent=2)+'\n')
    print(json.dumps(dict(prepared=True,closed_force_target_n=profile['closed_force_target_n'])),flush=True)


if __name__=='__main__':main()
