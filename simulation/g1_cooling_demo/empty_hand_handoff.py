"""Screen an empty-hand transition from an actual whole-scene snapshot.

This private geometric planner operates on a model copy. The returned robot
targets never change a live plant state. It is not a sensor-isolated policy.
"""
from copy import copy
import time

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation


def plan(model, initial_qpos, authored_target, floor_names, *, attempts=1200,
         self_clearance=.0005, seed=61107):
    started=time.monotonic()
    m=copy(model);d=mujoco.MjData(m)
    initial=np.array(initial_qpos,copy=True);target=np.asarray(authored_target)
    if initial.shape!=(m.nq,) or target.shape!=(m.nq,):raise ValueError('Wrong full-scene state dimension')
    selected=[m.joint(j).name for j in m.actuator_trnid[:,0] if m.joint(j).name.startswith(
        ('waist_','right_shoulder_','right_elbow_','right_wrist_','right_hand_'))]
    ids=np.array([m.joint(n).id for n in selected]);qa=m.jnt_qposadr[ids]
    low=m.jnt_range[ids,0]+.005;high=m.jnt_range[ids,1]-.005
    start=np.clip(initial[qa],low,high);end=np.clip(target[qa],low,high)
    d.qpos[:]=target;mujoco.mj_kinematics(m,d)
    wrist_goal=d.site('right_wrist_reference').xpos.copy()
    rotation_goal=d.site('right_wrist_reference').xmat.reshape(3,3).copy()
    movable=np.array([i for i,n in enumerate(selected) if '_hand_' not in n])
    anchor=end[movable].copy()
    def residual(x):
        d.qpos[:]=initial;d.qpos[qa]=end;d.qpos[qa[movable]]=x;mujoco.mj_kinematics(m,d)
        wrist=d.site('right_wrist_reference')
        return np.r_[(wrist.xpos-wrist_goal)/.01,
            Rotation.from_matrix(rotation_goal@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
            .0001*(x-anchor)]
    fit=least_squares(residual,anchor,bounds=(low[movable],high[movable]),
        max_nfev=250,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    error=residual(fit.x);end[movable]=fit.x
    pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
    report=dict(scope=__doc__,passed_geometry=False,position_error_m=pe,rotation_error_rad=re,
        joint_names=selected,exterior_clearance_m=.003,self_clearance_m=self_clearance,
        sampling_step_rad=.015,live_plant_state_written=False,physical_execution=False)
    if pe>=.0002 or re>=.005:
        return np.empty((0,m.nq)),dict(report,failure='Wrist unreachable from the actual base and legs')
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot=np.isin(m.geom_bodyid,list(bodies));names=tuple(m.geom(g).name for g in range(m.ngeom))
    floors={m.geom(n).id for n in floor_names}
    m.geom_margin[robot]=np.maximum(m.geom_margin[robot],.003)
    queries=0
    def valid(q):
        nonlocal queries
        queries+=1;d.qpos[:]=initial;d.qpos[qa]=q;mujoco.mj_fwdPosition(m,d)
        for ci in np.flatnonzero(np.any(robot[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];g=list(map(int,c.geom));parts=[names[i] for i in g]
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            self_contact=bool(np.all(robot[g]))
            clearance=-.001 if sole else self_clearance if self_contact else .003
            if c.dist<clearance:return False,dict(parts=parts,distance_m=float(c.dist))
        return True,None
    def edge(x,y):
        count=max(1,int(np.ceil(np.max(abs(y-x))/.015)))
        return all(valid(x+u*(y-x))[0] for u in np.linspace(0.,1.,count+1)[1:])
    start_ok,start_hit=valid(start);end_ok,end_hit=valid(end)
    path=None;iterations=0
    if start_ok and end_ok:
        if edge(start,end):path=[start,end]
        else:
            rng=np.random.default_rng(seed);trees=[([start],[-1]),([end],[-1])]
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
            for iterations in range(1,attempts+1):
                side=iterations%2;other=1-side
                goal=trees[other][0][-1] if iterations%5==0 else rng.uniform(proposal_low,proposal_high)
                index,_=extend(trees[side],goal)
                if index is None:continue
                for _ in range(100):
                    second,reached=extend(trees[other],trees[side][0][index])
                    if second is None:break
                    if reached:
                        first_path=branch(trees[side],index);second_path=branch(trees[other],second)
                        path=first_path+second_path[-2::-1] if side==0 else second_path+first_path[-2::-1]
                        break
                if path is not None:break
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
        if not all(valid(q[qa])[0] for q in rows):raise RuntimeError('Inconsistent handoff path screen')
    report.update(passed_geometry=bool(rows),initial_clear=start_ok,initial_obstruction=start_hit,
        target_clear=end_ok,target_obstruction=end_hit,states=len(rows),waypoints=0 if path is None else len(path),
        attempts=iterations,queries=queries,wall_seconds=time.monotonic()-started)
    return np.array(rows).reshape((-1,m.nq)),report
