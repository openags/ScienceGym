"""Bhatia reference RTD meter end, in the selected four-wire configuration.

Keithley Model 2000 User's Manual 2000-900J, Figs. 2-1 and 2-6: front
SENSE and INPUT pairs. The separate current jack is outside the RTD path.
https://download.tek.com/manual/2000-900_J-Aug2010_User.pdf
Rack dimensions (W,D,H) 213,370,89 mm from specifications p. 5:
https://download.tek.com/datasheet/2000-DMM-Data-Sheet-1KW612970.pdf
Banana termination precedent (5805). The reconstructed tips are generic.
https://download.tek.com/datasheet/PA-209%28January2014%29%285805%29_3.pdf

Port pitch, 4.10 mm bore, 22 mm socket depth, grip, mass, friction,
springs and all housing details are estimates. Four free plug ends represent
only the local interface. Cable routing, strain relief, electrical continuity,
front/rear selector operation and measurements remain outside this model.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD


ROOT_ID = 'KEITHLEY_2000'
PAIRS = {'sense_hi': (.072, .069), 'sense_lo': (.072, .050),
         'input_hi': (.091, .069), 'input_lo': (.091, .050)}
JACKS = {**PAIRS, 'amps': (.091, .031)}
FACE = -.185
BORE = .00205
DEPTH = .022
RIM = .0065


def panel_boxes():
    """A backing plate and surrounding frame, with no solid behind the bores."""
    yield 'housing', (.213, .348, .089), (0, .011, .0445)
    yield 'fascia', (.166, .018, .089), (-.0235, -.172, .0445)
    for i,(a,b) in enumerate(((.0595,.0655),(.0785,.0845),(.0975,.1065))):
        yield f'edge_{i}', (b-a,.018,.089), ((a+b)/2,-.172,.0445)
    for name,x,low in [('sense',.072,.0435),('input',.091,.0245)]:
        gaps=[(0,low),(.0565,.0625),(.0755,.089)]
        if name=='input':
            gaps.append((.0375,.0435))
        for i,(a,b) in enumerate(gaps):
            yield f'{name}_web_{i}', (.013,.018,b-a), (x,-.172,(a+b)/2)


def build_meter(api, xyz):
    """Use the cooling scene's authoring primitives and stable part IDs."""
    api['root'](ROOT_ID,xyz)
    box,ring,cylinder,label = (api[k] for k in ('box','ring','cylinder','label'))
    case,white,dark,metal,red = (api[k] for k in ('CASE','WHITE','DARK','BRUSH','RED'))
    front = (math.pi/2,0,0)
    for name,size,pos in panel_boxes():
        box(name,size,pos,case,bevel=.00025)
    box('display',(.160,.001,.043),(-.0235,-.1815,.064),api['GLASS'])
    label('brand','KEITHLEY',(-.099,-.1821,.079),.0045)
    label('model','2000 MULTIMETER',(.018,-.1821,.045),.003)
    for x,name in ((.072,'SENSE'),(.091,'INPUT')):
        label('label_'+name,name,(x-.006,-.1811,.079),.003,dark)
    for z,text in ((.069,'HI'),(.050,'LO'),(.031,'A')):
        label('legend_'+text,text,(.080,-.1811,z),.0025,dark)
    for name,x,z,text in [('inputs_front',.072,.031,'INPUTS'),('power',-.093,.011,'POWER')]:
        cylinder(name,.004,.003,(x,-.1825,z),white,'fixed_control',front)
        label(name+'_label',text,(x-.006,-.1811,z+.006),.0028,dark)
    for i,key in enumerate(('DCV','ACV','DCI','ACI','Ω2','Ω4','FREQ','TEMP')):
        x=-.073+.0135*i
        name='ohm4' if key=='Ω4' else 'function_'+str(i)
        cylinder(name,.0046,.003,(x,-.1825,.034),dark,'fixed_control',front)
        label(name+'_label',key,(x-.003,-.1841,.033),.0025)
    for name,z in (('SHIFT',.034),('LOCAL',.023)):
        cylinder(name,.0025,.002,(-.093,-.182,z),dark,'fixed_control',front)
        label(name+'_label',name,(-.104,-.1812,z),.002,dark)
    for name,z,text in (('range_up',.034,'▲'),('range_auto',.022,'AUTO'),('range_down',.011,'▼')):
        box(name,(.012,.002,.005),(.046,-.182,z),white,'fixed_control')
        label(name+'_label',text,(.042,-.1831,z-.0007),.002,dark)
    for row,keys in enumerate((('EX TRIG','TRIG','STORE','RECALL','FILTER','REL','<','>'),
                               ('OPEN','CLOSE','STEP','SCAN','DIGITS','RATE','EXIT','ENTER'))):
        for i,key in enumerate(keys):
            x,z=-.073+.0135*i,.021-.010*row
            box('action_'+str(8*row+i),(.013,.002,.005),(x,-.182,z),white,'fixed_control')
            label('action_label_'+str(8*row+i),key,(x-.0047,-.1831,z-.0007),.002,dark)
    corners=[]
    for name,(x,z) in JACKS.items():
        # Fill the square panel cutouts up to the round socket housings.
        for quadrant in range(4):
            a=quadrant*math.pi/2
            def point(angle,r=RIM):
                return ((x+r*math.cos(a+angle))*1000,(z+r*math.sin(a+angle))*1000)
            contour=[point(math.pi/4,RIM*math.sqrt(2))]
            contour.extend(point(i*math.pi/64) for i in range(32,-1,-1))
            corners.append((contour,0,.3))
        color=red if name.endswith('hi') else dark
        port=ring(name,BORE,RIM,DEPTH,(x,FACE+DEPTH/2,z),color,'banana_jack')
        port.rotation_euler=front
        port['geometry_basis']='Fig. 2-1 topology. Estimated jack and bore dimensions.'
        if name not in PAIRS:
            continue
        # Unplugged inspection pose. Inputs to the mechanical test start seated.
        i=list(PAIRS).index(name)
        gx=(-1.5+i)*.028
        cylinder(name+'_grip',.0055,.024,(gx,-.245,.0055),color,'plug_grip',front)
        cylinder(name+'_plug',.002,.018,(gx,-.224,.0055),metal,'banana_pin',front)
        cylinder(name+'_boot',.003,.008,(gx,-.261,.0055),dark,'strain_relief_boot',front)
    api['profile_part']('jack_bezels',(0,-.1807,0),case,'structural',corners).rotation_euler=front
    export_meter()


def export_meter():
    """Passive local test model, with contact retention and no plug-to-meter joints."""
    def vec(v):
        return ' '.join(f'{x:.10g}' for x in v)

    root=ET.Element('mujoco',model='keithley2000_rtd')
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.00005',integrator='implicitfast',cone='elliptic')
    world=ET.SubElement(root,'worldbody')
    meter=ET.SubElement(world,'body',name='meter')
    def geom(body,name,kind,pos,size=None,**kw):
        if size:
            kw['size']=vec(size)
        ET.SubElement(body,'geom',type=kind,name=name,pos=vec(pos),solref='.001 1',
                      solimp='.999 .9999 .00001',**kw)
    for name,size,pos in panel_boxes():
        geom(meter,name,'box',pos,[s/2 for s in size])

    # Tangent faces preserve the open bore and use primitive capsule/box
    # contacts for the sub-millimetre sliding leaves.
    angle=2*math.pi/24
    middle=(RIM+BORE)/2
    for name,(x,z) in JACKS.items():
        color='.78 .07 .04 1' if name.endswith('hi') else '.12 .13 .14 1'
        for i in range(24):
            a=i*angle
            geom(meter,f'{name}_rim_{i}','box',
                 (x+middle*math.cos(a),FACE+DEPTH/2,z-middle*math.sin(a)),
                 ((RIM-BORE)/2,DEPTH/2,RIM*math.tan(angle/2)),rgba=color,euler=vec((0,a,0)))
        ET.SubElement(meter,'site',name=name,pos=vec((x,FACE,z)),size='.00025')
        if name not in PAIRS:
            continue
        plug=ET.SubElement(world,'body',name=name+'_lead',pos=vec((x,FACE-.0001,z)))
        ET.SubElement(plug,'freejoint',name=name+'_pose')
        for part,y,r,length,mass,rgba in [('grip',-.012,.0055,.024,.004,color),
                ('boot',-.028,.003,.008,.0007,'.12 .13 .14 1'),
                ('plug',.009,.0016,.018,.0018,'.8 .8 .8 1')]:
            geom(plug,name+'_'+part,'cylinder',(0,y,0),(r,length/2),euler=vec((math.pi/2,0,0)),
                 mass=str(mass),rgba=rgba)
        ET.SubElement(plug,'site',name=name+'_grasp',pos='0 -.012 0',size='.0003')
        ET.SubElement(plug,'site',name=name+'_tip',pos='0 .018 0',size='.00025')
        # Four sprung longitudinal contacts model radial compliance of a
        # generic banana termination. The rounded leaves cam inward at entry.
        for i,(dx,dz) in enumerate(((1,0),(-1,0),(0,1),(0,-1))):
            leaf=ET.SubElement(plug,'body',name=f'{name}_leaf_{i}')
            ET.SubElement(leaf,'joint',type='slide',axis=vec((dx,0,dz)),
                          range='-.0004 .00025',springref='.00012',stiffness='2500',damping='.8')
            geom(leaf,f'{name}_spring_{i}','capsule',(.00165*dx,.009,.00165*dz),(.0004,.005),
                 euler=vec((math.pi/2,0,0)),mass='.00012',rgba='.72 .72 .7 1')

    ET.indent(root)
    folder=BUILD/'geometry'
    folder.mkdir(parents=True,exist_ok=True)
    ET.ElementTree(root).write(folder/'keithley2000_rtd.xml',encoding='utf-8',xml_declaration=True)


def exercise_input_hi():
    """Cycle one free plug using a force-limited fixture. No plug forces or pose edits."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    src = BUILD / 'geometry/keithley2000_rtd.xml'
    xml = ET.parse(src).getroot()
    x, z = PAIRS['input_hi']
    car = ET.SubElement(xml.find('worldbody'), 'body', name='fixture', pos=f'{x} {FACE-.0121} {z}')
    ET.SubElement(car, 'joint', type='slide', axis='0 -1 0', name='pull', damping='20')
    ET.SubElement(car, 'inertial', mass='.02', pos='0 0 0', diaginertia='1e-6 1e-6 1e-6')
    for side, sign in (('left', -1), ('right', 1)):
        pad = ET.SubElement(car, 'body', name=side, pos=f'{sign*.0086} 0 0')
        ET.SubElement(pad, 'joint', name=side, type='slide', axis=f'{-sign} 0 0', damping='16')
        ET.SubElement(pad, 'geom', name='pad_'+side, type='box', size='.003 .010 .0025',
                      mass='.018', friction='1 .001 .0001', condim='4',
                      solref='.001 1', solimp='.999 .9999 .00001')
    m = mj.MjModel.from_xml_string(ET.tostring(xml, encoding='unicode'))
    d = mj.MjData(m)
    mj.mj_forward(m, d)
    joints = [m.joint(n) for n in ('pull', 'left', 'right')]
    pos = [j.qposadr[0] for j in joints]
    dv = [j.dofadr[0] for j in joints]
    names = [m.geom(i).name for i in range(m.ngeom)]
    tips = {k: d.site(k+'_tip').xpos for k in PAIRS}
    peak, depth, window, samples = {}, {}, {}, []
    force = np.zeros(6)
    limits = np.array([7, 3, 3])
    gains = np.array([10000, 4200, 4200])
    shallowest = {k: float(v[1]-FACE) for k, v in tips.items()}
    hold_pad_contacts = 0
    failure = None

    def ramp(t, a, b):
        s = min(1, max(0, (t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(40000):
        t = i*m.opt.timestep
        pinch = .00065*(ramp(t, .11, .25)-ramp(t, 1.45, 1.58))
        pull = .024*(ramp(t, .30, .78)-ramp(t, .9, 1.38))
        u = gains*(np.array([pull, pinch, pinch])-d.qpos[pos])
        u[0] -= 25*d.qvel[dv[0]]
        d.qfrc_applied[dv] = np.clip(u, -limits, limits)
        mj.mj_step(m, d)
        # Positions and contact forces both refer to the beginning of step i.
        loads = {}
        for k, c in enumerate(d.contact):
            a, b = names[c.geom1], names[c.geom2]
            if 'pad_' in a or 'pad_' in b:
                key = a+'/'+b
                if i >= 33000:
                    hold_pad_contacts += 1
            elif '_rim_' in a or '_rim_' in b:
                key = (a if '_rim_' in a else b).split('_rim_')[0]
            else:
                key = a+'/'+b
            mj.mj_contactForce(m, d, k, force)
            loads[key] = loads.get(key, 0)+float(force[0])
            if c.dist < depth.get(key, [0])[0]:
                depth[key] = [float(c.dist), round(t, 6)]
        for name, val in loads.items():
            if val > peak.get(name, [0])[0]:
                peak[name] = [val, round(t, 5)]
        for key, loc in tips.items():
            shallowest[key] = min(shallowest[key], float(loc[1]-FACE))
            if i >= 33000:
                w = window.setdefault(key, dict(start=loc.tolist(), max_drift_m=0.,
                                                 min_normal_N=loads.get(key, 0.)))
                w['max_drift_m'] = max(w['max_drift_m'], float(np.linalg.norm(loc-w['start'])))
                w['min_normal_N'] = min(w['min_normal_N'], loads.get(key, 0.))
        if max(loads.values(), default=0) > 100:
            failure = f'abnormal force at {t} s'
            break
        if i in (2000, 5600, 11200, 16800, 22400, 27200, 28800, 32000, 39996):
            samples.append(dict(t=t, tip_m={k: v.tolist() for k, v in tips.items()}, normal_N=loads))

    result = dict(mujoco=mj.__version__, source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  fixture='two opposing 18 g contact pads on a 20 g axial slide at INPUT HI',
                  limits_N=limits.tolist(), dt_s=m.opt.timestep, samples=samples, steps=i+1,
                  peak_normal_N_s=peak, deepest_m_s=depth, minimum_insertion_m=shallowest,
                  free_hold_s=max(0, i+1-33000)*m.opt.timestep, free_hold=window,
                  hold_pad_contacts=hold_pad_contacts, warnings=[int(v.number) for v in d.warning],
                  failure=failure)
    outfile = BUILD / 'evidence/rtd_input_hi.json'
    outfile.parent.mkdir(exist_ok=True)
    outfile.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(outfile)
    if failure or any(result['warnings']) or hold_pad_contacts or shallowest['input_hi'] >= 0 or any(
            loc[1] <= FACE or window[k]['min_normal_N'] <= 0 or (k != 'input_hi' and shallowest[k] <= 0)
            for k, loc in tips.items()):
        raise RuntimeError('Check INPUT HI excursion, release, retention and warnings in '+str(outfile))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-input-hi', action='store_true',
                        help='Run a two-second MuJoCo pull and return fixture on INPUT HI')
    args = parser.parse_args()
    export_meter()
    if args.exercise_input_hi:
        exercise_input_hi()
