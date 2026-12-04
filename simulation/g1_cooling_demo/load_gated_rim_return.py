"""Hold the placed coupon still until sensed finger loads recover before retreat.

The open command needs time to unload the flexible tweezers. Motor/encoder
load convergence controls retreat; native contacts or sample pose are not read.
"""
import numpy as np

from observed_rim_return import ObservedRimReturn
from retained_rim_controller import smooth


class LoadGatedRimReturn(ObservedRimReturn):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.duration=54.;self.release_time=None;self.release_stable_since=None
        self.release_events=[]

    def wrist_target(self,t,position,rotation):
        if t<23. or self.return_plan is None:return super().wrist_target(t,position,rotation)
        position,rotation=self.interpolated(self.return_plan,t)
        if self.release_time is not None:
            elapsed=t-self.release_time
            position+=self.outward*.004*smooth(elapsed/2.)+self.normal*.01*smooth((elapsed-2.)/3.)
        return position,rotation

    def torque(self,packet):
        command=super().torque(packet);t=self.motion_time(float(packet['time_s']))
        if t>=29. and self.release_time is None:
            error=float(np.max(abs(self.grip_feedback.force_proxy-self.grip_feedback.initial_force)))
            if error<=.04 and min(self.grip_feedback.force_proxy)>.1:
                if self.release_stable_since is None:self.release_stable_since=t
                if t-self.release_stable_since>=.5-1e-8:
                    self.release_time=t+.001
                    self.release_events.append(dict(time_s=t,retreat_start_s=self.release_time,
                        stable_since_s=self.release_stable_since,maximum_load_error_n=error,
                        observed_force_proxy_n=self.grip_feedback.force_proxy.tolist(),
                        open_holding_reference_n=self.grip_feedback.initial_force.tolist(),
                        native_contact_input=False))
            else:self.release_stable_since=None
            if t>47.+1e-8 and self.release_time is None:
                raise RuntimeError('Finger load did not converge to the original open-tool hold before retreat deadline')
        return command

    def schedule(self):
        value=super().schedule()
        value.update(open=[27.,47.],withdraw_after_load_gate_s=[0.,2.],raise_clear_after_load_gate_s=[2.,5.],end=self.duration)
        value.pop('withdraw');value.pop('raise_clear')
        return value
