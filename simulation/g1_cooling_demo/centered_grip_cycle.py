"""Admit a bounded wrist correction from the retained hand's load imbalance.

A unilateral support reaction can pin one tweezer jaw while the other remains
clear. This experimental controller allows the wrist to move away from that
reaction during closure. Motor loads remain proxies, not specimen-contact
sensors; native bilateral contact, lift and return require separate evaluation.
"""
import numpy as np

from settled_grasp_gate import SettledGraspGatedRimReturn


class ClosureCentering:
    def __init__(self,request):
        self.request=dict(request)
        self.gain=float(request['gain_m_per_n_s'])
        self.speed=float(request['maximum_speed_m_s'])
        self.limit=float(request['maximum_shift_m'])
        self.deadband=float(request['load_deadband_n'])
        if not (0.<self.gain<=.002 and 0.<self.speed<=.00005 and 0.<self.limit<=.0005 and .005<=self.deadband<=.03):
            raise ValueError('Closure centering exceeds its declared small-motion envelope')
        self.shift=0.;self.history=[]

    def update(self,force,target,tool_normal,sample_normal):
        force=np.asarray(force);target=np.asarray(target)
        normal=np.asarray(tool_normal);sample=np.asarray(sample_normal)
        if force.shape!=(3,) or target.shape!=(3,) or normal.shape!=(3,) or sample.shape!=(3,) or not np.isfinite(np.r_[force,target,normal,sample]).all():
            raise ValueError('Centering requires finite own-hand loads and observed/source axes')
        if abs(np.linalg.norm(normal)-1.)>1e-6 or abs(np.linalg.norm(sample)-1.)>1e-6:
            raise ValueError('Centering axes must be normalized')
        projection=float(normal@sample)
        if abs(projection)<.9:raise RuntimeError('Clamp and specimen normals are not aligned for centering')
        imbalance=float((force-target)@np.array([1.,-1.,-1.]))
        active=np.sign(imbalance)*max(0.,abs(imbalance)-self.deadband)
        speed=float(np.clip(-projection*self.gain*active,-self.speed,self.speed))
        self.shift=float(np.clip(self.shift+.001*speed,-self.limit,self.limit))
        self.history.append([imbalance,speed,self.shift])
        return self.shift


class CenteredGripCycle(SettledGraspGatedRimReturn):
    @classmethod
    def inherit(cls,cycle,request):
        if cycle.grip_feedback.reference is not None:raise ValueError('Centering must start before the open-tool reference')
        own=cls.__new__(cls);own.__dict__=cycle.__dict__.copy()
        own.centering=ClosureCentering(request)
        return own

    def wrist_target(self,t,position,rotation):
        position,rotation=super().wrist_target(t,position,rotation)
        # The later RGB-D level/return plans already start at the corrected
        # pose. Adding this translation again would count the correction twice.
        if self.level_plan is None:position=position+self.normal*self.centering.shift
        return position,rotation

    def torque(self,packet):
        command=super().torque(packet)
        feedback=self.grip_feedback
        if feedback.reference is not None and self.lift_time is None:
            _,axis=feedback.gravity_projection(self.d)
            self.centering.update(feedback.force_proxy,feedback.closed_force_target,axis,self.normal)
        return command

    def schedule(self):
        value=super().schedule()
        value['closure_centering']=dict(self.centering.request,native_contact_input=False,
            sample_contact_verified=False,applies_before_lift_only=True)
        return value


from gravity_balanced_grip import GravityBalancedCycleToolActor


class CenteredCycleToolActor(GravityBalancedCycleToolActor):
    def cycle_update(self,obs,preceding_torque,events):
        first=self.sample_cycle is None
        response=super().cycle_update(obs,preceding_torque,events)
        if first:
            self.sample_cycle=CenteredGripCycle.inherit(self.sample_cycle,
                self.rim_request['retained_cycle']['closure_centering'])
            for event in self.sample_cycle_events:
                if event.get('kind')=='sensor_based_sample_cycle_handoff':
                    event['schedule_s']=self.sample_cycle.schedule()
        return response
