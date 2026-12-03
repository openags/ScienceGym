"""Render a review-only carrier and test its two passive support conditions.

Component initializations do not credit robot loading, clamping, transport,
installation, or any complete task. The prepared demo scene remains unchanged.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
import trimesh
from scipy.spatial.transform import Rotation

from build_tool_station import numbers
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('candidate',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    source=a.candidate.resolve();out=a.output.resolve();c=json.loads((source/'candidate.json').read_text())
    assert c['world_sha256']==sha(source/'world.xml') and not c['selected_for_demo']
    out.mkdir(parents=True,exist_ok=False)
    full=mujoco.MjModel.from_xml_path(str(source/'world.xml'));fd=mujoco.MjData(full)
    fd.qpos[:]=json.loads((source/'initial_state.json').read_text())['qpos'];mujoco.mj_forward(full,fd)
    original=ET.parse(source/'world.xml');root=ET.Element('mujoco',model='coupon_carrier_passive_support_candidate')
    for tag in ['compiler','option','default','asset']:
        node=original.find(tag)
        if node is not None:root.append(deepcopy(node))
    root.find('option').set('timestep','.0002')
    world=ET.SubElement(root,'worldbody')
    for name in ['optical_witness_white','coupon_carrier_protective_rest','installed_pike_panel_source_frame']:
        node=deepcopy(original.find(".//body[@name='"+name+"']"));assert node is not None
        if name=='installed_pike_panel_source_frame':
            node.set('pos',numbers(fd.body(name).xpos));node.set('quat',numbers(Rotation.from_matrix(fd.body(name).xmat.reshape(3,3)).as_quat(scalar_first=True)))
        world.append(node)
    gid=full.geom('lab_part_429').id
    # Compiled mesh geom poses already contain the mesh's principal transform.
    # Export actual world vertices once; assigning that pose to the original
    # uncentred OBJ would otherwise apply the mesh transform a second time.
    mid=int(full.geom_dataid[gid]);va=full.mesh_vertadr[mid];fa=full.mesh_faceadr[mid]
    mesh=trimesh.Trimesh(vertices=full.mesh_vert[va:va+full.mesh_vertnum[mid]],
        faces=full.mesh_face[fa:fa+full.mesh_facenum[mid]],process=False)
    mesh.vertices=mesh.vertices@fd.geom_xmat[gid].reshape(3,3).T+fd.geom_xpos[gid]
    file=out/'component_worktop.obj';mesh.export(file)
    ET.SubElement(root.find('asset'),'mesh',name='component_worktop',file=str(file))
    bench=deepcopy(original.find(".//geom[@name='lab_part_429']"))
    for key in ['pos','quat','euler','axisangle']:bench.attrib.pop(key,None)
    bench.set('mesh','component_worktop');world.append(bench)
    geoms={g.get('name') for g in world.iter('geom')};contact=ET.SubElement(root,'contact')
    for node in original.findall('contact/pair'):
        if node.get('geom1') in geoms and node.get('geom2') in geoms:contact.append(deepcopy(node))
    ET.indent(root);ET.ElementTree(root).write(out/'component.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'component.xml'));results=[]
    for placement in ['protective_rest','measurement_port']:
        d=mujoco.MjData(m)
        for j in range(m.njnt):d.joint(m.joint(j).name).qpos[:]=fd.joint(m.joint(j).name).qpos
        mujoco.mj_forward(m,d);audit=NativeMountAudit(m)
        if placement=='measurement_port':
            panel=d.body('installed_pike_panel_source_frame');R=panel.xmat.reshape(3,3)
            point=panel.xpos+R@np.r_[audit.center_xy,audit.plane+.00001]-R@audit.candidates['optical_witness_white']['point']
            d.joint('optical_witness_white_free').qpos[:]=np.r_[point,Rotation.from_matrix(R).as_quat(scalar_first=True)]
            mujoco.mj_forward(m,d)
        start=d.body('optical_witness_white').xpos.copy();coupon=m.body('optical_witness_white').id
        rest=m.body('coupon_carrier_protective_rest').id;maxdepth=0.;bad=[];samples=[];mount_tail=[];loads=[]
        awake=mujoco.MjData(m);sleep_support_recomputed=False
        for step in range(10000):
            mujoco.mj_step(m,d);load=0.
            evaluated=d
            tree=m.body_treeid[coupon]
            if tree>=0 and d.tree_asleep[tree]>=0:
                awake.qpos[:]=d.qpos;awake.qvel[:]=d.qvel;awake.time=d.time
                mujoco.mj_forward(m,awake);evaluated=awake;sleep_support_recomputed=True
            for i,ct in enumerate(evaluated.contact):
                gs=list(map(int,ct.geom));bs=list(map(int,m.geom_bodyid[gs]))
                if coupon not in bs:continue
                maxdepth=max(maxdepth,-float(ct.dist));force=np.zeros(6);mujoco.mj_contactForce(m,evaluated,i,force)
                side=bs.index(coupon);other=gs[1-side];own=gs[side]
                if ct.dist<-.00002:bad.append(dict(time_s=float(d.time),parts=[m.geom(g).name for g in gs],depth_m=-float(ct.dist)))
                if placement=='protective_rest':
                    if bs[1-side]!=rest and force[0]>1e-6:bad.append(dict(time_s=float(d.time),foreign_support=m.geom(other).name))
                    if 'optical_paint' in m.geom(own).name and force[0]>1e-6:bad.append(dict(time_s=float(d.time),coating_touched_protective_rest=True))
                load+=(1 if side else -1)*float((ct.frame.reshape(3,3).T@force[:3])[2])
            if step%5==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
            if step%25==0:
                mount=audit.observe(d)
                if d.time>1.:mount_tail.append(mount.valid and mount.object_id=='optical_witness_white')
            if d.time>1.9:loads.append(load)
            if bad or np.any(d.warning.number):break
        drift=float(np.linalg.norm(d.body(coupon).xpos-start));weight=float(m.body_mass[coupon]*9.81)
        checks=dict(duration=d.time>=2.-1e-9,contact_bounds=not bad,position_retained=drift<.0005,
            physically_supported=bool(loads) and abs(np.mean(loads)-weight)<.1*weight,
            mounted=bool(mount_tail) and all(mount_tail) if placement=='measurement_port' else True,
            no_applied_force=not np.any(d.qfrc_applied) and not np.any(d.xfrc_applied),no_warning=not np.any(d.warning.number))
        file=out/(placement+'_trace.npz');np.savez_compressed(file,samples=np.array(samples))
        results.append(dict(placement=placement,checks={k:bool(v) for k,v in checks.items()},passed=all(checks.values()),
            maximum_penetration_m=maxdepth,position_drift_m=drift,mean_support_n=float(np.mean(loads)) if loads else None,
            expected_weight_n=weight,trace_sha256=sha(file),failures=bad[:12],
            sleeping_support_recomputed_in_private_data=sleep_support_recomputed))
    # Original full-room render, at authored candidate initial conditions.
    renderer=mujoco.Renderer(full,height=720,width=1280,max_geom=full.ngeom+1000)
    full.vis.headlight.ambient[:]=.4;full.vis.headlight.diffuse[:]=.8
    option=mujoco.MjvOption();option.geomgroup[3]=0;option.sitegroup[:]=0
    center=fd.body('optical_witness_white').xpos.copy()
    for name,distance,elevation,azimuth in [('materials_fixture',.18,-45,180),('materials_station',2.,-22,180)]:
        camera=mujoco.MjvCamera();camera.lookat[:]=center;camera.distance=distance;camera.elevation=elevation;camera.azimuth=azimuth
        renderer.update_scene(fd,camera=camera,scene_option=option)
        from PIL import Image
        Image.fromarray(renderer.render()).save(out/(name+'.png'))
    renderer.close()
    report=dict(scope=__doc__,candidate_sha256=sha(source/'candidate.json'),component_sha256=sha(out/'component.xml'),
        trials=results,passed_passive_support=all(r['passed'] for r in results),prepared_assembly_only=True,
        selected_for_demo=False,owner_accepted=False,qualified_robot_manipulation=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    print(json.dumps(report),flush=True)


if __name__=='__main__':main()
