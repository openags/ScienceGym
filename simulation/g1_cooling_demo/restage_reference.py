"""Author a new reference/cup staging candidate on the existing FTIR worktop.

Only the initial locations of the two free objects change. Their local fit,
geometry, mass and contact laws remain identical. Translation of a previously
checked local grasp preserves its local checks, not room access or dynamics.
This is pre-experiment layout authoring, never runtime teleportation.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','grasp','output_scene','output_grasp']:p.add_argument(n,type=Path)
    p.add_argument('--xy',nargs=2,type=float,required=True)
    a=p.parse_args();scene,grasp,out,gout=[getattr(a,n).resolve() for n in ['scene','grasp','output_scene','output_grasp']]
    b=json.loads((scene/'binding.json').read_text());initial=json.loads((scene/'initial_state.json').read_text())
    gc=json.loads((grasp/'contract.json').read_text());gr=json.loads((grasp/'review.json').read_text())
    assert b['world_sha256']==gc['source_world_sha256']==sha(scene/'world.xml')
    assert b['initial_state_sha256']==gc['source_initial_state_sha256']==sha(scene/'initial_state.json')
    assert gr['contract_sha256']==sha(grasp/'contract.json')
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m);d.qpos[:]=initial['qpos']
    mujoco.mj_forward(m,d);old=d.body('pike_reference').xpos.copy();delta=np.r_[np.array(a.xy)-old[:2],0.]
    qbefore=d.qpos.copy();changed=[]
    for name in ['pike_reference','pike_reference_cap']:
        joint=m.joint(name+'_free');idx=np.arange(joint.qposadr[0],joint.qposadr[0]+3)
        d.qpos[idx]+=delta;changed.extend(idx.tolist())
    assert np.array_equal(np.delete(qbefore,changed),np.delete(d.qpos,changed))
    mujoco.mj_fwdPosition(m,d)
    selected={m.body(n).id for n in ['pike_reference','pike_reference_cap']};hits=[];supports=[]
    for c in d.contact:
        if not selected.intersection(map(int,m.geom_bodyid[c.geom])):continue
        names=[m.geom(int(g)).name for g in c.geom]
        if c.dist<-.00002:hits.append(dict(parts=names,penetration_m=-float(c.dist)))
        if 'lab_part_1514' in names:supports.append(names)
    cap=m.body('pike_reference_cap').id;cap_vertices=[]
    for g in range(m.ngeom):
        if m.geom_bodyid[g]!=cap or not(m.geom_contype[g] or m.geom_conaffinity[g]):continue
        mid=m.geom_dataid[g];v=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
        cap_vertices.extend(v@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g])
    v=np.array(cap_vertices);gid=m.geom('lab_part_1514').id;mid=m.geom_dataid[gid]
    bench=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]@d.geom_xmat[gid].reshape(3,3).T+d.geom_xpos[gid]
    edge=float(np.min(np.r_[v[:,:2].min(0)-bench[:,:2].min(0),bench[:,:2].max(0)-v[:,:2].max(0)]))
    checks=dict(no_excessive_initial_contacts=not hits,cup_contacts_existing_worktop=bool(supports),worktop_edge_clearance=edge>=.005)
    out.mkdir(parents=True,exist_ok=False);gout.mkdir(parents=True,exist_ok=False)
    shutil.copyfile(scene/'world.xml',out/'world.xml');shutil.copyfile(__file__,out/Path(__file__).name)
    initial['qpos']=d.qpos.tolist();initial['authored_initial_condition']=True
    (out/'initial_state.json').write_text(json.dumps(initial,indent=2)+'\n')
    b.update(scope=__doc__,initial_state_sha256=sha(out/'initial_state.json'),upstream_scene=str(scene),
        upstream_binding_sha256=sha(scene/'binding.json'),builder_sha256=sha(out/Path(__file__).name),
        reference_staging_translation_m=delta.tolist(),reference_staging_xy_m=a.xy,
        passed_initial_support_clearance=all(checks.values()),initial_excessive_contacts=hits,
        complete_room_dynamic_support_checked=False,full_robot_access_checked=False,
        physical_pickup_executed=False,owner_scene_acceptance=None,qualification_transfer_allowed=False,
        continuous_execution_qualified=False)
    (out/'binding.json').write_text(json.dumps(b,indent=2)+'\n')
    candidates=deepcopy(gr['candidates'])
    for c in candidates:
        c['wrist_work_position_m']=(np.array(c['wrist_work_position_m'])+delta).tolist()
        for contact in c['contacts']:contact['holder_contact_work_m']=(np.array(contact['holder_contact_work_m'])+delta).tolist()
    gc.update(scope=__doc__,source_initial_state_sha256=sha(out/'initial_state.json'),
        source_grasp_contract_sha256=sha(grasp/'contract.json'),source_grasp_review_sha256=sha(grasp/'review.json'),
        staging_binding_sha256=sha(out/'binding.json'),translation_m=delta.tolist(),
        source_sha256=sha(out/Path(__file__).name))
    (gout/'contract.json').write_text(json.dumps(gc,indent=2)+'\n')
    result=dict(scope=__doc__,contract_sha256=sha(gout/'contract.json'),accepted_count=len(candidates),
        candidates=candidates,local_grasp_checks_preserved_by_rigid_translation=True,
        native_room_initial_checks={k:bool(v) for k,v in checks.items()},cup_worktop_edge_clearance_m=edge,
        initial_obstructions=hits,qualified_grasp=False,full_body_checked=False,scene_adopted=False)
    (gout/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(checks=checks,cup_edge_clearance_m=edge,obstructions=hits)),flush=True)
    raise SystemExit(0 if all(checks.values()) else 1)


if __name__=='__main__':main()
