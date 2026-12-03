"""Require a continuous own-pose dwell, including between camera frames."""
import math


class ObservedPoseDwell:
    def __init__(self):
        self.stable_since=None;self.last_time=None;self.samples=0

    def update(self,time_s,position_error_m,angle_error_rad):
        values=[time_s,position_error_m,angle_error_rad]
        if not all(math.isfinite(v) for v in values) or min(values[1:])<0.:
            raise ValueError('Finite nonnegative own-pose errors are required')
        if self.last_time is not None and abs(time_s-self.last_time-.001)>1e-8:
            raise ValueError('Pose dwell requires consecutive 1 ms own-state estimates')
        self.last_time=float(time_s);self.samples+=1
        if position_error_m>.003 or angle_error_rad>.03:self.stable_since=None
        elif self.stable_since is None:self.stable_since=float(time_s)

    def ready(self,time_s):
        return (self.last_time is not None and abs(time_s-self.last_time)<1e-8
            and self.stable_since is not None and time_s-self.stable_since>=.5-1e-8)
