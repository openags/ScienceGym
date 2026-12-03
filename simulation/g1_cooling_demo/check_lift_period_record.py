"""Check public lift decision binding and reject altered native-clock records."""
import argparse
import json
from pathlib import Path
import tempfile

from device_contact_scope import sha
from lift_period_transition import read, command_step


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('output',type=Path)
    out=parser.parse_args().output
    c=dict(physics_timestep_s=.000025,lift_period_refinement=dict(selected_s=.0000125))
    t=dict(time_s=.137,native_step=5480,previous_s=.000025,selected_s=.0000125,
        trigger='public_controller_lift_decision',physical_state_reset=False)
    checks={}
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td);(folder/'events.json').write_text(json.dumps(dict(grasp=[dict(lift_start_s=.137)])))
        def review(entries):
            file=folder/'physics_period_transitions.json';file.write_text(json.dumps(entries))
            return dict(period_transitions_sha256=sha(file),simulated_seconds=.4)
        checks['event_bound_transition']=read(folder,c,review([t]))==t
        checks['pre_transition_command_index']=command_step(.136,.000025,t)==5440
        checks['transition_command_index']=command_step(.137,.000025,t)==5480
        checks['post_transition_command_index']=command_step(.138,.000025,t)==5560
        cases=[('omitted_transition',[]),('duplicate_transition',[t,t]),
            ('one_step_late',[dict(t,native_step=5481)]),
            ('wrong_decision_time',[dict(t,time_s=.138,native_step=5520)]),
            ('state_reset',[dict(t,physical_state_reset=True)]),
            ('private_contact_trigger',[dict(t,trigger='private_contact')]),
            ('unrequested_period',[dict(t,selected_s=.00001)])]
        for name,entries in cases:
            try:read(folder,c,review(entries));checks[name+'_rejected']=False
            except ValueError:checks[name+'_rejected']=True
        report=review([t]);(folder/'physics_period_transitions.json').write_text('[]')
        try:read(folder,c,report);checks['changed_record_rejected']=False
        except ValueError:checks['changed_record_rejected']=True
    out.mkdir(parents=True,exist_ok=False)
    names=[Path(__file__).name,'lift_period_transition.py']
    for name in names:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        source_sha256={n:sha(out/n) for n in names},physical_execution=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
