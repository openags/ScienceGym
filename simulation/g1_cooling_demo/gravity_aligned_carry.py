"""Plan a heel-down carrying posture from public geometry and own encoders.

Only robot motor targets are returned. The tool remains a free physical object;
the nominal grasp is a collision hypothesis, never a measured object pose.
"""
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from ftir_hand import ArmIK
from held_arm_planning import screen_paths


class GravityAlignedCarry:
    def __init__(self, model, own, prior, tool_mesh, posture_motors, posture_target,
                 *, tilt_degrees=90., motion_seconds=12.):
        if not np.isfinite([tilt_degrees,motion_seconds]).all() or not 0.<tilt_degrees<=90. or not 8.<=motion_seconds<=20.:
            raise ValueError('Expected a tilt up to 90 degrees and an 8–20 second arm transition')
        if any(model.body(i).name in {'tweezer','optical_witness_white'} for i in range(model.nbody)):
            raise ValueError('Carrying alignment requires the public robot/static-map model')
        if not np.isfinite(own.qpos).all() or not np.isfinite(own.qvel).all():
            raise ValueError('Invalid own-robot estimate')
        reference=np.asarray(posture_target,dtype=float)
        motors=np.asarray(posture_motors,dtype=int)
        if reference.shape!=motors.shape or reference.ndim!=1 or not np.isfinite(reference).all():
            raise ValueError('Invalid preceding posture reference')
        if len(np.unique(motors))!=len(motors) or np.any(motors<0) or np.any(motors>=model.nu):
            raise ValueError('Invalid posture motor identifiers')
        ik=ArmIK(model);joints=model.actuator_trnid[motors,0]
        if any(np.count_nonzero(joints==j)!=1 for j in ik.joints):
            raise ValueError('Posture motor identifiers must include each right-arm joint exactly once')
        data=mujoco.MjData(model);data.qpos[:]=own.qpos;data.qvel[:]=own.qvel
        mujoco.mj_forward(model,data)
        wrist=data.site('right_wrist_reference');R=wrist.xmat.reshape(3,3).copy()
        wrist_from_tool=np.linalg.inv(np.asarray(prior['grasp_geometry']['source_tool_from_wrist']))
        axis=(R@wrist_from_tool[:3,:3])[:,0]
        alignment,_=Rotation.align_vectors(np.array([[0.,0.,-1.]]),axis[None])
        turn=alignment.as_rotvec();angle=np.linalg.norm(turn)
        if angle<1e-8:raise ValueError('Nominal tool axis is already gravity aligned')
        turn*=min(1.,np.radians(tilt_degrees)/angle)
        rotation=Rotation.from_rotvec(turn).as_matrix()
        target=np.r_[wrist.xpos.copy(),Rotation.from_matrix(rotation@R).as_quat(scalar_first=True)]
        paths,checks=screen_paths(model,data,prior,tool_mesh,target,heights=(0.,),joint_space=True)
        self.evidence=dict(scope=__doc__,requested_tilt_degrees=float(tilt_degrees),
            motion_seconds=float(motion_seconds),checks=checks,target_wrist_pose=target.tolist(),
            proposed_tool_axis_z=float((rotation@axis)[2]),object_state_input=False,
            plant_reset=False,physical_execution_qualified=False)
        self.path=None
        if not paths:raise ValueError('No clear joint route to a gravity-aligned carrying pose')
        path=next(iter(paths.values()))[:,ik.qa]
        margin=float(np.min(np.minimum(path[-1]-model.jnt_range[ik.joints,0],model.jnt_range[ik.joints,1]-path[-1])))
        slots=np.array([int(np.flatnonzero(joints==j)[0]) for j in ik.joints])
        command_path=reference[slots]+path-path[0]
        bounded=bool(np.all(command_path>=model.jnt_range[ik.joints,0]) and np.all(command_path<=model.jnt_range[ik.joints,1]))
        self.evidence.update(endpoint_source_joint_margin_rad=margin,motor_targets_within_source_limits=bounded,
            original_wrist_in_pelvis_rotation=(data.body('pelvis').xmat.reshape(3,3).T@R).tolist())
        if margin<.08 or not bounded:
            raise ValueError('Carrying alignment violates the existing endpoint margin or motor target limits')
        self.path=path;self.slots=slots;self.reference=reference.copy()
        self.motion_seconds=float(motion_seconds)

    def target(self, elapsed_s):
        if not np.isfinite(elapsed_s) or elapsed_s<0.:raise ValueError('Invalid carrying alignment clock')
        fraction=float(np.clip(elapsed_s/self.motion_seconds,0.,1.))
        fraction=fraction*fraction*(3.-2.*fraction)
        point=fraction*(len(self.path)-1);index=min(int(point),len(self.path)-2)
        goal=self.path[index]+(point-index)*(self.path[index+1]-self.path[index])
        command=self.reference.copy();command[self.slots]+=goal-self.path[0]
        return command
