"""Validate a numerical refinement triggered by a public lift decision."""
import json
from pathlib import Path

import numpy as np

from device_contact_scope import sha


def read(run,contract,review):
    request=contract.get('lift_period_refinement')
    if request is None:return None
    path=Path(run)/'physics_period_transitions.json'
    if sha(path)!=review['period_transitions_sha256']:raise ValueError('Changed native period record')
    transitions=json.loads(path.read_text())
    events=json.loads((Path(run)/'events.json').read_text())['grasp']
    if len(transitions)>1:raise ValueError('Only one declared lift refinement is allowed')
    if not transitions:
        if any(float(e['lift_start_s'])<=review['simulated_seconds']-1e-8 for e in events):
            raise ValueError('Lift began without its declared native refinement')
        return None
    t=transitions[0]
    if len(events)!=1:raise ValueError('Native refinement requires one public lift decision')
    values=np.asarray([t['time_s'],t['previous_s'],t['selected_s']],dtype=float)
    if not np.isfinite(values).all():raise ValueError('Nonfinite native period record')
    if (abs(t['time_s']-events[0]['lift_start_s'])>1e-8 or t['previous_s']!=contract['physics_timestep_s']
            or t['selected_s']!=request['selected_s'] or not 0.<t['selected_s']<t['previous_s']
            or t['native_step']!=round(t['time_s']/t['previous_s'])
            or abs(t['time_s']/.001-round(t['time_s']/.001))>1e-5
            or t['physical_state_reset'] is not False or t['trigger']!='public_controller_lift_decision'):
        raise ValueError('Native refinement differs from the declared public lift handoff')
    return t


def command_step(now,initial_period,transition):
    if transition is not None and now>=transition['time_s']-1e-8:
        return transition['native_step']+round((now-transition['time_s'])/transition['selected_s'])
    return round(now/initial_period)
