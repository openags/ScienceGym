"""Render isolated inspection groups from the saved native scene."""
import bpy
import bmesh
import sys
from mathutils import Vector
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from interaction_geometry import BUILD
from hobo_u30 import LOGGER, open_for_render
from khr_heaters import HEATERS
from pe_storage import RACK, tube_id
from coating_station import CANS,STATION,BLANK_Y,SEAT,SUPPORT_TOP,can_id
from calibration_bath import BATH,TABLES
from carrier import TRAY,DOCK,DECK,HALF_PITCH,rail_parts
import witness_holders as witnesses
import stock_holders as stock
import integratir_aluminum as pike
VIEWS=[
 ('paired_apparatus',['COOLER_WHITE','COOLER_BLACK'],(.74,-1.15,.85),(0,0,.13),.97),
 ('baseline_lids',['COOLER_WHITE','COOLER_BLACK'],(.15,-1.2,1.12),(0,-.095,.12),.89),
 ('exploded_stack',['COOLER_EXPLODED'],(1.78,-.78,.65),(1.15,0,.19),.60),
 ('fixed_band',['COOLER_FIXED_BAND'],(2.2,-.7,.6),(1.65,0,.16),.53),
 ('commercial_devices',['KEITHLEY_2000','MCC_USB_TC',BATH,TABLES],(1.12,-1.3,1.70),(.51,.90,.365),1.62),
 ('calibration',[BATH],(.72,.56,.70),(.53,.94,.396),.389),
 ('carrier',[TRAY,DOCK],(-.39,.24,.545),(-.69,.85,.025),.635),
 ('witnesses',[witnesses.RACK]+[witnesses.holder(k) for k in witnesses.ALL],
  (-.555,.155,.475),(-.69,.466,.014),.338),
 ('film_holder',[witnesses.RACK,witnesses.holder('W_nanoporous_PE')],
  (-.584,.33,.091),(-.629,.47,.017),.067),
 ('stock',[stock.DOCK]+[stock.box_id(k) for k in stock.ALL],
  (-.665,-.702,.450),(-.80,-.245,.012),.462),
 ('stock_layers',[stock.DOCK,stock.box_id('W_nanoporous_PE')],
  (-.681,-.45,.073),(-.721,-.28,.023),.093),
 ('integratir',[pike.ROOT,pike.HOLDER],(.532,1.66,.55),(.5175,1.865,.121),.235),
 ('integratir_open',[pike.ROOT,pike.HOLDER],(.532,1.66,.55),(.5175,1.865,.121),.235),
 ('rail_section',[TRAY],(-.55,.42,.081),(-.525,.692,.04),.061),
 ('keithley_2425',['KEITHLEY_2425'],(.12,.22,.25),(-.24,.82,.055),.48),
 ('keithley_2000',['KEITHLEY_2000',TABLES],(1.04,.10,.88),(.92,.672,.535),.295),
 ('polarizer',['HARRICK_PWG_U1R'],(1.15,1.41,.113),(1.20,1.696,.042),.126),
 ('ambient_mount',['AMBIENT_RTD','AMBIENT_SHIELD','AMBIENT_FIXTURE'],(2.45,.50,1.30),(1.962,1.54,1.465),.46),
 ('ambient_probe',['AMBIENT_RTD','AMBIENT_FIXTURE'],(2.15,1.08,1.44),(1.925,1.54,1.43),.31),
 ('hobo_u30',[LOGGER],(2.79,.85,.58),(2.48,1.54,.394),.32),
 ('hobo_ports',[LOGGER],(2.535,.98,.062),(2.432,1.49,.39),.39),
 ('heater_edges',list(HEATERS),(1.65,.50,.34),(1.777,.68,.008),.234),
 ('pe_storage',[RACK],(.71,-.10,.51),(.53,.38,.032),.405),
 ('coating',[can_id(c) for c in CANS]+[STATION],(.035,-.32,.417),(-.14,.37,.084),.411),
 ('usb_tc',['MCC_USB_TC',TABLES],(.26,.40,.77),(.08,.74,.525),.19),
 ('terminal_detail',['MCC_USB_TC',TABLES],(.093,.587,.607),(.049,.701,.530),.039),
 ('thermal_map',['COOLER_THERMAL_MAP'],(2.15,-.30,.104),(2.15,0,.104),.18),
 ('optical_instruments',['AGILENT_CARY_5000','THERMO_NICOLET_6700'],(1.6,.65,1.20),(0,2.05,.18),2.10),
 ('solar_tracker',['EKO_STR_32G'],(1.70,.45,.47),(1.25,1,.14),.49),
]

def thermal_section(scene):
    """Use cut copies for the inspection render. Preserve marker positions."""
    sections=[]
    for obj in list(scene.objects):
        if obj.hide_render or not obj.parent or obj.get('role')=='inferred_probe_marker':
            continue
        obj.hide_render=True
        if obj.type!='MESH' or obj.get('role')=='routed_lead' or abs(obj.location.y)>.001:
            continue
        mesh=obj.data.copy()
        cut=obj.copy()
        cut.modifiers.clear()
        cut.data=mesh
        scene.collection.objects.link(cut)
        cut.hide_render=False
        sections.append(cut)
        bm=bmesh.new()
        bm.from_mesh(mesh)
        # The review plane is just behind the markers, looking along +Y.
        plane=obj.matrix_local.inverted() @ Vector((0,.001,0))
        normal=obj.matrix_local.to_3x3().transposed() @ Vector((0,1,0))
        result=bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),
                                      plane_co=plane,plane_no=normal,clear_inner=True)
        edges=[e for e in result['geom_cut'] if isinstance(e,bmesh.types.BMEdge) and e.is_boundary]
        if edges:
            bmesh.ops.holes_fill(bm,edges=edges)
            bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
        bm.to_mesh(mesh)
        bm.free()
    lamp=bpy.data.lights.new('section_fill','AREA')
    lamp.energy=1.5
    lamp.size=.22
    fill=bpy.data.objects.new('section_fill',lamp)
    scene.collection.objects.link(fill)
    fill.location=(2.15,-.18,.104)
    fill.rotation_euler=Vector((0,1,0)).to_track_quat('-Z','Y').to_euler()
    return sections+[fill]


def render(selected=()):
    scene=bpy.context.scene;camera=scene.camera
    unknown=set(selected)-{v[0] for v in VIEWS}
    if unknown:
        raise ValueError('Unknown views: '+', '.join(sorted(unknown)))
    for name,roots,pos,target,scale in VIEWS:
        if selected and name not in selected:continue
        for o in scene.objects:
            if o.parent:o.hide_render=o.parent.name not in roots
        camera.location=pos;camera.rotation_euler=(Vector(target)-camera.location).to_track_quat('-Z','Y').to_euler();camera.data.ortho_scale=scale
        temporary=thermal_section(scene) if name=='thermal_map' else []
        if name in ('integratir','integratir_open'):
            # Display one holder and one disk. Restore the source arrangement after each view.
            seat=scene.objects[pike.HOLDER]
            coupon=scene.objects[pike.COUPON]
            closed=[(o,o.matrix_basis.copy()) for o in (seat,coupon)]
            seat.location=scene.objects[pike.ROOT].location+Vector(pike.STAGE)
            if name=='integratir':
                coupon.location=Vector(pike.TARGET)-Vector(pike.STAGE)+Vector((0,0,pike.THICK/2))
        if name=='calibration':
            # Expose the rails and blind-hole pattern without the outer cabinet.
            for o in scene.objects:
                if o.parent and o.parent.name==BATH:
                    part=o.name.split('__',1)[-1]
                    o.hide_render=not part.startswith(('basket_','immersion_','calibration_copper_block','bath_floor'))
        if name=='carrier':
            for obj in list(scene.objects):
                if obj.name.startswith('COOLER_WHITE__rail_'):
                    piece=obj.copy()
                    scene.collection.objects.link(piece)
                    piece.parent=scene.objects[TRAY]
                    piece.location.z+=DECK-.002
                    piece.hide_render=False
                    temporary.append(piece)
        if name=='rail_section':
            # Cut copies at the near right keeper, retaining the uncut assembly in the master.
            bpy.context.view_layer.update()
            for obj in list(scene.objects):
                if not obj.parent or obj.parent.name!=TRAY:
                    continue
                obj.hide_render=True
                if not obj.name.endswith(('wing_right_front','keeper_right_front','corner_right_front')):
                    continue
                section=obj.copy()
                section.data=obj.data.copy()
                section.modifiers.clear()
                bm=bmesh.new()
                bm.from_mesh(section.data)
                result=bmesh.ops.bisect_plane(bm,geom=list(bm.verts)+list(bm.edges)+list(bm.faces),
                        plane_co=(0,-.158-obj.location.y,0),plane_no=(0,1,0),clear_inner=True)
                edges=[e for e in result['geom_cut'] if isinstance(e,bmesh.types.BMEdge) and e.is_valid]
                bmesh.ops.holes_fill(bm,edges=edges)
                bm.normal_update()
                bm.to_mesh(section.data)
                bm.free()
                scene.collection.objects.link(section)
                section.hide_render=False
                temporary.append(section)
            # The authored extrusion's core and flanges overlap. Draw the
            # identical, non-overlapping contact section to avoid false holes.
            metal=scene.objects['COOLER_WHITE__rail_0.1625_flange_1_1'].data.materials[0]
            for _,(w,length,h),(x,_,z) in rail_parts():
                bpy.ops.mesh.primitive_cube_add(size=1)
                part=bpy.context.object
                part.parent=scene.objects[TRAY]
                part.dimensions=(w,length/2+.158,h)
                part.location=(HALF_PITCH+x,(length/2-.158)/2,DECK+.010+z)
                part.data.materials.append(metal)
                temporary.append(part)
        if name in ('coating','commercial_devices','carrier','witnesses','film_holder','stock','stock_layers'):
            floor=scene.objects['presentation_floor']
            closed=[(floor,floor.matrix_basis.copy())]
            floor.location.z=-floor.dimensions.z/2
        if name=='stock_layers':
            # Exploded inspection only. The two loaded frames keep their
            # own top and bottom strips together. No opening motion implied.
            for obj in scene.objects:
                if not obj.parent or obj.parent.name!=stock.box_id('W_nanoporous_PE'):
                    continue
                piece=obj.name.split('__')[-1]
                if piece in ('wall_front','tag','label','lot'):
                    obj.hide_render=True
                elif piece.startswith(('retainer_','separator_')) or '_upper' in piece:
                    closed.append((obj,obj.matrix_basis.copy()))
                    obj.location.z+=.018 if piece.startswith('retainer_') else .006 if piece.startswith('separator_') else .012
        if name=='coating':
            # Inspection arrangement. The master scene keeps both original disks in place.
            for suffix in ('cap','cap_top'):
                obj=scene.objects[can_id('black')+'__'+suffix]
                closed.append((obj,obj.matrix_basis.copy()))
                obj.location+=Vector((-CANS['black'],-.019,-SEAT))
            for color,x in CANS.items():
                disk=scene.objects['COOLER_'+color.upper()+'__emitter_copper'].copy()
                scene.collection.objects.link(disk)
                disk.parent=scene.objects[STATION]
                disk.location=(x,BLANK_Y,SUPPORT_TOP+disk.dimensions.z/2)
                disk.hide_render=False
                temporary.append(disk)
        if name=='pe_storage':
            # One occupied and one empty slot to expose the seating geometry.
            pin=scene.objects[RACK+'__locator_white']
            base=scene.objects[RACK+'__base']
            for part in (tube_id('white'),tube_id('white')+'_mylar'):
                tube=scene.objects[part].copy()
                scene.collection.objects.link(tube)
                tube.parent=pin.parent
                tube.location=(pin.location.x,pin.location.y,
                               base.location.z+(base.dimensions.z+tube.dimensions.z)/2)
                tube.hide_render=False
                temporary.append(tube)
        if name in ('hobo_u30','hobo_ports'):
            light=bpy.data.lights.new('U30_fill','AREA')
            light.energy=8
            light.size=.26
            fill=bpy.data.objects.new('U30_fill',light)
            scene.collection.objects.link(fill)
            fill.location=(2.75,1.12,.20)
            fill.rotation_euler=(Vector(target)-fill.location).to_track_quat('-Z','Y').to_euler()
            temporary.append(fill)
        if name=='hobo_ports':
            closed=[(o,o.matrix_basis.copy()) for o in scene.objects if o.parent and o.parent.name==LOGGER]
            open_for_render(scene)
        scene.render.filepath=str(BUILD/'evidence'/(name+'.png'))
        bpy.ops.render.render(write_still=True)
        if name in ('hobo_ports','coating','commercial_devices','carrier','witnesses','film_holder','stock','stock_layers','integratir_open','integratir'):
            for obj,transform in closed:
                obj.matrix_basis=transform
        for obj in temporary:
            bpy.data.objects.remove(obj,do_unlink=True)
    for o in scene.objects:
        if o.parent:o.hide_render=False

if __name__=='__main__':
    bpy.ops.wm.open_mainfile(filepath=str(BUILD/'geometry/cooling_pilot.blend'))
    render(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else ())
