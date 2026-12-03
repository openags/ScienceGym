"""Inspect the presentation camera at recorded route states without new physics."""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--times',nargs='+',type=float,required=True);p.add_argument('--azimuth',type=float,default=25.)
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'result.json').read_text())
    assert sha(a.run/'world.xml')==c['model_sha256'] and sha(a.run/'trace.npz')==r['trace_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    with zipfile.ZipFile(a.run/'trace.npz') as archive:
        times=rows(archive,'time');indices=sorted(set(int(np.argmin(abs(times-t))) for t in a.times))
        with archive.open('qpos.npy') as stream:
            version=np.lib.format.read_magic(stream)
            if version==(1,0):shape,fortran,dtype=np.lib.format.read_array_header_1_0(stream)
            elif version==(2,0):shape,fortran,dtype=np.lib.format.read_array_header_2_0(stream)
            else:raise ValueError('Unsupported NPY version')
            assert not fortran and shape[1]==m.nq
            header=stream.tell();stride=shape[1]*dtype.itemsize;states=[]
            for i in indices:
                stream.seek(header+i*stride);states.append(np.frombuffer(stream.read(stride),dtype=dtype).copy())
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start,h,w,n=m.tex_adr[i],m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]
        pixels=m.tex_data[start:start+h*w*n].reshape(h,w,n);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    camera=mujoco.MjvCamera();camera.distance=2.5;camera.azimuth=a.azimuth;camera.elevation=-18.
    a.output.mkdir(parents=True,exist_ok=False);outputs=[]
    try:
        for i,q in zip(indices,states):
            d.qpos[:]=q;mujoco.mj_kinematics(m,d);mujoco.mj_camlight(m,d)
            camera.lookat[:]=d.body('pelvis').xpos+np.array([.12,0.,.15])
            renderer.update_scene(d,camera=camera,scene_option=option)
            name=f'overview_{times[i]:08.3f}.png';Image.fromarray(renderer.render()).save(a.output/name)
            outputs.append(dict(file=name,time_s=float(times[i]),sha256=sha(a.output/name)))
    finally:renderer.close()
    report=dict(scope=__doc__,source_world_sha256=c['model_sha256'],source_trace_sha256=r['trace_sha256'],
        source_runtime_failure=r['failure'],camera=dict(distance=2.5,azimuth=a.azimuth,elevation=-18.),
        outputs=outputs,physical_execution=False,source_failure_not_reclassified=True,complete_demo_qualified=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(frames=outputs)),flush=True)


if __name__=='__main__':main()
