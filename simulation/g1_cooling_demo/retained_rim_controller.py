"""Sensor-only control for a retained tweezer rim pickup and return.

The controller accepts a public robot model, its own estimated state, observed
rim/tip memory and inherited motor effort. Native object state is not an input.
"""
import numpy as np
from scipy.spatial.transform import Rotation

from held_arm_approach import HeldArmApproach


def smooth(t):
    t = np.clip(t, 0., 1.)
    return t*t*t*(10.+t*(-15.+6.*t))


class RimCycle(HeldArmApproach):
    def __init__(self, model, own, torque, prior, memory, commands, grip_feedback=False, rim_inset_m=.0004,lift_start_s=20.,closure_wrist_rise_m=0.,grip_gain=None,closure_wrist_advance_m=0.,plane_alignment=None,closed_thumb_target_n=3.3):
        path = np.repeat(own.qpos[None], 61, axis=0)
        super().__init__(model, own.qpos, own.qvel, torque, None, None,
            prior['known_tool_mass_kg'], prior['known_tool_com_in_wrist_m'],
            authored_path=path, motion_seconds=30., position_integral_gain=2.,
            visual_map_feedback=True, heading_integral_gain=.5)
        wrist = own.site('right_wrist_reference')
        tips = np.array(memory['observed_tip_positions_in_wrist_m'])
        predicted = tips@wrist.xmat.reshape(3, 3).T+wrist.xpos
        self.alignment_pivot=predicted.mean(0)
        self.alignment_vector=np.zeros(3) if plane_alignment is None else np.asarray(plane_alignment['rotation_vector_world_rad'])
        center = np.array(memory['observed_specimen_center_m'])
        # Surface normal from the source observation, not live object truth.
        normal = np.array(memory['observed_specimen_normal'])
        normal /= np.linalg.norm(normal)
        axis = predicted.mean(0)-center
        axis -= normal*(axis@normal); axis /= np.linalg.norm(axis)
        target = center+axis*(memory['source_radius_m']-rim_inset_m)-normal*.00025
        self.insertion = target-predicted.mean(0)
        if np.linalg.norm(self.insertion) > .008:
            raise ValueError('Observed rim is more than 8 mm from the retained hover')
        self.normal = normal; self.outward = axis
        self.recipe = commands
        self.right = np.array([i for i, j in enumerate(model.actuator_trnid[:, 0])
                               if model.joint(j).name.startswith('right_hand_')])
        self.right_in_hand = np.array([int(np.flatnonzero(self.hand==i)[0]) for i in self.right])
        self.holding_target = self.hand_target.copy()
        self.grip_feedback = None
        if grip_feedback:
            from retained_grip_feedback import RetainedGripFeedback
            self.grip_feedback=RetainedGripFeedback(model,prior,self.hand_target[self.right_in_hand],torque,
                normal_gain=grip_gain,closed_thumb_target_n=closed_thumb_target_n)
        self.lift_start_s=lift_start_s
        self.closure_wrist_rise_m=closure_wrist_rise_m
        self.closure_wrist_advance_m=closure_wrist_advance_m
        if self.grip_feedback is not None:self.grip_feedback.release_start_s=lift_start_s+7.5
        self.duration = lift_start_s+16.

    def motion_time(self,t):
        """Default schedule follows the real sensor clock without a pause."""
        return t

    def wrist_target(self, t, position, rotation):
        turn=Rotation.from_rotvec(self.alignment_vector*smooth(t)).as_matrix()
        position=self.alignment_pivot+turn@(position-self.alignment_pivot)
        rotation=turn@rotation
        vertical = self.normal*(self.insertion@self.normal)
        lateral = self.insertion-vertical
        # Lower outside the perimeter before entering the copper rim. A
        # diagonal descent previously pushed the sample before closure.
        insertion = vertical*smooth((t-1.)/4.)+lateral*smooth((t-5.)/2.)
        lift = .01*(smooth((t-self.lift_start_s)/3.)-smooth((t-self.lift_start_s-4.5)/3.))
        retreat = np.zeros(3)
        if t >= self.lift_start_s+10.:
            retreat = -lateral*smooth((t-self.lift_start_s-10.)/2.)-vertical*smooth((t-self.lift_start_s-12.)/3.)
        closure_rise=self.closure_wrist_rise_m*smooth((t-8.)/9.)*(1-smooth((t-self.lift_start_s-10.)/2.))
        closure_advance=-self.outward*self.closure_wrist_advance_m*smooth((t-15.)/2.)*(1-smooth((t-self.lift_start_s-10.)/2.))
        return position+insertion+(lift+closure_rise)*self.normal+closure_advance+retreat, rotation

    def torque(self, packet):
        t = float(packet['time_s'])
        if self.grip_feedback is not None:
            result=super().torque(packet)
            self.hand_target[self.right_in_hand]=self.grip_feedback.update(self.d,self.motion_time(t))
            stiffness,damping=self.gains()
            result[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.hand_residual+\
                stiffness@(self.hand_target-self.d.qpos[self.qa[self.hand]])-damping@self.d.qvel[self.va[self.hand]]
            result=np.clip(result,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])
            self.grip_feedback.previous_torque=result[self.right].copy()
            return result
        # Same authored closing/hold/release command sequence, shifted by six
        # seconds to allow the actual retained tool to approach the copper rim.
        recipe_time = max(0., t-6.)
        delta = np.array([np.interp(recipe_time, self.recipe[:, 0], self.recipe[:, j])
                          for j in range(4, 11)])-self.recipe[0, 4:]
        self.hand_target = self.holding_target.copy()
        self.hand_target[self.right_in_hand] += delta
        ranges = self.m.jnt_range[self.m.actuator_trnid[self.right, 0]]
        right_target = self.hand_target[self.right_in_hand]
        if np.any(right_target < ranges[:, 0]) or np.any(right_target > ranges[:, 1]):
            raise RuntimeError('Relative finger command exceeds official joint bounds')
        return super().torque(packet)

