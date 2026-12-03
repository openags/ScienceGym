"""Screen a turn-and-stage path using this room's existing glass supports.

Recorded robot, tool and coupon poses are private offline planning hypotheses.
Neither a rigid grasp assignment nor a clear geometric path is execution or
grip proof. No support is added or relocated, and the original scene remains
unchanged. Future control must replan from its own live public observations.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from ftir_mount_audit import NativeMountAudit


def pose(body):
    value=np.eye(4);value[:3,:3]=body.xmat.reshape(3,3);value[:3,3]=body.xpos
    return value


def assign(data,name,value):
    data.joint(name+'_free').qpos[:]=np.r_[value[:3,3],Rotation.from_matrix(value[:3,:3]).as_quat(scalar_first=True)]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['source','public_robot','output']:p.add_argument(key,type=Path)
    p.add_argument('--time',type=float,required=True)
    p.add_argument('--pivot-offset',type=float,nargs=2,default=[-.04,0.])
    p.add_argument('--height',type=float,nargs='+',default=[.08,.12])
    p.add_argument('--yaw',type=float,nargs='+',default=[0.,180.])
    p.add_argument('--crouch-on-lower',type=float,default=0.)
    a=p.parse_args()
    if not 0.<=a.crouch_on_lower<=.20:p.error('Crouch must be between 0 and 0.20 m')
    c=json.loads((a.source/'contract.json').read_text());r=json.loads((a.source/'review.json').read_text())
    assert sha(a.source/'world.xml')==c['world_sha256'] and sha(a.source/'trace.npz')==r['trace_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    with zipfile.ZipFile(a.source/'trace.npz') as z:row=rows(z,'samples',round(a.time/.001),round(a.time/.001)+1)[0]
    assert abs(float(row[0])-a.time)<.0011
    d.qpos[:]=row[1:1+m.nq];mujoco.mj_forward(m,d);initial=d.qpos.copy()
    coupon=pose(d.body('optical_witness_white'));wrist=pose(d.site('right_wrist_reference'))
    held=np.linalg.inv(wrist)@coupon;tool_relative=np.linalg.inv(wrist)@pose(d.body('tweezer'))
    supports=[]
    for name in ['staging_a_materials_glass_slide_contact','staging_b_materials_glass_slide_contact']:
        g=m.geom(name).id;half=m.geom_size[g];corners=np.array([[x,y,z] for x in [-1,1] for y in [-1,1] for z in [-1,1]])*half
        world=corners@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]
        supports.append(dict(name=name,minimum=world.min(0),maximum=world.max(0)))
    supports.sort(key=lambda s:s['minimum'][1]);gap=supports[1]['minimum'][1]-supports[0]['maximum'][1]
    if not .0216<gap<.025:raise ValueError('Existing supports do not bridge the original bare copper rim')
    left=max(s['minimum'][0] for s in supports);right=min(s['maximum'][0] for s in supports)
    if right-left<.025:raise ValueError('Existing supports do not overlap sufficiently')
    y=(supports[0]['maximum'][1]+supports[1]['minimum'][1])/2
    z=max(s['maximum'][2] for s in supports)
    if abs(supports[0]['maximum'][2]-supports[1]['maximum'][2])>.0001:raise ValueError('Support surfaces are not level')
    audit=NativeMountAudit(m);copper_lower=float(audit._local_vertices(m.geom('optical_copper_witness').id)[:,2].min())
    # Position the whole disk over the front of the already present supports.
    target=np.array([left+.0125,y,z-copper_lower+.00002])
    cm=mujoco.MjModel.from_xml_path(str(a.public_robot));cd=mujoco.MjData(cm)
    for j in range(cm.njnt):cd.joint(j).qpos[:]=d.joint(cm.joint(j).name).qpos
    mujoco.mj_forward(cm,cd)
    own_initial=cd.qpos.copy()
    feet={side:pose(cd.site(side+'_sole')) for side in ['left','right']}
    def crouch(height):
        cd.qpos[2]=own_initial[2]-height
        maximum=0.
        for side in ['left','right']:
            leg_names=[side+'_'+n+'_joint' for n in ['hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll']]
            leg_ids=np.array([cm.joint(n).id for n in leg_names]);leg_qa=cm.jnt_qposadr[leg_ids]
            lo=cm.jnt_range[leg_ids,0]+.005;hi=cm.jnt_range[leg_ids,1]-.005;goal=feet[side]
            def error(values):
                cd.qpos[leg_qa]=values;mujoco.mj_kinematics(cm,cd);actual=pose(cd.site(side+'_sole'))
                return np.r_[(actual[:3,3]-goal[:3,3])/.01,Rotation.from_matrix(goal[:3,:3]@actual[:3,:3].T).as_rotvec()/.1]
            fit=least_squares(error,np.clip(cd.qpos[leg_qa],lo,hi),bounds=(lo,hi),max_nfev=150,ftol=1e-11,xtol=1e-11,gtol=1e-11)
            maximum=max(maximum,float(np.linalg.norm(error(fit.x))))
        return maximum
    names=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    ids=np.array([cm.joint(n).id for n in names]);qa=cm.jnt_qposadr[ids]
    lower=cm.jnt_range[ids,0]+.005;upper=cm.jnt_range[ids,1]-.005
    robot={m.body('pelvis').id};tool={m.body('tweezer').id};sample=m.body('optical_witness_white').id
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
    relevant=np.isin(m.geom_bodyid,list(robot|tool|{sample}))
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    self_pairs=[(cm.geom(x).id,cm.geom(y).id) for x,y in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0'),
        ('right_shoulder_yaw_link_collision_0','torso_link_collision_0')]]
    points=np.zeros(6);records=[];paths={};targets={}
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    for yaw in a.yaw:
      for height in a.height:
       for reverse in [False,True]:
        d.qpos[:]=initial;cd.qpos[:]=own_initial;q=cd.qpos[qa].copy()
        end=Rotation.from_euler('z',yaw,degrees=True).as_matrix();delta=Rotation.from_matrix(end@coupon[:3,:3].T).as_rotvec()
        if reverse:delta*=1.-2*np.pi/np.linalg.norm(delta)
        pivot=coupon[:3,3]+[*a.pivot_offset,height];above=target+[0.,0.,height];commands=[]
        for u in np.linspace(0.,1.,9):commands.append((coupon[:3,3]*(1-u)+pivot*u,coupon[:3,:3],'raise'))
        for u in np.linspace(0.,1.,37)[1:]:commands.append((pivot,Rotation.from_rotvec(u*delta).as_matrix()@coupon[:3,:3],'turn'))
        for u in np.linspace(0.,1.,13)[1:]:commands.append((pivot*(1-u)+above*u,end,'transfer'))
        for u in np.linspace(0.,1.,25)[1:]:commands.append((above*(1-u)+target*u,end,'lower'))
        states=[];wrists=[];failure=None
        for index,(position,rotation,phase) in enumerate(commands):
            if phase=='lower' and a.crouch_on_lower:
                fraction=float(np.clip((above[2]-position[2])/height,0.,1.))
                foot_error=crouch(fraction*a.crouch_on_lower)
                if foot_error>1e-4:
                    failure=dict(phase=phase,index=index,kind='fixed_sole_crouch',scaled_foot_pose_error=foot_error);break
            specimen=np.eye(4);specimen[:3,:3]=rotation;specimen[:3,3]=position
            goal=specimen@np.linalg.inv(held);anchor=q.copy()
            def residual(values):
                cd.qpos[qa]=values;mujoco.mj_kinematics(cm,cd);mujoco.mj_comPos(cm,cd);actual=pose(cd.site('right_wrist_reference'))
                clearance=[min(0.,mujoco.mj_geomDistance(cm,cd,g1,g2,.01,points)-.0008)/.001 for g1,g2 in self_pairs]
                return np.r_[(actual[:3,3]-goal[:3,3])/.01,Rotation.from_matrix(goal[:3,:3]@actual[:3,:3].T).as_rotvec()/.1,clearance,.0001*(values-anchor)]
            fit=least_squares(residual,np.clip(q,lower,upper),bounds=(lower,upper),max_nfev=160,ftol=1e-9,xtol=1e-9,gtol=1e-9)
            error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
            if pe>.0002 or re>.005:
                failure=dict(phase=phase,index=index,kind='reach',position_error_m=pe,rotation_error_rad=re);break
            q=fit.x.copy()
            for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=cd.joint(j).qpos
            assign(d,'optical_witness_white',specimen);assign(d,'tweezer',goal@tool_relative)
            mujoco.mj_fwdPosition(m,d);bad=[]
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                ct=d.contact[int(ci)];gs=list(map(int,ct.geom));bs=set(map(int,m.geom_bodyid[gs]));gn=[m.geom(g).name for g in gs]
                sole=bool(floors.intersection(gs)) and any('ankle_roll_link_collision' in n for n in gn)
                grip=bool(tool.intersection(bs)) and bool(fingers.intersection(bs))
                paint=sample in bs and bool(tool.intersection(bs)) and any(n.startswith('optical_paint_coat') for n in gn)
                bound=.001 if sole else .00025 if grip else .00002
                if ct.dist < -bound or paint and ct.dist<=0.:bad.append(dict(parts=gn,penetration_m=-float(ct.dist),paint_tool=paint))
            if bad:failure=dict(phase=phase,index=index,kind='contact',contacts=bad[:12]);break
            states.append(d.qpos.copy());wrists.append(goal.copy())
        key=f'yaw_{yaw:.0f}_height_{height:.2f}_reverse_{int(reverse)}'
        if failure is None:paths[key]=np.asarray(states);targets[key]=np.asarray(wrists)
        record=dict(candidate=key,states_checked=len(states),passed_static_path=failure is None,failure=failure)
        records.append(record);print(json.dumps(record),flush=True)
    np.savez_compressed(a.output/'offline_paths.npz',**paths);np.savez_compressed(a.output/'wrist_targets.npz',**targets)
    report=dict(scope=__doc__,rows=records,passing_paths=len(paths),source_time_s=float(row[0]),
        support_gap_m=float(gap),support_target_m=target.tolist(),source_contract_sha256=sha(a.source/'contract.json'),
        pivot_offset_m=a.pivot_offset,candidate_heights_m=a.height,candidate_yaws_degrees=a.yaw,
        crouch_on_lower_m=a.crouch_on_lower,feet_targets_retained_in_planning=True,
        source_trace_sha256=r['trace_sha256'],source_world_sha256=c['world_sha256'],public_model_sha256=sha(a.public_robot),
        source_sha256=sha(a.output/Path(__file__).name),paths_sha256=sha(a.output/'offline_paths.npz'),
        source_grip_qualification_transferred=False,original_scene_changed=False,source_supports_relocated=False,
        loaded_turning_executed=False,release_checked=False,live_sensor_replanning_required=True,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
