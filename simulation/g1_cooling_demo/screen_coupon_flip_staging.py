"""Offline full-room reach/contact screen for a bare-coupon flip and handoff.

The unchanged recorded tweezer/coupon grasp is carried as a rigid hypothesis
only inside a planning copy. Two ordinary slides bridge the copper rim near
the existing bench edge. No pose assignment in this screen is live execution,
and a pass does not establish support, release, balance or sample preparation.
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
from frozen_collision_plugins import load
from plan_specimen_port_access import pose
from ftir_mount_audit import NativeMountAudit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','specimen','robot','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--stop-after-pass',action='store_true')
    parser.add_argument('--yaw',type=float,nargs='+',default=[180.,0.,90.,270.])
    parser.add_argument('--height',type=float,nargs='+',default=[.08,.12])
    parser.add_argument('--reverse-flip',action='store_true')
    parser.add_argument('--pivot-offset',type=float,nargs=2,default=[-.04,0.])
    parser.add_argument('--base-offset',type=float,nargs=2,default=[0.,0.])
    parser.add_argument('--x',type=float,nargs='+',default=[6.10,6.095,6.105,6.11])
    parser.add_argument('--y',type=float,nargs='+',default=[.82,.42])
    parser.add_argument('--collision-aware-ik',action='store_true',help='Penalize source wrist/torso self-contact inside the offline reach solver')
    parser.add_argument('--crouch',type=float,default=0.,help='Offline alternative initial stance: lower pelvis while preserving both sole poses')
    parser.add_argument('--crouch-on-lower',action='store_true',help='Screen a gradual crouch during sample lowering, with both soles fixed throughout')
    parser.add_argument('--include-release-exit',action='store_true',help='Also screen source finger opening and a 10 cm withdrawal with the specimen left at its support')
    parser.add_argument('--release-retreat-m',type=float,default=0.,help='Small outward wrist withdrawal during finger opening; offline hypothesis only')
    parser.add_argument('--fixed-release-frame',action='store_true',help='Hold the tool body frame while screening passive jaw opening, rather than copying source gravity drift')
    parser.add_argument('--release-lowering-m',type=float,default=0.,help='Bounded wrist lowering during opening to unload the lower jaw')
    parser.add_argument('--release-source-time-s',type=float,default=22.51,help='Source opening state used for screening; early 22.51 s does not yet fully open the real jaws')
    args=parser.parse_args();scene,source,robot,out=[getattr(args,n).resolve() for n in ['scene','specimen','robot','output']]
    if not 0.<=args.crouch<=.25:parser.error('Crouch candidate must be between 0 and 0.25 m')
    if not 0.<=args.release_retreat_m<=.005:parser.error('Release withdrawal must be between zero and 5 mm')
    if not 0.<=args.release_lowering_m<=.0003:parser.error('Release lowering must be between zero and 0.3 mm')
    if not 22.51<=args.release_source_time_s<=24.5:parser.error('Opening state must belong to the source release/withdrawal interval')
    contract=json.loads((source/'contract.json').read_text());review=json.loads((source/'review.json').read_text())
    assert contract['world_sha256']==sha(source/'world.xml') and review['trace_sha256']==sha(source/'trace.npz')
    assert review['passed_full_body_development_probe']
    load(contract.get('collision_plugins',[]),sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    old=mujoco.MjModel.from_xml_path(str(source/'world.xml'));od=mujoco.MjData(old)
    with np.load(source/'trace.npz') as z:
        row=z['samples'][np.searchsorted(z['samples'][:,0],18.)];od.qpos[:]=row[1:1+old.nq]
    mujoco.mj_forward(old,od)
    initial_coupon=pose(od.body('optical_witness_white'));initial_wrist=pose(od.body('right_wrist_yaw_link'))
    coupon_in_wrist=np.linalg.inv(initial_wrist)@initial_coupon
    tool_in_wrist=np.linalg.inv(initial_wrist)@pose(od.body('tweezer'))
    held_qpos=od.qpos.copy()
    with np.load(source/'trace.npz') as z:
        opened_row=z['samples'][np.searchsorted(z['samples'][:,0],args.release_source_time_s)]
        od.qpos[:]=opened_row[1:1+old.nq]
    mujoco.mj_forward(old,od)
    opened_tool_in_wrist=np.linalg.inv(pose(od.body('right_wrist_yaw_link')))@pose(od.body('tweezer'))
    opened_qpos=od.qpos.copy();od.qpos[:]=held_qpos;mujoco.mj_forward(old,od)
    xml=ET.parse(scene/'world.xml').getroot();absolve_assets(xml,scene/'world.xml')
    slide=xml.find(".//body[@name='materials_glass_slide']")
    slide_geoms={g.get('name') for g in slide.iter('geom')}
    support_pairs=[deepcopy(p) for p in xml.findall('contact/pair')
        if p.get('geom1') in slide_geoms or p.get('geom2') in slide_geoms]
    copied_support_pairs=[]
    for side in ['a','b']:
        body=deepcopy(slide);body.set('name','staging_slide_'+side)
        for node in body.iter():
            if node is body:continue
            if node.get('name'):node.set('name','staging_'+side+'_'+node.get('name'))
        xml.find('worldbody').append(body)
        # A duplicated ordinary slide must retain its original contact
        # interfaces, including the source copper/glass support response.
        # Geometry alone silently falls back to a different mixed response.
        for source_pair in support_pairs:
            pair=deepcopy(source_pair)
            if pair.get('name'):pair.set('name','staging_'+side+'_'+pair.get('name'))
            for field in ['geom1','geom2']:
                if pair.get(field) in slide_geoms:pair.set(field,'staging_'+side+'_'+pair.get(field))
            xml.find('contact').append(pair);copied_support_pairs.append(dict(pair.attrib))
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    mount_geometry=NativeMountAudit(m)
    copper_lower=float(mount_geometry._local_vertices(m.geom('optical_copper_witness').id)[:,2].min())
    base=np.asarray(json.loads((scene/'initial_state.json').read_text())['qpos'])
    d.qpos[:len(base)]=base
    robot_bodies={m.body('pelvis').id};tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot_bodies:robot_bodies.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
    coupon=m.body('optical_witness_white').id
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in robot_bodies|tool|{coupon}:
            d.joint(m.joint(j).name).qpos[:]=od.joint(m.joint(j).name).qpos
    d.qpos[:2]+=args.base_offset
    initial=d.qpos.copy()
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    joints=np.array([cm.joint(n).id for n in selected]);qa=cm.jnt_qposadr[joints]
    lo=cm.jnt_range[joints,0]+.005;hi=cm.jnt_range[joints,1]-.005
    native_qa=np.array([m.joint(n).qposadr[0] for n in selected])
    for j in range(cm.njnt):cd.joint(j).qpos[:]=d.joint(cm.joint(j).name).qpos
    crouch_errors=[];mujoco.mj_kinematics(cm,cd)
    feet={side:pose(cd.site(side+'_sole')) for side in ['left','right']};standing_root_z=float(cd.qpos[2])
    def apply_crouch(height):
        cd.qpos[2]=standing_root_z-height
        for side in ['left','right']:
            leg_names=[side+'_'+n+'_joint' for n in ['hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll']]
            leg_ids=np.array([cm.joint(n).id for n in leg_names]);leg_qa=cm.jnt_qposadr[leg_ids]
            leg_lo=cm.jnt_range[leg_ids,0]+.005;leg_hi=cm.jnt_range[leg_ids,1]-.005
            seed=cd.qpos[leg_qa].copy()
            if height>.1 and seed[3]<.2:seed[[0,3,4]]=[-.7,1.4,-.7]
            def leg_residual(q):
                cd.qpos[leg_qa]=q;mujoco.mj_kinematics(cm,cd);s=cd.site(side+'_sole');target=feet[side]
                return np.r_[(s.xpos-target[:3,3])/.01,Rotation.from_matrix(target[:3,:3]@s.xmat.reshape(3,3).T).as_rotvec()/.1]
            fit=least_squares(leg_residual,np.clip(seed,leg_lo,leg_hi),bounds=(leg_lo,leg_hi),max_nfev=150,
                ftol=1e-11,xtol=1e-11,gtol=1e-11)
            error=leg_residual(fit.x);crouch_errors.append(float(np.linalg.norm(error)))
            assert crouch_errors[-1]<1e-4,('Unable to preserve feet for this crouch hypothesis',side,crouch_errors[-1],fit.x.tolist())
        return float(np.max(crouch_errors[-2:]))
    if args.crouch and not args.crouch_on_lower:
        apply_crouch(args.crouch)
        for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=cd.joint(j).qpos
        initial=d.qpos.copy()
    cm_initial=cd.qpos.copy();relevant=np.isin(m.geom_bodyid,list(robot_bodies|tool|{coupon}))
    self_pairs=[(cm.geom(a).id,cm.geom(b).id) for a,b in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0')]]
    distance_points=np.zeros(6)
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    rows=[];paths={};targets={};cache={};stop=False;failed_prefixes={}
    # Worktop front is x=6.08000038, top z=0.85000002. Each slide's
    # centre stays over the worktop; overhang and final stability need dynamics.
    for x in args.x:
      if stop:break
      for y in args.y:
       if stop:break
       for yaw in args.yaw:
        if stop:break
        for height in args.height:
            if (yaw,height) in failed_prefixes:continue
            d.qpos[:]=initial;cd.qpos[:]=cm_initial
            for side,sign in [('a',-1.),('b',1.)]:
                # Source slide's 75 mm axis is local Y. Rotate it so the long
                # direction follows X and the 23.5 mm free gap lies along Y.
                d.joint('staging_'+side+'_materials_glass_slide_free').qpos[:]=[6.11,y+sign*(.0235/2+.0125),.85050002384,np.sqrt(.5),0.,0.,np.sqrt(.5)]
            q=np.clip(cd.qpos[qa],lo,hi);R0=initial_coupon[:3,:3]
            end_R=Rotation.from_euler('z',yaw,degrees=True).as_matrix()
            delta=Rotation.from_matrix(end_R@R0.T).as_rotvec()
            if args.reverse_flip:delta*=1.-2*np.pi/np.linalg.norm(delta)
            pivot=initial_coupon[:3,3]+[*args.pivot_offset,height]
            # Body-frame origin is not the copper centre. Use the actual
            # source lower-face coordinate, not an assumed half-thickness.
            target=np.array([x,y,.85100002384-copper_lower+.00001])
            commands=[]
            for u in np.linspace(0.,1.,9):commands.append((initial_coupon[:3,3]*(1-u)+pivot*u,R0,'raise'))
            for u in np.linspace(0.,1.,37)[1:]:commands.append((pivot,Rotation.from_rotvec(u*delta).as_matrix()@R0,'flip'))
            above=target+[0.,0.,height]
            for u in np.linspace(0.,1.,13)[1:]:commands.append((pivot*(1-u)+above*u,end_R,'transfer'))
            for u in np.linspace(0.,1.,25)[1:]:commands.append((above*(1-u)+target*u,end_R,'lower'))
            if args.include_release_exit:
                for u in np.linspace(0.,1.,17)[1:]:commands.append((target+[-args.release_retreat_m*u,0.,-args.release_lowering_m*u],end_R,'release'))
                for u in np.linspace(0.,1.,21)[1:]:commands.append((target+[-args.release_retreat_m-(.1-args.release_retreat_m)*u,0.,-args.release_lowering_m],end_R,'exit'))
            trajectory=[];wrist_targets=[];failure=None
            release_steps=0
            for index,(position,rotation,phase) in enumerate(commands):
                if args.crouch_on_lower:
                    lowering=(float(np.clip((above[2]-position[2])/(above[2]-target[2]),0.,1.))
                        if phase=='lower' else 1. if phase in {'release','exit'} else 0.)
                    try:apply_crouch(args.crouch*lowering)
                    except AssertionError as exc:
                        failure=dict(kind='stance_reach',phase=phase,index=index,error=str(exc));break
                    d.qpos[2]=cd.qpos[2]
                    for name in [side+'_'+n+'_joint' for side in ['left','right'] for n in ['hip_pitch','hip_roll','hip_yaw','knee','ankle_pitch','ankle_roll']]:
                        d.joint(name).qpos[:]=cd.joint(name).qpos
                specimen=np.eye(4);specimen[:3,:3]=rotation;specimen[:3,3]=position
                goal=specimen@np.linalg.inv(coupon_in_wrist);anchor=q.copy()
                def residual(values):
                    cd.qpos[qa]=values;mujoco.mj_kinematics(cm,cd);w=cd.site('right_wrist_reference')
                    clearance=[min(0.,mujoco.mj_geomDistance(cm,cd,g1,g2,.01,distance_points)-.0005)/.001
                        for g1,g2 in self_pairs] if args.collision_aware_ik else []
                    return np.r_[(w.xpos-goal[:3,3])/.01,
                        Rotation.from_matrix(goal[:3,:3]@w.xmat.reshape(3,3).T).as_rotvec()/.1,.0001*(values-anchor),clearance]
                fit=least_squares(residual,q,bounds=(lo,hi),max_nfev=150,ftol=1e-10,xtol=1e-10,gtol=1e-10)
                error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
                if pe>.0002 or re>.005:
                    saturated=[dict(joint=n,value_rad=float(value),lower_rad=float(low),upper_rad=float(high))
                        for n,value,low,high in zip(selected,fit.x,lo,hi) if min(value-low,high-value)<.01]
                    failure=dict(kind='reach',phase=phase,index=index,position_error_m=pe,rotation_error_rad=re,saturated_joints=saturated);break
                q=fit.x.copy();d.qpos[native_qa]=q
                actual=pose(cd.site('right_wrist_reference'))
                tool_frame=tool_in_wrist.copy()
                if phase in {'release','exit'}:
                    release_steps+=1;fraction=min(1.,release_steps/16.)
                    for j in range(old.njnt):
                        n=old.joint(j).name
                        if n.startswith(('right_hand_','negative_bend_','positive_bend_')):
                            start=int(old.jnt_qposadr[j]);value=(1.-fraction)*held_qpos[start]+fraction*opened_qpos[start]
                            d.joint(n).qpos[0]=value
                    tool_frame[:3,3]=(1.-fraction)*tool_in_wrist[:3,3]+fraction*opened_tool_in_wrist[:3,3]
                    delta_tool=Rotation.from_matrix(opened_tool_in_wrist[:3,:3]@tool_in_wrist[:3,:3].T).as_rotvec()
                    tool_frame[:3,:3]=Rotation.from_rotvec(fraction*delta_tool).as_matrix()@tool_in_wrist[:3,:3]
                    if args.fixed_release_frame:tool_frame=tool_in_wrist.copy()
                    fixed_coupon=np.eye(4);fixed_coupon[:3,:3]=end_R;fixed_coupon[:3,3]=target
                for name,T in [('tweezer',actual@tool_frame),('optical_witness_white',fixed_coupon if phase in {'release','exit'} else actual@coupon_in_wrist)]:
                    d.joint(name+'_free').qpos[:]=np.r_[T[:3,3],Rotation.from_matrix(T[:3,:3]).as_quat(scalar_first=True)]
                mujoco.mj_fwdPosition(m,d);bad=[]
                for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                    c=d.contact[int(ci)];key=tuple(map(int,c.geom))
                    if key not in cache:
                        bs=set(map(int,m.geom_bodyid[list(key)]));ns=[m.geom(g).name for g in key]
                        sole=bool(floors.intersection(key)) and any('ankle_roll_link_collision' in n for n in ns)
                        grip=bool(bs&tool) and bool(bs&fingers)
                        paint=coupon in bs and any('paint' in n for n in ns)
                        cache[key]=(ns,.001 if sole else .00025 if grip else .00002,paint)
                    ns,bound,paint=cache[key]
                    if c.dist < -bound or paint and c.dist<=0.:bad.append(dict(parts=ns,depth_m=-float(c.dist)))
                if bad:failure=dict(kind='collision',phase=phase,index=index,contacts=sorted(bad,key=lambda x:x['depth_m'],reverse=True)[:5]);break
                trajectory.append(d.qpos.copy());wrist_targets.append(goal)
            key=str(len(rows));entry=dict(candidate=key,coupon_xy_m=[x,y],coupon_yaw_degrees=yaw,
                height_m=height,states_checked=len(trajectory),passed=failure is None,failure=failure)
            rows.append(entry);print(json.dumps(entry),flush=True)
            if failure and failure['phase'] in {'raise','flip'}:failed_prefixes[yaw,height]=key
            if failure is None:
                paths[key]=np.asarray(trajectory);targets[key]=np.asarray(wrist_targets)
                if args.stop_after_pass:stop=True;break
    np.savez_compressed(out/'offline_paths.npz',**paths);np.savez_compressed(out/'wrist_targets.npz',**targets)
    result=dict(scope=__doc__,passing_paths=len(paths),rows=rows,world_sha256=sha(out/'world.xml'),
        paths_sha256=sha(out/'offline_paths.npz'),targets_sha256=sha(out/'wrist_targets.npz'),
        source_trace_sha256=sha(source/'trace.npz'),source_scene_sha256=sha(scene/'world.xml'),
        source_sha256=sha(out/Path(__file__).name),source_robot_sha256=sha(robot),
        grasp_hypothesis_time_s=float(row[0]),two_slide_gap_m=.0235,
        pivot_offset_m=args.pivot_offset,reverse_flip=args.reverse_flip,
        planning_base_offset_m=args.base_offset,base_reposition_executed=False,
        collision_aware_ik=args.collision_aware_ik,
        authored_crouch_m=args.crouch,sole_pose_fit_residuals=crouch_errors,crouch_executed=False,
        crouch_on_lower=args.crouch_on_lower,source_copper_lower_face_m=copper_lower,
        continuous_execution_qualified=False,release_and_exit_checked=bool(args.include_release_exit and paths),
        support_is_static_hypothesis=True,qualified_complete_experiment=False)
    result['release_retreat_m']=args.release_retreat_m
    result['fixed_release_frame']=args.fixed_release_frame
    result['release_lowering_m']=args.release_lowering_m
    result['release_source_time_s']=args.release_source_time_s
    result['copied_source_slide_contact_interfaces']=copied_support_pairs
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    raise SystemExit(0 if paths else 1)


if __name__=='__main__':main()
