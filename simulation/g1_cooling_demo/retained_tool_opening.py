"""Relax the transport squeeze before visually locating an open tweezer.

Hold the current wrist pose and return to the source free-tool holding load.
Only public robot state and motor effort drive this operation. Opening is
confirmed separately by RGB-D; load settling alone is not a jaw-gap sensor.
"""
import numpy as np

from held_arm_approach import HeldArmApproach
from retained_grip_feedback import RetainedGripFeedback
from settled_grasp_gate import SettledLoadGate
from wrench_balanced_grip import WrenchBalancedGrip


class RetainedToolOpening(HeldArmApproach):
    def __init__(self,model,own,torque,prior,request,cycle_request):
        if request['mode']!='restore_source_free_tool_holding_load':
            raise ValueError('Unknown retained-tool opening policy')
        mean=float(request['mean_squeeze_n'])
        source_mean=float(np.sum(prior['hold_force_proxy_n'])*.5)
        if not np.isfinite(mean) or abs(mean-source_mean)>1e-12:
            raise ValueError('Opening must use the explicit source free-tool holding load')
        if request['tool_shape_sha256']!=prior['tool_shape_sha256']:
            raise ValueError('Opening policy belongs to another tool')
        gap=float(request['minimum_observed_gap_m'])
        if not .002<=gap<=.004:raise ValueError('Opening requires a 2 to 4 mm observed tip gap')
        path=np.repeat(own.qpos[None],61,axis=0)
        super().__init__(model,own.qpos.copy(),own.qvel.copy(),torque,None,None,
            prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
            authored_path=path,motion_seconds=26.,position_integral_gain=2.,
            visual_map_feedback=True,heading_integral_gain=.5)
        self.request=dict(request);self.settled_gate=SettledLoadGate(request['load_settling'])
        self.duration=self.settled_gate.deadline+.002
        self.right=np.array([i for i,j in enumerate(model.actuator_trnid[:,0])
            if model.joint(j).name.startswith('right_hand_')])
        self.right_in_hand=np.array([int(np.flatnonzero(self.hand==i)[0]) for i in self.right])
        configured=dict(prior,retained_grip_profile=cycle_request['retained_grip_profile'])
        feedback=RetainedGripFeedback(model,configured,self.hand_target[self.right_in_hand],torque,
            normal_gain=cycle_request['grip_gain'],closed_thumb_target_n=cycle_request['closed_thumb_target_n'])
        self.grip_feedback=WrenchBalancedGrip.inherit(feedback,prior['known_tool_mass_kg'],
            cycle_request['load_balance'],prior['known_tool_com_in_wrist_m'])
        # This is an explicit opening operation, separate from the sample
        # closing policy's minimum squeeze. Keep its force/moment checks.
        self.grip_feedback.mean_closing_squeeze=mean
        self.grip_feedback.release_start_s=1e9
        self.finished=False;self.accepted_at=None

    def torque(self,packet):
        result=super().torque(packet);now=float(packet['time_s'])
        self.hand_target[self.right_in_hand]=self.grip_feedback.update(self.d,now)
        stiffness,damping=self.gains()
        result[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.hand_residual+\
            stiffness@(self.hand_target-self.d.qpos[self.qa[self.hand]])-damping@self.d.qvel[self.va[self.hand]]
        result=np.clip(result,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])
        self.grip_feedback.previous_torque=result[self.right].copy()
        if now>=17. and self.settled_gate.update(now,self.grip_feedback.force_proxy,
                self.grip_feedback.closed_force_target) and self.accepted_at is None:
            self.accepted_at=now
        self.finished=self.accepted_at is not None
        return result
