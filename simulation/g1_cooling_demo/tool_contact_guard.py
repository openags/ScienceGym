"""Stop invalid pickup/carry contact before executing the rest of a failed run.

This plant-side guard never sends contacts or object poses to the actor. It
uses the declared external-contact bounds; the separate physics verifier
continues to check every native step, forces, support and task continuity.
"""
import numpy as np


class ToolContactGuard:
    def __init__(self, model, contract, laboratory_import):
        self.m=model;self.limits=contract['physical_acceptance'];self.cache={}
        self.robot=self.descendants('pelvis');self.tool=self.descendants('tweezer')
        self.tray=model.body('carrier_tray').id
        self.relevant=self.robot|self.tool|{self.tray}
        self.coupon=None
        if contract.get('retained_specimen_contract'):
            self.coupon=model.body('optical_witness_white').id;self.relevant.add(self.coupon)
        self.allowed={model.body(name).id for name in contract['allowed_tool_contact_bodies']}
        self.floor={p['geom'] for p in laboratory_import['parts'] if p['source_part'] in
                    {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
        self.bench={p['geom'] for p in laboratory_import['parts'] if p['source_part']=='ftir_bench_worktop'}
        self.minimum_bound=min(self.limits[key] for key in [
            'maximum_hand_tool_penetration_m','maximum_passive_support_penetration_m',
            'maximum_sole_penetration_m','maximum_other_penetration_m'])

    def descendants(self, name):
        bodies={self.m.body(name).id}
        for body in range(self.m.nbody):
            if int(self.m.body_parentid[body]) in bodies:bodies.add(body)
        return bodies

    def bound(self, geometries):
        key=tuple(sorted(map(int,geometries)))
        if key not in self.cache:
            bodies=[int(self.m.geom_bodyid[g]) for g in key];bs=set(bodies)
            names={self.m.geom(g).name for g in key}
            if not bs&self.relevant:value=float('inf')
            elif sum(body in self.tool for body in bodies)==1 and bs&self.allowed:
                value=self.limits['maximum_hand_tool_penetration_m']
            elif bs&self.tool and (self.tray in bs or names&self.bench):
                value=self.limits['maximum_passive_support_penetration_m']
            elif self.tray in bs and names&self.bench:
                value=self.limits['maximum_passive_support_penetration_m']
            elif names&self.floor and any('ankle_roll_link_collision' in name for name in names):
                value=self.limits['maximum_sole_penetration_m']
            else:value=self.limits['maximum_other_penetration_m']
            self.cache[key]=value
        return self.cache[key]

    def first_violation(self, data, contact_time_s):
        # mj_step leaves contacts at its pre-integration state. The caller
        # supplies that time, not the time of the integrated qpos/qvel.
        if self.coupon is not None:
            for contact in data.contact:
                bs=set(map(int,self.m.geom_bodyid[contact.geom]))
                if self.coupon not in bs or not bs&(self.robot|self.tool):continue
                names=[self.m.geom(int(g)).name for g in contact.geom]
                if any(n.startswith('optical_paint_coat') for n in names):
                    return dict(time_s=float(contact_time_s),parts=names,reason='Protected sample coating contact',bound_m=0.)
        for i in np.flatnonzero(data.contact.dist < -self.minimum_bound):
            contact=data.contact[int(i)];bound=self.bound(contact.geom)
            if contact.dist < -bound:
                return dict(time_s=float(contact_time_s),
                    parts=[self.m.geom(int(g)).name for g in contact.geom],
                    penetration_m=-float(contact.dist),bound_m=float(bound))
        return None
