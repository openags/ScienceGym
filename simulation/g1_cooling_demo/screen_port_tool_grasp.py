"""Offline port access with alternative straight-forceps approach orientations.

The hand and passive jaw shapes come from an executed open-tool grasp. This
screens an insertion pose, not a specimen grasp: closure, supported regrasp,
whole-body reach, transport and mounting all require fresh native execution.
No candidate is applied to a live plant or substituted into a demonstration.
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
    for n in ['scene','tool_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--time',type=float,default=59.26)
    p.add_argument('--pitches',nargs='+',type=float,default=[0,15,30,45,60,75])
    p.add_argument('--yaw-step',type=int,default=15)
    p.add_argument('--inset',type=float,default=.0016)
    p.add_argument('--hand-clearance-offset-m',type=float,default=0.,
        help='Necessary workspace condition for a longer tool only: shift the hand along the tool axis. Does NOT model or validate the missing longer shaft or its grasp')
    a=p.parse_args();scene,source,out=[getattr(a,n).resolve() for n in ['scene','tool_run','output']]
    if a.yaw_step<=0 or 360%a.yaw_step or not .0002<=a.inset<=.0025:p.error('Invalid sampling bounds')
    if not 0<=a.hand_clearance_offset_m<=.25:p.error('Invalid hand workspace hypothesis')
    binding=json.loads((scene/'binding.json').read_text());c=json.loads((source/'contract.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256']
    assert sha(source/'world.xml')==c['model_sha256']
    assert json.loads((source/'physical_review.json').read_text())['passed']
    assert sha(source/'trace.npz')==json.loads((source/'result.json').read_text())['trace_sha256']
    load(c.get('collision_plugins',[]),sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(old)
    with np.load(source/'trace.npz') as z:
        index=int(np.searchsorted(z['time'],a.time));od.qpos[:]=z['qpos'][index];recorded_time=float(z['time'][index])
    mujoco.mj_forward(old,od)
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos']
    sets=[]
    for name in ['pelvis','tweezer','right_wrist_yaw_link']:
        bodies={m.body(name).id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in bodies:bodies.add(b)
        sets.append(bodies)
    robot,tool,hand=sets
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in robot|tool:d.joint(m.joint(j).name).qpos[:]=od.joint(m.joint(j).name).qpos
    d.joint('nicolet_cover_hinge').qpos[0]=-1.06746
    mujoco.mj_forward(m,d);initial=d.qpos.copy()
    # Two source metal tip endpoint centroids, rather than an invented tool
    # pivot. Their current separation is an opening, not a specimen grasp.
    points=[]
    for side in ['negative','positive']:
        geom=m.geom(side+'_steel_arm_22').id;mid=int(m.geom_dataid[geom])
        vertices=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
        points.append(d.geom_xpos[geom]+d.geom_xmat[geom].reshape(3,3)@vertices.mean(axis=0))
    mid=np.mean(points,axis=0);y=points[1]-points[0];gap=np.linalg.norm(y);y/=gap
    x=d.body('tweezer').xpos-mid;x-=y*np.dot(x,y);x/=np.linalg.norm(x)
    frame=np.eye(4);frame[:3,:3]=np.column_stack([x,y,np.cross(x,y)]);frame[:3,3]=mid
    relatives={n:np.linalg.inv(frame)@pose(d.body(n)) for n in ['pelvis','tweezer']}
    audit=NativeMountAudit(m);panel=pose(d.body('installed_pike_panel_source_frame'))
    specimen=np.eye(4);specimen[:3,:3]=panel[:3,:3]
    specimen[:3,3]=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane+.00001]-specimen[:3,:3]@audit.candidates['optical_witness_white']['point']
    # Copper centre thickness is taken from actual source mesh vertices.
    copper=audit._local_vertices(m.geom('optical_copper_witness').id)
    centre_z=float((copper[:,2].min()+copper[:,2].max())/2)
    coupon=m.body('optical_witness_white').id;ignored=robot-hand
    relevant=np.isin(m.geom_bodyid,list(hand|tool|{coupon}))
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    rows=[];poses={};terminal={}
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    for pitch in a.pitches:
        for roll in [0,180]:
            for yaw in range(0,360,a.yaw_step):
                # Radial location and tool axis rotate together around the
                # coupon; a positive pitch raises the heel above the rim.
                rz=Rotation.from_euler('z',yaw,degrees=True).as_matrix()
                th=np.deg2rad(pitch);tx=np.array([np.cos(th),0,np.sin(th)])
                ty=np.array([-np.sin(th),0,np.cos(th)])*(-1 if roll else 1)
                target=np.eye(4);target[:3,:3]=specimen[:3,:3]@rz@np.column_stack([tx,ty,np.cross(tx,ty)])
                target[:3,3]=specimen[:3,3]+specimen[:3,:3]@(rz@np.array([.0125-a.inset,0,centre_z]))
                bad=[];trajectory=[]
                for dz in [0.,.01,.02,.04,.06]:
                    F=target.copy();F[2,3]+=dz;C=specimen.copy();C[2,3]+=dz
                    d.qpos[:]=initial
                    for name,T in [('pelvis',F@relatives['pelvis']),('tweezer',F@relatives['tweezer']),('optical_witness_white',C)]:
                        if name=='pelvis':T[:3,3]+=a.hand_clearance_offset_m*F[:3,0]
                        q=np.r_[T[:3,3],Rotation.from_matrix(T[:3,:3]).as_quat(scalar_first=True)]
                        if name=='pelvis':d.qpos[:7]=q
                        else:d.joint(name+'_free').qpos[:]=q
                    mujoco.mj_fwdPosition(m,d)
                    for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                        ct=d.contact[int(ci)];gs=list(map(int,ct.geom));bs=set(map(int,m.geom_bodyid[gs]));names=[m.geom(g).name for g in gs]
                        if bs&ignored:continue
                        if a.hand_clearance_offset_m and bs&hand and bs&tool:continue
                        grip=bool(bs&tool) and bool(bs&fingers)
                        paint=bool(bs&tool) and coupon in bs and any('paint' in n for n in names)
                        if ct.dist<(-.00025 if grip else -.00002) or paint and ct.dist<=0:
                            bad.append(dict(parts=names,depth_m=-float(ct.dist),height_m=dz))
                    if bad:break
                    trajectory.append(d.qpos.copy())
                key=str(len(rows));row=dict(candidate=key,pitch_degrees=pitch,roll_degrees=roll,yaw_degrees=yaw,
                    passed_insertion_clearance=not bad and not a.hand_clearance_offset_m,
                    necessary_workspace_clear=not bad,terminal_clear=bool(trajectory),states_checked=len(trajectory),
                    maximum_penetration_m=max((c['depth_m'] for c in bad),default=0.),
                    violation_count=len(bad),violations=sorted(bad,key=lambda c:c['depth_m'],reverse=True)[:8])
                rows.append(row)
                if trajectory:terminal[key]=trajectory[0]
                if not bad:poses[key]=np.array(trajectory[::-1]);print(json.dumps(row),flush=True)
    np.savez_compressed(out/'offline_insertion_paths.npz',**poses)
    np.savez_compressed(out/'offline_terminal_poses.npz',**terminal)
    result=dict(scope=__doc__,source_scene_sha256=sha(scene/'world.xml'),source_tool_contract_sha256=sha(source/'contract.json'),
        source_tool_trace_sha256=sha(source/'trace.npz'),source_time_s=recorded_time,tip_centroid_gap_m=float(gap),
        source_sha256=sha(out/Path(__file__).name),paths_sha256=sha(out/'offline_insertion_paths.npz'),rows=rows,
        passing_candidates=len(poses),clear_terminals=len(terminal),physical_execution=False,
        hand_clearance_offset_m=a.hand_clearance_offset_m,
        missing_shaft_and_grasp_unmodeled=bool(a.hand_clearance_offset_m),
        specimen_grasp_qualified=False,whole_body_reach_qualified=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passing=len(poses),terminal=len(terminal),tested=len(rows))),flush=True)


if __name__=='__main__':main()
