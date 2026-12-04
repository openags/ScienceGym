"""Densely recheck an offline flip path with objects tied to the actual wrist.

All assignments are restricted to this private planning copy. A geometric
review, including its optional stills, is not a dynamics run or a demo video.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from screen_recorded_rim_flip import assign,pose


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['source','screen','candidate','output']:p.add_argument(key,type=Path if key!='candidate' else str)
    p.add_argument('--stills',action='store_true')
    p.add_argument('--public-inputs',type=Path,help='Evaluate an own-robot path from a public observed-lift export')
    a=p.parse_args();r=json.loads((a.screen/'review.json').read_text())
    public_path=None
    if a.public_inputs is not None:
        inputs=json.loads((a.public_inputs/'review.json').read_text());source=json.loads((a.source/'review.json').read_text())
        contract=json.loads((a.source/'contract.json').read_text())
        assert a.candidate=='public_flip' and r['passed_public_planning'] and inputs['passed']
        assert r['source_input_review_sha256']==sha(a.public_inputs/'review.json')
        assert inputs['source_contract_sha256']==sha(a.source/'contract.json')
        assert inputs['source_trace_sha256']==source['trace_sha256']
        assert r['paths_sha256']==sha(a.screen/'paths.npz')
        assert inputs['public_model_sha256']==r['public_model_sha256']==sha(inputs['public_model'])
        with np.load(a.screen/'paths.npz') as z:public_path=z['own_path'].copy()
        source_time=inputs['source_time_s'];trace_sha=source['trace_sha256'];world_sha=contract['world_sha256']
    else:
        assert r['paths_sha256']==sha(a.screen/'offline_paths.npz')
        assert next(x for x in r['rows'] if x['candidate']==a.candidate)['passed_static_path']
        with np.load(a.screen/'offline_paths.npz') as z:path=z[a.candidate].copy()
        source_time=r['source_time_s'];trace_sha=r['source_trace_sha256'];world_sha=r['source_world_sha256']
    assert world_sha==sha(a.source/'world.xml') and trace_sha==sha(a.source/'trace.npz')
    m=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));d=mujoco.MjData(m)
    with zipfile.ZipFile(a.source/'trace.npz') as z:
        original=rows(z,'samples',round(source_time/.001),round(source_time/.001)+1)[0]
    d.qpos[:]=original[1:1+m.nq];mujoco.mj_fwdPosition(m,d)
    wrist=pose(d.site('right_wrist_reference'));relative={n:np.linalg.inv(wrist)@pose(d.body(n)) for n in ['tweezer','optical_witness_white']}
    feet={s:pose(d.site(s+'_sole')) for s in ['left','right']}
    if public_path is not None:
        cm=mujoco.MjModel.from_xml_path(inputs['public_model']);cd=mujoco.MjData(cm)
        assert public_path.shape==(81,cm.nq)
        native_start=d.qpos.copy();path=[]
        for state in public_path:
            d.qpos[:]=native_start;cd.qpos[:]=state
            for j in range(cm.njnt):d.joint(cm.joint(j).name).qpos[:]=cd.joint(j).qpos
            mujoco.mj_kinematics(m,d);actual=pose(d.site('right_wrist_reference'))
            for name,offset in relative.items():assign(d,name,actual@offset)
            path.append(d.qpos.copy())
        path=np.asarray(path)
    robot={m.body('pelvis').id};tool={m.body('tweezer').id};coupon=m.body('optical_witness_white').id
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
        if int(m.body_parentid[b]) in tool:tool.add(b)
    relevant=np.isin(m.geom_bodyid,list(robot|tool|{coupon}))
    fingers={m.body('right_hand_'+n).id for n in ['thumb_2_link','index_1_link','middle_1_link']}
    imported=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    failure=None;count=0;max_foot=0.;max_attachment_shift=0.;retained=[]
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    helper=Path(__file__).with_name('screen_recorded_rim_flip.py')
    (a.output/helper.name).write_bytes(helper.read_bytes())
    for i in range(len(path)):
        for fraction in ([0.] if i==len(path)-1 else np.arange(10)/10.):
            d.qpos[:]=path[i] if i==len(path)-1 else (1-fraction)*path[i]+fraction*path[i+1]
            mujoco.mj_normalizeQuat(m,d.qpos);mujoco.mj_kinematics(m,d)
            planned=d.body('optical_witness_white').xpos.copy();actual=pose(d.site('right_wrist_reference'))
            for name,offset in relative.items():assign(d,name,actual@offset)
            mujoco.mj_fwdPosition(m,d);count+=1
            max_attachment_shift=max(max_attachment_shift,float(np.linalg.norm(d.body('optical_witness_white').xpos-planned)))
            for side,target in feet.items():max_foot=max(max_foot,float(np.linalg.norm(d.site(side+'_sole').xpos-target[:3,3])))
            bad=[]
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                ct=d.contact[int(ci)];gs=list(map(int,ct.geom));bs=set(map(int,m.geom_bodyid[gs]));names=[m.geom(g).name for g in gs]
                sole=bool(floors.intersection(gs)) and any('ankle_roll_link_collision' in n for n in names)
                grip=bool(tool.intersection(bs)) and bool(fingers.intersection(bs))
                bound=.001 if sole else .00025 if grip else .00002
                paint=coupon in bs and bool(tool.intersection(bs)) and any(n.startswith('optical_paint_coat') for n in names)
                if ct.dist < -bound or paint and ct.dist<=0.:bad.append(dict(parts=names,penetration_m=-float(ct.dist),paint_tool=paint))
            if bad:
                failure=dict(segment=i,fraction=float(fraction),contacts=bad[:12]);break
            if fraction==0.:retained.append(d.qpos.copy())
        if failure:break
    passed=failure is None and count==(len(path)-1)*10+1 and max_foot<.0005
    images=[]
    if a.stills and passed:
        m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
        for i in range(m.ntex):
            if not m.texture(i).name.startswith('lab_texture_'):continue
            start=m.tex_adr[i];h,w,c=m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
            pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
        m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
        renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
        option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0;camera=mujoco.MjvCamera()
        try:
            for index in [0,44,56,len(retained)-1]:
                d.qpos[:]=retained[index];mujoco.mj_forward(m,d)
                for view in ['overview','contact']:
                    camera.lookat[:]=d.body('pelvis').xpos+[.12,0.,.15] if view=='overview' else d.body('optical_witness_white').xpos
                    camera.distance=2.5 if view=='overview' else .55;camera.azimuth=25. if view=='overview' else 160.;camera.elevation=-18. if view=='overview' else -30.
                    renderer.update_scene(d,camera=camera,scene_option=option);name=f'planning_{index:03d}_{view}.png'
                    Image.fromarray(renderer.render()).save(a.output/name);images.append(name)
        finally:renderer.close()
    np.savez_compressed(a.output/'reviewed_key_states.npz',qpos=np.asarray(retained))
    report=dict(scope=__doc__,passed_dense_geometry=passed,failure=failure,states_checked=count,
        expected_states=(len(path)-1)*10+1,maximum_sole_position_change_m=max_foot,
        maximum_object_shift_from_actual_wrist_binding_m=max_attachment_shift,
        source_screen_sha256=sha(a.screen/'review.json'),source_trace_sha256=trace_sha,
        source_world_sha256=world_sha,source_sha256=sha(a.output/Path(__file__).name),
        transform_helper_sha256=sha(a.output/helper.name),
        candidate=a.candidate,planning_stills=images,objects_bound_to_actual_planning_wrist=True,
        public_robot_path_evaluated=public_path is not None,
        native_object_states_used_only_in_private_evaluation=True,
        loaded_grasp_and_turning_verified=False,release_checked=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not passed:raise SystemExit(1)


if __name__=='__main__':main()
