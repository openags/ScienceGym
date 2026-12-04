"""Plant-side safety and outcome recording for an actual retained sample cycle.

These values never enter the isolated controller. A separate native replay
must recompute support, lift, coating contacts and return position.
"""
import mujoco
import numpy as np


class SampleCycleMonitor:
    def __init__(self,model,data,tool_bodies,allowed_fingers,contract):
        self.m=model;self.tool=set(tool_bodies);self.fingers=set(allowed_fingers)
        self.coupon=model.body('optical_witness_white').id
        self.initial=data.body(self.coupon).xpos.copy()
        self.relevant=np.isin(model.geom_bodyid,list(self.tool|{self.coupon}))
        self.force=np.zeros(6);self.peak_lift=0.;self.held_s=self.final_support_s=0.
        self.paint=[];self.foreign=[];self.started=None;self.samples=0
        self.final_window=float(contract['final_support_window_start_s'])

    def update(self,data,contact_time_s,start_time_s):
        self.started=float(start_time_s);self.samples+=1
        support=tool_contact=False
        for ci in np.flatnonzero(np.any(self.relevant[data.contact.geom],axis=1)):
            contact=data.contact[int(ci)];bodies=list(map(int,self.m.geom_bodyid[contact.geom]));bs=set(bodies)
            names=[self.m.geom(int(g)).name for g in contact.geom]
            mujoco.mj_contactForce(self.m,data,int(ci),self.force)
            if self.coupon in bs:
                if bs&self.tool and any(n.startswith('optical_paint_coat') for n in names):
                    self.paint.append(dict(time_s=float(contact_time_s),parts=names));return 'Tool touched the sample coating'
                if self.force[0]>.001:
                    tool_contact|=bool(bs&self.tool);support|=bool(bs-{self.coupon}-self.tool)
            if sum(b in self.tool for b in bodies)==1 and not bs&self.fingers and self.coupon not in bs and self.force[0]>.05:
                self.foreign.append(dict(time_s=float(contact_time_s),parts=names,force_n=float(self.force[0])))
                return 'Unintended tool support during sample manipulation'
        lift=float(data.body(self.coupon).xpos[2]-self.initial[2]);self.peak_lift=max(self.peak_lift,lift)
        if tool_contact and not support and lift>.005:self.held_s+=float(self.m.opt.timestep)
        if contact_time_s-self.started>=self.final_window and support and not tool_contact:self.final_support_s+=float(self.m.opt.timestep)
        return None

    def report(self,data):
        displacement=float(np.linalg.norm(data.body(self.coupon).xpos-self.initial))
        checks=dict(cycle_started=self.started is not None,sample_lift=self.peak_lift>.005,
            unsupported_tool_hold=self.held_s>=1.,final_support=self.final_support_s>=.5,
            returned_to_original_position=displacement<.001,paint_untouched=not self.paint,no_unintended_tool_support=not self.foreign)
        return dict(scope=__doc__,passed=all(checks.values()),checks=checks,
            start_time_s=self.started,native_steps=self.samples,peak_lift_m=self.peak_lift,
            unsupported_hold_s=self.held_s,final_support_s=self.final_support_s,final_position_error_m=displacement,
            paint_contacts=self.paint,foreign_contacts=self.foreign,controller_receives_metrics=False,
            independent_replay_required=True,complete_demo_qualified=False)
