"""Temporary PE tube supports for the Bhatia assembly sequence.

Supplementary Note 2 gives 76/102 mm diameters and aluminized Mylar
around the curved surface. Height and wrap thickness follow the existing
reconstruction. The two fixed locators and test grippers are new fixtures.
The 32-sided contact envelope spans 102.06 mm across opposite vertices
and about 101.569 mm at the grip faces. The 0.246 mm radial chord error
exceeds the 30 µm wrap. This model cannot resolve the film separately.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

RACK = 'PE_STORAGE'
SLOTS = {'white': -.08, 'black': .08}
BASE = (.32, .16, .012)
PIN_R, PIN_H = .035, .015
INNER, OUTER, WRAP, HEIGHT = .038, .051, .00003, .057
SIDES = {'left': -1, 'right': 1}
SEGMENTS = 32


def tube_id(slot):
    return f'COOLER_{slot.upper()}__PE_support'


def build_storage(api, xyz):
    """Show vacant slots. The two actual tubes remain on their assemblies."""
    api['root'](RACK, xyz)
    base = api['box']('base', BASE, (0,0,BASE[2]/2), api['CASE'], 'temporary_support', bevel=.002)
    base['geometry_basis'] = 'Reconstructed two-place stand for cut PE tubes, not raw stock.'
    for slot,x in SLOTS.items():
        pin = api['cylinder']('locator_'+slot, PIN_R, PIN_H, (x,0,BASE[2]+PIN_H/2),
                              api['BRUSH'], 'passive_locator')
        pin['geometry_basis'] = 'Inferred low locator inside the 76 mm bore.'
        pin['contact_target'] = tube_id(slot)
        api['box']('tag_'+slot,(.071,.018,.0006),(x,-.064,BASE[2]+.0003),
                   api['DARK' if slot=='black' else 'WHITE'],'visual_label',bevel=.0002)
        text = api['label']('label_'+slot,slot.upper(),(x,-.064,BASE[2]+.00065),.010,
                            api['WHITE' if slot=='black' else 'DARK'],front=False)
        text.data.align_x = 'CENTER'
        text.data.align_y = 'CENTER'
    export_storage()


def check_storage(objects):
    checks = []
    base = objects[RACK+'__base']
    for slot in SLOTS:
        tube = objects[tube_id(slot)]
        wrap = objects[tube.name+'_mylar']
        pin = objects[RACK+'__locator_'+slot]
        tag = objects[RACK+'__label_'+slot]
        inner = min(math.hypot(v.co.x,v.co.y) for v in tube.data.vertices)
        gap = inner-pin.dimensions.x/2
        foot = pin.location.z-pin.dimensions.z/2
        radius = wrap.dimensions.x/2
        inside = all(abs(pin.location[i]-base.location[i])+radius < base.dimensions[i]/2
                     for i in (0,1))
        separated = abs(pin.location.x) > radius and abs(pin.location.x-tag.location.x)<1e-6
        checks.append(dict(tube=tube.name,base=base.name,locator=pin.name,label=tag.name,
                           outer_diameter_m=tube.dimensions.x,inner_diameter_m=inner*2,
                           height_m=tube.dimensions.z,wrapped_diameter_m=2*radius,
                           radial_clearance_m=gap,locator_height_m=pin.dimensions.z,
                           supported_geometry=(gap>0 and inside and separated and
                              abs(foot-base.location.z-base.dimensions.z/2)<1e-6 and
                              0<pin.dimensions.z<tube.dimensions.z)))
    return checks


def export_storage():
    """Local occupied configuration. No rack-to-tube joint or retention force."""
    def vec(v):
        return ' '.join(f'{a:.12g}' for a in v)

    root = ET.Element('mujoco', model=RACK)
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    # Use convex sectors, not a solid cylinder. The central opening remains free.
    a = math.pi/SEGMENTS
    vertices = [(r*math.cos(t),r*math.sin(t),z)
                for t in (-a,a) for r in (INNER/math.cos(a),OUTER+WRAP)
                for z in (-HEIGHT/2,HEIGHT/2)]
    ET.SubElement(ET.SubElement(root,'asset'),'mesh',name='sector',
                  vertex=vec(value for p in vertices for value in p))
    world = ET.SubElement(root,'worldbody')
    ET.SubElement(world,'geom',name=RACK+'__base',type='box',size=vec(s/2 for s in BASE),
                  pos=vec((0,0,BASE[2]/2)))
    # Estimated 950 kg/m³ PE. The light surface wrap is part of the contact
    # envelope. No peel, plastic deformation or coating damage model.
    mass = math.pi*(OUTER**2-INNER**2)*HEIGHT*950
    transverse = mass*(3*(OUTER**2+INNER**2)+HEIGHT**2)/12
    axial = mass*(OUTER**2+INNER**2)/2
    for slot,x in SLOTS.items():
        ET.SubElement(world,'geom',type='cylinder',name=RACK+'__locator_'+slot,
                      size=vec((PIN_R,PIN_H/2)),pos=vec((x,0,BASE[2]+PIN_H/2)))
        name = tube_id(slot)
        tube = ET.SubElement(world,'body',name=name,pos=vec((x,0,BASE[2]+HEIGHT/2)))
        ET.SubElement(tube,'freejoint',name=name+'_pose')
        ET.SubElement(tube,'inertial',mass=str(mass),pos='0 0 0',
                      diaginertia=vec((transverse,transverse,axial)))
        for i in range(SEGMENTS):
            ET.SubElement(tube,'geom',name=f'{slot}_wall_{i}',type='mesh',mesh='sector',
                          euler=vec((0,0,2*i*a)),friction='.55 .001 .0001',
                          rgba='.85 .85 .88 1' if slot=='white' else '.30 .30 .33 1')
        for side,sign in SIDES.items():
            ET.SubElement(tube,'site',name=name+'__grip_'+side,size='.0005',
                          pos=vec((sign*(OUTER+WRAP)*math.cos(a),0,0)))
    path = BUILD/'geometry/pe_storage.xml'
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_slots(src):
    """Drive only external pads. Check each tube clears its post and rests again."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    xml = ET.parse(src).getroot()
    world = xml.find('worldbody')
    for slot,x in SLOTS.items():
        car = ET.SubElement(world,'body',pos=f'{x} 0 {BASE[2]+HEIGHT/2}')
        ET.SubElement(car,'inertial',pos='0 0 0',mass='.08',diaginertia='.0002 .0002 .0002')
        ET.SubElement(car,'joint',type='slide',name=slot+'_lift',axis='0 0 1',damping='10')
        for side,sign in SIDES.items():
            pad = ET.SubElement(car,'body',pos=f'{sign*(OUTER+WRAP+.0055)} 0 0')
            ET.SubElement(pad,'joint',type='slide',name=slot+'_'+side,axis=f'{-sign} 0 0',damping='14')
            ET.SubElement(pad,'geom',type='box',name=slot+'_pad_'+side,size='.005 .011 .012',
                          mass='.03',friction='.55 .001 .0001')
    m = mj.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'))
    d = mj.MjData(m)
    drives, tubes, result = {}, {}, {}
    for slot in SLOTS:
        joints = [m.joint(slot+'_'+j) for j in ('lift','left','right')]
        drives[slot] = ([j.qposadr[0] for j in joints],[j.dofadr[0] for j in joints])
        tubes[slot] = d.body(tube_id(slot))
        result[slot] = dict(mass_kg=float(m.body(tube_id(slot)).mass[0]),samples=[],
                            peaks_N={},peak_depth_m=0.,hold_pad_contacts=0,min_support_N=None,
                            hold_drift_m=0.)
    limits = np.array([10.,6.,6.])
    names = [m.geom(i).name for i in range(m.ngeom)]
    force = np.zeros(6)
    unexpected, release = set(), {}

    def ramp(t,a,b):
        s = min(1.,max(0.,(t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(20000):
        t = i*m.opt.timestep
        for n,(pos,dv) in enumerate(drives.values()):
            u = t-.12*n
            pinch = .00165*(ramp(u,.06,.30)-ramp(u,1.17,1.45))
            height = .032*(ramp(u,.34,.67)-ramp(u,.8,1.13))
            cmd = np.array([12000,5000,5000])*(np.array([height,pinch,pinch])-d.qpos[pos])
            cmd[0] += .14*9.81-50*d.qvel[dv[0]]
            d.qfrc_applied[dv] = np.clip(cmd,-limits,limits)
        mj.mj_step(m,d)
        loads = {slot:{} for slot in SLOTS}
        for k,c in enumerate(d.contact):
            a,b = names[c.geom1],names[c.geom2]
            if '_wall_' in b:
                a,b = b,a
            slot = a.split('_wall_')[0]
            if slot not in SLOTS or b not in (RACK+'__base',slot+'_pad_left',slot+'_pad_right'):
                unexpected.add(a+'/'+b)
                continue
            key = 'support' if b == RACK+'__base' else b.split('_')[-1]
            mj.mj_contactForce(m,d,k,force)
            loads[slot][key] = loads[slot].get(key,0.)+float(force[0])
            row = result[slot]
            row['peak_depth_m'] = max(row['peak_depth_m'],-float(c.dist))
            if i>=16500 and key!='support':
                row['hold_pad_contacts'] += 1
        for slot,row in result.items():
            for key,value in loads[slot].items():
                row['peaks_N'][key] = max(row['peaks_N'].get(key,0.),value)
            body = tubes[slot]
            z = body.xmat[8]
            bottom = body.xpos[2]-abs(z)*HEIGHT/2-(OUTER+WRAP)*math.sqrt(max(0.,1-z*z))
            if i in (400,3200,7950,13000,16500,19999):
                row['samples'].append(dict(t_s=t,xyz_m=body.xpos.tolist(),normal_N=loads[slot],
                                           post_clearance_m=float(bottom-BASE[2]-PIN_H)))
            if i==16500:
                release[slot] = body.xpos.copy()
            if i>=16500:
                load = loads[slot].get('support',0.)
                row['min_support_N'] = load if row['min_support_N'] is None else min(load,row['min_support_N'])
                row['hold_drift_m'] = max(row['hold_drift_m'],float(np.linalg.norm(body.xpos-release[slot])))
    report = dict(mujoco=mj.__version__,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  dt_s=m.opt.timestep,steps=i+1,limits_N=limits.tolist(),hold_s=.35,slots=result,
                  warnings=[int(w.number) for w in d.warning],unexpected=sorted(unexpected))
    dest = BUILD/'evidence/pe_storage.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)
    for slot,row in result.items():
        high = row['samples'][2]
        x,y,z = row['samples'][-1]['xyz_m']
        if (unexpected or any(report['warnings']) or row['hold_pad_contacts'] or row['min_support_N']<=0
                or high['post_clearance_m']<=0 or set(high['normal_N'])!=set(SIDES)
                or math.hypot(x-SLOTS[slot],y)>=INNER-PIN_R):
            raise RuntimeError(f'Inspect PE tube grip, post clearance and seating in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-slots',action='store_true')
    args=parser.parse_args()
    src=export_storage()
    if args.exercise_slots:
        exercise_slots(src)
