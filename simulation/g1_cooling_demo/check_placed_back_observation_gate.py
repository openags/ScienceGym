"""Check the placement image transition with recorded planning camera pixels.

The source view assumes a placed coupon; these tests qualify only image and
clock rejection rules, not physical release or the complete manipulation.
"""
import argparse
import copy
import json
from pathlib import Path

import numpy as np

from copper_back_observation import detect
from device_contact_scope import sha
from placed_back_observation_gate import PlacedBackObservationGate


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('screen',type=Path);p.add_argument('recipe',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();report=json.loads((a.screen/'review.json').read_text());recipe=json.loads(a.recipe.read_text())
    assert report['source_recipe_sha256']==sha(a.recipe)
    source=next(row for row in report['records'] if row['candidate']=='out_0.04_up_0.02_side_-0.06')
    assert source['visible_placed_face'] and source['final_hypothesis_contact_violation'] is None
    file=a.screen/source['frame'];assert source['frame_sha256']==sha(file)
    with np.load(file) as z:args={key:z[key] for key in z.files}
    observed=detect(**args);assert observed==source['observation']
    normal=np.asarray(recipe['support_normal_work']);center=np.asarray(recipe['target_copper_paint_side_face_center_m'])-recipe['preplacement_clearance_m']*normal
    def gate():return PlacedBackObservationGate(center,normal)
    def rejected(g,t,packet,obs):
        try:g.consume(t,packet,obs,True)
        except ValueError:return True
        return False
    checks={};g=gate();first=g.consume(12.,12.,observed,True)
    checks['first_image_alone_incomplete']=first['accepted'] and not g.complete
    second=g.consume(12.5,12.5,observed,True)
    checks['two_fresh_stable_images_accepted']=g.complete and second['first_observation_s']==12.
    g=gate();g.consume(12.,12.,observed,True)
    checks['duplicate_frame_time_rejected']=rejected(g,12.,12.,observed)
    checks['stale_own_packet_rejected']=rejected(gate(),12.,11.999,observed)
    checks['nonfinite_time_rejected']=rejected(gate(),float('nan'),float('nan'),observed)
    g=gate();g.consume(12.,12.,observed,True);g.consume(12.1,12.1,observed,True)
    checks['too_close_images_incomplete']=not g.complete
    g=gate();g.consume(12.,12.,observed,True);g.consume(14.,14.,observed,True)
    checks['blind_interval_does_not_prove_stability']=not g.complete
    g=gate();g.consume(12.,12.,observed,True);g.consume(12.5,12.5,observed,False)
    checks['unsettled_own_pose_breaks_pair']=not g.complete and g.previous is None
    blank=detect(**dict(args,rgb=np.zeros_like(args['rgb'])))
    missing_depth=detect(**dict(args,depth=np.zeros_like(args['depth'])))
    for name,bad in [('blank_image',blank),('missing_depth',missing_depth)]:
        g=gate();g.consume(12.,12.,observed,True);g.consume(12.5,12.5,bad,True);g.consume(13.,13.,observed,True)
        checks[name+'_breaks_pair']=not bad['candidate_found'] and not g.complete
    moved=copy.deepcopy(observed);moved['candidate']['center_m'][1]+=.0005
    g=gate();g.consume(12.,12.,observed,True);event=g.consume(12.5,12.5,moved,True)
    checks['visible_specimen_motion_rejected']=event['accepted'] and not g.complete
    off_support=copy.deepcopy(observed);off_support['candidate']['center_m'][2]+=.003
    g=gate();event=g.consume(12.,12.,off_support,True)
    checks['wrong_support_height_rejected']=not event['accepted'] and not g.complete
    invalid=copy.deepcopy(observed);invalid['candidate']['center_m'][0]=float('nan')
    checks['nonfinite_pose_rejected']=rejected(gate(),12.,12.,invalid)
    checks={k:bool(v) for k,v in checks.items()};a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'placed_back_observation_gate.py','copper_back_observation.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,
        source_screen_sha256=sha(a.screen/'review.json'),source_frame_sha256=sha(file),source_recipe_sha256=sha(a.recipe),
        source_sha256={name:sha(a.output/name) for name in files},physical_release_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
