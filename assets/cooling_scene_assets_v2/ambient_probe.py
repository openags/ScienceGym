"""Air RTD option for Bhatia SI Note 4 and Supplementary Fig. 3.

Omega P-L-A-1/4-6-1/4-T-6. P-Ultra_RTD.pdf, C-85 shows the perforated
tip and the six-inch length measured from the end of the mounting thread.
https://assets.omega.com/pdf/test-and-measurement-equipment/temperature/sensors/rtds/P-Ultra_RTD.pdf

The lower entry, mast layout and shield are inferred from the photograph.
The side-sliding fork is a separate reconstruction fixture. It supports the
shoulder mechanically without using the 1/4 NPT thread. Hex, fitting
envelope, holes, mass and resistance are estimates. Cable drag is omitted.
"""
import math
import xml.etree.ElementTree as ET
from interaction_geometry import BUILD

RTD = 'AMBIENT_RTD'
SHIELD = 'AMBIENT_SHIELD'
FIXTURE = 'AMBIENT_FIXTURE'
R = .00635/2
LENGTH = .1524
SHANK = .021
SENSING = SHANK+LENGTH-.010
Z = 1.524-SENSING
HEX = .019/math.sqrt(3)
SHELVES = (.077, .102, .127, .152, .177, .202)
FORK = [('left', (.035, .006, .003), (.0015, -.009, -.0015)),
        ('right', (.035, .006, .003), (.0015, .009, -.0015)),
        ('bridge', (.012, .024, .003), (.025, 0, -.0015))]
# Estimated 0.15 mm running clearance. The prismatic joint carries the fork.
GUIDES = [((.062, .0037, .004), (.015, side*.014, -.0015)) for side in (-1, 1)]
# Begin the undercut beyond the full swept hex envelope, at x=12 mm.
LEDGES = [((.034,.005,.0017), (.029,side*.011,-.004)) for side in (-1,1)]


def sections(boxes):
    for (w, h, t), (x, y, z) in boxes:
        yield [(1000*(x+u*w/2), 1000*(y+v*h/2)) for u,v in
               ((-1,-1),(1,-1),(1,1),(-1,1))], 1000*(z-t/2), 1000*(z+t/2)


def hexagon():
    return [(HEX*math.cos(i*math.pi/3), HEX*math.sin(i*math.pi/3)) for i in range(6)]


def build_ambient(api, location):
    """Place the assembly in its installed, mechanically supported state."""
    bpy = api['bpy']
    box, cyl, ring, profile = (api[k] for k in ('box','cylinder','ring','profile_part'))
    silver, white, black = (api[k] for k in ('BRUSH','WHITE','DARK'))
    base = (location[0], location[1], Z)
    api['root'](RTD, base)
    sheath = cyl('sheath', R, LENGTH-.020, (0,0,SHANK+(LENGTH-.020)/2), silver, 'probe_sheath')
    sheath['geometry_basis'] = 'Omega nominal 1/4 inch OD and six inches total including vented end.'
    tip = ring('vented_tip', R-.00055, R, .020, (0,0,SENSING), silver, 'sensing_region')
    tip['geometry_basis'] = 'Air openings per Omega C-85. Count, spacing and wall estimated.'
    for i in range(4):
        axis = (math.pi/2,0,0) if i%2 else (0,math.pi/2,0)
        # Solid-colour metal has no texture. Do not interpolate a cutter's
        # generated UVs onto the unwrapped-free tube during Boolean cuts.
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=.0011, depth=.012, calc_uvs=False,
            location=(base[0], base[1], Z+SENSING+(i-1.5)*.0044), rotation=axis)
        tool = bpy.context.object
        cut = tip.modifiers.new('air_opening','BOOLEAN')
        cut.operation, cut.object = 'DIFFERENCE', tool
        bpy.context.view_layer.objects.active = tip
        bpy.ops.object.modifier_apply(modifier=cut.name)
        bpy.data.objects.remove(tool, do_unlink=True)
    for layer in list(tip.data.uv_layers):
        tip.data.uv_layers.remove(layer)
    cyl('tip_end', R, .00045, (0,0,SHANK+LENGTH-.000225), silver)
    cyl('thread_envelope', .00685, .013, (0,0,.0145), silver, 'unengaged_thread_envelope')
    profile('hex_shoulder', (0,0,0), silver, 'bearing_surface',
            [([(1000*x,1000*y) for x,y in hexagon()],0,8)])
    cyl('tail_grip', .004, .034, (0,0,-.017), silver, 'probe_grip')
    api['root'](SHIELD, base)
    cyl('mast', .013, Z+.25, (.165,0,(.25-Z)/2), silver, 'retained_mast')
    box('shield_clamp', (.088,.038,.012), (.132,0,.242), silver, 'fixed_bracket')
    ring('lower_plate', .012, .093, .005, (0,0,.014), silver, 'probe_entry')
    for i, (x,y) in enumerate([(-.052,-.045),(.052,-.045),(0,.069)]):
        cyl(f'rod_{i}', .003, .222, (x,y,.1275), silver)
    for i, z in enumerate(SHELVES):
        # A hollow, downward-flared louver with an open core.
        bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=.104, radius2=.057, depth=.032,
                                       end_fill_type='NOTHING', location=(0,0,z+.016))
        obj = api['finish'](bpy.context.object, f'louver_{i}', white, 'radiation_shield')
        obj.modifiers.new('sheet','SOLIDIFY').thickness = .0016
    # The flat crown reaches the mast bracket, which begins at x=88 mm.
    bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=.104, radius2=.092, depth=.014,
                                   location=(0,0,.236))
    api['finish'](bpy.context.object, 'roof', white, 'shield_top')
    api['root'](FIXTURE, base)
    fork = profile('support_fork', (0,0,0), black, 'removable_probe_support',
                   sections([(s,p) for _,s,p in FORK]))
    fork['geometry_basis'] = 'Reconstruction fixture under shoulder, independent of Omega probe.'
    profile('guide', (0,0,0), silver, 'retained_guide', sections(GUIDES+LEDGES))
    for side in (-1,1):
        box(f'guide_post_{side}', (.006,.004,.011), (.032,.014*side,.006), silver)
    export_probe()


def check_ambient(objects, graph, hit):
    probe = objects[RTD]
    def bounds(name):
        obj = objects[name].evaluated_get(graph)
        zs = [(obj.matrix_world @ v.co).z for v in obj.data.vertices]
        return min(zs), max(zs)

    low, high = bounds(RTD+'__vented_tip')
    shoulder = bounds(RTD+'__hex_shoulder')[0]
    gap = shoulder-bounds(FIXTURE+'__support_fork')[1]
    diameter = objects[RTD+'__sheath'].dimensions.x
    length = high-bounds(RTD+'__sheath')[0]
    vent_count = 0
    for i in range(4):
        axis = (0,1,0) if i%2 else (1,0,0)
        origin = (-.008*axis[0],-.008*axis[1],SENSING+(i-1.5)*.0044)
        if hit(origin,axis,probe)[0] is None and hit((origin[0],origin[1],origin[2]+.0017),
                                                    axis,probe)[0] == RTD+'__vented_tip':
            vent_count += 1
    open_core = all(hit((.022*side,0,SENSING),(side,0,0),probe)[0] is None for side in (-1,1))
    return dict(root=RTD,shield=SHIELD,fixture=FIXTURE,sensing_height_m=(low+high)/2,
                diameter_m=diameter,probe_length_m=length,shoulder_gap_m=gap,
                vent_count=vent_count,open_core=open_core,
                supported=abs(gap)<1e-6 and abs(length-LENGTH)<1e-6 and
                          abs(diameter-2*R)<1e-6 and open_core and vent_count==4)


def export_probe():
    def vec(v):
        return ' '.join(f'{s:.12g}' for s in v)

    root = ET.Element('mujoco', model='ambient_probe')
    ET.SubElement(root,'compiler', angle='radian')
    ET.SubElement(root,'option', timestep='.0001', integrator='implicitfast', cone='elliptic')
    ET.SubElement(ET.SubElement(root,'default'),'geom',solref='.001 1',solimp='.999 .9999 .00001')
    assets = ET.SubElement(root,'asset')
    world = ET.SubElement(root,'worldbody')
    mount = ET.SubElement(world,'body',name=SHIELD,pos=vec((0,0,Z)))

    def box(body,name,size,pos):
        ET.SubElement(body,'geom',name=name,type='box',size=vec([s/2 for s in size]),pos=vec(pos))

    # Convex strips preserve the bottom entry and open space inside each louver.
    for name, r0, r1, r2, r3, h, levels in [
            ('lower_plate',.012,.093,.012,.093,.005,[.0115]),
            ('louver',.102,.104,.055,.057,.032,SHELVES)]:
        vertices = [(r*math.cos(a), r*math.sin(a), z)
                    for a in (-math.pi/16,math.pi/16)
                    for z,r in ((0,r0/math.cos(math.pi/16)),(0,r1/math.cos(math.pi/16)),
                                (h,r2/math.cos(math.pi/16)),(h,r3/math.cos(math.pi/16)))]
        ET.SubElement(assets,'mesh',name=name,vertex=vec(v for p in vertices for v in p))
        for j,z in enumerate(levels):
            for i in range(16):
                ET.SubElement(mount,'geom',name=f'{SHIELD}__{name}_{j}_{i}',type='mesh',
                              mesh=name,pos=vec((0,0,z)),euler=vec((0,0,i*math.pi/8)))
    ET.SubElement(mount,'geom',name=SHIELD+'__roof',type='cylinder',size='.104 .007',pos='0 0 .236')
    ET.SubElement(mount,'geom',name=SHIELD+'__mast',type='cylinder',
                  size=vec((.013,(Z+.25)/2)),pos=vec((.165,0,(.25-Z)/2)))
    box(mount,SHIELD+'__shield_clamp',(.088,.038,.012),(.132,0,.242))
    for i,(x,y) in enumerate([(-.052,-.045),(.052,-.045),(0,.069)]):
        ET.SubElement(mount,'geom',name=f'{SHIELD}__rod_{i}',type='cylinder',
                      size='.003 .111',pos=vec((x,y,.1275)))
    for i,(size,pos) in enumerate(GUIDES):
        box(mount,f'{FIXTURE}__guide_{i}',size,pos)
        box(mount,f'{FIXTURE}__guide_post_{i}',(.006,.004,.011),(.032,pos[1],.006))
    for i,(size,pos) in enumerate(LEDGES):
        box(mount,f'{FIXTURE}__ledge_{i}',size,pos)
    fork = ET.SubElement(world,'body',name=FIXTURE+'__support_fork',pos=vec((0,0,Z)))
    ET.SubElement(fork,'joint',name='withdraw',type='slide',axis='1 0 0',
                  range='0 .033',damping='2',frictionloss='.15')
    for name,size,pos in FORK:
        box(fork,'fork_'+name,size,pos)
    probe = ET.SubElement(world,'body',name=RTD,pos=vec((0,0,Z)))
    ET.SubElement(probe,'freejoint',name='probe_pose')
    ET.SubElement(assets,'mesh',name='shoulder',vertex=vec(
        v for x,y in hexagon() for z in (0,.008) for v in (x,y,z)))
    ET.SubElement(probe,'geom',type='mesh',name=RTD+'__hex_shoulder',mesh='shoulder',mass='.016')
    for name,r,z0,z1,m in [('tail_grip',.004,-.034,0,.008),('thread_envelope',.00685,.008,.021,.009),
                           ('sheath',R,SHANK,SHANK+LENGTH-.020,.010),
                           ('vented_tip',R,SHANK+LENGTH-.020,SHANK+LENGTH,.0015)]:
        ET.SubElement(probe,'geom',type='cylinder',name=RTD+'__'+name,mass=str(m),
                      size=vec((r,(z1-z0)/2)),pos=vec((0,0,(z1+z0)/2)))
    ET.SubElement(probe,'site',name='sensing_region',pos=vec((0,0,SENSING)),size='.0004')
    dest = BUILD/'geometry/ambient_probe.xml'
    dest.parent.mkdir(parents=True,exist_ok=True)
    ET.indent(root)
    ET.ElementTree(root).write(dest, encoding='utf-8', xml_declaration=True)
    return dest


def exercise_probe(src):
    """Grip the tail, unload and slide the fork, withdraw and reinstall from below."""
    import hashlib
    import json
    import mujoco as mj
    import numpy as np

    root = ET.parse(src).getroot()
    world = root.find('worldbody')
    arm = ET.SubElement(world,'body',name='carriage',pos=f'0 0 {Z-.019}')
    ET.SubElement(arm,'inertial',mass='.04',pos='0 0 0',diaginertia='1e-5 1e-5 1e-5')
    ET.SubElement(arm,'joint',name='lift',type='slide',axis='0 0 1',damping='8')
    driver = ET.SubElement(world,'body',name='driver',pos=f'0 0 {Z-.0015}')
    ET.SubElement(driver,'joint',name='shift',type='slide',axis='1 0 0',damping='5')
    for name, sign in [('left',-1),('right',1)]:
        jaw = ET.SubElement(arm,'body',name=name,pos=f'{sign*.0073} 0 0')
        ET.SubElement(jaw,'joint',name=name,type='slide',axis=f'{-sign} 0 0',damping='12')
        ET.SubElement(jaw,'geom',name='pad_'+name,type='box',size='.003 .004 .010',
                      mass='.015',friction='1 .001 .0001',condim='4')
        ET.SubElement(driver,'geom',name='pusher_'+name,type='box',pos=f'{.025+sign*.0082} 0 0',
                      size='.002 .004 .001',mass='.01')
    m = mj.MjModel.from_xml_string(ET.tostring(root,encoding='unicode'))
    d = mj.MjData(m)
    joints = [m.joint(k) for k in ('lift','left','right','shift')]
    pos, dv = [j.qposadr[0] for j in joints], [j.dofadr[0] for j in joints]
    names = [m.geom(i).name for i in range(m.ngeom)]
    limits = np.array([5.,3.,3.,2.])
    peak, unexpected, samples = {}, set(), []
    force = np.zeros(6)
    depth, residual, hold, drift = 0., 0, math.inf, 0.
    shoulder = RTD+'__hex_shoulder'
    tail = RTD+'__tail_grip'
    bottom = math.inf

    def ramp(t,a,b):
        s = min(1,max(0,(t-a)/(b-a)))
        return s*s*(3-2*s)

    for i in range(42000):
        t = i*m.opt.timestep
        grasp = .0008*(ramp(t,.05,.23)-ramp(t,3.6,3.78))
        lift = .002*(ramp(t,.28,.46)-ramp(t,3.35,3.53))-.205*(ramp(t,.92,1.84)-ramp(t,2.,2.92))
        # Leave the fork supported by its guide, with both driver pads clear.
        shift = .030*(ramp(t,.51,.87)-ramp(t,2.96,3.32))+.00022*ramp(t,3.4,3.55)
        u = np.array([11000,3600,3600,4000])*(np.array([lift,grasp,grasp,shift])-d.qpos[pos])
        u[0] += .07*9.81-36*d.qvel[dv[0]]
        u[3] -= 10*d.qvel[dv[3]]
        d.qfrc_applied[dv] = np.clip(u,-limits,limits)
        mj.mj_step(m,d)
        loads = {}
        for k,c in enumerate(d.contact):
            pair = {names[c.geom1],names[c.geom2]}
            if shoulder in pair and pair & {'fork_left','fork_right'}:
                key = 'support'
            elif tail in pair and pair & {'pad_left','pad_right'}:
                key = 'grip'
            elif 'fork_bridge' in pair and pair & {'pusher_left','pusher_right'}:
                key = 'push'
            else:
                key = '/'.join(sorted(pair))
                unexpected.add(key)
            mj.mj_contactForce(m,d,k,force)
            loads[key] = loads.get(key,0.)+float(force[0])
            depth = max(depth,-float(c.dist))
        for key,value in loads.items():
            peak[key] = max(peak.get(key,0.),value)
        center = d.site('sensing_region').xpos
        bottom = min(bottom,float(center[2]))
        if i in (400,2500,8900,19500,29400,33300,38200,38500,41999):
            samples.append(dict(t_s=t,xyz_m=center.tolist(),fork_m=float(d.body(FIXTURE+'__support_fork').xpos[0]),
                                normal_N=loads))
        if i == 8900 and samples[-1]['fork_m']-.016 <= HEX:
            raise RuntimeError(f'Fork still obstructs the shoulder: {samples[-1]}')
        if i == 19500 and center[2]+.010 >= Z-.005:
            raise RuntimeError(f'Probe has not cleared the guides: {samples[-1]}')
        if i == 38500:
            released = center.copy()
        if i >= 38500:
            residual += int('grip' in loads or 'push' in loads)
            hold = min(hold,loads.get('support',0.))
            drift = max(drift,float(np.linalg.norm(center-released)))

    result = dict(mujoco=mj.__version__,source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                  dt_s=m.opt.timestep,steps=i+1,limits_N=limits.tolist(),samples=samples,
                  peak_depth_m=depth,peak_normal_N=peak,min_sensing_height_m=bottom,hold_s=.35,
                  hold_fixture_contact_steps=residual,min_hold_N=hold,hold_drift_m=drift,
                  unexpected=sorted(unexpected),warnings=[int(w.number) for w in d.warning])
    dest = BUILD/'evidence/ambient_probe.json'
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(result)
    if (any(result['warnings']) or unexpected or residual or hold<=0 or bottom+.010 >= Z-.005
            or abs(center[2]-1.524)>.001 or not samples[0]['normal_N'].get('support')):
        raise RuntimeError(f'Check seating, withdrawal and external contact in {dest}')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exercise-probe',action='store_true')
    args = parser.parse_args()
    src = export_probe()
    if args.exercise_probe:
        exercise_probe(src)
