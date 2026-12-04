"""Cache static contact ownership; preserve the original manipulation checks.

This changes only evaluator bookkeeping. No collision pair, dynamics state,
contact force, controller input or acceptance threshold is changed.
"""
import mujoco
import numpy as np

from sample_cycle_monitor import SampleCycleMonitor
from tool_contact_guard import ToolContactGuard


class CachedToolContactGuard(ToolContactGuard):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.paint_geoms=np.array([self.m.geom(g).name.startswith('optical_paint_coat') for g in range(self.m.ngeom)])
        self.coupon_geoms=self.m.geom_bodyid==self.coupon if self.coupon is not None else np.zeros(self.m.ngeom,dtype=bool)
        self.robot_tool_geoms=np.isin(self.m.geom_bodyid,list(self.robot|self.tool))

    def first_violation(self,data,contact_time_s):
        if self.coupon is not None:
            geoms=data.contact.geom
            protected=np.any(self.coupon_geoms[geoms],axis=1)&np.any(self.robot_tool_geoms[geoms],axis=1)&np.any(self.paint_geoms[geoms],axis=1)
            indices=np.flatnonzero(protected)
            if len(indices):
                contact=data.contact[int(indices[0])]
                return dict(time_s=float(contact_time_s),parts=[self.m.geom(int(g)).name for g in contact.geom],
                    reason='Protected sample coating contact',bound_m=0.)
        for i in np.flatnonzero(data.contact.dist < -self.minimum_bound):
            contact=data.contact[int(i)];bound=self.bound(contact.geom)
            if contact.dist < -bound:
                return dict(time_s=float(contact_time_s),parts=[self.m.geom(int(g)).name for g in contact.geom],
                    penetration_m=-float(contact.dist),bound_m=float(bound))
        return None


class CachedSampleCycleMonitor(SampleCycleMonitor):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.geom_names=[self.m.geom(g).name for g in range(self.m.ngeom)]
        self.paint_geoms=np.array([n.startswith('optical_paint_coat') for n in self.geom_names])
        self.tool_geoms=np.isin(self.m.geom_bodyid,list(self.tool))
        self.coupon_geoms=self.m.geom_bodyid==self.coupon
        self.finger_geoms=np.isin(self.m.geom_bodyid,list(self.fingers))
        self.jaw_geoms={side:np.array([n.startswith(side+'_steel_arm_') for n in self.geom_names]) for side in ['negative','positive']}
        self.finger_order=sorted(self.fingers)
        self.loads={b:0. for b in self.fingers};self.jaw_loads={'negative':0.,'positive':0.}
        self.unexpected_tool_support=False

    def update(self,data,contact_time_s,start_time_s):
        self.started=float(start_time_s);self.samples+=1
        geoms=data.contact.geom;bodies=self.m.geom_bodyid[geoms]
        tool_count=np.sum(self.tool_geoms[geoms],axis=1)
        tool=tool_count>0;coupon=np.any(self.coupon_geoms[geoms],axis=1)
        finger=np.any(self.finger_geoms[geoms],axis=1)
        paint=np.any(self.paint_geoms[geoms],axis=1)
        support_mask=np.any(~(self.coupon_geoms[geoms]|self.tool_geoms[geoms]),axis=1)
        forces=np.zeros(len(geoms));self.loads={b:0. for b in self.fingers};self.jaw_loads={'negative':0.,'positive':0.}
        self.unexpected_tool_support=False
        for i in np.flatnonzero(np.any(self.relevant[geoms],axis=1)):
            ci=int(i);mujoco.mj_contactForce(self.m,data,ci,self.force);forces[ci]=self.force[0]
            # Preserve the original contact-order early return and counters.
            if coupon[ci] and tool[ci] and paint[ci]:
                self.paint.append(dict(time_s=float(contact_time_s),parts=[self.geom_names[g] for g in geoms[ci]]))
                return 'Tool touched the sample coating'
            if tool_count[ci]==1 and not finger[ci] and not coupon[ci] and self.force[0]>.05:
                self.foreign.append(dict(time_s=float(contact_time_s),parts=[self.geom_names[g] for g in geoms[ci]],force_n=float(self.force[0])))
                self.unexpected_tool_support=True
                return 'Unintended tool support during sample manipulation'
        for body in self.fingers:
            self.loads[body]=float(np.maximum(forces[(tool_count==1)&np.any(bodies==body,axis=1)],0.).sum())
        for side,mask in self.jaw_geoms.items():self.jaw_loads[side]=float(np.maximum(forces[coupon&np.any(mask[geoms],axis=1)],0.).sum())
        support=bool(np.any(coupon&support_mask&(forces>.001)))
        tool_contact=bool(np.any(coupon&tool&(forces>.001)))
        lift=float(data.body(self.coupon).xpos[2]-self.initial[2]);self.peak_lift=max(self.peak_lift,lift)
        if tool_contact and not support and lift>.005:self.held_s+=float(self.m.opt.timestep)
        if contact_time_s-self.started>=self.final_window and support and not tool_contact:self.final_support_s+=float(self.m.opt.timestep)
        return None
