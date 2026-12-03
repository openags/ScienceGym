"""Mechanical fixture comparison of native tweezer/copper contact response.

The tool heel and original coupon are fixed only in this component fixture.
Declared equal/opposite loads act at the two finger interfaces; there is no
robot, lift, payload transport or controller success claim. Source geometry,
friction and terminal contact response are retained. Candidate reductions
must still undergo fresh free-tool and full robot qualification before use.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def mesh_points(model,data,name):
    g=model.geom(name).id;mid=int(model.geom_dataid[g])
    start=int(model.mesh_vertadr[mid]);count=int(model.mesh_vertnum[mid])
    return model.mesh_vert[start:start+count]@data.geom_xmat[g].reshape(3,3).T+data.geom_xpos[g]


def fixture(component,source,path,period):
    root=ET.parse(component).getroot();original=ET.parse(source).getroot()
    root.find('option').set('timestep',str(period));root.find('option/flag').set('contact','enable')
    coupon=deepcopy(original.find(".//body[@name='optical_witness_white']"))
    coupon.remove(coupon.find('freejoint'));coupon.set('quat','0.7071067811865476 0.7071067811865476 0 0')
    coupon.set('pos','0 0 0');root.find('worldbody').append(coupon)
    meshes={g.get('mesh') for g in coupon.iter('geom')}
    for asset in original.find('asset'):
        if asset.tag=='mesh' and asset.get('name') in meshes:root.find('asset').append(deepcopy(asset))
    contact=ET.SubElement(root,'contact')
    # Fixing the heel welds it into the static world. MuJoCo's parent filter
    # then no longer removes its attachment contacts. Restore those same
    # exclusions explicitly, for both source and candidate fixture models.
    for side in ['negative','positive']:
        ET.SubElement(contact,'exclude',body1='tweezer',body2=side+'_beam_00')
    for pair in original.findall('contact/pair'):
        if pair.get('name') in {'sample_response_negative','sample_response_positive'}:contact.append(deepcopy(pair))
    assert len(contact.findall('pair'))==2
    ET.ElementTree(root).write(path,encoding='unicode')
    model=mujoco.MjModel.from_xml_path(str(path));data=mujoco.MjData(model);mujoco.mj_forward(model,data)
    copper=mesh_points(model,data,'optical_copper_witness');center=(copper.min(0)+copper.max(0))/2
    tip=mesh_points(model,data,'negative_steel_arm_22')
    target=np.array([tip[:,0].min()-.0125+.0015,0.,0.])
    coupon.set('pos',' '.join(map(str,target-center)));ET.indent(root);ET.ElementTree(root).write(path,encoding='unicode')


def smooth(value):
    x=float(np.clip(value,0.,1.));return x*x*x*(10.+x*(-15.+6.*x))


def run(path,interface_index):
    m=mujoco.MjModel.from_xml_path(str(path));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    assert m.nu==m.neq==m.nmocap==0
    features=[];tips={m.geom(f'{s}_steel_arm_22').id for s in ['negative','positive']}
    copper=m.geom('optical_copper_witness').id;paint={g for g in range(m.ngeom) if 'optical_paint_coat' in m.geom(g).name}
    for side,sign in [('negative',1.),('positive',-1.)]:
        name=f'{side}_steel_arm_{interface_index:02d}';gid=m.geom(name).id;b=int(m.geom_bodyid[gid])
        point=mesh_points(m,d,name).mean(0);local=d.xmat[b].reshape(3,3).T@(point-d.xpos[b])
        features.append((b,local,sign))
    peak=0.;paint_hit=False;reaction=np.zeros(6);records=[];failure=None;started=time.perf_counter()
    hold=[];initial_gap=None;other_contacts={}
    for step in range(round(1.5/m.opt.timestep)):
        now=float(d.time);force=3.*smooth(now/.4)*(1.-smooth((now-.8)/.4))
        d.qfrc_applied[:]=0.
        for b,local,sign in features:
            point=d.xpos[b]+d.xmat[b].reshape(3,3)@local
            mujoco.mj_applyFT(m,d,np.array([0.,sign*force,0.]),np.zeros(3),point,b,d.qfrc_applied)
        mujoco.mj_step(m,d);depth=0.;loads={tip:0. for tip in tips}
        for ci,c in enumerate(d.contact):
            pair=set(map(int,c.geom))
            if pair&tips and copper in pair:
                depth=max(depth,-float(c.dist));mujoco.mj_contactForce(m,d,ci,reaction)
                for tip in pair&tips:loads[tip]+=max(0.,float(reaction[0]))
            if pair&paint and c.dist<=0.:paint_hit=True
            if not (pair&tips and copper in pair):
                mujoco.mj_contactForce(m,d,ci,reaction)
                if reaction[0]>.001:
                    key=' / '.join(sorted(m.geom(g).name for g in pair))
                    other_contacts[key]=max(other_contacts.get(key,0.),float(reaction[0]))
        peak=max(peak,depth)
        if .6<=now<=.8:hold.append([loads[t] for t in sorted(tips)])
        if step%max(1,round(.001/m.opt.timestep))==0:
            a=mesh_points(m,d,'negative_steel_arm_22');b=mesh_points(m,d,'positive_steel_arm_22')
            gap=float(b[:,1].min()-a[:,1].max())
            if initial_gap is None:initial_gap=gap
            records.append([now,force,depth,*[loads[t] for t in sorted(tips)],gap])
        if np.any(d.warning.number) or not np.isfinite(d.qpos).all():failure='native numerical failure';break
    mean=np.mean(hold,axis=0).tolist() if hold else None
    return dict(period_s=float(m.opt.timestep),native_steps=step+1,wall_seconds=time.perf_counter()-started,
        maximum_tip_copper_penetration_m=peak,original_contact_bound_m=.00002,within_original_contact_bound=peak<=.00002,
        any_paint_contact=paint_hit,mean_hold_jaw_loads_n=mean,initial_gap_m=initial_gap,final_gap_m=records[-1][-1],
        both_tip_contacts_excited=mean is not None and min(mean)>.01,
        fixture_contact_check_passed=mean is not None and min(mean)>.01 and peak<=.00002 and not paint_hit and failure is None,
        other_contacts_maximum_force_n=other_contacts,
        failure=failure,warning_counts=d.warning.number.tolist()),np.asarray(records)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['screen','source','output']:p.add_argument(key,type=Path)
    p.add_argument('--candidate',type=int,default=8)
    p.add_argument('--interface-index',type=int,choices=[7,9,11,13],default=13)
    p.add_argument('--periods',type=float,nargs='+',default=[.000025,.00005,.0001,.0002])
    a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    manifest=json.loads((a.screen/'review.json').read_text());assert sha(a.source)==manifest['source_world_sha256']
    if any(x not in {.0000125,.000025,.00005,.0001,.0002} for x in a.periods):p.error('Undeclared period')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes());rows=[];traces={}
    for name in ['source_component',f'candidate_{a.candidate:02d}']:
        component=a.screen/(name+'.xml')
        expected=manifest['source_component_sha256'] if name=='source_component' else next(
            r['world_sha256'] for r in manifest['candidates'] if r['requested_coordinates_per_arm']==a.candidate)
        assert sha(component)==expected
        for period in a.periods:
            key=f'{name}_{round(period*1e6)}us';path=out/(key+'.xml');fixture(component,a.source,path,period)
            row,trace=run(path,a.interface_index);row.update(model=name,world_sha256=sha(path));rows.append(row);traces[key]=trace
            print(json.dumps(row),flush=True)
    np.savez_compressed(out/'traces.npz',**traces)
    report=dict(scope=__doc__,fixture_comparison_complete=True,source_screen_sha256=sha(a.screen/'review.json'),
        source_world_sha256=sha(a.source),source_sha256=sha(__file__),traces_sha256=sha(out/'traces.npz'),rows=rows,
        imposed_external_loads_are_fixture_only=True,source_geometry_and_contact_parameters_retained=True,
        symmetric_fixture_load_interface_index=a.interface_index,
        heel_attachment_parent_exclusions_restored=True,
        sample_fixed_for_fixture=True,robot_execution=False,adopted=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
