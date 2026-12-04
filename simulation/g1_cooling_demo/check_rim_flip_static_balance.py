"""Check gravity equilibrium for offline flip poses under original foot limits.

This necessary static check uses the public robot and declared asset masses.
It includes the carried tool/specimen gravity but does not certify fingertip
retention, dynamic tracking, inertial loads or an executed manipulation.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.optimize import linprog

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['source','public_robot','path','output']:p.add_argument(key,type=Path)
    a=p.parse_args();review=json.loads((a.path/'review.json').read_text())
    assert review['passed_dense_geometry'] and review['source_world_sha256']==sha(a.source/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(a.public_robot));cd=mujoco.MjData(cm)
    assert cm.nu==43 and cm.neq==0
    with np.load(a.path/'reviewed_key_states.npz') as z:states=z['qpos'].copy()
    tool={m.body('tweezer').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in tool:tool.add(b)
    payload=np.asarray(sorted(tool|{m.body('optical_witness_white').id}));mass=float(m.body_mass[payload].sum())
    va=cm.jnt_dofadr[cm.actuator_trnid[:,0]];free=np.array([i for i in range(cm.nv) if i not in va])
    assert len(free)==6
    jp=np.zeros((3,cm.nv));jr=np.zeros_like(jp);records=[]
    for index,state in enumerate(states):
        d.qpos[:]=state;mujoco.mj_kinematics(m,d);mujoco.mj_comPos(m,d)
        center=np.average(d.xipos[payload],axis=0,weights=m.body_mass[payload])
        for j in range(cm.njnt):cd.joint(j).qpos[:]=d.joint(cm.joint(j).name).qpos
        cd.qvel[:]=0.;mujoco.mj_forward(cm,cd)
        bias=cd.qfrc_bias-cd.qfrc_passive
        mujoco.mj_jac(cm,cd,jp,jr,center,int(cm.site_bodyid[cm.site('right_wrist_reference').id]))
        bias=bias-jp.T@(mass*cm.opt.gravity)
        jac=[];ineq=[];upper=[]
        for foot,side in enumerate(['left','right']):
            site=cm.site(side+'_sole');mujoco.mj_jacSite(cm,cd,jp,jr,site.id);jac.append(np.vstack([jp,jr]))
            frame=cd.site(side+'_sole').xmat.reshape(3,3);off=foot*6
            row=np.zeros(12);row[off:off+3]=frame[:,2]
            ineq.extend([row,-row]);upper.extend([800.,-5.])
            for axis,mu in [(0,.6),(1,.6),(3,.025),(4,.07),(5,.012)]:
                for sign in [-1.,1.]:
                    row=np.zeros(12);start=off+(3 if axis>=3 else 0)
                    row[start:start+3]=sign*frame[:,axis%3];row[off:off+3]-=mu*frame[:,2]
                    ineq.append(row);upper.append(0.)
        jt=np.vstack(jac).T
        ineq.extend(jt[va]);upper.extend(bias[va]-cm.actuator_ctrlrange[:,0])
        ineq.extend(-jt[va]);upper.extend(cm.actuator_ctrlrange[:,1]-bias[va])
        result=linprog(np.zeros(12),A_ub=np.asarray(ineq),b_ub=np.asarray(upper),A_eq=jt[free],b_eq=bias[free],
            bounds=[(None,None)]*12,method='highs',options={'primal_feasibility_tolerance':1e-8,'dual_feasibility_tolerance':1e-8})
        record=dict(index=index,feasible=bool(result.success),solver_status=result.message,payload_mass_kg=mass)
        if result.success:
            residual=max(float(np.max(np.asarray(ineq)@result.x-upper)),float(np.max(abs(jt[free]@result.x-bias[free]))),0.)
            torque=bias[va]-jt[va]@result.x
            record.update(maximum_constraint_residual=residual,
                minimum_motor_torque_headroom_nm=float(np.min(np.minimum(torque-cm.actuator_ctrlrange[:,0],cm.actuator_ctrlrange[:,1]-torque))),
                foot_wrenches_world=result.x.reshape(2,6).tolist(),motor_torque_nm=torque.tolist())
            record['feasible']=residual<1e-6
        records.append(record)
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed_static_equilibrium=all(x['feasible'] for x in records),states_checked=len(records),
        feasible_states=sum(x['feasible'] for x in records),rows=records,source_path_review_sha256=sha(a.path/'review.json'),
        source_states_sha256=sha(a.path/'reviewed_key_states.npz'),source_world_sha256=review['source_world_sha256'],
        public_robot_sha256=sha(a.public_robot),source_sha256=sha(a.output/Path(__file__).name),
        foot_constraints='Original Balance limits: normal 5..800 N, friction 0.6, moment arms 0.025/0.07/0.012 m',
        fingertip_grip_forces_checked=False,dynamic_execution=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed_static_equilibrium','states_checked','feasible_states']}),flush=True)
    if not report['passed_static_equilibrium']:raise SystemExit(1)


if __name__=='__main__':main()
