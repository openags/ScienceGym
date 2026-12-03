"""Author a collision-checked joint path from opening withdrawal to closing.

This is an offline bridge proposal in the unchanged full room. It never writes
states into a running plant and is not continuous-execution evidence.
"""
import argparse
import json
from pathlib import Path
import shutil
import time

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent
SOURCE_BYTES=Path(__file__).read_bytes()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['opening','closing','output']:p.add_argument(n,type=Path)
    p.add_argument('--attempts',type=int,default=1200)
    p.add_argument('--operating-scene',type=Path,
        help='Screen the bridge in a composed world with identical geometry')
    p.add_argument('--target-contract-only',action='store_true',
        help='Plan toward the declared target start without requiring its entire physical skill to have passed')
    p.add_argument('--source-time',type=float,
        help='Use one recorded source state, for example the withdrawn hand after reference installation')
    p.add_argument('--source-prefix',action='store_true',
        help='Allow geometric inspection before a later failed source attempt; never transfer physical qualification')
    p.add_argument('--self-clearance',type=float,default=.001,
        help='Offline self-clearance margin; reference reaching uses 0.5 mm, physical collision bounds remain unchanged')
    a=p.parse_args();opening,closing,out=[getattr(a,n).resolve() for n in ['opening','closing','output']]
    if not .0005<=a.self_clearance<=.002:raise ValueError('Self-clearance must be between 0.5 and 2 mm')
    oc=json.loads((opening/'contract.json').read_text());cc=json.loads((closing/'contract.json').read_text())
    assert oc['world_sha256']==sha(opening/'world.xml') and cc['world_sha256']==sha(closing/'world.xml')
    source_passed=json.loads((opening/'review.json').read_text())['passed_development_diagnostic']
    assert source_passed or (a.source_prefix and a.source_time is not None)
    target_passed=(closing/'review.json').exists() and json.loads((closing/'review.json').read_text())['passed_development_diagnostic']
    if not a.target_contract_only:assert target_passed
    load(oc['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    world=opening/'world.xml'
    if a.operating_scene:
        world=a.operating_scene.resolve()/'world.xml'
        binding=json.loads(world.with_name('binding.json').read_text())
        assert sha(world)==binding['world_sha256'] and binding['passed_model_composition']
        load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
        canonical=mujoco.MjModel.from_xml_path(str(world))
        for source in [opening,closing]:
            comparison=mujoco.MjModel.from_xml_path(str(source/'world.xml'))
            for field in ['body_parentid','body_pos','body_quat','geom_type','geom_bodyid','geom_dataid',
                          'geom_pos','geom_quat','geom_size','mesh_vert','mesh_face','jnt_qposadr','jnt_range']:
                original=getattr(comparison,field);current=getattr(canonical,field)
                assert np.array_equal(current[:len(original)],original),(source,field)
            assert canonical.nq==comparison.nq and canonical.nv==comparison.nv
            if canonical.nbody!=comparison.nbody:
                # Prepared services may add only fixed bodies and external geometry.
                assert np.all(canonical.body_dofnum[comparison.nbody:]==0)
    else:assert oc['world_sha256']==cc['world_sha256']
    m=mujoco.MjModel.from_xml_path(str(world));d=mujoco.MjData(m)
    with np.load(opening/'trace.npz') as z:
        samples=z['samples']
        index=len(samples)-1 if a.source_time is None else int(np.searchsorted(samples[:,0],a.source_time))
        assert index<len(samples) and (a.source_time is None or abs(samples[index,0]-a.source_time)<.0011)
        initial=samples[index,1:1+m.nq].copy();source_time=float(samples[index,0])
        if not source_passed:assert source_time<samples[-1,0]-.001
    target=np.array(cc['initial_qpos'])
    assert np.linalg.norm(target[:2]-np.array(oc['initial_qpos'])[:2])<.001
    selected=[m.joint(j).name for j in m.actuator_trnid[:,0]
        if m.joint(j).name.startswith(('waist_','right_shoulder_','right_elbow_','right_wrist_','right_hand_'))]
    ids=np.array([m.joint(n).id for n in selected]);qa=m.jnt_qposadr[ids]
    source_limits=m.jnt_range[ids];low=source_limits[:,0]+.005;high=source_limits[:,1]-.005
    start=np.clip(initial[qa],low,high);end=np.clip(target[qa],low,high)
    # Retarget the closing wrist to the actual post-opening base/legs. Do not
    # move the root or either foot to match the separate closing initialization.
    d.qpos[:]=target;mujoco.mj_kinematics(m,d)
    wrist_goal=d.site('right_wrist_reference').xpos.copy()
    rotation_goal=d.site('right_wrist_reference').xmat.reshape(3,3).copy()
    movable=np.array([i for i,n in enumerate(selected) if '_hand_' not in n])
    anchor=end[movable].copy()
    def retarget(x):
        d.qpos[:]=initial;d.qpos[qa]=end;d.qpos[qa[movable]]=x;mujoco.mj_kinematics(m,d)
        wrist=d.site('right_wrist_reference')
        return np.r_[(wrist.xpos-wrist_goal)/.01,
            Rotation.from_matrix(rotation_goal@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
            .0001*(x-anchor)]
    fit=least_squares(retarget,anchor,bounds=(low[movable],high[movable]),
        max_nfev=250,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    error=retarget(fit.x);end[movable]=fit.x
    assert np.linalg.norm(error[:3])*.01<.0002 and np.linalg.norm(error[3:6])*.1<.005
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot=np.isin(m.geom_bodyid,list(bodies));names=[m.geom(g).name for g in range(m.ngeom)]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(v['geom']).id for v in imported['parts'] if v['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    m.geom_margin[robot]=np.maximum(m.geom_margin[robot],.003)
    queries=0
    def valid(q):
        nonlocal queries
        queries+=1;d.qpos[:]=initial;d.qpos[qa]=q;mujoco.mj_fwdPosition(m,d)
        for ci in np.flatnonzero(np.any(robot[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];parts=[names[int(g)] for g in c.geom]
            sole=bool(floors.intersection(map(int,c.geom))) and any('ankle_roll_link_collision' in n for n in parts)
            self_contact=bool(np.all(robot[list(c.geom)]))
            clearance=-.001 if sole else a.self_clearance if self_contact else .003
            if c.dist<clearance:return False,dict(parts=parts,distance_m=float(c.dist))
        return True,None
    def edge(x,y):
        count=max(1,int(np.ceil(np.max(abs(y-x))/.015)))
        for fraction in np.linspace(0.,1.,count+1)[1:]:
            ok,_=valid(x+fraction*(y-x))
            if not ok:return False
        return True
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    begun=time.monotonic();start_ok,start_hit=valid(start);end_ok,end_hit=valid(end)
    path=None;attempts=0
    if start_ok and end_ok:
        if edge(start,end):path=[start,end]
        else:
            rng=np.random.default_rng(61107)
            trees=[([start],[-1]),([end],[-1])]
            def extend(tree,goal):
                nodes,parents=tree;near=int(np.argmin(np.linalg.norm(np.array(nodes)-goal,axis=1)))
                delta=goal-nodes[near];length=np.linalg.norm(delta)
                q=nodes[near]+delta*min(1.,.25/max(length,1e-12))
                if not edge(nodes[near],q):return None,False
                nodes.append(q);parents.append(near)
                return len(nodes)-1,length<=.25
            def branch(tree,i):
                nodes,parents=tree;result=[]
                while i!=-1:result.append(nodes[i]);i=parents[i]
                return result[::-1]
            proposal_low=np.maximum(low,np.minimum(start,end)-.7)
            proposal_high=np.minimum(high,np.maximum(start,end)+.7)
            for attempts in range(1,a.attempts+1):
                side=attempts%2;other=1-side
                goal=trees[other][0][-1] if attempts%5==0 else rng.uniform(proposal_low,proposal_high)
                index,_=extend(trees[side],goal)
                if index is None:continue
                destination=trees[side][0][index]
                for _ in range(100):
                    second,reached=extend(trees[other],destination)
                    if second is None:break
                    if reached:
                        first_path=branch(trees[side],index);second_path=branch(trees[other],second)
                        path=(first_path+second_path[-2::-1]) if side==0 else (second_path+first_path[-2::-1])
                        break
                if path is not None:break
                if attempts%100==0:print(json.dumps(dict(attempts=attempts,queries=queries)),flush=True)
            if path:
                for _ in range(100):
                    if len(path)<=2:break
                    i,j=sorted(rng.choice(len(path),2,replace=False))
                    if j>i+1 and edge(path[i],path[j]):path=path[:i+1]+path[j:]
    rows=[]
    if path:
        for x,y in zip(path[:-1],path[1:]):
            count=max(1,int(np.ceil(np.max(abs(y-x))/.015)))
            for u in np.linspace(0,1,count+1)[:-1]:
                q=initial.copy();q[qa]=x+u*(y-x);rows.append(q)
        q=initial.copy();q[qa]=path[-1];rows.append(q)
        assert all(valid(q[qa])[0] for q in rows)
    np.savez_compressed(out/'path.npz',qpos=np.array(rows))
    report=dict(scope=__doc__,passed_geometry=bool(rows),initial_clear=start_ok,initial_obstruction=start_hit,
        target_clear=end_ok,target_obstruction=end_hit,joint_names=selected,
        states=len(rows),waypoints=0 if path is None else len(path),attempts=attempts,queries=queries,
        source_opening_contract_sha256=sha(opening/'contract.json'),source_opening_trace_sha256=sha(opening/'trace.npz'),
        source_closing_contract_sha256=sha(closing/'contract.json'),world_sha256=sha(world),
        target_execution_passed=bool(target_passed),target_contract_only=a.target_contract_only,
        source_opening_world_sha256=oc['world_sha256'],source_target_world_sha256=cc['world_sha256'],
        source_sha256=sha(out/Path(__file__).name),path_sha256=sha(out/'path.npz'),
        exterior_planning_clearance_m=.003,self_planning_clearance_m=a.self_clearance,joint_sampling_step_rad=.015,
        nominal_base_to_opening_terminal_m=(initial[:3]-target[:3]).tolist(),
        closing_wrist_retarget_position_error_m=float(np.linalg.norm(error[:3])*.01),
        closing_wrist_retarget_rotation_error_rad=float(np.linalg.norm(error[3:6])*.1),
        source_final_recorded_time_s=float(np.load(opening/'trace.npz')['samples'][-1,0]),
        source_selected_time_s=source_time,source_requested_time_s=a.source_time,
        source_attempt_passed=bool(source_passed),source_prefix_inspection=a.source_prefix,
        actual_terminal_handoff_checked=False,qualified_continuous_open_close=False,
        seconds=time.monotonic()-begun)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
