"""Screen torso poses that preserve both pen-operation wrists and reveal the port.

This is an author-side reach/camera check on a staged scene. Changing planning
joint positions is not a physical transition or an observed object estimate.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from tool_cameras import ToolCameras


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','output']:parser.add_argument(n,type=Path)
    a=parser.parse_args();run,out=a.run,a.output
    review=json.loads((run/'review.json').read_text())
    assert review['world_sha256']==sha(run/'world.xml') and review['trace_sha256']==sha(run/'trace.npz')
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    initial=np.load(run/'trace.npz')['initial_qpos'];d.qpos[:]=initial;mujoco.mj_forward(m,d)
    wrists={s:(d.site(s+'_wrist_reference').xpos.copy(),d.site(s+'_wrist_reference').xmat.reshape(3,3).copy()) for s in ['left','right']}
    joints=[m.joint(side+'_'+name+'_joint').id for side in ['left','right'] for name in
        ['shoulder_pitch','shoulder_roll','shoulder_yaw','elbow','wrist_roll','wrist_pitch','wrist_yaw']]
    qa=m.jnt_qposadr[joints];lo=m.jnt_range[joints,0]+.005;hi=m.jnt_range[joints,1]-.005
    robot={m.body('pelvis').id};pen={m.body('vacuum_pen').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in pen:pen.add(b)
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    relevant=np.isin(m.geom_bodyid,list(robot|pen))
    out.mkdir(parents=True,exist_ok=False);rows=[];states={};camera=ToolCameras(m)
    try:
        for pitch in [.05,-.05,-.15,-.25]:
            d.qpos[:]=initial;d.joint('waist_pitch_joint').qpos[0]=pitch
            def residual(values):
                d.qpos[qa]=values;mujoco.mj_kinematics(m,d);errors=[]
                for side,(position,rotation) in wrists.items():
                    wrist=d.site(side+'_wrist_reference')
                    errors.extend((wrist.xpos-position)/.01)
                    errors.extend(Rotation.from_matrix(rotation@wrist.xmat.reshape(3,3).T).as_rotvec()/.1)
                return np.r_[errors,.0001*(values-initial[qa])]
            solution=least_squares(residual,np.clip(initial[qa],lo,hi),bounds=(lo,hi),max_nfev=180,ftol=1e-10,xtol=1e-10,gtol=1e-10)
            error=residual(solution.x);pe=max(np.linalg.norm(error[:3]),np.linalg.norm(error[6:9]))*.01
            re=max(np.linalg.norm(error[3:6]),np.linalg.norm(error[9:12]))*.1
            mujoco.mj_fwdPosition(m,d);hits=[]
            for c in d.contact:
                if not np.any(relevant[c.geom]):continue
                names=[m.geom(int(g)).name for g in c.geom];bs=set(map(int,m.geom_bodyid[c.geom]))
                sole=any('ankle_roll_link_collision' in n for n in names) and any(n.startswith('lab_part_') for n in names)
                grip=bool(bs&pen) and bool(bs&fingers)
                if c.dist<(-.001 if sole else -.00025 if grip else -.00002):hits.append(dict(parts=names,depth_m=-float(c.dist)))
            cid=m.camera('head_rgb').id;point=d.cam_xmat[cid].reshape(3,3).T@(d.body('optical_witness_white').xpos-d.cam_xpos[cid])
            f=480/(2*np.tan(np.deg2rad(float(m.cam_fovy[cid])/2)));pixel=np.array([320+f*point[0]/-point[2],240-f*point[1]/-point[2]])
            visible=bool(point[2]<0 and np.all(pixel>[30,30]) and np.all(pixel<[610,450]))
            ok=bool(pe<.0002 and re<.005 and not hits and visible)
            row=dict(waist_pitch_rad=pitch,position_error_m=float(pe),rotation_error_rad=float(re),collisions=hits[:8],
                projected_center_pixel=pixel.tolist(),projected_inside=visible,passed_static_screen=ok)
            if ok:
                i=str(len(states));states[i]=d.qpos.copy();rgbd=camera.read(d)
                Image.fromarray(rgbd['head_rgb']).save(out/(i+'_head_rgb.png'))
                np.savez_compressed(out/(i+'_rgbd.npz'),**rgbd);row['candidate']=i
            rows.append(row);print(json.dumps(row),flush=True)
    finally:camera.close()
    np.savez_compressed(out/'candidate_states.npz',**states)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,candidates=rows,passing_candidates=len(states),source_world_sha256=sha(run/'world.xml'),
        source_trace_sha256=sha(run/'trace.npz'),code_sha256=sha(out/Path(__file__).name),
        states_sha256=sha(out/'candidate_states.npz'),image_detection_qualified=False,physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
