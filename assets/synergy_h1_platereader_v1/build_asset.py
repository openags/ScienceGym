"""BioTek Synergy H1 exterior from User Manual Fig. 3-1 and Appendix A.

Nominal dimensions are sourced. Feature positions are photograph estimates.
Only the carrier, its access flap and controls belong to the operation model.
No optical response, software protocol or calibrated device actuation is implemented.
"""
import os
import xml.etree.ElementTree as ET
from pathlib import Path
import argparse,sys,json,math,hashlib
import bpy
from mathutils import Vector
args=argparse.ArgumentParser()
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
args.add_argument('--output', type=Path, default=BUILD_ROOT / Path(__file__).resolve().parent.name)
opt=args.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
root=opt.output
for folder in ('geometry','evidence','lab_meshes_extracted/plate_reader'):
 (root/folder).mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc=bpy.context.scene
sc.unit_settings.system='METRIC'
sc.unit_settings.scale_length=1
parts={'static':[],'carrier':[],'flap':[]}
def mat(name,rgb,rough=.5):
 m=bpy.data.materials.new(name);m.diffuse_color=(*rgb,1);m.use_nodes=True
 p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*rgb,1);p.inputs['Roughness'].default_value=rough
 return m
white=mat('off_white_shell',(.79,.78,.75))
black=mat('carrier_black',(.025,.029,.03))
seam=mat('panel_seams',(.24,.25,.24))
ink=mat('dark_print',(.07,.08,.075))
red=mat('h1_model_print',(.56,.09,.025))
gray=mat('eject_button',(.5,.51,.5))
def cube(name,pos,size,material,bevel=.001,group='static'):
 bpy.ops.mesh.primitive_cube_add(size=1,location=pos)
 o=bpy.context.object;o.name=name;o.dimensions=size
 bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
 if bevel:
  mod=o.modifiers.new('Manufactured edge','BEVEL');mod.width=bevel;mod.segments=5
  bpy.context.view_layer.objects.active=o;bpy.ops.object.modifier_apply(modifier=mod.name)
  o.modifiers.new('Surface normals','WEIGHTED_NORMAL')
 o.data.materials.append(material)
 parts[group].append(o);return o
def text(name,string,pos,size,material):
 curve=bpy.data.curves.new(name,'FONT');curve.body=string;curve.size=size;curve.extrude=.000015
 ob=bpy.data.objects.new(name,curve);sc.collection.objects.link(ob);ob.location=pos
 ob.rotation_euler=(math.pi/2,0,0);ob.data.materials.append(material)
 bpy.context.view_layer.objects.active=ob;ob.select_set(True)
 for other in bpy.context.selected_objects:
  if other!=ob:other.select_set(False)
 bpy.ops.object.convert(target='MESH');parts['static'].append(bpy.context.object)
# Appendix C dimensions in inches. Centre the drawing on the housing and
# retain Appendix A's nominal case dimensions. Front=-Y, bench=Z0.
inch=.0254
w,l=3.395*inch,5.060*inch
cx=(7.065+3.395/2-15.350/2)*inch
cy=-.155  # estimated retracted position, not a measured motor endpoint
open_y=-.232-(5.166-5.060/2)*inch
travel=cy-open_y
underside=(.825+2.708)*inch
seat=underside+.004
port_width=.132
port_bottom,port_top=.046,.125
foot=.825*inch
body=cube('housing',(0,0,(.330+foot)/2),(.375,.464,.330-foot),white,.021)
body.modifiers.clear()
# The front loading opening reaches the carrier, not the top service hatch.
cut=cube('temporary_port_cutter',(cx,-.153,(port_top+port_bottom)/2),
         (port_width,.194,port_top-port_bottom),black,.004)
parts['static'].remove(cut)
bpy.context.view_layer.objects.active=body
mod=body.modifiers.new('Carrier port','BOOLEAN');mod.operation='DIFFERENCE';mod.object=cut
bpy.ops.object.modifier_apply(modifier=mod.name)
body.modifiers.new('Surface normals','WEIGHTED_NORMAL')
bpy.data.objects.remove(cut,do_unlink=True)
for x in [-.14,.14]:
 for y in [-.178,.178]:
  cube('rubber_foot',(x,y,foot/2),(.033,.045,foot),black,.005)
# Horizontal seam separates lower carrier enclosure from upper service enclosure.
cube('lower_panel_seam',(0,-.23205,.138),(.336,.0001,.0008),seam,.00005)
# Top/front hatch is for service access, not loading a plate.
cube('service_hatch_reveal',(.043,-.2318,.237),(.135,.0005,.158),seam,.008)
cube('service_hatch_face',(.043,-.2320,.237),(.132,.0005,.155),white,.007)
cube('service_top_seam_left',(-.024,-.139,.3293),(.0006,.15,.0004),seam,.0001)
cube('service_top_seam_right',(.110,-.139,.3293),(.0006,.15,.0004),seam,.0001)
# Externally documented power switch and carrier eject button under the left fascia.
cube('power_bezel',(-.139,-.225,.033),(.017,.009,.010),black,.001)
cube('power_rocker',(-.139,-.231,.033),(.013,.002,.007),black,.0007)
cube('carrier_eject',(-.112,-.231,.033),(.010,.002,.006),gray,.0008)
text('biotek_wordmark','BioTek',(-.144,-.2323,.149),.019,ink)
text('model_wordmark','SYNERGY',(-.145,-.2323,.084),.010,ink)
text('model_h1','H1',(-.089,-.2323,.084),.010,red)
# Small outlet entries on the top, locations estimated from the product photograph.
for x in [-.063,-.044]:
 cube('injector_entry',(x,-.151,.3298),(.010,.006,.0004),black,.001)
# Fig. C-1: a perimeter nest with a clear centre, A1 at rear right. Rims
# and ledges share dimensions with the collision model. No embedded plate.
rails=[]
def rail(name,pos,size):
 rails.append((name,pos,size))
 cube(name,(cx+pos[0],cy+pos[1],seat+pos[2]),size,black,.00035,'carrier')
for sign,side in [(-1,'left'),(1,'right')]:
 rail(side+'_ledge',(sign*(w/2-.001),0,-.002),(.008,l+.006,.004))
 rail(side+'_rim',(sign*(w/2+.0015),0,.002),(.003,l+.006,.004))
for sign,end in [(-1,'front'),(1,'rear')]:
 rail(end+'_ledge',(0,sign*(l/2-.001),-.002),(w-.010,.008,.004))
 rail(end+'_rim',(0,sign*(l/2+.0015),.002),(w,.003,.004))
rail('carrier_tail',(0,l/2+.023,-.002),(w+.006,.040,.004))
# Figs. C-3 and 2-6: the opened flap lies BELOW the extended carrier.
pivot=Vector((cx,-.231,port_bottom+.001))
flap_angle=math.radians(64)
flap=cube('light_blocking_flap',(cx,-.231,pivot.z+.038),(.128,.002,.076),white,.001,'flap')
bpy.context.view_layer.update()
closed_flap=flap.matrix_world.copy()
for side in [-1,1]:
 cube('flap_edge',(cx+side*.0645,-.231,.085),(.001,.001,.077),seam,.0002)
def export_group(group,objects=None):
 bpy.ops.object.select_all(action='DESELECT')
 for o in (parts[group] if objects is None else objects):o.select_set(True)
 dest=root/'lab_meshes_extracted/plate_reader'/f'{group}.obj'
 bpy.ops.wm.obj_export(filepath=str(dest),export_selected_objects=True,export_materials=False,apply_modifiers=True,forward_axis='Y',up_axis='Z')
def bounds():
 bpy.context.view_layer.update()
 v=[o.matrix_world@Vector(c) for group in parts.values() for o in group for c in o.bound_box]
 return dict(min=[min(p[j] for p in v) for j in range(3)],max=[max(p[j] for p in v) for j in range(3)])
for g in parts:export_group(g)
closed=bounds()
bpy.ops.object.select_all(action='DESELECT')
for group in parts.values():
 for o in group:o.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(root/'geometry/synergy_h1.glb'),export_format='GLB',use_selection=True)


def export_operation_model():
    """Ejected endpoint only. The reader drive holds the nest during loading."""
    def vec(values):
        return ' '.join(f'{v:.10g}' for v in values)

    def box(body,name,pos,size):
        ET.SubElement(body,'geom',name=name,type='box',pos=vec(pos),size=vec([v/2 for v in size]),
                      rgba='0 0 0 0',group='3',friction='.45 .002 .0001',
                      solref='.002 1',solimp='.99 .999 .0001')

    def visual(body,name,material,pos):
        ET.SubElement(assets,'mesh',name=name,file=name+'.obj',inertia='shell')
        ET.SubElement(body,'geom',type='mesh',mesh=name,pos=vec(pos),rgba=vec(material.diffuse_color),
                      group='2',contype='0',conaffinity='0')

    def site(body,name,pos):
        ET.SubElement(body,'site',name=name,pos=vec(pos),size='.001',rgba='0 0 0 0')

    model=ET.Element('mujoco',model='Synergy_H1_ejected')
    ET.SubElement(model,'compiler',angle='radian')
    ET.SubElement(model,'option',timestep='.0002',integrator='implicitfast')
    assets=ET.SubElement(model,'asset')
    cabinet=ET.SubElement(ET.SubElement(model,'worldbody'),'body',name='reader')
    # Scene placement is relative to the closed cabinet centre. OBJ coordinates
    # in the gallery start at the bench plane.
    for material in (white,black,seam,ink,red,gray):
        group='housing_'+material.name
        export_group(group,[o for o in parts['static'] if o.active_material==material])
        visual(cabinet,group,material,(0,0,-.165))
    def wall(name,x0,x1,y0,y1,z0,z1):
        box(cabinet,name,((x0+x1)/2,(y0+y1)/2,(z0+z1)/2-.165),(x1-x0,y1-y0,z1-z0))
    wall('upper_case',-.1875,.1875,-.232,.232,port_top,.330)
    wall('lower_case',-.1875,.1875,-.230,.232,foot,port_bottom)
    wall('port_left',-.1875,cx-port_width/2,-.232,.232,port_bottom,port_top)
    wall('port_right',cx+port_width/2,.1875,-.232,.232,port_bottom,port_top)
    wall('port_back',cx-port_width/2,cx+port_width/2,-.056,.232,port_bottom,port_top)
    for x in (-.14,.14):
        for y in (-.178,.178):
            box(cabinet,f'foot_{x}_{y}',(x,y,foot/2-.165),(.033,.045,foot))
    door=ET.SubElement(cabinet,'body',name='open_flap',pos=vec((cx,pivot.y,pivot.z-.165)),
                       quat=vec((math.cos(flap_angle/2),math.sin(flap_angle/2),0,0)))
    visual(door,'flap',white,-pivot)
    box(door,'access_flap',(0,0,.038),(.128,.002,.076))
    nest=ET.SubElement(cabinet,'body',name='ejected_carrier',pos=vec((cx,open_y,seat-.165)))
    visual(nest,'carrier',black,(-cx,-cy,-seat))
    for name,pos,size in rails:
        box(nest,name,pos,size)
    site(nest,'plate_seat',(0,0,0))
    site(nest,'a1_corner',(w/2,l/2,0))
    site(nest,'entry',(0,0,.030))
    filename='plate_reader.xml'
    ET.indent(model)
    ET.ElementTree(model).write(root/'lab_meshes_extracted/plate_reader'/filename,encoding='utf-8')
    return dict(mjcf=filename,support_site='plate_seat',mouth_site='entry',a1_corner_site='a1_corner',
                state='Ejected, empty, stationary carrier. Open access flap below carrier.',
                drive='Reader-controlled extend/retract via EJECT. No commanded or manual motion in this endpoint model.',
                opening_xy_m=[w,l],plate_long_axis=[0,1,0])


contract=dict(schema='sciencegym.instrument_interface_candidate.v1',device_type='plate_reader',
 commercial_model='BioTek Synergy H1',coordinate_frame='metres; X right; front -Y; Z up; origin at closed case centre',
 gallery_mesh_frame='Bench z=0 for raw gallery OBJ/GLB and closed_bounds_m. Subtract 0.165 m for scene Z.',
 real_dimensions_m=[.375,.464,.330],uniform_scale_factor=1,closed_bounds_m=closed,
 source='equipment_research.json',dimensional_source='User Manual Appendix A, printed page 148',
 verified_controls=['power_rocker','carrier_eject'],software_controls=['protocol configuration','plate reading'],
 removed_legacy_button_actions=['BASELINE','ACQUIRE','STOP'],
 static_submeshes=[dict(obj='plate_reader/static.obj',rgba=list(white.diffuse_color))],
 sample_port_local_m=[cx,open_y,seat-.165],
 buttons_local_m={'POWER':[-.139,-.232,.033-.165],'EJECT':[-.112,-.232,.033-.165]},
 control_faces={'POWER':dict(width_m=.013,height_m=.007,depth_m=.002),
                'EJECT':dict(width_m=.010,height_m=.006,depth_m=.002)},
 control_outward_normal=[0,-1,0],
 control_positions='estimated from Figure 3-1; strokes and forces unmeasured',
 carrier={'axis':[0,-1,0],'closed_seat_m':[cx,cy,seat-.165],'illustrated_travel_m':travel,
          'travel_source':'Extended endpoint from Fig. C-1, estimated retracted position','mesh':'carrier.obj'},
 access_flap={'mesh':'flap.obj','hinge_m':[cx,pivot.y,pivot.z-.165],'axis':[1,0,0],
              'illustrated_angle_rad':flap_angle,'kinematics_source':'estimate from Fig. C-3'},
 static_mesh='static.obj',service_hatch='visual seam only, not a sample loading lid',
 measurement_interface='Gen5 software; no simulated spectrum or assay',
 collision_geometry='Simplified shell, open access flap and perimeter plate nest with no central floor.',
 operation_model=export_operation_model(),
 source_build_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
 physical_validation_passed=False,qualified_for_deployment=False)
contract['controls']={k:dict(point_m=v,outward_normal=contract['control_outward_normal'])
                      for k,v in contract['buttons_local_m'].items()}
(root/'lab_meshes_extracted/plate_reader/articulation.json').write_text(json.dumps(contract,indent=2)+'\n')
# Reproducible visual inspection, no simulated operation.
sc.world=bpy.data.worlds.new('Studio');sc.world.use_nodes=True
sc.world.node_tree.nodes['Background'].inputs[0].default_value=(.8,.85,.9,1)
sc.world.node_tree.nodes['Background'].inputs[1].default_value=.45
for xyz,power,size in [((-.7,-.9,1.1),60,.8),((.8,-.3,.8),25,.8),((0,.8,.9),40,.7)]:
 light=bpy.data.lights.new('Softbox','AREA');light.energy=power;light.size=size
 o=bpy.data.objects.new('Softbox',light);sc.collection.objects.link(o);o.location=xyz
 o.rotation_euler=(Vector((0,0,.15))-o.location).to_track_quat('-Z','Y').to_euler()
cam=bpy.data.cameras.new('Camera');ob=bpy.data.objects.new('Camera',cam);sc.collection.objects.link(ob)
sc.camera=ob;cam.type='ORTHO';cam.ortho_scale=.65
def aim(xyz):
 ob.location=xyz;ob.rotation_euler=(Vector((0,-.015,.15))-ob.location).to_track_quat('-Z','Y').to_euler()
aim((-.65,-.95,.60));cam.ortho_scale=.76
sc.render.engine='CYCLES';sc.cycles.samples=32;sc.cycles.use_denoising=True;sc.cycles.max_bounces=6
sc.render.resolution_x=1000;sc.render.resolution_y=800;sc.render.resolution_percentage=100
sc.render.film_transparent=True
bpy.ops.wm.save_as_mainfile(filepath=str(root/'geometry/synergy_h1.blend'),compress=True)
for name in ['closed','front','open']:
 if name=='front':aim((0,-1,.20))
 if name=='open':
  from mathutils import Matrix
  aim((-.65,-.95,.60));cam.ortho_scale=.8
  for o in parts['carrier']:o.location.y-=travel
  flap.matrix_world=Matrix.Translation(pivot)@Matrix.Rotation(flap_angle,4,'X')@Matrix.Translation(-pivot)@closed_flap
 sc.render.filepath=str(root/'evidence'/f'synergy_h1_{name}.png')
 bpy.ops.render.render(write_still=True)
print('SYNERGY_H1_REBUILT',json.dumps(closed),flush=True)
