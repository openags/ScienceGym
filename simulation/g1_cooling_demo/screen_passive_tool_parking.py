"""Test temporary tweezer parking on the vacated original materials glass.

This is an unactuated component hypothesis: the robot has not parked the tool.
The original free glass, elastic tool and worktop parameters are preserved.
The initial parking poses are declared candidates, never executed placements.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def vertices(m,d,g):
    if m.geom_type[g]==mujoco.mjtGeom.mjGEOM_MESH:
        mid=m.geom_dataid[g];points=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
    elif m.geom_type[g]==mujoco.mjtGeom.mjGEOM_BOX:
        points=np.array([[x,y,z] for x in [-1,1] for y in [-1,1] for z in [-1,1]])*m.geom_size[g]
    else:raise ValueError('Unsupported original tool/support geometry')
    return points@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();c=json.loads((a.source/'contract.json').read_text());assert c['world_sha256']==sha(a.source/'world.xml')
    sm=mujoco.MjModel.from_xml_path(str(a.source/'world.xml'));sd=mujoco.MjData(sm)
    sd.qpos[:]=c['initial_qpos'];mujoco.mj_forward(sm,sd)
    source=ET.parse(a.source/'world.xml').getroot();parents={child:parent for parent in source.iter() for child in parent}
    root=ET.Element('mujoco',model='original_free_tool_on_original_materials_glass')
    for tag in ['compiler','option','default']:
        for item in source.findall(tag):root.append(deepcopy(item))
    root.find('option').set('timestep','.0000125');root.find('option/flag').set('sleep','disable')
    asset=ET.SubElement(root,'asset');world=ET.SubElement(root,'worldbody')
    for name in ['tweezer','materials_glass_slide']:
        world.append(deepcopy(source.find('.//body[@name="'+name+'"]')))
    bench=source.find('.//geom[@name="lab_part_429"]');body=sd.body(parents[bench].get('name'))
    fixed=ET.SubElement(world,'body',name='original_worktop_frame',pos=' '.join(map(str,body.xpos)),
        quat=' '.join(map(str,Rotation.from_matrix(body.xmat.reshape(3,3)).as_quat(scalar_first=True))))
    fixed.append(deepcopy(bench))
    names={g.get('name') for g in world.iter('geom')};bodies={b.get('name') for b in world.iter('body')}
    contact=ET.SubElement(root,'contact')
    for item in source.findall('contact/*'):
        if item.tag=='pair' and {item.get('geom1'),item.get('geom2')}<=names:contact.append(deepcopy(item))
        if item.tag=='exclude' and {item.get('body1'),item.get('body2')}<=bodies:contact.append(deepcopy(item))
    meshes={g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    for item in source.findall('asset/mesh'):
        if item.get('name') in meshes:asset.append(deepcopy(item))
    for g in world.iter('geom'):g.attrib.pop('material',None)
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False);ET.indent(root)
    ET.ElementTree(root).write(out/'fixture.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'fixture.xml'));d=mujoco.MjData(m)
    glass_joints=[j for j in range(m.njnt) if m.jnt_bodyid[j]==m.body('materials_glass_slide').id]
    assert len(glass_joints)==1
    gj=m.joint(glass_joints[0]).name;initial_glass=sd.joint(gj).qpos.copy()
    checks={}
    for name in names:
        checks[name+'_parameters']=all(np.array_equal(getattr(m.geom(name),k),getattr(sm.geom(name),k))
            for k in ['size','friction','solref','solimp','contype','conaffinity','condim'])
    for name in bodies-{'original_worktop_frame'}:
        checks[name+'_inertia']=all(np.array_equal(getattr(m.body(name),k),getattr(sm.body(name),k))
            for k in ['mass','inertia','ipos','iquat'])
    for j in range(m.njnt):
        name=m.joint(j).name;original=sm.joint(name).id
        checks[name+'_spring']=bool(m.jnt_stiffness[j]==sm.jnt_stiffness[original])
    if not all(checks.values()):raise ValueError('Original component parameters were changed')
    tool_root=m.body('tweezer').id;tool={tool_root}
    for b in range(m.nbody):
        if m.body_parentid[b] in tool:tool.add(b)
    tool_geoms=[g for g in range(m.ngeom) if m.geom_bodyid[g] in tool and (m.geom_contype[g] or m.geom_conaffinity[g])]
    support=m.geom('materials_glass_slide_contact').id;reaction=np.zeros(6);records=[];traces={}
    for angle in [0.,90.,180.]:
        for gap in [0.,.00001]:
            d=mujoco.MjData(m);d.joint(gj).qpos[:]=initial_glass
            rotation=Rotation.from_euler('z',angle,degrees=True).as_quat(scalar_first=True)
            d.joint('tweezer_free').qpos[:]=np.r_[0.,0.,0.,rotation];mujoco.mj_forward(m,d)
            plate=vertices(m,d,support);points=np.concatenate([vertices(m,d,g) for g in tool_geoms])
            center=d.subtree_com[tool_root].copy();origin=np.r_[plate[:,:2].mean(0)-center[:2],plate[:,2].max()-points[:,2].min()+gap]
            d.joint('tweezer_free').qpos[:3]=origin;mujoco.mj_forward(m,d)
            start=d.qpos.copy();bad=None;maximum=0.;settled=0.;samples=[]
            for step in range(40001):
                if step:mujoco.mj_step(m,d)
                load=0.;foreign=0.
                for ci,ct in enumerate(d.contact):
                    if not any(m.geom_bodyid[g] in tool for g in ct.geom):continue
                    depth=max(0.,-float(ct.dist));maximum=max(maximum,depth)
                    if depth>.00002 and bad is None:bad=dict(time_s=float(d.time),parts=[m.geom(int(g)).name for g in ct.geom],penetration_m=depth)
                    mujoco.mj_contactForce(m,d,ci,reaction)
                    if support in ct.geom:load+=max(0.,float(reaction[0]))
                    elif not all(m.geom_bodyid[g] in tool for g in ct.geom):foreign+=max(0.,float(reaction[0]))
                speed=float(np.linalg.norm(d.joint('tweezer_free').qvel[:3]))
                if load>.05 and foreign<.001 and speed<.005:settled+=m.opt.timestep
                else:settled=0.
                if step%80==0:samples.append(np.r_[d.time,d.qpos,d.qvel,load,foreign])
                if bad is not None or np.any(d.warning.number):break
            row=dict(yaw_degrees=angle,initial_gap_m=gap,initial_tool_origin_m=origin.tolist(),
                original_glass_start=initial_glass.tolist(),maximum_penetration_m=maximum,first_violation=bad,
                final_glass_reaction_n=load,other_external_tool_contact_n=foreign,final_stable_support_s=settled,
                final_tool_linear_speed_m_s=speed,simulated_seconds=float(d.time),
                passed_component=bad is None and settled>=.2 and not np.any(d.warning.number))
            records.append(row);traces[f'yaw_{angle}_gap_{gap}']=np.asarray(samples)
            traces[f'initial_yaw_{angle}_gap_{gap}']=start
            print(json.dumps(row),flush=True)
    np.savez_compressed(out/'traces.npz',**traces);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,component_complete=True,source_world_sha256=sha(a.source/'world.xml'),
        unchanged_parameter_checks=checks,records=records,fixture_sha256=sha(out/'fixture.xml'),traces_sha256=sha(out/'traces.npz'),
        source_sha256=sha(out/Path(__file__).name),temporary_parking_support='vacated materials_glass_slide',
        extra_support_objects_added=False,specimen_must_already_be_elsewhere=True,
        robot_placement_executed=False,whole_body_reach_checked=False,original_limits_changed=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
