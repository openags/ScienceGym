"""Screen the carried arm and nominal tool through the final station route.

The public map and own estimated pose are the only geometric inputs. A rigid
upper-body yaw/translation sweep is a planning check, not walking simulation
or continuous collision certification. Native execution remains mandatory.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from held_arm_planning import pose, screen_paths
from robot_source_meshes import robot_source_meshes, source_adjacency
from source_proximity import SourceClearance


def sweep(model,own,prior,tool,request):
    data=mujoco.MjData(model);data.qpos[:]=own.qpos;mujoco.mj_forward(model,data)
    all_sources=robot_source_meshes(model,visual_groups=(1,2))
    root=model.body('right_shoulder_pitch_link').id
    def descendant(name):
        bid=model.body(name).id
        while bid and bid!=root:bid=int(model.body_parentid[bid])
        return bid==root
    sources={n:m for n,m in all_sources.items() if descendant(n)}
    robot=trimesh.collision.CollisionManager()
    for name,mesh in sources.items():robot.add_object(name,mesh,pose(data.body(name)))
    environment=trimesh.collision.CollisionManager();meshes={}
    for g in range(model.ngeom):
        if not model.body(model.geom_bodyid[g]).name.startswith('lab_') or model.geom_group[g]!=2:continue
        mid=int(model.geom_dataid[g]);va,vn=model.mesh_vertadr[mid],model.mesh_vertnum[mid]
        fa,fn=model.mesh_faceadr[mid],model.mesh_facenum[mid]
        mesh=trimesh.Trimesh(vertices=model.mesh_vert[va:va+vn],faces=model.mesh_face[fa:fa+fn],process=False)
        T=pose(data.geom(g));world=mesh.vertices@T[:3,:3].T+T[:3,3]
        if np.any(world.max(0)<data.qpos[:3]-1.5) or np.any(world.min(0)>data.qpos[:3]+1.5):continue
        name=model.geom(g).name;meshes[name]=mesh;environment.add_object(name,mesh,T)
    free=[j for j in range(model.njnt) if model.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE]
    if len(free)!=1:raise ValueError('Expected one own-robot free root')
    guard=SourceClearance(model,data,robot,sources,environment,meshes,[],
        source_adjacency(model,sources),active_free_joints=free)
    feet=np.array([data.site(s+'_sole').xpos[:2] for s in ['left','right']])
    center=np.mean(feet,axis=0)
    # The station walker shifts its COM over each support foot. A centerline
    # rigid turn misses that reach toward a neighbouring instrument.
    sway=(feet[0]-feet[1])*.5
    sway*=1.+.02/max(np.linalg.norm(sway),1e-12)
    forward=data.body('pelvis').xmat.reshape(3,3)[:,0];yaw=np.arctan2(forward[1],forward[0])
    angle=float(np.arctan2(np.sin(request['heading_rad']-yaw),np.cos(request['heading_rad']-yaw)))
    displacement=np.asarray(request['foot_center_xy_m'])-center
    if np.linalg.norm(displacement)>.4 or abs(angle)>.5:raise ValueError('Station sweep exceeds the declared local envelope')
    q=own.qpos.copy();rotation=Rotation.from_quat(q[3:7],scalar_first=True)
    relative=np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])
    cases=[(float(f),0.) for f in np.linspace(0.,1.,max(2,int(np.ceil(abs(angle)/np.deg2rad(1.)))+1))]
    cases += [(1.,float(f)) for f in np.linspace(0.,1.,max(2,int(np.ceil(np.linalg.norm(displacement)/.005))+1))[1:]]
    checks=[]
    planned_count=len(cases)*9
    for turn_fraction,move_fraction in cases:
        turn=Rotation.from_rotvec([0,0,angle*turn_fraction]);R=turn.as_matrix()
        failed=False
        for side,height in [(s,h) for s in [0.,-1.,1.] for h in [0.,-.04,.02]]:
            data.qpos[:]=q;data.qpos[3:7]=(turn*rotation).as_quat(scalar_first=True)
            data.qpos[:2]=center+(R@np.r_[q[:2]-center+side*sway,0.])[:2]+move_fraction*displacement
            data.qpos[2]+=height;mujoco.mj_forward(model,data)
            arm=guard.check(.005);gap=float(environment.min_distance_single(tool,pose(data.site('right_wrist_reference'))@relative))
            row=dict(turn_fraction=turn_fraction,move_fraction=move_fraction,support_sway_fraction=side,
                height_offset_m=height,arm=arm,nominal_tool_environment_gap_m=gap,passed=arm['clear'] and gap>=.008)
            checks.append(row)
            if not row['passed']:failed=True;break
        if failed:break
    return dict(passed=all(r['passed'] for r in checks) and len(checks)==planned_count,states=checks,
        arm_environment_margin_m=.005,nominal_tool_margin_m=.008,rotation_step_bound_rad=float(np.deg2rad(1.)),
        translation_step_bound_m=.005,upper_body_rigid_prediction_only=True,physical_execution_qualified=False)


def plan(model,own,prior,tool,request):
    initial=own.qpos.copy();rotation=own.site('right_wrist_reference').xmat.reshape(3,3).copy()
    position=own.site('right_wrist_reference').xpos.copy();pelvis=own.body('pelvis').xmat.reshape(3,3).copy()
    baseline=sweep(model,own,prior,tool,request);attempts=[]
    if baseline['passed']:return None,dict(baseline=baseline,selected=None,required=False)
    # Prefer a small inward shift with unchanged heel-down orientation. The
    # hand/tool must retain both source-self-clearance and the route margin.
    for shift in [[-.04,0.,0.],[-.06,0.,0.],[-.08,0.,0.],[-.10,0.,0.],[-.10,0.,.04]]:
        own.qpos[:]=initial;mujoco.mj_forward(model,own)
        target=np.r_[position+pelvis@shift,Rotation.from_matrix(rotation).as_quat(scalar_first=True)]
        paths,checks=screen_paths(model,own,prior,tool,target,heights=(0.,),joint_space=True)
        item=dict(shift_in_pelvis_m=shift,target_wrist=target.tolist(),arm_path_checks=checks)
        attempts.append(item)
        if not paths:continue
        path=paths['0.000'];own.qpos[:]=path[-1];mujoco.mj_forward(model,own)
        report=sweep(model,own,prior,tool,request);item['route_sweep']=report
        if report['passed']:
            own.qpos[:]=initial;mujoco.mj_forward(model,own)
            return path,dict(baseline=baseline,attempts=attempts,selected=item,required=True,
                controller_object_truth_input=False,physical_execution_qualified=False)
    own.qpos[:]=initial;mujoco.mj_forward(model,own)
    return None,dict(baseline=baseline,attempts=attempts,selected=None,required=True,
        controller_object_truth_input=False,physical_execution_qualified=False)
