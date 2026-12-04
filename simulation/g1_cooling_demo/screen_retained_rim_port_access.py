"""Check whether the observed rim grasp can approach the existing FTIR port.

This is an offline geometric screen of a shorter handling recipe: turn the
held original coupon paint-down, carry it with the same tweezers and release
over the original port. The recorded grasp is a geometric hypothesis, not a
qualified hold. Object transforms are assigned only in this planning copy.
Robot reach, loaded turning, transfer, release and final support are untested.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from ftir_mount_audit import NativeMountAudit


def transform(body):
    out=np.eye(4);out[:3,:3]=body.xmat.reshape(3,3);out[:3,3]=body.xpos
    return out


def assign(data,name,pose):
    data.joint(name+'_free').qpos[:]=np.r_[pose[:3,3],Rotation.from_matrix(pose[:3,:3]).as_quat(scalar_first=True)]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--time',type=float,required=True);a=p.parse_args()
    c=json.loads((a.source/'contract.json').read_text());r=json.loads((a.source/'review.json').read_text())
    assert c['world_sha256']==sha(a.source/'world.xml') and r['trace_sha256']==sha(a.source/'trace.npz')
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    with zipfile.ZipFile(a.source/'trace.npz') as z:
        row=rows(z,'samples',round(a.time/.001),round(a.time/.001)+1)[0]
    assert abs(float(row[0])-a.time)<.0011
    d.qpos[:]=row[1:1+m.nq];mujoco.mj_forward(m,d)
    relative=np.linalg.inv(transform(d.body('optical_witness_white')))@transform(d.body('tweezer'))
    # The instrument must be opened by the robot in a future execution.
    d.joint('nicolet_cover_hinge').qpos[0]=-1.06746
    mujoco.mj_forward(m,d);initial=d.qpos.copy();audit=NativeMountAudit(m)
    panel=transform(d.body('installed_pike_panel_source_frame'))
    face=audit.candidates['optical_witness_white']['point']
    tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    coupon=m.body('optical_witness_white').id
    moving=np.isin(m.geom_bodyid,list(tool|{coupon}));tool_mask=np.isin(m.geom_bodyid,list(tool))
    records=[];poses={}
    for yaw in np.arange(0.,360.,45.):
        for gap in [.00001,.0001,.0002,.0005]:
            orientation=panel[:3,:3]@Rotation.from_euler('z',yaw,degrees=True).as_matrix()
            path=[];failure=None
            for height in np.linspace(.06,gap,31):
                specimen=np.eye(4);specimen[:3,:3]=orientation
                specimen[:3,3]=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane+height]-orientation@face
                instrument=specimen@relative
                d.qpos[:]=initial;assign(d,'optical_witness_white',specimen);assign(d,'tweezer',instrument)
                mujoco.mj_fwdPosition(m,d);bad=[]
                for ci in np.flatnonzero(np.any(moving[d.contact.geom],axis=1)):
                    ct=d.contact[int(ci)];g1,g2=map(int,ct.geom);bs=set(map(int,m.geom_bodyid[[g1,g2]]))
                    if bs<=tool:continue
                    names=[m.geom(g).name for g in [g1,g2]]
                    paint=bool(np.any(tool_mask[[g1,g2]])) and any(n.startswith('optical_paint_coat') for n in names)
                    if ct.dist<-.00002 or paint and ct.dist<=0.:
                        bad.append(dict(parts=names,penetration_m=-float(ct.dist),tool_paint_contact=paint))
                if bad:
                    failure=dict(height_m=float(height),contacts=bad[:12]);break
                path.append(np.r_[d.joint('optical_witness_white_free').qpos,d.joint('tweezer_free').qpos])
            name=f'yaw_{yaw:.0f}_gap_{gap:.5f}';poses[name]=np.asarray(path)
            record=dict(candidate=name,yaw_degrees=float(yaw),release_height_m=gap,
                passing_tool_only_geometry=failure is None,states_checked=len(path),failure=failure)
            records.append(record);print(json.dumps(record),flush=True)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(a.output/'offline_object_paths.npz',**poses)
    report=dict(scope=__doc__,source_contract_sha256=sha(a.source/'contract.json'),source_trace_sha256=r['trace_sha256'],
        source_time_s=float(row[0]),source_world_sha256=c['world_sha256'],source_sha256=sha(__file__),
        rows=records,passing_tool_only_candidates=sum(x['passing_tool_only_geometry'] for x in records),
        recorded_grasp_qualification_transferred=False,original_scene_changed=False,
        cover_opening_is_unexecuted_precondition=True,robot_reach_checked=False,
        turn_carry_release_executed=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
