"""Pre-cut stock transfer for the five Bhatia optical witnesses.

40 mm sheets, aluminium thickness, holders, fixed retainers, frame stock
and all handling parameters are reconstruction choices. Material mapping
uses the paper and SI as in witness_holders. Films are already sandwiched
at the perimeter. No unsupported film, cutting, opening or optics model.
"""
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD
from witness_holders import ALL, COPPER, LAYERS, THICK, SAMPLE, SIDES, ENDS

DOCK='STOCK_DOCK'
LOTS={**{k:'copper_stock_lot' for k in COPPER},'W_aluminum':'reflector_aluminum_lot',
      'W_nanoporous_PE':'Targray_film_lot','W_LDPE':'LDPE_film_lot'}
X={k:(i-2)*.079 for i,k in enumerate(ALL)}
WIDTH=.040
H=.012
BOTTOM=.003
FRAME=.0008
DIVIDER=.0022
ROOM=.00035
TRAVEL=.092
RAILS={'source':0.,'destination':TRAVEL}


def box_id(key):
    return 'STOCK_'+key


def level(key):
    return 2*FRAME+LAYERS[key] if key in LAYERS else THICK


def pitch(key):
    return level(key)+ROOM+DIVIDER if key in LAYERS else 0.


def stock(key):
    if key in LAYERS:
        yield '_lower',BOTTOM
        yield '_upper',BOTTOM+pitch(key)
    else:
        yield '',BOTTOM


def dock_parts():
    for station,y in RAILS.items():
        for end,dy in ENDS.items():
            yield f'{station}_{end}',(.392,.008,H),(0,y+dy*.018,H/2)
    for side,s in SIDES.items():
        yield 'tie_'+side,(.006,TRAVEL+.044,.005),(s*.199,TRAVEL/2,.0025)


def tray_parts(key):
    cover=BOTTOM+pitch(key)+level(key)+ROOM
    top=cover+.0015
    for side,s in SIDES.items():
        yield 'ear_'+side,(.010,.014,.004),(s*.029,0,.002)
        yield 'wall_'+side,(.003,.048,top),(s*.0225,0,top/2)
    for end,s in ENDS.items():
        yield 'wall_'+end,(.042,.003,top),(0,s*.0225,top/2)
        yield 'support_'+end,(.042,.006,BOTTOM),(0,s*.018,BOTTOM/2)
        if key in LAYERS:
            yield 'separator_'+end,(.042,.006,DIVIDER),(0,s*.018,BOTTOM+pitch(key)-DIVIDER/2)
        yield 'retainer_'+end,(.042,.004,.0015),(0,s*.019,cover+.00075)
    yield 'tag',(.048,.012,.003),(0,-.030,.0015)


def sheet_parts(key,suffix):
    """One independent rigid body per sheet, including its own boundary strips."""
    t=LAYERS.get(key,THICK)
    if key not in LAYERS:
        yield 'sheet',(WIDTH,WIDTH,t),(0,0,t/2),'COPPER' if key in COPPER else 'AL',8960 if key in COPPER else 2700
        return
    yield 'sheet'+suffix,(WIDTH,WIDTH,t),(0,0,FRAME+t/2),'FILM',920
    for face,z in [('',FRAME/2),('_top',FRAME*1.5+t)]:
        stem='frame'+suffix+face+'_'
        for end,s in ENDS.items():
            yield stem+end,(.040,.004,FRAME),(0,s*.018,z),'DARK',1200
        for side,s in SIDES.items():
            yield stem+side,(.004,.032,FRAME),(s*.018,0,z),'DARK',1200


def build_stock(api,origin):
    def boxes(rows,mat,role):
        for name,size,pos in rows:
            o=api['box'](name,size,pos,api[mat],role,bevel=.0001)
            o['geometry_basis']='Selected square stock fixture, before cutting. No production tooling claim.'
    api['root'](DOCK,(*origin,0))
    boxes(dock_parts(),'DARK','station_support')
    for key,x in X.items():
        api['root'](box_id(key),(origin[0]+x,origin[1],H))
        boxes(tray_parts(key),'BRUSH','stock_tray')
        label=api['label']('label',key,(0,-.0276,.00308),.004,api['DARK'],False)
        lot=api['label']('lot',LOTS[key],(0,-.0327,.00308),.003,api['DARK'],False)
        for tag in (label,lot):
            tag.data.align_x=tag.data.align_y='CENTER'
        for suffix,base in stock(key):
            for name,size,(u,v,w),mat,_ in sheet_parts(key,suffix):
                sheet=name.startswith('sheet')
                obj=api['box'](name,size,(u,v,w+base),api[mat],
                               'uncut_sheet' if sheet else 'film_frame',bevel=0)
                obj['contact_target']=LOTS[key]
                obj['geometry_basis']='Estimated 40 mm square, separate before cutting. Framed films use rigid margins.'
    export_stock()


def check_stock(objects):
    checks=[]
    for key in ALL:
        root=box_id(key)
        def obj(s):
            return objects[root+'__'+s]
        def names(prefix,values):
            return [obj(prefix+s).name for s in values]
        sheets=[obj('sheet'+s) for s,_ in stock(key)]
        frames=[obj(name).name for s,_ in stock(key) for name,*_ in sheet_parts(key,s)
                if name.startswith('frame')]
        xy=list(sheets[0].dimensions[:2])
        t=sheets[0].dimensions.z
        margin=min(xy)/2-SAMPLE
        air=sheets[1].location.z-sheets[0].location.z-t if frames else None
        supports=names('support_',ENDS)
        separators=names('separator_',ENDS) if frames else []
        retainers=names('retainer_',ENDS)
        clear=all(abs(objects[n].location.y)-objects[n].dimensions.y/2>SAMPLE
                  for n in supports+separators+retainers)
        for i,(suffix,_) in enumerate(stock(key)):
            piece=obj('frame'+suffix+'_front') if frames else sheets[i]
            seat=obj('separator_front' if i else 'support_front')
            clear &= abs(piece.location.z-seat.location.z-(seat.dimensions.z+piece.dimensions.z)/2)<1e-6
        checks.append(dict(identity=key,root=root,lot=LOTS[key],label=obj('label').name,
                           sheets=[o.name for o in sheets],ears=names('ear_',SIDES),
                           supports=supports,retainers=retainers,separators=separators,frames=frames,
                           stock_xy_m=xy,thickness_m=t,cut_margin_m=margin,protected_diameter_m=2*SAMPLE,
                           layer_clearance_m=air,supported_geometry=bool(clear and margin>0 and
                           (air is None or air>0) and all(abs(o.dimensions.z-LAYERS.get(key,THICK))<1e-7
                                                         for o in sheets))))
    return checks


def vec(v):
    return ' '.join(f'{a:.12g}' for a in v)


def export_stock():
    root=ET.Element('mujoco',model=DOCK)
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001',
                  friction='.5 .001 .0001')
    world=ET.SubElement(root,'worldbody')
    def box(parent,prefix,name,size,pos,rho):
        ET.SubElement(parent,'geom',name=prefix+'__'+name,type='box',size=vec(u/2 for u in size),
                      pos=vec(pos),density=str(rho))
    for row in dock_parts():
        box(world,DOCK,*row,2700)
    for key,x in X.items():
        tag=box_id(key)
        tray=ET.SubElement(world,'body',name=tag,pos=vec((x,0,H)))
        ET.SubElement(tray,'freejoint')
        for row in tray_parts(key):
            box(tray,tag,*row,2700)
        for suffix,z in stock(key):
            sheet=ET.SubElement(world,'body',name=tag+'__sheet'+suffix,pos=vec((x,0,H+z)))
            ET.SubElement(sheet,'freejoint')
            for name,size,pos,_,rho in sheet_parts(key,suffix):
                box(sheet,tag,name,size,pos,rho)
    path=BUILD/'geometry/stock_holders.xml'
    path.parent.mkdir(exist_ok=True,parents=True)
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_stock(path):
    """Transfer five independently supported boxes in one batch by their ears."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    tree=ET.parse(path).getroot()
    world=tree.find('worldbody')
    for key,x in X.items():
        arm=ET.SubElement(world,'body',name='fork_'+key,pos=f'{x} 0 {H}')
        ET.SubElement(arm,'joint',name='lift_'+key,type='slide',axis='0 0 1',damping='2')
        ET.SubElement(arm,'joint',name='move_'+key,type='slide',axis='0 1 0',damping='.08')
        for side,s in SIDES.items():
            # The front tag shifts the lightest loaded box 5.6 mm from
            # center. Bear on the full 14 mm ears with 1 mm pad overhang.
            ET.SubElement(arm,'geom',name=key+'__fork_'+side,type='box',size='.004 .008 .002',
                          pos=f'{s*.029} 0 -.00225',mass='.010')
    m=mj.MjModel.from_xml_string(ET.tostring(tree,encoding='unicode'))
    d=mj.MjData(m)
    def ids(prefix):
        items=[m.joint(prefix+k) for k in ALL]
        return [item.qposadr[0] for item in items],[item.dofadr[0] for item in items]
    q,v=ids('lift_')
    y,w=ids('move_')
    # Index exact contact pairs so the central work area is checked at every step.
    allowed=np.zeros((m.ngeom,m.ngeom),dtype=int)
    sheet_body=np.zeros_like(allowed)
    labels=[None]
    def pair(first,second,label,sheet=None):
        a,b=m.geom(first).id,m.geom(second).id
        labels.append((key,label))
        allowed[a,b]=allowed[b,a]=len(labels)-1
        if sheet is not None:
            sheet_body[a,b]=sheet_body[b,a]=m.body(sheet).id
    weights={}
    parts={}
    for key in ALL:
        tag=box_id(key)
        pieces=[tag+'__sheet'+s for s,_ in stock(key)]
        weights[key]=sum(m.body(k).mass[0] for k in [tag]+pieces)*9.81
        for end in ENDS:
            for station in RAILS:
                for bottom in ['support_'+end,'wall_left','wall_right','wall_'+end]:
                    pair(tag+'__'+bottom,DOCK+'__'+station+'_'+end,station+'_'+end)
            for suffix,_ in stock(key):
                sheet=tag+'__sheet'+suffix
                parts[sheet]=key
                support='separator_' if suffix=='_upper' else 'support_'
                if key in LAYERS:
                    for pad in (end,'left','right'):
                        pair(tag+'__'+support+end,tag+'__frame'+suffix+'_'+pad,'sheet'+suffix,sheet)
                else:
                    pair(tag+'__'+support+end,sheet,'sheet',sheet)
        for side in SIDES:
            pair(tag+'__ear_'+side,key+'__fork_'+side,'fork_'+side)
    samples={}
    unexpected=set()
    inactive=0
    times={300:'rest',5800:'raised',10200:'moving',14700:'arrived',21399:'released'}
    depth=peak=0.
    minimum=np.full(m.nbody,np.inf)
    weight=np.array([weights[k] for k in ALL])
    def ramp(start,end):
        r=min(1.,max(0.,(t-start)/(end-start)))
        return r*r*(3-2*r)
    for step in range(21400):
        t=d.time
        # Finite-mass pads. The boxes and the seven sheets have only free joints.
        rise=.017*(ramp(.23,.54)-ramp(1.49,1.84))
        rise+=.00025*(ramp(.04,.12)-ramp(1.98,2.08))
        take=weight/2000*(ramp(.12,.22)-ramp(1.86,1.98))
        d.qfrc_applied[v]=np.clip(2000*(rise+take-d.qpos[q])-14*d.qvel[v]+.020*9.81,-1.,1.)
        d.qfrc_applied[w]=np.clip(1800*(TRAVEL*ramp(.63,1.39)-d.qpos[y])-14*d.qvel[w],-.3,.3)
        mj.mj_step(m,d)
        if not d.ncon:
            raise RuntimeError('All supports lost')
        a,b=d.contact.geom.T
        keys=allowed[a,b]
        if not np.all(keys):
            for j in np.flatnonzero(keys==0):
                unexpected.add((m.geom(a[j]).name,m.geom(b[j]).name))
        bodies=sheet_body[a,b]
        subset=bodies!=0
        rows=bodies[subset]
        local=np.einsum('nji,nj->ni',d.xmat[rows].reshape(-1,3,3),d.contact.pos[subset]-d.xpos[rows])
        np.minimum.at(minimum,rows,np.hypot(local[:,0],local[:,1]))
        depth=max(depth,-float(d.contact.dist.min()))
        addresses=d.contact.efc_address
        # Geometric contacts without force constraints still participate
        # in the area and pair checks. Never index efc_force with -1.
        active=addresses>=0
        inactive+=int(np.count_nonzero(~active))
        totals=np.bincount(keys[active],weights=d.efc_force[addresses[active]],minlength=1)
        peak=max(peak,float(totals.max()))
        if step not in times:
            continue
        loads={k:{} for k in ALL}
        for j in np.flatnonzero(totals):
            if j:
                key,label=labels[j]
                loads[key][label]=loads[key].get(label,0.)+float(totals[j])
        info={}
        for key in ALL:
            tag=box_id(key)
            tray=d.body(tag)
            rot=tray.xmat.reshape(3,3).T
            offsets={s:(rot@(d.body(s).xpos-tray.xpos)).tolist() for s in parts if parts[s]==key}
            info[key]=dict(lot=LOTS[key],normal_N=loads[key],weight_N=float(weights[key]),
                           xyz_m=tray.xpos.tolist(),sheet_positions_local_m=offsets)
        samples[times[step]]=info
    contact={s:float(minimum[m.body(s).id]) for s in parts}
    report=dict(scope='Closed stock boxes. Rigid edges. No bare film handling or cutting.',
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mujoco=mj.__version__,
                samples=samples,minimum_stock_contact_radius_m=contact,
                peak_pair_N=peak,peak_depth_m=depth,unexpected=sorted(unexpected),
                inactive_contact_count=inactive,warnings=d.warning.number.tolist())
    dest=BUILD/'evidence/stock_holders.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(contact,depth,peak,sorted(unexpected),report['warnings'])
    for key in ALL:
        final=samples['released'][key]
        moving=samples['moving'][key]
        loads=final['normal_N']
        support=sum(loads.get('destination_'+end,0) for end in ENDS)
        if (unexpected or any(report['warnings']) or min(contact.values())<SAMPLE
                or any(moving['normal_N'].get('fork_'+s,0)<=0 for s in SIDES)
                or moving['xyz_m'][2]<H+.015 or abs(final['xyz_m'][1]-TRAVEL)>.001
                or any(loads.get('destination_'+s,0)<=0 for s in ENDS)
                or any(k.startswith(('fork_','source_')) for k in loads)
                or abs(support/weights[key]-1)>.05):
            raise RuntimeError(f'Inspect {key} support in {dest}')
        for suffix,z in stock(key):
            s=box_id(key)+'__sheet'+suffix
            u,v,h=final['sheet_positions_local_m'][s]
            if (abs(h-z)>.0001 or math.hypot(u,v)>.001
                    or abs(loads.get('sheet'+suffix,0)/(9.81*m.body(s).mass[0])-1)>.05):
                raise RuntimeError(f'Inspect designated layer {s} in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-stock',action='store_true')
    args=parser.parse_args()
    path=export_stock()
    if args.exercise_stock:
        exercise_stock(path)
