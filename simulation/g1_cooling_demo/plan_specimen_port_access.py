"""Screen whole-G1 port access using an actually held specimen geometry.

This is an offline geometric planning copy. Moving robot, tool and specimen
inside this copy is a grasp hypothesis, never a live-plant command or proof of
transport, mounting, support, release or measurement. Live execution must
re-plan from its observed arrival state and retain every physical object.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_mount_audit import NativeMountAudit


def pose(body):
    result=np.eye(4);result[:3,:3]=body.xmat.reshape(3,3);result[:3,3]=body.xpos
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','specimen_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--recorded-time',type=float,default=18.)
    p.add_argument('--base-x',nargs='+',type=float,default=[5.93,5.8,5.65])
    p.add_argument('--base-y',nargs='+',type=float,default=[-5.25,-5.05,-5.45])
    p.add_argument('--specimen-yaw',nargs='+',type=float,default=[0.,90.,180.,270.])
    p.add_argument('--hand-roll-about-tool-degrees',type=float,choices=[0.,180.],default=0.,
        help='Offline alternative hand grasp only; requires a separately executed supported regrasp, never a plant pose change')
    a=p.parse_args();scene,source,out=[getattr(a,n).resolve() for n in ['scene','specimen_run','output']]
    binding=json.loads((scene/'binding.json').read_text());c=json.loads((source/'contract.json').read_text())
    report=json.loads((source/'review.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256'] and not binding['collision_plugins']
    assert sha(source/'world.xml')==c['world_sha256'] and report['passed_full_body_development_probe']
    assert sha(source/'trace.npz')==report['trace_sha256'] and sha(source/'contract.json')==report['contract_sha256']
    load(c.get('collision_plugins',[]),sha(Path(__file__).parent/'frozen_collision_plugins.py'))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(old)
    with np.load(source/'trace.npz') as z:
        index=int(np.searchsorted(z['samples'][:,0],a.recorded_time));row=z['samples'][index]
        od.qpos[:]=row[1:1+old.nq]
    mujoco.mj_forward(old,od)
    wrist=pose(od.body('right_wrist_yaw_link'))
    tool_in_wrist=np.linalg.inv(wrist)@pose(od.body('tweezer'))
    specimen_in_wrist=np.linalg.inv(wrist)@pose(od.body('optical_witness_white'))
    if a.hand_roll_about_tool_degrees:
        specimen_from_tool=np.linalg.inv(specimen_in_wrist)@tool_in_wrist
        roll=np.eye(4);roll[:3,:3]=Rotation.from_euler('x',a.hand_roll_about_tool_degrees,degrees=True).as_matrix()
        tool_in_wrist=tool_in_wrist@np.linalg.inv(roll)
        specimen_in_wrist=tool_in_wrist@np.linalg.inv(specimen_from_tool)
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    d.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos']
    robot={m.body('pelvis').id};tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in robot|tool:d.joint(m.joint(j).name).qpos[:]=od.joint(m.joint(j).name).qpos
    # The bay is initially opened in this static access question. This does
    # not credit opening it, and no reference is placed into the empty port.
    d.joint('nicolet_cover_hinge').qpos[0]=-1.06746
    mujoco.mj_forward(m,d);initial=d.qpos.copy()
    audit=NativeMountAudit(m);panel=pose(d.body('installed_pike_panel_source_frame'))
    face_point=audit.candidates['optical_witness_white']['point']
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=np.array([m.joint(n).id for n in selected]);qa=m.jnt_qposadr[joints]
    lo=m.jnt_range[joints,0]+.005;hi=m.jnt_range[joints,1]-.005
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    coupon=m.body('optical_witness_white').id
    relevant=np.isin(m.geom_bodyid,list(robot|tool|{coupon}))
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    rows=[];paths={}
    for bx in a.base_x:
        for by in a.base_y:
            for angle in a.specimen_yaw:
                d.qpos[:]=initial;d.qpos[:2]=[bx,by];d.qpos[3:7]=[1.,0.,0.,0.]
                d.qpos[qa[:3]]=0.;q=np.clip(d.qpos[qa],lo,hi)
                specimen=np.eye(4);specimen[:3,:3]=panel[:3,:3]@Rotation.from_euler('z',angle,degrees=True).as_matrix()
                target_face=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane+.00001]
                specimen[:3,3]=target_face-specimen[:3,:3]@face_point
                wrist_goal=specimen@np.linalg.inv(specimen_in_wrist)
                trajectory=[];failure=None
                for dz in np.linspace(.06,0.,13):
                    target=wrist_goal.copy();target[:3,3]+=[0.,0.,dz];anchor=q.copy()
                    def residual(values):
                        d.qpos[qa]=values;mujoco.mj_kinematics(m,d);actual=pose(d.body('right_wrist_yaw_link'))
                        return np.r_[(actual[:3,3]-target[:3,3])/.01,
                            Rotation.from_matrix(target[:3,:3]@actual[:3,:3].T).as_rotvec()/.1,
                            .0001*(values-anchor)]
                    fit=least_squares(residual,q,bounds=(lo,hi),max_nfev=180,ftol=1e-10,xtol=1e-10,gtol=1e-10)
                    error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
                    if pe>.0002 or re>.005:
                        failure=dict(kind='reach',offset_m=float(dz),position_error_m=pe,rotation_error_rad=re);break
                    q=fit.x.copy();actual=pose(d.body('right_wrist_yaw_link'))
                    for name,relative in [('tweezer',tool_in_wrist),('optical_witness_white',specimen_in_wrist)]:
                        transform=actual@relative
                        d.joint(name+'_free').qpos[:]=np.r_[transform[:3,3],Rotation.from_matrix(transform[:3,:3]).as_quat(scalar_first=True)]
                    mujoco.mj_fwdPosition(m,d);bad=[]
                    for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                        contact=d.contact[int(ci)];g=list(map(int,contact.geom));bodies=set(map(int,m.geom_bodyid[g]));parts=[m.geom(n).name for n in g]
                        sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
                        grip=bool(tool.intersection(bodies)) and bool(fingers.intersection(bodies))
                        bound=.001 if sole else .00025 if grip else .00002
                        paint_tool=coupon in bodies and bool(tool.intersection(bodies)) and any('paint' in n for n in parts)
                        if contact.dist < -bound or paint_tool and contact.dist<=0.:
                            bad.append(dict(parts=parts,depth_m=-float(contact.dist),paint_tool=paint_tool))
                    if bad:failure=dict(kind='collision',offset_m=float(dz),contacts=bad[:10]);break
                    trajectory.append(d.qpos.copy())
                index=len(rows);entry=dict(candidate=index,base_xy_m=[bx,by],specimen_yaw_degrees=angle,
                    states_checked=len(trajectory),passed_static_access=failure is None,failure=failure)
                rows.append(entry)
                if failure is None:paths[str(index)]=np.array(trajectory)
                print(json.dumps(entry),flush=True)
    np.savez_compressed(out/'authored_paths.npz',**paths)
    result=dict(scope=__doc__,source_world_sha256=sha(scene/'world.xml'),source_specimen_contract_sha256=sha(source/'contract.json'),
        source_specimen_trace_sha256=sha(source/'trace.npz'),recorded_grasp_time_s=float(row[0]),
        tool_in_wrist=tool_in_wrist.tolist(),specimen_in_wrist=specimen_in_wrist.tolist(),
        hand_roll_about_tool_degrees=a.hand_roll_about_tool_degrees,
        additional_supported_regrasp_required=bool(a.hand_roll_about_tool_degrees),regrasp_executed=False,
        passing_candidates=len(paths),rows=rows,paths_sha256=sha(out/'authored_paths.npz'),source_sha256=sha(out/Path(__file__).name),
        collision_properties_changed=False,physical_execution=False,qualified_mounting=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    raise SystemExit(0 if paths else 1)


if __name__=='__main__':main()
