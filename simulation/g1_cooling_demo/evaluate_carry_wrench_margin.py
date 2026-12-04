"""Offline static wrench feasibility at a recorded three-finger contact patch.

This optimistic rigid-contact bound uses the declared simulation friction and
private contact positions solely for diagnosis. It excludes walking inertia,
contact compliance, flexibility and uncertainty. It never controls the robot
or establishes a calibrated hardware grip or successful transport.
"""
import argparse
import json
from pathlib import Path

import clarabel
import mujoco
import numpy as np
from scipy import sparse

from evaluate_tool_actuation_recording import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['source','diagnostic','output']:p.add_argument(n,type=Path)
    a=p.parse_args();source=a.source.resolve();cache=a.diagnostic.resolve();out=a.output.resolve()
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'result.json').read_text())
    dc=json.loads((cache/'contract.json').read_text())
    assert sha(source/'contract.json')==r['contract_sha256']==dc['source_contract_sha256']
    assert dc['source_trace_sha256']==r['trace_sha256']
    assert sha(source/'world.xml')==c['model_sha256']==dc['model_sha256']
    assert dc['variant']=='source'
    m=mujoco.MjModel.from_xml_path(str(source/'world.xml'));d=mujoco.MjData(m)
    with np.load(cache/'trace.npz') as z:d.qpos[:]=z['initial_qpos'];d.qvel[:]=z['initial_qvel']
    mujoco.mj_forward(m,d);root=m.body('tweezer').id;tool={root}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    allowed={m.body(n).id:next(f for f in ['thumb','index','middle'] if f in n)
             for n in c['allowed_tool_contact_bodies']}
    center=d.subtree_com[root];mass=float(m.body_subtreemass[root]);contacts=[]
    for ci,contact in enumerate(d.contact):
        bodies=list(map(int,m.geom_bodyid[contact.geom]));other=set(bodies)&allowed.keys()
        if not (other and set(bodies)&tool):continue
        assert contact.dim==4
        sign=1. if bodies[1] in tool else -1.;basis=sign*contact.frame.reshape(3,3).T
        offset=contact.pos-center
        W=np.zeros((6,4));W[:3,:3]=basis
        W[3:,:3]=np.cross(np.repeat(offset[None],3,axis=0),basis.T).T
        W[3:,3]=basis[:,0]
        contacts.append((allowed[next(iter(other))],W,np.array(contact.friction[:3])))
    assert contacts and all(np.all(mu>0) for _,_,mu in contacts)
    n=4*len(contacts)+1;W=np.zeros((6,n));load=np.zeros((3,n));cones=[];A=[];b=[]
    for i,(finger,matrix,mu) in enumerate(contacts):
        W[:,4*i:4*i+4]=matrix
        load[['thumb','index','middle'].index(finger),4*i]=1.
    gravity=np.r_[mass*m.opt.gravity,np.zeros(3)]
    A.append(W);b.append(-gravity);cones.append(clarabel.ZeroConeT(6))
    load[:,-1]=[-1.,-.5,-.5]
    A.append(load);b.append(np.zeros(3));cones.append(clarabel.NonnegativeConeT(3))
    for i,(_,_,mu) in enumerate(contacts):
        block=np.zeros((4,n));block[:,4*i:4*i+4]=-np.diag(np.r_[1.,1./mu])
        A.append(block);b.append(np.zeros(4));cones.append(clarabel.SecondOrderConeT(4))
    q=np.zeros(n);q[-1]=1.;settings=clarabel.DefaultSettings();settings.verbose=False;settings.max_threads=1
    settings.tol_gap_abs=settings.tol_gap_rel=settings.tol_feas=1e-9
    solution=clarabel.DefaultSolver(sparse.csc_matrix((n,n)),q,sparse.csc_matrix(np.vstack(A)),
        np.concatenate(b),cones,settings).solve()
    assert solution.status==clarabel.SolverStatus.Solved,str(solution.status)
    x=np.array(solution.x);equality=float(np.max(abs(W@x+gravity)))
    cone_error=max(float(np.linalg.norm(x[4*i+1:4*i+4]/mu)-x[4*i]) for i,(_,_,mu) in enumerate(contacts))
    assert equality<1e-8 and cone_error<1e-8
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,source_contract_sha256=sha(source/'contract.json'),
        diagnostic_contract_sha256=sha(cache/'contract.json'),diagnostic_trace_sha256=sha(cache/'trace.npz'),
        source_sha256=sha(out/Path(__file__).name),source_state_time_s=dc['initial_state_time_s'],
        tool_mass_kg=mass,contact_count=len(contacts),friction_coefficients=contacts[0][2].tolist(),
        solver=str(solution.status),equality_residual=equality,maximum_friction_cone_violation=cone_error,
        minimum_static_thumb_budget_n=float(x[-1]),opposing_budget_ratios=[.5,.5],
        actual_optimized_finger_loads_n=(load[:,:-1]@x[:-1]).tolist(),
        hardware_calibrated=False,controller_receives_diagnostic=False,qualified_carry=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
