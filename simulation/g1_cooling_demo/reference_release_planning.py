"""Offline port-specific opening geometry; never read execution plant state."""
import mujoco
import numpy as np
from scipy.optimize import least_squares


def opening_at_port(model, data, contract):
    """Keep the wrist fixed and open fingers with clearance from the bay walls.

    The cup has room for radial opening that the sample compartment lacks.
    Optimize finger redundancy against the actual external collision surfaces.
    Geometry remains an authoring prior, not a successful physical release.
    """
    m,d=model,data
    names=list(contract['proposal']['q'])
    joints=np.array([m.joint(n).id for n in names]);qa=m.jnt_qposadr[joints]
    low=m.jnt_range[joints,0]+.005;high=m.jnt_range[joints,1]-.005
    closed=np.array(contract['closed_finger_positions'])
    d.qpos[qa]=closed;mujoco.mj_kinematics(m,d)
    features=[(m.body(c['part']).id,np.array(c['hand_local_point_m']))
              for c in contract['proposal']['contacts']]
    def points():return np.array([d.xpos[b]+d.xmat[b].reshape(3,3)@p for b,p in features])
    start=points();reference=m.body('pike_reference').id
    normals=d.xpos[reference]-start;normals[:,2]=0.
    normals/=np.linalg.norm(normals,axis=1)[:,None]
    robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    active=(m.geom_contype!=0)|(m.geom_conaffinity!=0)
    hand=[g for g in np.flatnonzero(active) if m.body(m.geom_bodyid[g]).name.startswith('right_hand_')]
    env=np.array([g for g in np.flatnonzero(active) if int(m.geom_bodyid[g]) not in robot])
    pairs=[]
    for g in hand:
        nearby=env[np.linalg.norm(d.geom_xpos[env]-d.geom_xpos[g],axis=1)<m.geom_rbound[env]+m.geom_rbound[g]+.04]
        pairs.extend((g,int(h),.0008 if m.geom_bodyid[h]==reference else .001) for h in nearby)
    def residual(q):
        d.qpos[qa]=q;mujoco.mj_kinematics(m,d)
        delta=points()-start
        errors=[max(0.,margin-mujoco.mj_geomDistance(m,d,g,h,.01,None))/.001
                for g,h,margin in pairs]
        return np.r_[(np.sum(delta*normals,axis=1)+.003)/.003,
            delta[:,2]/.01,10.*np.array(errors),.001*(q-closed)]
    fit=least_squares(residual,np.clip(contract['opened_finger_positions'],low,high),
        bounds=(low,high),max_nfev=300,ftol=1e-10,xtol=1e-10,gtol=1e-10)
    residual(fit.x)
    distances=[dict(parts=[m.geom(g).name,m.geom(h).name],gap_m=float(mujoco.mj_geomDistance(m,d,g,h,.01,None)),
                    required_m=margin) for g,h,margin in pairs]
    closest=sorted(distances,key=lambda r:r['gap_m']-r['required_m'])[:10]
    return fit.x,dict(passed=all(r['gap_m']>=r['required_m']-1e-6 for r in distances),
        pair_count=len(pairs),closest=closest,normal_opening_m=(-np.sum((points()-start)*normals,axis=1)).tolist(),
        physical_release_qualified=False)
