"""Check whole-G1 access to an authored reference-holder grasp in the full room.

Static authoring only. The reference and protective cup retain their original
states. A vertical wrist approach is checked with the proposed finger posture;
grip opening, native load transfer and continuous operation remain separate.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_hand import ArmIK

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','grasp','robot_model','output']:p.add_argument(name,type=Path)
    p.add_argument('--base-x',type=float,nargs='+',default=[-.35,-.45,-.55])
    p.add_argument('--base-y',type=float,nargs='+',default=[.1,.2,.3,.4])
    p.add_argument('--grasp-index',type=int,nargs='+')
    p.add_argument('--collision-aware',action='store_true',
                   help='Use arm/waist redundancy to clear native source geometry')
    a=p.parse_args();scene,grasp,robot_path,out=[getattr(a,n).resolve() for n in ['scene','grasp','robot_model','output']]
    binding=json.loads((scene/'binding.json').read_text());gr=json.loads((grasp/'review.json').read_text())
    gc=json.loads((grasp/'contract.json').read_text())
    assert gr['contract_sha256']==sha(grasp/'contract.json')
    assert gc['source_world_sha256']==binding['world_sha256']==sha(scene/'world.xml')
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos'];mujoco.mj_forward(m,d)
    initial=d.qpos.copy();reference=d.body('pike_reference').xpos.copy()
    cm=mujoco.MjModel.from_xml_path(str(robot_path));cd=mujoco.MjData(cm)
    for j in range(cm.njnt):cd.joint(j).qpos[:]=d.joint(cm.joint(j).name).qpos
    robot_initial=cd.qpos.copy();ik=ArmIK(cm)
    solve_names=[cm.joint(int(j)).name for j in ik.joints]+['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']
    ids=np.array([cm.joint(n).id for n in solve_names]);qa=cm.jnt_qposadr[ids]
    lower=cm.jnt_range[ids,0]+.02;upper=cm.jnt_range[ids,1]-.02
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot_geom=np.isin(m.geom_bodyid,list(bodies));names=[m.geom(g).name for g in range(m.ngeom)]
    robot_ids=np.flatnonzero(robot_geom);slots={int(g):i for i,g in enumerate(robot_ids)}
    original_margins=m.geom_margin.copy()
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    paths={};rows=[]
    for gi,candidate in enumerate(gr['candidates']):
        if a.grasp_index is not None and gi not in a.grasp_index:continue
        if not all(candidate['checks'].values()):raise ValueError('Rejected source grasp')
        target=np.array(candidate['wrist_work_position_m']);R=np.array(candidate['wrist_work_rotation'])
        for dx in a.base_x:
            for dy in a.base_y:
                cd.qpos[:]=robot_initial;cd.qpos[:2]=reference[:2]+[dx,dy];cd.qpos[3:7]=[1,0,0,0]
                for n,v in candidate['q'].items():cd.joint(n).qpos[0]=v
                q=np.r_[[-.8,-.4,0.,1.4,0.,0.,0.],[0.,0.,0.]];q=np.clip(q,lower,upper)
                path=[];failure=None
                for dz in np.linspace(.06,0.,13):
                    position=target+[0,0,dz];anchor=q.copy();avoid=False
                    def residual(x):
                        cd.qpos[qa]=x;mujoco.mj_kinematics(cm,cd)
                        wrist=cd.site('right_wrist_reference')
                        values=np.r_[(wrist.xpos-position)/.01,
                            Rotation.from_matrix(R@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
                            .0001*(x-anchor)]
                        if avoid:
                            d.qpos[:]=initial
                            for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=cd.joint(j).qpos
                            mujoco.mj_fwdPosition(m,d);penalty=np.zeros(len(robot_ids))
                            finger_bodies={m.body(c['part']).id for c in candidate['contacts']}
                            for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
                                c=d.contact[int(ci)];geoms=list(map(int,c.geom));parts=[names[g] for g in geoms]
                                if 'pike_reference_holder' in parts and finger_bodies.intersection(m.geom_bodyid[geoms]):continue
                                sole=bool(floors.intersection(geoms)) and any('ankle_roll_link_collision' in n for n in parts)
                                margin=-.001 if sole else .0005 if np.all(robot_geom[geoms]) else .002
                                loss=max(0.,margin-float(c.dist))/.001
                                for g in geoms:
                                    if g in slots:penalty[slots[g]]=max(penalty[slots[g]],loss)
                            values=np.r_[values,penalty]
                        return values
                    fit=least_squares(residual,q,bounds=(lower,upper),max_nfev=200,
                        ftol=1e-10,xtol=1e-10,gtol=1e-10)
                    if a.collision_aware:
                        avoid=True;m.geom_margin[robot_ids]=np.maximum(original_margins[robot_ids],.003)
                        try:fit=least_squares(residual,fit.x,bounds=(lower,upper),max_nfev=200,
                            ftol=1e-9,xtol=1e-9,gtol=1e-9)
                        finally:m.geom_margin[:]=original_margins
                    error=residual(fit.x);pe=np.linalg.norm(error[:3])*.01;re=np.linalg.norm(error[3:6])*.1
                    if pe>.0002 or re>.005:
                        failure=dict(kind='reach',height_offset_m=dz,position_error_m=pe,rotation_error_rad=re);break
                    q=fit.x.copy();d.qpos[:]=initial
                    for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=cd.joint(j).qpos
                    mujoco.mj_fwdPosition(m,d);hits=[]
                    for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
                        c=d.contact[int(ci)];parts=[names[int(g)] for g in c.geom]
                        sole=bool(floors.intersection(map(int,c.geom))) and any('ankle_roll_link_collision' in n for n in parts)
                        if c.dist<(-.001 if sole else -.00002):hits.append(dict(parts=parts,depth_m=-float(c.dist)))
                    if hits:failure=dict(kind='collision',height_offset_m=dz,contacts=hits[:10]);break
                    path.append(d.qpos.copy())
                index=len(rows);row=dict(candidate=index,grasp_index=gi,base_offset_m=[dx,dy],
                    states_checked=len(path),passed=failure is None,failure=failure)
                rows.append(row)
                if failure is None:paths[str(index)]=np.array(path)
                print(json.dumps(row),flush=True)
    np.savez_compressed(out/'authored_paths.npz',**paths)
    report=dict(scope=__doc__,source_scene_sha256=sha(scene/'world.xml'),source_grasp_sha256=sha(grasp/'review.json'),
        source_robot_sha256=sha(robot_path),source_sha256=sha(out/Path(__file__).name),
        paths_sha256=sha(out/'authored_paths.npz'),candidates=len(rows),passed_candidates=len(paths),rows=rows,
        approach_height_m=.06,collision_aware_planning=a.collision_aware,
        planning_exterior_clearance_m=.002 if a.collision_aware else None,qualified_robot_manipulation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
