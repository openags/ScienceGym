"""Transfer a live public sample actor to observed turning without a plant reset.

The caller invokes this after the same packet has produced a fresh accepted
lift image. Only public policy state is inherited. This helper never accepts
a physical model, recording checkpoint, native object pose or force.
"""
import copy

import numpy as np

from observed_rim_flip_controller import ObservedRimFlipWithObservation


def same(a,b):
    if isinstance(a,np.ndarray):return np.array_equal(a,b)
    if isinstance(a,dict):return isinstance(b,dict) and a.keys()==b.keys() and all(same(a[k],b[k]) for k in a)
    if isinstance(a,(list,tuple)):return isinstance(b,type(a)) and len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    return bool(a==b)


def start(cycle,packet,preceding_torque,prior,memory,recipe):
    now=float(packet['time_s'])
    if cycle.last_time is None or abs(cycle.last_time-now)>1e-8:
        raise ValueError('The handoff must follow the current own-sensor command')
    event=next((e for e in reversed(cycle.observation_events) if e.get('accepted') and e.get('phase')=='level'),None)
    if event is None or abs(event['time_s']-now)>1e-8:
        raise ValueError('A newly accepted lift observation is required on this packet')
    exported=dict(prior=copy.deepcopy(prior),observed_memory=copy.deepcopy(memory),
        current_observation=copy.deepcopy(event['observation']),
        hand_controller={key:getattr(cycle,key).copy() for key in ['hand_target','hand_residual']},
        source_public_cycle_inputs=dict(arguments=dict(worktop_geom=cycle.worktop_geom)))
    q=cycle.d.qpos.copy();v=cycle.d.qvel.copy();hand=cycle.hand_target.copy()
    feedback=cycle.grip_feedback
    observer={key:copy.deepcopy(value) for key,value in feedback.__dict__.items() if key not in {'m','history'}}
    actor=ObservedRimFlipWithObservation(cycle.m,cycle.d,np.asarray(preceding_torque),exported,recipe,
        inherited_grip=feedback)
    # Rebase the sensor clock while retaining the foot odometry's integrated
    # position and previous estimate. Bind its data reference to the new actor.
    estimate=type(cycle.estimate).__new__(type(cycle.estimate))
    estimate.__dict__={key:(value if key=='m' else actor.d if key=='d' else copy.deepcopy(value))
        for key,value in cycle.estimate.__dict__.items()}
    estimate.previous_time=0.;actor.estimate=estimate
    first=dict(packet,time_s=0.);first['depth']=None
    command=actor.torque(first)
    checks=dict(first_torque_unchanged=np.array_equal(command,preceding_torque),
        source_own_state_unchanged=np.array_equal(q,cycle.d.qpos) and np.array_equal(v,cycle.d.qvel),
        source_hand_target_unchanged=np.array_equal(hand,cycle.hand_target),
        inherited_hand_target=np.array_equal(actor.hand_target,cycle.hand_target),
        inherited_hand_residual=np.array_equal(actor.hand_residual,cycle.hand_residual),
        inherited_odometry_position=np.array_equal(actor.estimate.position,cycle.estimate.position),
        inherited_odometry_previous=np.array_equal(actor.estimate.previous,cycle.estimate.previous),
        child_clock_rebased=actor.last_time==actor.estimate.previous_time==0.,
        distinct_observer_storage=actor.grip_feedback is not feedback)
    for key,value in observer.items():
        actual=getattr(feedback,key);received=getattr(actor.grip_feedback,key)
        unchanged=same(value,actual);preserved=same(value,received)
        checks['source_grip_'+key+'_unchanged']=bool(unchanged)
        if key!='release_start_s':checks['inherited_grip_'+key]=bool(preserved)
    checks={key:bool(value) for key,value in checks.items()}
    if not all(checks.values()):
        actor.close();raise ValueError('Live flip handoff failed: '+str([key for key,value in checks.items() if not value]))
    actor.handoff_report=dict(checks=checks,source_controller_time_s=now,
        future_release_deferred=True,grip_history_retained_by_source_actor=True,
        plant_state_modified=False,native_object_state_input=False,continuous_physics_qualified=False)
    return actor,command
