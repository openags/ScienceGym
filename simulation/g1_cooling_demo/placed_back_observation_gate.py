"""Require two fresh, stable back observations after the hand has withdrawn.

This is a visual transition gate. It does not prove physical support, release,
coating protection or a contact-free motion between the two camera frames.
"""
import copy

import numpy as np


class PlacedBackObservationGate:
    def __init__(self,support_center,normal):
        self.support_center=np.asarray(support_center,dtype=float).copy()
        self.normal=np.asarray(normal,dtype=float).copy()
        if (self.support_center.shape!=(3,) or self.normal.shape!=(3,)
                or not np.isfinite(np.r_[self.support_center,self.normal]).all()
                or abs(np.linalg.norm(self.normal)-1.)>1e-6):
            raise ValueError('Finite declared support center and unit normal required')
        self.last_image_time=None;self.previous=None;self.complete=False

    def consume(self,time_s,current_packet_time_s,observation,pose_ready):
        t=float(time_s);packet=float(current_packet_time_s)
        if not np.isfinite([t,packet]).all() or abs(t-packet)>1e-8:
            raise ValueError('Placement image must match the current own-sensor packet')
        if self.last_image_time is not None and t<=self.last_image_time:
            raise ValueError('Placement images must be fresh and ordered')
        self.last_image_time=t
        event=dict(time_s=t,accepted=False,observation=copy.deepcopy(observation),
            native_object_state_input=False,physical_support_not_proven=True)
        if not observation.get('candidate_found') or not pose_ready:
            self.previous=None;return event
        candidate=observation['candidate'];center=np.asarray(candidate['center_m'],dtype=float)
        normal=np.asarray(candidate['normal_toward_camera'],dtype=float)
        if center.shape!=(3,) or normal.shape!=(3,) or not np.isfinite(np.r_[center,normal]).all() or abs(np.linalg.norm(normal)-1.)>1e-6:
            raise ValueError('Invalid observed copper-back pose')
        pe=float(np.linalg.norm(center-self.support_center-.0005*self.normal))
        re=float(np.arccos(np.clip(normal@self.normal,-1.,1.)))
        event.update(position_error_from_declared_support_m=pe,normal_error_rad=re)
        event['accepted']=pe<=.001 and re<=.03
        if not event['accepted']:
            self.previous=None;return event
        if self.previous is not None:
            interval=t-self.previous['time_s']
            shift=float(np.linalg.norm(center-np.asarray(self.previous['observation']['candidate']['center_m'])))
            event.update(observation_interval_s=interval,observed_center_shift_m=shift)
            if .5-1e-8<=interval<=.75 and shift<=.0003:
                self.complete=True;event['first_observation_s']=self.previous['time_s']
        self.previous=copy.deepcopy(event)
        return event
