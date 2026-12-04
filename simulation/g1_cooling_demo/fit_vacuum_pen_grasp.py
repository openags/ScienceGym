"""Fit an official Dex3 hand to the source-based vacuum pen draft.

This is offline geometry authoring. Free-wrist placement, hypothetical finger
closure and a rigid pen pose do not establish a physical grasp, button press,
whole-body reach or a complete specimen operation.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import fcl
import mujoco
import numpy as np
from scipy.optimize import least_squares,minimize
from scipy.spatial.transform import Rotation
import trimesh

from build_tool_station import absolve_assets
from device_contact_scope import sha
from fit_reference_grasp import SourceHand,NAMES,PARTS,source_feature,SOURCE


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('asset',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--seeds',type=int,default=8)
    parser.add_argument('--staggered-barrel-grip',action='store_true',
        help='Separate index/middle contacts along the barrel, with the wrist above the tip; a new grasp hypothesis')
    parser.add_argument('--middle-on-button',action='store_true',
        help='Fit the middle finger to the actual button cap while thumb/index retain barrel contacts')
    parser.add_argument('--index-height',type=float,help='Authored index contact height on the unchanged barrel, in metres')
    args=parser.parse_args();asset=args.asset.resolve();out=args.output.resolve()
    source=json.loads((asset/'source.json').read_text())
    assert source['model_sha256']==sha(asset/'model.xml') and not source['asset_acceptance']
    hand=SourceHand();xml=ET.parse(SOURCE/'hand_inspection.xml').getroot()
    absolve_assets(xml,SOURCE/'hand_inspection.xml')
    wrist=xml.find('worldbody/body');ET.SubElement(wrist,'freejoint',name='diagnostic_free_wrist')
    pen=ET.parse(asset/'model.xml').getroot();absolve_assets(pen,asset/'model.xml')
    for node in pen.find('asset'):xml.find('asset').append(deepcopy(node))
    body=deepcopy(pen.find('worldbody/body'));body.remove(body.find('freejoint'))
    xml.find('worldbody').append(body)
    hm=mujoco.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'));hd=mujoco.MjData(hm)
    scene=trimesh.load(asset/'tool.glb',force='scene');target=trimesh.collision.CollisionManager()
    for name in scene.graph.nodes_geometry:
        transform,key=scene.graph[name];mesh=scene.geometry[key].copy();mesh.apply_transform(transform)
        target.add_object(name,mesh)
    radius=.0073;contact_z=.090;center=np.array([0.,0.,contact_z])
    contact_heights=np.array([contact_z]*3)
    if args.staggered_barrel_grip:contact_heights+=np.array([0.,.025,-.025])
    if args.middle_on_button:contact_heights[2]=.061
    if args.index_height is not None:
        if not .07<=args.index_height<=.13:parser.error('Index contact target must remain on the accessible barrel')
        contact_heights[1]=args.index_height
    lower=np.r_[[hand.limits[n]['intersection'][0]+.005 for n in NAMES],[-.25,-.25,-.05],[-np.pi]*3]
    upper=np.r_[[hand.limits[n]['intersection'][1]-.005 for n in NAMES],[.25,.25,.4],[np.pi]*3]
    if args.staggered_barrel_grip:lower[9]=.140
    seeds=json.loads((Path(__file__).parent/'analysis/dex3_cover_grasp_02/grasps.json').read_text())['rows']
    seeds=[r for r in seeds if r['local_bar_pass']]
    samples={n:mesh.convex_hull.vertices for n,mesh in hand.meshes.items()}
    rng=np.random.default_rng(71107);rows=[];accepted=[];started=time.monotonic()
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'hand_with_pen.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    for length in [.038,.046]:
        features=[source_feature(hand.meshes[n],1 if 'thumb' in n else 0,length,z)
                  for n,z in zip(PARTS,[0.,-.007,.007])]
        def poses(x):
            frame=np.eye(4);frame[:3,:3]=Rotation.from_rotvec(x[10:13]).as_matrix();frame[:3,3]=x[7:10]
            return {n:frame@matrix for n,matrix in hand.forward(x[:7]).items()}
        def residual(x,clearance=False):
            transformed=poses(x);values=[];normals=[]
            for finger,(name,(point,normal),height) in enumerate(zip(PARTS,features,contact_heights)):
                T=transformed[name];p=T[:3,:3]@point+T[:3,3];n=T[:3,:3]@normal
                radial=p[:2];distance=np.linalg.norm(radial);inward=np.r_[-radial/max(distance,1e-12),0.]
                if args.middle_on_button and finger==2:
                    inward=np.array([-1.,0.,0.]);values.extend((p-[.01625,0.,.061])/.001)
                else:values.extend([(distance-radius-.00025)/.001,(p[2]-height)/.002])
                normals.append(inward)
                values.extend(2*(n-inward))
            opposing=normals[1:2] if args.middle_on_button else normals[1:]
            values.extend(5*max(0.,float(normals[0]@n)+.6) for n in opposing)
            if clearance:
                for name,points in samples.items():
                    T=transformed[name];p=points@T[:3,:3].T+T[:3,3]
                    delta=np.column_stack([np.linalg.norm(p[:,:2],axis=1)-radius,abs(p[:,2]-.0805)-.0675])
                    distance=np.minimum(delta.max(axis=1),0.)+np.linalg.norm(np.maximum(delta,0.),axis=1)
                    gap=float(distance.min());values.append(5*min(0.,gap-.00005)/.001)
                    if name in PARTS and not (args.middle_on_button and name==PARTS[2]):values.append((gap-.00025)/.001)
                    if args.middle_on_button and name==PARTS[2]:
                        # The complete distal surface must stay outside the
                        # cap's outward support plane, not only its feature.
                        values.append(8*min(0.,float(p[:,0].min())-.01605)/.001)
                        values.append((float(p[:,0].min())-.01625)/.001)
                    if args.staggered_barrel_grip and not (args.middle_on_button and name==PARTS[2]):
                        # Conservative button box only guides the optimizer;
                        # the unmodified full pen mesh decides acceptance.
                        delta=abs(p-[.012,0.,.061])-[.004,.006,.008]
                        distance=np.minimum(delta.max(axis=1),0.)+np.linalg.norm(np.maximum(delta,0.),axis=1)
                        values.append(5*min(0.,float(distance.min())-.0005)/.001)
            return np.r_[values,.0001*x[:7]]
        for seed in range(args.seeds):
            q=np.clip(np.array([seeds[(seed*43)%len(seeds)]['q'][n] for n in NAMES])+rng.normal(0,.15,7),lower[:7],upper[:7])
            rotation=Rotation.from_rotvec(rng.normal(0,.2,3)).as_matrix()@np.array([[0.,-1.,0.],[0.,0.,1.],[-1.,0.,0.]])
            if args.staggered_barrel_grip:
                rotation=Rotation.from_euler('z',2*np.pi*seed/args.seeds).as_matrix()@rotation
            local=hand.forward(q);points=np.array([local[n][:3,:3]@p+local[n][:3,3] for n,(p,_) in zip(PARTS,features)])
            x=np.r_[q,center-rotation@points.mean(axis=0),Rotation.from_matrix(rotation).as_rotvec()]
            fit=least_squares(residual,np.clip(x,lower,upper),bounds=(lower,upper),max_nfev=180,ftol=1e-8,xtol=1e-8,gtol=1e-8)
            fit=least_squares(lambda x:residual(x,True),fit.x,bounds=(lower,upper),max_nfev=220,ftol=1e-8,xtol=1e-8,gtol=1e-8)
            T=poses(fit.x)
            for n,transform in T.items():hand.manager.set_transform(n,transform)
            _,hits=hand.manager.in_collision_other(target,return_names=True)
            for n,v in zip(NAMES,fit.x[:7]):hd.joint(n).qpos[0]=v
            hd.joint('diagnostic_free_wrist').qpos[:]=np.r_[fit.x[7:10],Rotation.from_rotvec(fit.x[10:13]).as_quat(scalar_first=True)]
            mujoco.mj_forward(hm,hd)
            native=[dict(parts=[hm.geom(int(g)).name for g in c.geom],depth_m=-float(c.dist)) for c in hd.contact if c.dist<-.00002]
            contacts=[];radials=[]
            for finger,name in enumerate(PARTS):
                distance=fcl.DistanceResult()
                contact_geom='vacuum_pen_button_cap' if args.middle_on_button and finger==2 else 'vacuum_pen_barrel'
                fcl.distance(hand.manager._objs[name]['obj'],target._objs[contact_geom]['obj'],
                    fcl.DistanceRequest(enable_nearest_points=True),distance)
                a,b=map(np.asarray,distance.nearest_points);gap=float(distance.min_distance)
                radial=b[:2]/max(np.linalg.norm(b[:2]),1e-12)
                if args.middle_on_button and finger==2:radial=np.array([1.,0.])
                radials.append(radial);alignment=float(np.r_[-radial,0.]@((b-a)/max(gap,1e-12)))
                contacts.append(dict(part=name,gap_m=gap,normal_alignment=alignment,pen_contact_m=b.tolist(),
                    contact_geom=contact_geom,
                    hand_local_point_m=(np.linalg.inv(T[name])@np.r_[a,1.])[:3].tolist()))
            checks=dict(full_pen_clear=not hits,native_hand_and_pen_clear=not native,
                contact_gaps=all(.00002<c['gap_m']<.0006 for c in contacts),
                contact_normals=all(c['normal_alignment']>.7 for c in contacts),
                opposing_fingers=all(radials[0]@r<-.6 for r in (radials[1:2] if args.middle_on_button else radials[1:])),
                barrel_contact_region=all(abs(c['pen_contact_m'][2]-height)<(.008 if args.staggered_barrel_grip else .015)
                    for c,height in zip(contacts,contact_heights)))
            row=dict(seed=seed,feature_length_m=length,q=dict(zip(NAMES,map(float,fit.x[:7]))),
                wrist_in_pen_position_m=fit.x[7:10].tolist(),wrist_in_pen_rotation=Rotation.from_rotvec(fit.x[10:13]).as_matrix().tolist(),
                contacts=contacts,checks={k:bool(v) for k,v in checks.items()},pen_intersections=sorted([sorted(p) for p in hits]),
                native_contacts=native,cost=float(fit.cost))
            if args.middle_on_button and all(checks.values()):
                points=np.array([c['pen_contact_m'] for c in contacts]);normals=-points.copy();normals[:,2]=0.
                normals/=np.linalg.norm(normals,axis=1)[:,None]
                normals[2]=-(points[2]-[.015,0.,.061])/np.square([.001,.006,.008]);normals[2]/=np.linalg.norm(normals[2])
                pen_id=hm.body('vacuum_pen').id;mass=float(hm.body_subtreemass[pen_id]);arms=points-hd.subtree_com[pen_id]
                allocations=[]
                for state,button_min,button_max in [('released',.02,.06),('pressed',.32,.38)]:
                    def wrench(values):
                        forces=values.reshape(3,3)
                        return np.r_[forces.sum(0)-[0.,0.,mass*9.81],20*np.cross(arms,forces).sum(0)]
                    def cones(values):
                        forces=values.reshape(3,3);normal=(forces*normals).sum(1)
                        tangent=forces-normal[:,None]*normals
                        return np.r_[normal-[.1,.1,button_min],[3.,3.,button_max]-normal,
                            .8*normal-np.linalg.norm(tangent,axis=1)]
                    guess=normals*np.array([2.,1.,button_max])[:,None]+[0.,0.,mass*9.81/3]
                    allocation=minimize(lambda x:float(x@x),guess.ravel(),method='SLSQP',
                        constraints=[dict(type='eq',fun=wrench),dict(type='ineq',fun=cones)],
                        options=dict(maxiter=250,ftol=1e-11))
                    feasible=bool(np.max(abs(wrench(allocation.x)))<1e-6 and np.min(cones(allocation.x))>=-1e-6)
                    allocations.append(dict(button_state=state,feasible=feasible,
                        force_in_pen_frame_n=allocation.x.reshape(3,3).tolist(),friction_coefficient_used=.8,
                        minimum_cone_margin_n=float(np.min(cones(allocation.x))),wrench_error=float(np.max(abs(wrench(allocation.x))))))
                row['quasistatic_force_hypotheses']=allocations
                checks['released_button_force_balance']=allocations[0]['feasible']
                checks['pressed_button_force_balance']=allocations[1]['feasible']
                row['checks']={k:bool(v) for k,v in checks.items()}
            rows.append(row)
            if all(checks.values()):accepted.append(row)
            print(json.dumps(dict(tested=len(rows),accepted=len(accepted))),flush=True)
    report=dict(scope=__doc__,tested=len(rows),accepted_count=len(accepted),candidates=accepted,
        grasp_strategy='staggered_barrel_wrist_above' if args.staggered_barrel_grip else 'common_height_barrel',
        middle_finger_on_button=args.middle_on_button,
        contact_height_targets_m=contact_heights.tolist(),
        nearest_candidates=sorted(rows,key=lambda r:(sum(not v for v in r['checks'].values()),r['cost']))[:8],
        source_asset_sha256=sha(asset/'source.json'),source_hand_sha256=sha(SOURCE/'source.json'),
        source_sha256=sha(out/Path(__file__).name),world_sha256=sha(out/'hand_with_pen.xml'),
        seconds=time.monotonic()-started,button_execution_qualified=False,physical_grasp_qualified=False,whole_body_reach_qualified=False)
    (out/'trials.json').write_text(json.dumps(rows,indent=2)+'\n');report['trials_sha256']=sha(out/'trials.json')
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(0 if accepted else 1)


if __name__=='__main__':main()
