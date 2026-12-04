"""Preserve an observed free-tool load reference while changing its orientation.

After a half-turn the original open finger forces have the wrong gravity
projection. Transform the original public force/moment reference using own
finger geometry and declared tool mass/COM, retaining the original mean open
squeeze. This proposes motor-load targets; it is not proof of jaw opening,
sample support, or calibrated hardware forces. Placement must be checked by
the enclosing controller and an independent physical evaluator.
"""
import copy

import numpy as np

from wrench_balanced_grip import WrenchBalancedGrip,balanced_wrench_targets


class OrientedToolRelease(WrenchBalancedGrip):
    @classmethod
    def inherit(cls,feedback):
        if feedback.reference is None or feedback.balance_reference is None or feedback.moment_reference is None:
            raise ValueError('Oriented release requires the original settled free-tool reference')
        if isinstance(feedback,cls):raise ValueError('Do not replace an existing oriented-open reference')
        own=cls.__new__(cls)
        own.__dict__={key:(value if key=='m' else copy.deepcopy(value))
            for key,value in feedback.__dict__.items() if key!='history'}
        own.history=[];own.source_open_force=feedback.initial_force.copy()
        own.mean_open_squeeze=.5*float(np.sum(own.source_open_force))
        own.release_start_s=1e6;own.oriented_open_reference=None
        return own

    def open_target(self,data):
        x,gravity,moment=self.wrench_geometry(data)
        net=self.balance_reference['initial_net_normal_proxy_n']-(gravity-self.balance_reference['gravity_projection_n'])
        desired_moment=self.moment_reference['initial_moment_proxy_nm']-(moment-self.moment_reference['gravity_moment_nm'])
        target=balanced_wrench_targets(x,net,desired_moment,self.mean_open_squeeze)
        return target,dict(target_force_proxy_n=target.tolist(),mean_open_squeeze_n=self.mean_open_squeeze,
            net_normal_proxy_n=net,width_axis_moment_proxy_nm=desired_moment,
            current_source_gravity_projection_n=gravity,native_contact_input=False,
            jaws_open_proven=False,specimen_support_proven=False)

    def update(self,data,time_s):
        target,reference=self.open_target(data)
        self.initial_force=target
        self.oriented_open_reference=reference
        return super().update(data,time_s)

    def request_release(self,clock_s):
        if not np.isfinite(clock_s) or clock_s<17.:
            raise ValueError('Release must follow the retained closed-tool phase')
        if self.release_start_s!=1e6:raise ValueError('A release has already been requested')
        self.release_start_s=float(clock_s)
