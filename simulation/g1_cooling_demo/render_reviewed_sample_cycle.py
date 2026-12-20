"""Render reviewed components or provide synchronized views for native replay.

The component CLI requires runtime, public-command and native reviews for video.
The native replay observer can also illustrate failed tasks. Its encoding status
grants no task credit. Both paths use actual states without interpolation.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import time

import mujoco
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from device_contact_scope import sha


def encoder_for(path, fps):
    executable = shutil.which('ffmpeg')
    if executable is None:
        from imageio_ffmpeg import get_ffmpeg_exe
        executable = get_ffmpeg_exe()
    return subprocess.Popen([executable,'-v','error','-f','rawvideo','-pix_fmt','rgb24',
        '-s','1280x720','-r',str(fps),'-i','-','-an','-c:v','libx264','-preset','fast',
        '-crf','21','-threads','4','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],
        stdin=subprocess.PIPE)


class NativeViews:
    """Render the left endpoint of each frame interval from a copied native state."""
    fps = 24

    def __init__(self, model, meta, renderer, encoder):
        self.data = mujoco.MjData(model)
        self.model, self.renderer, self.encoder = model, renderer, encoder
        self.steps_per_second = round(1 / meta['dt'])
        self.frames = []
        self.next_step = 0
        self.transitions = [] if 'episode_budget_steps' in meta else [
            {key:p[key] for key in ('step','segment','phase')} for p in meta['phases']]
        self.phase = -1
        self.option = mujoco.MjvOption()
        self.option.geomgroup[3] = 0
        self.option.sitegroup[:] = 0
        self.camera = mujoco.MjvCamera()
        self.hands = {side:[i for i in range(model.ngeom)
                           if model.geom(i).name.startswith(f'dex3_{side}_geom_')]
                      for side in ('left','right')}
        try:
            self.font = ImageFont.truetype('DejaVuSans.ttf', 17)
        except OSError:
            try:
                self.font = ImageFont.load_default(size=17)
            except TypeError:  # Pillow before 10.1
                self.font = ImageFont.load_default()

    def capture(self, step, snapshot, spec):
        m, d = self.model, self.data
        mujoco.mj_setState(m, d, snapshot, spec)
        mujoco.mj_fwdPosition(m, d)
        while self.phase+1 < len(self.transitions) and self.transitions[self.phase+1]['step'] <= step:
            self.phase += 1
        label = 'unlabelled'
        if self.phase >= 0:
            event = self.transitions[self.phase]
            label = f"{event['segment']} / {event['phase']}"
        pelvis = d.body('pelvis')
        front = math.degrees(math.atan2(pelvis.xmat[3],pelvis.xmat[0])) + 180
        center = pelvis.xpos + .18 * pelvis.xmat.reshape(3,3)[:,0]
        # Looking straight through a benchtop instrument hides the operator.
        views = [('Overview', center, 2.7, front+138, -28.), ('Side', center, 2.7, front-90, -18.)]
        for side, ids in self.hands.items():
            if ids:
                views.append((side.title()+' hand', d.geom_xpos[ids].mean(0), .33, front, -45.))
            else:
                views.append((side.title()+' hand unavailable', center, 2.7, front+138, -28.))
        image = Image.new('RGB', (1280,720))
        draw = ImageDraw.Draw(image)
        for i,(name,target,distance,azimuth,elevation) in enumerate(views):
            cam = self.camera
            cam.lookat[:] = target
            cam.distance,cam.azimuth,cam.elevation = distance,azimuth,elevation
            self.renderer.update_scene(d,camera=cam,scene_option=self.option)
            x,y = (i%2)*640,(i//2)*360
            image.paste(Image.fromarray(self.renderer.render()),(x,y))
            draw.text((x+12,y+10),name,font=self.font,fill='white',stroke_width=2,stroke_fill='black')
        draw.rectangle((0,688,1280,720),fill='#142535')
        draw.text((12,694),f'Simulation | G1 + dual Dex3 | {d.time:.6f} s    step {step}    {label}',
                  font=self.font,fill='white')
        self.encoder.stdin.write(image.tobytes())
        self.frames.append(step)
        # Round absolute frame times, never an accumulated fractional stride.
        self.next_step = (len(self.frames)*self.steps_per_second+self.fps//2)//self.fps


@contextmanager
def native_video(directory, model, meta, archive):
    out = Path(directory)
    out.mkdir(parents=True,exist_ok=False)
    partial = out/'synchronized.rendering.mp4'
    receipt = out/'render_receipt.json'
    info = dict(status='incomplete', simulation=True, archive=Path(archive).name, mjb_sha256=meta['mjb_sha256'],
                native_dt_s=meta['dt'], fps=NativeViews.fps, physics_interpolation=False)
    receipt.write_text(json.dumps(info)+'\n')
    try:
        with mujoco.Renderer(model,height=360,width=640,max_geom=model.ngeom+1000) as renderer:
            encoder = encoder_for(partial,NativeViews.fps)
            try:
                views = NativeViews(model,meta,renderer,encoder)
                yield views,info
                if not views.frames or views.next_step < meta['steps'] or 'terminal' not in info:
                    raise ValueError('Native video frame sequence incomplete')
                encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError('Native video encoding failed')
            finally:
                if encoder.poll() is None:
                    encoder.kill()
                    encoder.wait()
        digest = hashlib.sha256()
        with partial.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b''):
                digest.update(chunk)
        final = out/'synchronized.mp4'
        info.update(status='encoded', video=final.name, video_sha256=digest.hexdigest(),
                    steps=meta['steps'], frame_to_step=views.frames, phase_starts=views.transitions,
                    panels=['overview','side','left_hand','right_hand'], video_duration_s=len(views.frames)/views.fps,
                    simulated_duration_s=meta['steps']*meta['dt'])
        partial.rename(final)
        receipt.write_text(json.dumps(info)+'\n')
    except BaseException as error:
        info.update(status='incomplete',error=str(error)[:300])
        receipt.write_text(json.dumps(info)+'\n')
        raise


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
                encoder=encoder_for(out/(name+'.rendering.mp4'),fps)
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
