"""Meter-scale Cary 5000 reconstruction. See equipment_research.json for assumptions."""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

# ---------------------------------------------------------------------------
# Directories & Verified Commercial Specifications (1:1 metric, front = -Y)
# ---------------------------------------------------------------------------
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "uv_vis_spectrometer"

for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (1.020, .710, .380)
NORM_SCALE = 1.0
Z_BOTTOM = -.190
BAY_X_CTR, CHAMBER_Y_CTR = .180, -.1085
SAMPLE_Y = -.2305
REFERENCE_Y = SAMPLE_Y + .1905
SLIDE_ORIGIN = Vector((.180,-.158,.146))
SLIDE_AXIS = (0.,1.,0.)
TRAVEL_M = .344
HANDLE_CLOSED_1TO1 = Vector((.180,-.273,.165))
SAMPLE_PORT_1TO1 = Vector((.180,SAMPLE_Y,.016))
BUTTONS_1TO1 = {"POWER":Vector((-.376,-.344,-.120))}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 12
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.015
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 8
scene.cycles.diffuse_bounces = 4
scene.cycles.glossy_bounces = 4
scene.cycles.transmission_bounces = 6

scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

# Clean bright laboratory studio product photography tone mapping
scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -1.27

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.58, 0.62, 0.67, 1.0)
bg.inputs[1].default_value = 0.52


# ---------------------------------------------------------------------------
# Materials Registry (Blender PBR + MuJoCo sRGB Export Metadata)
# ---------------------------------------------------------------------------
MAT_META: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(
    name: str,
    srgb: tuple[float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.35,
    coat: float = 0.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    bump_strength: float = 0.0,
    bump_scale: float = 160.0,
    alpha: float = 1.0,
    transmission: float = 0.0,
    ior: float = 1.46,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if alpha < 1.0 and "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    if transmission > 0.0 and "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = transmission
    if "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = ior
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.10
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_strength > 0.0:
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = bump_scale
        tex.inputs["Detail"].default_value = 4.0
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = bump_strength
        bmp.inputs["Distance"].default_value = 0.00015
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.92, 0.24 + 0.55 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.92, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


# Estimated Cary 5000 Two-Tone Off-White / Cool-Gray & Cobalt Palette
CARY_OFFWHITE = make_material("cary_lab_offwhite", (0.915, 0.922, 0.932), metallic=0.04, roughness=0.29, coat=0.14, bump_strength=0.015)
CARY_COOL_GRAY = make_material("cary_cool_gray", (0.76, 0.785, 0.82), metallic=0.08, roughness=0.34, coat=0.08)
CARY_MID_SLATE = make_material("cary_mid_slate", (0.48, 0.52, 0.58), metallic=0.12, roughness=0.38)
AGILENT_COBALT = make_material("agilent_cobalt_blue", (0.015, 0.44, 0.82), metallic=0.10, roughness=0.25, coat=0.24)
AGILENT_NAVY = make_material("agilent_deep_navy", (0.04, 0.125, 0.27), metallic=0.14, roughness=0.30, coat=0.16)
DARK_PLINTH = make_material("dark_casting_plinth", (0.155, 0.178, 0.212), metallic=0.16, roughness=0.42, bump_strength=0.03)
CONSOLE_ANTHRACITE = make_material("console_anthracite_bezel", (0.105, 0.125, 0.16), metallic=0.08, roughness=0.32, coat=0.14)
DARK_RECESS = make_material("dark_shadow_recess", (0.038, 0.046, 0.060), metallic=0.05, roughness=0.58)
DARK_RUBBER = make_material("light_seal_elastomer", (0.062, 0.068, 0.078), metallic=0.0, roughness=0.78)

POLISHED_STEEL = make_material("polished_steel", (0.88, 0.90, 0.93), metallic=0.98, roughness=0.15)
OPTICAL_BLACK = make_material("optical_anodized_black", (0.055, 0.062, 0.074), metallic=0.72, roughness=0.40, bump_strength=0.024, bump_scale=280.0)
HOLDER_ANODIZED = make_material("holder_black_anodized", (0.165, 0.190, 0.228), metallic=0.88, roughness=0.24, bump_strength=0.020, bump_scale=340.0)
ROOT_OBJ = bpy.data.objects.new("AGILENT_CARY_5000_UV_VIS_NIR", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Agilent Cary 5000 UV-Vis-NIR Spectrophotometer"
ROOT_OBJ["device_type"] = "uv_vis_spectrometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = SLIDE_ORIGIN
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
DOOR_PIVOT["joint_kind"] = "slide"
DOOR_PIVOT["entry_side"] = "top"
DOOR_PIVOT["joint_axis"] = list(SLIDE_AXIS)
DOOR_PIVOT["joint_range_m"] = [0.0, TRAVEL_M]

STATIC_PARTS: list[bpy.types.Object] = []
DOOR_PARTS: list[bpy.types.Object] = []


def _register_part(
    obj: bpy.types.Object,
    name: str,
    mat: bpy.types.Material | None,
    parent_group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    obj.name = name
    if mat is not None:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(mat)
        else:
            obj.data.materials[0] = mat
    obj["role"] = role
    obj["part_group"] = parent_group
    if parent_group == "door":
        obj.parent = DOOR_PIVOT
        DOOR_PARTS.append(obj)
    else:
        obj.parent = STATIC_ROOT
        STATIC_PARTS.append(obj)
    return obj


def _set_smooth_by_angle(mesh: bpy.types.Mesh, smooth_all: bool = False) -> None:
    if smooth_all:
        for p in mesh.polygons:
            p.use_smooth = True
    else:
        for p in mesh.polygons:
            p.use_smooth = abs(p.normal.z) < 0.72


def add_bevel_and_wn(obj: bpy.types.Object, width: float, segments: int = 2, angle_deg: float = 28.0) -> None:
    if width <= 0.0:
        return
    for p in obj.data.polygons:
        p.use_smooth = True
    bev = obj.modifiers.new("Bevel", "BEVEL")
    bev.width = width
    bev.segments = segments
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(angle_deg)
    bev.use_clamp_overlap = True
    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False


def make_box(
    name: str,
    size: tuple[float, float, float],
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    bevel: float = 0.0018,
    segments: int = 2,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - SLIDE_ORIGIN) if group == "door" else Vector(pos)
    obj.rotation_euler = rot
    if bevel > 0.0:
        add_bevel_and_wn(obj, bevel, segments=segments)
    return _register_part(obj, name, mat, group, role)


def make_cylinder(
    name: str,
    radius: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    verts: int = 32,
    bevel: float = 0.0010,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=verts,
        radius1=radius,
        radius2=radius,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth_by_angle(mesh, smooth_all=False)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - SLIDE_ORIGIN) if group == "door" else Vector(pos)
    obj.rotation_euler = rot
    if bevel > 0.0:
        bev = obj.modifiers.new("Bevel", "BEVEL")
        bev.width = min(bevel, height * 0.35, radius * 0.35)
        bev.segments = 2
        bev.limit_method = "ANGLE"
        bev.angle_limit = math.radians(35.0)
        bev.use_clamp_overlap = True
    return _register_part(obj, name, mat, group, role)

def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    extrude: float = 0.0005,
    align_x: str = "CENTER",
    resolution_u: int = 1,
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.0
    font_curve.bevel_resolution = 0
    font_curve.resolution_u = resolution_u
    font_curve.align_x = align_x
    font_curve.align_y = "CENTER"
    fobj = bpy.data.objects.new(name + "_tmp", font_curve)
    scene.collection.objects.link(fobj)
    fobj.location = (Vector(pos) - SLIDE_ORIGIN) if group == "door" else Vector(pos)
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(fobj.evaluated_get(dg))
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - SLIDE_ORIGIN) if group == "door" else Vector(pos)
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")



def norm_pt(v: Vector) -> list[float]:
    return [round(v.x * NORM_SCALE, 4), round(v.y * NORM_SCALE, 4), round(v.z * NORM_SCALE, 4)]


def make_cbox(name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> dict:
    return {
        "name": name,
        "pos": [
            round((x0 + x1) * 0.5 * NORM_SCALE, 4),
            round((y0 + y1) * 0.5 * NORM_SCALE, 4),
            round((z0 + z1) * 0.5 * NORM_SCALE, 4),
        ],
        "half_size": [
            round((x1 - x0) * 0.5 * NORM_SCALE, 4),
            round((y1 - y0) * 0.5 * NORM_SCALE, 4),
            round((z1 - z0) * 0.5 * NORM_SCALE, 4),
        ],
    }

# Stock housing estimated from the 5990-8077EN cover and EMERGE photograph.
# Positions below are metric photographic fits unless marked as specified.
shell = CARY_OFFWHITE
charcoal = make_material("graphite_polymer", (.115, .108, .130), roughness=.48)
charcoal.node_tree.nodes.get("Principled BSDF").inputs["Specular IOR Level"].default_value = .24
lamp = make_material("indicator_lens", (.035, .30, .16), roughness=.15, coat=.4)
collision_boxes = []


def solid(name, bounds, material, bevel=.002, *, contact=True, group="static"):
    x0, x1, y0, y1, z0, z1 = bounds
    assert x0 < x1 and y0 < y1 and z0 < z1
    if contact:
        assert group == "static"
        collision_boxes.append(make_cbox(name, *bounds))
    return make_box(name, (x1-x0, y1-y0, z1-z0), ((x0+x1)/2, (y0+y1)/2, (z0+z1)/2),
                    material, bevel=bevel, segments=4, group=group)


def loft(name, sections, mat, bevel=.001):
    """Join four-sided sections, recalculating outward normals for mirrored mouldings."""
    mesh = bpy.data.meshes.new(name)
    verts = [p for section in sections for p in section]
    faces = [(0, 1, 2, 3), tuple(range(len(verts)-4, len(verts)))]
    for i in range(0, len(verts)-4, 4):
        for j in range(4):
            k = (j + 1) % 4
            faces.append((i+j, i+k, i+k+4, i+j+4))
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    add_bevel_and_wn(obj, bevel, segments=3)
    return _register_part(obj, name, mat)


# Lower plinth, split fascia and rounded feet. No optical internals in contact geometry.
solid("dark_base", (-.481,.481,-.326,.346,-.187,-.153), DARK_PLINTH)
for x in (-.475,.475):
    for y in (-.308,.308):
        make_cylinder("levelling_foot", .033, .104, (x,y,-.138), shell, bevel=.002)
        collision_boxes.append(make_cbox("foot_%s_%s" % (x,y), x-.026,x+.026,y-.026,y+.026,-.190,-.086))
make_text_mesh("model", "Cary 5000 UV-Vis-NIR", (.376,-.3265,-.171), .011, shell)
solid("lower_core", (-.504,.504,-.325,.352,-.153,-.082), CARY_COOL_GRAY)
# Leave an actual opening around the power bezel.
for i, (a,b) in enumerate(((-.508,-.404),(-.322,.074),(.286,.508))):
    solid("lower_fascia_%d"%i, (a,b,-.341,-.325,-.153,-.087), shell)
for i, (a,b) in enumerate(((-.153,-.142),(-.098,-.087))):
    solid("switch_surround_%d"%i, (-.404,-.322,-.341,-.325,a,b), shell)
solid("power_recess", (-.404,-.322,-.338,-.325,-.142,-.098), charcoal,.004)
make_box("power_rocker", (.032,.010,.025), (-.376,-.339,-.120), DARK_RECESS,
         bevel=.002,role="power_rocker")
for label,x in (("O",-.384),("I",-.368)):
    make_text_mesh("switch_mark_"+label,label,(x,-.3441,-.120),.007,CARY_COOL_GRAY,
                   extrude=.0002)
make_cylinder("status_lens",.005,.005,(-.342,-.340,-.120),lamp,rot=(math.pi/2,0,0))
make_box("accessory_reveal",(.081,.002,.035),(-.085,-.342,-.119),charcoal,.001)
make_box("accessory_cover",(.078,.002,.032),(-.085,-.343,-.119),shell,.001)
make_text_mesh("accessory_legend","ACCESSORY",(-.085,-.3442,-.119),.0034,charcoal)
make_cylinder("cover_notch",.005,.002,(-.085,-.343,-.102),charcoal,rot=(math.pi/2,0,0))

for side, a,b, edge,direction in (("left",-.510,.074,.074,-1), ("right",.286,.510,.286,1)):
    solid(side+"_belt",(a,b,-.341,.355,-.085,.005),shell)
    solid(side+"_reveal",(a+.004,b-.004,-.309,.350,.005,.028),CARY_COOL_GRAY)
    # Crown rolls up toward rear. Radius and shoulder relief are visual estimates.
    def crown(y):
        t = min(1., (y+.341)/.46)
        return .112 + .078*(1-(1-t)**2)

    sections, shoulders = [], []
    for i in range(65):
        y = -.341 + .696*i/64
        relief = .084*max(0,1-((y+.129)/.212)**2)**.66
        lip = edge + direction*max(.001,relief)
        outer = a if direction<0 else b
        z = crown(y)
        sections.append([(outer,y,.028),(lip,y,.028),(lip,y,z),(outer,y,z)])
        inset = z-min(.021,relief*.63)
        shoulders.append([(edge,y,.028),(lip,y,.028),(lip,y,inset),(edge,y,inset)])
    loft(side+"_crown",sections,shell,.002)
    loft(side+"_scallop",shoulders,shell)
    for j, (lo,hi) in enumerate(((-.341,-.235),(-.235,-.09),(-.09,.355))):
        collision_boxes.append(make_cbox(side+"_crown_%d"%j,a,b,lo,hi,.028,crown((lo+hi)*.5)))
    make_box(side+"_cap_seam",(b-a-.008,.004,.001),((a+b)/2,.127,.1894),CARY_COOL_GRAY,.0003)

# Raised moulded top cover with a half-round end, following the slope.
for inset, material, name in ((0,shell,"top_shroud"),(.012,CARY_MID_SLATE,"smoke_insert")):
    sections = []
    for i in range(49):
        t = math.pi*(i/48-.5)
        y = -.126 + (.115-inset)*math.sin(t)
        left = -.476+inset
        right = -.194+(.115-inset)*math.cos(t)
        z = .189 if inset==0 else .190
        low = .188 if inset else crown(y)-.005
        sections.append([(left,y,low),(right,y,low),(right,y,z),(left,y,z)])
    loft(name,sections,material,.001)
collision_boxes.append(make_cbox("shroud",-.476,-.092,-.241,-.011,.148,.190))
make_text_mesh("manufacturer","Agilent Technologies",(-.426,-.3414,.081),.009,charcoal)
make_text_mesh("series","Cary Series UV-Vis-NIR",(-.426,-.3414,.068),.006,charcoal)
for i in range(6):
    make_box("starburst",(.0012,.0008,.019),(-.483,-.3415,.081),AGILENT_COBALT,
             bevel=.0002,rot=(0,i*math.pi/6,0))

# Specified empty compartment W x D x H = 160 x 433 x 221 mm.
solid("bay_floor",(.074,.286,-.325,.108,-.095,-.080),OPTICAL_BLACK)
solid("bay_rear",(.074,.286,.108,.355,-.085,.136),charcoal)
for side, a,b in (("left",.074,.100),("right",.260,.286)):
    solid(side+"_bay_liner",(a,b,-.325,.108,-.080,.139),OPTICAL_BLACK)
# Fixed in the standard configuration. The guide describes removal for accessory installation.
for name, low, high in (("lower",-.153,-.087),("upper",-.085,.111)):
    sections = []
    for i in range(49):
        t = i/24-1
        x = .18+.105*t
        y = -.355+.014*t*t
        sections.append([(x,y,low),(x,-.325,low),(x,-.325,high),(x,y,high)])
    loft("front_cover_"+name,sections,charcoal,.0016)
sections = []
for i in range(49):
    t = i/24-1
    x = .18+.105*t
    y = -.355+.014*t*t
    sections.append([(x,y,.110),(x,-.325,.110),(x,-.325,.149),(x,y,.117+.009*t*t)])
loft("front_cover_ramp",sections,charcoal)
collision_boxes.append(make_cbox("front_cover",.075,.285,-.355,-.325,-.153,.140))
solid("rear_cowling",(.074,.286,.009,.355,.170,.190),shell,.004)
# Travel and joint are a testable hypothesis, not dimensions from the guide.
solid("lid",(.076,.284,-.324,.008,.141,.151),charcoal,.003,contact=False,group="door")
for name, bounds in (
    ("left_rail",(.076,.102,-.324,.008,.151,.158)),
    ("right_rail",(.258,.284,-.324,.008,.151,.158)),
    ("rear_panel",(.102,.258,-.151,.008,.151,.158)),
    ("front_lip",(.102,.258,-.324,-.304,.151,.158))):
    solid(name,bounds,charcoal,.001,contact=False,group="door")
# Arched finger grip in a recessed patch.
grip = make_cylinder("finger_grip",.045,.014,(.18,-.273,.158),charcoal,
                     bevel=.003,group="door",role="handle")
grip.scale.y = .64

# Mark the removable dual-cell kit so an internal DRA can replace it.
enclosure_parts=len(STATIC_PARTS)
enclosure_count=len(collision_boxes)

# Two open holders. The beam spacing and Z-height are specified. Block dimensions
# are an estimated fixture for a nominal 12.5 mm square cell.
solid("lockdown_plate",(.121,.239,-.280,.006,-.080,-.066),HOLDER_ANODIZED)
for y in (-.260,-.014):
    make_cylinder("locator_right",.006,.011,(.227,y,-.0605),POLISHED_STEEL)
for label,y in (("sample",SAMPLE_Y),("reference",REFERENCE_Y)):
    solid(label+"_plinth",(.156,.204,y-.024,y+.024,-.066,-.018),HOLDER_ANODIZED)
    for sign in (-1,1):
        dy = sign*.012
        dx = sign*.012
        solid(label+"_jaw_%d"%sign,(.163,.197,y+dy-.005,y+dy+.005,-.018,.016),
              HOLDER_ANODIZED,.0006)
        for k,(lo,hi) in enumerate(((-.018,-.006),(.006,.016))):
            solid(label+"_window_%s_%s"%(sign,k),(.18+dx-.005,.18+dx+.005,y-.007,y+.007,lo,hi),
                  HOLDER_ANODIZED,.0004)
        make_cylinder(label+"_adjuster",.003,.004,(.16,y+sign*.020,-.016),POLISHED_STEEL)


# 5A. Export compact GLB of instrument ONLY in CLOSED pose (before studio floor/lights!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "cary5000_uvvis.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 5B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Exact Slide-Local Origin!)
def _export_group_objs(
    objs: list[bpy.types.Object],
    prefix: str,
    origin_shift_1to1: Vector,
    scale: float,
    out_dir: Path,
) -> tuple[list[dict], Vector, Vector]:
    dg = bpy.context.evaluated_depsgraph_get()
    buckets: dict[str, dict] = {}
    bmin = Vector((1e9, 1e9, 1e9))
    bmax = Vector((-1e9, -1e9, -1e9))

    for obj in objs:
        if obj.type != "MESH":
            continue
        eval_obj = obj.evaluated_get(dg)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()

        mat_w = eval_obj.matrix_world
        mats_list = [m.name if m else "cary_lab_offwhite" for m in mesh.materials] or ["cary_lab_offwhite"]

        verts_norm: list[tuple[float, float, float]] = []
        for v in mesh.vertices:
            pw = mat_w @ v.co
            pn = (pw - origin_shift_1to1) * scale
            verts_norm.append((pn.x, pn.y, pn.z))
            bmin.x = min(bmin.x, pn.x)
            bmin.y = min(bmin.y, pn.y)
            bmin.z = min(bmin.z, pn.z)
            bmax.x = max(bmax.x, pn.x)
            bmax.y = max(bmax.y, pn.y)
            bmax.z = max(bmax.z, pn.z)

        tris_by_mat: dict[str, list[tuple[int, int, int]]] = {}
        for tri in mesh.loop_triangles:
            m_idx = tri.material_index
            m_name = mats_list[m_idx] if 0 <= m_idx < len(mats_list) else mats_list[0]
            i0, i1, i2 = tri.vertices[0], tri.vertices[1], tri.vertices[2]
            p0 = Vector(verts_norm[i0])
            p1 = Vector(verts_norm[i1])
            p2 = Vector(verts_norm[i2])
            if 0.5 * (p1 - p0).cross(p2 - p0).length < 1e-12:
                continue
            tris_by_mat.setdefault(m_name, []).append((i0, i1, i2))

        for m_name, tri_list in tris_by_mat.items():
            if m_name not in buckets:
                buckets[m_name] = {"verts": [], "faces": []}
            b = buckets[m_name]
            local_remap: dict[int, int] = {}
            for i0, i1, i2 in tri_list:
                out_f = []
                for vi in (i0, i1, i2):
                    if vi not in local_remap:
                        local_remap[vi] = len(b["verts"]) + 1
                        b["verts"].append(verts_norm[vi])
                    out_f.append(local_remap[vi])
                b["faces"].append((out_f[0], out_f[1], out_f[2]))

        eval_obj.to_mesh_clear()

    for old_obj in out_dir.glob(f"{prefix}_m*.obj"):
        old_obj.unlink()

    submeshes: list[dict] = []
    for idx, (mname, b) in enumerate(sorted(buckets.items())):
        if not b["faces"]:
            continue
        fn = f"{prefix}_m{idx:02d}.obj"
        fpath = out_dir / fn
        lines = [
            f"# Agilent Cary 5000 UV-Vis-NIR {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"
        ]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.915, 0.922, 0.932, 1.0], "specular": 0.45, "shininess": 0.65})
        submeshes.append({
            "obj": f"uv_vis_spectrometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax

enclosure_subs, s_min, s_max = _export_group_objs(
    STATIC_PARTS[:enclosure_parts], "static", Vector((0,0,0)), NORM_SCALE, HUB_EXPORT_DIR
)
cell_subs, _, _ = _export_group_objs(
    STATIC_PARTS[enclosure_parts:], "cells", Vector((0,0,0)), NORM_SCALE, HUB_EXPORT_DIR
)
static_subs=enclosure_subs+cell_subs
door_subs, d_min, d_max = _export_group_objs(
    DOOR_PARTS, "door", SLIDE_ORIGIN, NORM_SCALE, HUB_EXPORT_DIR
)

print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door slide-local min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")

assert max(abs((s_max[i]-s_min[i])-TARGET_SIZE[i]) for i in range(3)) < 1e-5
def export_dra_model():
    """Manual loading of flat coupons in the internal DRA configuration."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root=ET.Element("mujoco",model="cary5000_internal_dra2500")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="cary")
    lid=ET.SubElement(base,"body",name="sample_lid",pos=vec(SLIDE_ORIGIN))
    ET.SubElement(lid,"joint",name="lid_slide",type="slide",axis=vec(SLIDE_AXIS),
                  range=vec((0,TRAVEL_M)),damping="2",frictionloss=".6",solreflimit=".001 1")
    ET.SubElement(lid,"inertial",mass=".95",pos="0 0 .003",diaginertia=".009 .0036 .0125")
    for body,parts in ((base,enclosure_subs),(lid,door_subs)):
        for part in parts:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          group="2",contype="0",conaffinity="0",mass="0")

    def contact(body,name,pos,half=None,kind="box",color=None,**attrs):
        if half is not None:
            attrs["size"]=vec(half)
        ET.SubElement(body,"geom",name=name,pos=vec(pos),type=kind,group="0" if color else "3",
                      rgba=color or "0 0 0 0",solref=".001 1",solimp=".999 .9999 .00001",**attrs)

    def site(body,name,pos):
        ET.SubElement(body,"site",name=name,pos=vec(pos),size=".001",group="4")

    for item in collision_boxes[:enclosure_count]:
        contact(base,item["name"],item["pos"],item["half_size"])
    for obj in DOOR_PARTS:
        contact(lid,obj.name,obj.location,obj.dimensions*.5)
    site(lid,"open_lip",(-.065,-.166,.008))
    site(lid,"close_lip",(-.065,-.146,.008))

    dark=".12 .14 .16 1"
    metal=".55 .57 .6 1"
    # Envelope of the installed accessory. Only its exposed shell, mounting
    # hardware and 16 mm reflectance aperture are represented.
    contact(base,"dra_plate",(.180,-.080,-.076),(.070,.170,.004),color=dark)
    contact(base,"dra_housing",(.180,-.042,.024),(.066,.130,.096),color=dark)
    contact(base,"sphere_case",(.180,-.182,.012),(.064,.010,.064),color=dark)
    angle=math.tau/24
    points=[(r*math.cos(a),dy,r*math.sin(a)) for r in (.008/math.cos(angle/2),.061)
            for a in (0,angle) for dy in (0,.012)]
    ET.SubElement(assets,"mesh",name="cap_sector",vertex=vec(v for p in points for v in p))
    port=(.180,-.204,.012)
    site(base,"reflectance_port",port)
    for i in range(24):
        contact(base,f"cap_{i}",port,kind="mesh",mesh="cap_sector",color=".78 .79 .76 1",
                euler=vec((0,i*angle,0)))
    contact(base,"mount_ledge",(.180,-.211,-.0095),(.043,.007,.0015),color=metal)
    site(base,"ledge_top",(.180,-.211,-.008))
    for sign in (-1,1):
        contact(base,f"ledge_bracket_{sign}",(.180+sign*.042,-.211,-.003),
                (.001,.007,.005),color=metal)
    contact(base,"clamp_post",(.232,-.20875,.012),(.004,.00475),kind="cylinder",
            euler=vec((math.pi/2,0,0)),color=metal)
    # The fixed pivot pin runs inside the moving arm.
    ET.SubElement(base,"geom",type="cylinder",pos=".232 -.21675 .012",size=".002 .00325",
                  euler=vec((math.pi/2,0,0)),rgba=metal,contype="0",conaffinity="0",mass="0",group="2")
    # A spring clip applies pressure toward +Y. Its lever geometry, spring
    # and travel are estimates, independent of the spectrometer lid.
    # S5 pp. 8, 10, 12. Model the flat reference as a packed PTFE disk.
    # The accessory guide gives no separate backing thickness or tare mass.
    radius=1.75*.0254/2
    depth=.006
    disk_center=(port[0],port[1]-depth/2,-.008+radius)
    disk=ET.SubElement(world,"body",name="flat_reference",pos=vec(disk_center))
    ET.SubElement(disk,"freejoint",name="reference_pose")
    contact(disk,"reference_disk",(0,0,0),(radius,depth/2),kind="cylinder",
            color=".97 .97 .95 1",euler=vec((-math.pi/2,0,0)),density="1000")
    site(disk,"reference_face",(0,depth/2,0))
    site(disk,"rim_left",(-radius,0,0))
    site(disk,"rim_right",(radius,0,0))

    # At rest the pad's nearest corner (-40,15.9) mm touches the disk
    # back. Match the hinge reference to this pose so q=0 still means empty.
    gap=port[1]-depth-(-.220)
    angle0=math.acos(gap/math.hypot(.040,.0159))-math.atan2(.040,.0159)
    clip=ET.SubElement(base,"body",name="sample_clip",pos=".232 -.220 .012",euler=vec((0,0,angle0)))
    ET.SubElement(clip,"joint",name="clip_angle",axis="0 0 1",type="hinge",range="0 .55",
                  ref=vec((angle0,)),stiffness=".10",springref="-.15",damping=".012",solreflimit=".001 1",solimplimit=".999 .9999 .00001")
    contact(clip,"clip_arm",(-.017,0,0),(.039,.003,.004),color=metal)
    contact(clip,"backing_pad",(-.052,.009,0),(.012,.0069,.010),color=dark)
    contact(clip,"thumb_tab",(.018,-.003,0),(.005,.003,.009),color=dark)
    site(clip,"press_clip",(.018,-.006,0))
    site(clip,"pad_face",(-.052,.0159,0))
    path=HUB_EXPORT_DIR/"uv_vis_spectrometer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,configuration="Internal DRA-2500, flat reflectance specimen",
                lid_joint="lid_slide",lid_sites=["open_lip","close_lip"],
                clip_joint="clip_angle",clip_site="press_clip",support_site="ledge_top",
                aperture_site="reflectance_port",aperture_diameter_m=.016,sample_port_local_m=list(port),
                reference=dict(type="flat PTFE",joint="reference_pose",diameter_m=2*radius,
                               fill_depth_m=depth,face_site="reference_face",rim_sites=["rim_left","rim_right"],
                               initial_state="held at reflectance port by spring clip on ledge"),
                specimen_facing_axis=[0,1,0],legacy_static_configuration="dual cuvette")


articulation = {
    "operation_model": export_dra_model(),
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "uv_vis_spectrometer",
    "commercial_model": "Agilent Cary 5000 UV-Vis-NIR Spectrophotometer",
    "manual_source": "assets/cary5000_uvvis_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "slide",
        "evidence_status": "estimated motion, axis and stroke unverified",
        "entry_side": "top",
        "joint_axis": list(SLIDE_AXIS),
        "joint_range": [0.0, TRAVEL_M],
        "origin_local_m": norm_pt(SLIDE_ORIGIN),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED_1TO1),
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT_1TO1),
    "buttons_local_m": {k: norm_pt(v) for k, v in BUTTONS_1TO1.items()},
    "control_outward_normal": [0., -1., 0.],
    "control_types": {"POWER": "rocker"},
    "control_faces": {"POWER": {"width_m": .032, "height_m": .025, "depth_m": .010}},
    "software_only_actions": ["baseline", "start_scan", "calibration"],
    "reference_port_local_m": [.180, REFERENCE_Y, .016],
    "holder_seat_z_m": -.018,
    "holder_clear_width_m": .014,
    "empty_bay_size_m": [.160, .433, .221],
    "collision_boxes_local": collision_boxes,
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 6. BRIGHT CLEAN WHITE STUDIO CYCLORAMA & DUAL-STATE CYCLES RENDERS (960x720)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.76, 0.79, 0.83), metallic=0.02, roughness=0.62)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((36.0, 36.0, 0.04)), verts=bm_fl.verts)
fl_mesh = bpy.data.meshes.new("studio_floor_mesh")
bm_fl.to_mesh(fl_mesh)
bm_fl.free()
fl_obj = bpy.data.objects.new("StudioFloor", fl_mesh)
scene.collection.objects.link(fl_obj)
fl_obj.location = Vector((0.0, 0.0, Z_BOTTOM - 0.020))
fl_obj.data.materials.append(studio_floor_mat)


def add_area_light(
    name: str,
    pos: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    size: float,
    color: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.size = size
    ldata.color = color
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


add_area_light("KeySoftboxFrontLeft", (-2.10, -2.50, 2.95), (0.0, -0.04, 0.02), energy=480.0, size=2.90, color=(1.0, 0.995, 0.98))
add_area_light("RimSoftboxRight", (+2.85, -0.25, 2.45), (+0.10, -0.04, 0.05), energy=440.0, size=2.10, color=(0.94, 0.98, 1.0))
add_area_light("FillSoftboxRearLeft", (-2.40, +2.10, 2.25), (0.0, 0.0, 0.02), energy=290.0, size=2.65, color=(0.92, 0.96, 1.0))
add_area_light("ChamberHeroAccent", (+0.56, -0.78, 2.35), (BAY_X_CTR, CHAMBER_Y_CTR, 0.06), energy=420.0, size=1.15, color=(1.0, 1.0, 1.0))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 55.0
cam_data.clip_start = 0.05
cam_data.clip_end = 100.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

# Save compact native .blend in CLOSED resting pose
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "cary5000_uvvis.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

# Render 1: CLOSED pose (3/4 studio hero view showing Agilent Cary 5000 housing)
cam_closed_pos = Vector((+.45, -2.02, +.71))
cam_closed_tgt = Vector((0.0, -0.02, -0.01))
cam_obj.location = cam_closed_pos
cam_obj.rotation_euler = (cam_closed_tgt - cam_closed_pos).to_track_quat("-Z", "Y").to_euler()

closed_png = EVIDENCE_DIR / "cary5000_closed.png"
scene.render.filepath = str(closed_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] CLOSED saved: {closed_png}")

DOOR_PIVOT.location = SLIDE_ORIGIN + Vector(SLIDE_AXIS)*TRAVEL_M
bpy.context.view_layer.update()
cam_open_pos = Vector((.215,-.435,1.260))
cam_open_tgt = Vector((.180,-.110,.020))
cam_obj.location = cam_open_pos
cam_obj.rotation_euler = (cam_open_tgt - cam_open_pos).to_track_quat("-Z", "Y").to_euler()

open_png = EVIDENCE_DIR / "cary5000_open.png"
scene.render.filepath = str(open_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] OPEN saved: {open_png}")

DOOR_PIVOT.location = SLIDE_ORIGIN
print("AGILENT_CARY_5000_BUILD_COMPLETE")
