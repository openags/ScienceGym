"""Offline contact diagnosis of recorded native states; never an actor input."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','output']:p.add_argument(n,type=Path)
    p.add_argument('--times',type=float,nargs='+',required=True)
    p.add_argument('--component',action='store_true')
    a=p.parse_args();m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    file=a.run/('component_trace.npz' if a.component else 'trace.npz')
    with np.load(file) as z:
        samples=z['samples'];controls=z['motor_controls']
        external=z['external_wrist_generalized_forces'] if a.component else None
    a.output.mkdir(parents=True,exist_ok=False);report=[]
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    m.vis.headlight.ambient[:]=.6;m.vis.headlight.diffuse[:]=.4
    # Diagnostic camera allocation only; old hand fixtures use a 640px buffer.
    m.vis.global_.offwidth=max(1280,m.vis.global_.offwidth)
    m.vis.global_.offheight=max(720,m.vis.global_.offheight)
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    camera=mujoco.MjvCamera();camera.distance=.10;camera.azimuth=90;camera.elevation=-3
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    try:
        for t in a.times:
            row=samples[np.argmin(abs(samples[:,0]-t))];step=max(0,min(len(controls)-1,round(row[0]/m.opt.timestep)-1))
            d.time=row[0];d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:1+m.nq+m.nv];d.ctrl[:]=controls[step]
            if external is not None:
                va=m.joint('probe_wrist_free').dofadr[0];d.qfrc_applied[va:va+6]=external[step]
            mujoco.mj_forward(m,d);sample=d.body('optical_witness_white');contacts=[];tips={}
            for i,c in enumerate(d.contact):
                if sample.id not in m.geom_bodyid[c.geom]:continue
                f=np.zeros(6);mujoco.mj_contactForce(m,d,i,f)
                contacts.append(dict(parts=[m.geom(int(g)).name for g in c.geom],force_n=f.tolist(),
                    position_m=c.pos.tolist(),frame=c.frame.tolist(),depth_m=-float(c.dist)))
            for side in ['negative','positive']:
                g=m.geom(side+'_steel_arm_22');mid=g.dataid[0]
                v=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
                world=v@d.geom(g.id).xmat.reshape(3,3).T+d.geom(g.id).xpos
                local=(world-sample.xpos)@sample.xmat.reshape(3,3)
                tips[side]=dict(sample_frame_min_mm=(local.min(0)*1000).tolist(),sample_frame_max_mm=(local.max(0)*1000).tolist())
            camera.lookat[:]=sample.xpos;renderer.update_scene(d,camera=camera,scene_option=option)
            name=f'{t:g}.png';Image.fromarray(renderer.render()).save(a.output/name)
            report.append(dict(time_s=float(row[0]),sample_position_m=sample.xpos.copy().tolist(),
                sample_normal=sample.xmat.reshape(3,3)[:,2].tolist(),contacts=contacts,tips=tips,image=name))
    finally:renderer.close()
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,source_world_sha256=sha(a.run/'world.xml'),source_trace_sha256=sha(file),
        rows=report,physical_replay=False,qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    for r in report:
        print(json.dumps(dict(time_s=r['time_s'],sample_position_m=r['sample_position_m'],
            tool_contacts=[dict(parts=c['parts'],normal_n=c['force_n'][0],depth_m=c['depth_m']) for c in r['contacts'] if any('steel' in n for n in c['parts'])])),flush=True)


if __name__=='__main__':main()
