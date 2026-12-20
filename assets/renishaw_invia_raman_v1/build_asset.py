"""Photo- and drawing-referenced inVia Qontor enclosure study, Blender 5.3.

See equipment_research.json for design estimates and operating boundaries.
All dimensions in metres. Export only to the isolated F: build directory.
"""
from __future__ import annotations
import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "raman_spectrometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# BR010 p.23 first of the three front elevations provides a scale reference
# for estimating the bottom drawing. Only compact depth is tabulated on p.25.
REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (1.600, .610, .610)
NORM_SCALE = 1.0
Z_BOTTOM = -.305
X, Y = -.515, -.012
HINGE_ORIGIN = Vector((X,Y,0))
HINGE_AXIS = (0.,0.,-1.)
HINGE_OPEN_RAD = math.radians(96)
SAMPLE_PORT = Vector((X, -.102, -.086))
# ---------------------------------------------------------------------------
# Reset Scene & Configure Cycles CPU + OpenImageDenoise (Blender 5.3)
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 18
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
scene.cycles.transparent_max_bounces = 8

scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

scene.view_settings.view_transform = "Standard"
try:
    scene.view_settings.look = "None"
except Exception:
    pass
scene.view_settings.exposure = -2.54

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.58, 0.63, 0.68, 1.0)
bg.inputs[1].default_value = 0.66


# ---------------------------------------------------------------------------
# Materials Registry (Blender PBR + MuJoCo sRGB export metadata)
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
    bump_scale: float = 280.0,
    anisotropic_bump: bool = False,
    alpha: float = 1.0,
    ior: float = 1.48,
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
    bsdf.inputs["IOR"].default_value = ior
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.09
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (1.0, 14.0, 1.0)
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = bump_scale
        tex.inputs["Detail"].default_value = 4.0
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = bump_strength
        bmp.inputs["Distance"].default_value = 0.00012
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.92, 0.24 + 0.55 * metallic + 0.20 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat

# ---------------------------------------------------------------------------
# Hierarchy & Clean Procedural Mesh Builders (Blender 5.3 Safe)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("RENISHAW_INVIA_QONTOR_RAMAN", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Renishaw inVia Qontor reference study (compact, enclosed)"
ROOT_OBJ["device_type"] = "raman_spectrometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
DOOR_PIVOT["joint_kind"] = "hinge"
DOOR_PIVOT["entry_side"] = "front"
DOOR_PIVOT["joint_axis"] = list(HINGE_AXIS)
DOOR_PIVOT["joint_range_rad"] = [0.0, HINGE_OPEN_RAD]

STATIC_PARTS: list[bpy.types.Object] = []
DOOR_PARTS: list[bpy.types.Object] = []


def _register_part(
    obj: bpy.types.Object,
    name: str,
    mat: bpy.types.Material | None,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    obj.name = name
    if mat is not None:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(mat)
        else:
            obj.data.materials[0] = mat
    obj["role"] = role
    obj["part_group"] = group
    if group == "door":
        obj.parent = DOOR_PIVOT
        DOOR_PARTS.append(obj)
    else:
        obj.parent = STATIC_ROOT
        STATIC_PARTS.append(obj)
    return obj


def _to_group_loc(pos: tuple[float, float, float] | Vector, group: str) -> Vector:
    v = Vector(pos)
    return (v - HINGE_ORIGIN) if group == "door" else v


def add_bevel_and_wn(obj: bpy.types.Object, width: float, segments: int = 3, angle_deg: float = 28.0) -> None:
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
    bevel: float = 0.0020,
    segments: int = 2,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((sx, sy, sz)), verts=bm.verts)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, min(sx, sy, sz) * 0.28)
        if b > 1e-5:
            add_bevel_and_wn(obj, b, segments=segments)
    return _register_part(obj, name, mat, group, role)


def make_cylinder(
    name: str,
    radius: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    verts: int = 28,
    bevel: float = 0.0008,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    radius2: float | None = None,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    r2 = radius if radius2 is None else radius2
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=verts,
        radius1=radius,
        radius2=r2,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, min(radius, r2 if r2 > 1e-4 else radius) * 0.25, height * 0.28)
        if b > 1e-5:
            bev = obj.modifiers.new("Bevel", "BEVEL")
            bev.width = b
            bev.segments = 2
            bev.limit_method = "ANGLE"
            bev.angle_limit = math.radians(35.0)
            bev.use_clamp_overlap = True
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return _register_part(obj, name, mat, group, role)


def make_tube_path(
    name: str,
    points: list[tuple[float, float, float]],
    radius: float,
    mat: bpy.types.Material,
    segs: int = 10,
    group: str = "static",
    role: str = "cable",
) -> bpy.types.Object:
    """Swept cylindrical cable/tubing along a 3D polyline with parallel-transport frames."""
    pts = [Vector(p) for p in points]
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []

    tangents: list[Vector] = []
    for idx in range(len(pts)):
        if idx == 0:
            t = (pts[1] - pts[0]).normalized()
        elif idx == len(pts) - 1:
            t = (pts[-1] - pts[-2]).normalized()
        else:
            t = ((pts[idx] - pts[idx - 1]).normalized() + (pts[idx + 1] - pts[idx]).normalized())
            t = t.normalized() if t.length > 1e-8 else (pts[idx + 1] - pts[idx]).normalized()
        tangents.append(t)

    up = Vector((0.0, 0.0, 1.0)) if abs(tangents[0].z) < 0.92 else Vector((1.0, 0.0, 0.0))
    n_vec = tangents[0].cross(up).normalized()
    b_vec = tangents[0].cross(n_vec).normalized()

    for idx, (pt, t) in enumerate(zip(pts, tangents)):
        if idx > 0:
            rot_q = tangents[idx - 1].rotation_difference(t)
            n_vec = (rot_q @ n_vec).normalized()
            b_vec = t.cross(n_vec).normalized()
        for s in range(segs):
            ang = 2.0 * math.pi * s / segs
            offset = (n_vec * math.cos(ang) + b_vec * math.sin(ang)) * radius
            p_w = pt + offset
            verts.append((p_w.x, p_w.y, p_w.z))

    for k in range(len(pts) - 1):
        b0 = k * segs
        b1 = (k + 1) * segs
        for s in range(segs):
            s2 = (s + 1) % segs
            faces.append((b0 + s, b0 + s2, b1 + s2, b1 + s))
    faces.append(tuple(range(segs - 1, -1, -1)))
    end_b = (len(pts) - 1) * segs
    faces.append(tuple(range(end_b, end_b + segs)))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(Vector((0.0, 0.0, 0.0)), group)
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    extrude: float = 0.00045,
    align_x: str = "CENTER",
    resolution_u: int = 2,
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.00006
    font_curve.bevel_resolution = 1
    font_curve.resolution_u = resolution_u
    font_curve.align_x = align_x
    font_curve.align_y = "CENTER"
    fobj = bpy.data.objects.new(name + "_tmp", font_curve)
    scene.collection.objects.link(fobj)
    fobj.location = _to_group_loc(pos, group)
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(fobj.evaluated_get(dg))
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")


# Dimensioned façade and front-access bay, reference BR010 p.23.
shell = make_material("pearl", (.868,.872,.863), metallic=.04, roughness=.33)
orange = make_material("orange", (.995,.425,.012), metallic=.06, roughness=.34)
grey = make_material("aluminium", (.50,.51,.50), metallic=.54, roughness=.33)
white = make_material("white_ink", (.99,.99,.99), metallic=0, roughness=.75)
black = make_material("graphite", (.112,.117,.122), metallic=.16, roughness=.35)
rubber = make_material("rubber", (.041,.042,.046), metallic=0, roughness=.53)
steel = make_material("steel", (.68,.68,.66), metallic=.88, roughness=.24)
cyan = make_material("status", (.31,.81,.79), metallic=.18, roughness=.18)
box, cyl, label = make_box, make_cylinder, make_text_mesh
front_rot = (math.pi / 2,0,0)
side_rot = (0, math.pi / 2,0)
box("isolation_base",(1.168,.61,.025),(-.154,0,-.2925),black,.004)
box("deck",(1.23,.588,.026),(-.185,0,-.258),grey,.006)
for xx in (-.67,-.18,.34):
    for yy in (-.22,.22):
        cyl("mount",.034,.009,(xx,yy,-.2755),rubber)
box("spectrometer",(.62,.558,.572),(.12,.015,.019),shell,.009,5)
for z in (.192,-.157):
    box("case_seam",(.62,.558,.002),(.12,.015,z),grey,.0004)
box("service_strip",(.61,.004,.015),(.12,-.265,-.239),grey,.001)
cyl("latch_rim",.016,.008,(.12,-.268,-.218),steel,rot=front_rot)
cyl("latch",.012,.009,(.12,-.270,-.218),black,rot=front_rot)
box("latch_slot",(.012,.003,.002),(.12,-.275,-.218),steel)
# Rounded orange badge with the original white printed wordmark.
box("stripe",(.349,.004,.125),(-.0155,-.265,.1145),orange,.001)
cyl("stripe_radius",.0625,.004,(.159,-.2647,.1145),orange,verts=80,rot=front_rot)
label("brand","RENISHAW",(-.14,-.268,.126),.039,white,align_x="LEFT")
label("brand_sub","inVia Raman microscope",(-.14,-.268,.099),.014,white,align_x="LEFT")
box("extension",(.37,.208,.102),(.615,.024,.131),shell,.005)
for xx,width,mat in [(.61,.036,grey),(.628,.004,black),(.691,.006,grey),(.79,.004,grey)]:
    box("extension_seam",(width,.212,.107),(xx,.024,.131),mat,.001)
# Dovetail and stage. Only gross outer surfaces receive collision boxes.
box("post",(.134,.104,.317),(X,.081,-.085),shell,.015,5)
box("post_slide",(.095,.026,.224),(X,.022,-.092),black,.005)
box("foot",(.212,.282,.046),(X,-.019,-.222),shell,.012,4)
box("z_block",(.123,.158,.09),(X,-.035,-.156),grey,.006)
box("xy_carriage",(.219,.156,.018),(X,-.091,-.12),black,.003)
box("sample_deck",(.242,.177,.025),(X,-.102,-.0985),black,.003)
label("stage_mark","RENISHAW",(X,-.191,-.099),.009,white)
for dx in (-.09,.09):
    for yy in (-.16,-.043):
        cyl("deck_screw",.004,.001,(X+dx,yy,-.086),steel)
for sign in (-1,1):
    cyl("focus_wheel",.032,.031,(X+sign*.078,-.09,-.17),rubber,verts=40,rot=side_rot)
    cyl("focus_fine",.018,.015,(X+sign*.101,-.09,-.17),grey,rot=side_rot)
cyl("nosepiece",.074,.037,(X,-.061,-.006),black,verts=56)
for n,band in enumerate([orange,cyan,grey,white,orange]):
    theta=math.tau*n/5
    px,py=X+.041*math.sin(theta),-.061-.041*math.cos(theta)
    cyl("objective",.014,.046,(px,py,-.0475),steel)
    cyl("band",.0144,.004,(px,py,-.056),band)
    cyl("tip",.009,.007,(px,py,-.074),black)

# Shell of revolution, angle measured from -Y, z and radius in m.
def sector(name, profile, start, end, mat, group="static"):
    count = 72
    pts,faces=[],[]
    for i in range(count+1):
        t=math.radians(start + (end-start)*i/count)
        for z,r in profile:
            pts.append(tuple(_to_group_loc((X+r*math.sin(t),Y-r*math.cos(t),z),group)))
    k=len(profile)
    for i in range(count):
        for j in range(k):
            a=i*k+j
            b=i*k+(j+1)%k
            faces.append((a,a+k,b+k,b))
    if end-start<360:
        faces.extend([tuple(range(k)),tuple(reversed(range(k*count,k*(count+1))))])
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(pts,[],faces)
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth=len(poly.vertices)==4
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    return _register_part(obj,name,mat,group)

sector("fixed_wrap",[(-.245,.273),(-.119,.266),(-.045,.256),(-.027,.244),
                     (-.027,.235),(-.045,.247),(-.119,.257),(-.245,.264)],56,304,shell)
sector("upper_cowl",[(-.027,.244),(-.018,.238),(.003,.205),(.029,.153),
                     (.047,.108),(.047,.09),(.027,.115),(-.023,.219),(-.027,.224)],0,360,shell)
sector("door",[(-.244,.257),(-.119,.251),(-.043,.239),(-.029,.229),
               (-.029,.221),(-.043,.231),(-.119,.243),(-.244,.249)],-56,56,shell,"door")
sector("seal",[(-.244,.259),(-.24,.259),(-.24,.255),(-.244,.255)],-56,56,grey,"door")

def grip(t):
    r=.241+.031*math.sin(math.pi*t)
    a=math.radians(46)
    return Vector((X+r*math.sin(a),Y-r*math.cos(a),-.194+.152*t))
make_tube_path("door_grip",[grip(i/32) for i in range(33)],.009,shell,20,"door","grasp_handle")
HANDLE_CLOSED=grip(.5)
box("control_pillar",(.052,.095,.313),(-.218,-.1185,-.0885),shell,.013,5)
box("status_inset",(.047,.007,.13),(-.218,-.166,-.027),grey,.003)
box("status_panel",(.044,.007,.126),(-.218,-.167,-.027),shell,.003)
for i in range(3):
    cyl("indicator",.0024,.002,(-.23,-.171,-.025-i*.015),cyan if i==0 else black,rot=front_rot)
# The WWU SOP confirms a release control, its position is an estimate.
cyl("release_rim",.010,.005,(-.226,-.173,.012),grey,rot=front_rot)
release_center=Vector((-.226,-.177,.012))
release_cap=cyl("door_release",.007,.007,release_center,rubber,rot=front_rot)
box("bridge",(.286,.265,.123),(-.333,-.048,.1145),orange,.009,4)
cyl("head",.104,.124,(X,Y,.114),orange,verts=80,bevel=.017)
cyl("head_base",.107,.006,(X,Y,.049),grey,verts=80)
label("model","QONTOR",(-.36,-.181,.073),.019,white)
box("beam_transition",(.090,.139,.026),(-.230,-.073,.039),shell,.007,4)
box("viewer",(.148,.123,.052),(-.449,-.035,.201),shell,.013,5)
for x in (-.485,-.41):
    direction=Vector((0,-.84,.54))
    for name,length,r,offset,mat in [('barrel',.093,.033,.0465,shell),('rubber',.043,.023,.1145,black),
                                    ('collar',.009,.024,.12,grey),('rim',.006,.025,.139,rubber),
                                    ('lens',.002,.018,.143,black)]:
        cyl(name,r,length,Vector((x,-.07,.198))+direction*offset,mat,verts=44,rot=(1.,0,0))
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "renishaw_invia_raman.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 8B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Exact Hinge-Local Origin!)
def _export_group_objs(
    objs: list[bpy.types.Object],
    prefix: str,
    origin_shift: Vector,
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
        mats_list = [m.name if m else "renishaw_charcoal_chassis" for m in mesh.materials] or ["renishaw_charcoal_chassis"]

        verts_norm: list[tuple[float, float, float]] = []
        for v in mesh.vertices:
            pw = mat_w @ v.co
            pn = (pw - origin_shift) * scale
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
        lines = [f"# Renishaw inVia Qontor Raman {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"raman_spectrometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


static_subs, s_min, s_max = _export_group_objs(
    [obj for obj in STATIC_PARTS if obj!=release_cap], "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
release_subs,_,_=_export_group_objs([release_cap],"release",release_center,1.,HUB_EXPORT_DIR)
# CRITICAL: door_m*.obj vertices authored strictly in lid_body local frame relative to HINGE_ORIGIN!
door_subs, d_min, d_max = _export_group_objs(
    DOOR_PARTS, "door", HINGE_ORIGIN, NORM_SCALE, HUB_EXPORT_DIR
)

print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door hinge-local  min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")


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



collision_boxes = [
    make_cbox("deck",-.8,.43,-.294,.294,-.271,-.245),
    make_cbox("base",-.738,.43,-.305,.305,-.305,-.28),
    make_cbox("spectrometer",-.19,.43,-.264,.294,-.267,.305),
    make_cbox("extension",.43,.8,-.08,.128,.08,.182),
    make_cbox("post",X-.067,X+.067,.029,.133,-.244,.073),
    make_cbox("carrier",X-.105,X+.105,-.158,.112,-.245,-.111),
    make_cbox("motorized_xyz_stage_deck",X-.121,X+.121,-.1905,-.0135,-.111,-.086),
    make_cbox("pillar",-.244,-.192,-.166,-.071,-.245,.068),
    make_cbox("bridge",-.476,-.190,-.1805,.0845,.053,.176),
    make_cbox("viewer",-.523,-.375,-.0965,.0265,.175,.227),
]


def export_loading_model():
    """Expose an unlocked curved sliding guard and the stationary XYZ deck."""
    def vec(values):
        return " ".join(f"{v:.11g}" for v in values)

    model=ET.Element("mujoco",model="inVia_Qontor_enclosed")
    ET.SubElement(model,"compiler",angle="radian")
    ET.SubElement(model,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(model,"asset")
    world=ET.SubElement(model,"worldbody")
    body=ET.SubElement(world,"body",name="qontor")
    guard=ET.SubElement(body,"body",name="sliding_enclosure",pos=vec(HINGE_ORIGIN))
    # A revolute coordinate models sliding around the circular guide. There
    # is no outward swing, moving objective or hand-operated XYZ stage.
    ET.SubElement(guard,"joint",name="guard_angle",axis=vec(HINGE_AXIS),type="hinge",
                  range=vec((0,HINGE_OPEN_RAD)),limited="true",damping=".05",frictionloss=".08",
                  solreflimit=".001 1",solreffriction=".001 1")
    button=ET.SubElement(body,"body",name="release_key",pos=vec(release_center))
    ET.SubElement(button,"joint",name="release",type="slide",axis="0 1 0",
                  range="0 .001",limited="true",stiffness="800",damping="3",solreflimit=".001 1")
    for parent,parts in ((body,static_subs),(guard,door_subs),(button,release_subs)):
        for part in parts:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(parent,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          group="2",mass="0",contype="0",conaffinity="0")

    style=dict(group="3",rgba="0 0 0 0",solref=".0007 1",solimp=".999 .9999 .00001")
    def surface(parent,name,kind,center,size,**attrs):
        ET.SubElement(parent,"geom",name=name,type=kind,pos=vec(center),size=vec(size),**attrs,**style)

    def site(parent,name,center):
        ET.SubElement(parent,"site",name=name,size=".001",pos=vec(center),group="4",rgba="0 0 0 0")

    for b in collision_boxes:
        surface(body,b["name"],"box",b["pos"],b["half_size"])
    surface(body,"upper_cowl","cylinder",(X,Y,.0095),(.244,.0365))
    surface(body,"head","cylinder",(X,Y,.114),(.104,.062))
    surface(body,"nosepiece","cylinder",(X,-.061,-.006),(.074,.0185))
    for n in range(5):
        a=math.tau*n/5
        x,y=X+.041*math.sin(a),-.061-.041*math.cos(a)
        surface(body,f"objective_{n}","cylinder",(x,y,-.0475),(.014,.023))
        surface(body,f"tip_{n}","cylinder",(x,y,-.074),(.009,.0035))
    for i in (-1,1):
        surface(body,f"focus_{i}","cylinder",(X+i*.078,-.09,-.17),(.032,.0155),euler=vec(side_rot))
        for j,y in enumerate((-.16,-.043)):
            surface(body,f"screw_{i}_{j}","cylinder",(X+i*.09,y,-.086),(.004,.0005))
    surface(button,"release_cap","cylinder",(0,0,0),(.007,.0035),mass=".004",euler=vec(front_rot))
    site(button,"DOOR_RELEASE",(0,-.0035,0))
    site(body,"sample_stage",SAMPLE_PORT)
    site(body,"front_entry",(X,-.293,-.082))
    site(body,"objective_tip",(X,-.102,-.0775))

    def arc(parent,name,profile,start,end,count,thickness):
        """Tangent panels follow the guide taper without spanning the aperture."""
        step=math.radians(end-start)/count
        origin=Vector((X,Y,0)) if parent is body else Vector((0,0,0))
        for j,((lo,r0),(hi,r1)) in enumerate(zip(profile,profile[1:])):
            tilt=math.atan2(r1-r0,hi-lo)
            half=math.hypot(hi-lo,r1-r0)/2
            r=(r0+r1)/2
            for i in range(count):
                angle=math.radians(start)+(i+.5)*step
                pos=origin+Vector((r*math.sin(angle),-r*math.cos(angle),(lo+hi)/2))
                ct,st=math.cos(tilt/2),math.sin(tilt/2)
                ca,sa=math.cos(angle/2),math.sin(angle/2)
                surface(parent,f"{name}_{j}_{i}","box",pos,
                        (max(r0,r1)*math.tan(step/2),thickness/2,half),
                        quat=vec((ca*ct,ca*st,sa*st,sa*ct)),density="820")

    arc(body,"wrap",[(-.245,.2685),(-.119,.2615),(-.045,.2515),(-.027,.2395)],56,304,31,.009)
    # Clip the centerline so the inclined panel's upper corner ends at the
    # visual lip (-29 mm) and clears the fixed cowl above it.
    arc(guard,"guard",[(-.244,.253),(-.119,.247),(-.043,.235),(-.03135,.22668)],-56,56,14,.008)
    for i in range(8):
        ends=[grip(t/8)-HINGE_ORIGIN for t in (i,i+1)]
        ET.SubElement(guard,"geom",name=f"grip_{i}",type="capsule",size=".009",
                      fromto=vec((*ends[0],*ends[1])),density="600",**style)
    site(guard,"handle",HANDLE_CLOSED-HINGE_ORIGIN)
    sensors=ET.SubElement(model,"sensor")
    for name,joint in (("opening_rad","guard_angle"),("release_m","release")):
        ET.SubElement(sensors,"jointpos",name=name,joint=joint)
    ET.indent(model)
    path=HUB_EXPORT_DIR/"raman_spectrometer.xml"
    ET.ElementTree(model).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="guard_angle",passive=True,
                handle_sites=["handle"],support_site="sample_stage",entry_site="front_entry",
                sample_port_local_m=list(SAMPLE_PORT),estimated_objective_clearance_m=.0085,
                controls={"DOOR_RELEASE":dict(press_joint="release",cap_site="DOOR_RELEASE",
                                              estimated_stroke_m=.001)},
                scope="Manual circular sliding enclosure in unlocked state. Key travel only, no interlock or powered stage.")


articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "raman_spectrometer",
    "commercial_model": "Renishaw inVia Qontor reference study (compact, enclosed)",
    "manual_source": "assets/renishaw_invia_raman_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "entry_side": "front",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED),
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT),
    "buttons_local_m": {},
    "estimated_release_center_m": [-.226, -.1805, .012],
    "registration_status": "isolated_manual_loading_model",
    "operation_model":export_loading_model(),
    "software_only": ["calibration", "alignment", "acquisition", "stop_acquisition"],
    "unverified_controls": ["door_release", "focus", "power"],
    "envelope_basis": "Depth from compact option. Width and height inferred from BR010 p.23 common scale.",
    "limitations": "Guard travel, button position, clearances and mechanical parameters estimated from images.",
    "collision_boxes_local": collision_boxes,
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 9. BRIGHT CLEAN STUDIO CYCLORAMA & DUAL-STATE CYCLES RENDERS (960x720)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.77, 0.79, 0.80), metallic=0.02, roughness=0.56)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((42.0, 42.0, 0.02)), verts=bm_fl.verts)
fl_mesh = bpy.data.meshes.new("studio_floor_mesh")
bm_fl.to_mesh(fl_mesh)
bm_fl.free()
fl_obj = bpy.data.objects.new("StudioFloor", fl_mesh)
scene.collection.objects.link(fl_obj)
fl_obj.location = Vector((0.0, 0.0, Z_BOTTOM - 0.010))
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


add_area_light("KeySoftboxFrontLeft", (-1.55, -2.10, 1.85), (0.0, -0.02, 0.02), energy=260.0, size=1.95, color=(1.0, 0.995, 0.98))
add_area_light("RimSoftboxRight", (1.95, -0.75, 1.55), (0.0, -0.02, 0.03), energy=215.0, size=1.55, color=(0.95, 0.98, 1.0))
add_area_light("FillSoftboxRear", (-1.10, 1.85, 1.45), (0.0, 0.0, 0.05), energy=120.0, size=1.80, color=(0.92, 0.96, 1.0))
add_area_light("BayInteriorFill", (-0.10, -1.45, 0.22), (-0.095, -0.10, -0.04), energy=9.0, size=0.65, color=(1.0, 0.995, 0.98))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 52.0
cam_data.clip_start = 0.05
cam_data.clip_end = 60.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


scene.render.resolution_x=1200
scene.render.resolution_y=640
cam_data.type="ORTHO"
def render(name,pos,target,width):
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("renishaw_invia_raman_"+name+".png"))
    bpy.ops.render.render(write_still=True)
fl_obj.hide_render = True
scene.render.film_transparent = True
render("front",(0,-3,0),(0,0,0),1.76)
fl_obj.hide_render = False
scene.render.film_transparent = False
render("closed",(-1.1,-3,.65),(-.035,0,0),1.86)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"renishaw_invia_raman.blend"),compress=True)
DOOR_PIVOT.rotation_euler.z=-HINGE_OPEN_RAD
render("open",(.7,-3,.85),(0.,0,0),1.87)
render("access",(-.18,-2,.15),(X,-.09,-.087),.83)
