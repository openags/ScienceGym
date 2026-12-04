"""Experimental motor-load settling before a retained specimen lift.

This is readiness to try lifting, never proof of bilateral specimen contact.
Only encoder/effort-derived loads enter the gate. The source force command,
physical bounds and independent sample outcome checks remain unchanged.
"""
from collections import deque
from pathlib import Path

import numpy as np

from grasp_gated_rim_return import GraspGatedRimReturn
from load_gated_rim_return import LoadGatedRimReturn
from pickup_groot_actor import ToolActor


class SettledLoadGate:
    def __init__(self, request):
        self.error=float(request['maximum_load_error_n'])
        self.slope=float(request['maximum_load_change_n_s'])
        self.window=float(request['stable_seconds'])
        self.deadline=float(request['deadline_s'])
        if not (0.<self.error<=.08 and 0.<self.slope<=.05 and .3<=self.window<=2. and 25.<=self.deadline<=45.):
            raise ValueError('Settling request exceeds its conservative diagnostic bounds')
        self.history=deque();self.stable_since=None;self.accepted=False;self.last=None

    def update(self,t,force,target):
        force=np.asarray(force,dtype=float);target=np.asarray(target,dtype=float)
        if force.shape!=(3,) or target.shape!=(3,) or not np.isfinite(np.r_[force,target]).all():
            raise ValueError('Expected three finite sensed loads and targets')
        if self.history and t<=self.history[-1][0]:raise ValueError('Load gate requires the real monotonic sensor clock')
        self.history.append((float(t),force.copy()))
        while len(self.history)>1 and self.history[1][0]<=t-self.window+1e-9:self.history.popleft()
        error=float(np.max(abs(force-target)))
        span=t-self.history[0][0]
        # Peak-to-peak variation also rejects an oscillation whose endpoint
        # values happen to agree. It is evaluated on the real sensor clock.
        variation=float(np.max(np.ptp(np.asarray([f for _,f in self.history]),axis=0)))
        stable=t>=17. and span>=self.window-1e-8 and error<=self.error and variation<=self.slope*self.window
        if error>self.error:self.stable_since=None
        elif self.stable_since is None:self.stable_since=float(t)
        self.accepted=bool(stable and self.stable_since is not None and t-self.stable_since>=self.window-1e-8)
        self.last=dict(time_s=float(t),maximum_load_error_n=error,window_load_variation_n=variation,
            stable_since_s=self.stable_since,observed_force_proxy_n=force.tolist(),target_force_proxy_n=target.tolist(),
            native_contact_input=False,sample_contact_verified=False)
        if t>self.deadline+1e-8 and not self.accepted:raise RuntimeError('Closing loads did not settle before the diagnostic deadline')
        return self.accepted


class SettledGraspGatedRimReturn(GraspGatedRimReturn):
    def __init__(self,*args,settling_request,**kwargs):
        super().__init__(*args,**kwargs)
        self.settling_request=dict(settling_request);self.settled_gate=SettledLoadGate(settling_request)
        self.duration=62.+self.settled_gate.deadline-25.

    def torque(self,packet):
        previous=len(self.release_events);command=LoadGatedRimReturn.torque(self,packet)
        t=float(packet['time_s'])
        for event in self.release_events[previous:]:
            delay=self.lift_time-17.;event['motion_time_s']=event['time_s']
            for key in ['time_s','retreat_start_s','stable_since_s']:event[key]+=delay
        if t>=17. and self.lift_time is None and self.settled_gate.update(t,
                self.grip_feedback.force_proxy,self.grip_feedback.closed_force_target):
            self.lift_time=t+.001
            self.grasp_events.append(dict(self.settled_gate.last,lift_start_s=self.lift_time,
                gate='motor_load_settling_only',sample_pickup_pending_native_review=True))
        return command

    def schedule(self):
        value=super().schedule()
        value['grasp_load_gate']=dict(self.settling_request,earliest_s=17.,sample_contact_verified=False)
        return value


class SettledCycleToolActor(ToolActor):
    """Experimental factory; preserve production update/handoff behavior."""
    def cycle_update(self,obs,preceding_torque,events):
        if self.sample_cycle is None:
            from observed_rim_alignment import infer_alignment
            request=self.rim_request['retained_cycle'];own=self.sample_approach.d
            shape=Path(self.arm_prior['tool_shape_path'])
            alignment=infer_alignment(self.rim_event['observation'],shape,
                own.site('right_wrist_reference').xmat.reshape(3,3),request['planar_flexure_prior'])
            prior=self.arm_prior
            if request.get('retained_grip_profile') is not None:prior=dict(prior,retained_grip_profile=request['retained_grip_profile'])
            self.sample_cycle=SettledGraspGatedRimReturn(self.m,own,preceding_torque,prior,self.rim_memory,None,
                worktop_geom=self.rim_request['worktop_geom'],return_clearance_m=request['return_clearance_m'],
                grip_feedback=True,rim_inset_m=request['rim_inset_m'],lift_start_s=17.,
                closure_wrist_rise_m=request['closure_wrist_rise_m'],grip_gain=request['grip_gain'],
                closed_thumb_target_n=request.get('closed_thumb_target_n',3.3),
                closure_wrist_advance_m=request.get('closure_wrist_advance_m',0.),plane_alignment=alignment,
                settling_request=request['load_settling'])
            self.sample_cycle_started=float(obs['time_s'])
            self.sample_cycle_events=list(events)+[dict(kind='sensor_based_sample_cycle_handoff',time_s=self.sample_cycle_started,
                request=request,alignment=alignment,schedule_s=self.sample_cycle.schedule(),
                plant_reset=False,object_pose_input=False)]
        return super().cycle_update(obs,preceding_torque,events)
