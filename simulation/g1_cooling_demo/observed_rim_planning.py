"""Plan a no-contact rim approach using observed tips and public own state.

The stationary sample and retained grasp are explicit hypotheses. Only the
controller's planning copy moves; object truth and prior success are not input.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from held_arm_planning import pose, screen_paths


def observed_memory(observed):
    if not observed['specimen_observation']['candidate_found'] or not observed['distal_observation']['both_visible']:
        raise ValueError('Both distal surfaces and the original specimen must be observed')
    wrist=np.asarray(observed['sensed_wrist_frame']);tips=[]
    for side in ['negative','positive']:
        distal=observed['distal_observation']['sides'][side]
        if not distal['candidate_found'] or not distal['terminal_boundary']['correction_applied']:
            raise ValueError('The tool terminal edge is not resolved')
        tips.append(wrist[:3,:3].T@(np.asarray(distal['tip_center_m'])-wrist[:3,3]))
    sample=observed['specimen_observation']
    return dict(observed_tip_positions_in_wrist_m=np.asarray(tips).tolist(),
        observed_specimen_center_m=sample['candidate']['center_m'],
        observed_specimen_normal=sample['candidate']['normal_toward_camera'],
        source_radius_m=float(sample['source_radius_m']))


def plan_hover(model,own,prior,tool,memory,*,hover_m=.003,waist_motion_limit_rad=0.,outside_rim_m=.002):
    if not .003<=hover_m<=.02:raise ValueError('Hover must remain at least 3 mm above the observed rim')
    if not np.isfinite(outside_rim_m) or not .0015<=outside_rim_m<=.004:
        raise ValueError('Pre-insertion hover must stay 1.5 to 4 mm outside the observed rim')
    if any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody)):
        raise ValueError('Rim planning accepts only the public robot/static-map model')
    initial=own.qpos.copy();velocity=own.qvel.copy()
    planning=mujoco.MjData(model);planning.qpos[:]=initial;planning.qvel[:]=velocity;mujoco.mj_forward(model,planning)
    wrist=pose(planning.site('right_wrist_reference'))
    tips=np.asarray(memory['observed_tip_positions_in_wrist_m'])
    predicted=tips@wrist[:3,:3].T+wrist[:3,3]
    center=np.asarray(memory['observed_specimen_center_m']);normal=np.asarray(memory['observed_specimen_normal'])
    midpoint=predicted.mean(0);axis=midpoint-center;axis-=normal*(axis@normal)
    if np.linalg.norm(axis)<1e-6:raise ValueError('Observed rim approach direction is unresolved')
    axis/=np.linalg.norm(axis);radius=float(memory['source_radius_m']);thickness=.0005
    # The following cycle lowers vertically before entering horizontally.
    # Starting inside the perimeter lets the lower jaw press on the specimen.
    target_tip=center+axis*(radius+outside_rim_m)+normal*(hover_m-thickness/2.)
    target_position=wrist[:3,3]+target_tip-midpoint
    target=np.r_[target_position,Rotation.from_matrix(wrist[:3,:3]).as_quat(scalar_first=True)]
    paths,rows=screen_paths(model,planning,prior,tool,target,heights=(0.,),joint_space=True,minimum_tool_gap=.001,
        waist_motion_limit_rad=waist_motion_limit_rad)
    evidence=dict(predicted_current_tips_m=predicted.tolist(),hover_target_tip_m=target_tip.tolist(),
        target_wrist=target.tolist(),hover_above_rim_m=hover_m,inferred_copper_thickness_m=thickness,
        hover_outside_rim_m=float(outside_rim_m),descent_precedes_horizontal_insertion=True,
        minimum_nominal_tool_environment_gap_m=.001,rows=rows,
        initial_estimate_preserved=bool(np.array_equal(own.qpos,initial) and np.array_equal(own.qvel,velocity)),
        object_pose_input=False,physical_execution_qualified=False)
    if waist_motion_limit_rad:evidence['waist_motion_limit_rad']=float(waist_motion_limit_rad)
    return paths,evidence
