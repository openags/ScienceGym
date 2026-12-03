"""Bind independent checks to one fresh tool-component recording.

This reports a single tool skill, never specimen handling, interstation work,
reliability qualification, or a complete paper experiment.
"""
import argparse
import json
from pathlib import Path
import shutil

from device_contact_scope import sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ['run', 'actuation', 'output']:
        p.add_argument(name, type=Path)
    a = p.parse_args()
    run, actuation, output = [getattr(a, n).resolve() for n in ['run','actuation','output']]
    read = lambda path: json.loads(path.read_text())
    result, contract = read(run/'result.json'), read(run/'contract.json')
    assert sha(run/'contract.json') == result['contract_sha256']
    assert sha(run/'world.xml') == contract['model_sha256']
    assert sha(run/'trace.npz') == result['trace_sha256']
    assert sha(run/'events.json') == result['events_sha256']
    physical = read(run/'physical_review.json')
    controller = read(run/'controller_replay.json')
    limits = read(run/'source_limit_review.json')
    stroke = read(actuation/'review.json')
    profile = read(run/'profile_reuse.json')
    assert physical['source_model_sha256'] == limits['world_sha256'] == contract['model_sha256']
    assert physical['source_trace_sha256'] == limits['trace_sha256'] == stroke['source_trace_sha256'] == result['trace_sha256']
    assert stroke['source_result_sha256'] == profile['result_sha256'] == sha(run/'result.json')
    assert stroke['source_contract_sha256'] == result['contract_sha256']
    assert controller['event_history_sha256'] == stroke['source_events_sha256'] == result['events_sha256']
    assert physical['verifier_sha256'] == controller['verifier_sha256'] == contract['source_snapshot_sha256']['verify_tool_grasp.py']
    assert limits['verifier_sha256'] == contract['source_snapshot_sha256']['verify_dex3_limits.py']
    assert stroke['evaluator_sha256'] == sha(actuation/'evaluate_tool_actuation_recording.py')
    checks = dict(execution_finished_without_failure=result['failure'] is None,
        physical=physical['passed'], isolated_controller=controller['passed'],
        source_motor_limits=limits['passed'], tool_actuation=stroke['passed_recorded_tool_stroke'],
        exact_reference_controller_profile=profile['passed_profile_reuse'],
        native_actuation_replayed_from_initial_state=stroke['replayed_initial_state_prefix'])
    files = [run/n for n in ['result.json','contract.json','physical_review.json','controller_replay.json',
                            'source_limit_review.json','profile_reuse.json']]+[actuation/'review.json']
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, output/Path(__file__).name)
    report = dict(scope=__doc__, passed_single_tool_component=bool(all(checks.values())), checks=checks,
        recording=str(run), simulated_seconds=result['simulated_seconds'],
        source_model_sha256=contract['model_sha256'], source_trace_sha256=result['trace_sha256'],
        evidence_sha256={str(f):sha(f) for f in files}, source_sha256=sha(output/Path(__file__).name),
        physical_checks=len(physical['checks']), tool_actuation_checks=len(stroke['checks']),
        controller_packets_compared=controller['compared'],
        qualified_repeated_skill=False, qualified_specimen_handling=False,
        qualified_paper_branch=False, continuous_experiment_qualified=False)
    (output/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report), flush=True)
    raise SystemExit(0 if report['passed_single_tool_component'] else 1)


if __name__ == '__main__':
    main()
