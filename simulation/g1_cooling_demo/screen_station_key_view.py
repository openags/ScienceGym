"""Check native camera visibility and key reach at a declared fixed station.

Only rendering and private collision screening load the full laboratory. The
key planner receives own-robot kinematics, native RGB-D and an unposed housing
prior. These authored starting poses grant no navigation or operation credit.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from dex3_ftir_hand import POINTING
from dex3_ftir_planning import ObservedKeyApproach
from ftir_vision import KeyRowObservation
from sensor_rendering import depth_renderer

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'dex3_ftir_planning.py','dex3_ftir_hand.py','ftir_hand.py',
    'ftir_vision.py','ftir_exterior_prior.py','source_proximity.py','joint_rrt.py',
    'robot_source_meshes.py','tool_approach_planning.py','sensor_rendering.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','key_run','prior','output']:p.add_argument(n,type=Path)
    p.add_argument('--base-xy',nargs=2,type=float)
    p.add_argument('--root-yaw',type=float,default=0.,help='Declared yaw for an authored station, never a terminal-run correction')
    p.add_argument('--terminal-run',type=Path,help='Inspect the actual recorded terminal pose of a completed station route')
    p.add_argument('--waist-yaw',nargs='+',type=float)
    p.add_argument('--labels',nargs='+',choices=KeyRowObservation.labels,default=['BACKGROUND','OK / ENTER','SAMPLE'])
    p.add_argument('--refine-ik',action='store_true')
    a=p.parse_args();scene,source,prior,out=[getattr(a,n).resolve() for n in ['scene','key_run','prior','output']]
    b=json.loads((scene/'binding.json').read_text());assert b['world_sha256']==sha(scene/'world.xml')
    assert not b['collision_plugins']
    setup=json.loads((source/'policy_source/robot_setup.json').read_text())
    model=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));data=mujoco.MjData(model)
    cm=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'));cd=mujoco.MjData(cm)
    state=json.loads((scene/'initial_state.json').read_text())
    data.qpos[:]=state['qpos'];data.qvel[:]=state['qvel']
    if (a.base_xy is None)==(a.terminal_run is None):raise ValueError('Specify one authored station or recorded terminal run')
    terminal=None
    if a.terminal_run:
        if a.root_yaw!=0.:raise ValueError('A recorded terminal root orientation must remain unchanged')
        run=a.terminal_run.resolve();record=json.loads((run/'review.json').read_text())
        c=json.loads((run/'contract.json').read_text())
        assert record['passed_development_diagnostic'] and record['trace_sha256']==sha(run/'trace.npz')
        assert c['world_sha256']==sha(run/'world.xml')
        previous=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
        samples=np.load(run/'trace.npz')['samples'];last=samples[-1]
        for j in range(previous.njnt):
            name=previous.joint(j).name;width=7 if previous.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
            start=1+previous.jnt_qposadr[j];data.joint(name).qpos[:]=last[start:start+width]
        terminal=dict(source_review_sha256=sha(run/'review.json'),source_trace_sha256=sha(run/'trace.npz'),
                      source_world_sha256=sha(run/'world.xml'),recorded_time_s=float(last[0]),
                      source_terminal_pose_preserved=a.waist_yaw is None)
    else:
        data.qpos[:7]=setup['root_qpos'];data.qpos[:2]=a.base_xy
        data.qpos[3:7]=[np.cos(a.root_yaw/2),0.,0.,np.sin(a.root_yaw/2)]
        for n,v in setup['joints'].items():data.joint(n).qpos[0]=v
    waist_yaws=a.waist_yaw if a.waist_yaw is not None else [float(data.joint('waist_yaw_joint').qpos[0])] if terminal else [0.,-.3,.3]
    initial=data.qpos.copy()
    robot={model.body('pelvis').id}
    for b in range(model.nbody):
        if int(model.body_parentid[b]) in robot:robot.add(b)
    robot_geom=np.isin(model.geom_bodyid,list(robot))
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={model.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    out.mkdir(parents=True,exist_ok=False)
    for n,contents in SOURCE_BYTES.items():(out/n).write_bytes(contents)
    color=mujoco.Renderer(model,height=360,width=640,max_geom=model.ngeom+1000)
    depth=depth_renderer(model,360,640);option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    rows=[]
    try:
        for i,yaw in enumerate(waist_yaws):
            data.qpos[:]=initial;data.joint('waist_yaw_joint').qpos[0]=yaw;mujoco.mj_forward(model,data)
            hits=[]
            for ci in np.flatnonzero(np.any(robot_geom[data.contact.geom],axis=1)):
                c=data.contact[int(ci)];names=[model.geom(int(g)).name for g in c.geom]
                # Initial screening only. Executed runs use the full source-floor audit.
                sole=any('ankle_roll_link_collision' in n for n in names) and bool(floors.intersection(map(int,c.geom)))
                if c.dist<(-.001 if sole else -.00002):hits.append(dict(parts=names,depth_m=-float(c.dist)))
            for j in range(cm.njnt):cd.joint(j).qpos[:]=data.joint(cm.joint(j).name).qpos
            mujoco.mj_forward(cm,cd)
            color.update_scene(data,camera='head_rgb',scene_option=option);rgb=color.render().copy()
            depth.update_scene(data,camera='head_depth',scene_option=option);z=depth.render().copy()
            frame=out/f'frame_{i:02d}.npz';np.savez_compressed(frame,authored_qpos=data.qpos.copy(),rgb=rgb,depth=z)
            Image.fromarray(rgb).save(out/f'frame_{i:02d}.png')
            detected=KeyRowObservation(cm,cd).observe(rgb,z)
            row=dict(candidate=i,waist_yaw_rad=yaw,initial_collisions=hits,observation=detected,
                frame_sha256=sha(frame),plans={})
            if not hits and detected and detected['accepted']:
                for label in a.labels:
                    # Each label needs its own intact observed surface before
                    # splitting the intended contact patch.
                    planner=ObservedKeyApproach(cm,cd,z,hand_q={n:float(cd.joint(n).qpos[0]) for n in POINTING},
                        exterior_prior=prior,housing_clearance=setup['housing_clearance_m'],plan_waist=True,refine_ik=a.refine_ik)
                    row['plans'][label]=planner.build(detected,label,press_depth=setup['press_depth_m'])
            row['passed_geometry']=not hits and all(row['plans'].get(l,{}).get('planned',False) for l in a.labels)
            rows.append(row)
            print(json.dumps(dict(candidate=i,observed=bool(detected and detected['accepted']),
                collisions=len(hits),plans={l:r['planned'] for l,r in row['plans'].items()})),flush=True)
    finally:color.close();depth.close()
    report=dict(scope=__doc__,rows=rows,passed_candidates=sum(r['passed_geometry'] for r in rows),
        base_xy_m=a.base_xy,world_sha256=sha(scene/'world.xml'),source_setup_sha256=sha(source/'policy_source/robot_setup.json'),
        robot_model_sha256=sha(source/'controller_model/world.xml'),prior_sha256=sha(prior),
        source_sha256={n:sha(out/n) for n in MODULES},qualified_robot_operation=False)
    report['terminal_run_inspection']=terminal
    report['authored_root_yaw_rad']=None if terminal else a.root_yaw
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
