"""BioTek Synergy H1 exterior from User Manual Fig. 3-1 and Appendix A.

Nominal dimensions are sourced. Feature positions are photograph estimates.
Only the carrier, its access flap and controls belong to the operation model.
No optical response, software protocol or calibrated device actuation is implemented.
"""
import os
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
# 375 W x 464 D x 330 H mm, front=-Y, bench=Z0.
body=cube('housing',(0,0,.171),(.375,.464,.318),white,.021)
body.modifiers.clear()
# The front loading opening reaches the carrier, not the top service hatch.
cut=cube('temporary_port_cutter',(.043,-.19,.067),(.15,.12,.091),black,.006)
parts['static'].remove(cut)
bpy.context.view_layer.objects.active=body
mod=body.modifiers.new('Carrier port','BOOLEAN');mod.operation='DIFFERENCE';mod.object=cut
bpy.ops.object.modifier_apply(modifier=mod.name)
body.modifiers.new('Surface normals','WEIGHTED_NORMAL')
bpy.data.objects.remove(cut,do_unlink=True)
for x in [-.14,.14]:
 for y in [-.178,.178]:
  cube('rubber_foot',(x,y,.006),(.033,.045,.012),black,.005)
# Horizontal seam separates lower carrier enclosure from upper service enclosure.
cube('lower_panel_seam',(0,-.23205,.118),(.336,.0001,.0008),seam,.00005)
# Top/front hatch is for service access, not loading a plate.
cube('service_hatch_reveal',(.043,-.2318,.237),(.135,.0005,.158),seam,.008)
cube('service_hatch_face',(.043,-.2320,.237),(.132,.0005,.155),white,.007)
cube('service_top_seam_left',(-.024,-.139,.3293),(.0006,.15,.0004),seam,.0001)
cube('service_top_seam_right',(.110,-.139,.3293),(.0006,.15,.0004),seam,.0001)
# Externally documented power switch and carrier eject button under the left fascia.
cube('power_bezel',(-.139,-.225,.020),(.017,.009,.010),black,.001)
cube('power_rocker',(-.139,-.231,.020),(.013,.002,.007),black,.0007)
cube('carrier_eject',(-.112,-.231,.020),(.010,.002,.006),gray,.0008)
text('biotek_wordmark','BioTek',(-.144,-.2323,.131),.019,ink)
text('model_wordmark','SYNERGY',(-.145,-.2323,.084),.010,ink)
text('model_h1','H1',(-.089,-.2323,.084),.010,red)
# Small outlet entries on the top, locations estimated from the product photograph.
for x in [-.063,-.044]:
 cube('injector_entry',(x,-.151,.3298),(.010,.006,.0004),black,.001)
# Empty carrier nest. No optical components are modeled.
cx=.043;cy=-.155;seat=.035
cube('carrier_floor',(cx,cy,seat-.002),(.141,.099,.004),black,.002,'carrier')
for x in [cx-.069,cx+.069]:
 cube('carrier_side',(x,cy,seat+.003),(.003,.099,.010),black,.001,'carrier')
for y in [cy-.048,cy+.048]:
 cube('carrier_end',(cx,y,seat+.003),(.135,.003,.010),black,.001,'carrier')
# Flap hinge and fully-open angle are estimated and are explicitly not calibrated.
pivot=Vector((cx,-.227,.112))
flap=cube('light_blocking_flap',(cx,-.231,.069),(.146,.002,.086),white,.005,'flap')
closed_flap=flap.matrix_world.copy()
for side in [-1,1]:
 cube('flap_edge',(cx+side*.0735,-.231,.067),(.001,.001,.089),seam,.0002)
def export_group(group):
 bpy.ops.object.select_all(action='DESELECT')
 for o in parts[group]:o.select_set(True)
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
contract=dict(schema='sciencegym.instrument_interface_candidate.v1',device_type='plate_reader',
 commercial_model='BioTek Synergy H1',coordinate_frame='meters; X right; front -Y; Z up; bench z=0',
 real_dimensions_m=[.375,.464,.330],uniform_scale_factor=1,closed_bounds_m=closed,
 source='equipment_research.json',dimensional_source='User Manual Appendix A, printed page 148',
 verified_controls=['power_rocker','carrier_eject'],software_controls=['protocol configuration','plate reading'],
 removed_legacy_button_actions=['BASELINE','ACQUIRE','STOP'],
 controls={'POWER':{'point_m':[-.139,-.232,.020],'outward_normal':[0,-1,0]},
           'EJECT':{'point_m':[-.112,-.232,.020],'outward_normal':[0,-1,0]}},
 control_positions='estimated from Figure 3-1; strokes and forces unmeasured',
 carrier={'axis':[0,-1,0],'closed_seat_m':[cx,cy,seat],'illustrated_travel_m':.125,
          'travel_source':'unmeasured illustration estimate','mesh':'carrier.obj'},
 access_flap={'mesh':'flap.obj','hinge_m':list(pivot),'axis':[-1,0,0],
              'illustrated_angle_rad':1.6,'kinematics_source':'unmeasured illustration estimate'},
 static_mesh='static.obj',service_hatch='visual seam only, not a sample loading lid',
 measurement_interface='Gen5 software; no simulated spectrum or assay',
 collision_geometry='separate simplified walls and carrier needed before integration',
 source_build_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
 physical_validation_passed=False,qualified_for_deployment=False)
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
  for o in parts['carrier']:o.location.y-=.125
  flap.matrix_world=Matrix.Translation(pivot)@Matrix.Rotation(-1.6,4,'X')@Matrix.Translation(-pivot)@closed_flap
 sc.render.filepath=str(root/'evidence'/f'synergy_h1_{name}.png')
 bpy.ops.render.render(write_still=True)
print('SYNERGY_H1_REBUILT',json.dumps(closed),flush=True)
