"""Screen a tilted bare-coupon approach with the unchanged held assembly.

The flat endpoint conflicts with the lower tweezer jaw. This alternative asks
whether the coupon edge can approach the port first, with the jaw still above
the surface. Release, settling flat, withdrawal and later pickup are NOT
established by this offline geometry screen. Plant files stay unchanged.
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
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','specimen_run','grasp_report','output']:parser.add_argument(name,type=Path)
    args=parser.parse_args();scene,source,grasp_path,out=[getattr(args,n).resolve() for n in
        ['scene','specimen_run','grasp_report','output']]
    grasp=json.loads(grasp_path.read_text());contract=json.loads((source/'contract.json').read_text())
    assert grasp['source_world_sha256']==sha(scene/'world.xml')
    assert grasp['source_specimen_trace_sha256']==sha(source/'trace.npz')
    assert contract['world_sha256']==sha(source/'world.xml')
    load(contract.get('collision_plugins',[]),sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    original=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(original)
    with np.load(source/'trace.npz') as trace:
        row=trace['samples'][np.searchsorted(trace['samples'][:,0],grasp['recorded_grasp_time_s']-1e-9)]
        od.qpos[:]=row[1:1+original.nq]
    mujoco.mj_kinematics(original,od)
    model=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));data=mujoco.MjData(model)
    assert model.nplugin==0
    data.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos']
    def descendants(name):
        bodies={model.body(name).id}
        for b in range(model.nbody):
            if int(model.body_parentid[b]) in bodies:bodies.add(b)
        return bodies
    robot=descendants('pelvis');hand=descendants('right_wrist_yaw_link');tool=descendants('tweezer')
    for j in range(model.njnt):
        if int(model.jnt_bodyid[j]) in robot|tool:data.joint(model.joint(j).name).qpos[:]=od.joint(model.joint(j).name).qpos
    data.joint('nicolet_cover_hinge').qpos[0]=-1.06746;mujoco.mj_forward(model,data)
    initial=data.qpos.copy();wrist_from_root=np.linalg.inv(pose(data.body('right_wrist_yaw_link')))@pose(data.body('pelvis'))
    tool_in_wrist=np.asarray(grasp['tool_in_wrist']);specimen_in_wrist=np.asarray(grasp['specimen_in_wrist'])
    coupon=model.body('optical_witness_white').id;audit=NativeMountAudit(model)
    panel=pose(data.body('installed_pike_panel_source_frame'));normal=panel[:3,2]
    vertices=np.vstack([audit._local_vertices(g) for g in range(model.ngeom) if model.geom_bodyid[g]==coupon])
    relevant=np.isin(model.geom_bodyid,list(hand|tool|{coupon}));ignored=robot-hand
    fingers={model.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    rows=[];paths={};best=None;best_penetration=float('inf')
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    for tilt in [5.,10.,15.,20.,25.,30.,35.]:
        for direction in [0.,90.,180.,270.]:
            for angle in range(0,360,10):
                Rz=Rotation.from_euler('z',angle,degrees=True).as_matrix()
                axis=np.array([np.cos(np.deg2rad(direction)),np.sin(np.deg2rad(direction)),0.])
                R=panel[:3,:3]@Rz@Rotation.from_rotvec(axis*np.deg2rad(tilt)).as_matrix()
                target=np.eye(4);target[:3,:3]=R
                target[:3,3]=panel[:3,3]+panel[:3,:3]@np.r_[audit.center_xy,audit.plane]
                target[:3,3]+=normal*(.00001-np.min(vertices@R.T@normal))
                bad=[];trajectory=[]
                for dz in [0.,.005,.01,.02,.04,.06]:
                    specimen=target.copy();specimen[:3,3]+=normal*dz
                    wrist=specimen@np.linalg.inv(specimen_in_wrist);root=wrist@wrist_from_root
                    data.qpos[:]=initial
                    data.qpos[:7]=np.r_[root[:3,3],Rotation.from_matrix(root[:3,:3]).as_quat(scalar_first=True)]
                    for name,T in [('tweezer',wrist@tool_in_wrist),('optical_witness_white',specimen)]:
                        data.joint(name+'_free').qpos[:]=np.r_[T[:3,3],Rotation.from_matrix(T[:3,:3]).as_quat(scalar_first=True)]
                    mujoco.mj_fwdPosition(model,data)
                    for ci in np.flatnonzero(np.any(relevant[data.contact.geom],axis=1)):
                        contact=data.contact[int(ci)];bodies=set(map(int,model.geom_bodyid[contact.geom]))
                        if bodies&ignored:continue
                        parts=[model.geom(int(g)).name for g in contact.geom]
                        grip=bool(bodies&tool) and bool(bodies&fingers)
                        paint_tool=coupon in bodies and bool(bodies&tool) and any('paint' in n for n in parts)
                        if contact.dist<(-.00025 if grip else -.00002) or paint_tool and contact.dist<=0.:
                            bad.append(dict(parts=parts,depth_m=-float(contact.dist),offset_m=dz))
                    if bad:break
                    trajectory.append(data.qpos.copy())
                key=str(len(rows));peak=max((b['depth_m'] for b in bad),default=0.)
                result=dict(candidate=key,tilt_degrees=tilt,tilt_axis_degrees=direction,yaw_degrees=angle,
                    terminal_clear=bool(trajectory),vertical_approach_clear=not bad,maximum_penetration_m=peak,
                    violations=sorted(bad,key=lambda b:b['depth_m'],reverse=True)[:5])
                rows.append(result)
                if peak<best_penetration:best_penetration=peak;best=data.qpos.copy()
                if not bad:paths[key]=np.asarray(trajectory[::-1]);print(json.dumps(result),flush=True)
    np.savez_compressed(out/'offline_paths.npz',**paths)
    np.savez_compressed(out/'least_penetration_pose.npz',qpos=best)
    report=dict(scope=__doc__,source_world_sha256=sha(scene/'world.xml'),source_trace_sha256=sha(source/'trace.npz'),
        source_grasp_report_sha256=sha(grasp_path),source_sha256=sha(out/Path(__file__).name),
        paths_sha256=sha(out/'offline_paths.npz'),tested=len(rows),passing_candidates=len(paths),
        clear_terminals=sum(r['terminal_clear'] for r in rows),rows=rows,
        hand_roll_regrasp_required=bool(grasp.get('hand_roll_about_tool_degrees',0.)),
        lower_edge_clearance_m=.00001,whole_body_reach_qualified=False,physical_placement_qualified=False,
        release_and_reacquisition_required=True,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['tested','passing_candidates','clear_terminals']}),flush=True)


if __name__=='__main__':main()
