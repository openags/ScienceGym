"""Public-model arm planning from observed own state and an authored work pose.

Only the controller copy is moved. Source mesh clearance and native own-robot
collision tests screen every arm sample; held-tool contact accuracy remains
unqualified because nominal grasp geometry is only a bounded search prior.
"""
import copy
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp
from scipy.optimize import least_squares
import trimesh

from ftir_hand import ArmIK
from robot_source_meshes import robot_source_meshes, source_adjacency
from source_proximity import SourceClearance
from carry_tool_actor import declared_sole_support, validate_support_prior


def pose(obj):
    value=np.eye(4);value[:3,:3]=obj.xmat.reshape(3,3);value[:3,3]=obj.xpos
    return value


def screen_paths(model, data, prior, tool, target, *, heights=(.06,.09,.12), inspection_roll_degrees=None, joint_space=False, minimum_tool_gap=.008, waist_motion_limit_rad=0.):
    target=np.asarray(target,dtype=float)
    if target.shape!=(7,) or not np.isfinite(target).all():raise ValueError('Invalid authored wrist target')
    if any(not 0.<=h<=.15 for h in heights):raise ValueError('Inspection height outside declared approach envelope')
    if not .001<=minimum_tool_gap<=.008:raise ValueError('Nominal tool clearance must remain between 1 and 8 mm')
    if not 0.<=waist_motion_limit_rad<=.05:raise ValueError('Optional waist motion must stay within 0.05 rad of the sensed pose')
    if inspection_roll_degrees is not None and abs(inspection_roll_degrees)>60.:raise ValueError('Inspection roll exceeds 60 degrees')
    initial=data.qpos.copy();ik=ArmIK(model,with_waist=waist_motion_limit_rad>0.)
    if waist_motion_limit_rad:
        waist=np.array([i for i,j in enumerate(ik.joints) if model.joint(int(j)).name.startswith('waist_')])
        ik.low[waist]=np.maximum(ik.low[waist],initial[ik.qa[waist]]-waist_motion_limit_rad)
        ik.high[waist]=np.minimum(ik.high[waist],initial[ik.qa[waist]]+waist_motion_limit_rad)
    relative=np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])
    target_rotation=Rotation.from_quat(target[3:],scalar_first=True).as_matrix()
    sources=robot_source_meshes(model,visual_groups=(1,2))
    robot=trimesh.collision.CollisionManager()
    for name,mesh in sources.items():robot.add_object(name,mesh,pose(data.body(name)))
    environment=trimesh.collision.CollisionManager();environment_meshes={}
    for g in range(model.ngeom):
        if not model.body(model.geom_bodyid[g]).name.startswith('lab_') or model.geom_group[g]!=2:continue
        mid=int(model.geom_dataid[g]);va,vn=model.mesh_vertadr[mid],model.mesh_vertnum[mid]
        fa,fn=model.mesh_faceadr[mid],model.mesh_facenum[mid]
        mesh=trimesh.Trimesh(vertices=model.mesh_vert[va:va+vn],faces=model.mesh_face[fa:fa+fn],process=False)
        transform=pose(data.geom(g));vertices=mesh.vertices@transform[:3,:3].T+transform[:3,3]
        if np.any(vertices.max(0)<data.qpos[:3]-1.3) or np.any(vertices.min(0)>data.qpos[:3]+1.3):continue
        name=model.geom(g).name;environment_meshes[name]=mesh;environment.add_object(name,mesh,transform)
    guard=SourceClearance(model,data,robot,sources,environment,environment_meshes,ik.joints,
        source_adjacency(model,sources),check_fixed_environment=False)
    collision_model=copy.copy(model);collision_model.opt.disableflags &= ~int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    collision_data=mujoco.MjData(collision_model)
    support=validate_support_prior(collision_model,prior['carry_support_contacts'])
    separation_pairs=[(model.geom(x).id,model.geom(y).id) for x,y in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0')]]
    distance_points=np.zeros(6)
    allowed={x['body'] for x in prior['grasp_geometry']['robot_contact_features']}
    def geometry(values):
        data.qpos[ik.qa]=values;mujoco.mj_forward(model,data)
        clearance=guard.check(.003)
        collision_data.qpos[:]=data.qpos;mujoco.mj_forward(collision_model,collision_data)
        collisions=[]
        for contact in collision_data.contact:
            if contact.dist>=-.00002:continue
            names=[collision_model.geom(int(g)).name for g in contact.geom]
            if declared_sole_support(collision_model,contact,support) and contact.dist>=-.001:continue
            collisions.append(dict(parts=names,penetration_m=-float(contact.dist)))
        held=pose(data.site('right_wrist_reference'))@relative
        gap=float(environment.min_distance_single(tool,held))
        for name in sources:robot.set_transform(name,pose(data.body(name)))
        _,contacts=robot.in_collision_single(tool,held,return_names=True)
        unexpected=sorted(set(contacts)-allowed)
        return dict(robot_clearance=clearance,native_robot_contacts=collisions,
            nominal_tool_environment_gap_m=gap,nominal_tool_robot_contacts=unexpected)

    def clear(values):
        check=geometry(values)
        return (check['robot_clearance']['clear'] and not check['native_robot_contacts']
            and check['nominal_tool_environment_gap_m']>=minimum_tool_gap and not check['nominal_tool_robot_contacts'])

    rows=[];paths={}
    for height in heights:
        data.qpos[:]=initial;mujoco.mj_forward(model,data);start=pose(data.site('right_wrist_reference'))
        goal=target[:3]+np.array([0.,0.,height])
        final_rotation=target_rotation
        if inspection_roll_degrees is not None:
            axis=(start@relative)[:3,0]
            final_rotation=Rotation.from_rotvec(np.radians(inspection_roll_degrees)*axis).as_matrix()@start[:3,:3]
        if joint_space:
            from joint_rrt import plan as joint_plan
            begin=initial[ik.qa].copy();rng=np.random.default_rng(61108)
            trials=[];selected=None
            for seed_index in range(16):
                seed=begin if seed_index==0 else rng.uniform(ik.low,ik.high)
                def residual(values):
                    data.qpos[ik.qa]=values;mujoco.mj_kinematics(model,data);w=data.site('right_wrist_reference')
                    gaps=[min(0.,mujoco.mj_geomDistance(model,data,x,y,.01,distance_points)-.0008)/.001 for x,y in separation_pairs]
                    return np.r_[(w.xpos-goal)/.01,Rotation.from_matrix(final_rotation@w.xmat.reshape(3,3).T).as_rotvec()/.1,.0001*(values-seed),gaps]
                fit=least_squares(residual,np.clip(seed,ik.low,ik.high),bounds=(ik.low,ik.high),max_nfev=250,ftol=1e-10,xtol=1e-10,gtol=1e-10)
                error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
                trial=dict(seed=seed_index,position_error_m=pe,rotation_error_rad=re)
                trials.append(trial)
                if pe>.001 or re>.02:continue
                goal_check=geometry(fit.x)
                trial['goal_geometry']=goal_check
                if (not goal_check['robot_clearance']['clear'] or goal_check['native_robot_contacts']
                    or goal_check['nominal_tool_environment_gap_m']<minimum_tool_gap or goal_check['nominal_tool_robot_contacts']):continue
                # First try a dense joint path; this avoids imposing an
                # unreachable intermediate Cartesian orientation near a wrist
                # singularity. Resort to bounded RRT only when it is obstructed.
                distance=float(np.linalg.norm(fit.x-begin))
                direct=np.linspace(begin,fit.x,max(2,int(np.ceil(distance/.008))+1))
                if all(clear(q) for q in direct):poly=[begin,fit.x];search=dict(kind='dense_direct_joint_path',states=len(direct))
                else:poly,search=joint_plan(begin,fit.x,ik.low,ik.high,clear,seed=61108+seed_index,iterations=350)
                trial['search']=search
                if poly is None:continue
                poly=np.asarray(poly);length=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(poly,axis=0),axis=1))]
                if length[-1]<1e-8:continue
                command=np.column_stack([np.interp(np.linspace(0,length[-1],61),length,poly[:,j]) for j in range(len(begin))])
                dense_ok=True;dense_states=0
                for x,y in zip(command[:-1],command[1:]):
                    edge=np.linspace(x,y,max(2,int(np.ceil(np.linalg.norm(y-x)/.008))+1))
                    if not all(clear(q) for q in edge):dense_ok=False;break
                    dense_states+=len(edge)
                if not dense_ok:trial['resampled_edges_clear']=False;continue
                selected=np.tile(initial,(61,1));selected[:,ik.qa]=command
                trial.update(resampled_edges_clear=True,dense_checked_states=dense_states)
                break
            key=f'{height:.3f}'
            if selected is not None:paths[key]=selected
            rows.append(dict(height_above_authored_work_target_m=height,passed=selected is not None,
                states=0 if selected is None else len(selected),kind='joint_space',trials=trials,
                failure=None if selected is not None else 'No clear joint route to the authored work orientation'))
            continue
        rotation=Slerp([0.,1.],Rotation.from_matrix([start[:3,:3],final_rotation]))
        path=[];checks=[];failure=None
        for fraction in np.linspace(0.,1.,61):
            position=start[:3,3]*(1.-fraction)+goal*fraction
            desired_rotation=rotation(fraction).as_matrix();anchor=data.qpos[ik.qa].copy()
            def residual(values):
                data.qpos[ik.qa]=values;mujoco.mj_kinematics(model,data);w=data.site('right_wrist_reference')
                clearance=[min(0.,mujoco.mj_geomDistance(model,data,x,y,.01,distance_points)-.0008)/.001
                    for x,y in separation_pairs]
                return np.r_[(w.xpos-position)/.01,
                    Rotation.from_matrix(desired_rotation@w.xmat.reshape(3,3).T).as_rotvec()/.1,
                    .0001*(values-anchor),clearance]
            fit=least_squares(residual,np.clip(anchor,ik.low,ik.high),bounds=(ik.low,ik.high),
                max_nfev=150,ftol=1e-10,xtol=1e-10,gtol=1e-10)
            error=residual(fit.x);q=fit.x;pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
            check=dict(fraction=float(fraction),position_error_m=pe,rotation_error_rad=re,**geometry(q))
            clearance=check['robot_clearance'];collisions=check['native_robot_contacts']
            gap=check['nominal_tool_environment_gap_m'];unexpected=check['nominal_tool_robot_contacts']
            checks.append(check)
            if pe>.001 or re>.02 or not clearance['clear'] or collisions or gap<minimum_tool_gap or unexpected:
                failure=check;break
            path.append(data.qpos.copy())
        key=f'{height:.3f}'
        if failure is None:paths[key]=np.asarray(path)
        rows.append(dict(height_above_authored_work_target_m=height,passed=failure is None,states=len(path),failure=failure,checks=checks))
    if waist_motion_limit_rad:
        for row in rows:row['waist_motion_limit_rad']=float(waist_motion_limit_rad)
    data.qpos[:]=initial;mujoco.mj_forward(model,data)
    return paths,rows
