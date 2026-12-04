"""Diagnose passive slider creep with unchanged mass and 0.8 N friction bound.

The source cover is supported at a fixed angle in this isolated fixture. No
robot motion is credited. Only the slider friction constraint response changes;
its travel, mass, surface geometry, damping and friction bound stay identical.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets, numbers
from device_contact_scope import sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--duration', type=float, default=600.)
    args = parser.parse_args()
    if not 0. < args.duration <= 1200.:
        parser.error('Invalid diagnostic duration')
    source = args.scene.resolve()/'world.xml'
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    root = ET.parse(source).getroot()
    absolve_assets(root, source)
    original = root.find(".//body[@name='nicolet_cover']")
    cases = []
    traces = {}
    for angle in [0., -.6, -1.07]:
        for label in ['baseline', 'candidate']:
            xml = ET.Element('mujoco', model='isolated_slider_retention')
            for tag in ['compiler', 'option', 'default']:
                for node in root.findall(tag):
                    xml.append(deepcopy(node))
            xml.find('option').set('timestep', '.0005')
            cover = deepcopy(original)
            cover.attrib.pop('sleep', None)
            cover.remove(cover.find("joint[@name='nicolet_cover_hinge']"))
            cover.remove(cover.find('inertial'))
            cover.set('quat', numbers(Rotation.from_rotvec([angle, 0., 0.]).as_quat(scalar_first=True)))
            slider = cover.find("body[@name='nicolet_sliding_door']")
            slider.set('sleep', 'never')
            joint = slider.find('joint')
            if label == 'candidate':
                joint.set('solreffriction', '.002 1')
                joint.set('solimpfriction', '.9999 .9999 .0001')
            meshes = {g.get('mesh') for g in cover.iter('geom') if g.get('mesh')}
            for geom in cover.iter('geom'):
                geom.attrib.pop('material', None)
            asset = ET.SubElement(xml, 'asset')
            for mesh in root.findall('asset/mesh'):
                if mesh.get('name') in meshes:
                    asset.append(deepcopy(mesh))
            ET.SubElement(xml, 'worldbody').append(cover)
            name = label+'_'+str(angle)
            path = out/(name+'.xml')
            ET.ElementTree(xml).write(path, encoding='unicode')
            model = mujoco.MjModel.from_xml_path(str(path))
            data = mujoco.MjData(model)
            assert model.nv == 1 and model.nu == model.neq == model.nmocap == 0
            data.qpos[0] = .01
            mujoco.mj_forward(model, data)
            gravity = float(abs(data.qfrc_bias[0]))
            rows = []
            for _ in range(round(args.duration/.1)):
                mujoco.mj_step(model, data, nstep=200)
                rows.append([float(data.time), float(data.qpos[0]), float(data.qvel[0])])
            trace = np.asarray(rows)
            traces[name] = trace
            drift = float(np.max(abs(trace[:, 1]-.01)))
            cases.append(dict(model=label, cover_angle_rad=angle, world_sha256=sha(path),
                mass_kg=float(model.body('nicolet_sliding_door').mass[0]),
                friction_bound_n=float(model.dof_frictionloss[0]),
                friction_solref=model.dof_solref[0].tolist(), friction_solimp=model.dof_solimp[0].tolist(),
                gravity_force_n=gravity, gravity_below_friction_bound=bool(gravity<model.dof_frictionloss[0]),
                maximum_drift_m=drift, retained_within_1_mm=drift<.001,
                warnings=bool(np.any(data.warning.number)),
                externally_applied_forces=bool(np.any(data.qfrc_applied) or np.any(data.xfrc_applied))))
            print(json.dumps(cases[-1]), flush=True)
    np.savez_compressed(out/'traces.npz', **traces)
    selected = [c for c in cases if c['model']=='candidate']
    passed = all(c['gravity_below_friction_bound'] and c['retained_within_1_mm']
                 and not c['warnings'] and not c['externally_applied_forces'] for c in selected)
    report = dict(scope=__doc__, passed_passive_retention=bool(passed), cases=cases,
        duration_s=args.duration, source_world_sha256=sha(source), source_sha256=sha(out/Path(__file__).name),
        traces_sha256=sha(out/'traces.npz'), source_documentation='https://mujoco.readthedocs.io/en/stable/modeling.html#solver-parameters',
        physical_friction_bound_calibrated=False, selected_for_demo=False, robot_operation_qualified=False)
    (out/'review.json').write_text(json.dumps(report, indent=2)+'\n')
    raise SystemExit(0 if passed else 1)


if __name__=='__main__':
    main()
