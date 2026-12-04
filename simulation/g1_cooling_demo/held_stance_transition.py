"""Plan and control a work-stance transition at a live sensor handoff."""
import mujoco
import numpy as np

from held_arm_approach import HeldArmApproach
from held_stance_planning import screen_stance


class HeldStanceTransition(HeldArmApproach):
    def __init__(self,model,own,torque,prior,tool,request):
        initial=own.qpos.copy();velocity=own.qvel.copy()
        planning=mujoco.MjData(model);planning.qpos[:]=initial;planning.qvel[:]=velocity
        mujoco.mj_forward(model,planning)
        path,rows,failure=screen_stance(model,planning,prior,tool,
            raise_m=float(request['raise_m']),waist_pitch=float(request['waist_pitch_rad']),
            base_shift_radius_m=float(request.get('base_shift_radius_m',0.)),
            source_assembly=request['source_assembly'])
        if failure is not None:
            raise RuntimeError('Current sensed state has no clear work-stance path: '+str(failure))
        super().__init__(model,initial,velocity,torque,None,None,
            prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
            authored_path=np.asarray(path),motion_seconds=float(request['motion_seconds']),
            position_integral_gain=2.,visual_map_feedback=True,heading_integral_gain=.5)
        self.initial_sensor_qpos=initial.copy()
        self.initial_sensor_qvel=velocity.copy()
        self.whole_body_path=True
        self.plan_evidence=dict(sampled_states=len(path),request=request,
            maximum_screened_position_error_m=max(r['maximum_position_error_m'] for r in rows),
            maximum_screened_rotation_error_rad=max(r['maximum_rotation_error_rad'] for r in rows),
            target_root_height_m=float(path[-1][2]),
            initial_estimate_preserved=bool(np.array_equal(own.qpos,initial) and np.array_equal(own.qvel,velocity)),
            object_pose_input=False,physical_execution_qualified=False)
