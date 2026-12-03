"""Apply an explicit motor-load readiness policy to public handoff inputs.

Readiness is a controller decision, not a relaxed physical success criterion.
No native contact labels or measured private object states are accepted here.
"""
from copy import deepcopy
import numpy as np


def apply(inputs, request):
    expected = {'maximum_load_error_n', 'maximum_load_change_n_s', 'stable_seconds', 'deadline_s'}
    if set(request) != expected or not all(np.isfinite(float(v)) for v in request.values()):
        raise ValueError('Readiness request requires exactly four finite policy values')
    error, slope, window, deadline = [float(request[k]) for k in
        ['maximum_load_error_n', 'maximum_load_change_n_s', 'stable_seconds', 'deadline_s']]
    if not (0 < error <= .08 and 0 < slope <= .05 and .3 <= window <= 2. and 25. <= deadline <= 45.):
        raise ValueError('Readiness policy exceeds the original declared controller envelope')
    selected = deepcopy(inputs)
    selected['arguments']['settling_request'] = dict(request)
    return selected
