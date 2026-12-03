"""Balance closing-load targets using own proprioception and the public mass.

Keep mean opposing squeeze unchanged. Preserve the initially sensed normal
imbalance, then compensate only changes in the known tool's gravity projection.
This remains a motor-load observer, not a sensor for specimen contact.
"""
import numpy as np

from retained_grip_feedback import RetainedGripFeedback
from settled_grasp_gate import SettledCycleToolActor


def balanced_targets(nominal, desired_net_normal):
    nominal=np.asarray(nominal,dtype=float)
    if nominal.shape!=(3,) or not np.isfinite(np.r_[nominal,desired_net_normal]).all():
        raise ValueError('Three finite normal loads and a finite net force are required')
    if min(nominal)<=0.:raise ValueError('Positive closing loads are required')
    weights=nominal[1:]/sum(nominal[1:])
    change=float(desired_net_normal-(nominal[0]-sum(nominal[1:])))
    target=nominal+np.r_[.5,-.5*weights]*change
    if min(target)<=.1 or max(target)>=4.:raise ValueError('Balanced target exceeds retained load bounds')
    return target


class GravityBalancedGrip(RetainedGripFeedback):
    @classmethod
    def inherit(cls,feedback,mass,request):
        if feedback.reference is not None:raise ValueError('Balance must be configured before the open-load reference')
        if request['mode']!='preserve_observed_imbalance_and_compensate_gravity':raise ValueError('Unknown load balance mode')
        own=cls.__new__(cls);own.__dict__=feedback.__dict__.copy()
        own.tool_mass=float(mass);own.balance_request=dict(request)
        if not 0.<own.tool_mass<.05:raise ValueError('Unexpected public tool mass')
        own.maximum_reference_residual=float(request['maximum_reference_balance_residual_n'])
        if not 0.<own.maximum_reference_residual<=.05:raise ValueError('Invalid open-load consistency limit')
        own.nominal_closed_force=feedback.closed_force_target.copy();own.balance_reference=None
        own.balance_normal=None
        return own

    def gravity_projection(self,data):
        normal=(self.axes@data.site('right_wrist_reference').xmat.reshape(3,3).T)[1]
        return float(self.tool_mass*np.dot(self.m.opt.gravity,normal)),normal

    def update(self,data,time_s):
        gravity,normal=self.gravity_projection(data)
        if self.balance_reference is not None:
            desired=self.balance_reference['initial_net_normal_proxy_n']-(gravity-self.balance_reference['gravity_projection_n'])
            self.closed_force_target=balanced_targets(self.nominal_closed_force,desired)
        command=super().update(data,time_s)
        if self.reference is not None and self.balance_reference is None:
            net=float(self.initial_force[0]-sum(self.initial_force[1:]))
            if abs(net+gravity)>self.maximum_reference_residual:
                raise RuntimeError('Open-tool force reference is inconsistent with the declared gravity envelope')
            self.balance_reference=dict(motion_time_s=float(time_s),initial_force_proxy_n=self.initial_force.tolist(),
                initial_net_normal_proxy_n=net,gravity_projection_n=gravity,
                residual_proxy_n=net+gravity,normal_world=normal.tolist(),public_tool_mass_kg=self.tool_mass,
                nominal_closed_force_proxy_n=self.nominal_closed_force.tolist(),
                native_contact_input=False,sample_contact_verified=False)
            self.closed_force_target=balanced_targets(self.nominal_closed_force,net)
        return command


class GravityBalancedCycleToolActor(SettledCycleToolActor):
    def cycle_update(self,obs,preceding_torque,events):
        first=self.sample_cycle is None
        response=super().cycle_update(obs,preceding_torque,events)
        if first:
            self.sample_cycle.grip_feedback=GravityBalancedGrip.inherit(self.sample_cycle.grip_feedback,
                self.arm_prior['known_tool_mass_kg'],self.rim_request['retained_cycle']['load_balance'])
            self.balance_event_recorded=False
        feedback=self.sample_cycle.grip_feedback
        if feedback.balance_reference is not None and not self.balance_event_recorded:
            event=dict(kind='sensor_based_grip_balance_reference',time_s=float(obs['time_s']),
                reference=feedback.balance_reference,plant_reset=False,object_pose_input=False)
            self.sample_cycle_events.append(event);response['events'].append(event)
            self.balance_event_recorded=True
        return response
