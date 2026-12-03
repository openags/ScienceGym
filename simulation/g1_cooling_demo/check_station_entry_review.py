"""Reject missing, unsafe and delayed entry evidence without changing physics limits."""
import argparse
import copy
import json
from pathlib import Path

from device_contact_scope import sha
from station_entry_review import handoff_checks


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['preparation','plan','output']:p.add_argument(n,type=Path)
    a=p.parse_args();c=json.loads((a.preparation/'contract.json').read_text());plan=json.loads((a.plan/'review.json').read_text())
    event=dict(kind='sensor_based_station_entry_arm_plan',time_s=100.,plan=plan,
        localization=plan['localization'],plant_reset=False,object_pose_input=False)
    checks=dict(declared_16_second_arm_interval=all(handoff_checks(c,[event],100.,116.).values()),
        next_depth_frame_wait_bounded=all(handoff_checks(c,[event],100.,116.5).values()),
        missing_entry_rejected=not all(handoff_checks(c,[],100.,116.).values()),
        duplicate_entry_rejected=not all(handoff_checks(c,[event,event],100.,116.).values()),
        omitted_motion_rejected=not all(handoff_checks(c,[event],100.,100.1).values()),
        excessive_wait_rejected=not all(handoff_checks(c,[event],100.,117.).values()))
    for key in ['plant_reset','object_pose_input']:
        bad=copy.deepcopy(event);bad[key]=True
        checks[key+'_rejected']=not all(handoff_checks(c,[bad],100.,116.).values())
    bad=copy.deepcopy(event);bad['plan']['selected']['route_sweep']['passed']=False
    checks['unsafe_sweep_rejected']=not all(handoff_checks(c,[bad],100.,116.).values())
    old=copy.deepcopy(c);old['carrying_station_arrival_contract']['request'].pop('prepare_carried_arm_entry')
    checks['old_immediate_handoff_preserved']=all(handoff_checks(old,[],100.,100.2).values())
    checks['old_delayed_handoff_rejected']=not all(handoff_checks(old,[],100.,116.).values())
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,source_sha256=sha(Path(__file__).with_name('station_entry_review.py')),
        preparation_contract_sha256=sha(a.preparation/'contract.json'),plan_review_sha256=sha(a.plan/'review.json'),
        physical_execution=False,complete_route_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
