"""Render a recorded sample cycle in the original full room without overlays.

Videos require runtime, public-command replay and independent native replay.
A runtime-only preview produces stills with its qualification recorded in the
receipt. Every frame uses one recorded state; no physical interpolation occurs.
"""
import argparse
import json
import math
from pathlib import Path
import subprocess
import time

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha


def main():
    source=Path(__file__).read_bytes()
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','controller','output']:p.add_argument(name,type=Path)
    p.add_argument('--wait',action='store_true');p.add_argument('--runtime-preview',action='store_true')
    p.add_argument('--overview-azimuth',type=float,default=25.)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    (out/Path(__file__).name).write_bytes(source)
    status=dict(status='waiting_for_reviews',run=str(run),complete_demo_qualified=False)
    def save():(out/'pipeline.json').write_text(json.dumps(status,indent=2)+'\n')
    save();physical=run/'physical_review.json'
    while a.wait and not physical.exists():time.sleep(5.)
    r=json.loads((run/'review.json').read_text());c=json.loads((run/'contract.json').read_text())
    controller=json.loads(a.controller.read_text());native=None
    assert r['passed_runtime_diagnostic'] and controller['passed']
    assert c['world_sha256']==sha(run/'world.xml') and r['contract_sha256']==sha(run/'contract.json')
    assert controller['source_trace_sha256']==r['trace_sha256']==sha(run/'trace.npz')
    assert controller['source_review_sha256']==sha(run/'review.json')
    if not a.runtime_preview:
        native=json.loads(physical.read_text())
        if not native['passed']:
            status.update(status='not_rendered_native_review_failed');save();return
        assert native['source_trace_sha256']==r['trace_sha256']
        assert native['source_review_sha256']==sha(run/'review.json')
        assert native['source_contract_sha256']==sha(run/'contract.json')
    status['status']='rendering';save()
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    with np.load(run/'trace.npz') as z:samples=z['samples'].copy()
    d.qpos[:]=samples[0,1:1+m.nq];mujoco.mj_kinematics(m,d);mujoco.mj_camlight(m,d)
    focus=d.body('optical_witness_white').xpos.copy();robot=d.body('pelvis').xpos.copy()
    center=(focus+robot)/2.;center[2]=.85
    views=dict(overview=dict(lookat=center.tolist(),distance=2.5,azimuth=a.overview_azimuth,elevation=-18.),
        contact=dict(lookat=(focus+[0.,0.,.005]).tolist(),distance=.17,azimuth=135.,elevation=-40.))
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0.,1.)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start,h,w,channels=m.tex_adr[i],m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
        pixels=m.tex_data[start:start+h*w*channels].reshape(h,w,channels);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    fps=24;duration=float(r['simulated_seconds']);count=math.ceil(duration*fps)
    indices={};outputs={};poster_times=[0.,32.5,36.,duration]
    try:
        for name,view in views.items():
            camera=mujoco.MjvCamera()
            for key,value in view.items():
                if key=='lookat':camera.lookat[:]=value
                else:setattr(camera,key,value)
            posters={min(count-1,round(t*fps)) for t in poster_times}
            selected=sorted(posters) if a.runtime_preview else range(count);encoder=None;mapping=[]
            if not a.runtime_preview:
                encoder=subprocess.Popen(['ffmpeg','-v','error','-f','rawvideo','-pix_fmt','rgb24',
                    '-s','1280x720','-r',str(fps),'-i','-','-an','-c:v','libx264','-preset','fast',
                    '-crf','21','-threads','4','-pix_fmt','yuv420p','-movflags','+faststart',str(out/(name+'.rendering.mp4'))],stdin=subprocess.PIPE)
            try:
                for f in selected:
                    requested=duration if f==count-1 else f/fps
                    i=min(int(np.searchsorted(samples[:,0],requested)),len(samples)-1);mapping.append(i);row=samples[i]
                    d.time=row[0];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
                    if m.nflex or m.ntendon:mujoco.mj_forward(m,d)
                    else:mujoco.mj_kinematics(m,d);mujoco.mj_camlight(m,d)
                    renderer.update_scene(d,camera=camera,scene_option=option);pixels=renderer.render().copy()
                    if encoder:encoder.stdin.write(pixels.tobytes())
                    if f in posters:
                        path=out/(name+f'_{f:04d}.png');Image.fromarray(pixels).save(path);outputs[path.name]=sha(path)
                    if f%240==0:print(json.dumps(dict(view=name,frame=f,total=count)),flush=True)
                if encoder:
                    encoder.stdin.close()
                    if encoder.wait()!=0:raise RuntimeError('Video encoding failed')
                    (out/(name+'.rendering.mp4')).rename(out/(name+'.mp4'));outputs[name+'.mp4']=sha(out/(name+'.mp4'))
            finally:
                if encoder and encoder.poll() is None:encoder.kill();encoder.wait()
            indices[name]=mapping
    finally:renderer.close()
    receipt=dict(scope=__doc__,source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_trace_sha256=r['trace_sha256'],world_sha256=c['world_sha256'],controller_review_sha256=sha(a.controller),
        native_review_sha256=None if native is None else sha(physical),renderer_sha256=sha(out/Path(__file__).name),
        runtime_only_preview=a.runtime_preview,independent_native_review_passed=native is not None,
        camera_views=views,frame_to_trace_index=indices,outputs=outputs,fps=fps,recorded_duration_s=duration,
        video_duration_s=None if a.runtime_preview else count/fps,physics_interpolation=False,overlays=False,
        original_complete_room=True,complete_demo_qualified=False)
    (out/'render_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    status.update(status='runtime_preview_complete' if a.runtime_preview else 'verified_component_video_complete',
        render_receipt_sha256=sha(out/'render_receipt.json'));save()


if __name__=='__main__':main()
