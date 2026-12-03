"""Correct a retained turn from a fresh RGB-D observation, then observe again.

One bounded, publicly screened correction is allowed at the raised view.
The original 1 mm / .03 rad observation bounds and native contact bounds
remain unchanged. Corrected wrist targets are recorded for separate replay.
"""
import copy

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from copper_back_precision import detect as precise_back
from coupon_camera_observation import camera_arguments
from observed_pose_dwell import ObservedPoseDwell
from observed_rim_flip_controller import ObservedRimFlip, ObservedRimFlipWithObservation
from observed_rim_flip_planning import frame
from public_placement_path import plan as local_plan
from refinement_crouch_path import retarget


def correction_target(wrist, observed_center, observed_normal, target_center, target_normal):
    wrist=np.asarray(wrist,dtype=float);center=np.asarray(observed_center,dtype=float)
    normal=np.asarray(observed_normal,dtype=float);target=np.asarray(target_center,dtype=float)
    desired=np.asarray(target_normal,dtype=float)
    if (wrist.shape!=(4,4) or any(v.shape!=(3,) for v in [center,normal,target,desired])
            or not np.isfinite(np.r_[wrist.ravel(),center,normal,target,desired]).all()):
        raise ValueError('Finite public wrist and observed plane are required')
    if abs(np.linalg.norm(normal)-1.)>1e-6 or abs(np.linalg.norm(desired)-1.)>1e-6:
        raise ValueError('Observed and declared normals must be unit length')
    axis=np.cross(normal,desired);sine=float(np.linalg.norm(axis))
    angle=float(np.arctan2(sine,normal@desired))
    if np.linalg.norm(center-target)>.003 or angle>.06:
        raise RuntimeError('Observed turn error exceeds the bounded correction workspace')
    turn=np.eye(3) if sine<1e-12 else Rotation.from_rotvec(axis/sine*angle).as_matrix()
    goal=wrist.copy();goal[:3,:3]=turn@wrist[:3,:3]
    goal[:3,3]=target+turn@(wrist[:3,3]-center)
    if np.linalg.norm(goal[:3,3]-wrist[:3,3])>.015:
        raise RuntimeError('Observed turn correction requires excessive wrist displacement')
    return goal


class VisualRefinedRimFlip(ObservedRimFlipWithObservation):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.install_visual_refinement(args[3]['prior'])

    def install_visual_refinement(self,prior):
        if self.back_observation is not None:
            raise ValueError('Refinement must begin before the back observation is accepted')
        self.refinement_prior=copy.deepcopy(prior)
        self.refinement_events=[];self.refinement_started=None;self.refinement_seconds=3.
        self.refinement_path=None;self.refined_path=None;self.refined_wrists=None
        self.refinement_motion_complete=False;self.last_refinement_image=None
        self.effective_target=None;self.effective_targets=[]
        self.original_path=self.path.copy();self.original_wrists=self.planned_wrists.copy()
        self.maximum_view_wait_s=12.
        self.additional_final_crouch_m=.005

    def torque(self,packet):
        t=float(packet['time_s']);elapsed=t-self.last_clock_real
        if elapsed<0. or elapsed>.00100001:
            raise ValueError('The refined turn needs consecutive public sensor packets')
        if self.wait_started is not None and self.back_observation is None:
            if t-self.wait_started>self.maximum_view_wait_s:
                raise RuntimeError('No freshly confirmed back pose after bounded visual refinement')
        else:
            self.clock_time+=elapsed
            if self.back_observation is None and self.clock_time>=self.view_clock:
                self.clock_time=self.view_clock;self.wait_started=t
        self.last_clock_real=t;self.duration=self.nominal_duration+t-self.clock_time
        command=ObservedRimFlip.torque(self,packet)
        if self.wait_started is not None and self.back_observation is None:
            target=self.effective_target if self.effective_target is not None else self.planned_wrists[44]
            wrist=frame(self.d.site('right_wrist_reference'))
            pe=float(np.linalg.norm(target[:3,3]-wrist[:3,3]))
            re=float(np.linalg.norm(Rotation.from_matrix(target[:3,:3]@wrist[:3,:3].T).as_rotvec()))
            if self.refinement_started is not None and t<self.refinement_started+self.refinement_seconds-1e-8:
                self.pose_dwell.stable_since=None
            self.pose_dwell.update(t,pe,re);self.pose_stable_since=self.pose_dwell.stable_since
        return command

    def wrist_target(self,t,position,rotation):
        if self.refinement_started is not None and self.back_observation is None:
            u=float(np.clip((t-self.refinement_started)/self.refinement_seconds,0.,1.))
            self.refinement_motion_complete=u>=1.-1e-10
            u=u**3*(10.+u*(-15.+6.*u));index=u*(len(self.refinement_path)-1)
            i=min(int(index),len(self.refinement_path)-2)
            self.planning.qpos[:]=self.refinement_path[i]+(index-i)*(self.refinement_path[i+1]-self.refinement_path[i])
            mujoco.mj_forward(self.m,self.planning)
            self.balance.com_target=self.initial_com_target+self.planning.subtree_com[self.m.body('pelvis').id]-self.initial_planned_com
            target=frame(self.planning.site('right_wrist_reference'))
            self.clock_records.append([t,self.clock_time,44.])
        else:
            p,R=super().wrist_target(t,position,rotation)
            target=np.eye(4);target[:3,3]=p;target[:3,:3]=R
        self.effective_target=target.copy()
        self.effective_targets.append(np.r_[t,target[:3,3],target[:3,:3].ravel(),self.planning.qpos[2]])
        return target[:3,3].copy(),target[:3,:3].copy()

    def observe_back(self,t,images):
        if self.last_time is None or abs(t-self.last_time)>1e-8:
            raise ValueError('Refinement image must accompany the current public sensor packet')
        if self.last_refinement_image is not None and t<=self.last_refinement_image:
            raise ValueError('Refinement needs a fresh image')
        self.last_refinement_image=float(t)
        if self.wait_started is None or self.back_observation is not None:return
        if self.refinement_started is not None and not self.refinement_motion_complete:
            self.back_events.append(dict(time_s=t,accepted=False,reason='Bounded visual correction is moving'))
            return
        before=len(self.back_events)
        super().observe_back(t,images)
        if self.back_observation is not None:
            if self.refinement_started is not None:
                self.path=self.refined_path.copy();self.planned_wrists=self.refined_wrists.copy()
                self.refinement_events.append(dict(kind='fresh_back_reconfirmed',time_s=t,
                    correction_started_s=self.refinement_started,acceptance_bounds_unchanged=True))
            return
        if self.refinement_started is not None or len(self.back_events)==before or not self.pose_dwell.ready(t):return
        args=list(camera_arguments(self.m,self.d,images['head_depth'],self.worktop_geom))
        args[-1]=np.array(args[-1],copy=True);args[-1][1,2]+=.07
        observation=precise_back(images['head_rgb'],*args)
        if not observation['candidate_found']:return
        candidate=observation['candidate']
        if candidate['plane_error_p95_m']>.000005:return
        wrist=frame(self.d.site('right_wrist_reference'))
        goal=correction_target(wrist,candidate['center_m'],candidate['normal_toward_camera'],
            self.expected_back_center,self.support_normal)
        self.refinement_events.append(dict(kind='visual_refinement_planning_started',time_s=t,
            observation=observation,own_wrist=wrist.tolist(),target_wrist=goal.tolist(),
            additional_final_crouch_m=self.additional_final_crouch_m,native_object_state_input=False))
        motion,_,screen=local_plan(self.m,self.d,self.refinement_prior,goal)
        correction=np.linalg.inv(self.original_wrists[44])@goal
        future=self.original_path.copy();wrists=self.original_wrists.copy();screens=[]
        own=mujoco.MjData(self.m)
        for i in range(44,len(future)):
            lowering_fraction=float(np.clip((i-56.)/24.,0.,1.))
            own.qpos[:]=retarget(self.m,self.original_path[i],lowering_fraction*self.additional_final_crouch_m)
            mujoco.mj_forward(self.m,own)
            target=self.original_wrists[i]@correction
            try:states,_,checked=local_plan(self.m,own,self.refinement_prior,target,steps=2)
            except RuntimeError as error:
                raise RuntimeError('Corrected remaining pose '+str(i)+': '+str(error)) from error
            future[i]=states[-1];wrists[i]=target;screens.append(checked)
        # Screen interpolated corrected states too, including the fixed-sole
        # crouch. The local planner performs the original static-map checks.
        for i in range(44,len(future)-1):
            for u in [.25,.5,.75]:
                own.qpos[:]=future[i]+u*(future[i+1]-future[i]);mujoco.mj_forward(self.m,own)
                local_plan(self.m,own,self.refinement_prior,frame(own.site('right_wrist_reference')),steps=1)
        self.refinement_path=motion;self.refined_path=future;self.refined_wrists=wrists
        self.refinement_started=float(t);self.pose_dwell=ObservedPoseDwell();self.pose_stable_since=None
        self.refinement_events.append(dict(kind='bounded_visual_refinement',time_s=t,
            observation=observation,own_wrist=wrist.tolist(),target_wrist=goal.tolist(),
            wrist_local_correction=correction.tolist(),motion_seconds=self.refinement_seconds,
            public_motion_screen=screen,remaining_pose_screens=screens,
            additional_final_crouch_m=self.additional_final_crouch_m,original_sole_frames_retained=True,
            interpolated_remaining_states_checked=108,native_object_state_input=False,
            original_center_tolerance_m=.001,original_normal_tolerance_rad=.03,
            fresh_confirmation_required=True))
