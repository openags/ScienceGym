"""Inspect recorded specimen approach geometry after a failed attempt.

Private poststate geometry and diagnostic images only; no controller inputs,
native-history replay, or successful manipulation are claimed.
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


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--times',nargs='+',type=float,required=True);a=p.parse_args()
    run=a.run.resolve();out=a.output.resolve();c=json.loads((run/'contract.json').read_text())
    r=json.loads((run/'review.json').read_text());assert sha(run/'trace.npz')==r['trace_sha256']
    assert sha(run/'world.xml')==c['world_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    coupon=m.body('optical_witness_white').id;copper=m.geom('optical_copper_witness').id
    tips=[m.geom(side+'_steel_arm_22').id for side in ['negative','positive']]
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0.,1.)**(1/2.2)
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    renderer=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    out.mkdir(exist_ok=False);records=[];outputs={}
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive:
            for now in a.times:
                row=rows(archive,'samples',round(now/.001),round(now/.001)+1)[0]
                d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];mujoco.mj_forward(m,d)
                normal=d.xmat[coupon].reshape(3,3)[:,2]
                contacts=[]
                for ci in np.flatnonzero(np.any(m.geom_bodyid[d.contact.geom]==coupon,axis=1)):
                    contact=d.contact[int(ci)]
                    contacts.append(dict(parts=[m.geom(int(g)).name for g in contact.geom],
                        depth_m=-float(contact.dist),position_m=contact.pos.tolist()))
                bounds={}
                for gid in [copper,*tips]:
                    mesh=int(m.geom_dataid[gid]);vertices=m.mesh_vert[m.mesh_vertadr[mesh]:m.mesh_vertadr[mesh]+m.mesh_vertnum[mesh]]
                    world=vertices@d.geom_xmat[gid].reshape(3,3).T+d.geom_xpos[gid]
                    bounds[m.geom(gid).name]=[world.min(axis=0).tolist(),world.max(axis=0).tolist()]
                records.append(dict(time_s=float(row[0]),specimen_position_m=d.xpos[coupon].tolist(),
                    specimen_tilt_degrees=float(np.rad2deg(np.arccos(np.clip(normal[2],-1,1)))),
                    bounds_m=bounds,contacts=contacts))
                for azimuth in [70.,250.]:
                    camera=mujoco.MjvCamera();camera.lookat[:]=d.xpos[coupon]+[0.,0.,.001]
                    camera.distance=.12;camera.azimuth=azimuth;camera.elevation=-12.
                    renderer.update_scene(d,camera=camera,scene_option=option)
                    name=f'approach_{now:07.3f}_{azimuth:03.0f}.png';Image.fromarray(renderer.render()).save(out/name)
                    outputs[name]=sha(out/name)
    finally:renderer.close()
    report=dict(scope=__doc__,source_trace_sha256=r['trace_sha256'],source_world_sha256=c['world_sha256'],
        source_sha256=sha(__file__),records=records,outputs=outputs,private_geometry_sent_to_controller=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(output=str(out),frames=len(outputs))))


if __name__=='__main__':main()
