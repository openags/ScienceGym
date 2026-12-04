"""Render source-bound review stills of the new tool in the original room.

These are authored initial-state stills, not executed robot manipulation.
Private poses select review cameras only and are never passed to controllers.
"""
import argparse,json
from pathlib import Path
import mujoco
import numpy as np
from PIL import Image
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('station',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    c=json.loads((a.station/'contract.json').read_text());assert sha(a.station/'world.xml')==c['plant_sha256']
    m=mujoco.MjModel.from_xml_path(str(a.station/'world.xml'));d=mujoco.MjData(m);d.qpos[:]=c['initial_qpos'];d.qvel[:]=c['initial_qvel'];mujoco.mj_forward(m,d)
    # Match the existing review-video presentation. Sensor rendering and the
    # saved physical model remain unchanged.
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start=int(m.tex_adr[i]);h,w,n=map(int,[m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]])
        pixels=m.tex_data[start:start+h*w*n].reshape(h,w,n);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    options=mujoco.MjvOption();options.geomgroup[3]=0;options.sitegroup[:]=0
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    tool=d.body('tweezer');R=tool.xmat.reshape(3,3);center=tool.xpos+R@np.array([-.06,0.,0.]);tip=tool.xpos+R@np.array([-.115,0.,0.])
    shots=[('workstation',(d.body('pelvis').xpos+center)/2,2.4,-25,130),('tool',center,.26,-55,135),('tips',tip,.075,-40,110)]
    renderer=mujoco.Renderer(m,height=720,width=1280);records=[]
    try:
        for name,lookat,distance,elevation,azimuth in shots:
            cam=mujoco.MjvCamera();cam.lookat[:]=lookat;cam.distance=distance;cam.elevation=elevation;cam.azimuth=azimuth
            renderer.update_scene(d,camera=cam,scene_option=options);Image.fromarray(renderer.render()).save(a.output/(name+'.png'))
            records.append(dict(file=name+'.png',sha256=sha(a.output/(name+'.png')),lookat=lookat.tolist(),distance_m=distance,elevation=elevation,azimuth=azimuth))
    finally:renderer.close()
    report=dict(scope=__doc__,source_world_sha256=sha(a.station/'world.xml'),source_contract_sha256=sha(a.station/'contract.json'),source_sha256=sha(a.output/Path(__file__).name),outputs=records,
        presentation_adjustments=['Material gamma','GLTF texture origin','Headlight ambient/diffuse 0.5'],
        geometry_changed=False,pose_changed=False,executed_manipulation=False,owner_accepted=False)
    (a.output/'render_receipt.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(dict(images=[r['file'] for r in records])))


if __name__=='__main__':main()
