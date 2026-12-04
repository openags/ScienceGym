"""Screen added apparatus against recorded robot/tool motion in the full lab.

This is a sampled geometry check, not dynamics in the candidate scene, swept
collision certification, or credit for preparing/using the added apparatus.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha

SOURCE_BYTES=Path(__file__).read_bytes()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('candidate',type=Path);p.add_argument('output',type=Path)
    p.add_argument('runs',type=Path,nargs='+');a=p.parse_args()
    m=mujoco.MjModel.from_xml_path(str(a.candidate/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((a.candidate/'initial_state.json').read_text())
    candidate=json.loads((a.candidate/'review.json').read_text())
    assert candidate['world_sha256']==sha(a.candidate/'world.xml')
    assert candidate['initial_state_sha256']==sha(a.candidate/'initial_state.json')
    d.qpos[:]=initial['qpos'];d.qvel[:]=initial['qvel']
    def tree(name):
        ids={m.body(name).id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in ids:ids.add(b)
        return ids
    added=set().union(*(tree(n) for n in candidate['added_body_names']))
    moving=tree('pelvis')|tree('tweezer')|{m.body('optical_witness_white').id}
    summaries=[]
    for run in a.runs:
        c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
        assert r['passed_development_diagnostic'] and r['trace_sha256']==sha(run/'trace.npz')
        assert c['world_sha256']==sha(run/'world.xml')
        source=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
        old_indices=[];new_indices=[]
        for j in range(source.njnt):
            target=m.joint(source.joint(j).name).id
            size=7 if source.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 4 if source.jnt_type[j]==mujoco.mjtJoint.mjJNT_BALL else 1
            old_indices.extend(range(source.jnt_qposadr[j],source.jnt_qposadr[j]+size))
            new_indices.extend(range(m.jnt_qposadr[target],m.jnt_qposadr[target]+size))
        with np.load(run/'trace.npz') as z:samples=z['samples']
        indices=np.unique(np.r_[np.arange(0,len(samples),5),len(samples)-1])
        violations=[];near_contacts=[]
        for i in indices:
            row=samples[i];d.qpos[new_indices]=row[1:1+source.nq][old_indices]
            mujoco.mj_kinematics(m,d);mujoco.mj_collision(m,d)
            for contact in d.contact:
                bs=set(map(int,m.geom_bodyid[contact.geom]))
                if not (bs&added and bs&moving):continue
                entry=dict(time_s=float(row[0]),parts=[m.geom(int(g)).name for g in contact.geom],distance_m=float(contact.dist))
                if len(near_contacts)<20:near_contacts.append(entry)
                if contact.dist<-.00002 and len(violations)<20:violations.append(entry)
        summaries.append(dict(run=str(run.resolve()),source_review_sha256=sha(run/'review.json'),
            source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
            sampled_states=len(indices),maximum_sample_interval_s=float(np.max(np.diff(samples[indices,0]))),
            new_contact_candidates=near_contacts,violations=violations,passed_sampled_geometry=not violations))
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(SOURCE_BYTES)
    result=dict(scope=__doc__,passed_sampled_geometry=all(s['passed_sampled_geometry'] for s in summaries),runs=summaries,
        candidate_world_sha256=sha(a.candidate/'world.xml'),candidate_initial_state_sha256=sha(a.candidate/'initial_state.json'),
        source_sha256=sha(a.output/Path(__file__).name),source_motion_unchanged=True,
        full_candidate_dynamics_executed=False,continuous_swept_clearance_qualified=False,
        added_tool_grasp_access_qualified=False,owner_accepted=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed_sampled_geometry'],sampled_states=sum(s['sampled_states'] for s in summaries))),flush=True)
    raise SystemExit(0 if result['passed_sampled_geometry'] else 1)


if __name__=='__main__':main()
