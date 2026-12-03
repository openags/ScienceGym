"""Render one collision-screened design pose; this is not an executed grasp."""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','screen','output']:p.add_argument(name,type=Path)
    p.add_argument('--view-screen',type=Path,help='Optionally restrict selection to the separately bound native camera frustum screen')
    a=p.parse_args();r=json.loads((a.screen/'review.json').read_text())
    assert r['source_scene_sha256']==sha(a.scene/'world.xml')
    assert r['source_initial_state_sha256']==sha(a.scene/'initial_state.json')
    assert r['candidate_states_sha256']==sha(a.screen/'candidate_states.npz')
    m=mujoco.MjModel.from_xml_path(str(a.scene/'world.xml'));d=mujoco.MjData(m)
    joints=[i for i in range(m.njnt) if m.joint(i).name.startswith(('right_shoulder','right_elbow','right_wrist','waist_'))]
    ids=m.jnt_qposadr[joints];limits=m.jnt_range[joints]
    with np.load(a.screen/'candidate_states.npz') as z:
        states={k:z[k] for k in z.files}
    view_review=None
    if a.view_screen:
        view_review=json.loads((a.view_screen/'review.json').read_text())
        assert view_review['source_scene_sha256']==r['source_scene_sha256']
        assert view_review['source_states_sha256']==r['candidate_states_sha256']
        visible={str(row['row']) for row in view_review['rows'] if row['in_declared_camera_frustum']}
        states={k:v for k,v in states.items() if k in visible}
        if not states:raise ValueError('No clear design pose places the pen center inside the declared camera frustum')
    def margin(key):
        q=states[key][ids];return float(np.min(np.minimum(q-limits[:,0],limits[:,1]-q)))
    key=max(states,key=margin);assert r['rows'][int(key)]['passed_static_access']
    d.qpos[:]=states[key];mujoco.mj_forward(m,d)
    m.mat_rgba[:,:3]=np.clip(m.mat_rgba[:,:3],0,1)**(1/2.2)
    for i in range(m.ntex):
        if not m.texture(i).name.startswith('lab_texture_'):continue
        start,h,w,c=map(int,[m.tex_adr[i],m.tex_height[i],m.tex_width[i],m.tex_nchannel[i]])
        pixels=m.tex_data[start:start+h*w*c].reshape(h,w,c);pixels[:]=pixels[::-1].copy()
    m.vis.headlight.ambient[:]=.5;m.vis.headlight.diffuse[:]=.5
    m.vis.global_.offwidth=1600;m.vis.global_.offheight=900
    pen=d.body('vacuum_pen');focus=pen.xpos+pen.xmat.reshape(3,3)@np.array([0.,0.,.09])
    overview=(focus+d.body('pelvis').xpos)/2;overview[2]=.85
    renderer=mujoco.Renderer(m,height=900,width=1600,max_geom=m.ngeom+1000)
    camera=mujoco.MjvCamera();option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    views=dict(overview=(overview,3.2,25.,-18.),grip=(focus,.40,90.,-20.))
    a.output.mkdir(parents=True,exist_ok=False);files={}
    try:
        for name,(lookat,distance,azimuth,elevation) in views.items():
            camera.lookat[:]=lookat;camera.distance=distance;camera.azimuth=azimuth;camera.elevation=elevation
            renderer.update_scene(d,camera=camera,scene_option=option)
            Image.fromarray(renderer.render()).save(a.output/(name+'.png'));files[name+'.png']=sha(a.output/(name+'.png'))
    finally:renderer.close()
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,source_scene_sha256=r['source_scene_sha256'],source_screen_sha256=sha(a.screen/'review.json'),
        candidate_states_sha256=r['candidate_states_sha256'],selected_row=int(key),minimum_arm_joint_margin_rad=margin(key),
        outputs=files,source_sha256=sha(a.output/Path(__file__).name),native_dynamic_execution=False,asset_accepted=False)
    if view_review is not None:
        report.update(view_screen_sha256=sha(a.view_screen/'review.json'),occlusion_or_perception_success_credited=False)
    (a.output/'render_receipt.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(selected_row=int(key),joint_margin_rad=margin(key))),flush=True)


if __name__=='__main__':main()
