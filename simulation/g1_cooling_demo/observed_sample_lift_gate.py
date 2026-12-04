"""Reject an unlifted visual target before planning its return.

This is a controller-side necessary condition based on two observations of
the same visual specimen candidate. It is not contact/support ground truth
and never replaces the independent physical lift and hold checks.
"""
import numpy as np


def review(initial_center,initial_normal,observation,*,minimum_lift_m=.005):
    if minimum_lift_m!=.005:raise ValueError('Keep the original 5 mm minimum lift condition')
    center=np.asarray(initial_center,dtype=float);normal=np.asarray(initial_normal,dtype=float)
    if center.shape!=(3,) or normal.shape!=(3,) or not np.isfinite(np.r_[center,normal]).all():
        raise ValueError('Expected finite observed center and normal')
    if abs(np.linalg.norm(normal)-1.)>1e-6:raise ValueError('Initial observed normal must be normalized')
    if not observation.get('candidate_found') or observation.get('ambiguous'):
        return dict(accepted=False,reason='current_specimen_not_uniquely_observed',native_contact_input=False)
    candidate=observation['candidate'];current=np.asarray(candidate['center_m'],dtype=float)
    if current.shape!=(3,) or not np.isfinite(current).all():raise ValueError('Invalid current visual center')
    offset=current-center;lift=float(offset@normal);lateral=float(np.linalg.norm(offset-lift*normal))
    # The declared pickup lifts 10 mm at the original rim, before transfer.
    # Reject an unrelated visible specimen or a gross localization mismatch.
    accepted=minimum_lift_m+1e-9<lift<.02-1e-9 and lateral<.01-1e-9
    return dict(accepted=accepted,reason='observed_lift' if accepted else 'observed_specimen_did_not_follow_lift',
        observed_lift_m=lift,lateral_displacement_m=lateral,minimum_lift_m=minimum_lift_m,
        maximum_lift_m=.02,maximum_lateral_displacement_m=.01,
        native_contact_input=False,specimen_contact_proven=False,unsupported_hold_proven=False)


class ObservedLiftRequired:
    """Mixin for a future cycle factory; currently running bundles stay frozen."""
    def schedule(self):
        result=super().schedule()
        result['observed_lift_required_before_return']=dict(minimum_lift_m=.005,
            maximum_lift_m=.02,maximum_lateral_displacement_m=.01,native_contact_input=False,
            unsupported_hold_proven=False)
        return result

    def observe_sample(self,time_s,images):
        initial=self.level_plan is None
        previous=len(self.observation_events)
        super().observe_sample(time_s,images)
        if not initial or self.level_plan is None:return
        initial_center=np.asarray(self.destination)-self.return_clearance_m*self.normal
        event=next(e for e in self.observation_events[previous:] if e.get('accepted'))
        result=review(initial_center,self.normal,event['observation'])
        event['visual_lift_gate']=result
        if not result['accepted']:
            event['accepted']=False;event['rejected_return_plan']=event.pop('plan')
            self.level_plan=None
            raise RuntimeError('Visual observation did not confirm that the specimen followed the lift')


def enable(cycle):
    if cycle.level_plan is not None or cycle.grip_feedback.reference is not None:
        raise ValueError('Declare the visual lift gate before the cycle starts')
    cls=type('VisuallyChecked'+type(cycle).__name__,(ObservedLiftRequired,type(cycle)),{})
    result=cls.__new__(cls);result.__dict__=cycle.__dict__.copy()
    return result
