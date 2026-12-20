"""Agilent 6470B LC/TQ with an AJS source, no integrated autosampler.
Dimensions follow a documented interpretation of conflicting axis labels.
Passive service hinge, latch already released. No ion optics or fluid model.
"""
from __future__ import annotations
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "lc_ms"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


Z_BOTTOM=-.2375
NORM_SCALE=1.
OPEN=math.radians(98.)
Y,Z=-.207,.0975
HINGES={"source":(-.347,Y+.090,Z)}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 24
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
scene.view_settings.exposure = -2.33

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
ROOT_OBJ = bpy.data.objects.new("AGILENT_6470B", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Agilent 6470B Triple Quadrupole LC/MS with AJS"
ROOT_OBJ["device_type"] = "lc_ms"


groups={}
for name in ["body","source","mount"]:
    groups[name]=bpy.data.objects.new(name,None)
    groups[name].parent=ROOT_OBJ
    scene.collection.objects.link(groups[name])
    groups[name].location=HINGES.get(name,(0,0,0))
parts={name:[] for name in groups}
contacts={name:[] for name in groups}



def set_pose(degrees):
    groups["source"].rotation_euler.z=-math.radians(degrees)
    bpy.context.view_layer.update()


def _register_part(obj,name,mat,group="static",role="structural"):
    obj.name=name
    if len(obj.data.materials)==0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0]=mat
    obj["role"]=role
    obj["part_group"]=group
    obj.parent=groups[group]
    parts[group].append(obj)
    return obj


def _to_group_loc(pos,group):
    return Vector(pos)-Vector(HINGES.get(group,(0,0,0)))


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



def make_ring(
    name: str,
    r_in: float,
    r_out: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    segs: int = 40,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.0006,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    verts = []
    faces = []
    hh = height * 0.5
    for z, r in ((-hh, r_out), (+hh, r_out), (-hh, r_in), (+hh, r_in)):
        for i in range(segs):
            ang = 2.0 * math.pi * i / segs
            verts.append((r * math.cos(ang), r * math.sin(ang), z))
    for i in range(segs):
        j = (i + 1) % segs
        faces.append((i, j, segs + j, segs + i))
        faces.append((2 * segs + j, 2 * segs + i, 3 * segs + i, 3 * segs + j))
        faces.append((segs + i, segs + j, 3 * segs + j, 3 * segs + i))
        faces.append((j, i, 2 * segs + i, 2 * segs + j))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, (r_out - r_in) * 0.22, height * 0.22)
        if b > 1e-5:
            bev = obj.modifiers.new("Bevel", "BEVEL")
            bev.width = b
            bev.segments = 2
            bev.limit_method = "ANGLE"
            bev.angle_limit = math.radians(38.0)
            bev.use_clamp_overlap = True
    return _register_part(obj, name, mat, group, role)




def make_cbox(name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> dict:
    return {
        "name": name,
        "pos": [
            round((x0 + x1) * 0.5 * NORM_SCALE, 6),
            round((y0 + y1) * 0.5 * NORM_SCALE, 6),
            round((z0 + z1) * 0.5 * NORM_SCALE, 6),
        ],
        "half_size": [
            round((x1 - x0) * 0.5 * NORM_SCALE, 6),
            round((y1 - y0) * 0.5 * NORM_SCALE, 6),
            round((z1 - z0) * 0.5 * NORM_SCALE, 6),
        ],
    }




ivory=make_material("porcelain",(.89,.90,.91),roughness=.45)
stone=make_material("side",(.74,.75,.77),roughness=.51)
dark=make_material("graphite",(.17,.19,.23),roughness=.48)
black=make_material("black",(.06,.08,.108),roughness=.55)
steel=make_material("steel",(.69,.71,.74),metallic=.72,roughness=.34)
blue=make_material("mark",(.11,.48,.74),roughness=.47)
green=make_material("status",(.59,.76,.22),roughness=.36)
power=make_material("power_switch",(.51,.56,.58),roughness=.39)
smoke=make_material("tuning_window",(.083,.101,.175),roughness=.27,alpha=.42)
glass=make_material("bottle_glass",(.72,.81,.88),roughness=.23,alpha=.44)
for material in (smoke,glass):
    material.surface_render_method="BLENDED"
    material.diffuse_color=(*material.diffuse_color[:3],MAT_META[material.name]["rgba"][3])
box,cyl,label=make_box,make_cylinder,make_text_mesh
F=(math.pi/2,0,0)


def shell(group,name,lo,hi,mat,b=.0015,contact=True):
    a=Vector(lo)
    bmax=Vector(hi)
    obj=box(name,bmax-a,(a+bmax)/2,mat,b,4,group=group)
    if contact:
        a=_to_group_loc(a,group)
        bmax=_to_group_loc(bmax,group)
        contacts[group].append(make_cbox(name,a.x,bmax.x,a.y,bmax.y,a.z,bmax.z))
    return obj



carbon=make_material("panel",(.304,.307,.325),roughness=.46)
coal=make_material("baffle",(.245,.246,.26),roughness=.5)
brass=make_material("brass",(.75,.64,.44),metallic=.72,roughness=.32)
S=(0,math.pi/2,0)
body="body"
# White case and asymmetric offset dark front, 5991-5872EN cover and p.3.
shell(body,"case",(-.305,-.341,-.232),(.420,.3865,.230),ivory,.006)
shell(body,"lid",(-.303,-.367,.230),(.418,.384,.2375),ivory,.003)
shell(body,"plinth",(-.305,-.381,-.232),(.42,-.337,-.190),ivory,.003)
for x in (-.256,.369):
    for y in (-.326,.331):
        cyl("pad",.022,.0055,(x,y,-.23475),black,group=body)
shell(body,"white_front",(-.018,-.380,-.191),(.420,-.340,.234),ivory,.003)
shell(body,"front_cover",(-.018,-.385,-.011),(.384,-.380,.135),ivory,.002)
box("cover_join",(.401,.0005,.001),(.183,-.385,.062),stone,group=body)
shell(body,"upper_panel",(-.305,-.3858,.0),(-.018,-.341,.236),carbon,.003)
shell(body,"lower_panel",(-.150,-.3865,-.194),(-.018,-.341,0),carbon,.003)
shell(body,"lower_border",(-.305,-.3865,-.194),(-.150,-.341,-.172),carbon,.003)
shell(body,"spine",(-.305,-.3865,-.172),(-.289,-.341,.001),carbon)
shell(body,"tuning_cover",(-.289,-.384,-.172),(-.153,-.380,.0),smoke)
box("recess",(.132,.001,.170),(-.221,-.3415,-.086),black,group=body)
# The bottle behind the cover is a tuning mix reference, not a sample port.
cyl("tuning_mix",.017,.093,(-.223,-.361,-.111),glass,44,.002,group=body)
cyl("shoulder",.017,.011,(-.223,-.361,-.059),glass,radius2=.009,group=body)
cyl("stopper",.010,.013,(-.223,-.361,-.047),black,group=body)
label("tuning_id","Tuning Mix",(-.223,-.3843,-.034),.0055,stone,group=body,extrude=.00006)
box("brand_plate",(.070,.0004,.020),(-.266,-.38607,.205),blue,group=body)
label("brand","Agilent",(-.257,-.38635,.205),.009,ivory,group=body,extrude=.00005)
for j in range(8):
    box("mark",(.00038,.00025,.014),(-.285,-.38635,.205),ivory,rot=(0,j*math.pi/8,0),group=body)
label("model","6470 LC/TQ",(-.205,-.38632,.205),.006,ivory,extrude=.00005,group=body)
box("status_bar",(.039,.002,.006),(.398,-.380,.205),green,.0007,group=body,role="indicator")
box("serial_label",(.059,.0008,.011),(.377,-.380,-.218),stone,group=body)
box("power_surround",(.026,.002,.013),(-.272,-.382,-.214),stone,group=body)
shell(body,"power",(-.282,-.385,-.218),(-.262,-.383,-.210),power,.0006)
box("power_light",(.004,.0002,.001),(-.272,-.38495,-.212),green,group=body,role="indicator")
for i in range(25):
    box("lower_louvre",(.0006,.555,.0025),(-.3049,-.021,-.151+i*.006),stone,.0003,group=body)
for i in range(25):
    box("upper_louvre",(.0006,.343,.0025),(-.3049,.109,.004+i*.007),stone,.0003,group=body)
make_ring("lower_connector",.012,.019,.040,(-.325,-.256,-.168),steel,rot=S,group=body)
make_ring("flange",.012,.024,.005,(-.344,-.256,-.168),steel,rot=S,group=body)

# Fixed mount and sealed circular service face. No internal spectrometer parts.
g="mount"
shell(g,"source_mount",(-.324,Y-.088,Z-.088),(-.305,Y+.088,Z+.088),ivory,.005)
cyl("housing",.088,.020,(-.334,Y,Z),ivory,72,.003,rot=S,group=g)
cyl("fixed_face",.076,.002,(-.345,Y,Z),black,68,rot=S,group=g)
make_ring("gasket",.065,.069,.002,(-.346,Y,Z),dark,60,rot=S,group=g)
make_ring("inner_bezel",.022,.033,.002,(-.346,Y,Z),steel,56,rot=S,group=g)
cyl("service_blank",.022,.002,(-.346,Y,Z),coal,44,rot=S,group=g)
contacts[g].append(make_cbox("closed_face",-.347,-.324,Y-.088,Y+.088,Z-.088,Z+.088))
for dz in (-.035,.035):
    cyl("hinge_pin",.003,.024,(-.347,Y+.087,Z+dz),steel,group=g)
    box("hinge_anchor",(.021,.013,.023),(-.3365,Y+.082,Z+dz),steel,group=g)
cyl("drain_stub",.014,.052,(-.325,Y,-.015),stone,group=g)
# The AJS end view has a dark vertical rib and a short bank of vents (brochure p.5).
g="source"
for dz in (-.035,.035):
    box("hinge_link",(.016,.018,.019),(-.355,Y+.080,Z+dz),coal,group=g)
cyl("source_shell",.090,.060,(-.380,Y,Z),ivory,80,.005,rot=S,group=g)
cyl("inner_plate",.077,.003,(-.349,Y,Z),black,64,rot=S,group=g)
make_ring("inner_seal",.052,.059,.001,(-.3475,Y,Z),coal,64,rot=S,group=g)
cyl("source_end",.086,.004,(-.411,Y,Z),ivory,72,.001,rot=S,group=g)
shell(g,"top_housing",(-.416,Y-.039,.165),(-.352,Y+.039,.2375),ivory,.007)
shell(g,"vertical_rib",(-.420,Y-.029,.026),(-.410,Y+.029,.227),carbon,.004)
for i in range(10):
    box("slot",(.001,.053,.003),(-.4195,Y,.177+i*.005),black,.0003,group=g)
    box("side_slot",(.034,.001,.003),(-.393,Y-.039,.177+i*.005),dark,.0004,group=g)
for dy in (-.011,.011):
    cyl("fastener",.003,.001,(-.4195,Y+dy,.040),steel,rot=S,group=g)
# Concentric strips bound the curved side more closely than one large box.
for j in range(-4,5):
    offset=.020*j
    reach=math.sqrt(.09**2-max(0,abs(offset)-.010)**2)
    a,b=Vector((-.413,Y-reach,Z+offset-.010))-groups[g].location,Vector((-.347,Y+reach,Z+offset+.010))-groups[g].location
    contacts[g].append(make_cbox(f"shell{j}",a.x,b.x,a.y,b.y,a.z,b.z))
shell(g,"latch",(-.389,Y-.090,Z-.014),(-.349,Y-.080,Z+.014),steel,.002)
box("release",(.029,.002,.007),(-.369,Y-.089,Z),black,group=g)
cyl("inspection_port",.013,.014,(-.378,Y-.078,Z+.047),black,36,rot=F,group=g)
make_ring("inspection_rim",.011,.014,.004,(-.378,Y-.084,Z+.047),steel,48,rot=F,group=g)
# The LC sample line is distinct from the service face. Connector location estimated.

set_pose(0)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "agilent_6470_lcms.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 8B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Pivot Coordinates)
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
        mats_list = [m.name if m else "anodized" for m in mesh.materials] or ["anodized"]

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
        lines = [f"# Agilent 6470B Triple Quadrupole LC/MS with AJS {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"lc_ms/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax



submeshes={}
for name,objs in parts.items():
    submeshes[name],lo,hi=_export_group_objs(objs,name,Vector(HINGES.get(name,(0,0,0))),1.,HUB_EXPORT_DIR)

def export_operation_model():
    """Swing the unloaded AJS chamber about the service hinge."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="lc_ms")
    add(model,"compiler",angle="radian")
    add(model,"option",timestep=".0002",cone="elliptic",integrator="implicitfast")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    frame = add(world,"body",name="chassis")
    style = dict(group="3",rgba="0 0 0 0",friction=".45 .0003 .00001",solref=".002 1")
    def visual(body,items):
        for item in items:
            obj = Path(item["obj"])
            add(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=obj.stem,group="2",density="0",
                contype="0",conaffinity="0",rgba=vec(item["rgba"]))

    def site(body,name,pos):
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")

    def box_contacts(body,items):
        for b in items:
            add(body,"geom",name=b["name"],type="box",pos=vec(b["pos"]),
                size=vec(b["half_size"]),**style)

    source = add(world,"body",name="source",pos=vec(HINGES["source"]))
    add(source,"joint",type="hinge",name="service_hinge",axis="0 0 -1",limited="true",
        range=vec((0,OPEN)),damping=".065",frictionloss=".035",solreflimit=".002 1")
    # Approximate inertia of the shell about its centre. The latch is already released.
    add(source,"inertial",mass="1.2",pos="-.036 -.09 .012",diaginertia=".0056 .0036 .0029")
    for key in ("body","mount"):
        visual(frame,submeshes[key])
        box_contacts(frame,contacts[key])
    visual(source,submeshes["source"])
    box_contacts(source,[b for b in contacts["source"] if not b["name"].startswith("shell")])
    add(source,"geom",name="shell",type="cylinder",fromto="-.066 -.090 0 -.003 -.090 0",size=".09",**style)
    add(source,"geom",name="inner_plate",type="cylinder",fromto="-.003 -.090 0 0 -.090 0",size=".077",**style)
    add(source,"geom",name="port_rim",type="cylinder",fromto="-.031 -.176 .047 -.031 -.163 .047",size=".014",**style)
    site(source,"latch_edge",(-.022,-.180,0))
    site(frame,"service_face",(-.347,Y,Z))
    ET.indent(model)
    ET.ElementTree(model).write(HUB_EXPORT_DIR/"lc_ms.xml",encoding="utf-8")
    return dict(mjcf="lc_ms.xml",source_joint="service_hinge",grip_site="latch_edge",
                access_site="service_face",controls={},
                scope="Cold, disconnected AJS spray chamber, already unlatched. Service access only.")

contract={
    "schema":"sciencegym.lc_ms.v2",
    "device_type":"lc_ms",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "manual_source":"assets/agilent_6470_lcms_v1/equipment_research.json",
    "real_dimensions_m":[.84,.773,.475],"normalized_size_m":[.84,.773,.475],
    "interpreted_dimensions_m":[.84,.773,.475],
    "dimension_scope":"Closed 6470B with AJS. Catalog axis labels conflict with product photograph. B model drawing needed.",
    "front_axis":[0,-1,0],"up_axis":[0,0,1],
    "bottom_z_local_m":Z_BOTTOM,
    "submeshes_by_group":dict(submeshes,housing=submeshes["body"]),
    "collision_boxes_by_group_local":contacts,
    "buttons_local_m":{"power":[-.272,-.385,-.214]},
    "control_outward_normal":[0,-1,0],
    "service_hinge":{"origin_m":HINGES["source"],"axis":[0,0,-1],"open_rad":OPEN,
                     "latch_surface_closed_m":[-.369,round(Y-.09,5),Z],
                     "service_face_m":[-.347,Y,Z]},
    "sample_interface":"External LC tubing to nebulizer. No vial port or autosampler in the MS.",
    "static_submeshes":submeshes["body"]+submeshes["mount"],
    "sample_port_local_m":None,"operation_model":export_operation_model(),
}
(HUB_EXPORT_DIR/"articulation.json").write_text(json.dumps(contract,indent=2)+"\n",encoding="utf8")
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



scene.render.resolution_x=900
scene.render.resolution_y=900
cam_data.type="ORTHO"
def render(name,pos,target,width):
    if "--skip-render" in sys.argv:
        return
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("agilent_6470_lcms_"+name+".png"))
    bpy.ops.render.render(write_still=True)



fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(0,-3,0),(0,0,0),.946)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-1.77,-3,.44),(0,0,0),1.24)
render("source",(-2,Y,Z),(-.356,Y,Z+.023),.319)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"agilent_6470_lcms.blend"),compress=True)
set_pose(98.)
render("open",(-1.75,-1.3,.331),(-.389,-.191,.111),.435)
