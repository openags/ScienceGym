"""Check opening and withdrawal at the port with the original full-room model.

The poses are authoring hypotheses, not evidence of physical load transfer.
This closes the geometry gap between the transport endpoint and a free hand.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load
from ftir_hand import ArmIK


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','transfer','grasp_run','robot_model','output']:p.add_argument(n,type=Path)
    p.add_argument('--withdrawal-bow',type=float,nargs=2,default=[0.,0.],
        help='Horizontal midpoint offset of the retreat arc; endpoints stay unchanged')
    p.add_argument('--optimize-port-open',action='store_true')
    a=p.parse_args();scene,transfer,grasp,robot,out=[getattr(a,n).resolve() for n in
        ['scene','transfer','grasp_run','robot_model','output']]
    if not np.isfinite(a.withdrawal_bow).all() or np.linalg.norm(a.withdrawal_bow)>.03:
        raise ValueError('Withdrawal bow must be finite and at most 30 mm')
    b=json.loads((scene/'binding.json').read_text());r=json.loads((transfer/'review.json').read_text())
    c=json.loads((grasp/'contract.json').read_text());gr=json.loads((grasp/'review.json').read_text())
    assert b['world_sha256']==r['source_scene_sha256']==sha(scene/'world.xml')
    assert c['source_grasp_sha256']==r['source_grasp_sha256']
    # A failed execution may inform a new offline path. Its failure remains
    # explicit and receives no execution credit from a geometry screen.
    assert gr['contract_sha256']==sha(grasp/'contract.json')
    assert c['robot_model_sha256']==sha(robot) and r['paths_sha256']==sha(transfer/'paths.npz')
    load(b['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));cd=mujoco.MjData(cm)
    qmap=[]
    for j in range(cm.njnt):
        source=m.joint(cm.joint(j).name);width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(source.qposadr[0],source.qposadr[0]+width))
    with np.load(transfer/'paths.npz') as paths:initial=paths[str(c['candidate'])][-1].copy()
    d.qpos[:]=initial;cd.qpos[:]=initial[qmap];mujoco.mj_kinematics(cm,cd)
    wrist=cd.site('right_wrist_reference');start=wrist.xpos.copy();rotation=wrist.xmat.reshape(3,3).copy()
    ik=ArmIK(cm);solve_names=[cm.joint(int(j)).name for j in ik.joints]+['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']
    ids=np.array([cm.joint(n).id for n in solve_names]);qa=cm.jnt_qposadr[ids]
    lower=cm.jnt_range[ids,0]+.02;upper=cm.jnt_range[ids,1]-.02
    finger_names=list(c['proposal']['q']);closed=np.array(c['closed_finger_positions']);opened=np.array(c['opened_finger_positions'])
    assert np.max(abs(np.array([d.joint(n).qpos[0] for n in finger_names])-closed))<1e-9
    opening_review=None
    if a.optimize_port_open:
        from reference_release_planning import opening_at_port
        opened,opening_review=opening_at_port(m,d,c)
    robot_bodies={m.body('pelvis').id}
    for bid in range(m.nbody):
        if m.body_parentid[bid] in robot_bodies:robot_bodies.add(bid)
    robot_geom=np.isin(m.geom_bodyid,list(robot_bodies));fingers={m.body(x['part']).id for x in c['proposal']['contacts']}
    imported=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    rows=[];states=[]
    for phase,fraction in [('open',x) for x in np.linspace(0,1,21)]+[('withdraw',x) for x in np.linspace(0,1,13)[1:]]:
        qfinger=closed+fraction*(opened-closed) if phase=='open' else opened
        for name,value in zip(finger_names,qfinger):cd.joint(name).qpos[0]=value
        target=start+np.array([0.,0.,.06*fraction if phase=='withdraw' else 0.])
        if phase=='withdraw':target[:2]+=4.*fraction*(1.-fraction)*np.array(a.withdrawal_bow)
        anchor=cd.qpos[qa].copy()
        def residual(q):
            cd.qpos[qa]=q;mujoco.mj_kinematics(cm,cd);s=cd.site('right_wrist_reference')
            return np.r_[(s.xpos-target)/.01,Rotation.from_matrix(rotation@s.xmat.reshape(3,3).T).as_rotvec()/.1,.0001*(q-anchor)]
        fit=least_squares(residual,np.clip(anchor,lower,upper),bounds=(lower,upper),max_nfev=200,
            ftol=1e-10,xtol=1e-10,gtol=1e-10);error=residual(fit.x)
        d.qpos[:]=initial;d.qpos[qmap]=cd.qpos;mujoco.mj_fwdPosition(m,d);hits=[]
        for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));names=[m.geom(x).name for x in g]
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in names)
            intended='pike_reference_holder' in names and bool(fingers.intersection(map(int,m.geom_bodyid[g])))
            bound=.001 if sole else .00025 if intended else .00002
            if contact.dist<-bound:hits.append(dict(parts=names,penetration_m=-float(contact.dist)))
        row=dict(phase=phase,fraction=float(fraction),position_error_m=float(np.linalg.norm(error[:3])*.01),
            rotation_error_rad=float(np.linalg.norm(error[3:6])*.1),contacts=hits)
        row['passed']=row['position_error_m']<=.0002 and row['rotation_error_rad']<=.005 and not hits
        rows.append(row);states.append(d.qpos.copy())
        if not row['passed']:break
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    if a.optimize_port_open:
        shutil.copyfile(Path(__file__).with_name('reference_release_planning.py'),out/'reference_release_planning.py')
    np.savez_compressed(out/'paths.npz',qpos=np.array(states))
    report=dict(scope=__doc__,passed=len(rows)==33 and all(x['passed'] for x in rows)
        and (opening_review is None or opening_review['passed']),rows=rows,
        source_scene_sha256=sha(scene/'world.xml'),source_transfer_sha256=sha(transfer/'review.json'),
        source_grasp_run_sha256=sha(grasp/'contract.json'),source_robot_sha256=sha(robot),
        source_execution_passed=bool(gr['passed_development_diagnostic']),
        withdrawal_bow_m=a.withdrawal_bow,
        port_opened_finger_positions=opened.tolist(),finger_names=finger_names,opening_review=opening_review,
        opening_planner_sha256=sha(Path(__file__).with_name('reference_release_planning.py')) if a.optimize_port_open else None,
        script_sha256=sha(out/Path(__file__).name),paths_sha256=sha(out/'paths.npz'),physical_release_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
