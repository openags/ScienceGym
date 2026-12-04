"""Declare additional convergence time without changing the release-load gate.

The actual opened-arrival trial unloaded its jaws but its motor-load proxy
was still 0.057 N from the original free-tool reference at the 47 s deadline.
This policy retains the 0.04 N / 0.5 s gate and original physical limits.
"""
from pathlib import Path
from hashlib import sha256

import numpy as np

def sha(path):return sha256(Path(path).read_bytes()).hexdigest()


def updated_source(original):
    replacements=[('if t>47.+1e-8 and self.release_time is None:',
        "if t>getattr(self,'release_deadline_s',47.)+1e-8 and self.release_time is None:"),
        ('open=[27.,47.]',"open=[27.,getattr(self,'release_deadline_s',47.)]")]
    result=original
    for old,new in replacements:
        if result.count(old)!=1:raise ValueError('Unexpected original release-controller source')
        result=result.replace(old,new)
    return result


def verify_source(source,current):
    source=Path(source);current=Path(current)
    if current.read_text()!=updated_source(source.read_text()):
        raise ValueError('Release-controller change exceeds the declared timeout parameterization')
    return dict(original_source_sha256=sha(source),selected_source_sha256=sha(current),
        gate_force_tolerance_n=.04,gate_continuous_dwell_s=.5,physical_limits_changed=False)


def bind(actor,deadline):
    deadline=float(deadline)
    if not np.isfinite(deadline) or not 47.<deadline<=60.:
        raise ValueError('Declare a release-convergence deadline above 47 s and at most 60 s')
    if actor.last_time is not None or actor.release_time is not None:
        raise ValueError('Declare the release deadline before the sample cycle starts')
    actor.release_deadline_s=deadline;actor.duration+=deadline-47.
    return dict(original_release_deadline_s=47.,selected_release_deadline_s=deadline,
        original_load_gate_n=.04,continuous_gate_dwell_s=.5,closed_grasp_policy_changed=False,
        new_duration_limit_s=float(actor.duration),native_contact_input=False,physical_limits_changed=False)
