"""Render actual frames from a complete-room support or standing diagnostic.

The standing command prefix is replayed preparation, not executed placement or
handling. No joint, object or cover pose is edited for these views.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['scene','support','output']:p.add_argument(key,type=Path)
    p.add_argument('--standing',action='store_true',help='Use the closed-loop standing trace instead of the old motor-prefix support trace')
    a=p.parse_args();scene,support,out=[getattr(a,key).resolve() for key in ['scene','support','output']]
    b=json.loads((scene/'binding.json').read_text());r=json.loads((support/'review.json').read_text())
    assert r['passed_standing_diagnostic' if a.standing else 'passed_initial_support'] and sha(scene/'world.xml')==r['world_sha256']==b['world_sha256']
    trace=support/('standing_trace.npz' if a.standing else 'support_trace.npz')
    assert sha(trace)==r['trace_sha256']
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    with np.load(trace) as z:row=z['samples'][-1]
    d.time=float(row[0]);d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:1+m.nq+m.nv]
    mujoco.mj_forward(m,d)
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start=m.tex_adr[i];h,w,c=m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
        pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    pelvis=d.body('pelvis').xpos.copy();cap=d.body('pike_reference_cap').xpos.copy()
    coupon=d.body('optical_witness_white').xpos.copy()
    views=dict(room=dict(lookat=(pelvis+[.12,0,.15]).tolist(),distance=2.5,azimuth=135.,elevation=-18.),
        materials=dict(lookat=coupon.tolist(),distance=.23,azimuth=130.,elevation=-50.),
        protected_reference=dict(lookat=(cap+[0,0,.025]).tolist(),distance=.25,azimuth=135.,elevation=-45.))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0;outputs={}
    for name,view in views.items():
        camera=mujoco.MjvCamera()
        for key,value in view.items():
            if key=='lookat':camera.lookat[:]=value
            else:setattr(camera,key,value)
        renderer.update_scene(d,camera=camera,scene_option=option)
        path=out/(name+'.png');Image.fromarray(renderer.render()).save(path);outputs[path.name]=sha(path)
    renderer.close()
    report=dict(scope=__doc__,world_sha256=b['world_sha256'],support_review_sha256=sha(support/'review.json'),
        support_trace_sha256=r['trace_sha256'],frame_time_s=float(d.time),camera_views=views,
        object_or_joint_pose_modified=False,source_sha256=sha(__file__),outputs=outputs,
        closed_loop_standing_frame=a.standing,
        qualified_robot_handling=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(outputs=list(outputs),frame_time_s=d.time)))


if __name__=='__main__':main()
