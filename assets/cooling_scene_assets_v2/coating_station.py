"""Cold mechanical reconstruction of the Bhatia coating station.

SI Note 2 identifies flat white/black ColorMaster. The Krylon catalogue
pp.12,57 lists 51502 and 51602 with EZ Touch conical tips. These are
candidate 12 oz products, not verified historical SKUs or can dimensions.
https://images.orgill.com/weblarge/10023/Krylon_3942_Catalog.pdf

Estimated external forms, masses, spring and fixture. Loose caps have no
snap retention. No valve internals, aerosol, adhesion or optical model.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

CANS = {'white': -.087, 'black': .087}
RADIUS = .033
SEAT = .144
CAP_TOP = .195
TIP = .175
STATION = 'COATING_FIXTURE'
BLANK_Y = -.099
SUPPORT = .021
SUPPORT_TOP = .012
STOP = .027
STOP_R = .0015
STOPS = [(STOP*math.cos(a), BLANK_Y+STOP*math.sin(a))
         for a in (math.pi/2, 7*math.pi/6, 11*math.pi/6)]


def can_id(color):
    return 'COLORMASTER_'+color.upper()


def lathe(api, name, profile, mat, role):
    bpy = api['bpy']
    n = 96
    vertices = [(r*math.cos(i*math.tau/n),r*math.sin(i*math.tau/n),z)
                for r,z in profile for i in range(n)]
    faces = []
    for k in range(len(profile)):
        a,b = n*k, n*((k+1)%len(profile))
        for i in range(n):
            j = (i+1)%n
            faces.append((a+i,a+j,b+j,b+i))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices,[],faces)
    mesh.update()
    obj = bpy.data.objects.new(name,mesh)
    api['scene'].collection.objects.link(obj)
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z)<.95
    return api['finish'](obj,name,mat,role)


def printed(api, name, text, z, size, mat):
    """Bend flat lettering onto the can. No label elements enter collision."""
    bpy = api['bpy']
    curve = bpy.data.curves.new(name,'FONT')
    curve.body, curve.size = text, size
    curve.align_x, curve.align_y = 'CENTER','CENTER'
    tmp = bpy.data.objects.new(name,curve)
    api['scene'].collection.objects.link(tmp)
    graph = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(tmp.evaluated_get(graph))
    bpy.data.objects.remove(tmp,do_unlink=True)
    bpy.data.curves.remove(curve)
    for v in mesh.vertices:
        u, h, _ = v.co
        r = RADIUS+.00032
        v.co = (r*math.sin(u/r),-r*math.cos(u/r),h)
    mesh.update()
    obj = bpy.data.objects.new(name,mesh)
    api['scene'].collection.objects.link(obj)
    obj.location.z=z
    api['finish'](obj,name,mat,'visual_label')


def build_station(api,origin):
    cyl,ring = api['cylinder'],api['ring']
    white,black,silver = (api[k] for k in ('WHITE','DARK','BRUSH'))
    scarlet = api['material']('Krylon red',(.66,.018,.009),0,.4)
    blue = api['material']('ColorMaster blue',(.015,.065,.235),0,.38)
    for color,x in CANS.items():
        api['root'](can_id(color),(origin[0]+x,origin[1],0))
        shade = white if color=='white' else black
        can = cyl('body',RADIUS,SEAT,(0,0,SEAT/2),white,'body_grip')
        can['geometry_basis']='Estimated can envelope from catalogue p.12. Net weight is not a dimension.'
        for key,z in [('foot',.002),('lip',SEAT-.001)]:
            ring(key,.0325,.0334,.002,(0,0,z),silver,'rim')
        ring('base_print',RADIUS-.0001,RADIUS+.0001,.048,(0,0,.027),blue,'visual_label')
        ring('brand_panel',RADIUS-.0001,RADIUS+.0001,.021,(0,0,.126),scarlet,'visual_label')
        for name,text,z,size,material in [
                ('brand','KRYLON',.126,.012,white),('product','ColorMaster',.107,.009,black),
                ('line','PAINT + PRIMER',.098,.004,black),('tip_type','EZ Touch',.085,.005,black),
                ('color','FLAT '+color.upper(),.039,.006,white),('net','NET WT 12 OZ',.012,.003,white)]:
            printed(api,name,text,z,size,material)
        lathe(api,'shoulder',[(.030,SEAT),(.024,.151),(.016,.155),(.009,.155),(.009,SEAT)],
              silver,'neck')
        cyl('collar',.013,.004,(0,0,.157),silver,'fixed_rim')
        cyl('stem',.006,.003,(0,0,.1605),white,'spring_actuator')
        lathe(api,'nozzle',[(.009,.162),(.008,TIP),(.00001,TIP),(.00001,.162)],
              white,'spring_actuator')
        outlet = ring('outlet',.0008,.0028,.002,(0,-.009,TIP-.0065),black,'outlet')
        outlet.rotation_euler=(math.pi/2,0,0)
        cap=lathe(api,'cap',[(RADIUS,SEAT),(RADIUS,.156),(.025,.194),(.0235,.194),
                              (.0315,.156),(.0315,SEAT)],shade,'loose_cap_rim')
        cap['geometry_basis']='Loose gravity seat. No historical latch or breakaway force assumed.'
        cyl('cap_top',.025,.001,(0,0,CAP_TOP-.0005),shade,'loose_cap_top')
    api['root'](STATION,(*origin,0))
    api['box']('base',(.256,.080,.004),(0,BLANK_Y,.002),black,'fixture_base')
    for color,x in CANS.items():
        label=api['label']('label_'+color,color.upper(),(x,BLANK_Y-.033,.00405),.007,white,front=False)
        label.data.align_x=label.data.align_y='CENTER'
        support=cyl('support_'+color,SUPPORT,SUPPORT_TOP,(x,BLANK_Y,SUPPORT_TOP/2),silver,'backing_seat')
        support['geometry_basis']='Reconstruction stand under copper backside. Edge stops below top surface.'
        for i,(dx,y) in enumerate(STOPS):
            cyl(f'stop_{color}_{i}',STOP_R,.0123,(x+dx,y,.00615),black,'edge_stop')
    export_station()


def check_station(objects):
    checks=[]
    for color,x in CANS.items():
        name=can_id(color)
        copper=objects['COOLER_'+color.upper()+'__emitter_copper']
        seat=objects[STATION+'__support_'+color]
        stop=objects[STATION+'__stop_'+color+'_0']
        nozzle,top=objects[name+'__nozzle'],objects[name+'__cap_top']
        gap=top.location.z-top.dimensions.z/2-max(v.co.z for v in nozzle.data.vertices)
        outer=(stop.location-seat.location).xy.length-stop.dimensions.x/2-copper.dimensions.x/2
        checks.append(dict(root=name,body=name+'__body',cap=name+'__cap',nozzle=nozzle.name,
                           outlet=name+'__outlet',support=seat.name,blank=copper.name,
                           label=objects[STATION+'__label_'+color].name,
                           diameter_m=copper.dimensions.x,thickness_m=copper.dimensions.z,
                           backing_radius_m=seat.dimensions.x/2,cap_clearance_m=gap,
                           fixture_clearance_m=outer,supported_geometry=(
                               outer>0 and gap>0 and seat.dimensions.x<copper.dimensions.x and
                               seat.dimensions.z<stop.dimensions.z<seat.dimensions.z+copper.dimensions.z)))
    return checks


def vec(values):
    return ' '.join(f'{v:.12g}' for v in values)


def export_station():
    """Loose sleeves, cans and copper disks are separate free bodies."""
    root=ET.Element('mujoco',model=STATION)
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    assets=ET.SubElement(root,'asset')
    n=24
    # Separate convex rim and taper sectors keep the interior hollow.
    for name,z0,z1,r0,r1 in [('rim',0,.012,RADIUS,RADIUS),('taper',.012,.050,RADIUS,.025)]:
        points=[(r*math.cos(a),r*math.sin(a),z) for a in (-math.pi/n,math.pi/n)
                for z,rmax in ((z0,r0),(z1,r1)) for r in (rmax-.0015,rmax)]
        ET.SubElement(assets,'mesh',name=name,vertex=vec(v for p in points for v in p))
    world=ET.SubElement(root,'worldbody')
    ET.SubElement(world,'geom',name='bench',type='box',pos='0 0 -.015',size='.22 .21 .015')
    ET.SubElement(world,'geom',name=STATION+'__base',type='box',size='.128 .040 .002',pos=f'0 {BLANK_Y} .002')
    for color,x in CANS.items():
        name=can_id(color)
        ink='.96 .96 .96 1' if color=='white' else '.07 .07 .07 1'
        can=ET.SubElement(world,'body',name=name,pos=f'{x} 0 0')
        ET.SubElement(can,'freejoint')
        ET.SubElement(can,'geom',name=name+'__body',type='cylinder',size=f'{RADIUS} {SEAT/2}',
                      pos=f'0 0 {SEAT/2}',mass='.405')
        ET.SubElement(can,'site',name=name+'__grip',pos=f'{RADIUS} 0 .075',size='.001')
        for suffix,r,h,z in [('shoulder',.030,.011,.1495),('collar',.013,.004,.157)]:
            ET.SubElement(can,'geom',name=name+'__'+suffix,type='cylinder',size=f'{r} {h/2}',
                          pos=f'0 0 {z}',mass='.006')
        tip=ET.SubElement(can,'body',name=name+'__nozzle',pos=f'0 0 {TIP-.0065}')
        ET.SubElement(tip,'joint',name=name+'__press',type='slide',axis='0 0 -1',range='0 .0022',
                      stiffness='1250',damping='2',solreflimit='.001 1')
        ET.SubElement(tip,'geom',name=name+'__nozzle',type='cylinder',size='.009 .0065',mass='.005')
        ET.SubElement(tip,'geom',name=name+'__outlet',type='cylinder',size='.0028 .001',
                      euler=f'{math.pi/2} 0 0',pos='0 -.009 0',mass='.0001')
        ET.SubElement(tip,'site',name=name+'__press_top',size='.0004',pos='0 0 .0065')
        cap=ET.SubElement(world,'body',name=name+'__cap',pos=f'{x} 0 {SEAT}')
        ET.SubElement(cap,'freejoint')
        ET.SubElement(cap,'inertial',mass='.014',pos='0 0 .026',diaginertia='.000010 .000010 .000014')
        for i in range(n):
            for section in ('rim','taper'):
                ET.SubElement(cap,'geom',name=f'{name}__cap_{section}_{i}',type='mesh',mesh=section,
                              euler=f'0 0 {i*math.tau/n}',rgba=ink)
        ET.SubElement(cap,'geom',name=name+'__cap_top',type='cylinder',size='.025 .0005',
                      pos='0 0 .0505',rgba=ink)
        ET.SubElement(world,'geom',name=STATION+'__support_'+color,type='cylinder',
                      pos=f'{x} {BLANK_Y} {SUPPORT_TOP/2}',size=f'{SUPPORT} {SUPPORT_TOP/2}')
        for i,(dx,y) in enumerate(STOPS):
            ET.SubElement(world,'geom',name=f'{STATION}__stop_{color}_{i}',type='cylinder',
                          pos=f'{x+dx} {y} .00615',size=f'{STOP_R} .00615')
        metal='COOLER_'+color.upper()+'__emitter_copper'
        blank=ET.SubElement(world,'body',name=metal,pos=f'{x} {BLANK_Y} {SUPPORT_TOP+.00025}')
        ET.SubElement(blank,'freejoint')
        ET.SubElement(blank,'geom',name=metal,type='cylinder',size='.025 .00025',
                      density='8960',rgba='.77 .39 .18 1')
    path=BUILD/'geometry/coating_station.xml'
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_station(path):
    """Two pad pairs lift loose caps and two independent probes press exposed tips."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    root=ET.parse(path).getroot()
    world=root.find('worldbody')
    for color,x in CANS.items():
        car=ET.SubElement(world,'body',pos=f'{x} 0 {SEAT+.006}')
        ET.SubElement(car,'inertial',pos='0 0 0',mass='.04',diaginertia='.0001 .0001 .0001')
        for name,axis in [('travel','0 1 0'),('lift','0 0 1')]:
            ET.SubElement(car,'joint',type='slide',name=color+'_'+name,axis=axis,damping='6')
        for sign,suffix in [(-1,'left'),(1,'right')]:
            jaw=ET.SubElement(car,'body',pos=f'{sign*(RADIUS+.0045)} 0 0')
            ET.SubElement(jaw,'joint',name=color+'_'+suffix,type='slide',axis=f'{-sign} 0 0',damping='5')
            ET.SubElement(jaw,'geom',name=color+'_'+suffix,type='box',size='.004 .007 .004',mass='.015')
        probe=ET.SubElement(world,'body',pos=f'{x} -.056 {TIP+.014}')
        for name,axis in [('reach','0 1 0'),('push','0 0 -1')]:
            ET.SubElement(probe,'joint',type='slide',name=color+'_'+name,axis=axis,damping='5')
        ET.SubElement(probe,'geom',name=color+'_probe',type='sphere',size='.004',mass='.02')
    m=mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'))
    d=mj.MjData(m)
    drives=[m.joint(c+'_'+name) for c in CANS for name in ('travel','lift','left','right','reach','push')]
    q=[j.qposadr[0] for j in drives]
    v=[j.dofadr[0] for j in drives]
    kp=np.array([6000,6000,2000,2000,4000,4000]*2)
    kd=np.array([30,30,9,9,13,13]*2)
    bias=np.array([0,.07*9.81,0,0,0,-.02*9.81]*2)
    limits=np.array([5,5,1.8,1.8,4,4]*2)
    groups={}
    for c in CANS:
        name=can_id(c)
        groups['blank_'+c]={m.geom('COOLER_'+c.upper()+'__emitter_copper').id}
        groups['cap_'+c]=set(m.body(name+'__cap').geomadr[0]+np.arange(m.body(name+'__cap').geomnum[0]))
        for suffix in ('probe','left','right'):
            groups[suffix+'_'+c]={m.geom(c+'_'+suffix).id}
    names={g:key for key,items in groups.items() for g in items}
    body={m.geom(can_id(c)+'__body').id:'body_'+c for c in CANS}
    body.update({m.geom(STATION+'__support_'+c).id:'seat_'+c for c in CANS})
    body.update({m.geom(can_id(c)+'__nozzle').id:'tip_'+c for c in CANS})
    allowed={tuple(sorted((a+'_'+c,b+'_'+c))):c+'_'+a for c in CANS for a,b in (
        ('probe','tip'),('left','cap'),('right','cap'),('cap','body'),('blank','seat'))}
    samples={}
    unexpected=set()
    peak={}
    depth=0.
    f=np.zeros(6)
    def motion(start,end):
        r=min(1.,max(0.,(t-start)/(end-start)))
        return r*r*(3-2*r)
    for i in range(37000):
        t=d.time
        grip=.0013*(motion(.05,.22)-motion(3.28,3.48))
        targets=[.085*(motion(.65,1.15)-motion(2.2,2.7)),
                 .05*(motion(.25,.6)-motion(2.75,3.2)),grip,grip,
                 .056*(motion(1.16,1.4)-motion(2,2.19)),
                 .012*(motion(1.42,1.62)-motion(1.78,1.98))]
        d.qfrc_applied[v]=np.clip((targets*2-d.qpos[q])*kp-kd*d.qvel[v]+bias,-limits,limits)
        mj.mj_step(m,d)
        loads={}
        for j,(a,b) in enumerate(d.contact.geom):
            if a not in names and b not in names:
                continue
            pair=tuple(sorted((names.get(g,body.get(g,'other')) for g in (a,b))))
            if pair not in allowed:
                unexpected.add((m.geom(a).name,m.geom(b).name))
                continue
            key=allowed[pair]
            mj.mj_contactForce(m,d,j,f)
            loads[key]=loads.get(key,0.)+float(f[0])
        if d.ncon:
            depth=max(depth,-float(d.contact.dist.min()))
        for k,value in loads.items():
            peak[k]=max(value,peak.get(k,0.))
        if i in (2000,6100,17000,21800,36999):
            pose={}
            for c,x in CANS.items():
                name=can_id(c)
                delta=d.body(name+'__cap').xpos-d.body(name).xpos
                pose[c]=dict(cap_xy_m=delta[:2].tolist(),cap_lift_m=float(delta[2]-SEAT),
                             nozzle_down_m=float(d.joint(name+'__press').qpos[0]))
            samples[i]=dict(t_s=t,normal_N=loads,pose=pose)
    report=dict(scope='Unlatched caps, mechanical spring tips and stationary copper back support',
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mujoco=mj.__version__,
                samples=list(samples.values()),peak_normal_N=peak,peak_depth_m=depth,
                unexpected=sorted(unexpected),warnings=d.warning.number.tolist())
    dest=BUILD/'evidence/coating.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)
    for c in CANS:
        high=samples[6100]
        press=samples[17000]
        final=samples[36999]
        pose=final['pose'][c]
        if (unexpected or any(report['warnings']) or high['pose'][c]['cap_lift_m']<=TIP-SEAT
                or any(high['normal_N'].get(c+'_'+side,0)<=0 for side in ('left','right'))
                or press['normal_N'].get(c+'_probe',0)<=0 or press['pose'][c]['nozzle_down_m']<.001
                or pose['nozzle_down_m']>.0001 or math.hypot(*pose['cap_xy_m'])>=.001
                or any(c+'_'+s in final['normal_N'] for s in ('probe','left','right'))
                or final['normal_N'].get(c+'_cap',0)<=0 or final['normal_N'].get(c+'_blank',0)<=0):
            raise RuntimeError(f'Inspect mechanical contacts in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-coating',action='store_true')
    args=parser.parse_args()
    path=export_station()
    if args.exercise_coating:
        exercise_station(path)
