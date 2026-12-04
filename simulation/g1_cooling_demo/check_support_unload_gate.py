"""Check public support-load timing and rejection using a recorded load transient.

Synthetic sustained-unloading cases test transition boundaries only. Neither
they nor the recorded observer signal calibrate contact sensing or prove a
new supported placement. Native contact attribution remains required.
"""
import argparse
import json
from pathlib import Path

import numpy as np

from device_contact_scope import sha
from support_unload_gate import SupportUnloadGate


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('proposal',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();request=json.loads(a.proposal.read_text());mass=request['known_specimen_mass_kg']
    with np.load(a.source/'grip_observer.npz') as z:recorded=z['history'].copy()
    series=recorded[(recorded[:,0]>=25.)&(recorded[:,0]<28.5)]
    loads=-(series[:,1]-series[:,2]-series[:,3]);checks={};g=SupportUnloadGate(mass);phase='baseline';decisions=[]
    for i,force in enumerate(loads):
        decision=g.update(i*.001,force,phase,stationary=True);decisions.append(decision)
        if decision=='baseline_ready':phase='descent'
        elif decision=='stop_and_hold':phase='holding'
        elif decision=='resume_slow_search':phase='descent'
    checks['recorded_return_transient_does_not_confirm_support']=not g.confirmed
    checks['recorded_stationary_baseline_established']=g.baseline is not None
    def ready():
        gate=SupportUnloadGate(mass)
        for i in range(501):gate.update(i*.001,.16,'baseline',stationary=True)
        return gate
    g=ready();d=g.update(.501,.16-mass*9.81,'descent')
    checks['first_unloading_stops_motion_without_opening']=d=='stop_and_hold' and not g.confirmed
    for i in range(502,1001):d=g.update(i*.001,.16-mass*9.81,'holding')
    checks['short_hold_cannot_confirm']=not g.confirmed
    d=g.update(1.001,.16-mass*9.81,'holding')
    checks['sustained_half_second_hold_confirms_candidate']=d=='support_candidate_confirmed' and g.confirmed
    g=ready();g.update(.501,.16-mass*9.81,'descent')
    for i in range(502,1502):d=g.update(i*.001,.16,'holding')
    checks['transient_change_requires_slow_retry']=d=='resume_slow_search' and not g.confirmed
    g=SupportUnloadGate(mass)
    for i in range(600):g.update(i*.001,.16,'baseline',stationary=False)
    checks['moving_pose_cannot_tare']=g.baseline is None
    def rejects(g,t,value,phase):
        try:g.update(t,value,phase,stationary=True)
        except (ValueError,RuntimeError):return True
        return False
    checks['missing_sensor_interval_rejected']=rejects(ready(),.502,.16,'descent')
    checks['descent_without_baseline_rejected']=rejects(SupportUnloadGate(mass),0.,.16,'descent')
    checks['nonfinite_load_rejected']=rejects(ready(),.501,float('nan'),'descent')
    checks['excess_support_load_rejected']=rejects(ready(),.501,0.,'descent')
    checks['retare_during_search_rejected']=rejects(ready(),.501,.16,'baseline')
    g=ready();g.update(.501,.16-mass*9.81,'descent')
    checks['continued_descent_after_candidate_rejected']=rejects(g,.502,.16-mass*9.81,'descent')
    checks={k:bool(v) for k,v in checks.items()};a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'support_unload_gate.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        source_observer_sha256=sha(a.source/'grip_observer.npz'),source_proposal_sha256=sha(a.proposal),
        recorded_packets=len(series),recorded_load_projection='Opposed normal-load difference; source return keeps the closing axis vertical.',
        recorded_transition_counts={d:decisions.count(d) for d in set(decisions)},
        source_sha256={name:sha(a.output/name) for name in files},physical_support_detection_calibrated=False,
        complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
