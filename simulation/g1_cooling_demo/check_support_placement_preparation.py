"""Prepare the placement controller on a declared offline end-of-turn hypothesis.

The own posture and image come from public planning, while the original load
observer comes from the actual pre-turn export. They are deliberately not
claimed as a continuous executed handoff. No physical model is loaded, and
these mixed planning inputs must never initialize a claimed robot execution.
The later runtime must use a fresh successful-turn sensor-history export.
"""
import argparse
import copy
import json
from pathlib import Path

import mujoco
import numpy as np

from copper_back_precision import detect
from device_contact_scope import sha
from observed_rim_flip_planning import frame
from observed_support_placement import ObservedSupportPlacement


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['inputs','plan','frames','recipe','proposal','output']:p.add_argument(name,type=Path)
    a=p.parse_args();er=json.loads((a.inputs/'review.json').read_text());pr=json.loads((a.plan/'review.json').read_text())
    fr=json.loads((a.frames/'review.json').read_text());proposal=json.loads(a.proposal.read_text())
    assert er['passed'] and er['inputs_sha256']==sha(a.inputs/'inputs.json') and er['own_state_sha256']==sha(a.inputs/'own_state.npz')
    assert er['public_model_sha256']==sha(er['public_model']) and pr['public_model_sha256']==er['public_model_sha256']
    assert pr['paths_sha256']==sha(a.plan/'paths.npz') and pr['request_sha256']==sha(a.recipe)
    assert proposal['source_recipe_sha256']==sha(a.recipe)
    for evidence in proposal['evidence'].values():assert sha(evidence['path'])==evidence['sha256']
    m=mujoco.MjModel.from_xml_path(er['public_model']);own=mujoco.MjData(m)
    exported=json.loads((a.inputs/'inputs.json').read_text());recipe=json.loads(a.recipe.read_text())
    with np.load(a.plan/'paths.npz') as z:path=z['own_path'].copy()
    image=next(row for row in fr['records'] if row['index']==44);file=a.frames/image['frame'];assert sha(file)==image['sha256']
    with np.load(file) as z:args={k:z[k] for k in z.files}
    args['bounds']=args['bounds'].copy();args['bounds'][1,2]+=.07
    observation=detect(**args);assert observation['candidate_found']
    own.qpos[:]=path[44];mujoco.mj_forward(m,own);wrist=frame(own.site('right_wrist_reference'))
    candidate=observation['candidate'];memory=dict(observation=dict(accepted=True,observation=observation),
        back_center_in_own_wrist_m=(wrist[:3,:3].T@(np.asarray(candidate['center_m'])-wrist[:3,3])).tolist(),
        back_normal_in_own_wrist=(wrist[:3,:3].T@np.asarray(candidate['normal_toward_camera'])).tolist(),
        known_copper_thickness_m=.0005,native_object_pose_input=False,from_planning_image_only=True)
    exported.update(retained_back_memory=memory,completed_flip_recipe=recipe)
    own.qpos[:]=path[-1];own.qvel[:]=0.;mujoco.mj_forward(m,own);before=own.qpos.copy()
    with np.load(a.inputs/'own_state.npz') as z:torque=z['torque'].copy()
    actor=ObservedSupportPlacement(m,own,torque,exported,proposal);records=[];paths={}
    try:
        goals=[('align_retained_face',actor.aligned.copy()),('lower_above_support',actor.release_goal.copy())]
        clear=actor.release_goal.copy();clear[:3,3]+=.004*actor.outward
        raised=clear.copy();raised[:3,3]+=.02*actor.normal
        viewed=actor.release_goal.copy();viewed[:3,3]+=.04*actor.outward+.02*actor.normal-.06*actor.sideways
        goals += [('clear_rim',clear),('raise_clear',raised),('move_for_placed_back_view',viewed)]
        for name,target in goals:
            if name!='align_retained_face':actor._move(name,0.,target,5.)
            opened=[]
            for q in actor.motion_plan:
                probe=mujoco.MjData(m);probe.qpos[:]=q;mujoco.mj_forward(m,probe)
                force,_=actor.grip_feedback.open_target(probe);opened.append(force)
            paths[name]=actor.motion_plan.copy();paths[name+'_wrists']=actor.motion_wrists.copy()
            actor.d.qpos[:]=actor.motion_plan[-1];actor.d.qvel[:]=0.;mujoco.mj_forward(m,actor.d)
            records.append(dict(phase=name,public_planning=copy.deepcopy(actor.events[-1]['planning']),
                minimum_oriented_open_target_n=float(np.min(opened)),maximum_oriented_open_target_n=float(np.max(opened))))
        checks=dict(all_five_public_phases_planned=len(records)==5,
            original_input_own_state_unchanged=np.array_equal(own.qpos,before),
            all_open_targets_within_original_bounds=all(r['minimum_oriented_open_target_n']>.1 and r['maximum_oriented_open_target_n']<4. for r in records),
            all_source_body_states_absent=not any(m.body(i).name in {'tweezer','optical_witness_white','vacuum_pen'} for i in range(m.nbody)))
        checks={k:bool(v) for k,v in checks.items()}
        a.output.mkdir(parents=True,exist_ok=False);np.savez_compressed(a.output/'public_paths.npz',**paths)
        files=[Path(__file__).name,'observed_support_placement.py','public_placement_path.py',
            'support_unload_gate.py','placed_back_observation_gate.py','copper_back_precision.py']
        for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
        review=dict(scope=__doc__,passed_public_preparation=all(checks.values()),checks=checks,records=records,
            source_input_review_sha256=sha(a.inputs/'review.json'),source_plan_review_sha256=sha(a.plan/'review.json'),
            source_frame_sha256=sha(file),source_proposal_sha256=sha(a.proposal),public_model_sha256=er['public_model_sha256'],
            paths_sha256=sha(a.output/'public_paths.npz'),source_sha256={name:sha(a.output/name) for name in files},
            initialized_runtime_inputs_exported=False,physical_model_loaded=False,release_executed=False,complete_demo_qualified=False)
        (a.output/'review.json').write_text(json.dumps(review,indent=2)+'\n');print(json.dumps(review),flush=True)
        if not review['passed_public_preparation']:raise SystemExit(1)
    finally:actor.close()


if __name__=='__main__':main()
