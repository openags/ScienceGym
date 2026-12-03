"""Infer a support-touch candidate from the existing public hand-load observer.

The baseline is taken while the leveled tool is held still. A loss of upward
finger load is a candidate external support reaction, not a native contact
label. Motion must stop at the first candidate and the load must remain
changed while holding before opening is allowed. A separate evaluator must
verify that the reaction actually comes from both intended glass supports.
"""
from collections import deque

import numpy as np


class SupportUnloadGate:
    def __init__(self,sample_mass_kg):
        if not np.isfinite(sample_mass_kg) or not .002<=sample_mass_kg<=.0025:
            raise ValueError('Declare the original copper specimen mass')
        self.threshold_n=.5*float(sample_mass_kg)*9.81
        self.baseline_samples=deque(maxlen=1001);self.baseline=None
        self.last_time=None;self.candidate_time=None;self.stable_since=None
        self.confirmed=False;self.current_unloading_n=0.;self.records=[]

    def update(self,time_s,world_upward_finger_load_n,phase,*,stationary=False):
        t=float(time_s);value=float(world_upward_finger_load_n)
        if not np.isfinite([t,value]).all():raise ValueError('Finite public hand-load observations required')
        if self.last_time is not None and abs(t-self.last_time-.001)>1e-8:
            raise ValueError('Support load gate needs consecutive 1 ms samples')
        self.last_time=t
        if phase=='baseline':
            if self.baseline is not None:raise ValueError('Do not retare during an active support search')
            if not stationary:
                self.baseline_samples.clear();return 'waiting_for_baseline'
            if not .05<=value<=.35:raise RuntimeError('Held-load baseline has an implausible vertical projection')
            self.baseline_samples.append((t,value))
            if len(self.baseline_samples)>=501 and t-self.baseline_samples[0][0]>=.5-1e-8:
                values=np.array(self.baseline_samples)[:,1]
                if float(np.ptp(values))<=.003 and float(np.std(values))<=.001:
                    self.baseline=float(np.mean(values))
                    self.records.append(dict(kind='public_support_load_baseline',time_s=t,
                        upward_finger_load_n=self.baseline,variation_n=float(np.ptp(values)),
                        threshold_n=self.threshold_n,native_contact_input=False))
            return 'baseline_ready' if self.baseline is not None else 'waiting_for_baseline'
        if phase not in {'descent','holding'} or self.baseline is None:
            raise ValueError('Support search requires its stationary baseline')
        self.current_unloading_n=self.baseline-value
        if self.current_unloading_n>.1:raise RuntimeError('Unexpected support load; stop the placement search')
        if phase=='descent':
            if self.candidate_time is not None:raise ValueError('Hold after a load change before further descent')
            if self.current_unloading_n>=self.threshold_n:
                self.candidate_time=t;self.stable_since=None
                self.records.append(dict(kind='public_support_touch_candidate',time_s=t,
                    observed_unloading_n=self.current_unloading_n,actual_support_not_proven=True))
                return 'stop_and_hold'
            return 'continue_descent'
        if self.candidate_time is None:raise ValueError('No support-touch candidate to confirm')
        if self.current_unloading_n>=self.threshold_n:
            if self.stable_since is None:self.stable_since=t
        else:self.stable_since=None
        if t-self.candidate_time>=.5-1e-8:
            if self.stable_since is not None and t-self.stable_since>=.2-1e-8:
                self.confirmed=True;return 'support_candidate_confirmed'
            if t-self.candidate_time>=1.-1e-8:
                self.records.append(dict(kind='public_support_touch_not_sustained',time_s=t,
                    candidate_time_s=self.candidate_time))
                self.candidate_time=None;self.stable_since=None;return 'resume_slow_search'
        return 'hold_for_confirmation'
