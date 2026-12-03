"""Full-lab offline corridor check with recorded G1 and passive-tool postures.

Rigid transport of recorded states exists only in this planning copy. Actual
walking, object retention, localization and station arrival require fresh native
execution. Source grip and room collision thresholds are preserved.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from groot_carry_navigation import yaw


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--aisle-x',type=float,nargs='+',default=[5.3,5.1,5.5])
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve();out.mkdir(exist_ok=False,parents=True)
    contract=json.loads((source/'contract.json').read_text());report=json.loads((source/'review.json').read_text())
    assert report['passed_development_diagnostic'] and contract['world_sha256']==sha(source/'world.xml')
    assert report['trace_sha256']==sha(source/'trace.npz')
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
    with np.load(source/'trace.npz') as z:
        all_rows=z['samples'];initial=z['initial_qpos'];states=all_rows[np.searchsorted(all_rows[:,0],[2.,3.,4.,6.,10.,12.,19.,21.]),1:1+m.nq]
    relevant_bodies={m.body(n).id for n in ['pelvis','tweezer']}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in relevant_bodies:relevant_bodies.add(b)
    tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    fingers={b for b in relevant_bodies if m.body(b).name.startswith('right_hand_')}
    relevant=np.isin(m.geom_bodyid,list(relevant_bodies))
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    tool_qa=int(m.joint('tweezer_free').qposadr[0]);origin=initial[:2];heading=yaw(initial[3:7]);cache={};rows=[];passed=[]
    for aisle in a.aisle_x:
        points=[(origin.copy(),heading),(np.array([aisle,-6.7]),heading),
                (np.array([aisle,-6.7]),np.pi/2),(np.array([aisle,.68]),np.pi/2),
                (np.array([aisle,.68]),heading),(np.array([5.72,.68]),heading)]
        path=[]
        for (start,ra),(end,rb) in zip(points,points[1:]):
            count=max(2,int(np.ceil(np.linalg.norm(end-start)/.1)),int(np.ceil(abs(rb-ra)/.08)))
            path.extend([(start*(1-u)+end*u,ra*(1-u)+rb*u) for u in np.linspace(0.,1.,count+1)])
        failure=None;tested=0
        for i,(position,angle) in enumerate(path):
            if failure:break
            for si,state in enumerate(states):
                d.qpos[:]=initial;d.qpos[:]=state
                R=Rotation.from_euler('z',angle-yaw(state[3:7]));base=np.r_[position,state[2]]
                d.qpos[:3]=base;d.qpos[3:7]=(R*Rotation.from_quat(state[3:7],scalar_first=True)).as_quat(scalar_first=True)
                d.qpos[tool_qa:tool_qa+3]=base+R.apply(state[tool_qa:tool_qa+3]-state[:3])
                d.qpos[tool_qa+3:tool_qa+7]=(R*Rotation.from_quat(state[tool_qa+3:tool_qa+7],scalar_first=True)).as_quat(scalar_first=True)
                mujoco.mj_fwdPosition(m,d);tested+=1
                for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                    c=d.contact[int(ci)];key=tuple(map(int,c.geom))
                    if key not in cache:
                        bs=set(map(int,m.geom_bodyid[list(key)]));names=[m.geom(g).name for g in key]
                        sole=bool(floors.intersection(key)) and any('ankle_roll_link_collision' in n for n in names)
                        grip=bool(bs&tool) and bool(bs&fingers)
                        cache[key]=(names,.001 if sole else .00025 if grip else .00002)
                    names,bound=cache[key]
                    if c.dist < -bound:
                        failure=dict(point=i,posture=si,xy_m=position.tolist(),yaw_rad=angle,parts=names,penetration_m=-float(c.dist));break
                if failure:break
        entry=dict(aisle_x_m=aisle,states_checked=tested,passed=failure is None,failure=failure);rows.append(entry)
        if failure is None:
            requests=[];C=Rotation.from_euler('z',-heading).as_matrix()[:2,:2]
            for position,angle in points[1:]:requests.append(dict(goal_in_initial_heading_m=(C@(position-origin)).tolist(),heading_offset_rad=float(angle-heading),speed_m_s=.1,timeout_s=120.))
            name=f'route_{len(passed):02}.json';(out/name).write_text(json.dumps(requests,indent=2)+'\n');passed.append(name)
        print(json.dumps(entry),flush=True)
    result=dict(scope=__doc__,rows=rows,passing_routes=passed,source_world_sha256=contract['world_sha256'],source_trace_sha256=report['trace_sha256'],
        station_arrival_qualified=False,loaded_navigation_qualified=False,complete_experiment_qualified=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes());(out/'review.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
