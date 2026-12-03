"""Check balanced closing commands against observed loads and physical identities."""
import argparse
import json
from pathlib import Path

import numpy as np

from device_contact_scope import sha
from gravity_balanced_grip import balanced_targets


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('diagnostic',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    review=json.loads(a.diagnostic.read_text());open_load=np.asarray(review['records'][0]['force_proxy_n'])
    net=float(open_load[0]-sum(open_load[1:]));base=np.array([1.85,.8325,1.0175])
    target=balanced_targets(base,net);changed=balanced_targets(base,net-.02)
    checks=dict(mean_opposing_squeeze_unchanged=abs((target[0]+sum(target[1:]))/2-1.85)<1e-12,
        observed_initial_imbalance_preserved=abs(target[0]-sum(target[1:])-net)<1e-12,
        gravity_change_compensated=abs(changed[0]-sum(changed[1:])-(net-.02))<1e-12,
        opposing_distribution_preserved=np.allclose(target[1:]/sum(target[1:]),[.45,.55]),
        each_closing_target_above_observed_open=np.all(target>open_load),
        original_load_envelope=min(target)>.1 and max(target)<4,
        balanced_zero_imbalance_unchanged=np.allclose(balanced_targets(base,0.),base))
    for name,value in [('unsafe',100.),('nonfinite',float('nan'))]:
        try:balanced_targets(base,value);checks[name+'_rejected']=False
        except ValueError:checks[name+'_rejected']=True
    checks={k:bool(v) for k,v in checks.items()}
    result=dict(scope='Public force-balance algebra and safety-bound checks on observed open loads; no physical manipulation qualification.',
        passed=all(checks.values()),checks=checks,source_diagnostic_sha256=sha(a.diagnostic),
        source_module_sha256=sha(Path(__file__).with_name('gravity_balanced_grip.py')),
        open_force_proxy_n=open_load.tolist(),old_closed_force_proxy_n=base.tolist(),
        balanced_closed_force_proxy_n=target.tolist(),physical_execution=False,qualified_sample_handling=False)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
