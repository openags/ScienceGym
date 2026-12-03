"""Render the source-bound apparatus candidate for review, without moving it."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha

SOURCE_BYTES=Path(__file__).read_bytes()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['candidate','review','output']:p.add_argument(n,type=Path)
    a=p.parse_args();r=json.loads((a.review/'review.json').read_text())
    assert r['passed'] and r['source_world_sha256']==sha(a.candidate/'world.xml')
    assert r['source_initial_state_sha256']==sha(a.candidate/'initial_state.json')
    m=mujoco.MjModel.from_xml_path(str(a.candidate/'world.xml'));d=mujoco.MjData(m)
    initial=json.loads((a.candidate/'initial_state.json').read_text());d.qpos[:]=initial['qpos'];d.qvel[:]=initial['qvel'];mujoco.mj_forward(m,d)
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start=int(m.tex_adr[i]);h,w,c=map(int,[m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]])
        pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    m.vis.global_.offwidth=1600;m.vis.global_.offheight=900
    camera=mujoco.MjvCamera();options=mujoco.MjvOption();options.geomgroup[3]=0;options.sitegroup[:]=0
    views=[('materials',[6.11,.65,.88],.9,0.,-45.),('pen',[6.11,.88,.858],.27,0.,-60.),
        ('unload',[6.11,-6.05,.88],.9,0.,-45.),('laboratory',[5.8,-2.5,1.05],3.,0.,-18.)]
    if any(m.body(i).name=='pen_parking_rest' for i in range(m.nbody)):
        pen=d.body('vacuum_pen');focus=pen.xpos+pen.xmat.reshape(3,3)@np.array([0.,0.,.065])
        views[:2]=[('materials',[6.25,.50,.92],1.2,0.,-40.),('pen',focus.tolist(),.42,0.,-30.)]
    a.output.mkdir(parents=True,exist_ok=False);files={};renderer=mujoco.Renderer(m,height=900,width=1600,max_geom=m.ngeom+1000)
    try:
        for name,lookat,distance,azimuth,elevation in views:
            camera.lookat[:]=lookat;camera.distance=distance;camera.azimuth=azimuth;camera.elevation=elevation
            renderer.update_scene(d,camera=camera,scene_option=options)
            Image.fromarray(renderer.render()).save(a.output/(name+'.png'));files[name+'.png']=sha(a.output/(name+'.png'))
    finally:renderer.close()
    (a.output/Path(__file__).name).write_bytes(SOURCE_BYTES)
    receipt=dict(scope=__doc__,world_sha256=r['source_world_sha256'],initial_state_sha256=r['source_initial_state_sha256'],
        independent_review_sha256=sha(a.review/'review.json'),outputs=files,source_sha256=sha(a.output/Path(__file__).name),
        geometry_changed=False,pose_changed=False,overlays=False,owner_accepted=False,complete_demo_qualified=False)
    (a.output/'render_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))


if __name__=='__main__':main()
