"""Regression checks after an empty lift was accepted for return planning."""
import argparse
import json
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from observed_sample_lift_gate import review


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('visual_review',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();visual=json.loads(a.visual_review.read_text());checks={};cases=[]
    value=visual['result']
    checks['recorded_empty_lift_evidence_is_visual_only']=visual['native_object_state_read'] is False and value['measured']
    checks['recorded_rim_remains_near_original_support_height']=.001<value['visible_rim_height_over_surrounding_plane_m']<.002
    base=np.array([6.08,.5,.8515]);normal=np.array([0.,0.,1.])
    for label,offset,accepted in [('no_lift',[0,0,0],False),('subthreshold',[0,0,.0049],False),
        ('threshold',[0,0,.005],False),('declared_lift',[0,0,.01],True),('unrelated_high_candidate',[0,0,.021],False),
        ('unrelated_lateral_candidate',[.011,0,.01],False)]:
        row=review(base,normal,dict(candidate_found=True,ambiguous=False,candidate=dict(center_m=(base+offset).tolist())))
        checks[label]=row['accepted']==accepted;cases.append(dict(name=label,result=row))
    checks['missing_observation_rejected']=not review(base,normal,dict(candidate_found=False))['accepted']
    checks['ambiguous_observation_rejected']=not review(base,normal,dict(candidate_found=True,ambiguous=True))['accepted']
    rng=np.random.default_rng(411)
    transformed=[]
    for _ in range(25):
        R=Rotation.random(random_state=rng).as_matrix();translation=rng.uniform(-10,10,3)
        initial=R@base+translation;current=R@(base+[0,0,.01])+translation
        transformed.append(review(initial,R@normal,dict(candidate_found=True,candidate=dict(center_m=current.tolist()))))
    checks['rigid_frame_invariance']=all(r['accepted'] and abs(r['observed_lift_m']-.01)<1e-12 for r in transformed)
    for label,center,axis in [('nonfinite',[0,0,float('nan')],normal),('unnormalized',base,normal*2.)]:
        try:review(center,axis,dict(candidate_found=False));checks[label+'_rejected']=False
        except ValueError:checks[label+'_rejected']=True
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,cases=cases,
        archived_visual_review_sha256=sha(a.visual_review),source_sha256={n:sha(Path(__file__).with_name(n)) for n in
            [Path(__file__).name,'observed_sample_lift_gate.py']},
        robot_execution=False,running_controllers_modified=False,complete_demo_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False)
    for name in report['source_sha256']:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
