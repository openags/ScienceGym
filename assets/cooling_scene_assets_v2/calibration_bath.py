"""Bhatia calibration jig. All dimensions in metres.

Block material and drilled wells follow the paper. Sizes, hole layout,
basket, terminal tables, probe insertion stop and water datum are the
selected reconstruction, not a factory-qualified bath or basket.
Omega P-M-A-1/4-3-1/2-PS-12 uses 3 in from tip to thread shoulder by
the C-83 ordering convention. Omega also lists 150 mm for this SKU.
https://assets.omega.com/pdf/test-and-measurement-equipment/temperature/sensors/rtds/P-Ultra_RTD.pdf
https://sea.omega.com/ph/pptst/p-ultra_rtd.html
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

BATH='THERMO_A25_AC150_HYPOTHESIS'
BLOCK=BATH+'__calibration_copper_block'
PROBE=BATH+'__immersion_RTD'
TABLES='CALIBRATION_TABLES'
TABLE_H=.500
TABLE_XY={'meter':(.92,.85),'daq':(.08,.74)}
FLOOR=.310
Y=-.09
SEAT=.080
EDGE=.080
WATER=.165
TIP_LENGTH=.0762
TIP_R=.003175
INSERT=.065
SPACER=TIP_LENGTH-INSERT
TC_SLOTS=('TC_W','TC_B',*(f'TC_MAP_{i}' for i in range(1,7)))
# Center relative to the block, radius and blind depth.
HOLES={'REF_RTD':(0.,0.,.0033,.078)}
for i,name in enumerate(TC_SLOTS):
    a=i*math.pi/4
    HOLES[name]=(round(.022*math.cos(a),12),round(.022*math.sin(a),12),.0005,.065)
MASS=8960*(EDGE**3-sum(math.pi*r*r*depth for _,_,r,depth in HOLES.values()))


def build_tables(api):
    api['root'](TABLES,(0,0,0))
    for key,(x,y) in TABLE_XY.items():
        w,d=(.26,.55) if key=='meter' else (.19,.15)
        top=api['box']('bench_'+key,(w,d,.02),(x,y,TABLE_H-.01),api['CASE'],'instrument_support')
        top['geometry_basis']='Fixed stand for the selected terminal clearance. Not a manufacturer accessory.'
        for i,(sx,sy) in enumerate(((-1,-1),(-1,1),(1,-1),(1,1))):
            api['box'](f'leg_{key}_{i}',(.025,.025,TABLE_H-.02),
                       (x+sx*(w/2-.02),y+sy*(d/2-.02),(TABLE_H-.02)/2),api['BRUSH'],'stand_leg')


def cradle():
    """Two cross ties, four uprights and two rails. Coordinates from floor."""
    for sign,end in ((-1,'front'),(1,'back')):
        yield 'foot_'+end,(.105,.012,.005),(0,sign*.033,.0025)
        yield 'stop_'+end,(.072,.005,.011),(0,sign*.0435,.0855)
    for sign,side in ((-1,'left'),(1,'right')):
        x=sign*.031
        for dy,end in ((-1,'front'),(1,'back')):
            yield 'leg_'+side+'_'+end,(.010,.010,.067),(x,dy*.033,.0385)
        yield 'support_'+side,(.030,.094,.008),(x,0,.076)
        yield 'stop_'+side,(.005,.048,.011),(sign*.0435,0,.0855)


def build_calibration(api):
    import bpy
    copper,steel=api['COPPER'],api['BRUSH']
    for name,size,(x,y,z) in cradle():
        api['box']('basket_'+name,size,(x,Y+y,FLOOR+z),steel,'retained_basket',bevel=.0002)
    top=FLOOR+SEAT+EDGE
    block=api['box']('calibration_copper_block',(EDGE,)*3,(0,Y,top-EDGE/2),
                     copper,'calibration_fixture',bevel=0)
    block['geometry_basis']='Selected 80 mm drilled copper cube, 8960 kg/m3. Reference hole plus eight TC bores.'
    bpy.context.view_layer.update()
    for x,y,r,depth in HOLES.values():
        bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=r,depth=depth+.002)
        tool=bpy.context.object
        tool.parent=block.parent
        tool.location=(x,Y+y,top+.001-depth/2)
        mod=block.modifiers.new('blind_bore','BOOLEAN')
        mod.operation='DIFFERENCE'
        mod.solver='EXACT'
        mod.object=tool
        bpy.context.view_layer.objects.active=block
        bpy.ops.object.modifier_apply(modifier=mod.name)
        bpy.data.objects.remove(tool,do_unlink=True)
    for layer in list(block.data.uv_layers):
        block.data.uv_layers.remove(layer)
    spacer=api['ring']('immersion_spacer',.004,.012,SPACER,(0,Y,top+SPACER/2),steel,'probe_depth_stop')
    spacer['geometry_basis']='Fitted annulus on the block defines 65 mm insertion. Not a separate free washer.'
    shoulder=top+SPACER
    tip=api['cylinder']('immersion_RTD',TIP_R,TIP_LENGTH,(0,Y,shoulder-TIP_LENGTH/2),steel,'probe')
    tip['geometry_basis']='Selected 3 in sheath by Omega C-83 coding. Supplier listing of 150 mm conflicts.'
    fitting=api['cylinder']('immersion_NPT',.0104,.017,(0,Y,shoulder+.0085),steel,'thread_envelope')
    fitting['geometry_basis']='Estimated smooth envelope for nominal 1/2 NPT. No mating thread.'
    bpy.ops.mesh.primitive_cylinder_add(vertices=6,radius=.014,depth=.010,location=(0,Y,shoulder+.022))
    api['finish'](bpy.context.object,'immersion_hex',steel,'probe_grip',.00025)
    api['cylinder']('immersion_tail',.004,.022,(0,Y,shoulder+.038),steel,'probe_tail')
    export_bath()


def check_calibration(objects):
    from mathutils import Vector
    block=objects[BLOCK]
    def z(obj,direction):
        return obj.matrix_world.translation.z+direction*obj.dimensions.z/2
    def bath(part):
        return objects[BATH+'__'+part]
    floor=z(bath('bath_floor'),1)
    rim=z(bath('rim_side'),1)
    water=floor+WATER
    top=z(block,1)
    tip=z(objects[PROBE],-1)
    shoulder=z(bath('immersion_NPT'),-1)
    supports=[bath('basket_support_'+side) for side in ('left','right')]
    holes={}
    # Isolate the block itself so the inserted RTD cannot obscure the bore.
    for key,(x,y,r,depth) in HOLES.items():
        def distance(p,axis):
            hit,location,_,_=block.ray_cast(Vector(p),Vector(axis))
            if not hit:
                raise ValueError(f'Open wall in {key}')
            return (location-Vector(p)).length
        h=block.dimensions.z/2
        measured=distance((x,y,h+.002),(0,0,-1))-.002
        diameters=[sum(distance((x,y,h-d),direction) for direction in axis)
                   for d in (.001,depth-.001)
                   for axis in (((-1,0,0),(1,0,0)),((0,-1,0),(0,1,0)))]
        if max(abs(measured-depth),*(abs(a-2*r) for a in diameters))>1e-6:
            raise ValueError(f'Incorrect calibration bore {key}: {measured}, {diameters}')
        holes[key]=dict(xy_m=[x,y],diameter_m=min(diameters),depth_m=measured)
    clearance={}
    lower=[]
    for root,suffixes in [('KEITHLEY_2000',('input_hi','input_lo','sense_hi','sense_lo')),
                          ('MCC_USB_TC',tuple(f'pin_{i:02d}_wire_entry' for i in range(1,53)))]:
        ports=[objects[root+'__'+s] for s in suffixes]
        clearance[root]=min(o.matrix_world.translation.z for o in ports)-water
        lower.append(min((o.matrix_world@v.co).z for o in ports for v in o.data.vertices)-water)
    installed=(abs(rim-floor-.2)<1e-6 and abs(top-tip-INSERT)<1e-6
               and abs(z(bath('immersion_spacer'),1)-shoulder)<1e-6
               and all(abs(z(s,1)-z(block,-1))<1e-6 for s in supports)
               and top<water<shoulder and holes['REF_RTD']['diameter_m']>objects[PROBE].dimensions.x)
    return dict(root=BATH,block=BLOCK,probe=PROBE,basket_supports=[s.name for s in supports],
                block_mass_kg=MASS,bath_floor_z_m=floor,bath_rim_z_m=rim,basket_top_z_m=z(supports[0],1),
                block_top_z_m=top,water_z_m=water,water_depth_m=WATER,RTD_insert_m=top-tip,
                thread_above_water_m=shoulder-water,terminal_axis_clearance_m=clearance,
                minimum_terminal_clearance_m=min(lower),terminal_fit=min(lower)>=.030,
                holes=holes,supported_geometry=installed)


def vec(values):
    return ' '.join(f'{v:.12g}' for v in values)


def export_bath():
    """Contact model in coordinates relative to the well floor center.

    A free solid cannot use a single convex hull across nine openings.
    Partition the top into rectangular cells. Fill each pierced cell with
    trapezoidal sectors down to its own blind floor, then solid stock below.
    """
    root=ET.Element('mujoco',model='calibration_bath')
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    assets=ET.SubElement(root,'asset')
    world=ET.SubElement(root,'worldbody')
    def box(parent,name,size,pos):
        ET.SubElement(parent,'geom',name=name,type='box',size=vec(v/2 for v in size),pos=vec(pos))
    box(world,BATH+'__bath_floor',(.173,.184,.004),(0,0,-.002))
    for sign in (-1,1):
        box(world,f'wall_x_{sign}',(.002,.184,.2),(sign*.087,0,.1))
        box(world,f'wall_y_{sign}',(.173,.002,.2),(0,sign*.093,.1))
    for name,size,pos in cradle():
        box(world,BATH+'__basket_'+name,size,pos)
    block=ET.SubElement(world,'body',name=BLOCK,pos=f'0 0 {SEAT+EDGE/2}')
    ET.SubElement(block,'freejoint')
    # Dry mass from drilled volume. Inertia uses the uniform cube approximation.
    inertia=MASS*EDGE**2/6
    ET.SubElement(block,'inertial',pos='0 0 0',mass=str(MASS),diaginertia=vec([inertia]*3))
    h=EDGE/2
    def prism(name,outline,z0,z1):
        points=[(x,y,z) for x,y in outline for z in (z0,z1)]
        ET.SubElement(assets,'mesh',name=name,vertex=vec(v for p in points for v in p))
        ET.SubElement(block,'geom',name=name,type='mesh',mesh=name)
    def ring_cells(name,x,y,r,depth,outer=None):
        # Inscribed bores. The RTD radial clearance is at least 109 µm
        # for 32 facets. Each ray ends at the square edge or spacer rim.
        def pair(i):
            t=math.tau*i/32
            u,v=math.cos(t),math.sin(t)
            radius=outer if outer else cell/max(abs(u),abs(v))
            return ((x+u*r,y+v*r),(x+u*radius,y+v*radius))
        for i in range(32):
            low=h if outer else h-depth
            prism(f'{name}_{i}',pair(i)+pair(i+1),low,low+depth)
    # The outer two columns are just 6.44 mm apart.
    columns=sorted(set(x for x,_,_,_ in HOLES.values()))
    def slab(name,left,right,front,back,upper=h):
        if right>left and back>front:
            box(block,name,(right-left,back-front,h+upper),((left+right)/2,(front+back)/2,(upper-h)/2))
    left=-h
    for i,x in enumerate(columns):
        cell=.004 if x==0 else .003
        slab(f'strip_{i}',left,x-cell,-h,h)
        front=-h
        for y,key,r,depth in sorted((cy,k,r,d) for k,(cx,cy,r,d) in HOLES.items() if cx==x):
            slab(key+'_land',x-cell,x+cell,front,y-cell)
            slab(key+'_floor',x-cell,x+cell,y-cell,y+cell,h-depth)
            ring_cells(key,x,y,r,depth)
            ET.SubElement(block,'site',name=key,pos=vec((x,y,h)),size='.00015')
            front=y+cell
        slab(f'strip_back_{i}',x-cell,x+cell,front,h)
        left=x+cell
    slab('strip_end',left,h,-h,h)
    ring_cells('spacer',0,0,.004,SPACER,.012)
    rtd=ET.SubElement(world,'body',name=PROBE,pos=f'0 0 {SEAT+EDGE+SPACER}')
    ET.SubElement(rtd,'freejoint')
    for name,radius,length,z,mass in [
            ('RTD',TIP_R,TIP_LENGTH,-TIP_LENGTH/2,.012),
            ('NPT',.0104,.017,.0085,.024),('hex',.014,.010,.022,.019),
            ('tail',.004,.022,.038,.005)]:
        tag=BATH+'__immersion_'+name
        if name=='hex':
            points=[(.014*math.cos(i*math.pi/3),.014*math.sin(i*math.pi/3),s*.005)
                    for i in range(6) for s in (-1,1)]
            ET.SubElement(assets,'mesh',name='hex',vertex=vec(v for p in points for v in p))
            ET.SubElement(rtd,'geom',name=tag,type='mesh',mesh='hex',pos=f'0 0 {z}',mass=str(mass))
        else:
            ET.SubElement(rtd,'geom',name=tag,type='cylinder',size=f'{radius} {length/2}',
                          pos=f'0 0 {z}',mass=str(mass))
    path=BUILD/'geometry/calibration_bath.xml'
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_bath(path):
    """Only the auxiliary carriage and opposing pads are driven."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    root=ET.parse(path).getroot()
    carriage=ET.SubElement(root.find('worldbody'),'body',pos=f'0 0 {SEAT+EDGE+SPACER+.022}')
    ET.SubElement(carriage,'inertial',mass='.08',pos='0 0 0',diaginertia='.0001 .0001 .0001')
    ET.SubElement(carriage,'joint',name='lift',type='slide',axis='0 0 1',damping='10')
    for name,sign in (('front',-1),('back',1)):
        pad=ET.SubElement(carriage,'body',pos=f'0 {sign*(.014*math.cos(math.pi/6)+.0045)} 0')
        ET.SubElement(pad,'joint',name=name,type='slide',axis=f'0 {-sign} 0',damping='6')
        ET.SubElement(pad,'geom',type='box',name=name,size='.005 .004 .003',mass='.02')
    m=mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'))
    d=mj.MjData(m)
    driven=[m.joint(k) for k in ('lift','front','back')]
    q=[j.qposadr[0] for j in driven]
    v=[j.dofadr[0] for j in driven]
    force=np.zeros(6)
    samples=[]
    unexpected=set()
    depth=0.
    peaks={}
    tip=d.body(PROBE)
    block=d.body(BLOCK)
    ids=[m.geom(i).name for i in range(m.ngeom)]
    def ramp(a,b):
        s=min(1.,max(0.,(t-a)/(b-a)))
        return s*s*(3-2*s)
    for i in range(21000):
        t=d.time
        stroke=.084*(ramp(.20,.88)-ramp(1.05,1.70))
        jaw=.00135*(ramp(.04,.18)-ramp(1.76,1.91))
        for k,(target,kp,kd,limit) in enumerate(((stroke,8000,45,6),(jaw,2300,10,3),(jaw,2300,10,3))):
            drive=kp*(target-d.qpos[q[k]])-kd*d.qvel[v[k]]
            if not k:
                drive+=.12*9.81
            d.qfrc_applied[v[k]]=min(limit,max(-limit,drive))
        mj.mj_step(m,d)
        loads={}
        for j,(a,b) in enumerate(d.contact.geom):
            ga,gb=ids[a],ids[b]
            if gb.startswith((BATH+'__basket_support_','spacer_')) or ga in ('front','back'):
                ga,gb=gb,ga
            if ga.startswith(BATH+'__basket_support_'):
                key=ga.split('_')[-1]
            elif ga.startswith('spacer_') and gb.endswith('__immersion_NPT'):
                key='stop'
            elif ga.endswith('__immersion_hex') and gb in ('front','back'):
                key=gb
            else:
                unexpected.add((ga,gb))
                continue
            mj.mj_contactForce(m,d,j,force)
            loads[key]=loads.get(key,0.)+float(force[0])
        if d.ncon:
            depth=max(depth,-float(d.contact.dist.min()))
        for key,value in loads.items():
            peaks[key]=max(value,peaks.get(key,0.))
        if i in (1900,9700,17300,20999):
            delta=block.xmat.reshape(3,3).T@(tip.xpos-tip.xmat.reshape(3,3)[:,2]*TIP_LENGTH-block.xpos)
            samples.append(dict(t_s=t,normal_N=loads,tip_xy_m=delta[:2].tolist(),
                                insertion_m=float(EDGE/2-delta[2]),block_center_m=block.xpos.tolist()))
    report=dict(scope='Dry basket load and RTD removal/reinsertion only',
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mujoco=mj.__version__,
                samples=samples,peak_normal_N=peaks,peak_depth_m=depth,block_mass_kg=MASS,
                unexpected=sorted(unexpected),warnings=d.warning.number.tolist())
    dest=BUILD/'evidence/calibration_bath.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)
    lifted,final=samples[1],samples[-1]
    if (any(report['warnings']) or unexpected or lifted['insertion_m']>=-SPACER
            or not all(lifted['normal_N'].get(k,0)>0 for k in ('front','back'))
            or any(k in final['normal_N'] for k in ('front','back'))
            or not all(final['normal_N'].get(k,0)>0 for k in ('left','right','stop'))
            or abs(final['insertion_m']-INSERT)>.0001 or math.hypot(*final['tip_xy_m'])>.000125):
        raise RuntimeError(f'Inspect load path and insertion clearance in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-bath',action='store_true')
    args=parser.parse_args()
    path=export_bath()
    if args.exercise_bath:
        exercise_bath(path)
