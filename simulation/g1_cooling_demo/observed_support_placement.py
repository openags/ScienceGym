"""Place a flipped coupon using public pose memory, motor loads and fresh RGB-D.

This controller assumes the retained turn has completed. It levels the held
face, lowers close to the declared glass supports, waits for oriented open
loads, clears the rim and moves the hand aside for two new back observations.
The pose memory is a retained-grasp hypothesis, not an object state sensor.
Only a separate native evaluator can establish contact, coating protection,
actual release and stable support. No benchmark completion is claimed here.
"""
import copy

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from copper_back_precision import detect
from coupon_camera_observation import camera_arguments
from held_arm_approach import HeldArmApproach
from observed_rim_flip_controller import restore_grip
from observed_rim_flip_planning import frame
from oriented_tool_release import OrientedToolRelease
from placed_back_observation_gate import PlacedBackObservationGate
from public_placement_path import plan
from support_unload_gate import SupportUnloadGate


def retained_face(memory,wrist):
    observation=memory['observation']
    if not observation.get('accepted') or not observation['observation'].get('candidate_found'):
        raise ValueError('Placement requires a qualified prior copper-back image')
    if memory.get('native_object_pose_input') is not False:
        raise ValueError('Native object truth is not a placement input')
    point=np.asarray(memory['back_center_in_own_wrist_m'],dtype=float)
    normal=np.asarray(memory['back_normal_in_own_wrist'],dtype=float)
    if point.shape!=(3,) or normal.shape!=(3,) or not np.isfinite(np.r_[point,normal]).all() or abs(np.linalg.norm(normal)-1.)>1e-6:
        raise ValueError('Invalid retained face memory')
    thickness=float(memory['known_copper_thickness_m'])
    if thickness!=.0005:raise ValueError('The original copper thickness must be retained')
    direction=wrist[:3,:3]@normal;back=wrist[:3,3]+wrist[:3,:3]@point
    return back-thickness*direction,direction


class ObservedSupportPlacement(HeldArmApproach):
    def __init__(self,model,own,torque,exported,proposal):
        if (proposal['schema_version']!='sciencegym.observed_support_placement.v1'
                or proposal['release_clearance_m']!=.00001
                or proposal['own_wrist_position_tolerance_m']!=.00001
                or proposal['own_wrist_angle_tolerance_rad']!=.0001):
            raise ValueError('Unsupported placement proposal; passing component evidence must be declared')
        expected_force=dict(stop_at_half_specimen_weight_unloading=True,stationary_baseline_seconds=.5,
            candidate_hold_seconds=.5,minimum_sustained_unloading_seconds=.2,
            maximum_search_below_nominal_plane_m=.0003,step_m=.00005,step_seconds=1.,
            native_support_identity_input=False,force_trigger_requires_native_validation=True)
        expected_retreat=dict(clear_rim_m=.004,raise_m=.02,outward_m=.04,lateral_m=-.06,fresh_stable_images_required=2)
        if (proposal['force_search']!=expected_force or proposal['retire_and_inspect']!=expected_retreat
                or proposal['known_specimen_mass_kg']!=.0022191480495653924):
            raise ValueError('Placement parameters differ from the implemented and screened proposal')
        self.proposal=copy.deepcopy(proposal)
        recipe=exported['completed_flip_recipe'];self.prior=copy.deepcopy(exported['prior'])
        if recipe['support_target_source']!='declared_prepared_workspace':
            raise ValueError('The source glass support prior must be declared')
        super().__init__(model,own.qpos,own.qvel,torque,None,None,
            self.prior['known_tool_mass_kg'],self.prior['known_tool_com_in_wrist_m'],
            authored_path=np.repeat(own.qpos[None],61,axis=0),motion_seconds=30.,
            position_integral_gain=2.,visual_map_feedback=True,heading_integral_gain=.5)
        self.whole_body_path=True;self.duration=120.;self.finished=False
        # Preserve the handoff COM from the completed turn instead of pulling the
        # crouched upper body back toward the foot midpoint (which rotated the
        # head camera off the placed coupon and drove the left shoulder inward).
        self.initial_com_target=self.initial_planned_com.copy()
        self.balance.com_target=self.initial_planned_com.copy()
        self._move_start_com=self.initial_planned_com.copy();self._planned_end_wrist=None;self._last_unsustained_h=None
        self.normal=np.asarray(recipe['support_normal_work'],dtype=float)
        self.hover=np.asarray(recipe['target_copper_paint_side_face_center_m'],dtype=float)
        self.support_center=self.hover-float(recipe['preplacement_clearance_m'])*self.normal
        self.release_clearance_m=float(proposal['release_clearance_m'])
        self.memory=copy.deepcopy(exported['retained_back_memory'])
        observed=self.memory['observation']['observation']['candidate']
        if not observed.get('plane_from_interior_pixels') or observed['plane_error_p95_m']>.000005:
            raise ValueError('Close placement requires a precision back-plane estimate')
        self.worktop_geom=exported['source_public_cycle_inputs']['arguments']['worktop_geom']
        wrist=frame(self.d.site('right_wrist_reference'));face,observed_normal=retained_face(self.memory,wrist)
        if np.linalg.norm(face-self.hover)>.003 or observed_normal@self.normal<np.cos(.03):
            raise ValueError('Retained public face hypothesis exceeds original hover tolerance')
        axis=np.cross(observed_normal,self.normal);angle=np.arctan2(np.linalg.norm(axis),float(observed_normal@self.normal))
        correction=np.eye(3) if np.linalg.norm(axis)<1e-12 else Rotation.from_rotvec(axis/np.linalg.norm(axis)*angle).as_matrix()
        aligned=wrist.copy();aligned[:3,:3]=correction@wrist[:3,:3]
        aligned[:3,3]=self.hover+.0005*self.normal-aligned[:3,:3]@np.asarray(self.memory['back_center_in_own_wrist_m'])
        self.aligned=aligned.copy();self.release_goal=aligned.copy()
        self.release_goal[:3,3]-=(float(recipe['preplacement_clearance_m'])-self.release_clearance_m)*self.normal
        self.nominal_release_goal=self.release_goal.copy()
        source=np.asarray(self.prior['grasp_geometry']['source_tool_from_wrist'])
        self.outward=(aligned@np.linalg.inv(source))[:3,0];self.outward-=self.normal*float(self.outward@self.normal)
        self.outward/=np.linalg.norm(self.outward)
        if self.outward@(aligned[:3,3]-self.hover)<0.:self.outward=-self.outward
        self.sideways=np.cross(self.normal,self.outward)
        self.grip_feedback=OrientedToolRelease.inherit(restore_grip(model,exported))
        self.hand_target=np.asarray(exported['hand_controller']['hand_target']).copy()
        self.hand_residual=np.asarray(exported['hand_controller']['hand_residual']).copy()
        self.right=self.grip_feedback.right
        self.right_in_hand=np.array([int(np.flatnonzero(self.hand==i)[0]) for i in self.right])
        if not np.array_equal(self.hand_target[self.right_in_hand],self.grip_feedback.command):
            raise ValueError('Placement hand target differs from the inherited observer')
        self.handoff_torque=np.asarray(torque).copy();self.events=[];self.observations=[]
        self.stage=None;self.stable_since=None;self.open_stable_since=None;self.last_image_time=None
        self.motion_plan=None;self.motion_target=None;self.motion_started=None;self.motion_seconds=0.
        self.placement_gate=PlacedBackObservationGate(self.support_center,self.normal)
        self.support_load=SupportUnloadGate(proposal['known_specimen_mass_kg'])
        self.search_extension_m=0.;self.support_baseline_started=None
        self._move('align_retained_face',0.,aligned,4.)

    def _move(self,stage,time_s,target,seconds):
        states,wrists,review=plan(self.m,self.d,self.prior,target)
        self.motion_plan=states;self.motion_wrists=wrists;self.motion_target=np.array(target,copy=True)
        probe=mujoco.MjData(self.m);probe.qpos[:]=states[0];mujoco.mj_forward(self.m,probe)
        self._move_start_com=probe.subtree_com[self.m.body('pelvis').id].copy()
        probe.qpos[:]=states[-1];mujoco.mj_forward(self.m,probe)
        self._planned_end_wrist=frame(probe.site('right_wrist_reference'))
        self.motion_started=float(time_s);self.motion_seconds=float(seconds);self.stage=stage;self.stable_since=None
        self.events.append(dict(kind='public_placement_motion',time_s=float(time_s),phase=stage,
            planning=review,target_wrist=np.asarray(target).tolist(),native_object_state_input=False))

    def wrist_target(self,t,position,rotation):
        u=float(np.clip((t-self.motion_started)/self.motion_seconds,0.,1.));u=u**3*(10.+u*(-15.+6.*u))
        index=u*(len(self.motion_plan)-1);i=min(int(index),len(self.motion_plan)-2)
        self.planning.qpos[:]=self.motion_plan[i]+(index-i)*(self.motion_plan[i+1]-self.motion_plan[i])
        mujoco.mj_forward(self.m,self.planning)
        self.balance.com_target=self.initial_com_target+self.planning.subtree_com[self.m.body('pelvis').id]-self._move_start_com
        wrist=self.planning.site('right_wrist_reference')
        return wrist.xpos.copy(),wrist.xmat.reshape(3,3).copy()

    def _settled(self,t):
        wrist=frame(self.d.site('right_wrist_reference'))
        ref=self._planned_end_wrist if self._planned_end_wrist is not None else self.motion_target
        pe=float(np.linalg.norm(wrist[:3,3]-ref[:3,3]))
        re=float(np.linalg.norm(Rotation.from_matrix(ref[:3,:3]@wrist[:3,:3].T).as_rotvec()))
        after=t>=self.motion_started+self.motion_seconds-1e-8
        if not after or pe>self.proposal['own_wrist_position_tolerance_m'] or re>self.proposal['own_wrist_angle_tolerance_rad']:
            self.stable_since=None
        elif self.stable_since is None:self.stable_since=t
        motion_stages={'align_retained_face','lower_above_support','hold_support_touch',
            'clear_rim','raise_clear','move_for_placed_back_view'}
        if self.stage in motion_stages and after and self.stable_since is None and t>self.motion_started+self.motion_seconds+8.:
            raise RuntimeError('Placement own-wrist target did not settle')
        return self.stable_since is not None and t-self.stable_since>=.5-1e-8

    def torque(self,packet):
        t=float(packet['time_s'])
        if t==0.:
            self.last_time=t;return self.handoff_torque.copy()
        result=super().torque(packet)
        self.hand_target[self.right_in_hand]=self.grip_feedback.update(self.d,17.+t)
        stiffness,damping=self.gains()
        result[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.hand_residual+\
            stiffness@(self.hand_target-self.d.qpos[self.qa[self.hand]])-damping@self.d.qvel[self.va[self.hand]]
        result=np.clip(result,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])
        self.grip_feedback.previous_torque=result[self.right].copy();self.finished=False
        settled=self._settled(t)
        if self.stage=='align_retained_face' and settled:
            self.stage='measure_held_load';self.support_baseline_started=t
        elif self.stage in {'measure_held_load','lower_above_support','hold_support_touch'}:
            wrist_rotation=self.d.site('right_wrist_reference').xmat.reshape(3,3)
            load_axis=self.grip_feedback.axes[1]@wrist_rotation.T
            upward=float(np.array([1.,-1.,-1.])@self.grip_feedback.force_proxy)*(load_axis@self.normal)
            phase={'measure_held_load':'baseline','lower_above_support':'descent','hold_support_touch':'holding'}[self.stage]
            decision=self.support_load.update(t,upward,phase,stationary=settled)
            if decision=='baseline_ready':self._move('lower_above_support',t,self.release_goal,3.)
            elif decision=='stop_and_hold':
                target=frame(self.d.site('right_wrist_reference'))
                h_now=float(target[:3,3]@self.normal)
                if (self._last_unsustained_h is not None
                        and self._last_unsustained_h-h_now<.000025
                        and self.support_load.current_unloading_n<.03):
                    self.support_load.candidate_time=None;self.support_load.stable_since=None
                else:
                    # Hold the current own wrist instead of continuing to the
                    # nominal surface. A transient load change cannot open jaws.
                    self._move('hold_support_touch',t,target,.25)
            elif decision=='support_candidate_confirmed' and settled:
                self.release_goal=self.motion_target.copy()
                self.grip_feedback.request_release(17.+t);self.stage='wait_oriented_open';self.open_started=t
                self.events.append(dict(kind='oriented_tool_open_requested',time_s=t,
                    original_nominal_release_clearance_m=self.release_clearance_m,
                    support_load_records=copy.deepcopy(self.support_load.records),
                    observed_unloading_n=self.support_load.current_unloading_n,
                    intended_support_identity_requires_independent_audit=True,sample_release_not_yet_proven=True))
            elif decision=='resume_slow_search' or self.stage=='lower_above_support' and settled:
                if decision=='resume_slow_search':
                    self._last_unsustained_h=float(frame(self.d.site('right_wrist_reference'))[:3,3]@self.normal)
                target=self.motion_target.copy();target[:3,3]-=.00005*self.normal
                self.search_extension_m=max(0.,float((self.nominal_release_goal[:3,3]-target[:3,3])@self.normal))
                if self.search_extension_m>.0003+1e-10:raise RuntimeError('No supported-load candidate within the declared surface search')
                self._move('lower_above_support',t,target,1.)
            elif self.stage=='measure_held_load' and t-self.support_baseline_started>4.:
                raise RuntimeError('Held-load baseline did not stabilize before descent')
        elif self.stage=='wait_oriented_open':
            error=float(np.max(abs(self.grip_feedback.force_proxy-self.grip_feedback.initial_force)))
            if error<=.04 and min(self.grip_feedback.force_proxy)>.1 and settled:
                if self.open_stable_since is None:self.open_stable_since=t
            else:self.open_stable_since=None
            if self.open_stable_since is not None and t-self.open_stable_since>=.5-1e-8:
                target=self.release_goal.copy();target[:3,3]+=.004*self.outward
                self.events.append(dict(kind='oriented_open_load_converged',time_s=t,
                    maximum_load_error_n=error,stable_since_s=self.open_stable_since,
                    actual_jaw_opening_and_release_not_sensed=True))
                self._move('clear_rim',t,target,2.)
            elif t-self.open_started>28.:raise RuntimeError('Oriented open loads did not settle before retreat')
        elif self.stage=='clear_rim' and settled:
            target=self.motion_target.copy();target[:3,3]+=.02*self.normal;self._move('raise_clear',t,target,3.)
        elif self.stage=='raise_clear' and settled:
            target=self.release_goal.copy();target[:3,3]+=.04*self.outward+.02*self.normal-.06*self.sideways
            self._move('move_for_placed_back_view',t,target,5.)
        elif self.stage=='move_for_placed_back_view' and settled:
            self.stage='observe_placed_back';self.inspection_started=t
            self.events.append(dict(kind='placement_inspection_pose_settled',time_s=t))
        elif self.stage=='observe_placed_back' and t-self.inspection_started>8.:
            raise RuntimeError('No two fresh stable placed-back observations after withdrawal')
        elif self.stage=='placed_back_observed':self.finished=True
        if t>self.duration:raise RuntimeError('Placement controller deadline reached')
        return result

    def observe(self,time_s,images):
        t=float(time_s)
        if self.last_time is None or abs(self.last_time-t)>1e-8:
            raise ValueError('Placement image must accompany the current own-sensor packet')
        if self.last_image_time is not None and t<=self.last_image_time:
            raise ValueError('Placement images must be fresh and ordered')
        self.last_image_time=t
        if self.stage!='observe_placed_back':return
        args=camera_arguments(self.m,self.d,images['head_depth'],self.worktop_geom)
        observation=detect(images['head_rgb'],*args)
        event=self.placement_gate.consume(t,self.last_time,observation,self._settled(t))
        if self.placement_gate.complete:
            self.stage='placed_back_observed';self.finished=True
            self.events.append(dict(kind='placed_back_twice_observed',time_s=t,
                first_observation_s=event['first_observation_s'],center_shift_m=event['observed_center_shift_m'],
                physical_support_and_release_require_independent_audit=True))
        self.observations.append(event)
