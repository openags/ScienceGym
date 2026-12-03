"""Screen an offline cup-to-port path using the actual reference and hand meshes.

The cover is an explicitly open planning precondition. The held-object poses
are planning hypotheses, never writes to an execution plant or grasp evidence.
All original full-room geometry participates in native collision queries.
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
    for name in ['scene','grasp','reach','robot_model','seat','output']:p.add_argument(name,type=Path)
    p.add_argument('--transport-clearance',type=float,default=.14)
    p.add_argument('--candidate',type=int,nargs='+')
    p.add_argument('--placement-yaw-deg',type=float,default=0.,
        help='Rotate held reference and hand together around the vertical axis during transfer')
    p.add_argument('--collision-aware',action='store_true')
    p.add_argument('--pose-weight',type=float,default=1.,
        help='Weight the required wrist pose against soft clearance costs; final acceptance stays unchanged')
    p.add_argument('--free-azimuth',action='store_true',
        help='Optimize holder azimuth while preserving the required face-down axis')
    a=p.parse_args()
    if not 1<=a.pose_weight<=20:raise ValueError('Pose weight outside planner bounds')
    scene,grasp,reach,robot_path,seat,out=[getattr(a,n).resolve() for n in
        ['scene','grasp','reach','robot_model','seat','output']]
    binding=json.loads((scene/'binding.json').read_text());rr=json.loads((reach/'review.json').read_text())
    gr=json.loads((grasp/'review.json').read_text());sr=json.loads((seat/'review.json').read_text())
    assert rr['source_scene_sha256']==binding['world_sha256']==sha(scene/'world.xml')
    assert rr['source_grasp_sha256']==sha(grasp/'review.json') and rr['source_robot_sha256']==sha(robot_path)
    assert sr['passed_component_support'] and sr['source_world_sha256']==binding['world_sha256']
    assert sr['trials'][0]['trace_sha256']==sha(seat/'port_center_trace.npz')
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot_path));cd=mujoco.MjData(cm)
    qmap=[]
    for j in range(cm.njnt):
        joint=m.joint(cm.joint(j).name);width=7 if cm.joint(j).type==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(joint.qposadr[0],joint.qposadr[0]+width))
    ik=ArmIK(cm);solve_names=[cm.joint(int(j)).name for j in ik.joints]+['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']
    ids=np.array([cm.joint(n).id for n in solve_names]);qa=cm.jnt_qposadr[ids]
    lower=cm.jnt_range[ids,0]+.02;upper=cm.jnt_range[ids,1]-.02
    if a.free_azimuth:lower=np.r_[lower,-np.pi/2];upper=np.r_[upper,np.pi/2]
    with np.load(seat/'port_center_trace.npz') as z:mounted=z['samples'][-1,1:8].copy()
    with np.load(reach/'authored_paths.npz') as z:approaches={k:z[k].copy() for k in z.files}
    ref=m.body('pike_reference').id;refqa=m.joint('pike_reference_free').qposadr[0]
    bodies={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:bodies.add(b)
    robot=np.isin(m.geom_bodyid,list(bodies));relevant=robot|(m.geom_bodyid==ref)
    robot_ids=np.flatnonzero(robot);slots={int(g):i for i,g in enumerate(robot_ids)}
    original_margins=m.geom_margin.copy()
    names=[m.geom(g).name for g in range(m.ngeom)]
    imp=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imp['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    rows=[];paths={};targets={};diagnostics={}
    for row in rr['rows']:
        if not row['passed']:continue
        if a.candidate is not None and row['candidate'] not in a.candidate:continue
        candidate=row['candidate'];proposal=gr['candidates'][row['grasp_index']]
        initial=approaches[str(candidate)][-1].copy();d.qpos[:]=initial
        d.joint('nicolet_cover_hinge').qpos[0]=-1.07;initial=d.qpos.copy();mujoco.mj_kinematics(m,d)
        start=d.body(ref).xpos.copy();reference_rotation=d.body(ref).xmat.reshape(3,3).copy()
        wrist=np.array(proposal['wrist_work_position_m']);R=np.array(proposal['wrist_work_rotation'])
        offset=wrist-start;fingers={m.body(c['part']).id for c in proposal['contacts']}
        # Lift clear of the front wall before translating into the open bay.
        high=max(start[2],mounted[2])+a.transport_clearance
        waypoints=np.array([start,[*start[:2],high],[*mounted[:2],high],mounted[:3]])
        requested=[];phases=[];yaw_fractions=[]
        for phase,(begin,end) in enumerate(zip(waypoints[:-1],waypoints[1:])):
            count=max(1,int(np.ceil(np.linalg.norm(end-begin)/.005)))
            for u in np.linspace(0,1,count+1)[0 if phase==0 else 1:]:
                requested.append(begin+u*(end-begin));phases.append(phase)
                yaw_fractions.append(0. if phase==0 else u if phase==1 else 1.)
        cd.qpos[:]=initial[qmap];q=cd.qpos[qa].copy()
        if a.free_azimuth:q=np.r_[q,0.]
        path=[];failure=None;max_error=0.
        for k,position in enumerate(requested):
            turn=Rotation.from_euler('z',a.placement_yaw_deg*yaw_fractions[k],degrees=True).as_matrix()
            target=position+turn@offset;desired_rotation=turn@R;anchor=q.copy()
            avoid=False
            def query():
                d.qpos[:]=initial;d.qpos[qmap]=cd.qpos;d.qpos[refqa:refqa+3]=position
                d.qpos[refqa+3:refqa+7]=Rotation.from_matrix(turn@reference_rotation).as_quat(scalar_first=True)
                mujoco.mj_fwdPosition(m,d)
            def residual(x):
                nonlocal turn,target,desired_rotation
                if a.free_azimuth:
                    turn=Rotation.from_euler('z',x[-1]).as_matrix()
                    target=position+turn@offset;desired_rotation=turn@R
                cd.qpos[qa]=x[:len(qa)];mujoco.mj_kinematics(cm,cd);site=cd.site('right_wrist_reference')
                values=np.r_[a.pose_weight*(site.xpos-target)/.01,
                    a.pose_weight*Rotation.from_matrix(desired_rotation@site.xmat.reshape(3,3).T).as_rotvec()/.1,.0001*(x-anchor)]
                if a.free_azimuth:values=np.r_[values,.02*(x[-1]-anchor[-1])]
                if avoid:
                    query();penalty=np.zeros(len(robot_ids))
                    for ci in np.flatnonzero(np.any(robot[d.contact.geom],axis=1)):
                        c=d.contact[int(ci)];g=list(map(int,c.geom));bs=set(map(int,m.geom_bodyid[g]));parts=[names[x] for x in g]
                        grip=ref in bs and bool(fingers.intersection(bs)) and 'pike_reference_holder' in parts
                        if grip:continue
                        sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
                        clearance=-.001 if sole else .0005 if np.all(robot[g]) else .001
                        loss=max(0.,clearance-float(c.dist))/.001
                        for geom in g:
                            if geom in slots:penalty[slots[geom]]=max(penalty[slots[geom]],loss)
                    values=np.r_[values,penalty]
                return values
            fit=least_squares(residual,q,bounds=(lower,upper),max_nfev=200,
                ftol=1e-10,xtol=1e-10,gtol=1e-10)
            if a.collision_aware:
                avoid=True;m.geom_margin[robot_ids]=np.maximum(original_margins[robot_ids],.002)
                try:
                    fit=least_squares(residual,fit.x,bounds=(lower,upper),max_nfev=200,
                        ftol=1e-9,xtol=1e-9,gtol=1e-9)
                finally:m.geom_margin[:]=original_margins
            error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01/a.pose_weight);re=float(np.linalg.norm(error[3:6])*.1/a.pose_weight)
            max_error=max(max_error,pe)
            if pe>.0002 or re>.005:
                failure=dict(kind='reach',phase=phases[k],position=position.tolist(),position_error_m=pe,rotation_error_rad=re,
                    joint_values=fit.x.tolist(),limit_margins=np.minimum(fit.x-lower,upper-fit.x).tolist());break
            q=fit.x.copy();d.qpos[:]=initial;d.qpos[qmap]=cd.qpos;d.qpos[refqa:refqa+3]=position
            d.qpos[refqa+3:refqa+7]=Rotation.from_matrix(turn@reference_rotation).as_quat(scalar_first=True)
            # Only azimuth changes; the source optical face remains downward.
            mujoco.mj_fwdPosition(m,d);hits=[]
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                c=d.contact[int(ci)];g=list(map(int,c.geom));bs=set(map(int,m.geom_bodyid[g]));parts=[names[x] for x in g]
                sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
                grip=ref in bs and bool(fingers.intersection(bs)) and 'pike_reference_holder' in parts
                bound=.001 if sole else .00025 if grip else .00002
                if c.dist<-bound:hits.append(dict(parts=parts,depth_m=-float(c.dist)))
            if hits:
                failure=dict(kind='collision',phase=phases[k],position=position.tolist(),contacts=hits[:8]);break
            path.append(d.qpos.copy())
            if k%30==0:print(json.dumps(dict(candidate=candidate,checked_states=k+1,required_states=len(requested))),flush=True)
        passed=failure is None
        if passed:paths[str(candidate)]=np.array(path);targets[str(candidate)]=np.array(requested)
        else:diagnostics[str(candidate)]=np.array(path)
        result=dict(candidate=candidate,base_offset_m=row['base_offset_m'],passed=passed,
            states_checked=len(path),required_states=len(requested),maximum_position_error_m=max_error,failure=failure)
        rows.append(result);print(json.dumps(result),flush=True)
    np.savez_compressed(out/'paths.npz',**paths);np.savez_compressed(out/'object_targets.npz',**targets)
    np.savez_compressed(out/'rejected_partial_paths.npz',**diagnostics)
    report=dict(scope=__doc__,passed_candidates=len(paths),rows=rows,cover_required_angle_rad=-1.07,
        object_waypoints_m=waypoints.tolist(),reference_face_down_preserved=True,
        placement_yaw_deg=a.placement_yaw_deg,
        optimized_azimuth_with_face_down_constraint=a.free_azimuth,
        collision_aware_planning=a.collision_aware,planning_exterior_clearance_m=.001,
        wrist_pose_cost_weight=a.pose_weight,
        source_scene_sha256=sha(scene/'world.xml'),source_grasp_sha256=sha(grasp/'review.json'),
        source_reach_sha256=sha(reach/'review.json'),source_robot_sha256=sha(robot_path),
        source_seat_review_sha256=sha(seat/'review.json'),source_seat_trace_sha256=sha(seat/'port_center_trace.npz'),
        source_sha256=sha(out/Path(__file__).name),paths_sha256=sha(out/'paths.npz'),
        targets_sha256=sha(out/'object_targets.npz'),native_robot_execution=False,qualified_reference_installation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
