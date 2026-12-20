"""Removable aluminium covers, Bhatia et al. Fig. 3 and SI Note 2.

Only the lid material, covered condition and removal after five minutes
come from the paper. The diameter, thickness, grip and separate parking
supports are reconstruction choices. No thermal response is modelled.
"""
import math
import os
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

PAIR = {'COOLER_WHITE': -.23, 'COOLER_BLACK': .23}
TOP = .1349
PARK = -.245
STAND = .055
RADIUS = float(os.getenv('SCIENCEGYM_LID_DIAMETER_MM', '80'))/2000
HALF = float(os.getenv('SCIENCEGYM_LID_THICKNESS_MM', '4'))/2000
if not (.025 < RADIUS < STAND and 0 < HALF < (.2755-TOP)/2):
    raise ValueError('Lids must span the 50 mm aperture, fit the stand and clear the reflector')


def add_cover(api):
    lid = api['cylinder']('baseline_lid', RADIUS, 2*HALF, (0, PARK, TOP+HALF),
                          api['AL'], 'free_lid_rim_grasp')
    stand = api['box']('lid_stand', (2*STAND, 2*STAND, TOP), (0, PARK, TOP/2),
                       api['DARK'], 'lid_storage_support')
    lid['geometry_basis'] = 'Aluminium per Fig. 3. Estimated diameter and thickness.'
    stand['geometry_basis'] = 'Reconstruction fixture. Parking location and dimensions estimated.'


def check_lids(objects, graph):
    checks = []
    for root in PAIR:
        lid, stand, plate = [objects[root+'__'+name].evaluated_get(graph)
                              for name in ('baseline_lid', 'lid_stand', 'aperture_plate')]
        aperture = 2*min(math.hypot(v.co.x, v.co.y) for v in plate.data.vertices)
        diameter = min(lid.dimensions[:2])
        overlap = (diameter-aperture)/2
        gap = lid.location.z-lid.dimensions.z/2 - (stand.location.z+stand.dimensions.z/2)
        inside = all(abs(lid.location[i]-stand.location[i])+lid.dimensions[i]/2 <
                     stand.dimensions[i]/2 for i in (0, 1))
        checks.append(dict(root=root, lid=lid.name, stand=stand.name, support=plate.name,
                           diameter_m=diameter, thickness_m=lid.dimensions.z, aperture_m=aperture,
                           overlap_m=overlap, stand_gap_m=gap,
                           supported=inside and abs(gap)<1e-6 and overlap>0 and
                           abs(plate.location.z+plate.dimensions.z/2-TOP)<1e-6))
    return checks


def export_lids():
    """Start covered. Fixed surrounding geometry follows the assembled coolers."""
    root = ET.Element('mujoco', model='baseline_lids')
    ET.SubElement(root, 'compiler', angle='radian')
    ET.SubElement(root, 'option', timestep='.0001', integrator='implicitfast', cone='elliptic')
    default = ET.SubElement(root, 'default')
    ET.SubElement(default, 'geom', solref='.001 1', solimp='.999 .9999 .00001')
    assets = ET.SubElement(root, 'asset')
    world = ET.SubElement(root, 'worldbody')
    # One convex sector per aperture segment. The centre remains open to
    # the two membranes, so an accidental touch is detectable.
    n = 24
    vertices = [(r*math.cos(a), r*math.sin(a), z)
                for a in (-math.pi/n, math.pi/n)
                for r in (.025/math.cos(math.pi/n), .076) for z in (-.001, 0.)]
    ET.SubElement(assets, 'mesh', name='sector', vertex=' '.join(str(v) for p in vertices for v in p))
    for name, x in PAIR.items():
        frame = ET.SubElement(world, 'body', name=name, pos=f'{x} 0 0')
        for i in range(n):
            ET.SubElement(frame, 'geom', type='mesh', mesh='sector', pos=f'0 0 {TOP}',
                          name=f'{name}__aperture_plate_{i}', euler=f'0 0 {math.tau*i/n}')
        for layer, z in [('upper', .1339), ('lower', .1275)]:
            ET.SubElement(frame, 'geom', type='cylinder', name=f'{name}__cover_{layer}',
                          pos=f'0 0 {z}', size='.0635 .000008', rgba='.8 .9 .9 .4')
        ET.SubElement(frame, 'geom', type='cylinder', name=name+'__solar_reflector',
                      pos='0 .055 .276', size='.03 .0005')
        ET.SubElement(frame, 'geom', type='box', name=name+'__lid_stand',
                      pos=f'0 {PARK} {TOP/2}', size=f'{STAND} {STAND} {TOP/2}', rgba='.14 .14 .16 1')
        part = name+'__baseline_lid'
        disk = ET.SubElement(world, 'body', name=part, pos=f'{x} 0 {TOP+HALF}')
        ET.SubElement(disk, 'freejoint', name=part+'_pose')
        ET.SubElement(disk, 'geom', name=part, type='cylinder', size=f'{RADIUS} {HALF}',
                      density='2700', rgba='.72 .72 .73 1')
        for side, sign in [('left', -1), ('right', 1)]:
            ET.SubElement(disk, 'site', name=name+'__rim_'+side, pos=f'{sign*RADIUS} 0 0', size='.00035')
    dest = BUILD/'geometry/baseline_lids.xml'
    dest.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root)
    ET.ElementTree(root).write(dest, encoding='utf-8', xml_declaration=True)
    return dest


def exercise_removal(src):
    """Independent force-limited edge grippers. No commands to either disk."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    xml = ET.parse(src).getroot()
    for name, x in PAIR.items():
        car = ET.SubElement(xml.find('worldbody'), 'body', name=name+'_fixture',
                            pos=f'{x} 0 {TOP+HALF}')
        ET.SubElement(car, 'inertial', pos='0 0 0', mass='.06', diaginertia='.0001 .0001 .0001')
        for label, axis in [('reach', '0 1 0'), ('lift', '0 0 1')]:
            ET.SubElement(car, 'joint', name=name+'_'+label, type='slide', axis=axis, damping='10')
        for label, sign in [('left', -1), ('right', 1)]:
            pad = ET.SubElement(car, 'body', name=name+'_'+label,
                                pos=f'{sign*(RADIUS+.0045)} 0 0')
            ET.SubElement(pad, 'joint', type='slide', axis=f'{-sign} 0 0', name=name+'_'+label,
                          damping='12')
            ET.SubElement(pad, 'geom', type='box', name=name+'_pad_'+label,
                          size=f'.004 .007 {HALF*.65}', mass='.02', friction='1 .001 .0001', condim='4')
    model = mj.MjModel.from_xml_string(ET.tostring(xml, encoding='unicode'))
    data = mj.MjData(model)
    names = [model.geom(i).name for i in range(model.ngeom)]
    drives, disks, result = {}, {}, {}
    for name in PAIR:
        controls = [model.joint(name+'_'+label) for label in ('reach','lift','left','right')]
        drives[name] = ([j.qposadr[0] for j in controls], [j.dofadr[0] for j in controls])
        disks[name] = data.body(name+'__baseline_lid')
        result[name] = dict(mass_kg=float(model.body(name+'__baseline_lid').mass[0]),
                            samples=[], peak_load_N={}, peak_depth_m=0., hold_drift_m=0.,
                            hold_pad_contacts=0, min_stand_N=None)
    force = np.zeros(6)
    unexpected = set()
    limits = np.array([8., 8., 3., 3.])
    def ramp(t, a, b):
        s = min(1, max(0, (t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(27000):
        t = i*model.opt.timestep
        for n, (pos, dv) in enumerate(drives.values()):
            u = t-.15*n
            pinch = .001*(ramp(u,.10,.30)-ramp(u,1.96,2.10))
            lift = .038*(ramp(u,.35,.69)-ramp(u,1.56,1.92))
            reach = PARK*ramp(u,.72,1.53)
            cmd = np.array([11000,11000,3800,3800])*(np.array([reach,lift,pinch,pinch])-data.qpos[pos])
            cmd[:2] -= 42*data.qvel[dv[:2]]
            cmd[1] += .10*9.81  # carriage and two pads only
            data.qfrc_applied[dv] = np.clip(cmd, -limits, limits)
        mj.mj_step(model, data)
        loads = {name:{} for name in PAIR}
        for k, c in enumerate(data.contact):
            a, b = names[c.geom1], names[c.geom2]
            if b.endswith('__baseline_lid'):
                a, b = b, a
            owner = a.split('__')[0]
            if not a.endswith('__baseline_lid') or not b.startswith(owner+'_'):
                unexpected.add((a, b))
                continue
            key = b[len(owner):].lstrip('_')
            if key.startswith('aperture_plate_'):
                key = 'plate'
            if key not in ('pad_left','pad_right','plate','lid_stand'):
                unexpected.add((a, b))
            if i >= 23500 and key.startswith('pad_'):
                result[owner]['hold_pad_contacts'] += 1
            mj.mj_contactForce(model, data, k, force)
            loads[owner][key] = loads[owner].get(key, 0.)+float(force[0])
            result[owner]['peak_depth_m'] = max(result[owner]['peak_depth_m'], -float(c.dist))
        for name, row in result.items():
            xyz = disks[name].xpos
            for key, value in loads[name].items():
                row['peak_load_N'][key] = max(value, row['peak_load_N'].get(key, 0.))
            if i in (800, 4900, 9500, 14500, 20300, 23500, 26999):
                row['samples'].append(dict(t_s=t, xyz_m=xyz.tolist(), normal_N=loads[name]))
            if i >= 23500:
                load = loads[name].get('lid_stand', 0.)
                row['min_stand_N'] = load if row['min_stand_N'] is None else min(load, row['min_stand_N'])
                delta = np.linalg.norm(xyz-row['samples'][5]['xyz_m'])
                row['hold_drift_m'] = max(row['hold_drift_m'], float(delta))
    report = dict(mujoco=mj.__version__, source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  steps=i+1, dt_s=model.opt.timestep, limits_N=limits.tolist(), hold_s=.35,
                  lids=result, unexpected=sorted(unexpected), warnings=[int(w.number) for w in data.warning])
    dest = BUILD/'evidence/lid_removal.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(report)
    for name, row in result.items():
        x, y, z = row['samples'][-1]['xyz_m']
        if (any(report['warnings']) or unexpected or row['hold_pad_contacts'] or
                not row['samples'][0]['normal_N'].get('plate') or row['min_stand_N'] <= 0 or
                max(abs(x-PAIR[name]), abs(y-PARK))+RADIUS > STAND):
            raise RuntimeError(f'Check support and contact transfer in {dest}')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-removal', action='store_true')
    args = parser.parse_args()
    source = export_lids()
    if args.exercise_removal:
        exercise_removal(source)
