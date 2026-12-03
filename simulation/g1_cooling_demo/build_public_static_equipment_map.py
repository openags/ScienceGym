"""Add declared, fixed laboratory equipment to the robot's public CAD map.

Read model XML only, never a simulator state/trace. Keep the public robot and
its DOFs unchanged; omit every articulated or free object subtree. Static
equipment placement is an explicit known-map prior, not a live observation.
No device actuator, internal process state or specimen pose is exported.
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

# Authored fixed work-cell equipment, not loose tools or stock locations.
FIXED_EQUIPMENT_BODIES={
    'lab_cary','lab_dra','lab_nicolet','lab_bath','lab_dmm','lab_daq',
    'lab_smu_white','lab_smu_black','lab_heater','lab_heater_white',
    'lab_harrick_hrs','lab_spectratech_500','lab_waterjet',
}


def build(public_path,declared_scene,out):
    public_path=Path(public_path).resolve();declared_scene=Path(declared_scene).resolve();out=Path(out)
    base=ET.parse(public_path).getroot();source=ET.parse(declared_scene).getroot()
    absolve_assets(base,public_path);absolve_assets(source,declared_scene)
    for attribute in ['angle','coordinate']:
        if base.find('compiler').get(attribute)!=source.find('compiler').get(attribute):
            raise ValueError('Model coordinate conventions differ')
    known=mujoco.MjModel.from_xml_path(str(declared_scene));kd=mujoco.MjData(known)
    mujoco.mj_forward(known,kd)
    parents={child:parent for parent in source.iter() for child in parent}
    existing={n.get('name') for n in base.iter('body')};added=[];skipped=[]
    def fixed_copy(body):
        if body.find('joint') is not None or body.find('freejoint') is not None:
            skipped.append(body.get('name'));return None
        copy=ET.Element('body',dict(body.attrib))
        for child in body:
            if child.tag=='geom':
                geom=deepcopy(child);geom.set('contype','0');geom.set('conaffinity','0');copy.append(geom)
                added.append(dict(geom=geom.get('name'),body=body.get('name'),source_attributes=dict(child.attrib)))
            elif child.tag=='body':
                nested=fixed_copy(child)
                if nested is not None:copy.append(nested)
        return copy
    covered=set()
    for body in source.iter('body'):
        name=body.get('name','')
        if name not in FIXED_EQUIPMENT_BODIES or name in existing or name in covered:continue
        ancestor=parents.get(body);fixed=True
        while ancestor is not None:
            if ancestor.find('joint') is not None or ancestor.find('freejoint') is not None:fixed=False;break
            ancestor=parents.get(ancestor)
        if not fixed:skipped.append(name);continue
        node=fixed_copy(body)
        if node is not None:
            # Flatten only the statically declared placement hierarchy. These
            # transforms cannot depend on any robot/device/object joint.
            bid=known.body(name).id
            for attr in ['euler','axisangle','zaxis','xyaxes']:node.attrib.pop(attr,None)
            node.set('pos',' '.join(format(float(x),'.17g') for x in kd.xpos[bid]))
            node.set('quat',' '.join(format(float(x),'.17g') for x in kd.xquat[bid]))
            covered.update(b.get('name') for b in node.iter('body'))
            base.find('worldbody').append(node)
    asset=base.find('asset');source_asset=source.find('asset')
    needed={('mesh',g.get('mesh')) for g in base.iter('geom') if g.get('mesh')}
    needed|={('material',g.get('material')) for g in base.iter('geom') if g.get('material')}
    for kind,name in list(needed):
        if kind=='material':
            material=source_asset.find(f"material[@name='{name}']")
            if material is not None and material.get('texture'):needed.add(('texture',material.get('texture')))
    for kind,name in sorted(needed):
        old=asset.find(f"{kind}[@name='{name}']");new=source_asset.find(f"{kind}[@name='{name}']")
        if old is not None:
            if new is not None and dict(old.attrib)!=dict(new.attrib):
                raise ValueError('Static-map asset name conflict: '+name)
        else:
            if new is None:raise ValueError('Missing public-map asset: '+name)
            asset.append(deepcopy(new))
    out.mkdir(parents=True,exist_ok=False);ET.indent(base);ET.ElementTree(base).write(out/'world.xml',encoding='unicode')
    before=mujoco.MjModel.from_xml_path(str(public_path));after=mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    ad=mujoco.MjData(after)
    mujoco.mj_forward(known,kd);mujoco.mj_forward(after,ad)
    checks=dict(robot_dimensions_unchanged=(before.nq,before.nv,before.nu)==(after.nq,after.nv,after.nu),
        robot_joint_order_unchanged=all(before.joint(j).name==after.joint(j).name for j in range(before.njnt)),
        robot_actuators_unchanged=all(np.array_equal(getattr(before,k),getattr(after,k)) for k in
            ['actuator_trnid','actuator_ctrlrange','actuator_gear','jnt_range','dof_damping','qpos0']),
        original_robot_body_inertias_unchanged=all(np.array_equal(getattr(before,k),getattr(after,k)[:before.nbody]) for k in
            ['body_mass','body_inertia','body_ipos','body_iquat']),
        no_additional_joints=before.njnt==after.njnt,known_cary_housing_present=any(x['geom']=='lab_part_2062' for x in added))
    errors=[]
    for item in added:
        a=after.geom(item['geom']).id;k=known.geom(item['geom']).id
        error=max(float(np.max(abs(ad.geom_xpos[a]-kd.geom_xpos[k]))),float(np.max(abs(ad.geom_xmat[a]-kd.geom_xmat[k]))))
        if error>1e-10:errors.append(dict(geom=item['geom'],error=error))
    checks['declared_static_transforms_preserved']=not errors
    checks['no_free_tool_or_specimen_body']=not any(after.body(b).name in {'tweezer','optical_witness_white','reference_disk'} for b in range(after.nbody))
    expected={n.get('name') for n in source.iter('body') if n.get('name') in FIXED_EQUIPMENT_BODIES}
    checks['all_declared_fixed_equipment_present']=expected<=covered
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,added_geometries=added,
        omitted_articulated_subtrees=skipped,transform_errors=errors,public_input_sha256=sha(public_path),
        declared_scene_xml_sha256=sha(declared_scene),world_sha256=sha(out/'world.xml'),source_sha256=sha(out/Path(__file__).name),
        static_placement_is_declared_prior=True,live_physical_state_read=False,physical_plant_changed=False,
        declared_fixed_equipment_bodies=sorted(expected),added_bodies=sorted(covered),
        original_public_body_names=sorted(before.body(i).name for i in range(before.nbody)),
        robot_dimensions=dict(nq=before.nq,nv=before.nv,nu=before.nu,njnt=before.njnt),
        loose_asset_positions_exported=False,
        observation_or_motion_requalification_required=True,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=checks,added_geometries=len(added),omitted_articulated_subtrees=skipped)),flush=True)
    if not report['passed']:raise RuntimeError('Public map structural checks failed')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['public','declared_scene','output']:p.add_argument(name,type=Path)
    a=p.parse_args();build(a.public,a.declared_scene,a.output)
