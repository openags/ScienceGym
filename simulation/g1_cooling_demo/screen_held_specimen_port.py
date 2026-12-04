"""Screen hand/tool/specimen clearance at the port before whole-body IK.

This deliberately excludes the remaining robot: it asks whether the held
assembly fits at all. Root transforms occur only in this offline geometry
copy and cannot be used as physical commands or full-body reach evidence.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_mount_audit import NativeMountAudit
from plan_specimen_port_access import pose


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','specimen_run','grasp_report','output']:p.add_argument(name,type=Path)
    p.add_argument('--yaw-degrees',nargs='+',type=float)
    a=p.parse_args();scene,source,grasp_path,out=[getattr(a,n).resolve() for n in ['scene','specimen_run','grasp_report','output']]
    c=json.loads((source/'contract.json').read_text());grasp=json.loads(grasp_path.read_text())
    assert grasp['source_world_sha256']==sha(scene/'world.xml')
    assert grasp['source_specimen_trace_sha256']==sha(source/'trace.npz')
    load(c.get('collision_plugins',[]),sha(Path(__file__).parent/'frozen_collision_plugins.py'))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(old)
    with np.load(source/'trace.npz') as z:
        row=z['samples'][np.searchsorted(z['samples'][:,0],grasp['recorded_grasp_time_s']-1e-9)]
        od.qpos[:]=row[1:1+old.nq]
    mujoco.mj_forward(old,od)
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos']
    robot={m.body('pelvis').id};tool={m.body('tweezer').id};hand={m.body('right_wrist_yaw_link').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
        if int(m.body_parentid[b]) in hand:hand.add(b)
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in robot|tool:d.joint(m.joint(j).name).qpos[:]=od.joint(m.joint(j).name).qpos
    d.joint('nicolet_cover_hinge').qpos[0]=-1.06746;mujoco.mj_forward(m,d)
    initial=d.qpos.copy();root=pose(d.body('pelvis'));wrist=pose(d.body('right_wrist_yaw_link'))
    wrist_from_root=np.linalg.inv(wrist)@root
    tool_in_wrist=np.array(grasp['tool_in_wrist']);specimen_in_wrist=np.array(grasp['specimen_in_wrist'])
    audit=NativeMountAudit(m);panel=pose(d.body('installed_pike_panel_source_frame'))
    face_point=audit.candidates['optical_witness_white']['point'];coupon=m.body('optical_witness_white').id
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    relevant=np.isin(m.geom_bodyid,list(hand|tool|{coupon}));ignored=robot-hand
    rows=[];paths={};rejected={};terminals={}
    for angle in (a.yaw_degrees if a.yaw_degrees is not None else range(0,360,5)):
        target=np.eye(4);target[:3,:3]=panel[:3,:3]@Rotation.from_euler('z',angle,degrees=True).as_matrix()
        target[:3,3]=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane+.00001]-target[:3,:3]@face_point
        trajectory=[];bad=[]
        # Test the seat first: a blocked vertical entry does not prove the
        # endpoint is impossible, since a side approach may still be viable.
        for dz in np.linspace(0.,.06,13):
            specimen=target.copy();specimen[:3,3]+=[0.,0.,dz]
            W=specimen@np.linalg.inv(specimen_in_wrist);R=W@wrist_from_root
            d.qpos[:]=initial;d.qpos[:7]=np.r_[R[:3,3],Rotation.from_matrix(R[:3,:3]).as_quat(scalar_first=True)]
            for name,T in [('tweezer',W@tool_in_wrist),('optical_witness_white',specimen)]:
                d.joint(name+'_free').qpos[:]=np.r_[T[:3,3],Rotation.from_matrix(T[:3,:3]).as_quat(scalar_first=True)]
            mujoco.mj_fwdPosition(m,d)
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];g=list(map(int,contact.geom));bodies=set(map(int,m.geom_bodyid[g]));parts=[m.geom(n).name for n in g]
                if bodies&ignored:continue
                grip=bool(tool.intersection(bodies)) and bool(fingers.intersection(bodies))
                paint_tool=coupon in bodies and bool(tool.intersection(bodies)) and any('paint' in n for n in parts)
                if contact.dist < (-.00025 if grip else -.00002) or paint_tool and contact.dist<=0.:
                    bad.append(dict(parts=parts,depth_m=-float(contact.dist),offset_m=float(dz)))
            if bad:break
            trajectory.append(d.qpos.copy())
        rows.append(dict(yaw_degrees=angle,passed_assembly_clearance=not bad,terminal_pose_clear=bool(trajectory),
            states_checked=len(trajectory),clear_vertical_height_m=max(0.,(len(trajectory)-1)*.005),
            violation_count=len(bad),maximum_penetration_m=max((x['depth_m'] for x in bad),default=0.),
            violations=sorted(bad,key=lambda x:x['depth_m'],reverse=True)[:12]))
        if trajectory:terminals[str(angle)]=trajectory[0]
        if not bad:paths[str(angle)]=np.array(trajectory[::-1])
        else:rejected[str(angle)]=d.qpos.copy()
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(out/'offline_assembly_poses.npz',**paths)
    np.savez_compressed(out/'rejected_assembly_poses.npz',**rejected)
    np.savez_compressed(out/'clear_terminal_assembly_poses.npz',**terminals)
    result=dict(scope=__doc__,passing_yaws_degrees=[r['yaw_degrees'] for r in rows if r['passed_assembly_clearance']],
        rows=rows,source_grasp_report_sha256=sha(grasp_path),source_world_sha256=sha(scene/'world.xml'),
        clear_terminal_yaws_degrees=[r['yaw_degrees'] for r in rows if r['terminal_pose_clear']],
        source_sha256=sha(out/Path(__file__).name),poses_sha256=sha(out/'offline_assembly_poses.npz'),
        qualified_full_body_reach=False,qualified_physical_execution=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result['passing_yaws_degrees']),flush=True)


if __name__=='__main__':main()
