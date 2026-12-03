"""Screen an alternative back-face pickup without changing the demo scene.

Inside an offline planning copy only, test a small slide of the original
paint-up coupon toward the existing bench edge, then bring the existing
6.5 mm vacuum cup underneath its uncoated back. This does not execute the
slide, establish stability/sealing, or prove a held-pen robot pose is reachable.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def vertices(model,data,name):
    gid=model.geom(name).id;mid=int(model.geom_dataid[gid])
    start=int(model.mesh_vertadr[mid]);count=int(model.mesh_vertnum[mid])
    return model.mesh_vert[start:start+count]@data.geom_xmat[gid].reshape(3,3).T+data.geom_xpos[gid]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();c=json.loads((a.source/'contract.json').read_text());assert c['world_sha256']==sha(a.source/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    initial=np.asarray(c['initial_qpos']);d.qpos[:]=initial;mujoco.mj_forward(m,d)
    coupon=m.body('optical_witness_white').id;cup=m.body('vacuum_pen_lip').id;pen=m.body('vacuum_pen').id
    pen_bodies={pen}
    for b in range(pen+1,m.nbody):
        if int(m.body_parentid[b]) in pen_bodies:pen_bodies.add(b)
    relevant=np.isin(m.geom_bodyid,list(pen_bodies))
    copper=vertices(m,d,'optical_copper_witness');center=(copper.min(0)+copper.max(0))/2
    plane=copper[:,2].min();front=float(vertices(m,d,'lab_part_429')[:,0].min())
    orientation=d.xmat[coupon].reshape(3,3).copy();qa=int(m.joint('optical_witness_white_free').qposadr[0])
    pa=int(m.joint('vacuum_pen_free').qposadr[0]);body_to_lip=d.xmat[pen].reshape(3,3).T@(d.xpos[cup]-d.xpos[pen])
    rows=[];paths={}
    for slide in [0.,.0015,.002,.0025,.003,.004]:
        candidate_center=center-np.array([slide,0.,0.])
        # Keep the outer lip outside the bench; fit the whole original cup
        # within the circular copper back, retaining a 0.25 mm edge margin.
        target=np.array([front-.00325-.00025,center[1],plane-.00002])
        radial=float(np.linalg.norm(target[:2]-candidate_center[:2]))
        for yaw in [0.,180.]:
            R=orientation@Rotation.from_euler('z',yaw,degrees=True).as_matrix()
            d.qpos[:]=initial;d.qpos[qa]-=slide
            contact_failures=[];poses=[];clearance=radial+.00325<=.0125-.00025
            for phase,fraction in [('approach',x) for x in np.linspace(0.,1.,21)]+[('rise',x) for x in np.linspace(0.,1.,21)[1:]]:
                lip=target+np.array([-.04*(1-fraction) if phase=='approach' else 0.,0.,-.005 if phase=='approach' else -.005*(1-fraction)])
                root=lip-R@body_to_lip;d.qpos[pa:pa+7]=np.r_[root,Rotation.from_matrix(R).as_quat(scalar_first=True)]
                mujoco.mj_forward(m,d);bad=[]
                for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                    ct=d.contact[int(ci)];bodies=set(map(int,m.geom_bodyid[ct.geom]))
                    if bodies<=pen_bodies:continue
                    if ct.dist<-.00002:
                        bad.append(dict(parts=[m.geom(int(g)).name for g in ct.geom],penetration_m=-float(ct.dist)))
                if bad:contact_failures.append(dict(phase=phase,fraction=float(fraction),contacts=bad));break
                poses.append(d.qpos[pa:pa+7].copy())
            key=f'slide_{slide:.4f}_yaw_{yaw:.0f}';paths[key]=np.asarray(poses)
            row=dict(candidate=key,offline_slide_m=slide,pen_yaw_degrees=yaw,
                full_cup_inside_copper_with_0_25mm_margin=clearance,
                specimen_center_inboard_of_bench_m=float(candidate_center[0]-front),
                original_coupon_overhang_m=float(.0125-(candidate_center[0]-front)),
                pen_approach_samples=len(poses),contact_failures=contact_failures,
                passing_tool_only_geometry=bool(clearance and not contact_failures),
                pen_root_target_qpos=np.r_[target-R@body_to_lip,Rotation.from_matrix(R).as_quat(scalar_first=True)].tolist())
            rows.append(row);print(json.dumps(row),flush=True)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(a.output/'offline_pen_paths.npz',**paths)
    report=dict(scope=__doc__,source_world_sha256=sha(a.source/'world.xml'),source_contract_sha256=sha(a.source/'contract.json'),
        source_sha256=sha(__file__),rows=rows,passing_tool_only_candidates=sum(r['passing_tool_only_geometry'] for r in rows),
        original_scene_changed=False,original_geometry_rescaled=False,robot_reach_checked=False,
        sample_slide_executed=False,suction_or_support_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
