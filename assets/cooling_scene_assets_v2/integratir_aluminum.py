"""PIKE IntegratIR gravity support for the selected bare aluminium witness.

PIKE 350-048400-01, printed pp. 1, 3–5:
https://www.piketech.com/files/user-manuals/MidIntegratIRwDTGSManual.pdf
The horizontal 18 mm top opening is documented. Port OD, rim height,
0.1 mm edge relief, the local staging position and thin jaws follow the
reconstruction or fixture choices. No window, factory latch or weight.
Only the exterior operations are modeled. No spectrometer response.
"""
import hashlib
import json
import math
import xml.etree.ElementTree as ET

from interaction_geometry import BUILD
from witness_holders import BASE, FIELD, SAMPLE, THICK, ENDS, SIDES, holder, vec, export_holders

ROOT='THERMO_NICOLET_6700'
PORT=ROOT+'__IntegratIR_18mm_sample_port'
BASEPLATE=ROOT+'__IntegratIR_base'
KEY='W_aluminum'
HOLDER=holder(KEY)
COUPON=HOLDER+'__blank'
STAGE=(-.0325,-.233,.074)
TARGET=(-.0325,-.140,.163)
RADIUS=.015
LIP=.004
BEVEL=.0001
SEGMENTS=128


def check_integratir(objects):
    ring=objects[PORT]
    plate=objects[BASEPLATE]
    obj=objects[COUPON]
    radii=[math.hypot(v.co.x,v.co.y) for v in ring.data.vertices]
    top=ring.location.z+ring.dimensions.z/2
    stage_fit=all(abs(STAGE[i]-plate.location[i])+extent<=plate.dimensions[i]/2
                  for i,extent in enumerate((.027,.018)))
    compatible=(stage_fit and abs(plate.location.z+plate.dimensions.z/2-STAGE[2])<1e-6
                and abs(min(radii)-FIELD)<1e-6 and abs(max(radii)-RADIUS)<1e-6
                and all(abs(ring.location[i]-TARGET[i])<1e-6 for i in (0,1))
                and abs(top-TARGET[2])<1e-6 and abs(ring.dimensions.z-LIP)<1e-6
                and abs(obj.dimensions.x-2*SAMPLE)<1e-6 and abs(obj.dimensions.z-THICK)<1e-6)
    return dict(port=PORT,coupon=COUPON,holder=HOLDER,holder_staging_m=STAGE,
                port_top_m=top,port_diameter_m=min(radii)*2,port_outer_diameter_m=max(radii)*2,
                coupon_diameter_m=obj.dimensions.x,coupon_thickness_m=obj.dimensions.z,
                coverage_margin_m=obj.dimensions.x/2-min(radii),supported_geometry=compatible,
                measurement_face='-Z',scope='One horizontal aluminium coupon. No optical qualification.')


def export_integratir():
    """Reuse a single loaded holder with its original slides and masses."""
    src=BUILD/'geometry/witness_holders.xml'
    root=ET.parse(src if src.exists() else export_holders()).getroot()
    root.set('model','integratir_aluminum')
    world=root.find('worldbody')
    assets=root.find('asset')
    for element in list(world):
        if element.get('name') not in (HOLDER,KEY):
            world.remove(element)
    keep={g.get('mesh') for g in world.iter('geom')}
    for element in list(assets):
        if element.get('name') not in keep:
            assets.remove(element)
    world.find(f"body[@name='{HOLDER}']").set('pos',vec(STAGE))
    sample=world.find(f"body[@name='{KEY}']")
    sample.set('pos',vec((STAGE[0],STAGE[1],STAGE[2]+BASE)))
    # Present opposite planar facets of the 96-sided coupon to the pads.
    sample.set('euler',vec((0,0,math.pi/96)))
    ET.SubElement(world,'geom',name=BASEPLATE,type='box',size='.10 .12 .004',pos='-.0325 -.14 .070')
    ET.SubElement(world,'geom',name=ROOT+'__IntegratIR_sphere_housing',type='cylinder',
                  size='.044 .0425',pos='-.0325 -.14 .1165')
    ET.SubElement(world,'geom',name=ROOT+'__IntegratIR_selector',type='cylinder',
                  size='.009 .006',pos='-.0325 -.193 .105',euler=vec((math.pi/2,0,0)))
    for i,x in enumerate((-.17,.105)):
        ET.SubElement(world,'geom',name=f'bay_wall_{i}',type='box',size='.005 .17 .08',pos=f'{x} -.1525 .14')
    ET.SubElement(world,'geom',name='bay_lid',type='box',size='.135 .1 .0125',pos='-.0325 .015 .29')
    # Inscribe the clear aperture, never allowing any sector into r < 9 mm.
    # The real Blender rim has rounded edges. Approximate the upper edge
    # relief with one linear chamfer, leaving the same flat seating radius.
    half=math.pi/SEGMENTS
    ri=FIELD/math.cos(half)
    section=((ri,-LIP),(RADIUS,-LIP),(RADIUS,-BEVEL),(RADIUS-BEVEL,0),
             (ri+BEVEL,0),(ri,-BEVEL))
    pts=[(r*math.cos(a),r*math.sin(a),z) for r,z in section for a in (-half,half)]
    ET.SubElement(assets,'mesh',name='port_sector',vertex=vec(v for p in pts for v in p))
    for i in range(SEGMENTS):
        ET.SubElement(world,'geom',name=f'{PORT}_{i}',type='mesh',mesh='port_sector',
                      euler=vec((0,0,i*2*half)),pos=vec(TARGET))
    path=BUILD/'geometry/integratir_aluminum.xml'
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)
    return path


def exercise_port(path):
    """Free coupon and carrier. The fixture drives only pads and tab openers."""
    import mujoco as mj
    import numpy as np

    root=ET.parse(path).getroot()
    world=root.find('worldbody')
    # Local thin-jaw fixture. The model does not represent a qualified
    # robot tool or resolve its upstream carriage/gantry swept volume.
    start=STAGE[2]+BASE
    arm=ET.SubElement(world,'body',name='carriage',pos=vec((*STAGE[:2],start+THICK/2)))
    ET.SubElement(arm,'inertial',pos='0 0 0',mass='.018',diaginertia='.00001 .00001 .00001')
    for name,axis in [('lift','0 0 1'),('reach','0 1 0')]:
        ET.SubElement(arm,'joint',name=name,type='slide',axis=axis,damping='2')
    for side,s in SIDES.items():
        jaw=ET.SubElement(arm,'body',pos=f'{s*.0135} 0 0')
        ET.SubElement(jaw,'joint',type='slide',name=side,axis=f'{-s} 0 0',damping='.8')
        ET.SubElement(jaw,'geom',type='box',name='jaw_'+side,size='.00075 .001 .0001',
                      mass='.001',friction='.6 .00005 .00001',condim='4')
    for end,s in ENDS.items():
        finger=ET.SubElement(world,'body',pos=vec((STAGE[0],STAGE[1]+s*.0132,start+THICK+.0022)))
        ET.SubElement(finger,'joint',name=end,type='slide',axis=f'0 {s} 0',damping='.32')
        ET.SubElement(finger,'geom',name='finger_'+end,type='box',size='.001 .0005 .0005',mass='.001')
    m=mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'))
    d=mj.MjData(m)
    sheet=d.body(KEY)
    tray=d.body(HOLDER)
    weight=float(m.body(KEY).mass[0]*9.81)
    controls=[m.joint(k) for k in ('lift','reach','left','right','front','back')]
    q=[j.qposadr[0] for j in controls]
    v=[j.dofadr[0] for j in controls]
    kp=np.array([3400,3400,400,400,500,500])
    kd=np.array([14,14,.60,.60,1.1,1.1])
    limits=np.array([1.,1.,.06,.06,.3,.3])
    gravity=np.array([.02*9.81,0,0,0,0,0])
    labels=['unexpected','base','holder','port','left','right','front','back']
    allowed=np.zeros((m.ngeom,m.ngeom),np.int8)
    names=[m.geom(i).name for i in range(m.ngeom)]
    def pair(a,b,label):
        i,j=m.geom(a).id,m.geom(b).id
        allowed[i,j]=allowed[j,i]=labels.index(label)
    for g in names:
        if g.startswith(HOLDER+'__seat_'):
            pair(g,BASEPLATE,'base')
            pair(g,COUPON,'holder')
        if g.startswith(HOLDER+'__ear_'):
            pair(g,BASEPLATE,'base')
        if g.startswith(PORT+'_'):
            pair(g,COUPON,'port')
    for end in ENDS:
        pair(HOLDER+'__latch_'+end,'finger_'+end,end)
    for side in SIDES:
        pair(COUPON,'jaw_'+side,side)
    observed={}
    rejected=set()
    peaks=np.zeros(len(labels))
    minimum={k:None for k in ('holder','port','jaw')}
    intrusion=slip=max_offset=max_tilt=0.
    lowest=None
    times={500:'loaded',2450:'slides_open',3950:'gripped',16700:'outbound',
           25100:'landed',30100:'released',34500:'regripped',43200:'return',
           56200:'reseated',62299:'restored'}
    def ramp(t,a,b):
        u=min(1.,max(0.,(t-a)/(b-a)))
        return u*u*(3-2*u)
    def reference(t):
        # Mirror the outward stroke to return the same specimen.
        s=min(t,5.96-t)
        tabs=.0028*(ramp(t,.07,.24)-ramp(t,5.98,6.17))
        pinch=.000345*(ramp(s,.25,.39)-ramp(s,2.54,2.68))
        above=TARGET[2]-start+.012
        rise=above*ramp(s,.43,1.21)-.012*ramp(s,2.11,2.46)
        reach=(TARGET[1]-STAGE[1])*ramp(s,1.26,2.06)
        return np.array([rise,reach,pinch,pinch,tabs,tabs])
    for step in range(62300):
        t=d.time
        goal=reference(t)
        d.qfrc_applied[v]=np.clip(kp*(goal-d.qpos[q])-kd*d.qvel[v]+gravity,-limits,limits)
        mj.mj_step(m,d)
        a,b=d.contact.geom.T
        groups=allowed[a,b]
        for i in np.flatnonzero(groups==0):
            rejected.add((names[a[i]],names[b[i]]))
        active=d.contact.efc_address>=0
        loads=np.bincount(groups[active],weights=d.efc_force[d.contact.efc_address[active]],
                          minlength=len(labels))
        peaks=np.maximum(peaks,loads)
        if d.ncon:
            intrusion=max(intrusion,-float(d.contact.dist.min()))
        points=(groups>=2)&(groups<=5)
        if np.any(points):
            hit=(d.contact.pos[points]-sheet.xpos)@sheet.xmat.reshape(3,3)
            radial=np.hypot(hit[:,0],hit[:,1])
            sample_groups=groups[points]
            for k,mask in [('holder',sample_groups==2),('port',sample_groups==3),('jaw',sample_groups>=4)]:
                if np.any(mask):
                    value=float(radial[mask].min())
                    minimum[k]=value if minimum[k] is None else min(minimum[k],value)
        offset=float(np.linalg.norm(sheet.xpos[:2]-TARGET[:2]))
        tilt=math.acos(float(np.clip(sheet.xmat[8],-1,1)))
        if .45<t<2.4 or 3.56<t<5.51:
            slip=max(slip,abs(float(sheet.xpos[2]+THICK/2-d.body('carriage').xpos[2])))
        if 2.72<t<3.24:
            max_offset=max(max_offset,offset)
            max_tilt=max(max_tilt,tilt)
            lowest=float(loads[3]) if lowest is None else min(lowest,float(loads[3]))
        if step in times:
            observed[times[step]]=dict(t_s=t,coupon_xyz_m=sheet.xpos.tolist(),holder_xyz_m=tray.xpos.tolist(),
                    center_error_m=offset,tilt_rad=tilt,normal_N=dict(zip(labels,loads.tolist())),
                    slide_m=[float(d.joint(HOLDER+'__open_'+s).qpos[0]) for s in ENDS])
    report=dict(scope='Aluminium only. Local horizontal dry support and recovery.',
                model_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),mujoco=mj.__version__,
                weight_N=weight,samples=observed,peak_normal_N=dict(zip(labels,peaks.tolist())),
                minimum_contact_radius_m=minimum,peak_depth_m=intrusion,max_jaw_slip_z_m=slip,
                max_released_offset_m=max_offset,max_released_tilt_rad=max_tilt,
                coverage_margin_m=SAMPLE*math.cos(math.pi/96)-FIELD-max_offset,
                minimum_released_support_N=lowest,warnings=d.warning.number.tolist(),unexpected=sorted(rejected))
    ok=(not rejected and not any(report['warnings'])
        and all(r is not None and r>=FIELD for r in minimum.values())
        and minimum['jaw']>.012 and max_offset<.0005 and max_tilt<math.radians(5)
        and lowest>.95*weight and slip<.00015 and max(observed['restored']['slide_m'])<.0001)
    for label,seat in [('loaded','holder'),('released','port'),('restored','holder')]:
        forces=observed[label]['normal_N']
        ok &= abs(forces[seat]/weight-1)<.05 and forces['left']==forces['right']==0
    for label in ('outbound','return'):
        ok &= all(observed[label]['normal_N'][s]>0 for s in SIDES)
    report['local_cycle_passed']=bool(ok)
    dest=BUILD/'evidence/integratir_aluminum.json'
    dest.parent.mkdir(exist_ok=True,parents=True)
    dest.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print({k:value for k,value in report.items() if k!='samples'})
    if not ok:
        raise RuntimeError(f'Inspect contact events in {dest}')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-port',action='store_true')
    args=parser.parse_args()
    path=export_integratir()
    if args.exercise_port:
        exercise_port(path)
