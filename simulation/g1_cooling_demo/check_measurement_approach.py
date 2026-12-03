"""Screen the final 20 mm whole-body tool approach and render static evidence.

All poses are offline authored IK queries, not simulated robot execution.
The NPZ is deliberately named authored_path rather than a physical trace.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from PIL import Image
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from build_tool_station import free_pose
from check_measurement_reach import body_pose
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','reach','output']:p.add_argument(name,type=Path)
    p.add_argument('--candidate-index',type=int,default=0)
    p.add_argument('--avoid-wrist-contact',action='store_true',help='Include the source wrist/hand-base clearance in IK, based on the retained approach failure')
    a=p.parse_args();scene,reach,out=[getattr(a,k).resolve() for k in ['scene','reach','output']]
    b=json.loads((scene/'binding.json').read_text());rr=json.loads((reach/'review.json').read_text())
    if sha(scene/'world.xml')!=rr['world_sha256'] or sha(scene/'binding.json')!=rr['binding_sha256']:
        raise ValueError('Source scene changed')
    candidates=[r for r in rr['rows'] if r['passed_static_full_body']]
    if not 0<=a.candidate_index<len(candidates):p.error('Candidate index outside passing static proposals')
    selected=candidates[a.candidate_index]
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    with np.load(reach/'authored_candidates.npz') as z:d.qpos[:]=z['qpos'][a.candidate_index]
    mujoco.mj_kinematics(m,d);final=d.qpos.copy();wrist=m.body('right_wrist_yaw_link').id
    goal=body_pose(d,wrist);tool_local=np.linalg.inv(goal)@body_pose(d,m.body('tweezer').id)
    angle=np.deg2rad(selected['pitch_degrees'])
    axis=np.array(b['placements']['materials']['component_to_work'])[:3,:3]@Rotation.from_euler('z',selected.get('yaw_degrees',0.),degrees=True).apply([np.cos(angle),0,np.sin(angle)])
    names=['right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=[m.joint(n).id for n in names];qa=m.jnt_qposadr[joints]
    low,high=m.jnt_range[joints,0]+.005,m.jnt_range[joints,1]-.005
    wrist_pair=[m.geom(name).id for name in ['right_wrist_roll_link_collision_0','dex3_right_geom_1']]
    relevant={m.body('pelvis').id,m.body('tweezer').id}
    for bid in range(m.nbody):
        if int(m.body_parentid[bid]) in relevant:relevant.add(bid)
    rows=[];path=[];seed=final[qa].copy()
    for gap in np.linspace(0.,.02,41):
        target=goal[:3,3]+gap*axis
        def residual(q):
            d.qpos[qa]=q;mujoco.mj_kinematics(m,d)
            clearance=mujoco.mj_geomDistance(m,d,*wrist_pair,.01,None) if a.avoid_wrist_contact else .01
            return np.r_[(d.xpos[wrist]-target)/.01,
                Rotation.from_matrix(goal[:3,:3]@d.xmat[wrist].reshape(3,3).T).as_rotvec()/.1,
                [max(0.,.0002-clearance)/.01] if a.avoid_wrist_contact else []]
        fit=least_squares(residual,seed,bounds=(low,high),max_nfev=300,method='dogbox',
                          ftol=1e-11,xtol=1e-11,gtol=1e-11)
        err=residual(fit.x);seed=fit.x.copy()
        pe=float(np.linalg.norm(err[:3])*.01);re=float(np.linalg.norm(err[3:6])*.1)
        d.joint('tweezer_free').qpos[:]=free_pose(body_pose(d,wrist)@tool_local)
        mujoco.mj_kinematics(m,d);mujoco.mj_comPos(m,d);mujoco.mj_collision(m,d)
        bad=[]
        for c in d.contact:
            if not any(int(m.geom_bodyid[g]) in relevant for g in c.geom):continue
            names=[m.geom(int(g)).name for g in c.geom]
            sole='lab_part_1515' in names and any('ankle_roll_link_collision' in n for n in names)
            bound=.001 if sole else .00002
            if c.dist < -bound:bad.append(dict(geoms=names,penetration_m=-float(c.dist),bound_m=bound))
        rows.append(dict(gap_m=float(gap),position_error_m=pe,rotation_error_rad=re,solver_status=int(fit.status),
            passed=pe<.00002 and re<.0002 and not bad,collisions=bad[:12]))
        path.append(d.qpos.copy())
    out.mkdir(parents=True,exist_ok=False)
    for file in [Path(__file__),HERE/'check_measurement_reach.py']:shutil.copyfile(file,out/file.name)
    np.savez_compressed(out/'authored_path.npz',qpos=np.array(path[::-1]),approach_gap_m=np.linspace(.02,0.,41))
    d.qpos[:]=final;mujoco.mj_forward(m,d)
    # Same documented presentation transfer as the established lab renderer.
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start=m.tex_adr[i];h,w,c=m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
        pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=max(12000,m.ngeom+1000))
    opt=mujoco.MjvOption();opt.geomgroup[3]=0;opt.sitegroup[:]=0
    center=d.body('optical_witness_white').xpos.copy()
    views=[('workstation',d.body('pelvis').xpos+[.12,0,.1],1.8,-135,-12),
           ('contact',center,.3,130,-30),('room',[3.5,-3.,1.],8.,-135,-35),
           ('workstation_side',d.body('pelvis').xpos+[.12,0,.1],1.8,110,-12)]
    for name,target,distance,azimuth,elevation in views:
        cam=mujoco.MjvCamera();cam.lookat[:]=target;cam.distance=distance;cam.azimuth=azimuth;cam.elevation=elevation
        renderer.update_scene(d,camera=cam,scene_option=opt)
        Image.fromarray(renderer.render()).save(out/(name+'.png'))
    renderer.close()
    report=dict(scope=__doc__,world_sha256=b['world_sha256'],source_reach_review_sha256=sha(reach/'review.json'),
        source_candidate_sha256=sha(reach/'authored_candidates.npz'),source_sha256=sha(__file__),
        authored_path_sha256=sha(out/'authored_path.npz'),candidate_index=a.candidate_index,
        wrist_clearance_in_ik=a.avoid_wrist_contact,
        passed_static_approach=all(r['passed'] for r in rows),
        sampled_states=len(rows),rows=rows,view_scope='Authored static candidate, not a physical robot run',
        source_visuals_preserved=True,dynamic_grasp=False,qualified_manipulation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed_static_approach','sampled_states','dynamic_grasp','qualified_manipulation']}))


if __name__=='__main__':main()
