"""Unmounted Omega KHR-2/2-P pair from Bhatia, Methods, Cooling power.

Omega M1249 pp.2–3 specifies radial leads and full-area support, and rules
out trimming. Use the two-inch nominal diameter even though the emitter
is smaller. No heating pattern, circuit, bonding or adhesive law is inferred.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

HEATERS = {'KHR_2_2_P_WHITE': -.046, 'KHR_2_2_P_BLACK': .046}
RADIUS = .0254
THICKNESS = .000254
LEAD = .3048
WIRE_R = .00065
SUPPORT = .008
STOCK_Z = SUPPORT+THICKNESS/2
EDGES = {'left': -.021, 'right': .021}
LEADS = {'lead_a': -.002, 'lead_b': .002}


def build_heaters(api, origin):
    amber = api['material']('KHR amber polyimide',(.58,.193,.026),.26,.28)
    insulation = api['material']('KHR insulated lead',(.046,.041,.040),.02,.51)
    for name, y in HEATERS.items():
        api['root'](name, (origin[0], origin[1]+y, 0))
        support = api['box']('support',(.37,.034,SUPPORT),(.150,0,SUPPORT/2),
                             api['CASE'],'stock_support',bevel=.00035)
        support['geometry_basis'] = 'Reconstruction stand. Exposes two edges for upper and lower pads.'
        foil = api['cylinder']('foil', RADIUS, THICKNESS, (0,0,STOCK_Z), amber, 'unmounted_heater')
        foil['geometry_basis'] = '2 in nominal OD. 0.010 in sheet except at lead exit. No fitted face.'
        exit_pad = api['box']('lead_exit',(.009,.010,.00136),(.0209,0,SUPPORT+THICKNESS+.00068),
                              amber,'lead_transition',bevel=.00028)
        exit_pad['geometry_basis'] = 'Radial lead exit per M1249. Local reinforcement estimated.'
        for key, pos in LEADS.items():
            wire = api['cylinder'](key,WIRE_R,LEAD,(RADIUS+LEAD/2,pos,SUPPORT+WIRE_R),
                                   insulation,'insulated_lead',(0,math.pi/2,0))
            wire['geometry_basis'] = '12 in lead per M1249. Gauge and spacing estimated.'
    export_heaters()


def check_heaters(objects):
    checks = []
    for root in HEATERS:
        emitter = 'COOLER_'+root.split('_')[-1]+'__emitter_copper'
        copper = objects[emitter].dimensions.x
        foil = objects[root+'__foil'].dimensions
        lengths = [max(objects[root+'__'+key].dimensions) for key in LEADS]
        excess = max(0.,(foil.x-copper)/2)
        checks.append(dict(root=root,emitter=emitter,diameter_m=foil.x,thickness_m=foil.z,
                           lead_lengths_m=lengths,copper_diameter_m=copper,radial_overhang_m=excess,
                           unsupported_area_m2=max(0.,math.pi*(foil.x**2-copper**2)/4),
                           fit=foil.x<=copper))
    return checks


def export_heaters():
    """Rigid sheet approximations on free joints, with articulated trailing leads."""
    root = ET.Element('mujoco',model='khr_heaters')
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.00005',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.0005 1',solimp='.999 .9999 .000005')
    world = ET.SubElement(root,'worldbody')
    count = 8
    length = LEAD/count
    for name,y in HEATERS.items():
        ET.SubElement(world,'geom',name=name+'__support',type='box',pos=f'.150 {y} {SUPPORT/2}',
                      size=f'.185 .017 {SUPPORT/2}',rgba='.55 .54 .52 1')
        disk = ET.SubElement(world,'body',name=name,pos=f'0 {y} {STOCK_Z}')
        ET.SubElement(disk,'freejoint',name=name+'__pose')
        ET.SubElement(disk,'geom',type='cylinder',name=name+'__foil',size=f'{RADIUS} {THICKNESS/2}',
                      mass='.001',rgba='.83 .38 .055 1')
        ET.SubElement(disk,'geom',type='box',name=name+'__lead_exit',pos=f'.0209 0 {THICKNESS/2+.00068}',
                      size='.0045 .005 .00068',mass='.00018',rgba='.71 .31 .05 1')
        for side,delta in EDGES.items():
            ET.SubElement(disk,'site',name=name+'__grip_'+side,pos=f'0 {delta} 0',size='.00015')
        for key,pos in LEADS.items():
            parent = disk
            for i in range(count):
                offset = f'{RADIUS} {pos} {WIRE_R-THICKNESS/2}' if not i else f'{length} 0 0'
                link = ET.SubElement(parent,'body',pos=offset)
                # A few passive vertical bends approximate drag during the
                # short lift. They do not model arbitrary routing or strain.
                ET.SubElement(link,'joint',type='hinge',axis='0 1 0',range='-.6 .6',
                              stiffness='.0003',damping='.000008')
                ET.SubElement(link,'geom',name=f'{name}__{key}_{i}',type='capsule',
                              fromto=f'{WIRE_R} 0 0 {length-WIRE_R} 0 0',size=str(WIRE_R),
                              mass=str(.0012/count),rgba='.12 .12 .11 1')
                parent = link
            ET.SubElement(parent,'site',name=f'{name}__{key}_end',pos=f'{length} 0 0',size='.0002')
    dest = BUILD/'geometry/khr_heaters.xml'
    dest.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(dest,encoding='utf-8',xml_declaration=True)
    return dest


def exercise_edges(src):
    """Lift and replace unpowered stock. Only the external pad stages receive forces."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    xml = ET.parse(src).getroot()
    world = xml.find('worldbody')
    for name,y in HEATERS.items():
        lift = ET.SubElement(world,'body',name=name+'_fixture',pos=f'0 {y} {STOCK_Z}')
        ET.SubElement(lift,'joint',type='slide',name=name+'_lift',axis='0 0 1',damping='7')
        ET.SubElement(lift,'inertial',mass='.018',pos='0 0 0',diaginertia='1e-5 1e-5 1e-5')
        for jaw,s in [('upper',1),('lower',-1)]:
            pad = ET.SubElement(lift,'body',pos=f'0 0 {s*(.0013+THICKNESS/2)}')
            ET.SubElement(pad,'joint',type='slide',name=name+'_'+jaw,axis=f'0 0 {-s}',damping='5')
            for side,delta in EDGES.items():
                ET.SubElement(pad,'geom',type='box',name=f'{name}__pad_{side}_{jaw}',
                              pos=f'0 {delta} 0',size='.004 .002 .001',mass='.002')
    m = mj.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'))
    d = mj.MjData(m)
    names = [m.geom(i).name for i in range(m.ngeom)]
    drives, result = {}, {}
    for name in HEATERS:
        joints = [m.joint(name+'_'+part) for part in ('lift','upper','lower')]
        drives[name] = ([j.qposadr[0] for j in joints], [j.dofadr[0] for j in joints])
        result[name] = dict(samples=[],peak_normal_N={},peak_depth_m=0.,hold_drift_m=0.,
                            min_hold_N=None,hold_pad_contacts=0)
    limits = np.array([1.,.25,.25])
    weight = 9.81*np.array([.026,-.004,.004])
    force = np.zeros(6)
    unexpected, released = set(), {}

    def ramp(t,a,b):
        s = min(1,max(0,(t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(36000):
        t = i*m.opt.timestep
        for j,(pos,dv) in enumerate(drives.values()):
            u = t-.1*j
            grip = .00042*(ramp(u,.05,.25)-ramp(u,1.12,1.3))
            height = .006*(ramp(u,.3,.6)-ramp(u,.77,1.07))
            command = np.array([4000,1200,1200])*(np.array([height,grip,grip])-d.qpos[pos])
            command[0] -= 14*d.qvel[dv[0]]
            d.qfrc_applied[dv] = np.clip(command+weight,-limits,limits)
        mj.mj_step(m,d)
        loads = {name:{} for name in HEATERS}
        for k,c in enumerate(d.contact):
            a,b = sorted((names[c.geom1],names[c.geom2]))
            owner, token = a.split('__')
            other, region = b.split('__')
            if owner!=other:
                unexpected.add(a+'/'+b)
                continue
            if token=='foil' and region.startswith('pad_'):
                key = region
            elif token=='foil' and region=='support':
                key = 'sheet_support'
            elif token.startswith(('lead_a_', 'lead_b_')) and region=='support':
                key = 'lead_support'
            else:
                unexpected.add(a+'/'+b)
                continue
            mj.mj_contactForce(m,d,k,force)
            loads[owner][key] = loads[owner].get(key,0.)+float(force[0])
            row = result[owner]
            row['peak_depth_m'] = max(row['peak_depth_m'],-float(c.dist))
            if i>=29000 and token=='foil' and region.startswith('pad_'):
                row['hold_pad_contacts'] += 1
        for name,row in result.items():
            for key,value in loads[name].items():
                row['peak_normal_N'][key] = max(value,row['peak_normal_N'].get(key,0.))
            xyz = d.body(name).xpos
            if i in (800,5500,9000,14500,25000,29000,35999):
                row['samples'].append(dict(t_s=t,xyz_m=xyz.tolist(),normal_N=loads[name]))
            if i==29000:
                released[name] = xyz.copy()
            if i>=29000:
                support = loads[name].get('sheet_support',0.)
                row['min_hold_N'] = support if row['min_hold_N'] is None else min(row['min_hold_N'],support)
                row['hold_drift_m'] = max(row['hold_drift_m'],float(np.linalg.norm(xyz-released[name])))

    report = dict(mujoco=mj.__version__,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  dt_s=m.opt.timestep,steps=i+1,limits_N=limits.tolist(),hold_s=.35,stock=result,
                  warnings=[int(w.number) for w in d.warning],unexpected=sorted(unexpected))
    dest = BUILD/'evidence/heater_edges.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)
    for row in result.values():
        lifted = row['samples'][3]
        if (unexpected or any(report['warnings']) or row['hold_pad_contacts'] or row['min_hold_N']<=0
                or lifted['xyz_m'][2]-STOCK_Z<.005 or 'sheet_support' in lifted['normal_N']
                or any(lifted['normal_N'].get(f'pad_{side}_{jaw}',0.)<=0
                       for side in EDGES for jaw in ('upper','lower'))):
            raise RuntimeError(f'Check edge contacts, lift and reseating in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-edges',action='store_true')
    args=parser.parse_args()
    src=export_heaters()
    if args.exercise_edges:
        exercise_edges(src)
