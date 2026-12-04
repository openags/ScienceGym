"""Check whole-G1 access with a draft pen and the original bare coupon.

All poses are offline planning hypotheses in a private copy of the full room.
The original sample, port and equipment collision geometry are unchanged. A
clear path does not establish balance, acquisition, sealing, release, button
operation or measurement; no selected-demo state is altered.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def pose(body):
    result=np.eye(4);result[:3,:3]=body.xmat.reshape(3,3);result[:3,3]=body.xpos
    return result


def assign(data,name,transform):
    data.joint(name+'_free').qpos[:]=np.r_[transform[:3,3],Rotation.from_matrix(transform[:3,:3]).as_quat(scalar_first=True)]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','asset','grasp','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--max-grasps',type=int,default=3)
    parser.add_argument('--stop-after-clear-path',action='store_true')
    args=parser.parse_args();scene,asset,grasp,out=[getattr(args,n).resolve() for n in ['scene','asset','grasp','output']]
    gr=json.loads((grasp/'review.json').read_text());spec=json.loads((asset/'source.json').read_text())
    assert gr['source_asset_sha256']==sha(asset/'source.json') and spec['model_sha256']==sha(asset/'model.xml')
    assert gr['accepted_count']>0 and not gr['physical_grasp_qualified']
    xml=ET.parse(scene/'world.xml').getroot();absolve_assets(xml,scene/'world.xml')
    pen=ET.parse(asset/'model.xml').getroot();absolve_assets(pen,asset/'model.xml')
    for section in ['asset','worldbody','actuator','sensor']:
        if xml.find(section) is None:ET.SubElement(xml,section)
        for node in pen.find(section):xml.find(section).append(deepcopy(node))
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    old=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));original=json.loads((scene/'initial_state.json').read_text())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    for j in range(old.njnt):
        width=7 if old.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        d.joint(old.joint(j).name).qpos[:]=original['qpos'][old.jnt_qposadr[j]:old.jnt_qposadr[j]+width]
    d.joint('nicolet_cover_hinge').qpos[0]=-1.06746
    mujoco.mj_forward(m,d);initial=d.qpos.copy();audit=NativeMountAudit(m)
    panel=pose(d.body('installed_pike_panel_source_frame'));normal=panel[:3,2]
    coupon=m.body('optical_witness_white').id;pen_bodies={m.body('vacuum_pen').id}
    robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in pen_bodies:pen_bodies.add(b)
    vertices=np.vstack([audit._local_vertices(g) for g in range(m.ngeom) if m.geom_bodyid[g]==coupon])
    back=float(vertices[:,2].max());face=audit.candidates['optical_witness_white']['point']
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=np.array([m.joint(n).id for n in selected]);qa=m.jnt_qposadr[joints]
    lo=m.jnt_range[joints,0]+.005;hi=m.jnt_range[joints,1]-.005
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    relevant=np.isin(m.geom_bodyid,list(robot|pen_bodies|{coupon}))
    imp=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imp['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    rows=[];paths={};finished=False
    for gi,proposal in enumerate(gr['candidates'][:args.max_grasps]):
        wrist_in_pen=np.eye(4);wrist_in_pen[:3,:3]=proposal['wrist_in_pen_rotation'];wrist_in_pen[:3,3]=proposal['wrist_in_pen_position_m']
        for bx,by in [(5.8,-5.25),(5.65,-5.25),(5.93,-5.25),(5.8,-5.05),(5.8,-5.45)]:
            for angle in [0.,90.,180.,270.,45.,135.,225.,315.]:
                d.qpos[:]=initial;d.qpos[:2]=[bx,by];d.qpos[3:7]=[1.,0.,0.,0.]
                for name,value in proposal['q'].items():d.joint(name).qpos[0]=value
                d.qpos[qa[:3]]=0.;q=np.clip(d.qpos[qa],lo,hi)
                specimen=np.eye(4);specimen[:3,:3]=panel[:3,:3]@Rotation.from_euler('z',angle,degrees=True).as_matrix()
                target_face=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane+.00001]
                specimen[:3,3]=target_face-specimen[:3,:3]@face
                tool=specimen.copy();tool[:3,3]=specimen[:3,3]+specimen[:3,:3]@np.array([0.,0.,back+.030+.00001])
                wrist_target=tool@wrist_in_pen
                trajectory=[];failure=None
                # Check the seated endpoint first, then the entire 60 mm
                # withdrawal in 5 mm increments. Reverse for insertion use.
                for dz in np.linspace(0.,.06,13):
                    target=wrist_target.copy();target[:3,3]+=normal*dz;anchor=q.copy()
                    def residual(values):
                        d.qpos[qa]=values;mujoco.mj_kinematics(m,d);actual=pose(d.body('right_wrist_yaw_link'))
                        return np.r_[(actual[:3,3]-target[:3,3])/.01,
                            Rotation.from_matrix(target[:3,:3]@actual[:3,:3].T).as_rotvec()/.1,.0001*(values-anchor)]
                    fit=least_squares(residual,q,bounds=(lo,hi),max_nfev=140,ftol=1e-9,xtol=1e-9,gtol=1e-9)
                    error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
                    if pe>.0002 or re>.005:
                        failure=dict(kind='reach',height_offset_m=float(dz),position_error_m=pe,rotation_error_rad=re);break
                    q=fit.x.copy();moving_pen=tool.copy();moving_pen[:3,3]+=normal*dz
                    moving_specimen=specimen.copy();moving_specimen[:3,3]+=normal*dz
                    assign(d,'vacuum_pen',moving_pen);assign(d,'optical_witness_white',moving_specimen)
                    mujoco.mj_fwdPosition(m,d);hits=[]
                    for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                        contact=d.contact[int(ci)];gs=list(map(int,contact.geom));bs=set(map(int,m.geom_bodyid[gs]));names=[m.geom(g).name for g in gs]
                        sole=bool(floors.intersection(gs)) and any('ankle_roll_link_collision' in n for n in names)
                        grip=bool(pen_bodies.intersection(bs)) and bool(fingers.intersection(bs))
                        bound=.001 if sole else .00025 if grip else .00002
                        paint=coupon in bs and bool(pen_bodies.intersection(bs)) and any('paint' in n for n in names)
                        if contact.dist < -bound or paint and contact.dist<=0.:
                            hits.append(dict(parts=names,penetration_m=-float(contact.dist),paint_tool=paint))
                    if hits:failure=dict(kind='collision',height_offset_m=float(dz),contacts=hits[:10]);break
                    trajectory.append(d.qpos.copy())
                index=len(rows);row=dict(candidate=index,grasp_index=gi,base_xy_m=[bx,by],pen_yaw_deg=angle,
                    passed_static_access=failure is None,states_checked=len(trajectory),failure=failure)
                rows.append(row);print(json.dumps(row),flush=True)
                if failure is None:
                    paths[str(index)]=np.asarray(trajectory)
                    if args.stop_after_clear_path:finished=True;break
            if finished:break
        if finished:break
    np.savez_compressed(out/'offline_paths.npz',**paths)
    report=dict(scope=__doc__,tested=len(rows),passing_paths=len(paths),rows=rows,
        source_scene_sha256=sha(scene/'world.xml'),source_asset_sha256=sha(asset/'source.json'),
        source_grasp_sha256=sha(grasp/'review.json'),world_sha256=sha(out/'world.xml'),
        source_sha256=sha(out/Path(__file__).name),paths_sha256=sha(out/'offline_paths.npz'),
        coupon_and_port_geometry_changed=False,full_original_room_retained=True,cover_opening_precondition=True,
        discrete_path_spacing_m=.005,physical_execution=False,robot_grasp_qualified=False,
        button_operation_qualified=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(0 if paths else 1)


if __name__=='__main__':main()
