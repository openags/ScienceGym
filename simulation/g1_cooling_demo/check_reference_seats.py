"""Fresh passive reference seating cases on the native external-contact revision.

The gold face remains unloaded. Port/cap placements and 0.5 mm offsets are
authored test initial conditions, never robot actions or measured fit tolerances.
Every case starts a fresh model and retains its trace, including failures.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets, numbers
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def run_case(path, initial, support, offset, label, out):
    m=mujoco.MjModel.from_xml_path(str(path));d=mujoco.MjData(m)
    assert m.nu==m.neq==m.nmocap==0 and m.nv==12
    for name in ['pike_reference','pike_reference_cap']:
        d.joint(name+'_free').qpos[:]=initial[name]
    d.joint('pike_reference_free').qpos[:2]+=offset
    mujoco.mj_forward(m,d);targets={n:d.body(n).xpos.copy() for n in initial}
    stats={n:dict(peak_penetration=0.,peak_force=0.,tail_speed=0.,tail_spin=0.,tail_support=[],own=set(),other=set(),optical_touched=False) for n in initial}
    ids={m.body(n).id:n for n in initial};rows=[];start=time.monotonic()
    for step in range(round(3./m.opt.timestep)):
        mujoco.mj_step(m,d);vertical={n:0. for n in initial};normal=vertical.copy()
        for ci,c in enumerate(d.contact):
            bs=m.geom_bodyid[c.geom]
            if not any(int(b) in ids for b in bs):continue
            f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f);force=c.frame.reshape(3,3).T@f[:3]
            for side,bid in enumerate(bs):
                if int(bid) not in ids:continue
                name=ids[int(bid)];s=stats[name]
                s['peak_penetration']=max(s['peak_penetration'],-float(c.dist))
                normal[name]+=float(f[0]);vertical[name]+=(1 if side else -1)*float(force[2])
                if f[0]>1e-8:
                    s['own'].add(m.geom(int(c.geom[side])).name)
                    s['other'].add(m.body(int(bs[1-side])).name)
                    if name=='pike_reference':
                        local=d.xmat[int(bid)].reshape(3,3).T@(c.pos-d.xpos[int(bid)])
                        s['optical_touched']|=bool(np.linalg.norm(local[:2])<.009 and local[2]>.03285)
        for n,s in stats.items():
            s['peak_force']=max(s['peak_force'],normal[n])
            if d.time>=2.5:
                v=d.joint(n+'_free').qvel
                s['tail_speed']=max(s['tail_speed'],float(np.linalg.norm(v[:3])))
                s['tail_spin']=max(s['tail_spin'],float(np.linalg.norm(v[3:])))
                s['tail_support'].append(vertical[n])
        if step%2==0:rows.append(np.r_[d.time,d.qpos,d.qvel])
    mujoco.mj_kinematics(m,d);reports={}
    for n,s in stats.items():
        mass=float(m.body_mass[m.body(n).id]);mean=float(np.mean(s['tail_support']))
        expected=({'source_panel'} if support=='port' else {'pike_reference_cap'}) if n=='pike_reference' else ({'source_bench'}|({'pike_reference'} if support=='cap' else set()))
        drift=float(np.linalg.norm(d.body(n).xpos[:2]-targets[n][:2]))
        checks=dict(intended_support=s['other']==expected,penetration=s['peak_penetration']<=.00002,
            force=s['peak_force']<=20.,settled=s['tail_speed']<.005 and s['tail_spin']<.02,
            weight=abs(mean-mass*9.81)<.05*mass*9.81,placement=drift<.0001,
            optical_face_unloaded=not s['optical_touched'] and not any('optical_face' in g for g in s['own']))
        reports[n]=dict(checks={k:bool(v) for k,v in checks.items()},passed=bool(all(checks.values())),
            maximum_penetration_m=s['peak_penetration'],maximum_normal_load_n=s['peak_force'],
            tail_speed_m_s=s['tail_speed'],tail_spin_rad_s=s['tail_spin'],mean_net_support_n=mean,
            xy_drift_m=drift,own_contact_geoms=sorted(s['own']),support_bodies=sorted(s['other']))
    np.savez_compressed(out/(label+'_trace.npz'),samples=np.array(rows),initial_qpos=np.r_[initial['pike_reference'][:2]+np.asarray(offset),initial['pike_reference'][2:],initial['pike_reference_cap']])
    result=dict(case=label,support=support,offset_m=offset,objects=reports,
        passed=all(r['passed'] for r in reports.values()) and not np.any(d.warning.number),
        no_numerical_warnings=not bool(np.any(d.warning.number)),no_external_forces=not bool(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
        trace_sha256=sha(out/(label+'_trace.npz')),wall_seconds=time.monotonic()-start)
    (out/(label+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(case=label,passed=result['passed'],wall_seconds=result['wall_seconds'])),flush=True)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','installed_source','output']:p.add_argument(name,type=Path)
    a=p.parse_args();scene,installed,out=[getattr(a,k).resolve() for k in ['scene','installed_source','output']]
    b=json.loads((scene/'binding.json').read_text());ib=json.loads((installed/'binding.json').read_text())
    for folder,binding in [(scene,b),(installed,ib)]:
        if sha(folder/'world.xml')!=binding['world_sha256'] or sha(folder/'initial_state.json')!=binding['initial_state_sha256']:
            raise ValueError('Source differs from frozen binding')
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    full=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));fd=mujoco.MjData(full)
    initial=json.loads((scene/'initial_state.json').read_text());fd.qpos[:]=initial['qpos'];mujoco.mj_forward(full,fd)
    xml=ET.parse(scene/'world.xml').getroot();absolve_assets(xml,scene/'world.xml')
    component=ET.Element('mujoco',model='native_reference_seating')
    for tag in ['compiler','option','default','extension']:
        if xml.find(tag) is not None:component.append(deepcopy(xml.find(tag)))
    world=ET.SubElement(component,'worldbody')
    for name in ['pike_reference','pike_reference_cap']:
        world.append(deepcopy(xml.find(".//body[@name='"+name+"']")))
    for name,geom_names in [('source_bench',['lab_part_1514']),('source_panel',b.get('support_geom_groups',{}).get('optical_source_panel_surface',['optical_source_panel_surface']))]:
        gid=full.geom(geom_names[0]).id;bid=int(full.geom_bodyid[gid])
        body=ET.SubElement(world,'body',name=name,pos=numbers(fd.xpos[bid]),
            quat=numbers(Rotation.from_matrix(fd.xmat[bid].reshape(3,3)).as_quat(scalar_first=True)))
        for geom_name in geom_names:
            if int(full.geom_bodyid[full.geom(geom_name).id])!=bid:raise ValueError('Support group spans bodies')
            body.append(deepcopy(xml.find(".//geom[@name='"+geom_name+"']")))
    mesh_names={g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    material_names={g.get('material') for g in world.iter('geom') if g.get('material')}
    textures={n.get('texture') for n in xml.findall('asset/material') if n.get('name') in material_names}
    assets=ET.SubElement(component,'asset')
    for n in xml.find('asset'):
        if ((n.tag=='mesh' and n.get('name') in mesh_names) or (n.tag=='material' and n.get('name') in material_names) or (n.tag=='texture' and n.get('name') in textures)):
            assets.append(deepcopy(n))
    out.mkdir(parents=True,exist_ok=False);ET.indent(component)
    ET.ElementTree(component).write(out/'world.xml',encoding='unicode')
    shutil.copyfile(__file__,out/Path(__file__).name)
    im=mujoco.MjModel.from_xml_path(str(installed/'world.xml'));idata=mujoco.MjData(im)
    idata.qpos[:]=json.loads((installed/'initial_state.json').read_text())['qpos']
    cap=fd.joint('pike_reference_cap_free').qpos.copy()
    poses={'cap':fd.joint('pike_reference_free').qpos.copy(),'port':idata.joint('pike_reference_free').qpos.copy()}
    results=[]
    for support in ['port','cap']:
        for suffix,offset in [('center',[0.,0.]),('x',[.0005,0.]),('y',[0.,-.0005])]:
            results.append(run_case(out/'world.xml',{'pike_reference':poses[support],'pike_reference_cap':cap},support,offset,support+'_'+suffix,out))
    report=dict(scope=__doc__,passed_component_support=all(r['passed'] for r in results),trials=results,
        world_sha256=sha(out/'world.xml'),source_world_sha256=b['world_sha256'],source_binding_sha256=sha(scene/'binding.json'),
        port_pose_source_sha256=sha(installed/'initial_state.json'),source_sha256=sha(out/Path(__file__).name),
        qualified_robot_handling=False,qualified_measurement=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit(0 if report['passed_component_support'] else 1)


if __name__=='__main__':main()
