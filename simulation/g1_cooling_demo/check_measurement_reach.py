"""Check a held-tweezer specimen approach with the whole G1 in the real room.

This is an offline IK/collision query. Initial stance proposals and rigidly
relocated recorded grasps are not physical robot movement. No actuator runner
may use these poses as scene resets or treat the result as grasp success.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from build_tool_station import pose, free_pose
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def body_pose(data, bid):
    T=np.eye(4);T[:3,:3]=data.xmat[bid].reshape(3,3);T[:3,3]=data.xpos[bid]
    return T


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','tool_run','access','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--optimize-stance',action='store_true',help='Also optimize initial base XY/yaw; offline reach query only')
    parser.add_argument('--avoid-wrist-contact',action='store_true')
    parser.add_argument('--max-pitch',type=float,default=90.)
    args=parser.parse_args();scene,run,access,out=[getattr(args,n).resolve() for n in ['scene','tool_run','access','output']]
    binding=json.loads((scene/'binding.json').read_text())
    if sha(scene/'world.xml')!=binding['world_sha256'] or sha(scene/'initial_state.json')!=binding['initial_state_sha256']:
        raise ValueError('Scene identity changed')
    ar=json.loads((access/'review.json').read_text())
    if ar.get('coupon_geometry_override') and ar['coupon_geometry_override']['world_sha256']!=binding['world_sha256']:
        raise ValueError('Access proposal uses a different specimen preparation')
    if sha(run/'trace.npz')!=ar['source_trace_sha256'] or sha(run/'world.xml')!=ar['source_model_sha256']:
        raise ValueError('Recorded grasp identity changed')
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((scene/'initial_state.json').read_text());d.qpos[:]=initial['qpos']
    tm=mujoco.MjModel.from_xml_path(str(run/'world.xml'));td=mujoco.MjData(tm)
    with np.load(run/'trace.npz') as z:
        i=int(np.argmin(abs(z['time']-ar['source_loaded_frame_time_s'])))
        source_q=z['qpos'][i].copy()
    tool={tm.body('tweezer').id}
    for b in range(tm.nbody):
        if int(tm.body_parentid[b]) in tool:tool.add(b)
    td.qpos[:]=source_q
    for j in range(tm.njnt):
        if int(tm.jnt_bodyid[j]) in tool and tm.jnt_type[j]==mujoco.mjtJoint.mjJNT_HINGE:
            td.qpos[tm.jnt_qposadr[j]]=0.
    mujoco.mj_kinematics(tm,td);ends={};root=tm.body('tweezer').id
    for label,sign in [('negative',-1),('positive',1)]:
        b=max((b for b in tool if tm.body(b).name.startswith(label+'_beam_')),key=lambda b:tm.body(b).name)
        point=td.xpos[root]+td.xmat[root].reshape(3,3)@np.array([-.130,sign*.004,0.])
        ends[label]=(b,td.xmat[b].reshape(3,3).T@(point-td.xpos[b]))
    td.qpos[:]=source_q;mujoco.mj_kinematics(tm,td)
    points={label:td.xpos[b]+td.xmat[b].reshape(3,3)@p for label,(b,p) in ends.items()}
    mid=(points['positive']+points['negative'])/2
    y=points['positive']-points['negative'];y/=np.linalg.norm(y)
    x=td.xpos[root]-mid;x-=y*np.dot(x,y);x/=np.linalg.norm(x)
    frame=np.eye(4);frame[:3,:3]=np.column_stack((x,y,np.cross(x,y)));frame[:3,3]=mid
    wrist_local=np.linalg.inv(frame)@body_pose(td,tm.body('right_wrist_yaw_link').id)
    tool_in_wrist=np.linalg.inv(body_pose(td,tm.body('right_wrist_yaw_link').id))@body_pose(td,root)
    # Preserve the recorded official finger posture and passive tool bending.
    copied=[]
    for j in range(tm.njnt):
        name=tm.joint(j).name
        if name.startswith('right_hand_') or (int(tm.jnt_bodyid[j]) in tool and tm.jnt_type[j]==mujoco.mjtJoint.mjJNT_HINGE):
            d.joint(name).qpos[:]=td.joint(name).qpos;copied.append(name)
    base=d.qpos.copy();wrist=m.body('right_wrist_yaw_link').id
    names=['right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=[m.joint(n).id for n in names];qa=m.jnt_qposadr[joints]
    low,high=m.jnt_range[joints,0]+.005,m.jnt_range[joints,1]-.005
    wrist_pair=[m.geom(name).id for name in ['right_wrist_roll_link_collision_0','dex3_right_geom_1']]
    seed=np.array([float(td.joint(n).qpos[0]) for n in names])
    transform=np.array(binding['placements']['materials']['component_to_work'])
    mujoco.mj_kinematics(m,d)
    # Copper centre is read from its actual mesh frame, never a new coupon size.
    gid=m.geom('optical_copper_witness').id;midid=m.geom_dataid[gid]
    adr,n=m.mesh_vertadr[midid],m.mesh_vertnum[midid]
    verts=m.mesh_vert[adr:adr+n].astype(float)@d.geom_xmat[gid].reshape(3,3).T+d.geom_xpos[gid]
    local=(verts-transform[:3,3])@transform[:3,:3]
    target=np.array([.005+.0125-ar.get('grasp_inset_m',.0008),0.,local[:,2].mean()])
    robot={m.body('pelvis').id};tool_ids={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool_ids:tool_ids.add(b)
    rows=[];accepted=[]
    for candidate in [r for r in ar['rows'] if r['passed_static_access'] and r['pitch_degrees']<=args.max_pitch]:
        pitch,roll,yaw=candidate['pitch_degrees'],candidate['roll_degrees'],candidate.get('yaw_degrees',0.)
        t=np.deg2rad(pitch);tx=np.array([np.cos(t),0,np.sin(t)]);ty=np.array([-np.sin(t),0,np.cos(t)])
        if roll==180:ty=-ty
        goal=np.eye(4);goal[:3,:3]=np.column_stack((tx,ty,np.cross(tx,ty)));goal[:3,3]=target
        goal[:3,:3]=Rotation.from_euler('z',yaw,degrees=True).as_matrix()@goal[:3,:3]
        wrist_goal=transform@goal@wrist_local
        for dx,dy in [(-.4,.16),(-.35,.16),(-.45,.16),(-.4,.26),(-.35,.26),(-.45,.26)]:
            d.qpos[:]=base
            d.qpos[:2]=np.array(binding['placements']['materials']['free_qpos'][:2])+[dx,dy]
            d.qpos[3:7]=[1,0,0,0]
            initial_stance=np.r_[d.qpos[:2],0.]
            def residual(q):
                d.qpos[qa]=q[:7]
                if args.optimize_stance:
                    d.qpos[:2]=q[7:9]
                    d.qpos[3:7]=Rotation.from_euler('z',q[9]).as_quat(scalar_first=True)
                mujoco.mj_kinematics(m,d)
                clearance=mujoco.mj_geomDistance(m,d,*wrist_pair,.01,None) if args.avoid_wrist_contact else .01
                return np.r_[(d.xpos[wrist]-wrist_goal[:3,3])/.01,
                    Rotation.from_matrix(wrist_goal[:3,:3]@d.xmat[wrist].reshape(3,3).T).as_rotvec()/.1,
                    [max(0.,.0002-clearance)/.01] if args.avoid_wrist_contact else [],
                    (q[7:]-initial_stance)*.00001 if args.optimize_stance else []]
            lo,hi=low,high;proposal=seed
            if args.optimize_stance:
                bx,by=binding['placements']['materials']['free_qpos'][:2]
                lo=np.r_[low,bx-.55,by-.45,-np.pi/2]
                hi=np.r_[high,bx-.15,by+.55,np.pi/2]
                proposal=np.r_[seed,initial_stance]
            fit=least_squares(residual,np.clip(proposal,lo,hi),bounds=(lo,hi),max_nfev=240,
                              ftol=1e-10,xtol=1e-10,gtol=1e-10)
            error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
            collisions=[]
            if pe<.00002 and re<.0002:
                actual=body_pose(d,wrist)
                d.joint('tweezer_free').qpos[:]=free_pose(actual@tool_in_wrist)
                mujoco.mj_kinematics(m,d);mujoco.mj_comPos(m,d);mujoco.mj_collision(m,d)
                for c in d.contact:
                    gs=[m.geom(int(g)).name for g in c.geom]
                    if not any(int(m.geom_bodyid[g]) in robot|tool_ids for g in c.geom):continue
                    sole='lab_part_1515' in gs and any('ankle_roll_link_collision' in n for n in gs)
                    bound=.001 if sole else .00002
                    if c.dist < -bound:collisions.append(dict(geoms=gs,penetration_m=-float(c.dist),bound_m=bound))
                if not collisions:accepted.append(d.qpos.copy())
            passed=pe<.00002 and re<.0002 and not collisions
            row=dict(pitch_degrees=pitch,roll_degrees=roll,yaw_degrees=yaw,stance_xy_work_m=d.qpos[:2].tolist(),
                position_error_m=pe,rotation_error_rad=re,passed_static_full_body=passed,
                collisions=collisions[:12],arm_qpos=fit.x[:7].tolist(),
                base_yaw_rad=float(fit.x[9]) if args.optimize_stance else 0.)
            rows.append(row);print(json.dumps({k:v for k,v in row.items() if k not in ['arm_qpos','collisions']},),flush=True)
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    if accepted:np.savez_compressed(out/'authored_candidates.npz',qpos=np.array(accepted))
    report=dict(scope=__doc__,world_sha256=binding['world_sha256'],binding_sha256=sha(scene/'binding.json'),
        source_access_sha256=sha(access/'review.json'),source_trace_sha256=ar['source_trace_sha256'],
        source_loaded_frame_time_s=ar['source_loaded_frame_time_s'],recorded_inner_tip_gap_m=ar['recorded_inner_tip_gap_m'],
        checker_sha256=sha(__file__),copied_recorded_joints=copied,rows=rows,
        passing_static_candidates=len(accepted),stance_optimized=args.optimize_stance,
        wrist_clearance_in_ik=args.avoid_wrist_contact,max_pitch_degrees=args.max_pitch,
        full_approach_checked=False,dynamic_execution=False,
        qualified_pickup=False,controller_may_reset_to_candidates=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
