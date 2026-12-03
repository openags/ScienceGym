"""Wait for sensed closing-load convergence before lifting the original coupon.

The real 1 ms sensor clock continues. Only manipulation targets pause at the
end of closing. This is a motor-load condition, not proof of specimen contact;
native lift, support, coating and collision checks remain independent.
"""
import numpy as np

from load_gated_rim_return import LoadGatedRimReturn


class GraspGatedRimReturn(LoadGatedRimReturn):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.duration=62.;self.lift_time=None;self.grasp_stable_since=None;self.grasp_events=[]

    def motion_time(self,t):
        if t<17.:return t
        if self.lift_time is None:return 17.
        return 17.+max(0.,t-self.lift_time)

    def wrist_target(self,t,position,rotation):
        return super().wrist_target(self.motion_time(t),position,rotation)

    def wants_sample_image(self,t):
        return super().wants_sample_image(self.motion_time(t))

    def observe_sample(self,t,images):
        previous=len(self.observation_events)
        super().observe_sample(self.motion_time(t),images)
        for event in self.observation_events[previous:]:
            event['motion_time_s']=event['time_s'];event['time_s']=float(t)

    def torque(self,packet):
        previous=len(self.release_events);command=super().torque(packet);t=float(packet['time_s'])
        for event in self.release_events[previous:]:
            delay=self.lift_time-17.
            event['motion_time_s']=event['time_s']
            for key in ['time_s','retreat_start_s','stable_since_s']:event[key]+=delay
        if t>=17. and self.lift_time is None:
            # Wait for the actual declared closing command. Comparing every
            # tool against the legacy 3.3 N command made a lower-force grasp
            # wait forever, or qualify at a force its controller never asked for.
            target=self.grip_feedback.closed_force_target
            error=float(np.max(abs(self.grip_feedback.force_proxy-target)))
            if error<=.08:
                if self.grasp_stable_since is None:self.grasp_stable_since=t
                if t-self.grasp_stable_since>=.3-1e-8:
                    self.lift_time=t+.001
                    self.grasp_events.append(dict(time_s=t,lift_start_s=self.lift_time,
                        stable_since_s=self.grasp_stable_since,maximum_load_error_n=error,
                        observed_force_proxy_n=self.grip_feedback.force_proxy.tolist(),
                        target_force_proxy_n=target.tolist(),native_contact_input=False))
            else:self.grasp_stable_since=None
            if t>25.+1e-8 and self.lift_time is None:
                raise RuntimeError('Closing load did not converge before the lift deadline')
        return command

    def schedule(self):
        schedule=super().schedule()
        schedule.update(grasp_load_gate=dict(earliest_s=17.,deadline_s=25.,maximum_load_error_n=.08,stable_seconds=.3),
            target_intervals_use_motion_clock=True,real_sensor_clock_continues=True,end=self.duration)
        return schedule
