"""Cache static contact classification for independent native tool replay.

Every relevant native contact and force is still evaluated at every physics
step. Geometry IDs, body membership and category limits are static in these
frozen models; caching them changes no physics or acceptance criterion.
"""
import mujoco
import numpy as np


class ToolReplayContacts:
    def __init__(self,model,robot,tool,allowed,tray,floor,bench,limits,dex3):
        self.m=model;self.robot=robot;self.tool=tool;self.allowed=allowed;self.tray=tray
        self.floor=floor;self.bench=bench;self.limits=limits;self.dex3=dex3;self.cache={}
        self.relevant=np.isin(model.geom_bodyid,list(robot|tool|{tray}))
        self.geom_names=[model.geom(g).name for g in range(model.ngeom)]
        self.force=np.zeros(6)

    def classify(self,key):
        if key not in self.cache:
            bs=[int(self.m.geom_bodyid[g]) for g in key];bodies=set(bs);names=[self.geom_names[g] for g in key]
            one_tool=sum(b in self.tool for b in bs)==1
            unexpected=one_tool and bool(bodies&self.robot) and not bool(bodies&self.allowed)
            finger=None;support=False
            if one_tool and bodies&self.allowed:
                body=next(self.m.body(b).name for b in bs if b in self.allowed)
                finger=next(f for f in ['index','thumb',*(['middle'] if self.dex3 else [])] if f in body)
                bound=self.limits['maximum_hand_tool_penetration_m']
            elif bodies&self.tool and (self.tray in bs or set(names)&self.bench):
                support=True;bound=self.limits['maximum_passive_support_penetration_m']
            elif self.tray in bs and set(names)&self.bench:bound=self.limits['maximum_passive_support_penetration_m']
            elif any('ankle_roll_link_collision' in n for n in names) and set(names)&self.floor:bound=self.limits['maximum_sole_penetration_m']
            else:bound=self.limits['maximum_other_penetration_m']
            self.cache[key]=(names,unexpected,finger,support,bound)
        return self.cache[key]

    def measure(self,data):
        forces={'index':0.,'thumb':0.,**({'middle':0.} if self.dex3 else {})}
        support_force=unexpected_load=hand_pen=support_pen=0.;violations=[]
        for ci in np.flatnonzero(np.any(self.relevant[data.contact.geom],axis=1)):
            contact=data.contact[int(ci)];key=tuple(map(int,contact.geom))
            names,unexpected,finger,support,bound=self.classify(key)
            if unexpected or finger is not None or support:
                mujoco.mj_contactForce(self.m,data,int(ci),self.force);normal=max(0.,float(self.force[0]))
                if unexpected:unexpected_load=max(unexpected_load,normal)
                if finger is not None:forces[finger]+=normal;hand_pen=max(hand_pen,-float(contact.dist))
                if support:support_force+=normal;support_pen=max(support_pen,-float(contact.dist))
            if contact.dist < -bound:violations.append(dict(parts=names,penetration_m=-float(contact.dist),bound_m=bound))
        return dict(forces=forces,support_force=support_force,unexpected_load=unexpected_load,
            hand_pen=hand_pen,support_pen=support_pen,violations=violations)
