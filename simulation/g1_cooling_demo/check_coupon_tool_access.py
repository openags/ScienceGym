"""Screen the recorded Dex3 grasp and full tweezer against sourced staging.

Rigid relocation is an offline access query, never a robot execution or a plant
state update. Finger posture and passive tool bending come from a verified
loaded tool-squeeze recording. Arm reach, perception and grasping the sample
still require an independently executed whole-robot controller.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from device_contact_scope import sha


def mesh_at(model,data,gid):
    kind=model.geom_type[gid]
    if kind==mujoco.mjtGeom.mjGEOM_MESH:
        mid=int(model.geom_dataid[gid]);adr,n=model.mesh_vertadr[mid],model.mesh_vertnum[mid]
        fa,fn=model.mesh_faceadr[mid],model.mesh_facenum[mid]
        mesh=trimesh.Trimesh(vertices=model.mesh_vert[adr:adr+n],faces=model.mesh_face[fa:fa+fn],process=False).convex_hull
    elif kind==mujoco.mjtGeom.mjGEOM_BOX:mesh=trimesh.creation.box(extents=2*model.geom_size[gid])
    else:raise ValueError('Geometry type needs an explicit conservative representation: '+model.geom(gid).name)
    T=np.eye(4);T[:3,:3]=data.geom_xmat[gid].reshape(3,3);T[:3,3]=data.geom_xpos[gid]
    mesh.apply_transform(T);return mesh


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('tool_run',type=Path)
    p.add_argument('staging',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--bench-edge',action='store_true',help='Place the slide fully on the existing Cary bench front edge; retain its finite worktop obstacle')
    p.add_argument('--gap-m',type=float,default=.0012,help='Recorded opening to use for insertion, in metres')
    p.add_argument('--yaw-degrees',type=float,nargs='+',default=[0.],help='Approach directions around the bare rim; 90 degrees approaches along its tangent')
    p.add_argument('--max-pitch',type=float,default=90.)
    p.add_argument('--roll-degrees',type=int,choices=[0,180])
    p.add_argument('--grasp-inset-m',type=float,default=.0008)
    p.add_argument('--coupon-scene',type=Path,help='Use the actual specimen geometry of an explicitly versioned preparation candidate')
    a=p.parse_args();run,staging,out=[x.resolve() for x in [a.tool_run,a.staging,a.output]]
    if not .001<=a.gap_m<=.006:p.error('Insertion gap must be 1 to 6 mm')
    if not .0002<=a.grasp_inset_m<=.003:p.error('Invalid rim insertion proposal')
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'result.json').read_text())
    assert sha(run/'world.xml')==c['model_sha256'] and sha(run/'trace.npz')==r['trace_sha256']
    assert json.loads((run/'physical_review.json').read_text())['passed']
    sr=json.loads((staging/'review.json').read_text());assert sha(staging/'world.xml')==sr['world_sha256']
    selected=next(row for row in sr['rows'] if row['center_offset_m']==.005 and row['passed'])
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    hand={i for i in range(m.nbody) if m.body(i).name.startswith('right_hand_') or m.body(i).name=='right_wrist_yaw_link'}
    with np.load(run/'trace.npz') as z:times,q=z['time'],z['qpos']
    d.qpos[:]=q[0]
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in tool and m.jnt_type[j]==mujoco.mjtJoint.mjJNT_HINGE:d.qpos[m.jnt_qposadr[j]]=0.
    mujoco.mj_kinematics(m,d);ends={};root=m.body('tweezer').id
    for name,sign in [('negative',-1),('positive',1)]:
        b=max((b for b in tool if m.body(b).name.startswith(name+'_beam_')),key=lambda b:m.body(b).name)
        point=d.xpos[root]+d.xmat[root].reshape(3,3)@np.array([-.130,sign*.004,0.])
        ends[name]=(b,d.xmat[b].reshape(3,3).T@(point-d.xpos[b]))
    best=None
    indices=np.flatnonzero((times>=56.2)&(times<68.2))[::40]
    for index in indices:
        d.qpos[:]=q[index];mujoco.mj_kinematics(m,d)
        points={label:d.xpos[b]+d.xmat[b].reshape(3,3)@p for label,(b,p) in ends.items()}
        gap=float(np.linalg.norm(points['positive']-points['negative']))
        score=abs(gap-a.gap_m)
        if best is None or score<best[0]:best=(score,index,gap,points)
    _,index,gap,points=best;d.qpos[:]=q[index];mujoco.mj_forward(m,d)
    mid=(points['positive']+points['negative'])/2
    y=(points['positive']-points['negative'])/gap
    x=d.xpos[root]-mid;x-=y*np.dot(x,y);x/=np.linalg.norm(x)
    old_frame=np.column_stack((x,y,np.cross(x,y)))
    mover=trimesh.collision.CollisionManager();meshes={}
    for gid in range(m.ngeom):
        if int(m.geom_bodyid[gid]) not in tool|hand or not (m.geom_contype[gid] or m.geom_conaffinity[gid]):continue
        name=m.geom(gid).name;mesh=mesh_at(m,d,gid);mesh.vertices=(mesh.vertices-mid)@old_frame
        meshes[name]=mesh;mover.add_object(name,mesh)
    sm=mujoco.MjModel.from_xml_path(str(staging/'world.xml'));sd=mujoco.MjData(sm)
    sd.joint('optical_witness_white_free').qpos[:]=selected['final_coupon_qpos']
    sd.joint('ordinary_glass_slide_free').qpos[:]=selected['final_slide_qpos']
    mujoco.mj_forward(sm,sd);obstacles=trimesh.collision.CollisionManager();obstacle_meshes={}
    override=None
    if a.coupon_scene:
        from frozen_collision_plugins import load
        candidate=a.coupon_scene.resolve();cb=json.loads((candidate/'binding.json').read_text())
        assert sha(candidate/'world.xml')==cb['world_sha256']
        load(cb['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
        cm=mujoco.MjModel.from_xml_path(str(candidate/'world.xml'));cd=mujoco.MjData(cm)
        ci=json.loads((candidate/'initial_state.json').read_text());cd.qpos[:]=ci['qpos'];mujoco.mj_forward(cm,cd)
        def transform(data,name):
            T=np.eye(4);T[:3,:3]=data.body(name).xmat.reshape(3,3);T[:3,3]=data.body(name).xpos;return T
        transfer=transform(sd,'optical_witness_white')@np.linalg.inv(transform(cd,'optical_witness_white'))
        override=dict(world_sha256=cb['world_sha256'],binding_sha256=sha(candidate/'binding.json'),
                      specimen_preparation_sha256=cb.get('specimen_preparation_sha256'),source=str(candidate))
    for gid in range(sm.ngeom):
        if sm.geom(gid).name in ['work_surface','lower_tip_envelope'] or not (sm.geom_contype[gid] or sm.geom_conaffinity[gid]):continue
        name=sm.geom(gid).name;mesh=mesh_at(sm,sd,gid)
        if override and sm.geom_bodyid[gid]==sm.body('optical_witness_white').id:
            mesh=mesh_at(cm,cd,cm.geom(name).id);mesh.apply_transform(transfer)
        obstacles.add_object(name,mesh);obstacle_meshes[name]=mesh
    copper=obstacle_meshes['optical_copper_witness'];target=np.array([selected['final_coupon_qpos'][0]+.0125-a.grasp_inset_m,0.,copper.bounds[:,2].mean()])
    paint_edge=max(mesh.bounds[1,0] for name,mesh in obstacle_meshes.items() if 'paint' in name)
    if target[0]-paint_edge<.0003:raise ValueError('Proposed tip center lacks the declared uncoated radial clearance')
    bench_source=None
    if a.bench_edge:
        source_path=Path(__file__).resolve().parents[2]/'viewer/cooling_concept_v2/specimen_staging.json'
        bench_source=json.loads(source_path.read_text())['rows'][0]['bench_bounds_m']
        bounds=np.array(bench_source);extent=bounds[1]-bounds[0]
        # +X is outward from the front edge; local Y follows the bench length.
        bench=trimesh.creation.box(extents=[extent[1],extent[0],extent[2]])
        bench.apply_translation([.0125-extent[1]/2,0.,-extent[2]/2])
        obstacle_meshes['existing_cary_bench_worktop_envelope']=bench
        obstacles.add_object('existing_cary_bench_worktop_envelope',bench)
    all_vertices=np.vstack([mesh.vertices for mesh in meshes.values()]);rows=[];accepted=None
    for angle,roll,yaw in [(pitch,roll,yaw) for pitch in [0,5,10,15,25,35,45,60] if pitch<=a.max_pitch for roll in [0,180] if a.roll_degrees is None or roll==a.roll_degrees for yaw in a.yaw_degrees]:
        t=np.deg2rad(angle);tx=np.array([np.cos(t),0,np.sin(t)]);ty=np.array([-np.sin(t),0,np.cos(t)])
        if roll==180:ty=-ty
        frame=np.column_stack((tx,ty,np.cross(tx,ty)))
        rz=np.deg2rad(yaw);frame=np.array([[np.cos(rz),-np.sin(rz),0],[np.sin(rz),np.cos(rz),0],[0,0,1]])@frame
        tx=frame[:,0]
        minimum_height=float('inf');failures=[];min_distance=float('inf');contained=False
        for advance in np.linspace(.02,0.,41):
            T=np.eye(4);T[:3,:3]=frame;T[:3,3]=target+advance*tx
            minimum_height=min(minimum_height,float((all_vertices@frame.T+T[:3,3])[:,2].min()))
            if a.bench_edge:
                b=obstacle_meshes['existing_cary_bench_worktop_envelope'].bounds
                vertices=all_vertices@frame.T+T[:3,3]
                contained |= bool(np.any(np.all((vertices>b[0]+1e-8)&(vertices<b[1]-1e-8),axis=1)))
            for name in meshes:mover.set_transform(name,T)
            collision,pairs=mover.in_collision_other(obstacles,return_names=True)
            if collision:failures.append(dict(advance_m=float(advance),pairs=sorted([list(p) for p in pairs])))
            min_distance=min(min_distance,float(mover.min_distance_other(obstacles)))
        passed=not failures and not contained and (a.bench_edge or minimum_height>.00005)
        row=dict(pitch_degrees=angle,roll_degrees=roll,yaw_degrees=yaw,passed_static_access=passed,minimum_worktop_clearance_m=minimum_height,
            minimum_object_distance_m=min_distance,collisions=failures[:5],sampled_approach_states=41)
        rows.append(row)
        if passed and accepted is None:accepted=(frame.copy(),target.copy(),angle,roll,yaw)
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    if accepted:
        frame,target,angle,roll,yaw=accepted;scene=trimesh.Scene()
        for name,mesh in meshes.items():
            copied=mesh.copy();copied.vertices=copied.vertices@frame.T+target
            scene.add_geometry(copied,node_name=name,geom_name=name)
        for name,mesh in obstacle_meshes.items():scene.add_geometry(mesh,node_name=name,geom_name=name)
        scene.export(out/'access_candidate.glb')
    result=dict(scope=__doc__,source_trace_sha256=r['trace_sha256'],source_model_sha256=c['model_sha256'],
        staging_review_sha256=sha(staging/'review.json'),source_loaded_frame_time_s=float(times[index]),
        requested_insertion_gap_m=a.gap_m,recorded_inner_tip_gap_m=gap,moving_geometries=len(meshes),rows=rows,
        grasp_inset_m=a.grasp_inset_m,coupon_geometry_override=override,
        passing_orientations=sum(row['passed_static_access'] for row in rows),
        selected_pitch_degrees=None if accepted is None else accepted[2],
        selected_roll_degrees=None if accepted is None else accepted[3],
        selected_yaw_degrees=None if accepted is None else accepted[4],
        finite_existing_bench_used=a.bench_edge,source_bench_bounds_lab_m=bench_source,
        slide_front_edge_aligned_with_bench=a.bench_edge,
        robot_arm_ik_checked=False,physical_pickup_executed=False,qualified_robot_handling=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='scope'},indent=2))


if __name__=='__main__':main()
