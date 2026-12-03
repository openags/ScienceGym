"""Check bounded reaction-direction correction against recorded own-hand loads."""
import argparse
import json
from pathlib import Path

import numpy as np

from centered_grip_cycle import ClosureCentering
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['request','replay','output']:p.add_argument(key,type=Path)
    a=p.parse_args();request=json.loads(a.request.read_text())
    replay=json.loads((a.replay/'review.json').read_text());assert replay['passed']
    with np.load(a.replay/'grip_observer.npz') as z:history=z['history']
    target=history[-1,4:7];force=history[-1,1:4]
    up=np.array([0.,0.,1.]);down=-up
    c=ClosureCentering(request);shift=c.update(force,target,down,up)
    checks=dict(recorded_one_sided_reaction_moves_away_from_upper_support=bool(shift>0.),
        first_correction_rate_bounded=bool(shift<=.001*request['maximum_speed_m_s']))
    reference=ClosureCentering(request)
    checks['balanced_loads_do_not_move_wrist']=reference.update(target,target,down,up)==0.
    checks['proxy_deadband_does_not_move_wrist']=reference.update(target+np.array([.005,0.,0.]),target,down,up)==0.
    opposite=ClosureCentering(request)
    checks['reversed_reaction_reverses_correction']=opposite.update(2*target-force,target,down,up)<0.
    for _ in range(30000):c.update(force,target,down,up)
    checks['position_bound_preserved']=abs(c.shift-request['maximum_shift_m'])<1e-12
    for name,bad_force,bad_normal in [('nan',np.array([np.nan,1.,1.]),down),
        ('tangential',force,np.array([1.,0.,0.])),('unnormalized',force,2*down)]:
        try:ClosureCentering(request).update(bad_force,target,bad_normal,up)
        except (ValueError,RuntimeError):checks[name+'_rejected']=True
        else:checks[name+'_rejected']=False
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,request_sha256=sha(a.request),
        replay_review_sha256=sha(a.replay/'review.json'),observer_sha256=sha(a.replay/'grip_observer.npz'),
        controller_sha256=sha(Path(__file__).with_name('centered_grip_cycle.py')),
        source_sha256=sha(Path(__file__)),physical_execution_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
