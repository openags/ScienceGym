"""Check authored full-body access to the pen in an apparatus review candidate.

This offline screen changes candidate robot poses only. It does not initialize
an execution, move the pen, certify balance, or establish a continuous approach.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha

SOURCE_BYTES=Path(__file__).read_bytes()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','grasp','robot','output']:p.add_argument(name,type=Path)
    p.add_argument('--base-y',type=float,nargs='+',default=[.55,.80,1.05])
    a=p.parse_args()
    state=json.loads((a.scene/'initial_state.json').read_text())
    proposal=json.loads((a.grasp/'review.json').read_text())
    m=mujoco.MjModel.from_xml_path(str(a.scene/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(a.robot));cd=mujoco.MjData(cm)
    d.qpos[:]=state['qpos'];d.qvel[:]=state['qvel'];mujoco.mj_forward(m,d)
    pen=d.body('vacuum_pen');origin=pen.xpos.copy();rotation=pen.xmat.reshape(3,3).copy()
    for j in range(cm.njnt):
        name=cm.joint(j).name;cd.joint(name).qpos[:]=d.joint(name).qpos
    initial=cd.qpos.copy();robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    relevant=np.isin(m.geom_bodyid,list(robot))
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    selected=['waist_yaw_joint','waist_roll_joint','waist_pitch_joint']+[
        'right_'+n+'_joint' for n in ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    ids=np.array([cm.joint(n).id for n in selected]);iq=cm.jnt_qposadr[ids]
    low=cm.jnt_range[ids,0]+.005;high=cm.jnt_range[ids,1]-.005
    rows=[];paths={}
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(SOURCE_BYTES)
    # The standing grid is an authoring input. No execution receives the
    # native pen pose or any proposed free-base teleport.
    for ci,candidate in enumerate(proposal['candidates']):
        goal=origin+rotation@candidate['wrist_in_pen_position_m']
        target_rotation=rotation@candidate['wrist_in_pen_rotation']
        for x in [5.65,5.80,5.95]:
            for y in a.base_y:
                cd.qpos[:]=initial;cd.qpos[:2]=[x,y];cd.qpos[3:7]=[1.,0.,0.,0.]
                for name,value in candidate['q'].items():cd.joint(name).qpos[0]=value
                anchor=cd.qpos[iq].copy()
                def residual(values):
                    cd.qpos[iq]=values;mujoco.mj_kinematics(cm,cd);w=cd.site('right_wrist_reference')
                    return np.r_[(w.xpos-goal)/.01,
                        Rotation.from_matrix(target_rotation@w.xmat.reshape(3,3).T).as_rotvec()/.1,
                        .0001*(values-anchor)]
                fit=least_squares(residual,np.clip(anchor,low,high),bounds=(low,high),
                    max_nfev=150,ftol=1e-9,xtol=1e-9,gtol=1e-9)
                error=residual(fit.x);pe=float(np.linalg.norm(error[:3])*.01);re=float(np.linalg.norm(error[3:6])*.1)
                for j in range(cm.njnt):
                    name=cm.joint(j).name;d.joint(name).qpos[:]=cd.joint(name).qpos
                mujoco.mj_kinematics(m,d);mujoco.mj_collision(m,d)
                violations=[]
                for index in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                    contact=d.contact[int(index)];names=[m.geom(int(g)).name for g in contact.geom]
                    sole=bool(floors.intersection(map(int,contact.geom))) and any('ankle_roll_link_collision' in n for n in names)
                    bound=.001 if sole else .00002
                    if contact.dist < -bound:
                        violations.append(dict(parts=names,penetration_m=-float(contact.dist)))
                passed=pe<.0002 and re<.005 and not violations
                row=dict(candidate=ci,base_xy_m=[x,y],wrist_position_error_m=pe,
                    wrist_rotation_error_rad=re,contact_violations=violations[:12],
                    violation_count=len(violations),passed_static_access=passed)
                rows.append(row)
                if passed:paths[str(len(rows)-1)]=d.qpos.copy()
        print(json.dumps(dict(candidate=ci,screened=len(rows),passing=len(paths))),flush=True)
    np.savez_compressed(a.output/'candidate_states.npz',**paths)
    report=dict(scope=__doc__,source_scene_sha256=sha(a.scene/'world.xml'),
        source_initial_state_sha256=sha(a.scene/'initial_state.json'),source_grasp_sha256=sha(a.grasp/'review.json'),
        source_robot_sha256=sha(a.robot),source_sha256=sha(a.output/Path(__file__).name),
        candidate_states_sha256=sha(a.output/'candidate_states.npz'),rows=rows,
        screened_poses=len(rows),passing_static_poses=len(paths),
        pen_pose_changed=False,robot_pose_changes_are_offline_only=True,
        continuous_approach_checked=False,physical_grasp_qualified=False,scene_accepted=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(screened=len(rows),passing=len(paths))),flush=True)


if __name__=='__main__':main()
