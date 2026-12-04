"""Passive paint-down staging on two unmodified ordinary microscope slides.

Only existing 75 x 25 x 1 mm slide geometry is duplicated. Both slides and the
unchanged bare coupon remain free bodies. The spaced slides support the bare
copper rim while leaving paint and a lower-jaw exit clear. The proposed staging
step is inferred, not paper-reported, accepted scene setup or robot execution.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from build_tool_station import absolve_assets
from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['source','output']:parser.add_argument(n,type=Path)
    args=parser.parse_args();source,out=[getattr(args,n).resolve() for n in ['source','output']]
    r=json.loads((source/'review.json').read_text());assert r['world_sha256']==sha(source/'world.xml')
    xml=ET.parse(source/'world.xml').getroot();absolve_assets(xml,source/'world.xml')
    world=xml.find('worldbody');original=world.find("body[@name='ordinary_glass_slide']");world.remove(original)
    for side in ['left','right']:
        body=deepcopy(original);body.set('name','slide_'+side);body.find('freejoint').set('name','slide_'+side+'_free')
        body.find('geom').set('name','slide_'+side+'_surface');world.append(body)
    envelope=world.find("geom[@name='lower_tip_envelope']");world.remove(envelope)
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    assert m.nq==21 and m.nu==m.neq==m.nmocap==0
    coupon=m.body('optical_witness_white').id;cq=d.joint('optical_witness_white_free')
    cq.qpos[:]=[0,0,0,1,0,0,0];mujoco.mj_forward(m,d)
    copper=[];paint=[]
    for g in np.flatnonzero(m.geom_bodyid==coupon):
        mid=int(m.geom_dataid[g]);adr=int(m.mesh_vertadr[mid]);count=int(m.mesh_vertnum[mid])
        points=m.mesh_vert[adr:adr+count]@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]
        (paint if 'paint' in m.geom(int(g)).name else copper).append(points)
    copper=np.vstack(copper);paint=np.vstack(paint);bottom=float(copper[:,2].min())
    assert float(paint[:,2].min())<bottom
    traces={};rows=[];force=np.zeros(6)
    for gap in [.022,.023,.0235,.024]:
        for offset in [0.,-.0005,.0005]:
            mujoco.mj_resetData(m,d)
            for side,sign in [('left',-1.),('right',1.)]:
                d.joint('slide_'+side+'_free').qpos[:]=[sign*(gap/2+.0125),0.,.0005,1.,0.,0.,0.]
            cq=d.joint('optical_witness_white_free');cq.qpos[:]=[offset,0.,.001+.00001-bottom,1.,0.,0.,0.]
            mujoco.mj_forward(m,d);initial=d.qpos.copy();maximum=0.;paint_touched=False;states=[];tail=[]
            for step in range(2000):
                mujoco.mj_step(m,d)
                for ci,c in enumerate(d.contact):
                    if coupon not in m.geom_bodyid[c.geom]:continue
                    maximum=max(maximum,-float(c.dist))
                    if any('paint' in m.geom(int(g)).name for g in c.geom) and c.dist<=0.:paint_touched=True
                if step%10==0:states.append(np.r_[d.time,d.qpos,d.qvel])
                if d.time>.75:tail.append(float(np.linalg.norm(cq.qvel[:3])))
            coupon_qa=int(m.joint('optical_witness_white_free').qposadr[0])
            position_error=float(np.linalg.norm(cq.qpos[:3]-initial[coupon_qa:coupon_qa+3]))
            tilt=2*float(np.arccos(np.clip(abs(cq.qpos[3]),-1.,1.)))
            support_forces={m.body('slide_'+side).id:0. for side in ['left','right']}
            for ci,c in enumerate(d.contact):
                bs=set(map(int,m.geom_bodyid[c.geom]))
                if coupon in bs:
                    mujoco.mj_contactForce(m,d,ci,force)
                    for b in support_forces.keys()&bs:support_forces[b]+=max(0.,float(force[0]))
            slide_error=max(float(np.linalg.norm(d.joint('slide_'+side+'_free').qpos[:3]-initial[m.joint('slide_'+side+'_free').qposadr[0]:m.joint('slide_'+side+'_free').qposadr[0]+3])) for side in ['left','right'])
            # A conservative existing jaw envelope can withdraw along Y
            # between the slides. Full source-tool mesh checks remain required.
            jaw_width=.00635;jaw_height=.0005966;rim_contact_z=float(cq.qpos[2])+bottom
            jaw_floor_gap=rim_contact_z-jaw_height-.00005
            checks=dict(no_paint_contact=not paint_touched,contact_bound=maximum<=.00002,
                coupon_stable=position_error<.00025,slides_stable=slide_error<.00025,
                settled=bool(tail) and max(tail)<.005,orientation_stable=tilt<np.pi/180,
                both_slides_support=min(support_forces.values())>.001,lower_jaw_floor_clear=jaw_floor_gap>.0002,
                lower_jaw_between_slides=gap-jaw_width>2*.001,
                no_numerical_warning=not np.any(d.warning.number),finite=bool(np.isfinite(d.qpos).all()))
            key=str(len(rows));traces[key]=np.asarray(states)
            row=dict(candidate=int(key),gap_m=gap,coupon_offset_m=offset,passed=bool(all(checks.values())),
                checks={k:bool(v) for k,v in checks.items()},maximum_coupon_penetration_m=maximum,
                coupon_displacement_m=position_error,slide_displacement_m=slide_error,
                coupon_tilt_rad=tilt,slide_support_forces_n=list(support_forces.values()),
                lower_jaw_floor_gap_m=jaw_floor_gap,initial_qpos=initial.tolist(),final_qpos=d.qpos.tolist())
            rows.append(row);print(json.dumps({k:row[k] for k in ['candidate','gap_m','coupon_offset_m','passed','checks']}),flush=True)
    np.savez_compressed(out/'traces.npz',**traces)
    asset=Path(__file__).resolve().parents[2]/'assets/fisherbrand_12550a3_v1/source.json'
    result=dict(scope=__doc__,passing_candidates=sum(row['passed'] for row in rows),rows=rows,
        source_world_sha256=sha(source/'world.xml'),source_slide_manifest_sha256=sha(asset),world_sha256=sha(out/'world.xml'),
        traces_sha256=sha(out/'traces.npz'),source_sha256=sha(out/Path(__file__).name),
        full_tool_clearance_checked=False,robot_placement_or_flip_qualified=False,robot_acquisition_qualified=False,
        initial_pose_assigned_for_component=True,selected_demo_initial_state_changed=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
