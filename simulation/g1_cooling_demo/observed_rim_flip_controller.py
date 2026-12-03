"""Carry a visually observed coupon through a public whole-body flip plan.

Only robot proprioception, RGB-D and declared tool/support geometry enter this
controller. The inherited hand-load observer is preserved. This phase ends
with the jaws closed above the supports; it does not claim placement/release.
"""
import copy

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from held_arm_approach import HeldArmApproach
from observed_rim_flip_planning import plan
from retained_grip_feedback import RetainedGripFeedback
from wrench_balanced_grip import WrenchBalancedGrip


def restore_grip(model, exported):
    source=exported['source_public_cycle_inputs'];initial=np.asarray(source['initial_own_qpos'])
    ids=model.actuator_trnid[:,0]
    right=np.array([i for i,j in enumerate(ids) if model.joint(j).name.startswith('right_hand_')])
    feedback=RetainedGripFeedback(model,source['prior'],initial[model.jnt_qposadr[ids[right]]],
        np.asarray(source['initial_torque']),normal_gain=source['arguments'].get('grip_gain'),
        closed_thumb_target_n=source['arguments'].get('closed_thumb_target_n',3.3))
    feedback=WrenchBalancedGrip.inherit(feedback,source['prior']['known_tool_mass_kg'],
        source['load_balance'],source['prior']['known_tool_com_in_wrist_m'],
        mean_squeeze=exported['source_mean_squeeze_request_n'])
    arrays={'command','reference','initial_force','force_proxy','filtered','previous_velocity',
            'previous_torque','closed_force_target'}
    for key,value in exported['grip_observer'].items():
        setattr(feedback,key,np.asarray(value,dtype=float).copy() if key in arrays else copy.deepcopy(value))
    if feedback.reference is None or feedback.balance_reference is None or feedback.moment_reference is None:
        raise ValueError('A settled, retained wrench observer is required')
    if not np.isfinite(np.r_[feedback.command,feedback.filtered,feedback.force_proxy]).all():
        raise ValueError('Nonfinite inherited grip observation')
    return feedback


class ObservedRimFlip(HeldArmApproach):
    def __init__(self,model,own,torque,exported,recipe,motion_seconds=44.,*,inherited_grip=None):
        if not 30.<=motion_seconds<=60.:
            raise ValueError('The full turn must use a declared 30 to 60 second motion')
        if recipe.get('terminal_stage')!='retained_hover_above_prepared_glass_supports':
            raise ValueError('This controller only supports retained pre-placement hover')
        if not .0005<=float(recipe['preplacement_clearance_m'])<=.002:
            raise ValueError('Declare a small positive clearance before guarded placement')
        result=plan(model,own,exported['prior'],exported['observed_memory'],
                    exported['current_observation'],recipe)
        if not result['passed_robot_path']:
            raise ValueError('Public flip plan failed: '+str(result['failure']))
        stationary=np.repeat(own.qpos[None],61,axis=0)
        super().__init__(model,own.qpos,own.qvel,torque,None,None,
            exported['prior']['known_tool_mass_kg'],exported['prior']['known_tool_com_in_wrist_m'],
            authored_path=stationary,motion_seconds=30.,position_integral_gain=2.,
            visual_map_feedback=True,heading_integral_gain=.5)
        self.path=result.pop('own_path');self.planned_wrists=result.pop('wrist_targets')
        self.plan_review=result;self.whole_body_path=True
        self.motion_seconds=float(motion_seconds);self.duration=self.motion_seconds+4.
        if inherited_grip is None:self.grip_feedback=restore_grip(model,exported)
        else:
            if inherited_grip.m is not model or inherited_grip.reference is None or inherited_grip.moment_reference is None:
                raise ValueError('Live handoff requires the same public model and a settled wrench observer')
            self.grip_feedback=type(inherited_grip).__new__(type(inherited_grip))
            self.grip_feedback.__dict__={key:(value if key=='m' else copy.deepcopy(value))
                for key,value in inherited_grip.__dict__.items() if key!='history'}
            self.grip_feedback.history=[]
        self.grip_feedback.release_start_s=1e6
        self.hand_target=np.asarray(exported['hand_controller']['hand_target']).copy()
        self.hand_residual=np.asarray(exported['hand_controller']['hand_residual']).copy()
        self.right=self.grip_feedback.right
        self.right_in_hand=np.array([int(np.flatnonzero(self.hand==i)[0]) for i in self.right])
        if not np.array_equal(self.hand_target[self.right_in_hand],self.grip_feedback.command):
            raise ValueError('Inherited hand target differs from the load-observer command')
        self.handoff_torque=np.asarray(torque).copy()

    def torque(self,packet):
        t=float(packet['time_s'])
        if t==0.:
            # Preserve the exact inherited motor command for the first control
            # interval. The observer's next velocity difference then spans 1 ms.
            self.last_time=t
            return self.handoff_torque.copy()
        result=super().torque(packet)
        self.hand_target[self.right_in_hand]=self.grip_feedback.update(self.d,17.+t)
        stiffness,damping=self.gains()
        result[self.hand]=(self.d.qfrc_bias-self.d.qfrc_passive)[self.va[self.hand]]+self.hand_residual+\
            stiffness@(self.hand_target-self.d.qpos[self.qa[self.hand]])-damping@self.d.qvel[self.va[self.hand]]
        result=np.clip(result,self.m.actuator_ctrlrange[:,0],self.m.actuator_ctrlrange[:,1])
        self.grip_feedback.previous_torque=result[self.right].copy()
        return result


class ObservedRimFlipWithObservation(ObservedRimFlip):
    """Pause at the side-facing turn until a fresh copper-back image agrees."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if (self.plan_review['post_flip_view_yaw_degrees']!=-30.
                or not self.plan_review['restore_view_yaw_before_lowering']):
            raise ValueError('This observation gate requires the screened -30 degree raised view')
        exported=args[3];recipe=args[4]
        self.worktop_geom=exported['source_public_cycle_inputs']['arguments']['worktop_geom']
        self.clock_time=0.;self.last_clock_real=0.;self.turn_seconds=self.motion_seconds*26./44.
        self.transfer_seconds=self.motion_seconds-self.turn_seconds;self.view_clock=2.+self.turn_seconds
        self.nominal_duration=self.duration;self.wait_started=None;self.back_observation=None
        self.back_events=[];self.clock_records=[];self.pose_stable_since=None
        from observed_pose_dwell import ObservedPoseDwell
        self.pose_dwell=ObservedPoseDwell()
        self.expected_back_center=(np.asarray(self.plan_review['observed_face_center_m'])+
            np.r_[recipe['pivot_offset_work_m'],recipe['raise_above_observed_face_m']]+
            .0005*np.asarray(recipe['support_normal_work']))
        self.support_normal=np.asarray(recipe['support_normal_work'])

    def torque(self,packet):
        t=float(packet['time_s']);elapsed=t-self.last_clock_real
        if elapsed<0. or elapsed>.00100001:raise ValueError('The observed flip needs consecutive sensor packets')
        if self.wait_started is not None and self.back_observation is None:
            if t-self.wait_started>8.:raise RuntimeError('No fresh qualified copper-back observation at the raised turn')
        else:
            self.clock_time+=elapsed
            if self.back_observation is None and self.clock_time>=self.view_clock:
                self.clock_time=self.view_clock;self.wait_started=t
        self.last_clock_real=t;self.duration=self.nominal_duration+t-self.clock_time
        command=super().torque(packet)
        if self.wait_started is not None and self.back_observation is None:
            wrist=self.d.site('right_wrist_reference');target=self.planned_wrists[44]
            position_error=float(np.linalg.norm(target[:3,3]-wrist.xpos))
            angle_error=float(np.linalg.norm(Rotation.from_matrix(target[:3,:3]@wrist.xmat.reshape(3,3).T).as_rotvec()))
            self.pose_dwell.update(t,position_error,angle_error)
            self.pose_stable_since=self.pose_dwell.stable_since
        return command

    def wrist_target(self,t,position,rotation):
        def smooth(u):
            u=float(np.clip(u,0.,1.));return u**3*(10.+u*(-15.+6.*u))
        if self.clock_time<=self.view_clock:
            index=44.*smooth((self.clock_time-2.)/self.turn_seconds)
        else:index=44.+36.*smooth((self.clock_time-self.view_clock)/self.transfer_seconds)
        i=min(int(index),len(self.path)-2)
        self.planning.qpos[:]=self.path[i]+(index-i)*(self.path[i+1]-self.path[i])
        mujoco.mj_forward(self.m,self.planning)
        self.balance.com_target=self.initial_com_target+self.planning.subtree_com[self.m.body('pelvis').id]-self.initial_planned_com
        target=self.planning.site('right_wrist_reference');self.clock_records.append([t,self.clock_time,index])
        return target.xpos.copy(),target.xmat.reshape(3,3).copy()

    def observe_back(self,t,images):
        if self.wait_started is None or self.back_observation is not None:return
        from copper_back_observation import detect
        from coupon_camera_observation import camera_arguments
        if not self.pose_dwell.ready(t):
            self.back_events.append(dict(time_s=t,accepted=False,reason='Raised wrist pose still settling'))
            return
        args=list(camera_arguments(self.m,self.d,images['head_depth'],self.worktop_geom))
        args[-1]=np.array(args[-1],copy=True);args[-1][1,2]+=.07
        observation=detect(images['head_rgb'],*args)
        event=dict(time_s=t,accepted=False,observation=observation,pose_stable_since_s=self.pose_stable_since,
            pose_checked_control_packets=self.pose_dwell.samples,
            known_copper_thickness_m=.0005,native_object_state_input=False)
        if observation['candidate_found']:
            candidate=observation['candidate']
            position_error=float(np.linalg.norm(np.asarray(candidate['center_m'])-self.expected_back_center))
            angle_error=float(np.arccos(np.clip(np.asarray(candidate['normal_toward_camera'])@self.support_normal,-1.,1.)))
            event.update(center_error_from_public_plan_m=position_error,normal_error_from_public_plan_rad=angle_error)
            event['accepted']=position_error<=.001 and angle_error<=.03 and t-self.pose_stable_since>=.5-1e-8
        self.back_events.append(event)
        if event['accepted']:self.back_observation=event
