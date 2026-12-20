"""Five-port U30-NRC option for the HOBO U30 of Bhatia SI Note 7.

Onset 11866-M pp.1–3, 5, 9: envelope, hinged cover, two latches with
padlock eyes, bottom routing and RJ-12 smart sensor sockets.
https://www.hobodataloggers.com/content/files/resources-documents/11866-M-U30-NRC-Manual.pdf

The installation view omits padlocks and removable weatherproof cable
channels. Hook profiles, pivot placement, stops, springs, socket and cable
entry dimensions are mechanical estimates from the drawings. No power,
sensor identity, weather sealing or measurement is inferred.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

LOGGER = 'HOBO_U30_NRC'
HINGE = (-.0853, -.037)
PIVOT = (.083, -.051)
HEIGHTS = {'lower':.049, 'upper':.142}
PORTS = [-.036 + i*.013 for i in range(5)]
DOOR_PARTS = ('door', 'latch_', 'pivot_', 'tab_', 'catch_', 'brand', 'ridge_', 'model', 'type',
              'leaf_', 'moving_eye_', 'onset')


def fixed():
    """Shell, exposed stops, cable entry frame and accessible mating surfaces."""
    yield 'back', (.145,.005,.1817), (0,.05655,.09785)
    yield 'top', (.145,.088,.005), (0,.01005,.1862)
    for s in (-1,1):
        yield f'side_{s}', (.005,.088,.1717), (.07*s,.01005,.09785)
    # Twin cable access windows. Channel inserts are removed before wiring.
    for i,(a,b) in enumerate(((-.0725,-.052),(.036,.0725))):
        yield f'base_{i}', (b-a,.088,.005), ((a+b)/2,.01005,.0095)
    for i,(a,b) in enumerate(((-.03395,-.024),(-.008,-.004),(.012,.05405))):
        yield f'base_web_{i}', (.088,b-a,.005), (-.008,(a+b)/2,.0095)
    # Battery and protective inner enclosure are closed envelopes only.
    yield 'battery_face', (.102,.036,.054), (0,.036,.040)
    yield 'inner_cover', (.123,.061,.078), (0,.014,.136)
    for key,z in HEIGHTS.items():
        for s in (-1,1):
            yield f'hinge_bridge_{key}_{s}', (.017,.009,.006), (-.0785,-.029,z+s*.016)
        yield 'keeper_'+key, (.0085,.005,.011), (.07675,-.0255,z)
        yield 'eye_base_'+key, (.011,.008,.003), (.077,-.028,z+(.012 if key=='upper' else -.012))


def socket(x):
    """Split housing leaves a through path for the plug body and latch key."""
    for s in (-1,1):
        yield (.0014,.014,.015), (x+s*.0058,-.015,.0875)
        yield (.0031,.003,.015), (x+s*.00355,-.0205,.0875)
    yield (.0102,.003,.015), (x,-.0095,.0875)
    yield (.013,.001,.015), (x,-.0225,.0875)
    yield (.013,.014,.002), (x,-.015,.096)


def door():
    yield 'door', (.157,.021,.1817), (0,-.045,.09785)
    for key,z in HEIGHTS.items():
        yield 'leaf_'+key, (.014,.010,.025), (-.081,-.043,z)
        yield 'pivot_'+key, (.008,.009,.019), (.080,-.051,z)


def latch():
    # Axes relative to each door-side pivot. The rear tab moves outward.
    yield 'latch', (.003,.031,.014), (.0015,.0145,0)
    yield 'catch', (.006,.002,.012), (-.002,.0295,0)
    yield 'tab', (.003,.010,.014), (.003,.034,0)


def build_logger(api, location):
    api['root'](LOGGER, location)
    box, cyl, ring, label = (api[k] for k in ('box','cylinder','ring','label'))
    case = api['material']('U30 polycarbonate', (.69,.71,.73), .06, .32)
    trim, dark, silver = (api[k] for k in ('CASE','DARK','BRUSH'))
    for name,size,pos in fixed():
        box(name,size,pos,dark if name=='battery_face' else case, bevel=.00045)
    for name,size,pos in door():
        box(name,size,pos,case,'hinged_cover',bevel=.005 if name=='door' else .0006)
    for side in (-1,1):
        box(f'ridge_{side}', (.003,.00355,.17),(side*.043,-.057275,.09785),trim)
        for key,z in HEIGHTS.items():
            box(f'ridge_{key}_{side}',(.032,.002,.003),(side*.060,-.0565,z),trim)
    # Raised sections of the sealed inner cover, shown without internal circuitry.
    box('weather_cap',(.076,.004,.056),(-.022,-.0185,.144),trim,bevel=.0019)
    box('port_shroud',(.067,.008,.019),(-.010,-.019,.1065),trim,bevel=.001)
    box('battery_retainer',(.054,.005,.005),(0,.0155,.033),trim)
    label('onset','onset',(.014,-.0556,.138),.005,dark)
    label('logger_identity','HOBO',(-.055,-.0206,.156),.007,dark)
    for i in range(9):
        box(f'cover_rib_{i}',(.037,.002,.0014),(-.037,-.0215,.121+i*.003),
            trim,'visual_trim',bevel=.00045)
    label('model','U30',(-.036,-.0556,.147),.011,dark)
    label('brand','HOBO',(-.035,-.0556,.112),.021,dark)
    label('type','Data Logging Station',(-.034,-.0556,.102),.0067,dark)
    for key,z in HEIGHTS.items():
        cyl('hinge_'+key,.005,.040,(*HINGE,z),silver)
        for name,size,(x,y,_) in latch():
            box(name+'_'+key,size,(PIVOT[0]+x,PIVOT[1]+y,z),trim,'latch_surface',bevel=.00025)
        s = 1 if key=='upper' else -1
        ring('eye_'+key,.0026,.0045,.003,(.0858,-.028,z+s*.012),case,'padlock_eye')
        ring('moving_eye_'+key,.0026,.0045,.003,(.0858,-.028,z+s*.0085),trim,'padlock_eye')
    for n,x in enumerate(PORTS,1):
        sections = []
        for (w,d,h),(cx,cy,cz) in socket(x):
            sections.append(([(1000*(cx-x+s*w/2),1000*(cy+.015+t*d/2))
                              for s,t in ((-1,-1),(1,-1),(1,1),(-1,1))],
                             1000*(cz-.080-h/2),1000*(cz-.080+h/2)))
        obj=api['profile_part'](f'rj12_{n}',(x,-.015,.080),dark,'keyed_socket',sections)
        obj['geometry_basis']='Five RJ-12 per Onset 11866-M. Estimated key orientation and dimensions.'
    for key,y in [('primary',-.016),('secondary',.004)]:
        # Open channel lips around the entry, with no plug or insert installed.
        obj=api['profile_part'](key+'_entry',(-.008,y,.005),trim,'cable_access',
                                [api['rect'](-44,44,a,a+2,0,2) for a in (-10,8)])
        obj['geometry_basis']='Bare cable entry. Weatherproof channel hardware not fitted.'
        for side,x in enumerate((-.055,.039)):
            cyl(f'channel_screw_{key}_{side}',.0035,.007,(x,y,.0035),dark)
    export_logger()


def open_for_render(scene):
    from mathutils import Matrix
    pivot = Matrix.Translation((*HINGE,0))
    change = pivot @ Matrix.Rotation(math.radians(-111),4,'Z') @ pivot.inverted()
    for obj in scene.objects:
        if obj.parent and obj.parent.name==LOGGER and obj.name.split('__')[-1].startswith(DOOR_PARTS):
            obj.matrix_basis = change @ obj.matrix_basis


def check_logger(hit, assembly):
    checks = []
    for n,x in enumerate(PORTS,1):
        name = LOGGER+f'__rj12_{n}'
        def ray(dx,y):
            return hit((x+dx,y,.075),(0,0,1),assembly)
        body,depth = ray(0,-.015)
        key,clear = ray(0,-.020)
        edges = [ray(s*.0058,-.015) for s in (-1,1)]+[ray(s*.003,-.020) for s in (-1,1)]
        recess = min(depth,clear)-max(dist for obj,dist in edges)
        checks.append(dict(port=name, depth_m=recess,
                           keyed_open=body==key==name and all(obj==name for obj,_ in edges) and recess>.014))
    slots = [hit((-.008,y,-.005),(0,0,1),assembly)[0] is None for y in (-.016,.004)]
    return dict(root=LOGGER, ports=checks, primary_open=slots[0], secondary_open=slots[1])


def export_logger():
    """Local mechanism in a retained enclosure. The door and hooks are passive."""
    def vec(p):
        return ' '.join(f'{x:.10g}' for x in p)

    def panel(parent, name, size, pos, offset=(0,0,0)):
        ET.SubElement(parent,'geom',type='box',name=name,size=vec(x/2 for x in size),
                      pos=vec(a-b for a,b in zip(pos,offset)))

    root=ET.Element('mujoco',model=LOGGER)
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    world=ET.SubElement(root,'worldbody')
    shell=ET.SubElement(world,'body',name=LOGGER)
    for row in fixed():
        panel(shell,*row)
    for x,key in zip(PORTS,range(1,6)):
        for i,(size,pos) in enumerate(socket(x)):
            panel(shell,f'rj12_{key}_{i}',size,pos)
        ET.SubElement(shell,'site',name=f'rj12_{key}',pos=vec((x,-.015,.08)),size='.0006')
    for key,y in [('primary',-.016),('secondary',.004)]:
        ET.SubElement(shell,'site',name=key+'_entry',pos=vec((-.008,y,.007)),size='.0008')
        for s in (-1,1):
            panel(shell,f'{key}_lip_{s}',(.088,.002,.002),(-.008,y+s*.009,.006))

    offset = (*HINGE,0)
    lid=ET.SubElement(world,'body',name='door',pos=vec(offset))
    ET.SubElement(lid,'inertial',pos='.0853 -.008 .09785',mass='.32',diaginertia='.00091 .00154 .00068')
    ET.SubElement(lid,'joint',type='hinge',axis='0 0 -1',range='0 2.1',name='open',
                  damping='.04',frictionloss='.012',solreflimit='.001 1')
    for row in door():
        panel(lid,*row,offset)
    for key,z in HEIGHTS.items():
        clip = ET.SubElement(lid,'body',name='latch_'+key,
                             pos=vec((PIVOT[0]-HINGE[0],PIVOT[1]-HINGE[1],z)))
        ET.SubElement(clip,'joint',type='hinge',name='release_'+key,axis='0 0 -1',
                      range='0 .45',stiffness='.07',springref='-.08',damping='.0009',
                      solreflimit='.001 1')
        for name,size,pos in latch():
            panel(clip,name+'_'+key,size,pos)
    sensors=ET.SubElement(root,'sensor')
    for name in ('open','release_upper','release_lower'):
        ET.SubElement(sensors,'jointpos',name=name+'_rad',joint=name)
    dest=BUILD/'geometry/hobo_u30.xml'
    dest.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(dest,encoding='utf-8',xml_declaration=True)
    return dest


def exercise_cover(src):
    """Independent fixture with a fork over the outer lip and two release pads."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    xml = ET.parse(src).getroot()
    carrier = ET.SubElement(xml.find('worldbody'),'body',name='fixture',pos=f'{HINGE[0]} {HINGE[1]} 0')
    ET.SubElement(carrier,'joint',name='swing',type='hinge',axis='0 0 -1',damping='.03')
    for key, y in [('pull',-.0327),('push',-.0573)]:
        ET.SubElement(carrier,'geom',name=key,type='box',mass='.04',size='.0015 .0015 .012',
                      pos=f'{.076-HINGE[0]} {y-HINGE[1]} .097')
    for key,z in HEIGHTS.items():
        pad = ET.SubElement(carrier,'body',name='pad_'+key,pos=f'{.082-HINGE[0]} {-.015-HINGE[1]} {z}')
        ET.SubElement(pad,'joint',name='press_'+key,type='slide',axis='1 0 0',damping='7')
        ET.SubElement(pad,'geom',name='pad_'+key,type='box',mass='.012',size='.002 .002 .004',
                      friction='.3 .001 .0001')
    m = mj.MjModel.from_xml_string(ET.tostring(xml,encoding='unicode'))
    d = mj.MjData(m)
    names = [m.geom(i).name for i in range(m.ngeom)]
    drives = [m.joint(k) for k in ('swing','press_upper','press_lower')]
    pos, dv = [j.qposadr[0] for j in drives], [j.dofadr[0] for j in drives]
    limits = np.array([.48,2.,2.])
    force = np.zeros(6)
    loads, samples, tests = {}, [], {}
    peak_depth = 0.
    max_open = 0.

    def ramp(t,a,b):
        s = min(1,max(0,(t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(45000):
        t = i*m.opt.timestep
        # Repeat the same opening load before releasing the catches and after relatching.
        test = ramp(t,.04,.10)-ramp(t,.21,.29)+ramp(t,4.04,4.10)-ramp(t,4.21,4.29)
        sweep = 1.72*(ramp(t,.68,1.85)-ramp(t,2.30,3.47))+.016*test+.00155*ramp(t,4.29,4.38)
        press = .010*(ramp(t,.38,.59)-ramp(t,3.63,3.84))
        effort = np.array([10.,3000.,3000.])*(np.array([sweep,press,press])-d.qpos[pos])
        effort[0] -= .35*d.qvel[dv[0]]
        d.qfrc_applied[dv] = np.clip(effort,-limits,limits)
        mj.mj_step(m,d)
        current = {}
        for k,c in enumerate(d.contact):
            a,b = sorted([names[c.geom1],names[c.geom2]])
            mj.mj_contactForce(m,d,k,force)
            current[a+'/'+b] = current.get(a+'/'+b,0.)+float(force[0])
            peak_depth = max(peak_depth,-float(c.dist))
        for key,v in current.items():
            loads[key] = max(loads.get(key,0.),v)
        degrees = np.rad2deg(d.sensordata)
        max_open = max(max_open,float(degrees[0]))
        if i in (1500,6200,19000,35500,39000,41500,44999):
            samples.append(dict(t_s=t,door_and_latches_deg=degrees.tolist(),normal_N=current))
        if test > .99:
            phase = 'before' if t<1 else 'after'
            row = tests.setdefault(phase,dict(open_deg=0.,upper_N=0.,lower_N=0.))
            row['open_deg'] = max(row['open_deg'],float(degrees[0]))
            for key in HEIGHTS:
                row[key+'_N'] = max(row[key+'_N'],current.get(f'catch_{key}/keeper_{key}',0.))
    result = dict(mujoco=mj.__version__,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  dt_s=m.opt.timestep,steps=i+1,limits_Nm_N_N=limits.tolist(),samples=samples,
                  peak_depth_m=peak_depth,peak_normal_N=loads,max_open_deg=max_open,
                  pull_tests=tests,warnings=[int(w.number) for w in d.warning])
    dest=BUILD/'evidence/hobo_cover.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(result)
    if (any(result['warnings']) or max_open<90 or any(
            row['open_deg']>.5 or min(row['upper_N'],row['lower_N'])<=0 for row in tests.values())):
        raise RuntimeError(f'Inspect latch engagement and opening angle in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-cover',action='store_true')
    args=parser.parse_args()
    src=export_logger()
    if args.exercise_cover:
        exercise_cover(src)
