"""Author a lid contact path with point/normal IK instead of a fixed wrist roll.

The contact point and normal come from the official finger exterior. Wrist roll
about that normal remains free. This is static geometry authoring, not robot
execution, measured contact, balance or a closing-skill qualification.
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
from dex3_ftir_hand import Dex3PointingHand
from frozen_collision_plugins import load
from ftir_hand import ArmIK

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['scene', 'screen', 'robot_model', 'output']:
        parser.add_argument(name, type=Path)
    parser.add_argument('--index-flexion-rad', type=float, default=.3)
    parser.add_argument('--lid-face-distance-m',type=float,
        help='Press the rigid lid face this far in front of its hinge instead of the high handle')
    parser.add_argument('--minimum-angle-deg',type=float,default=0.)
    parser.add_argument('--maximum-angle-deg',type=float,default=62.)
    parser.add_argument('--descending',action='store_true',
        help='Solve in the physical closing direction, starting from the open cover')
    parser.add_argument('--base-offset-m',type=float,nargs=2,metavar=('X','Y'),
        help='Author one stance relative to the closed handle; still requires all-body clearance')
    parser.add_argument('--upper-body',action='store_true',
        help='Allow the three official waist joints while keeping both feet and the base unchanged')
    parser.add_argument('--candidate',type=int)
    parser.add_argument('--collision-aware',action='store_true',
        help='Include native robot collision-distance penalties in the redundant IK search')
    parser.add_argument('--posture-weight',type=float,default=.0001,
        help='Regularize redundant joints toward the preceding pose')
    parser.add_argument('--initial-seed',type=float,nargs=7,
        help='Explicit official right-arm joint seed before point/normal refinement')
    parser.add_argument('--skip-pose-seed',action='store_true',
        help='Avoid fixing wrist roll in the initial seed search')
    parser.add_argument('--world-up-normal',action='store_true',
        help='Press the cylindrical handle vertically down; do not follow the tilted lid-face normal')
    args = parser.parse_args()
    if args.world_up_normal and args.lid_face_distance_m is not None:
        parser.error('A fixed upward support normal is valid for the cylindrical handle only')
    scene, screen, robot_path, out = [getattr(args, n).resolve() for n in
        ['scene', 'screen', 'robot_model', 'output']]
    binding = json.loads((scene/'binding.json').read_text())
    source = json.loads((screen/'review.json').read_text())
    assert source['source_world_sha256'] == binding['world_sha256'] == sha(scene/'world.xml')
    assert source['robot_model_sha256'] == sha(robot_path)
    load(binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    model = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    data = mujoco.MjData(model)
    data.qpos[:] = json.loads((scene/'initial_state.json').read_text())['qpos']
    mujoco.mj_forward(model,data)
    initial = data.qpos.copy()
    robot = mujoco.MjModel.from_xml_path(str(robot_path))
    rd = mujoco.MjData(robot)
    for j in range(robot.njnt):
        rd.joint(j).qpos[:] = data.joint(robot.joint(j).name).qpos
    hand = Dex3PointingHand(robot, dict(right_hand_index_0_joint=args.index_flexion_rad,
                                      right_hand_index_1_joint=args.index_flexion_rad))
    for name, value in hand.pose.items():
        rd.joint(name).qpos[0] = value
    robot_initial = rd.qpos.copy()
    ik = ArmIK(robot)
    solve_qa=ik.qa.copy();solve_low=ik.low.copy();solve_high=ik.high.copy()
    waist_names=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint'] if args.upper_body else []
    if waist_names:
        waist_ids=np.array([robot.joint(n).id for n in waist_names])
        solve_qa=np.r_[solve_qa,robot.jnt_qposadr[waist_ids]]
        solve_low=np.r_[solve_low,robot.jnt_range[waist_ids,0]+.02]
        solve_high=np.r_[solve_high,robot.jnt_range[waist_ids,1]-.02]
    finger = robot.body(hand.body_name).id
    features=[]
    for lean in [0.,.4,.7]:
        for roll in [0.,np.pi/2,-np.pi/2,np.pi]:
            pos,R,local=hand.at_surface(np.zeros(3),[0.,0.,1.],[0.,-1.,0.],lean_rad=lean,roll_rad=roll)
            features.append(dict(point_m=((local-hand.pad_origin)@hand.pad_rotation).tolist(),
                normal=((R@hand.pad_rotation).T@np.array([0.,0.,-1.])).tolist(),
                lean_rad=lean,roll_rad=roll,nominal_wrist_position=pos.tolist(),nominal_wrist_rotation=R.tolist(),
                basis='Support point on the entire official distal-finger mesh; fixed supporting-plane normal'))
    center, pivot = np.array(source['closed_handle_work_m']), np.array(source['actual_compiled_hinge_pivot_work_m'])
    handle_center=center.copy();surface_radius=source['source_radius_m'];surface_geom=source['source_handle_geometry']['geom']
    if args.lid_face_distance_m is not None:
        if not .06<=args.lid_face_distance_m<=.1:
            raise ValueError('Use the rigid rear region of the lid, outside the sliding-window opening')
        gid=model.geom('lab_part_2347').id;mid=int(model.geom_dataid[gid])
        vertices=model.mesh_vert[model.mesh_vertadr[mid]:model.mesh_vertadr[mid]+model.mesh_vertnum[mid]]
        world=vertices@data.geom_xmat[gid].reshape(3,3).T+data.geom_xpos[gid]
        center=np.array([pivot[0]-args.lid_face_distance_m,pivot[1],world[:,2].max()])
        hit=np.array([-1],dtype=np.int32)
        distance=mujoco.mj_ray(model,data,center+[0.,0.,.2],np.array([0.,0.,-1.]),None,1,-1,hit)
        if abs(distance-.2)>1e-6 or not model.geom(int(hit[0])).name.startswith('lab_part_2347'):
            raise ValueError('The proposed press point is not on the rigid source lid face')
        surface_radius=0.;surface_geom='lab_part_2347'
    if not 0.<=args.minimum_angle_deg<args.maximum_angle_deg<=90.:
        raise ValueError('Angles must lie in the source hinge range')
    angles=np.unique(np.r_[np.arange(args.minimum_angle_deg,args.maximum_angle_deg,2.),args.maximum_angle_deg])
    if args.descending:angles=angles[::-1]
    axis = np.array([0., -1., 0.])
    robot_bodies = {model.body('pelvis').id}
    for body in range(model.nbody):
        if int(model.body_parentid[body]) in robot_bodies:
            robot_bodies.add(body)
    robot_geom = np.isin(model.geom_bodyid, list(robot_bodies))
    imported = json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors = {model.geom(p['geom']).id for p in imported['parts'] if p['source_part'] in
              {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}}
    out.mkdir(parents=True, exist_ok=False)
    for path in [Path(__file__)]:
        shutil.copyfile(path, out/path.name)
    rows, paths = [], {};ordinal=0
    robot_geom_ids=np.flatnonzero(robot_geom)
    robot_slots={int(g):i for i,g in enumerate(robot_geom_ids)}
    original_margins=model.geom_margin.copy()
    cover_body=model.body('nicolet_cover').id
    target_finger_body=model.body(hand.body_name).id
    stances=[args.base_offset_m] if args.base_offset_m else [(-.2, .12), (-.25, .12), (-.2, .22), (-.25, .22)]
    for dx, dy in stances:
        for feature in features:
            point, normal = np.array(feature['point_m']), np.array(feature['normal'])
            for seed_index, seed in enumerate([args.initial_seed or [-.8, -.4, 0., 1.4, 0., 0., 0.]]):
                candidate_id=ordinal;ordinal+=1
                if args.candidate is not None and candidate_id!=args.candidate:continue
                rd.qpos[:] = robot_initial
                rd.qpos[:2] = handle_center[:2]+[dx, dy]
                rd.qpos[3:7] = [1., 0., 0., 0.]
                q = np.clip(seed, ik.low, ik.high)
                initial_turn=Rotation.from_rotvec(axis*-np.deg2rad(angles[0]))
                initial_frame=Rotation.identity() if args.world_up_normal else initial_turn
                initial_contact=pivot+initial_turn.apply(center-pivot)+initial_frame.apply([0.,0.,surface_radius+.0002])
                if not args.skip_pose_seed:
                    q,_,_=ik.solve(rd,initial_contact+initial_frame.apply(feature['nominal_wrist_position']),
                        initial_frame.as_matrix()@np.array(feature['nominal_wrist_rotation']),q)
                if waist_names:q=np.r_[q,rd.qpos[solve_qa[len(ik.qa):]]]
                q=np.clip(q,solve_low,solve_high)
                path, failures, max_normal_error, max_position_error = [], None, 0., 0.
                for degrees in angles:
                    angle = -np.deg2rad(degrees)
                    turn = Rotation.from_rotvec(axis*angle)
                    outward = np.array([0.,0.,1.]) if args.world_up_normal else turn.apply([0., 0., 1.])
                    target = pivot+turn.apply(center-pivot)+outward*(surface_radius+.0002)
                    anchor = q.copy()
                    use_collision_penalty=False
                    def install_query():
                        data.qpos[:]=initial
                        for j in range(robot.njnt):
                            data.joint(robot.joint(j).name).qpos[:]=rd.joint(j).qpos
                        data.joint('nicolet_cover_hinge').qpos[0]=angle
                        mujoco.mj_fwdPosition(model,data)
                    def residual(arm):
                        rd.qpos[solve_qa] = arm
                        mujoco.mj_kinematics(robot, rd)
                        frame = rd.body(finger)
                        R = frame.xmat.reshape(3, 3)
                        values=np.r_[(frame.xpos+R@point-target)/.01,
                                     (R@normal+outward)/.1, args.posture_weight*(arm-anchor)]
                        if use_collision_penalty:
                            install_query();penalty=np.zeros(len(robot_geom_ids))
                            for ci in np.flatnonzero(np.any(robot_geom[data.contact.geom],axis=1)):
                                contact=data.contact[int(ci)];geoms=tuple(map(int,contact.geom))
                                bodies=set(map(int,model.geom_bodyid[list(geoms)]))
                                sole=bool(floors.intersection(geoms)) and any('ankle_roll_link_collision' in model.geom(g).name for g in geoms)
                                intended=bodies=={cover_body,target_finger_body}
                                clearance=-.001 if sole else 0.
                                loss=max(0.,clearance-float(contact.dist))/.001
                                for geom in geoms:
                                    if geom in robot_slots:
                                        penalty[robot_slots[geom]]=max(penalty[robot_slots[geom]],loss)
                            values=np.r_[values,penalty]
                        return values
                    try:
                        fit = least_squares(residual, q, bounds=(solve_low, solve_high), max_nfev=200,
                                            ftol=1e-9, xtol=1e-9, gtol=1e-9)
                        if args.collision_aware:
                            use_collision_penalty=True
                            model.geom_margin[robot_geom_ids]=np.maximum(original_margins[robot_geom_ids],.002)
                            fit = least_squares(residual, fit.x, bounds=(solve_low,solve_high),max_nfev=200,
                                ftol=1e-9,xtol=1e-9,gtol=1e-9)
                        error = residual(fit.x)
                    finally:
                        model.geom_margin[:]=original_margins
                    pe, ne = np.linalg.norm(error[:3])*.01, np.linalg.norm(error[3:6])*.1
                    max_position_error, max_normal_error = max(max_position_error, pe), max(max_normal_error, ne)
                    if pe > .0002 or ne > .005:
                        failures = dict(kind='point_normal_ik', degrees=float(degrees),
                                        position_error_m=pe, normal_error=ne,
                                        solver_status=int(fit.status),evaluations=int(fit.nfev),
                                        joint_values=fit.x.tolist(),
                                        source_limit_margin=np.minimum(fit.x-solve_low,solve_high-fit.x).tolist())
                        break
                    q = fit.x.copy()
                    data.qpos[:] = initial
                    for j in range(robot.njnt):
                        data.joint(robot.joint(j).name).qpos[:] = rd.joint(j).qpos
                    data.joint('nicolet_cover_hinge').qpos[0] = angle
                    mujoco.mj_fwdPosition(model, data)
                    collisions = []
                    for ci in np.flatnonzero(np.any(robot_geom[data.contact.geom], axis=1)):
                        contact = data.contact[int(ci)]
                        names = [model.geom(int(g)).name for g in contact.geom]
                        sole = bool(floors.intersection(map(int, contact.geom))) and any('ankle_roll_link_collision' in n for n in names)
                        bound = .001 if sole else .00002
                        if contact.dist < -bound:
                            collisions.append(dict(parts=names, depth_m=-float(contact.dist)))
                    if collisions:
                        failures = dict(kind='collision', degrees=float(degrees), contacts=collisions[:10])
                        break
                    path.append(data.qpos.copy())
                key = str(candidate_id)
                if failures is None:
                    paths[key] = np.array(path)
                rows.append(dict(candidate=int(key), base_offset_from_handle_m=[dx, dy],
                    feature=feature, seed=seed_index, passed=failures is None, checked_states=len(path),
                    maximum_point_error_m=max_position_error, maximum_normal_error=max_normal_error,
                    failure=failures))
            if rows and rows[-1]['candidate']==ordinal-1:
                print(json.dumps(dict(candidate=rows[-1]['candidate'],passed=rows[-1]['passed'],
                    states=rows[-1]['checked_states'],failure=rows[-1]['failure'])),flush=True)
    np.savez_compressed(out/'authored_paths.npz', **paths)
    report = dict(scope=__doc__, rows=rows, candidates=len(rows), passed_candidates=len(paths),
        source_scene_sha256=sha(scene/'world.xml'), source_screen_sha256=sha(screen/'review.json'),
        robot_model_sha256=sha(robot_path), paths_sha256=sha(out/'authored_paths.npz'),
        source_sha256={p.name: sha(p) for p in out.glob('*.py')},
        pointing_posture=hand.pose, finger_body=hand.body_name, approach_side='top',
        minimum_angle_deg=args.minimum_angle_deg,maximum_angle_deg=args.maximum_angle_deg,
        angle_order_deg=angles.tolist(),descending=args.descending,
        closed_surface_point_work_m=center.tolist(),surface_radius_m=surface_radius,
        surface_geom=surface_geom,lid_face_distance_m=args.lid_face_distance_m,
        additional_waist_joints=waist_names,
        posture_weight=args.posture_weight,initial_seed=args.initial_seed,
        skip_pose_seed=args.skip_pose_seed,
        world_up_normal=args.world_up_normal,
        collision_aware_planning=args.collision_aware,
        planning_only_robot_contact_margin_m=.002 if args.collision_aware else None,
        final_acceptance_uses_original_compiled_margins=True,
        surface_clearance_m=.0002, qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(dict(candidates=len(rows), passed=len(paths))), flush=True)


if __name__ == '__main__':
    main()
