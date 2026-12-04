"""Pen pose hypothesis from own finger encoders and declared grasp features.

Assumes all three declared barrel contacts persist without rolling. This is an
uncalibrated proprioceptive estimate, not a native object-pose measurement. A
small fitting residual alone cannot establish correct contact correspondence.
"""
import numpy as np


def estimate_pen_in_wrist(model, data, proposal):
    source=np.array([c['pen_contact_m'] for c in proposal['contacts']],dtype=float)
    target=[];wrist=data.site('right_wrist_reference');wr=wrist.xmat.reshape(3,3)
    for c in proposal['contacts']:
        if c.get('contact_geom','vacuum_pen_barrel')!='vacuum_pen_barrel':
            raise ValueError('Only a three-contact barrel grasp is supported')
        body=data.body(c['part'])
        point=body.xpos+body.xmat.reshape(3,3)@c['hand_local_point_m']
        target.append(wr.T@(point-wrist.xpos))
    target=np.array(target);u,s,v=np.linalg.svd((source-source.mean(0)).T@(target-target.mean(0)))
    if s[1]<1e-6:raise ValueError('Degenerate declared grasp features')
    rotation=v.T@np.diag([1.,1.,np.linalg.det(v.T@u.T)])@u.T
    translation=target.mean(0)-rotation@source.mean(0)
    error=float(np.linalg.norm(source@rotation.T+translation-target))
    if not np.isfinite(error) or error>.0005:raise ValueError('Barrel grasp feature correspondence is inconsistent')
    transform=np.eye(4);transform[:3,:3]=rotation;transform[:3,3]=translation
    return transform,error
