"""Screen bare-coupon staging on the existing tray rim, without a new fixture.

The tray is fixed only in this component diagnostic. Coupon geometry, mass and
contact parameters come from the pinned optical station. A noncontact box
screens a conservative 6.35 mm distal tweezer envelope; it is not the complete
tool, a grasp controller, or evidence of robot placement or pickup.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets, numbers, sha
from frozen_collision_plugins import load


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('station', type=Path); p.add_argument('output', type=Path)
    a = p.parse_args(); station, out = a.station.resolve(), a.output.resolve()
    contract = json.loads((station/'contract.json').read_text())
    assert sha(station/'world.xml') == contract['plant_sha256']
    loader = Path(__file__).with_name('frozen_collision_plugins.py')
    load(contract.get('collision_plugins', []), sha(loader))
    source = ET.parse(station/'world.xml').getroot(); absolve_assets(source, station/'world.xml')
    tray = deepcopy(source.find(".//body[@name='carrier_tray']"))
    coupon = deepcopy(source.find(".//body[@name='optical_witness_white']"))
    assert tray is not None and coupon is not None
    tray.set('pos', '0 0 0');tray.set('quat','1 0 0 0')
    for joint in list(tray.findall('freejoint'))+list(tray.findall('joint')):tray.remove(joint)
    for body in [tray,coupon]:body.attrib.pop('sleep',None)
    xml = ET.Element('mujoco',model='existing_tray_rim_coupon_staging_screen')
    ET.SubElement(xml,'compiler',angle='radian',inertiafromgeom='false')
    option=deepcopy(source.find('option'));option.set('timestep','.0005')
    for flag in list(option):option.remove(flag)
    xml.append(option)
    if source.find('default') is not None:xml.append(deepcopy(source.find('default')))
    assets=ET.SubElement(xml,'asset');world=ET.SubElement(xml,'worldbody')
    world.extend([tray,coupon])
    ET.SubElement(world,'geom',name='lower_tip_envelope',type='box',size='.003175 .00075 .00025',
                  pos='0 0 .5',contype='0',conaffinity='0',group='3')
    # Keep the original local visuals and physics without copying unrelated lab meshes.
    wanted_meshes={g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    wanted_materials={g.get('material') for g in world.iter('geom') if g.get('material')}
    wanted_textures={v.get('texture') for v in source.findall('asset/material') if v.get('name') in wanted_materials}
    for item in source.find('asset'):
        if ((item.tag=='mesh' and item.get('name') in wanted_meshes) or
            (item.tag=='material' and item.get('name') in wanted_materials) or
            (item.tag=='texture' and item.get('name') in wanted_textures)):
            assets.append(deepcopy(item))
    geoms={g.get('name') for g in world.iter('geom')}
    contact=ET.SubElement(xml,'contact')
    for pair in source.findall('contact/pair'):
        if pair.get('geom1') in geoms and pair.get('geom2') in geoms:contact.append(deepcopy(pair))
    out.mkdir(parents=True,exist_ok=False)
    for name in [Path(__file__).name,'build_tool_station.py','frozen_collision_plugins.py']:
        shutil.copyfile(Path(__file__).with_name(name),out/name)
    ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    assert m.nu==0 and m.neq==0 and m.nq==7
    tray_ids=[int(g) for g in np.flatnonzero(m.geom_bodyid==m.body('carrier_tray').id)
              if m.geom_contype[g] or m.geom_conaffinity[g]]
    coupon_id=m.body('optical_witness_white').id
    rotation=Rotation.from_euler('x',np.pi)
    mujoco.mj_forward(m,d)
    points=[]
    for gid in np.flatnonzero(m.geom_bodyid==coupon_id):
        mid=int(m.geom_dataid[gid]);adr,n=m.mesh_vertadr[mid],m.mesh_vertnum[mid]
        v=m.mesh_vert[adr:adr+n].astype(float)@d.geom_xmat[gid].reshape(3,3).T+d.geom_xpos[gid]
        points.append(v)
    transformed=np.vstack(points)@rotation.as_matrix().T
    bottom=float(transformed[:,2].min())
    rows=[];traces={};probe=m.geom('lower_tip_envelope').id
    for x in [.138,.140,.142,.144,.146,.148]:
        mujoco.mj_resetData(m,d)
        # All candidate centres are on the existing side rim; no sample moves during a run.
        d.qpos[:3]=[x,0.,.05002-bottom]
        d.qpos[3:]=rotation.as_quat(scalar_first=True)
        mujoco.mj_forward(m,d)
        initial=d.qpos.copy();initial_pen=max([0.]+[-float(c.dist) for c in d.contact if coupon_id in m.geom_bodyid[c.geom]])
        peak=initial_pen;paint=set();trace=[];tail_speed=[]
        for step in range(2000):
            mujoco.mj_step(m,d)
            for ci,c in enumerate(d.contact):
                if coupon_id not in m.geom_bodyid[c.geom]:continue
                peak=max(peak,-float(c.dist))
                force=np.zeros(6);mujoco.mj_contactForce(m,d,ci,force)
                if force[0]>.001 and any('paint' in m.geom(int(g)).name for g in c.geom):
                    paint.add(tuple(m.geom(int(g)).name for g in c.geom))
            if step%10==0:trace.append(np.r_[d.time,d.qpos,d.qvel])
            if d.time>.75:tail_speed.append(float(np.linalg.norm(d.qvel[:3])))
        final=d.qpos.copy();qdelta=Rotation.from_quat(final[3:],scalar_first=True)*rotation.inv()
        # Lower jaw reaches 0.8 mm into the 1.7 mm unpainted edge, from outside the tray.
        m.geom_pos[probe]=[final[0]+.0125-.0008+.003175,final[1],.05-.00025-.00005]
        mujoco.mj_forward(m,d)
        clearance=min(mujoco.mj_geomDistance(m,d,probe,g,.02,None) for g in tray_ids)
        checks=dict(no_initial_intersection=initial_pen<=1e-8,
            existing_contact_bound=peak<=.00002,coated_face_untouched=not paint,
            translation_stable=np.linalg.norm(final[:3]-initial[:3])<.00025,
            orientation_stable=qdelta.magnitude()<np.deg2rad(1),
            settled=max(tail_speed)<.005,lower_tip_envelope_clear=clearance>.001,
            finite=bool(np.isfinite(d.qpos).all()),no_numerical_warnings=not np.any(d.warning.number))
        row=dict(center_tray_x_m=x,checks={k:bool(v) for k,v in checks.items()},
            passed_staging_screen=bool(all(checks.values())),maximum_penetration_m=peak,
            lower_tip_tray_clearance_m=float(clearance),final_coupon_qpos=final.tolist(),
            translation_change_m=float(np.linalg.norm(final[:3]-initial[:3])),rotation_change_rad=float(qdelta.magnitude()))
        rows.append(row);traces[str(x)]=np.asarray(trace)
        print(json.dumps(row),flush=True)
    np.savez_compressed(out/'traces.npz',**traces)
    report=dict(scope=__doc__,source_station_contract_sha256=sha(station/'contract.json'),
        source_world_sha256=sha(station/'world.xml'),world_sha256=sha(out/'world.xml'),
        builder_sha256=sha(__file__),traces_sha256=sha(out/'traces.npz'),rows=rows,
        passing_candidates=sum(r['passed_staging_screen'] for r in rows),
        complete_tool_and_robot_access_checked=False,robot_pickup_qualified=False,
        fixture_added=False,initial_placement_is_inferred=True)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
