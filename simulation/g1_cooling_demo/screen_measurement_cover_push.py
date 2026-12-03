"""Screen an underside finger push instead of a rigid full-rotation lid grasp.

Offline geometry only: robot placement and lid angles are authored queries.
No motion, balance, frictional hold, lid opening or robot perception is credited.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from dex3_ftir_hand import Dex3PointingHand, Dex3TwoFingerLiftingHand
from frozen_collision_plugins import load
from ftir_hand import ArmIK

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for n in ['scene', 'robot_model', 'output']:
        p.add_argument(n, type=Path)
    p.add_argument('--near-stance',action='store_true')
    p.add_argument('--bar-axis-sign',type=int,choices=[-1,1],default=1)
    p.add_argument('--surface-clearance-m',type=float,default=.0002)
    p.add_argument('--follow-cover-frame',action='store_true',
                   help='Rotate the underside push frame with the cover, keeping clear of its front lip')
    p.add_argument('--index-flexion-rad',type=float,default=.01)
    p.add_argument('--front-offset-m',type=float,default=0.)
    p.add_argument('--radial-approach-degrees',type=float,default=0.)
    p.add_argument('--two-finger',action='store_true')
    p.add_argument('--approach-side',choices=['underside','top'],default='underside')
    p.add_argument('--waist-pitch-rad',type=float)
    p.add_argument('--base-xy',type=float,nargs=2,
                   help='Screen one authored station shared with another manipulation; no navigation credit')
    a = p.parse_args()
    if not 0. <= a.surface_clearance_m <= .002:
        p.error('Surface clearance must be between zero and 2 mm')
    if not 0. <= a.front_offset_m <= .002:
        p.error('Front offset must stay within the 4 mm-radius handle, maximum 2 mm')
    if not 0. <= a.radial_approach_degrees <= 30.:
        p.error('Radial approach must be between zero and 30 degrees')
    scene, model_path, out = a.scene.resolve(), a.robot_model.resolve(), a.output.resolve()
    binding = json.loads((scene/'binding.json').read_text())
    assert sha(scene/'world.xml') == binding['world_sha256']
    load(binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    m = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    d = mujoco.MjData(m)
    d.qpos[:] = json.loads((scene/'initial_state.json').read_text())['qpos']
    mujoco.mj_forward(m, d)
    robot = mujoco.MjModel.from_xml_path(str(model_path))
    rd = mujoco.MjData(robot)
    for j in range(robot.njnt):
        rd.joint(j).qpos[:] = d.joint(robot.joint(j).name).qpos
    if a.waist_pitch_rad is not None:
        joint=robot.joint('waist_pitch_joint')
        if not joint.range[0]+.005<=a.waist_pitch_rad<=joint.range[1]-.005:
            raise ValueError('Waist proposal exceeds the official joint range')
        rd.joint('waist_pitch_joint').qpos[0]=a.waist_pitch_rad
    posture=dict(right_hand_index_0_joint=a.index_flexion_rad,right_hand_index_1_joint=a.index_flexion_rad)
    if a.two_finger:
        posture.update(right_hand_middle_0_joint=a.index_flexion_rad,right_hand_middle_1_joint=a.index_flexion_rad)
    hand_class=Dex3TwoFingerLiftingHand if a.two_finger else Dex3PointingHand
    hand, ik = hand_class(robot,posture), ArmIK(robot)
    for name, value in hand.pose.items():
        rd.joint(name).qpos[0] = value
    initial, robot_initial = d.qpos.copy(), rd.qpos.copy()
    prior_path = HERE/'runs/ftir_cover_13/policy_source/cover_grasp_prior.json'
    prior = json.loads(prior_path.read_text())
    device = d.body('lab_nicolet')
    R = device.xmat.reshape(3, 3).copy()
    imported_path = HERE/'runs/ftir_approach_11/laboratory_import.json'
    imported = json.loads(imported_path.read_text())
    handle_source = next(part for part in imported['parts']
                         if part['instance']=='nicolet' and part['source_part']=='lid_handle_bar')
    # The old grasp prior rounds the handle depth by 1.25 mm. Use the pinned
    # source part bounds for this offline query, retaining that correction.
    source_bounds = np.array(handle_source['source_bounds_m'])
    local_center = source_bounds.mean(axis=0)
    center = device.xpos + R @ local_center
    joint = m.joint('nicolet_cover_hinge').id
    pivot, axis = d.xanchor[joint].copy(), d.xaxis[joint].copy()
    root = m.body('pelvis').id
    bodies = {root}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in bodies:
            bodies.add(b)
    cover = m.body('nicolet_cover').id
    allowed_fingers = {m.body(n).id for n in getattr(hand,'body_names',[hand.body_name])}
    floor = {part['geom'] for part in imported['parts'] if part['source_part'] in
             {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}}
    rows, paths = [], {}
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out/Path(__file__).name)
    shutil.copyfile(HERE/'dex3_ftir_hand.py',out/'dex3_ftir_hand.py')
    offsets = [(dx,dy) for dy in [.12,.22]
               for dx in ([-.2,-.25,-.3] if a.near_stance else [-.35,-.4,-.45])]
    if a.base_xy is not None:
        if not np.isfinite(a.base_xy).all():raise ValueError('Nonfinite base proposal')
        offsets=[tuple(np.asarray(a.base_xy)-center[:2])]
    for dx, dy in offsets:
        for lean in [0., .4, .7]:
            for roll in [0., np.pi/2, -np.pi/2, np.pi]:
                rd.qpos[:] = robot_initial
                rd.qpos[:2] = center[:2]+[dx,dy]
                rd.qpos[3:7] = [1.,0.,0.,0.]
                seed = np.clip([-.8,-.4,0.,1.4,0.,0.,0.], ik.low, ik.high)
                path, failed = [], None
                for degrees in np.arange(0., 60.001, 2.):
                    angle = -np.deg2rad(degrees)
                    turn = Rotation.from_rotvec(axis*angle)
                    bar = pivot + turn.apply(center-pivot)
                    local_normal=np.array([0.,0.,-1. if a.approach_side=='underside' else 1.])
                    normal = turn.apply(local_normal) if a.follow_cover_frame else local_normal
                    tilt=np.deg2rad(a.radial_approach_degrees)
                    normal=np.cos(tilt)*normal+np.sin(tilt)*np.cross(normal,axis)
                    # Approach just outside the handle. This is a clearance
                    # screen, not evidence of loaded contact or opening force.
                    contact = bar + normal*(prior['handle_radius_m']+a.surface_clearance_m)
                    contact += np.cross(normal,axis)*a.front_offset_m
                    target, rotation, _ = hand.at_surface(contact, normal, a.bar_axis_sign*axis,
                                                         lean_rad=lean, roll_rad=roll)
                    arm, pe, re = ik.solve(rd, target, rotation, seed)
                    if pe > .0005 or re > .01:
                        failed = dict(kind='ik', degrees=float(degrees), position_error_m=pe, rotation_error_rad=re)
                        break
                    rd.qpos[ik.qa] = arm
                    seed = arm
                    d.qpos[:] = initial
                    for j in range(robot.njnt):
                        d.joint(robot.joint(j).name).qpos[:] = rd.joint(j).qpos
                    d.joint('nicolet_cover_hinge').qpos[0] = angle
                    mujoco.mj_fwdPosition(m, d)
                    collisions = []
                    for c in d.contact:
                        bids = [int(m.geom_bodyid[g]) for g in c.geom]
                        if not bodies.intersection(bids):
                            continue
                        names = [m.geom(int(g)).name for g in c.geom]
                        sole_floor = any('ankle_roll_link_collision' in n for n in names) and bool(set(names)&floor)
                        bound = .001 if sole_floor else .00002
                        if c.dist < -bound:
                            collisions.append(dict(parts=names, depth_m=-float(c.dist),
                                intended_index_cover_interface=cover in bids and bool(allowed_fingers.intersection(bids))))
                    if collisions:
                        failed = dict(kind='collision', degrees=float(degrees), contacts=collisions[:10])
                        break
                    path.append(d.qpos.copy())
                row = dict(candidate=len(rows), base_offset_from_handle_m=[dx,dy], lean_rad=lean,
                    roll_rad=roll, checked_states=len(path), passed=failed is None, failure=failed)
                if failed is None:
                    paths[str(len(rows))] = np.array(path)
                rows.append(row)
    np.savez_compressed(out/'authored_paths.npz', **paths)
    report = dict(scope=__doc__, candidates=len(rows), passed_candidates=len(paths), rows=rows,
        source_world_sha256=sha(scene/'world.xml'), source_binding_sha256=sha(scene/'binding.json'),
        robot_model_sha256=sha(model_path), source_handle_prior_sha256=sha(prior_path),
        source_sha256=sha(out/Path(__file__).name), paths_sha256=sha(out/'authored_paths.npz'),
        actual_compiled_hinge_pivot_work_m=pivot.tolist(), closed_handle_work_m=center.tolist(),
        near_stance=a.near_stance,bar_axis_sign=a.bar_axis_sign,
        surface_clearance_m=a.surface_clearance_m,
        follow_cover_frame=a.follow_cover_frame,
        pointing_posture=hand.pose,
        front_offset_m=a.front_offset_m,
        radial_approach_degrees=a.radial_approach_degrees,
        two_finger=a.two_finger,hand_affordance_sha256=sha(out/'dex3_ftir_hand.py'),
        approach_side=a.approach_side,
        waist_pitch_rad=a.waist_pitch_rad,
        source_radius_m=prior['handle_radius_m'],
        source_handle_geometry=handle_source,
        source_import_sha256=sha(imported_path),
        source_handle_center_correction_local_m=(local_center-prior['closed_handle_center_m']).tolist(),
        scope_limits=['No approach path or departure checked', 'No contact forces or holding capacity checked',
            'No full-body balance or robot sensing checked', 'No executed opening or closing'],
        qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(dict(candidates=len(rows), passed_candidates=len(paths))), flush=True)


if __name__ == '__main__':
    main()
