"""Diagnose contact loads at recorded states without feeding them to control.

Native forward dynamics are recomputed with recorded qpos/qvel and the actual
preceding motor command. This is a private poststate diagnostic, not an exact
history replay, hardware load calibration or successful sample qualification.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);p.add_argument('--times',type=float,nargs='+',required=True)
    a=p.parse_args();run=a.run;c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert sha(run/'trace.npz')==r['trace_sha256'] and sha(run/'world.xml')==c['world_sha256']
    changes=json.loads((run/'physics_period_transitions.json').read_text());assert changes==r['period_transitions'] and len(changes)==1
    change=changes[0];dt=change['selected_s'];m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=dt
    d=mujoco.MjData(m);coupon=m.body('optical_witness_white').id;force=np.zeros(6);records=[]
    with zipfile.ZipFile(run/'trace.npz') as z:
        for now in a.times:
            assert now>=change['time_s']
            row=rows(z,'samples',round(now/.001),round(now/.001)+1)[0]
            step=change['native_step']+round((row[0]-change['time_s'])/dt)-1
            command=rows(z,'motor_controls',step,step+1)[0]
            d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];d.ctrl[:]=command;mujoco.mj_forward(m,d)
            contacts=[];total=np.zeros(6);group={}
            for ci in np.flatnonzero(np.any(m.geom_bodyid[d.contact.geom]==coupon,axis=1)):
                contact=d.contact[int(ci)];g1,g2=map(int,contact.geom);names=[m.geom(g).name for g in [g1,g2]]
                mujoco.mj_contactForce(m,d,int(ci),force)
                sign=1. if m.geom_bodyid[g2]==coupon else -1.
                rotation=contact.frame.reshape(3,3).T;world_force=sign*rotation@force[:3]
                moment=np.cross(contact.pos-d.xipos[coupon],world_force)+sign*rotation@force[3:]
                wrench=np.r_[world_force,moment];total+=wrench
                other=names[0] if m.geom_bodyid[g2]==coupon else names[1]
                if other not in group:group[other]=np.zeros(7)
                group[other]+=np.r_[force[0],wrench]
                contacts.append(dict(parts=names,position_m=contact.pos.tolist(),normal_load_n=float(force[0]),
                    force_on_coupon_n=world_force.tolist(),moment_about_coupon_com_nm=moment.tolist(),penetration_m=-float(contact.dist)))
            gravity=m.body_mass[coupon]*m.opt.gravity
            records.append(dict(time_s=float(row[0]),groups={k:dict(normal_load_n=float(v[0]),force_n=v[1:4].tolist(),moment_nm=v[4:].tolist()) for k,v in group.items()},
                contact_plus_gravity_force_n=(total[:3]+gravity).tolist(),total_contact_moment_nm=total[3:].tolist(),
                coupon_com_m=d.xipos[coupon].tolist(),contacts=contacts))
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_sha256=sha(__file__),records=records,native_history_restored=False,private_state_sent_to_controller=False,
        robot_manipulation_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    for row in records:print(json.dumps({k:v for k,v in row.items() if k!='contacts'}),flush=True)


if __name__=='__main__':main()
