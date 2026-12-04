"""Compare passive lid retention under the original and declared friction laws.

Extracts the existing lid and its fixed source frame. No robot, imposed motion,
actuator, equality, external force or extra support is present. This checks the
numerical interpretation of the existing 0.65 Nm friction assumption, not a
manufacturer calibration or a robot operation.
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

from build_tool_station import absolve_assets, numbers
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','candidate','output']:p.add_argument(n,type=Path)
    p.add_argument('--duration',type=float,default=2.)
    p.add_argument('--angles',type=float,nargs='+',default=[-.1,-.6,-1.])
    a=p.parse_args();scene,candidate,out=[getattr(a,n).resolve() for n in ['scene','candidate','output']]
    if not 0<a.duration<=300. or any(not -1.5<=x<0 for x in a.angles):p.error('Invalid passive retention diagnostic interval')
    binding=json.loads((scene/'binding.json').read_text())
    contract=json.loads((candidate/'contract.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256']
    assert sha(candidate/'world.xml')==contract['world_sha256']
    assert contract['hinge_friction_revision'] is not None
    load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    cases=[];histories={};identities=[]
    for label,source in [('baseline',scene/'world.xml'),('candidate',candidate/'world.xml')]:
        full=mujoco.MjModel.from_xml_path(str(source));fd=mujoco.MjData(full);mujoco.mj_forward(full,fd)
        b=full.body('nicolet_cover').id;parent=int(full.body_parentid[b])
        root=ET.parse(source).getroot();absolve_assets(root,source)
        cover=deepcopy(next(n for n in root.iter('body') if n.get('name')=='nicolet_cover'))
        xml=ET.Element('mujoco',model='passive_source_cover_retention')
        for tag in ['compiler','option','default']:
            for node in root.findall(tag):xml.append(deepcopy(node))
        asset=ET.SubElement(xml,'asset')
        meshes={g.get('mesh') for g in cover.iter('geom') if g.get('mesh')}
        # Visual materials do not affect this passive mechanics comparison.
        for g in cover.iter('geom'):g.attrib.pop('material',None)
        for node in root.findall('asset/mesh'):
            if node.get('name') in meshes:asset.append(deepcopy(node))
        world=ET.SubElement(xml,'worldbody')
        fixed=ET.SubElement(world,'body',name='source_fixed_frame',pos=numbers(fd.xpos[parent]),
            quat=numbers(Rotation.from_matrix(fd.xmat[parent].reshape(3,3)).as_quat(scalar_first=True)))
        fixed.append(cover);path=out/(label+'.xml');ET.ElementTree(xml).write(path,encoding='unicode')
        m=mujoco.MjModel.from_xml_path(str(path));d=mujoco.MjData(m)
        assert m.nu==m.neq==m.nmocap==0
        assert {m.joint(j).name for j in range(m.njnt)} <= {'nicolet_cover_hinge','nicolet_door_slide'}
        own=m.body('nicolet_cover').id;j=m.joint('nicolet_cover_hinge').id
        qa,va=int(m.jnt_qposadr[j]),int(m.jnt_dofadr[j])
        assert abs(m.body_mass[own]-full.body_mass[b])<1e-12
        assert np.max(abs(m.body_inertia[own]-full.body_inertia[b]))<1e-12
        identities.append(dict(model=label,model_sha256=sha(path),source_sha256=sha(source),
            mass_kg=float(m.body_mass[own]),inertia_kg_m2=m.body_inertia[own].tolist(),
            friction_torque_nm=float(m.dof_frictionloss[va]),solreffriction=m.dof_solref[va].tolist(),
            solimpfriction=m.dof_solimp[va].tolist()))
        for angle in a.angles:
            mujoco.mj_resetData(m,d);d.qpos[qa]=angle;mujoco.mj_forward(m,d)
            gravity_torque=float(abs(d.qfrc_bias[va]));rows=[]
            for step in range(round(a.duration/m.opt.timestep)):
                mujoco.mj_step(m,d)
                rows.append([float(d.time),float(d.qpos[qa]),float(d.qvel[va])])
            history=np.array(rows);drift=float(np.max(abs(history[:,1]-angle)))
            cases.append(dict(model=label,initial_angle_rad=angle,gravity_torque_nm=gravity_torque,
                gravity_below_existing_friction=bool(gravity_torque<m.dof_frictionloss[va]),
                maximum_drift_rad=drift,retained_within_1_mrad=drift<=.001,
                no_external_forces=not(np.any(d.qfrc_applied) or np.any(d.xfrc_applied)),
                no_numerical_warnings=not np.any(d.warning.number)))
            histories[label+'_'+str(angle)]=history
    np.savez_compressed(out/'passive_traces.npz',**histories)
    selected=[r for r in cases if r['model']=='candidate']
    passed=all(all(r[k] for k in ['gravity_below_existing_friction','retained_within_1_mrad',
                                'no_external_forces','no_numerical_warnings']) for r in selected)
    report=dict(scope=__doc__,passed_candidate_retention=passed,cases=cases,models=identities,
        fixed_acceptance_drift_rad=.001,passive_duration_s=a.duration,source_sha256=sha(out/Path(__file__).name),
        traces_sha256=sha(out/'passive_traces.npz'),qualified_robot_operation=False,
        manufacturer_calibrated=False,full_scene_adopted=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report),flush=True)
    raise SystemExit(0 if passed else 1)


if __name__=='__main__':main()
