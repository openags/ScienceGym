"""Carrier dock for the reconstructed cooler rails, separate from the FTIR tool tray.

The v3 docks card selects the envelope, four corner stops, a passive
retainer and three-point support. The transverse handles, spring-return
catches, slot keepers, material and dimensions below are fixture choices.
Only the two 340 mm rail coupons are loaded in the mechanical exercise.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD

TRAY='RETAINED_CARRIER'
DOCK='CARRIER_DOCK'
AL=2700
H=.025
DECK=.008
HALF_PITCH=.1625
LENGTH=.340
SIDES={'left':-1,'right':1}
ENDS={'front':-1,'back':1}
SEATS={'left':(-.155,-.120,0),'right':(.155,-.120,0),'rear':(0,.130,0)}


def carrier_parts(pitch=2*HALF_PITCH,length=LENGTH):
    """Preset each corner to a rail section at build time. No live adjuster."""
    yield 'deck',(.380,.300,DECK),(0,0,DECK/2)
    for end,dy in ENDS.items():
        yield 'handle_'+end,(.140,.018,.008),(0,dy*.175,.021)
        for side,dx in SIDES.items():
            suffix=side+'_'+end
            yield 'wing_'+suffix,(.130,.040,.008),(dx*.125,dy*.170,.004)
            yield 'post_'+suffix,(.010,.018,.009),(dx*.065,dy*.175,.0125)
            x=dx*pitch/2
            y=dy*(length/2-.012)
            yield 'corner_'+suffix,(.009,.024,.017),(x+dx*.0155,y,.0165)
            yield 'end_'+suffix,(.030,.006,.017),(x+dx*.002,dy*(length/2+.004),.0165)
            # Fits the existing 6 mm side opening between two rail flanges.
            yield 'keeper_'+suffix,(.004,.020,.004),(x+dx*.009,y,.018)


def fixed_parts():
    yield 'base',(.448,.376,.005),(0,0,-.0225)
    for name,(x,y,z) in SEATS.items():
        yield 'seat_'+name,(.033,.030,.020),(x,y,z-.010)
    for side,dx in SIDES.items():
        for end,dy in ENDS.items():
            yield 'guide_'+side+'_'+end,(.008,.028,.033),(dx*.195,dy*.108,-.0035)
        yield 'runner_'+side,(.026,.028,.016),(dx*.211,0,-.012)
    for end,dy in ENDS.items():
        # End guides are carried on small extensions of the dock plate.
        yield 'foot_'+end,(.048,.014,.005),(0,dy*.195,-.0225)
        yield 'guide_'+end,(.048,.008,.033),(0,dy*.195,-.0035)


def catches(side):
    dx=SIDES[side]
    yield 'latch_'+side,(.008,.022,.046),(dx*.202,0,.019)
    yield 'hook_'+side,(.018,.022,.006),(dx*.189,0,.012)


def rail_parts():
    # Same outer section as build_scene.extrusion, partitioned into
    # non-overlapping boxes. Area = 11² + 4*(7² - 2.5²) = 292 mm².
    yield 'core',(.011,LENGTH,.011),(0,0,0)
    for i in (-1,1):
        for j in (-1,1):
            yield f'flange_{i}_{j}',(.007,LENGTH,.0045),(i*.0065,0,j*.00775)
            yield f'lip_{i}_{j}',(.0045,LENGTH,.0025),(i*.00775,0,j*.00425)


def mass(parts):
    return sum(AL*math.prod(s) for _,s,_ in parts)


def build_carrier(api,origin):
    def boxes(parts,mat,role):
        for name,size,pos in parts:
            o=api['box'](name,size,pos,api[mat],role,bevel=.00015)
            o['geometry_basis']='v3 fixture reconstruction. Geometry and mass are not manufacturer specifications.'
    api['root'](DOCK,(*origin,H))
    boxes(fixed_parts(),'DARK','dock_support')
    for side in SIDES:
        boxes(catches(side),'AL','spring_catch')
    api['root'](TRAY,(*origin,H))
    boxes(carrier_parts(),'BRUSH','structural_carrier')
    export_carrier()


def check_carrier(objects):
    def part(key,root=TRAY):
        return objects[root+'__'+key]
    pieces=[part(name) for name,_,_ in carrier_parts()]
    outer=[max(o.location[i]+o.dimensions[i]/2 for o in pieces)
           -min(o.location[i]-o.dimensions[i]/2 for o in pieces) for i in range(3)]
    seats=[part('seat_'+s,DOCK) for s in SEATS]
    grips=[part('handle_'+k) for k in ENDS]
    keepers=[part('keeper_'+s+'_'+e) for s in SIDES for e in ENDS]
    latches=[part('latch_'+k,DOCK) for k in SIDES]
    deck=part('deck')
    top=deck.location.z+deck.dimensions.z/2
    overlap=min(outer[0]/2-abs(o.location.x)+o.dimensions.x/2
                for o in (part('hook_'+s,DOCK) for s in SIDES))
    centers=[[o.location.x,o.location.y,o.location.z+o.dimensions.z/2] for o in seats]
    fits=True
    for color in ('WHITE','BLACK'):
        for side,dx in SIDES.items():
            rail=objects[f'COOLER_{color}__rail_{dx*HALF_PITCH}_core']
            fits &= abs(rail.dimensions.y-LENGTH)<1e-6 and abs(rail.location.x-dx*HALF_PITCH)<1e-6
            for end in ENDS:
                k=part('keeper_'+side+'_'+end)
                fits &= (.0055 < abs(k.location.x-rail.location.x)-k.dimensions.x/2 < .010
                         and abs(k.location.z-top-.010)+k.dimensions.z/2<.003)
    return dict(root=TRAY,dock=DOCK,outer_m=outer,seat_ids=[s.name for s in seats],
                grip_ids=[s.name for s in grips],latch_ids=[s.name for s in latches],
                keeper_ids=[s.name for s in keepers],carrier_mass_kg=mass(carrier_parts()),
                rail_pair_mass_kg=2*mass(rail_parts()),deck_top_m=top,seat_centers_m=centers,
                hook_overlap_m=overlap,supported_geometry=bool(fits and overlap>0
                    and all(abs(z)<1e-6 for _,_,z in centers)
                    and all(abs(u-v)<1e-6 for u,v in zip(outer,(.38,.38,.025)))))


def vec(values):
    return ' '.join(f'{v:.12g}' for v in values)


def boxes(parent,name,parts):
    for key,size,pos in parts:
        ET.SubElement(parent,'geom',name=name+'__'+key,type='box',pos=vec(pos),
                      size=vec(value/2 for value in size),density=str(AL))


def export_carrier():
    """Local fixture. No joint between rails, deck, support pads or fork."""
    root=ET.Element('mujoco',model=DOCK)
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    world=ET.SubElement(root,'worldbody')
    boxes(world,DOCK,fixed_parts())
    for side,dx in SIDES.items():
        latch=ET.SubElement(world,'body',name=DOCK+'__latch_'+side)
        ET.SubElement(latch,'joint',name='release_'+side,type='slide',axis=f'{dx} 0 0',
                      damping='4',stiffness='185',range='0 .024',solreflimit='.001 1')
        boxes(latch,DOCK,catches(side))
    carrier=ET.SubElement(world,'body',name=TRAY)
    ET.SubElement(carrier,'freejoint')
    boxes(carrier,TRAY,carrier_parts())
    for side,dx in SIDES.items():
        name='rail_'+side
        rail=ET.SubElement(world,'body',name=name,pos=f'{dx*HALF_PITCH} 0 {DECK+.010}')
        ET.SubElement(rail,'freejoint')
        boxes(rail,name,rail_parts())
    path=BUILD/'geometry/carrier.xml'
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_carrier(path):
    """First load the closed catches, then release, lift, reseat and relock."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    root=ET.parse(path).getroot()
    world=root.find('worldbody')
    fork=ET.SubElement(world,'body')
    ET.SubElement(fork,'joint',name='lift',type='slide',axis='0 0 1',damping='30')
    for side,dy in ENDS.items():
        ET.SubElement(fork,'geom',name='fork_'+side,type='box',pos=f'0 {dy*.175} .012',
                      size='.040 .007 .004',mass='.20')
    for side,dx in SIDES.items():
        pad=ET.SubElement(world,'body',pos=f'{dx*.1955} 0 .034')
        ET.SubElement(pad,'joint',name=side,type='slide',axis=f'{dx} 0 0',damping='4')
        ET.SubElement(pad,'geom',name='push_'+side,type='box',size='.002 .008 .005',mass='.04')
    m=mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'))
    d=mj.MjData(m)
    joints=[m.joint(k) for k in ('lift','left','right')]
    q=[j.qposadr[0] for j in joints]
    v=[j.dofadr[0] for j in joints]
    names=[m.geom(i).name for i in range(m.ngeom)]
    samples={}
    times={600:'seated',11500:'locked_pull',20700:'supported',24000:'unlocked',
           38400:'raised',53200:'landed',59999:'released'}
    unexpected=set()
    depth=0.
    peaks={}
    at_peak={}
    force=np.zeros(6)
    carrier=d.body(TRAY)
    weight=(mass(carrier_parts())+2*mass(rail_parts()))*9.81
    # Fork actuator budget includes its own mass plus 10% payload margin.
    max_lift=.4*9.81+1.10*weight
    def ramp(a,b):
        u=min(1.,max(0.,(t-a)/(b-a)))
        return u*u*(3-2*u)
    for i in range(60000):
        t=d.time
        # Take up 1 mm under the handles, take the load, traverse the 1 mm
        # latch play, then apply the proof load. Reverse before unlocking.
        touch=.001*(ramp(.10,.25)-ramp(5.65,5.85))
        supported=weight/18000*(ramp(.25,.52)-ramp(1.78,2.04)+ramp(2.43,2.72)-ramp(4.95,5.25))
        play=.001*(ramp(.58,.90)-ramp(1.40,1.72))
        proof=.10*weight/18000*(ramp(.91,1.10)-ramp(1.18,1.35))
        height=touch+supported+play+proof+.040*(ramp(2.78,3.68)-ramp(3.95,4.85))
        reach=.021*(ramp(2.10,2.35)-ramp(5.35,5.60))
        for k,(target,kp,kd,limit) in enumerate(((height,18000,190,max_lift),(reach,4500,18,7),(reach,4500,18,7))):
            cmd=kp*(target-d.qpos[q[k]])-kd*d.qvel[v[k]]
            if k==0:
                cmd+=.4*9.81
            d.qfrc_applied[v[k]]=min(limit,max(-limit,cmd))
        mj.mj_step(m,d)
        loads={}
        first={}
        for j,(a,b) in enumerate(d.contact.geom):
            ga,gb=names[a],names[b]
            if ga.startswith(TRAY) or ga.startswith('push_'):
                ga,gb=gb,ga
            if ga.startswith('rail_') and gb.startswith(TRAY):
                key=ga.split('__')[0]
            elif ga.startswith(DOCK) and gb.startswith(TRAY):
                key=ga.split('__')[1]
            elif ga.startswith('fork_') and gb==TRAY+'__handle_'+ga[5:]:
                key=ga
            elif gb.startswith('push_') and ga==DOCK+'__latch_'+gb[5:]:
                key=gb
            elif ga.startswith(DOCK+'__runner_') and gb.startswith(DOCK+'__latch_'):
                continue
            else:
                unexpected.add((ga,gb))
                continue
            mj.mj_contactForce(m,d,j,force)
            loads[key]=loads.get(key,0.)+float(force[0])
            if key not in first or d.contact[j].dist<d.contact[first[key]].dist:
                first[key]=j
        if d.ncon:
            depth=max(depth,-float(d.contact.dist.min()))
        for key,value in loads.items():
            if value>peaks.get(key,0.):
                peaks[key]=value
                c=d.contact[first[key]]
                at_peak[key]=dict(t_s=t,depth_m=-float(c.dist),
                                  normal_velocity_m_s=float(d.efc_vel[c.efc_address]))
        if i in times:
            shifts={}
            overlaps={}
            for side,dx in SIDES.items():
                rail=d.body('rail_'+side)
                shifts[side]=(carrier.xmat.reshape(3,3).T@(rail.xpos-carrier.xpos)
                              -[dx*HALF_PITCH,0,DECK+.010]).tolist()
                hook=d.geom(DOCK+'__hook_'+side)
                overlaps[side]=float(.19-dx*(hook.xpos[0]-carrier.xpos[0])+.009)
            samples[times[i]]=dict(t_s=t,normal_N=loads,hook_overlap_m=overlaps,
                                    carrier_xyz_m=carrier.xpos.tolist(),rail_shift_m=shifts)
    report=dict(scope='Local dock and two aluminium rail specimens. No complete cooler.',
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mujoco=mj.__version__,
                carrier_mass_kg=float(m.body(TRAY).mass[0]),rail_pair_mass_kg=2*mass(rail_parts()),
                samples=samples,peak_normal_N=peaks,peak_contact=at_peak,peak_depth_m=depth,
                payload_and_tray_weight_N=weight,max_fork_drive_N=max_lift,
                unexpected=sorted(unexpected),warnings=d.warning.number.tolist())
    dest=BUILD/'evidence/carrier.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(report)
    high=samples['raised']
    final=samples['released']
    if (unexpected or any(report['warnings']) or high['carrier_xyz_m'][2]<.03
            or any(samples['locked_pull']['normal_N'].get('hook_'+s,0)<=0 for s in SIDES)
            or any(sample['normal_N'].get('seat_'+s,0)<=0 for s in SEATS
                   for sample in (samples['seated'],samples['unlocked'],samples['landed'],final))
            or any(samples['unlocked']['hook_overlap_m'][s]>=0 or final['hook_overlap_m'][s]<=0
                   or final['normal_N'].get('rail_'+s,0)<=0 or high['normal_N'].get('rail_'+s,0)<=0
                   or max(map(abs,final['rail_shift_m'][s]))>=.001 for s in SIDES)
            or any(k.startswith(('fork_','push_')) for k in final['normal_N'])
            or any(high['normal_N'].get('fork_'+s,0)<=0 for s in ENDS)):
        raise RuntimeError(f'Inspect cradle, handles and catches in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-carrier',action='store_true')
    args=parser.parse_args()
    path=export_carrier()
    if args.exercise_carrier:
        exercise_carrier(path)
