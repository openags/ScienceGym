"""Harrick PWG-U1R standalone mechanical reconstruction option.

https://harricksci.com/content/Data_Sheet_Wire_Grid_Polarizer.pdf p.1
https://harricksci.com/wire-grid-polarizer/ (manufacturer photograph)
The 22 mm clear aperture and full rotation are specified. Plate dimensions,
ring profile, graduations, angular zero, inertia and drag are estimates.

The external dial and aperture plates are contact surfaces. The optics,
internal transmission, holder installation and mapping to a plane of
incidence are outside this component.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

POLARIZER = 'HARRICK_PWG_U1R'
CENTER = .038
APERTURE = .011
RADIUS = .026
FRONT = -.011


def plate_sections(width, height, aperture, thickness):
    """Four closed extrusions around a through aperture. Dimensions in mm."""
    for quadrant in range(4):
        a = math.pi*quadrant/2
        # Upper right, upper left, lower left, lower right.
        sx, sz = (1 if quadrant in (0, 3) else -1), (1 if quadrant < 2 else -1)
        corner = (sx*width/2, height/2+sz*height/2)
        px, pz = (sx*width/2, height/2), (0, height/2+sz*height/2)
        before, after = (px, pz) if quadrant % 2 == 0 else (pz, px)
        arc = [(aperture*math.cos(a+i*math.pi/64), height/2+aperture*math.sin(a+i*math.pi/64))
               for i in range(32, -1, -1)]
        yield [before, corner, after, *arc], 0, thickness


def scale_sections(radius, center, divisions):
    """One visual mesh for all divisions on the exposed dial."""
    for i in range(divisions):
        a = math.tau*i/divisions
        inner = radius-(1.55 if i % 4 == 0 else .95)
        yield [(r*math.sin(a)+u*math.cos(a), center+r*math.cos(a)-u*math.sin(a))
               for u, r in ((-.07, inner), (.07, inner), (.07, radius-.15), (-.07, radius-.15))], 0, .02


def build_polarizer(api, xyz):
    """Front plate normal is -Y. The dial rotates around the aperture axis."""
    api['root'](POLARIZER, xyz)
    front = (math.pi/2, 0, 0)
    black, white, silver = (api[k] for k in ('DARK', 'WHITE', 'BRUSH'))
    plate = api['profile_part']('slide_plate', (0, .004, 0), black, 'mounting_surface',
                                plate_sections(50, 76, 11, 8))
    plate.rotation_euler = front
    plate['geometry_basis'] = '22 mm aperture per Harrick. Slide dimensions estimated from photograph.'
    ring = api['ring']('rotation_ring', APERTURE, RADIUS, .0068, (0, FRONT+.0034, CENTER),
                       black, 'rotating_grip')
    ring.rotation_euler = front
    ring['geometry_basis'] = 'Full rotation specified. Rim dimensions estimated from photograph.'
    api['ring']('outer_band', .025, .026, .00025, (0, FRONT-.000125, CENTER),
                silver, 'visual_trim').rotation_euler = front
    api['profile_part']('scale', (0, FRONT, 0), white, 'visual_scale',
                        scale_sections(25, 38, 36)).rotation_euler = front
    for degree in range(0, 360, 20):
        a = math.radians(degree)
        label = api['label'](f'mark_{degree}', str(degree),
                             (.021*math.sin(a), FRONT-.00005, CENTER+.021*math.cos(a)), .00245)
        label.data.align_x = 'CENTER'
        label.data.align_y = 'CENTER'
        label.rotation_euler = (math.pi/2, a, 0)
    api['box']('pointer_plate', (.025, .003, .011), (0, -.0055, .0705), black)
    api['box']('index', (.00075, .0001, .006), (0, -.00705, .0685),
               white, 'fixed_reference', bevel=0)
    api['cylinder']('top_fitting', .0045, .006, (0, 0, .079), black, 'fixed_external')
    api['cylinder']('top_cap', .0038, .002, (0, 0, .083), silver, 'fixed_external')
    for side in (-1, 1):
        api['cylinder'](f'fastener_{side}', .0015, .0005, (side*.016, -.00425, .003),
                        black, 'visual_trim', front)
    tint = api['material']('IR_surface_visual_only', (.48, .22, .2), .18, .23)
    api['cylinder']('aperture_surface', APERTURE, .0006, (0, 0, CENTER), tint,
                    'visual_only', front)
    export_polarizer()


def check_polarizer(hit, assembly):
    """Measure the opening and ring stand-off on the evaluated native mesh."""
    def cast(x, z=CENTER):
        return hit((x, -.017, z), (0, 1, 0), assembly)

    on_axis = cast(0)[0] == POLARIZER+'__aperture_surface'
    radii = []
    for side in (-1, 1):
        low, high = 0., .016
        for _ in range(18):
            mid = (low+high)/2
            if cast(side*mid)[0] == POLARIZER+'__aperture_surface':
                low = mid
            else:
                high = mid
        radii.append(low)
    rim, front = cast(.017)
    back, base = cast(.019, .070)
    return dict(root=POLARIZER, clear_aperture_m=sum(radii), ring_exposed_m=base-front,
                aperture_axis_open=(on_axis and rim == POLARIZER+'__rotation_ring'
                                    and back == POLARIZER+'__slide_plate' and base > front
                                    and abs(sum(radii)-2*APERTURE) < .00001))


def export_polarizer():
    """A held slide, a passive rotor and a mechanical angle readout in radians."""
    root = ET.Element('mujoco', model=POLARIZER)
    ET.SubElement(root, 'compiler', angle='radian')
    ET.SubElement(root, 'option', timestep='.00005', integrator='implicitfast', cone='elliptic')
    world = ET.SubElement(root, 'worldbody')
    mount = ET.SubElement(world, 'body', name='slide_plate')
    ET.SubElement(mount, 'geom', name='pointer_plate', type='box', pos='0 -.0055 .0705',
                  size='.0125 .0015 .0055')
    ET.SubElement(mount, 'geom', name='top_fitting', type='cylinder', pos='0 0 .08', size='.0045 .004')
    ring = ET.SubElement(world, 'body', name='rotation_ring', pos=f'0 0 {CENTER}')
    ET.SubElement(ring, 'joint', name='polarizer_rotation', type='hinge', axis='0 1 0',
                  frictionloss='.001', damping='.0004', limited='false')
    ET.SubElement(ring, 'inertial', pos='0 -.0076 0', mass='.036',
                  diaginertia='7.31e-6 1.435e-5 7.31e-6')
    # Extruded annular sectors keep the opening clear without colliding
    # any interior optical elements, surface markings or screw details.
    assets = ET.SubElement(root, 'asset')
    for name, body, front, rear in [('plate', mount, -.004, .004), ('dial', ring, FRONT, -.0042)]:
        angles = [math.tau*j/32 for j in range(33)]
        if body is mount:
            corner = math.atan2(.025, CENTER)
            angles = sorted(angles+[corner, math.pi-corner, math.pi+corner, math.tau-corner])
        for i, (start, end) in enumerate(zip(angles, angles[1:])):
            vertices = []
            for a in (start, end):
                x, z = math.sin(a), math.cos(a)
                outer = RADIUS if body is ring else 1/max(abs(x)/.025, abs(z)/CENTER)
                for r in (APERTURE/math.cos(math.pi/32), outer):
                    for y in (front, rear):
                        vertices.extend((r*x, y, r*z+(CENTER if body is mount else 0)))
            part = f'{name}_{i}'
            ET.SubElement(assets, 'mesh', name=part, vertex=' '.join(map(str, vertices)))
            ET.SubElement(body, 'geom', type='mesh', name=part, mesh=part, rgba='.11 .12 .13 1',
                          solref='.001 1', solimp='.999 .9999 .00001')
    ET.SubElement(ring, 'site', name='zero_mark', pos='0 -.0111 .023', size='.00045')
    ET.SubElement(mount, 'site', name='index', pos='0 -.0071 .0685', size='.00045')
    ET.SubElement(ET.SubElement(root, 'sensor'), 'jointpos', name='mechanical_angle_rad',
                  joint='polarizer_rotation')
    ET.indent(root)
    dest = BUILD/'geometry/harrick_pwg_u1r.xml'
    dest.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(dest, encoding='utf-8', xml_declaration=True)
    return dest


def exercise_ring(src):
    """Two opposed pads on a force-limited rotary fixture turn the exposed annulus."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    root = ET.parse(src).getroot()
    arm = ET.SubElement(root.find('worldbody'), 'body', name='fixture',
                        pos=f'0 {FRONT-.0023} {CENTER}')
    ET.SubElement(arm, 'joint', name='push', type='slide', axis='0 1 0', damping='9')
    ET.SubElement(arm, 'joint', name='turn', type='hinge', axis='0 1 0', damping='.0004')
    for sign in (-1, 1):
        ET.SubElement(arm, 'geom', type='sphere', name=f'pad_{sign}', size='.002', mass='.012',
                      pos=f'{sign*.020} 0 0', solref='.001 1', solimp='.999 .9999 .00001')
    m = mj.MjModel.from_xml_string(ET.tostring(root, encoding='unicode'))
    d = mj.MjData(m)
    names = [m.geom(i).name for i in range(m.ngeom)]
    tip = m.joint('polarizer_rotation').qposadr[0]
    push, turn = (m.joint(k) for k in ('push', 'turn'))
    force = np.zeros(6)
    peak, depth, hold_contacts, drift = 0., 0., 0, 0.
    samples = []
    unexpected = set()

    def ramp(t, a, b):
        s = min(1., max(0., (t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(40000):
        t = i*m.opt.timestep
        approach = .0008*(ramp(t, .05, .22)-ramp(t, 1.48, 1.60))
        angle = math.pi/2*ramp(t, .30, 1.30)
        d.qfrc_applied[push.dofadr[0]] = np.clip(2000*(approach-d.qpos[push.qposadr[0]]), -2., 2.)
        effort = .25*(angle-d.qpos[turn.qposadr[0]])-.004*d.qvel[turn.dofadr[0]]
        d.qfrc_applied[turn.dofadr[0]] = np.clip(effort, -.01, .01)
        mj.mj_step(m, d)
        normal = 0.
        for k, contact in enumerate(d.contact):
            a, b = sorted((names[contact.geom1], names[contact.geom2]))
            if not (a.startswith('dial_') and b.startswith('pad_')):
                unexpected.add((a, b))
            mj.mj_contactForce(m, d, k, force)
            normal += float(force[0])
            depth = max(depth, float(-contact.dist))
        peak = max(peak, normal)
        degrees = math.degrees(d.sensordata[0])
        if i in (0, 5000, 16000, 28000, 33000, 39999):
            samples.append(dict(t_s=t, degrees=degrees, normal_N=normal))
        if i == 33000:
            released = degrees
        if i >= 33000:
            hold_contacts += d.ncon
            drift = max(drift, abs(degrees-released))

    end = math.degrees(d.qpos[tip])
    result = dict(mujoco=mj.__version__, source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  steps=i+1, dt_s=m.opt.timestep, limits_N_Nm=[2., .01], samples=samples,
                  final_deg=end, peak_total_normal_N=peak, peak_depth_m=depth, hold_s=.35,
                  release_drift_deg=drift, hold_contacts=hold_contacts, unexpected=sorted(unexpected),
                  warnings=[int(w.number) for w in d.warning])
    dest = BUILD/'evidence/polarizer_turn.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(result)
    # A fixture endpoint check only, not a manufacturer accuracy specification.
    if any(result['warnings']) or unexpected or hold_contacts or not peak or abs(end-90) > 1 or drift > 1:
        raise RuntimeError(f'Check contact and angular response in {dest}')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-ring', action='store_true')
    args = parser.parse_args()
    src = export_polarizer()
    if args.exercise_ring:
        exercise_ring(src)
