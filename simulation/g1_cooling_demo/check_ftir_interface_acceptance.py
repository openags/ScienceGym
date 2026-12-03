"""Reconcile A05 interface acceptance against source-bound existing evidence.

Software sequence/interlock tests, native switch traces and private seating
checks establish the device interface. They do not establish a robot's sample
installation, SAMPLE acquisition or a complete continuous paper experiment.
"""
import argparse
import json
from pathlib import Path

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('output',type=Path);a=p.parse_args()
    root=Path(__file__).resolve().parent;out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    names=['ftir_process_tests_03','ftir_process_recording_02','ftir_mount_audit_05',
           'specimen_mount_02','measurement_reference_background_replay_05']
    reports={n:json.loads((root/'analysis'/n/'review.json').read_text()) for n in names}
    interface=['ftir_process.py','ftir_process_adapter.py','ftir_mount_audit.py'];digests={n:sha(root/n) for n in interface}
    tests=reports['ftir_process_tests_03'];gold=reports['ftir_mount_audit_05'];sample=reports['specimen_mount_02']
    background=reports['measurement_reference_background_replay_05'];button=reports['ftir_process_recording_02']
    checks=dict(
        process_and_test_sources_match=all(tests['sources_sha256'][n]==sha(root/n) for n in ['ftir_process.py','test_ftir_process.py']),
        all_18_sequence_and_private_boundary_tests_pass=tests['passed'] and tests['tests']==18 and tests['failures']==tests['errors']==0,
        actual_button_detection_and_missing_setup_rejection=button['passed'] and all(button['checks'].values()),
        reference_mount_source_matches=all(gold['sources_sha256'][n]==h for n,h in digests.items()),
        reference_mount_and_observation_gap_cases_pass=gold['passed'] and all(gold['checks'].values()),
        specimen_mount_sources_match=all(sample['source_sha256'][n]==digests[n] for n in ['ftir_process_adapter.py','ftir_mount_audit.py']),
        original_specimen_positive_and_negative_cases_pass=sample['passed'] and all(c['passed'] and all(c['checks'].values()) for c in sample['cases']),
        original_specimen_both_mount_outcomes_exercised={c['expected_valid_mount'] for c in sample['cases']}=={True,False},
        actual_background_process_sources_match=all(background['source_sha256'][n]==h for n,h in digests.items()),
        native_background_and_enter_with_mount_and_cover=background['passed_independent_cover_reference'] and all(background['checks'][n] for n in [
            'native_process_replay','actual_background_enter','background_physically_qualified',
            'cover_closed_with_reference','sample_window_closed_with_reference','native_reference_stays_installed']))
    report=dict(scope=__doc__,acceptance_item='A05',checks=checks,passed=all(checks.values()),
        evidence={n:dict(path=str((root/'analysis'/n/'review.json').relative_to(root)),sha256=sha(root/'analysis'/n/'review.json')) for n in names},
        current_interface_source_sha256=digests,test_source_sha256=sha(root/'test_ftir_process.py'),
        completion_scope='Device operation-state interface, external-contact adapter and private procedure audit only',
        newly_executed_physical_trials=0,robot_sample_installation_qualified=False,
        physical_sample_acquisition_qualified=False,scientific_spectrum_generated=False,
        qualified_complete_experiment=False,complete_measurement_runs=0)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=checks)),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
