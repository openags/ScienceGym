"""Check unchanged original state and replay the new apparatus support fixture.

The fixture contains the original architecture and added apparatus only. Its
gravity-only settling is not a full-robot execution or owner scene acceptance.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','candidate','output']:p.add_argument(n,type=Path)
    a=p.parse_args();run=a.candidate;r=json.loads((run/'review.json').read_text())
    assert r['passed_composition'] and r['passive_support_passed']
    for key,file in [('world_sha256','world.xml'),('initial_state_sha256','initial_state.json'),
        ('passive_fixture_sha256','passive_support_fixture.xml'),('passive_trace_sha256','passive_support_trace.npz')]:assert r[key]==sha(run/file)
    assert r['source_scene_world_sha256']==sha(a.scene/'world.xml')
    old=mujoco.MjModel.from_xml_path(str(a.scene/'world.xml'));od=mujoco.MjData(old)
    original=json.loads((a.scene/'initial_state.json').read_text());od.qpos[:]=original['qpos'];od.qvel[:]=original['qvel'];mujoco.mj_forward(old,od)
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((run/'initial_state.json').read_text());d.qpos[:]=initial['qpos'];d.qvel[:]=initial['qvel'];mujoco.mj_forward(m,d)
    states=all(np.array_equal(od.joint(j).qpos,d.joint(old.joint(j).name).qpos) and
        np.array_equal(od.joint(j).qvel,d.joint(old.joint(j).name).qvel) for j in range(old.njnt))
    unchanged={}
    for prefix,count,fields in [
        ('geom',old.ngeom,['pos','quat','size','type','contype','conaffinity','group']),
        ('body',old.nbody,['mass','inertia','ipos','iquat']),
        ('jnt',old.njnt,['range','limited','stiffness'])]:
        getter='joint' if prefix=='jnt' else prefix
        for field in fields:
            name=prefix+'_'+field;oa=getattr(old,name);na=getattr(m,name)
            unchanged[name]=all(np.array_equal(oa[i],na[getattr(m,getter)(getattr(old,getter)(i).name).id]) for i in range(count))
    fixture=mujoco.MjModel.from_xml_path(str(run/'passive_support_fixture.xml'));fd=mujoco.MjData(fixture)
    with np.load(run/'passive_support_trace.npz') as z:trace={k:z[k] for k in z.files}
    fd.qpos[:]=trace['initial_qpos'];fd.qvel[:]=trace['initial_qvel'];mujoco.mj_forward(fixture,fd)
    fixture_geometry=all(np.allclose(fd.geom_xpos[g],d.geom(fixture.geom(g).name).xpos,atol=1e-12,rtol=0.) and
        np.allclose(fd.geom_xmat[g],d.geom(fixture.geom(g).name).xmat,atol=1e-12,rtol=0.) for g in range(fixture.ngeom))
    initial_fixture_matches=all(np.array_equal(fd.joint(j).qpos,d.joint(fixture.joint(j).name).qpos) and
        np.array_equal(fd.joint(j).qvel,d.joint(fixture.joint(j).name).qvel) for j in range(fixture.njnt))
    roots={};support={n:0. for n in r['added_body_names']}
    for n in support:
        children={fixture.body(n).id}
        for b in range(fixture.nbody):
            if int(fixture.body_parentid[b]) in children:children.add(b)
        roots.update({b:n for b in children})
    qerror=verror=0.;peak=0.;index=0;force=np.zeros(6)
    support_path=r.get('support_edges_mode')=='connected_load_path_to_architecture'
    for step in range(5000):
        mujoco.mj_step(fixture,fd);loads={n:0. for n in support};adjacency={n:set() for n in support};ground=set()
        for ci,c in enumerate(fd.contact):
            bs=list(map(int,fixture.geom_bodyid[c.geom]));items={roots[b] for b in bs if b in roots}
            if not items:continue
            peak=max(peak,-float(c.dist));mujoco.mj_contactForce(fixture,fd,ci,force)
            if any(b not in roots for b in bs):
                for n in items:loads[n]+=max(0.,float(force[0]))
            if support_path and force[0]>.001:
                if any(b not in roots for b in bs):ground.update(items)
                elif len(items)==2:
                    first,second=items;adjacency[first].add(second);adjacency[second].add(first)
        if support_path:
            pending=list(ground)
            while pending:
                name=pending.pop()
                for neighbor in adjacency[name]-ground:ground.add(neighbor);pending.append(neighbor)
        if fd.time>.5:
            for n,v in loads.items():
                if (n in ground if support_path else v>.001):support[n]+=fixture.opt.timestep
        if step%5==0:
            row=trace['samples'][index];assert abs(row[0]-fd.time)<1e-10
            qerror=max(qerror,float(np.max(abs(row[1:1+fixture.nq]-fd.qpos))))
            verror=max(verror,float(np.max(abs(row[1+fixture.nq:]-fd.qvel))));index+=1
    checks=dict(original_qpos_qvel_preserved=states,original_geometry_dynamics_preserved=all(unchanged.values()),
        fixture_geometries_match_candidate=fixture_geometry,fixture_initial_state_matches=initial_fixture_matches,
        exact_qpos_replay=qerror<1e-9,exact_qvel_replay=verror<1e-8,all_states_compared=index==len(trace['samples']),
        all_added_items_supported=all(v>.49 for v in support.values()),support_penetration=peak<.00002,
        settled=np.max(abs(fd.qvel))<.01,no_welds_or_mocap=fixture.neq==fixture.nmocap==0,
        gravity_only=fixture.nu==0 and not np.any(fd.qfrc_applied) and not np.any(fd.xfrc_applied),
        no_warning=not np.any(fd.warning.number))
    result=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        original_fields=unchanged,maximum_qpos_error=qerror,maximum_qvel_error=verror,maximum_penetration_m=peak,
        support_seconds=support,native_steps=5000,source_review_sha256=sha(run/'review.json'),
        source_world_sha256=sha(run/'world.xml'),source_initial_state_sha256=sha(run/'initial_state.json'),
        passive_trace_sha256=sha(run/'passive_support_trace.npz'),owner_accepted=False,
        support_criterion='Loaded contact path to architecture' if support_path else 'Direct architecture contact load',
        robot_preparation_qualified=False,full_robot_execution_qualified=False,complete_demo_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result['source_sha256']=sha(a.output/Path(__file__).name)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
