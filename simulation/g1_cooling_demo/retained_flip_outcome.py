"""Native outcome checks for continuous lift, turn and retained pre-placement hover.

The terminal state is intentionally different from returning and releasing a
coupon. This evaluator never supplies native state/contact metrics to policy.
Passing this component does not credit placement, FTIR acquisition or cleanup.
"""
import numpy as np

from ftir_mount_audit import NativeMountAudit
from sample_contact_checks import CachedSampleCycleMonitor


class RetainedFlipMonitor(CachedSampleCycleMonitor):
    def __init__(self,model,data,tool_bodies,allowed_fingers,contract):
        super().__init__(model,data,tool_bodies,allowed_fingers,contract)
        self.recipe=contract['observed_flip'];self.events=[];self.flip_start=None
        if self.recipe['terminal_stage']!='retained_hover_above_prepared_glass_supports':
            raise ValueError('This outcome only qualifies retained pre-placement hover')
        vertices=NativeMountAudit(model)._local_vertices(model.geom('optical_copper_witness').id)
        self.face_local=vertices.mean(0);self.face_local[2]=vertices[:,2].min()
        self.target=np.asarray(self.recipe['target_copper_paint_side_face_center_m'])
        self.normal=np.asarray(self.recipe['support_normal_work'])
        self.flip_seconds=self.bilateral_seconds=self.finger_seconds=self.hover_dwell=0.
        self.maximum_force=self.maximum_drift=self.maximum_sole=self.maximum_tilt=0.
        self.relative=None;self.feet=None;self.coating_contact=False
        self.position_error=self.angle_error=float('inf')
        self.last_checked=None;self.failure=None

    def set_events(self,events):
        self.events=list(events)
        starts=[e for e in events if e.get('kind')=='sensor_based_observed_flip_handoff']
        if len(starts)>1:raise ValueError('Multiple turn handoffs in a continuous sample cycle')
        if starts:
            event=starts[0]
            if event['request']!=self.recipe or event['plant_reset'] is not False or event['object_pose_input'] is not False:
                raise ValueError('Continuous turn handoff differs from its declared public recipe')
            if self.flip_start is not None and self.flip_start!=event['time_s']:
                raise ValueError('Turn handoff time changed')
            self.flip_start=float(event['time_s'])

    def update(self,data,contact_time_s,start_time_s):
        problem=super().update(data,contact_time_s,start_time_s)
        if problem is not None:self.failure=problem;return problem
        if self.flip_start is None or contact_time_s<self.flip_start-1e-8:return None
        dt=float(self.m.opt.timestep)
        if self.last_checked is not None and abs(contact_time_s-self.last_checked-dt)>1e-8:
            raise ValueError('Every native step must be evaluated during the retained turn')
        self.last_checked=float(contact_time_s);self.flip_seconds+=dt
        wrist=data.body('right_wrist_yaw_link')
        relative=wrist.xmat.reshape(3,3).T@(data.body('tweezer').xpos-wrist.xpos)
        if self.relative is None:
            self.relative=relative.copy();self.feet={s:data.site(s+'_sole').xpos.copy() for s in ['left','right']}
        self.maximum_drift=max(self.maximum_drift,float(np.linalg.norm(relative-self.relative)))
        self.maximum_force=max(self.maximum_force,max(self.loads.values()))
        self.maximum_sole=max(self.maximum_sole,max(float(np.linalg.norm(data.site(s+'_sole').xpos-point)) for s,point in self.feet.items()))
        self.maximum_tilt=max(self.maximum_tilt,float(np.arccos(np.clip(data.body('pelvis').xmat[8],-1.,1.))))
        bilateral=min(self.jaw_loads.values())>.001
        fingers=all(value>(.2 if 'thumb' in self.m.body(body).name else .1) for body,value in self.loads.items())
        if bilateral:self.bilateral_seconds+=dt
        if fingers:self.finger_seconds+=dt
        self.coating_contact |= bool(np.any(self.paint_geoms[data.contact.geom]))
        coupon=data.body(self.coupon);rotation=coupon.xmat.reshape(3,3)
        face=coupon.xpos+rotation@self.face_local
        self.position_error=float(np.linalg.norm(face-self.target))
        self.angle_error=float(np.arccos(np.clip(rotation[:,2]@self.normal,-1.,1.)))
        geoms=data.contact.geom
        foreign_sample_contact=bool(np.any(np.any(self.coupon_geoms[geoms],axis=1)
            & np.any(~(self.coupon_geoms[geoms]|self.tool_geoms[geoms]),axis=1) & (data.contact.dist<=0.)))
        good=(bilateral and fingers and not foreign_sample_contact and self.position_error<=.001 and self.angle_error<=.03)
        self.hover_dwell=self.hover_dwell+dt if good else 0.
        if self.maximum_drift>.003 or self.maximum_force>4.:
            self.failure='Original tool drift/finger-load limit exceeded during retained turn'
        elif self.maximum_sole>.02 or self.maximum_tilt>.2:
            self.failure='Original balance/sole boundary exceeded during retained turn'
        elif self.coating_contact:self.failure='Protected coating touched during retained turn'
        return self.failure

    def report(self,data):
        base=super().report(data)
        starts=[e for e in self.events if e.get('kind')=='sensor_based_observed_flip_handoff']
        backs=[e for e in self.events if e.get('kind')=='sensor_based_copper_back_observation' and e.get('accepted')]
        ends=[e for e in self.events if e.get('kind')=='sensor_based_retained_hover']
        levels=[e for e in self.events if e.get('kind')=='sensor_based_held_sample_observation' and e.get('accepted') and e.get('phase')=='level']
        checks={k:v for k,v in base['checks'].items() if k not in {'final_support','returned_to_original_position'}}
        checks.update(one_live_turn_handoff=len(starts)==1,one_fresh_lift_observation=len(levels)==1,
            lift_observation_at_handoff=len(starts)==len(levels)==1 and abs(starts[0]['time_s']-levels[0]['time_s'])<1e-8,
            one_fresh_back_observation=len(backs)==1,one_retained_hover_completion=len(ends)==1,
            ordered_observed_turn=len(starts)==len(backs)==len(ends)==1 and starts[0]['time_s']<backs[0]['time_s']<ends[0]['time_s'],
            continuously_settled_back_view=len(backs)==1 and backs[0].get('pose_checked_control_packets',0)>=500,
            no_release_credit=len(ends)==1 and ends[0]['sample_released'] is False and ends[0]['placement_qualified'] is False,
            three_finger_retention=self.finger_seconds/max(self.flip_seconds,1e-12)>=.9,
            bilateral_sample_retention=self.bilateral_seconds/max(self.flip_seconds,1e-12)>=.9,
            final_retained_hover_dwell=self.hover_dwell>=.5,
            original_force_drift_and_balance=self.maximum_force<=4. and self.maximum_drift<=.003 and self.maximum_sole<=.02 and self.maximum_tilt<=.2,
            no_coating_contact_during_turn=not self.coating_contact,native_outcome_failure_absent=self.failure is None)
        checks={key:bool(value) for key,value in checks.items()}
        return dict(scope=__doc__,passed=all(checks.values()),checks=checks,
            sample_pickup_metrics={k:base[k] for k in ['peak_lift_m','unsupported_hold_s','paint_contacts','foreign_contacts']},
            turn_seconds=self.flip_seconds,three_finger_seconds=self.finger_seconds,bilateral_sample_seconds=self.bilateral_seconds,
            final_contiguous_hover_seconds=self.hover_dwell,final_face_position_error_m=self.position_error,
            final_face_angle_error_rad=self.angle_error,maximum_finger_force_n=self.maximum_force,
            maximum_tool_drift_m=self.maximum_drift,maximum_sole_drift_m=self.maximum_sole,maximum_pelvis_tilt_rad=self.maximum_tilt,
            failure=self.failure,controller_receives_metrics=False,release_executed=False,
            placement_qualified=False,complete_demo_qualified=False,independent_replay_required=True)
