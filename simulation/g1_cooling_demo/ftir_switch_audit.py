"""Evaluate native contact intervals with the instrument's release hysteresis."""
import numpy as np


def activations(intervals,times,travel,minimum_dwell_s,release_m):
    times=np.asarray(times);travel=np.asarray(travel)
    if times.ndim!=1 or travel.shape!=(len(times),4) or not np.all(np.diff(times)>0):
        raise ValueError('Expected a complete increasing four-switch timeline')
    if not np.isfinite(times).all() or not np.isfinite(travel).all():
        raise ValueError('Nonfinite switch observation')
    events=[];previous={}
    for interval in sorted(intervals,key=lambda e:e['start_s']):
        key=interval['key_index'];begin=interval['start_s'];end=interval['last_s']
        if key not in range(4) or not times[0]<=begin<=end<=times[-1]+1e-9:
            raise ValueError('Invalid native contact interval')
        if end-begin+1e-12<minimum_dwell_s:continue
        if key in previous:
            between=(times>=previous[key])&(times<=begin)
            if not np.any(travel[between,key]<=release_m):continue
        event=dict(key_index=key,time_s=begin+minimum_dwell_s,contact_started_s=begin)
        events.append(event);previous[key]=event['time_s']
    return events
