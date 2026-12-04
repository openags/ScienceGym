"""Offline whole-G1 two-hand access to the candidate pen's external button.

Preserves the original room and pen geometry. The right wrist retains the
screened pen grasp while the left source index approaches and depresses the
candidate cap. Moving the passive cap here is an explicit geometric hypothesis,
not a physical press, grasp, balance or complete-experiment qualification.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from dex3_ftir_hand import Dex3PointingHand
from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['port','robot','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--path',default='3')
    parser.add_argument('--stop-after-clear-path',action='store_true')
    parser.add_argument('--curl-index',type=float,default=.01)
    parser.add_argument('--refine-contact-frame',action='store_true')
    parser.add_argument('--fix-right-pose',action='store_true',help='Keep the screened waist/right-arm pose while solving the left arm')
    parser.add_argument('--pen-yaw-delta',type=float,default=0.,help='Rotate the pen/grasp hypothesis about its axis, in degrees')
    parser.add_argument('--grasp',type=Path,help='An alternative independently screened full-pen grasp report')
    parser.add_argument('--grasp-index',type=int,default=0)
    parser.add_argument('--approach-from-above',action='store_true',help='Tilt the index down from above the compartment wall')
    args=parser.parse_args();port,robot,out=[getattr(args,n).resolve() for n in ['port','robot','output']]
    source=json.loads((port/'review.json').read_text())
    assert source['world_sha256']==sha(port/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(port/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));hand=Dex3PointingHand(cm,
        {f'left_hand_index_{i}_joint':-args.curl_index for i in [0,1]},side='left')
    d.qpos[:]=np.load(port/'offline_paths.npz')[args.path][0]
    mujoco.mj_forward(m,d);initial=d.qpos.copy()
    right_position=d.site('right_wrist_reference').xpos.copy()
    right_rotation=d.site('right_wrist_reference').xmat.reshape(3,3).copy()
    pen_rotation=d.body('vacuum_pen').xmat.reshape(3,3).copy()
    if args.pen_yaw_delta:
        delta=Rotation.from_euler('z',args.pen_yaw_delta,degrees=True).as_matrix()
        origin=d.body('vacuum_pen').xpos.copy()
        right_position=origin+delta@(right_position-origin);right_rotation=delta@right_rotation
        pen_rotation=delta@pen_rotation
        d.joint('vacuum_pen_free').qpos[3:]=Rotation.from_matrix(pen_rotation).as_quat(scalar_first=True)
        mujoco.mj_forward(m,d);initial=d.qpos.copy()
    if args.grasp is not None:
        grasp=json.loads(args.grasp.read_text());proposal=grasp['candidates'][args.grasp_index]
        assert all(proposal['checks'].values())
        for n,value in proposal['q'].items():d.joint(n).qpos[0]=value
        origin=d.body('vacuum_pen').xpos.copy()
        right_position=origin+pen_rotation@proposal['wrist_in_pen_position_m']
        right_rotation=pen_rotation@proposal['wrist_in_pen_rotation']
        initial=d.qpos.copy()
    normal=pen_rotation[:,0];row=-pen_rotation[:,1] if args.approach_from_above else pen_rotation[:,2]
    surface=d.body('vacuum_pen_button').xpos.copy()+normal*.001
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        side+'_'+n+'_joint' for side in ['right','left'] for n in
        ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    if args.fix_right_pose:selected=[n for n in selected if n.startswith('left_')]
    ids=np.array([m.joint(n).id for n in selected]);qa=m.jnt_qposadr[ids]
    low=m.jnt_range[ids,0]+.005;high=m.jnt_range[ids,1]-.005
    bodies={m.body('pelvis').id};pen_bodies={m.body('vacuum_pen').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
        if int(m.body_parentid[b]) in pen_bodies:pen_bodies.add(b)
    relevant=np.isin(m.geom_bodyid,list(bodies|pen_bodies))
    fingertips={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    left_tip=m.body('left_hand_index_1_link').id;cap=m.geom('vacuum_pen_button_cap').id
    imp=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imp['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    def collisions():
        mujoco.mj_fwdPosition(m,d);hits=[]
        for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
            c=d.contact[int(ci)];gs=list(map(int,c.geom));bs=set(map(int,m.geom_bodyid[gs]))
            names=[m.geom(g).name for g in gs]
            sole=bool(floors.intersection(gs)) and any('ankle_roll_link_collision' in n for n in names)
            grip=bool(pen_bodies.intersection(bs)) and bool(fingertips.intersection(bs))
            press=cap in gs and left_tip in bs
            bound=.001 if sole else .00025 if grip or press else .00002
            if c.dist < -bound:hits.append(dict(parts=names,penetration_m=-float(c.dist)))
        return hits
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    rows=[];paths={};finished=False
    # A base relocation is a planning precondition, not a teleport in execution.
    bases=[(5.8,-5.5,0.),(5.85,-5.55,0.),(5.95,-5.45,0.),(5.95,-5.35,0.),(5.95,-5.55,0.),
                      (5.9,-5.45,-.35),(5.9,-5.45,.35),(5.85,-5.5,-.5),
                      (5.8,-5.25,0.)]
    if args.fix_right_pose:bases=[(5.8,-5.25,0.)]
    rolls=np.arange(0.,2*np.pi,np.pi/6) if args.refine_contact_frame else [0.,np.pi/2,-np.pi/2,np.pi]
    for bx,by,yaw in bases:
        for lean in [0.,.25,.5,.75]:
            for roll in rolls:
                d.qpos[:]=initial;d.qpos[:2]=[bx,by]
                d.qpos[3:7]=Rotation.from_euler('z',yaw).as_quat(scalar_first=True)
                for n,value in hand.pose.items():d.joint(n).qpos[0]=value
                contact,rotation,feature=hand.at_surface(surface,normal,row,lean,roll)
                q=np.clip(d.qpos[qa],low,high);trajectory=[];failure=None
                # Check the press endpoint before spending work on the stroke.
                distances=np.r_[-.0018,np.linspace(.025,0.,26),np.linspace(-.0001,-.0018,18)]
                for distance in distances:
                    target=contact+normal*distance;anchor=q.copy()
                    def residual(values):
                        d.qpos[qa]=values;mujoco.mj_kinematics(m,d)
                        result=[]
                        for side,p,r in [('right',right_position,right_rotation),('left',target,rotation)]:
                            s=d.site(side+'_wrist_reference')
                            result.extend((s.xpos-p)/.01)
                            result.extend(Rotation.from_matrix(r@s.xmat.reshape(3,3).T).as_rotvec()/.1)
                        return np.r_[result,.0001*(values-anchor)]
                    fit=least_squares(residual,q,bounds=(low,high),max_nfev=160,
                        ftol=1e-9,xtol=1e-9,gtol=1e-9)
                    e=residual(fit.x);pe=max(float(np.linalg.norm(e[i:i+3])*.01) for i in [0,6])
                    re=max(float(np.linalg.norm(e[i:i+3])*.1) for i in [3,9])
                    if pe>.0002 or re>.005:
                        failure=dict(kind='reach',distance_m=float(distance),position_error_m=pe,rotation_error_rad=re);break
                    q=fit.x.copy();d.joint('vacuum_pen_button_slide').qpos[0]=min(0.,float(distance))
                    hits=collisions()
                    if hits:failure=dict(kind='collision',distance_m=float(distance),contacts=hits[:8]);break
                    trajectory.append(d.qpos.copy())
                index=len(rows);record=dict(candidate=index,base_xy_m=[bx,by],base_yaw_rad=yaw,
                    lean_rad=lean,roll_rad=float(roll),states_checked=len(trajectory),
                    clear_static_button_path=failure is None,failure=failure)
                rows.append(record);print(json.dumps(record),flush=True)
                if failure is None:
                    paths[str(index)]=np.asarray(trajectory[1:])
                    if args.stop_after_clear_path:finished=True;break
            if finished:break
        if finished:break
    np.savez_compressed(out/'offline_paths.npz',**paths)
    report=dict(scope=__doc__,tested=len(rows),passing_paths=len(paths),rows=rows,
        world=str(port/'world.xml'),world_sha256=sha(port/'world.xml'),
        source_port_review_sha256=sha(port/'review.json'),source_robot_sha256=sha(robot),
        source_sha256=sha(out/Path(__file__).name),paths_sha256=sha(out/'offline_paths.npz'),
        hand_affordance_sha256=sha(Path(__file__).parent/'dex3_ftir_hand.py'),
        index_curl_rad=args.curl_index,right_pose_fixed=args.fix_right_pose,
        pen_yaw_delta_deg=args.pen_yaw_delta,
        alternate_grasp_sha256=sha(args.grasp) if args.grasp else None,alternate_grasp_index=args.grasp_index,
        approach_from_above=args.approach_from_above,
        cap_pose_assigned_for_geometry=True,base_relocation_precondition=True,
        robot_grasp_qualified=False,physical_button_press_qualified=False,
        qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(0 if paths else 1)


if __name__=='__main__':main()
