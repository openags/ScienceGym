"""Vectorized bookkeeping of all native external-contact distances.

No collision pair is disabled and no physics step is skipped. Force queries
are needed only for contacts used by the force/holding predicates; passive
port support is separately checked by NativeMountAudit. Independent replay
keeps its separate contact implementation.
"""
import hashlib
import mujoco
import numpy as np


def integration_digest(model, data):
    """Bind a segment boundary to all native integration fields and sensor inputs."""
    spec = mujoco.mjtState.mjSTATE_INTEGRATION
    values = np.empty(mujoco.mj_stateSize(model, spec))
    mujoco.mj_getState(model, data, values, spec)
    if not (np.isfinite(values).all() and np.isfinite(data.sensordata).all()):
        raise ValueError("Non-finite handoff state")
    digest = hashlib.sha256(values.tobytes())
    digest.update(data.sensordata.tobytes())
    return digest.hexdigest()


class ContinuousContactAudit:
    def __init__(self, model, robot_geoms, reference, cup, fingers, floors,
                 opening_parts, opening_fingers, closing_parts=(), closing_fingers=()):
        self.m=model;self.robot=np.asarray(robot_geoms,dtype=bool)
        self.reference=int(reference);self.cup=int(cup);self.fingers=tuple(fingers)
        names=[model.geom(g).name for g in range(model.ngeom)]
        self.names=names
        self.floor=np.isin(np.arange(model.ngeom),list(floors))
        self.ankle=np.array(['ankle_roll_link_collision' in n for n in names])
        self.opening_parts=np.isin(np.arange(model.ngeom),list(opening_parts))
        self.closing_parts=np.isin(np.arange(model.ngeom),list(closing_parts))
        self.opening_fingers=tuple(opening_fingers);self.closing_fingers=tuple(closing_fingers)
        self.holder=model.geom('pike_reference_holder').id
        self.optical=model.geom('pike_reference_optical_face').id
        self.key_finger=model.body('right_hand_index_1_link').id
        self.keys=[model.body('nicolet_key_'+str(i)).id for i in range(4)]

    def observe(self,data,phase,active_key=-1):
        if active_key not in [-1,0,1,2,3]:raise ValueError('Unexpected active key')
        geoms=data.contact.geom;body=self.m.geom_bodyid[geoms]
        robot=np.any(self.robot[geoms],axis=1);ref=np.any(body==self.reference,axis=1)
        selected=robot|ref;finger=np.any(np.isin(body,self.fingers),axis=1)
        cup=ref&np.any(body==self.cup,axis=1)
        sole=np.any(self.floor[geoms],axis=1)&np.any(self.ankle[geoms],axis=1)
        cover=np.zeros(len(geoms),dtype=bool)
        if phase=='open':cover=np.any(self.opening_parts[geoms],axis=1)&np.any(np.isin(body,self.opening_fingers),axis=1)
        elif phase=='close':cover=np.any(self.closing_parts[geoms],axis=1)&np.any(np.isin(body,self.closing_fingers),axis=1)
        intended=cover|(phase=='reference')&np.any(geoms==self.holder,axis=1)&finger
        if active_key>=0:
            intended|=np.any(body==self.key_finger,axis=1)&np.any(body==self.keys[active_key],axis=1)
        bound=np.where(robot&sole,.001,np.where(robot&intended,.00025,.00002))
        depth=-data.contact.dist
        violations=[dict(time_s=float(data.time),parts=[self.names[g] for g in geoms[i]],depth_m=float(depth[i]))
                    for i in np.flatnonzero(selected&(depth>bound))]
        def peak(mask):return float(np.max(depth[mask],initial=0.))
        peaks=dict(sole=peak(robot&sole),intended=peak(robot&~sole&intended),
            other=peak(robot&~sole&~intended),reference_environment=peak(ref&~robot))
        optical=ref&np.any(geoms==self.optical,axis=1)
        loads={b:0. for b in self.fingers};held=supported=optical_contact=False;cover_load=0.
        force=np.zeros(6)
        for i in np.flatnonzero(selected&((ref&finger)|cup|optical|cover)):
            mujoco.mj_contactForce(self.m,data,int(i),force);normal=float(force[0])
            if ref[i] and normal>.001:
                held|=bool(finger[i]);supported|=bool(cup[i]);optical_contact|=bool(optical[i])
                for b in self.fingers:
                    if b in body[i]:loads[b]+=normal
            if cover[i] and robot[i]:cover_load+=max(0.,normal)
        peaks.update(finger_force=max(loads.values()),cover_force=cover_load)
        return dict(peaks=peaks,violations=violations,held=held,supported=supported,optical_contact=optical_contact)
