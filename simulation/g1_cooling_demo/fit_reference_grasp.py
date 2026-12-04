"""Fit official Dex3 surfaces to the exposed, non-optical reference holder.

Offline grasp authoring only. The reference remains in its original protective
cup. Source meshes, the cup clearance and official self collisions are checked;
no free-wrist force, robot reach, lift, transport or installation is qualified.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time
import xml.etree.ElementTree as ET

import fcl
import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation
import trimesh

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'analysis/g1_dex3_comparison_01'
sys.path.insert(0,str(SOURCE))
from fit_cover_grasp import SourceHand,NAMES,PARTS


def source_feature(mesh,axis,length,z):
    # Millimetre ray queries preserve small source-CAD faces.
    scaled=mesh.copy();scaled.apply_scale(1000.)
    origin=np.zeros(3);origin[axis]=length*1000.;origin[1-axis]=100.;origin[2]=z*1000.
    direction=np.zeros(3);direction[1-axis]=-1.
    hits,_,faces=scaled.ray.intersects_location([origin],[direction],multiple_hits=True)
    if not len(hits):raise ValueError('No source surface at proposed contact region')
    i=np.argmin(np.linalg.norm(hits-origin,axis=1))
    return hits[i]/1000.,mesh.face_normals[faces[i]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--seeds',type=int,default=12)
    parser.add_argument('--envelope-refine',action='store_true',
        help='Refine against sampled original mesh hulls and the conservative holder cylinder')
    parser.add_argument('--two-finger',action='store_true',
        help='Opposed thumb/index pinch with the middle finger folded clear')
    parser.add_argument('--port-seat',type=Path,
        help='Also require the same grasp to clear the actual port-side enclosure and bay walls')
    parser.add_argument('--seed-grasps',type=Path)
    args=parser.parse_args();scene=args.scene.resolve();out=args.output.resolve()
    contact_parts=PARTS[:2] if args.two_finger else PARTS
    binding=json.loads((scene/'binding.json').read_text())
    assert binding['world_sha256']==sha(scene/'world.xml')
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    model=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));data=mujoco.MjData(model)
    data.qpos[:]=json.loads((scene/'initial_state.json').read_text())['qpos'];mujoco.mj_forward(model,data)
    hand=SourceHand()
    xml=ET.parse(SOURCE/'hand_inspection.xml').getroot()
    ET.SubElement(xml.find('worldbody/body'),'freejoint',name='diagnostic_free_wrist')
    hm=mujoco.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'));hd=mujoco.MjData(hm)
    target=trimesh.collision.CollisionManager();cup=trimesh.collision.CollisionManager()
    meshes={}
    bodies={model.body(n).id:n for n in ['pike_reference','pike_reference_cap']}
    for gid in range(model.ngeom):
        if int(model.geom_bodyid[gid]) not in bodies or not (model.geom_contype[gid] or model.geom_conaffinity[gid]):continue
        if model.geom_type[gid]!=mujoco.mjtGeom.mjGEOM_MESH:raise ValueError('Unexpected source surface type')
        mid=int(model.geom_dataid[gid]);va=model.mesh_vertadr[mid];fa=model.mesh_faceadr[mid]
        mesh=trimesh.Trimesh(vertices=model.mesh_vert[va:va+model.mesh_vertnum[mid]],
            faces=model.mesh_face[fa:fa+model.mesh_facenum[mid]],process=False)
        T=np.eye(4);T[:3,:3]=data.geom_xmat[gid].reshape(3,3);T[:3,3]=data.geom_xpos[gid]
        mesh.apply_transform(T);name=model.geom(gid).name;meshes[name]=mesh
        (target if bodies[int(model.geom_bodyid[gid])]=='pike_reference' else cup).add_object(name,mesh)
    holder=meshes['pike_reference_holder'];center=holder.bounds.mean(axis=0)
    radius=float(np.max(np.linalg.norm(holder.vertices[:,:2]-center[:2],axis=1)))
    contact_z=float(holder.bounds[1,2]-.008)
    cup_top=max(mesh.bounds[1,2] for name,mesh in meshes.items() if 'cap_' in name)
    assert contact_z>cup_top+.01
    old=json.loads((HERE/'analysis/dex3_cover_grasp_02/grasps.json').read_text())['rows']
    old=[r for r in old if r['local_bar_pass']]
    lower=np.r_[[hand.limits[n]['intersection'][0]+.005 for n in NAMES],center+[-.25,-.25,-.02],[-np.pi]*3]
    upper=np.r_[[hand.limits[n]['intersection'][1]-.005 for n in NAMES],center+[.25,.25,.3],[np.pi]*3]
    if args.two_finger:
        lower[5:7]=[1.3-1e-6,1.5-1e-6];upper[5:7]=[1.3+1e-6,1.5+1e-6]
    initial_R=np.array([[0.,-1.,0.],[0.,0.,1.],[-1.,0.,0.]])
    surface_samples={}
    for name,mesh in hand.meshes.items():
        hull=mesh.convex_hull;edges=hull.vertices[hull.edges_unique]
        surface_samples[name]=np.vstack([hull.vertices,edges.mean(axis=1)])
    holder_half_height=float(holder.extents[2]/2)
    port_obstacles=None;port_bounds=[];port_source=None
    if args.port_seat:
        seat=args.port_seat.resolve();sr=json.loads((seat/'review.json').read_text())
        assert sr['passed_component_support'] and sr['source_world_sha256']==sha(scene/'world.xml')
        assert sr['trials'][0]['trace_sha256']==sha(seat/'port_center_trace.npz')
        with np.load(seat/'port_center_trace.npz') as z:destination=z['samples'][-1,1:4].copy()
        offset=destination-data.body('pike_reference').xpos
        port_obstacles=trimesh.collision.CollisionManager()
        selected=['lab_part_2429','lab_part_2346','lab_part_2353','lab_part_2354','lab_part_2364',
                  'lab_part_2435','lab_part_2448','lab_part_2455','lab_part_2459','lab_part_2506']
        for name in selected:
            try:gid=model.geom(name).id
            except KeyError:continue
            mid=int(model.geom_dataid[gid]);va=model.mesh_vertadr[mid];fa=model.mesh_faceadr[mid]
            mesh=trimesh.Trimesh(vertices=model.mesh_vert[va:va+model.mesh_vertnum[mid]],
                faces=model.mesh_face[fa:fa+model.mesh_facenum[mid]],process=False)
            T=np.eye(4);T[:3,:3]=data.geom_xmat[gid].reshape(3,3);T[:3,3]=data.geom_xpos[gid]-offset
            mesh.apply_transform(T);port_obstacles.add_object(name,mesh);port_bounds.append(mesh.bounds)
        port_bounds=np.array(port_bounds)
        port_source=dict(review_sha256=sha(seat/'review.json'),trace_sha256=sha(seat/'port_center_trace.npz'),
            source_parts=selected,translation_to_port_m=offset.tolist(),
            optimization_proxy='Conservative bounding boxes only in the offline optimizer',
            final_geometry_check='Original triangle meshes using FCL; whole-room robot access checked separately')
    seed_grasps=[]
    if args.seed_grasps:
        seed_review=args.seed_grasps.resolve()/'review.json'
        seed_grasps=json.loads(seed_review.read_text())['candidates']
    out.mkdir(parents=True,exist_ok=False)
    shutil.copyfile(__file__,out/Path(__file__).name)
    (out/'hand_self_check.xml').write_text(ET.tostring(xml,encoding='unicode'))
    contract=dict(scope=__doc__,source_world_sha256=sha(scene/'world.xml'),
        source_initial_state_sha256=sha(scene/'initial_state.json'),
        source_hand_sha256=sha(SOURCE/'source.json'),source_fit_helper_sha256=sha(SOURCE/'fit_cover_grasp.py'),
        source_sha256=sha(out/Path(__file__).name),limits=hand.limits,
        holder_radius_m=radius,contact_height_m=contact_z,cup_top_m=cup_top,
        minimum_gap_m=.00002,maximum_gap_m=.0006,minimum_normal_opposition=.7,
        maximum_self_penetration_m=.00002,minimum_cup_clearance_m=.001,
        source_geometry_unchanged=True,source_seed=61107,seeds_per_feature=args.seeds,
        envelope_refine=args.envelope_refine,two_finger=args.two_finger,contact_parts=contact_parts)
    if port_source:contract['placement_fixture']=port_source
    if args.seed_grasps:contract['seed_grasps_sha256']=sha(seed_review)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    rng=np.random.default_rng(61107);rows=[];accepted=[];start=time.monotonic()
    for length in [.030,.038,.046]:
        for side_z in [.004,.007]:
            features=[source_feature(hand.meshes[n],1 if 'thumb' in n else 0,length,z)
                for n,z in zip(contact_parts,[0.,-side_z,side_z])]
            def state(x):
                poses=hand.forward(x[:7]);R=Rotation.from_rotvec(x[10:13]).as_matrix()
                S=np.eye(4);S[:3,:3]=R;S[:3,3]=x[7:10]
                return {n:S@T for n,T in poses.items()}
            def residual(x):
                poses=state(x);values=[];normals=[]
                for name,(point,normal) in zip(contact_parts,features):
                    T=poses[name];p=T[:3,:3]@point+T[:3,3];n=T[:3,:3]@normal
                    radial=p[:2]-center[:2];length_xy=np.linalg.norm(radial)
                    inward=np.r_[-radial/max(length_xy,1e-9),0.];normals.append(inward)
                    values.extend([(length_xy-radius-.0003)/.001,(p[2]-contact_z)/.001])
                    values.extend(2*(n-inward))
                # Reject three contacts on one side; a thumb must oppose both fingers.
                values.extend(5*max(0.,np.dot(normals[0],n)+.2) for n in normals[1:])
                return np.r_[values,.0001*x[:7]]
            def envelope_residual(x):
                poses=state(x);values=list(residual(x))
                for name,points in surface_samples.items():
                    T=poses[name];p=points@T[:3,:3].T+T[:3,3]
                    distances=np.column_stack([np.linalg.norm(p[:,:2]-center[:2],axis=1)-radius,
                        abs(p[:,2]-center[2])-holder_half_height])
                    signed=np.minimum(distances.max(axis=1),0.)+np.linalg.norm(np.maximum(distances,0.),axis=1)
                    gap=float(signed.min())
                    values.append(5*min(0.,gap-.00005)/.001)
                    if name in contact_parts:values.append((gap-.0003)/.001)
                    if port_obstacles is not None:
                        for bounds in port_bounds:
                            delta=abs(p-bounds.mean(axis=0))-(bounds[1]-bounds[0])/2
                            distances=np.minimum(delta.max(axis=1),0.)+np.linalg.norm(np.maximum(delta,0.),axis=1)
                            values.append(5*min(0.,float(distances.min())-.001)/.001)
                return values
            for seed in range(args.seeds):
                old_q=np.array([old[(seed*43)%len(old)]['q'][n] for n in NAMES])
                q=np.clip(old_q+rng.normal(0,.25,7),lower[:7],upper[:7])
                R=Rotation.from_rotvec(rng.normal(0,.2,3)).as_matrix()@initial_R
                poses=hand.forward(q)
                points=np.array([poses[n][:3,:3]@p+poses[n][:3,3] for n,(p,_) in zip(contact_parts,features)])
                translation=np.r_[center[:2],contact_z]-R@points.mean(axis=0)
                x=np.r_[q,translation,Rotation.from_matrix(R).as_rotvec()]
                if seed_grasps and seed<len(seed_grasps):
                    prior=seed_grasps[seed];x=np.r_[[prior['q'][n] for n in NAMES],
                        prior['wrist_work_position_m'],Rotation.from_matrix(prior['wrist_work_rotation']).as_rotvec()]
                fit=least_squares(residual,np.clip(x,lower,upper),bounds=(lower,upper),
                    max_nfev=180,ftol=1e-8,xtol=1e-8,gtol=1e-8)
                if args.envelope_refine:
                    fit=least_squares(envelope_residual,fit.x,bounds=(lower,upper),
                        max_nfev=240,ftol=1e-8,xtol=1e-8,gtol=1e-8)
                poses=state(fit.x)
                for name,T in poses.items():hand.manager.set_transform(name,T)
                _,target_hits=hand.manager.in_collision_other(target,return_names=True)
                _,cup_hits=hand.manager.in_collision_other(cup,return_names=True)
                cup_gap=float(hand.manager.min_distance_other(cup))
                for n,qv in zip(NAMES,fit.x[:7]):hd.joint(n).qpos[0]=qv
                mujoco.mj_forward(hm,hd)
                self_contacts=[dict(parts=[hm.geom(int(g)).name for g in c.geom],depth_m=-float(c.dist))
                    for c in hd.contact if c.dist<-.00002]
                contacts=[]
                for name,(_,normal) in zip(contact_parts,features):
                    result=fcl.DistanceResult()
                    fcl.distance(hand.manager._objs[name]['obj'],target._objs['pike_reference_holder']['obj'],
                        fcl.DistanceRequest(enable_nearest_points=True),result)
                    a,b=map(np.asarray,result.nearest_points);gap=float(result.min_distance)
                    n=np.r_[center[:2]-b[:2],0.];n/=max(np.linalg.norm(n),1e-12)
                    alignment=float(n@((b-a)/max(gap,1e-12)))
                    contacts.append(dict(part=name,gap_m=gap,normal_alignment=alignment,
                        holder_contact_work_m=b.tolist(),hand_local_point_m=(np.linalg.inv(poses[name])@np.r_[a,1.])[:3].tolist()))
                checks=dict(no_reference_intersections=not target_hits,no_cup_intersections=not cup_hits,
                    cup_clearance=cup_gap>.001,official_self_clear=not self_contacts,
                    contact_gaps=all(.00002<c['gap_m']<.0006 for c in contacts),
                    opposing_normals=all(c['normal_alignment']>.7 for c in contacts),
                    nonoptical_side_contacts=all(cup_top+.002<c['holder_contact_work_m'][2]<holder.bounds[1,2]-.002 for c in contacts))
                port_hits=set();port_gap=None
                if port_obstacles is not None:
                    _,port_hits=hand.manager.in_collision_other(port_obstacles,return_names=True)
                    port_gap=float(hand.manager.min_distance_other(port_obstacles))
                    checks['placement_fixture_clear']=not port_hits and port_gap>.0005
                row=dict(q=dict(zip(NAMES,map(float,fit.x[:7]))),wrist_work_position_m=fit.x[7:10].tolist(),
                    wrist_work_rotation=Rotation.from_rotvec(fit.x[10:13]).as_matrix().tolist(),
                    contacts=contacts,checks={k:bool(v) for k,v in checks.items()},
                    cup_gap_m=cup_gap,reference_intersections=[list(p) for p in sorted(target_hits)],
                    cup_intersections=[list(p) for p in sorted(cup_hits)],self_contacts=self_contacts,
                    feature_length_m=length,feature_z_m=side_z,seed=seed,cost=float(fit.cost))
                if port_obstacles is not None:row.update(placement_fixture_gap_m=port_gap,placement_fixture_intersections=[list(p) for p in sorted(port_hits)])
                rows.append(row)
                if all(checks.values()):accepted.append(row)
            print(json.dumps(dict(tested=len(rows),accepted=len(accepted))),flush=True)
            (out/'trials.json').write_text(json.dumps(rows,indent=2)+'\n')
    report=dict(scope=__doc__,contract_sha256=sha(out/'contract.json'),trials_sha256=sha(out/'trials.json'),
        tested=len(rows),accepted_count=len(accepted),candidates=accepted,
        nearest_candidates=sorted(rows,key=lambda r:(sum(not v for v in r['checks'].values()),r['cost']))[:8],
        seconds=time.monotonic()-start,qualified_grasp=False,full_body_checked=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(tested=len(rows),accepted=len(accepted))),flush=True)


if __name__=='__main__':main()
