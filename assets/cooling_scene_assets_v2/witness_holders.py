"""Separate v3 optical witness holders. No instrument adapter or G1 integration.

Main text p. 7 and SI pp. 13 and 18 supply measurement and material context.
The v3 optical card selects 25 mm witnesses, an annular carrier and an
18 mm protected field. All carrier dimensions and retention details are
reconstruction choices. The 20 mm painted disk follows the masked-rim
variant in build_coupon_grip_variant.py. It is not an as-built measurement.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

RACK='OPTICAL_WITNESS_RACK'
COPPER=('W_white','W_black')
LAYERS={'W_nanoporous_PE':.000016,'W_LDPE':.000050}
ALL=(*COPPER,'W_aluminum',*LAYERS)
X={key:(i-2)*.061 for i,key in enumerate(ALL)}
OUTER=.018
INNER=.010
FIELD=.009
SAMPLE=.0125
THICK=.0005
GAP=.0064
LIP=.0005
COAT=.000020
RIM_ID=.01025
H=.012
BASE=.003
ENDS={'front':-1,'back':1}
SIDES={'left':-1,'right':1}
N=20


def holder(key):
    return 'HOLDER_'+key


def height(key):
    return GAP+2*(LIP+LAYERS[key]) if key in LAYERS else THICK


def rack_parts():
    for end,s in ENDS.items():
        yield 'rail_'+end,(.308,.010,H),(0,s*.0155,H/2)
    for side,s in SIDES.items():
        yield 'end_'+side,(.003,.021,H),(s*.1525,0,H/2)
    yield 'label_plate',(.308,.014,.006),(0,-.0275,.003)


def frame_parts(key):
    for side,s in SIDES.items():
        yield 'ear_'+side,(.010,.010,BASE),(s*.022,0,BASE/2)
    for end,dy in ENDS.items():
        for side,dx in SIDES.items():
            yield f'stop_{side}_{end}',(.002,.002,height(key)),(dx*.0101,dy*.0101,BASE+height(key)/2)


def catch(key,end):
    s=ENDS[end]
    z=BASE+height(key)+.0002
    yield 'latch_'+end,(.004,.003,z-BASE+.003),(0,s*.0157,(BASE+z+.003)/2)
    yield 'lip_'+end,(.004,.0027,.0008),(0,s*.01285,z+.0004)


def sample_parts(key,finished=True):
    """Name, inner/outer radius, thickness, bottom height, finish and density."""
    if key in LAYERS:
        t=LAYERS[key]
        yield 'rim_lower',RIM_ID,SAMPLE,LIP,0,'DARK',1250
        yield 'layer_lower',0,SAMPLE,t,LIP,'FILM',920
        yield 'spacer',RIM_ID,SAMPLE,GAP,LIP+t,'BRUSH',2700
        yield 'layer_upper',0,SAMPLE,t,LIP+t+GAP,'FILM',920
        yield 'rim_upper',RIM_ID,SAMPLE,LIP,LIP+2*t+GAP,'DARK',1250
    elif key in COPPER:
        yield 'blank',0,SAMPLE,THICK,0,'COPPER',8960
        if finished:
            for i in range(3):
                yield f'coat_{i+1}',0,.010,COAT,THICK+i*COAT,key[2:].upper(),1200
    else:
        yield 'blank',0,SAMPLE,THICK,0,'AL',2700


def build_witnesses(api,origin):
    def boxes(parts,mat,role):
        for name,size,pos in parts:
            o=api['box'](name,size,pos,api[mat],role,bevel=.0001)
            o['geometry_basis']='Reconstructed transport fixture. No instrument-side mounting claim.'
    api['root'](RACK,(*origin,0))
    boxes(rack_parts(),'DARK','parking_support')
    for key,x in X.items():
        label=api['label']('slot_'+key,key,(x,-.0275,.0061),.0045,api['WHITE'],False)
        label.data.align_x=label.data.align_y='CENTER'
    for key,x in X.items():
        api['root'](holder(key),(origin[0]+x,origin[1],H))
        seat=api['ring']('seat',INNER,OUTER,BASE,(0,0,BASE/2),api['BRUSH'],'annular_support')
        seat['geometry_basis']='Reconstructed 20 mm through aperture. Not a measurement port.'
        boxes(frame_parts(key),'BRUSH','holder_frame')
        for end in ENDS:
            boxes(catch(key,end),'AL','retaining_slide')
        for name,r0,r,t,z,mat,_ in sample_parts(key):
            pos=(0,0,BASE+z+t/2)
            if r0:
                o=api['ring'](name,r0,r,t,pos,api[mat],'specimen_frame')
            else:
                o=api['cylinder'](name,r,t,pos,api[mat],'witness_layer')
            o['geometry_basis']='v3 selected witness, separate from the cooler. Mask and fixture dimensions inferred.'
            o['contact_target']=key
    export_holders()
    export_holders(blanks=True)


def check_witnesses(objects):
    checks=[]
    for key in ALL:
        root=holder(key)
        def item(name):
            return objects[root+'__'+name]
        seat=item('seat')
        pieces=[item(row[0]) for row in sample_parts(key)]
        ears=[item('ear_'+s) for s in SIDES]
        latches=[item('latch_'+s) for s in ENDS]
        hole=min(math.hypot(v.co.x,v.co.y) for v in seat.data.vertices)
        field=FIELD
        diameter=pieces[0].dimensions.x
        lower=pieces[0].location.z-pieces[0].dimensions.z/2
        gap=mask=thickness=None
        if key in LAYERS:
            lo,hi=item('layer_lower'),item('layer_upper')
            thickness=lo.dimensions.z
            gap=hi.location.z-lo.location.z-(lo.dimensions.z+hi.dimensions.z)/2
        if key in COPPER:
            mask=(diameter-item('coat_3').dimensions.x)/2
        lips=[item('lip_'+s) for s in ENDS]
        lip_r=min(abs(o.location.y)-o.dimensions.y/2 for o in lips)
        slot=objects[RACK+'__slot_'+key]
        end_gap=min(abs(objects[RACK+'__end_'+side].matrix_world.translation.x-ear.matrix_world.translation.x)
                    -objects[RACK+'__end_'+side].dimensions.x/2-ear.dimensions.x/2
                    for side,ear in zip(SIDES,ears))
        valid=(abs(lower-seat.location.z-seat.dimensions.z/2)<1e-6 and
               abs(slot.matrix_world.translation.x-seat.matrix_world.translation.x)<1e-6 and
               field<hole<lip_r<diameter/2 and end_gap>0 and
               (mask is None or diameter/2-mask<lip_r) and
               (gap is None or abs(gap-GAP)<1e-6))
        checks.append(dict(identity=key,root=root,slot=slot.name,seat=seat.name,
                           ears=[o.name for o in ears],latches=[o.name for o in latches],
                           sample_parts=[o.name for o in pieces],coupon_diameter_m=diameter,
                           holder_outer_diameter_m=seat.dimensions.x,holder_aperture_m=2*hole,
                           protected_diameter_m=2*field,layer_thickness_m=thickness,
                           film_gap_m=gap,masked_rim_m=mask,supported_geometry=valid))
    return checks


def vec(values):
    return ' '.join(f'{v:.12g}' for v in values)


def export_holders(blanks=False):
    """Rigid perimeter transport only. No free film or optical response model."""
    keys=COPPER if blanks else ALL
    root=ET.Element('mujoco',model='witness_blanks' if blanks else 'witness_holders')
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    assets=ET.SubElement(root,'asset')
    world=ET.SubElement(root,'worldbody')
    meshes=set()
    def boxes(body,tag,parts):
        for name,size,pos in parts:
            ET.SubElement(body,'geom',name=tag+'__'+name,type='box',size=vec(s/2 for s in size),
                          pos=vec(pos),density='1250' if name.startswith(('lip_','latch_')) else '2700')
    def annulus(body,tag,name,ri,ro,t,z,density):
        # A compound ring preserves the central through-hole in collision.
        token=f'{name}_{round(t*1e6)}'
        if token not in meshes:
            points=[(r*math.cos(a),r*math.sin(a),b*t/2)
                    for r in (ri,ro) for a in (-math.pi/N,math.pi/N) for b in (-1,1)]
            ET.SubElement(assets,'mesh',name=token,vertex=vec(v for p in points for v in p))
            meshes.add(token)
        # Offset the two round parts' artificial tessellation seams.
        # Coplanar sector sidewalls must not act like a toothed interface.
        phase=math.pi/N if name!='seat' else 0.
        for i in range(N):
            ET.SubElement(body,'geom',name=f'{tag}__{name}_{i}',type='mesh',mesh=token,
                          pos=f'0 0 {z+t/2}',euler=f'0 0 {phase+i*math.tau/N}',density=str(density))
    boxes(world,RACK,rack_parts())
    for key in keys:
        tag=holder(key)
        cup=ET.SubElement(world,'body',name=tag,pos=f'{X[key]} 0 {H}')
        ET.SubElement(cup,'freejoint')
        annulus(cup,tag,'seat',INNER,OUTER,BASE,0,2700)
        boxes(cup,tag,frame_parts(key))
        for end,s in ENDS.items():
            tab=ET.SubElement(cup,'body',name=tag+'__latch_'+end)
            ET.SubElement(tab,'joint',type='slide',name=tag+'__open_'+end,axis=f'0 {s} 0',
                          range='0 .0025',stiffness='60',damping='.20',solreflimit='.001 1')
            boxes(tab,tag,catch(key,end))
        # The same bare copper object precedes its three layers. The two
        # files are alternate assembly states, never additional specimens.
        obj=ET.SubElement(world,'body',name=key,pos=f'{X[key]} 0 {H+BASE}')
        ET.SubElement(obj,'freejoint')
        for name,r0,r,t,z,_,rho in sample_parts(key,finished=not blanks):
            if r0:
                annulus(obj,tag,name,r0,r,t,z,rho)
            else:
                # Use the same 96-sided disk as Blender. Parallel analytic
                # cylinder / convex ring contacts can report a point in the
                # central opening even when the disk remains centered.
                token=f'disk_{round(r*1e6)}_{round(t*1e6)}'
                if token not in meshes:
                    points=[(r*math.cos(i*math.tau/96),r*math.sin(i*math.tau/96),s*t/2)
                            for i in range(96) for s in (-1,1)]
                    ET.SubElement(assets,'mesh',name=token,vertex=vec(v for p in points for v in p))
                    meshes.add(token)
                ET.SubElement(obj,'geom',name=tag+'__'+name,type='mesh',mesh=token,
                              pos=f'0 0 {z+t/2}',density=str(rho))
    path=BUILD/'geometry'/(root.get('model')+'.xml')
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_holders(path):
    """External contact on the two ears and sliding tabs, never on a witness."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    tree=ET.parse(path).getroot()
    world=tree.find('worldbody')
    keys=COPPER if path.stem=='witness_blanks' else ALL
    for key in keys:
        arm=ET.SubElement(world,'body',name='fork_'+key,pos=f'{X[key]} 0 {H}')
        ET.SubElement(arm,'joint',type='slide',name='lift_'+key,axis='0 0 1',damping='1')
        for side,s in SIDES.items():
            ET.SubElement(arm,'geom',name=f'{key}_pad_{side}',type='box',pos=f'{s*.023} 0 -.00225',
                          size='.003 .003 .002',mass='.005')
        for end,s in ENDS.items():
            finger=ET.SubElement(arm,'body',pos=f'0 {s*.0132} {BASE+height(key)+.0022}')
            ET.SubElement(finger,'joint',name=f'{key}_{end}',type='slide',axis=f'0 {s} 0',damping='.32')
            ET.SubElement(finger,'geom',name=f'{key}_finger_{end}',type='box',size='.001 .0005 .0005',
                          mass='.001')
    m=mj.MjModel.from_xml_string(ET.tostring(tree,encoding='unicode'))
    d=mj.MjData(m)
    lift=[m.joint('lift_'+k) for k in keys]
    fingers=[m.joint(k+'_'+end) for k in keys for end in ENDS]
    def index(rows):
        return [j.qposadr[0] for j in rows],[j.dofadr[0] for j in rows]
    q,v=index(lift)
    fq,fv=index(fingers)
    gravity=np.array([(m.body(holder(k)).subtreemass[0]+m.body(k).mass[0])*9.81 for k in keys])
    # Whitelist exact exterior contact pairs. Ring/film centers stay active
    # in collision, so an intrusive tool cannot pass through undetected.
    allowed={}
    specimen={}
    for key in keys:
        tag=holder(key)
        def g(name):
            return m.geom(name).id
        def allow(a,b,label):
            allowed[(min(a,b),max(a,b))]=(key,label)
        for i in range(N):
            seat=g(f'{tag}__seat_{i}')
            for end in ENDS:
                allow(seat,g(RACK+'__rail_'+end),'rail_'+end)
            if key in LAYERS:
                for j in range(N):
                    allow(seat,g(f'{tag}__rim_lower_{j}'),'rim')
            else:
                allow(seat,g(tag+'__blank'),'rim')
        for side in SIDES:
            allow(g(tag+'__ear_'+side),g(key+'_pad_'+side),'pad_'+side)
        for end in ENDS:
            allow(g(tag+'__latch_'+end),g(key+'_finger_'+end),'finger_'+end)
        obj=m.body(key)
        for j in range(obj.geomadr[0],obj.geomadr[0]+obj.geomnum[0]):
            specimen[j]=obj.id
    seen=set()
    minimum={key:math.inf for key in keys}
    samples={}
    force=np.zeros(6)
    peak=depth=0.
    def ramp(a,b):
        u=min(1.,max(0.,(t-a)/(b-a)))
        return u*u*(3-2*u)
    times={500:'parked',2700:'opened',4800:'closed',11800:'raised',20999:'released'}
    for i in range(21000):
        t=d.time
        reach=.0028*(ramp(.07,.24)-ramp(.29,.45))
        d.qfrc_applied[fv]=np.clip(500*(reach-d.qpos[fq])-1.1*d.qvel[fv],-.3,.3)
        contact=.00025*(ramp(.50,.61)-ramp(1.94,2.06))
        take=gravity/1100*(ramp(.61,.72)-ramp(1.80,1.94))
        target=contact+take+.015*(ramp(.74,1.12)-ramp(1.24,1.72))
        d.qfrc_applied[v]=np.clip(1100*(target-d.qpos[q])-7*d.qvel[v]+.012*9.81,-.36,.36)
        mj.mj_step(m,d)
        loads={key:{} for key in keys} if i in times else None
        axial=dict.fromkeys(keys,0.) if loads is not None else None
        if d.ncon:
            depth=max(depth,-float(d.contact.dist.min()))
        for j,(a,b) in enumerate(d.contact.geom):
            pair=(a,b) if a<b else (b,a)
            if pair not in allowed:
                seen.add((m.geom(a).name,m.geom(b).name))
                continue
            key,kind=allowed[pair]
            if kind=='rim':
                idx=specimen.get(a,specimen.get(b))
                delta=d.contact[j].pos-d.xpos[idx]
                xy=d.xmat[idx].reshape(3,3).T@delta
                minimum[key]=min(minimum[key],math.hypot(xy[0],xy[1]))
            if loads is not None or kind.startswith(('pad','finger')):
                mj.mj_contactForce(m,d,j,force)
                if kind.startswith(('pad','finger')):
                    peak=max(peak,float(force[0]))
                if loads is not None:
                    loads[key][kind]=loads[key].get(kind,0.)+float(force[0])
                    if kind=='rim':
                        dz=d.contact[j].frame.reshape(3,3)[:,2]@force[:3]
                        axial[key]+=float(dz if b in specimen else -dz)
        if loads is not None:
            sample={}
            for k in keys:
                base=d.body(holder(k))
                delta=base.xmat.reshape(3,3).T@(d.body(k).xpos-base.xpos)
                sample[k]=dict(lift_m=float(base.xpos[2]-H),sample_offset_m=delta.tolist(),
                               vertical_support_N=axial[k],weight_N=float(m.body(k).mass[0]*9.81),
                               slide_m=[float(d.joint(holder(k)+'__open_'+end).qpos[0]) for end in ENDS],
                               normal_N=loads[k])
            samples[times[i]]=sample
    report=dict(scope='Dry rigid transport frame only',model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                mujoco=mj.__version__,minimum_specimen_contact_radius_m=minimum,
                peak_single_pad_contact_N=peak,peak_depth_m=depth,samples=samples,
                unexpected=sorted(seen),warnings=d.warning.number.tolist())
    dest=BUILD/'evidence'/(path.stem+'.json')
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(path.name,minimum,depth,peak,len(seen),report['warnings'])
    for k in keys:
        final=samples['released'][k]
        raised=samples['raised'][k]
        if (seen or any(report['warnings']) or minimum[k]<FIELD
                or min(samples['opened'][k]['slide_m'])<=.001 or max(final['slide_m'])>.0001
                or raised['lift_m']<.014 or abs(final['lift_m'])>.00005
                or any(raised['normal_N'].get('pad_'+s,0)<=0 for s in SIDES)
                or any(final['normal_N'].get('rail_'+end,0)<=0 for end in ENDS)
                or final['normal_N'].get('rim',0)<=0 or raised['normal_N'].get('rim',0)<=0
                or abs(final['vertical_support_N']/final['weight_N']-1)>.05
                or abs(final['normal_N']['rim']/final['weight_N']-1)>.05
                or any(s.startswith(('finger_','pad_')) for s in final['normal_N'])):
            raise RuntimeError(f'Inspect {k} fixture in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-witnesses',action='store_true')
    args=parser.parse_args()
    for blank in (True,False):
        path=export_holders(blank)
        if args.exercise_witnesses:
            exercise_holders(path)
