"""Memmert UF55 SingleDISPLAY, closed envelope including the handle, in metres."""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "drying_oven"

for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (.585, .570, .784)
NORM_SCALE = 1.
Z_BOTTOM = -.392
CH_XC = 0.
SHELF_TOP = -.107
SAMPLE_PORT_1TO1 = Vector((0,-.018,SHELF_TOP))
HINGE_ORIGIN_1TO1 = Vector((.279,-.216,-.066))
HINGE_AXIS = (0.,0.,1.)
HINGE_OPEN_RAD = math.radians(100)  # proposed test pose, not a measured stop
HANDLE_CLOSED_1TO1 = Vector((-.196,-.2755,-.066))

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
scene.cycles.transparent_max_bounces = 8

scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

# Clean bright studio photography tone mapping tailored for brushed stainless steel
scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.68

world = bpy.data.worlds.new("MemmertStudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.60, 0.64, 0.70, 1.0)
bg.inputs[1].default_value = 0.72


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
    bump_scale: float = 260.0,
    anisotropic_bump: bool = False,
    embossed_stainless: bool = False,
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
        bsdf.inputs["Coat Roughness"].default_value = 0.08
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if embossed_stainless:
        # Memmert signature embossed/textured AISI 304 linen stainless steel micro-relief
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.inputs["Scale"].default_value = 280.0
        vor.inputs["Randomness"].default_value = 0.30
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 160.0
        noise.inputs["Detail"].default_value = 5.0
        mix = nt.nodes.new("ShaderNodeMath")
        mix.operation = "MULTIPLY_ADD"
        mix.inputs[1].default_value = 0.72
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.082
        bmp.inputs["Distance"].default_value = 0.00022
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], vor.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
        nt.links.new(vor.outputs["Distance"], mix.inputs[0])
        nt.links.new(noise.outputs["Fac"], mix.inputs[2])
        nt.links.new(mix.outputs["Value"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    elif bump_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (1.5, 16.0, 1.5)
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


# Authentic Memmert UF55 Textured Stainless & ControlCOCKPIT Palette
MAT_MEMMERT_TEXTURED_SS = make_material(
    "memmert_textured_stainless_304",
    (0.73, 0.76, 0.80),
    metallic=0.88,
    roughness=0.28,
    coat=0.05,
    embossed_stainless=True,
)
MAT_DOOR_BRUSHED_SS = make_material(
    "memmert_door_brushed_stainless",
    (0.78, 0.81, 0.85),
    metallic=0.91,
    roughness=0.24,
    coat=0.06,
    bump_strength=0.042,
    bump_scale=300.0,
    anisotropic_bump=True,
)
MAT_CHAMBER_SS = make_material(
    "electropolished_stainless_interior",
    (0.80, 0.83, 0.87),
    metallic=0.93,
    roughness=0.21,
    bump_strength=0.025,
    bump_scale=280.0,
    anisotropic_bump=True,
)
MAT_SHELF_SS = make_material(
    "stainless_grid",
    (0.71, 0.75, 0.79),
    metallic=0.90,
    roughness=0.25,
    bump_strength=0.028,
    bump_scale=280.0,
    anisotropic_bump=True,
)
MAT_CHROME = make_material(
    "polished_chrome_hardware",
    (0.92, 0.94, 0.96),
    metallic=0.98,
    roughness=0.09,
)
MAT_DARK_ANODIZED = make_material(
    "memmert_dark_anodized_trim",
    (0.15, 0.17, 0.20),
    metallic=0.52,
    roughness=0.34,
    coat=0.08,
    bump_strength=0.018,
    bump_scale=280.0,
)
MAT_PLINTH_CHARCOAL = make_material(
    "memmert_charcoal_plinth",
    (0.12, 0.14, 0.17),
    metallic=0.14,
    roughness=0.46,
    bump_strength=0.025,
)
MAT_DARK_RECESS = make_material(
    "dark_shadow_recess",
    (0.030, 0.036, 0.044),
    metallic=0.06,
    roughness=0.62,
)
MAT_COCKPIT_GLASS = make_material(
    "cockpit_black_glass",
    (0.036, 0.044, 0.058),
    metallic=0.05,
    roughness=0.20,
    coat=0.24,
)
MAT_TFT_SCREEN_BG = make_material(
    "singledisplay_tft_bg",
    (0.024, 0.060, 0.118),
    metallic=0.0,
    roughness=0.30,
    coat=0.04,
    emission_srgb=(0.030, 0.075, 0.150),
    emission_strength=0.72,
)
MAT_TEXT_WHITE = make_material("crisp_white_label", (0.95, 0.97, 0.99), metallic=0.02, roughness=0.26)
MAT_RUBBER = make_material("leveling_rubber_black", (0.06, 0.065, 0.075), metallic=0.0, roughness=0.78)
MAT_SILICONE_GASKET = make_material("hightemp_silicone_gasket", (0.18, 0.20, 0.23), metallic=0.0, roughness=0.56, bump_strength=0.015)
# ---------------------------------------------------------------------------
# Hierarchy & Clean Procedural Mesh Builders (Blender 5.3 Safe)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("MEMMERT_UF55_DRYING_OVEN", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Memmert UF55 Universal Forced-Convection Laboratory Drying Oven"
ROOT_OBJ["device_type"] = "drying_oven"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN_1TO1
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
    return (v - HINGE_ORIGIN_1TO1) if group == "door" else v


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
    bevel: float = 0.0014,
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
    verts: int = 32,
    bevel: float = 0.0006,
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
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, radius * 0.25, height * 0.28)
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


def make_hollow_ring(
    name: str,
    r_outer: float,
    r_inner: float,
    depth: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    segments: int = 40,
    bevel: float = 0.0005,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Watertight annular cylinder along local Z (rotate X=90 deg to face -Y)."""
    verts = []
    faces = []
    hz = depth * 0.5
    for z in (-hz, +hz):
        for r in (r_outer, r_inner):
            for i in range(segments):
                ang = 2.0 * math.pi * i / segments
                verts.append((r * math.cos(ang), r * math.sin(ang), z))
    n = segments
    for i in range(n):
        j = (i + 1) % n
        # bottom ring (-z): outer 0..n-1, inner n..2n-1
        faces.append((i, j, n + j, n + i))
        # top ring (+z): outer 2n..3n-1, inner 3n..4n-1
        faces.append((2 * n + j, 2 * n + i, 3 * n + i, 3 * n + j))
        # outer wall
        faces.append((j, i, 2 * n + i, 2 * n + j))
        # inner wall
        faces.append((n + i, n + j, 3 * n + j, 3 * n + i))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        add_bevel_and_wn(obj, min(bevel, (r_outer - r_inner) * 0.25, depth * 0.25), segments=2, angle_deg=35.0)
    return _register_part(obj, name, mat, group, role)


def make_hollow_frame(
    name: str,
    outer_w: float,
    outer_h: float,
    inner_x0: float,
    inner_x1: float,
    inner_z0: float,
    inner_z1: float,
    thickness: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    bevel: float = 0.0020,
    segments: int = 2,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Single watertight rectangular frame (X-Z plane, depth along Y) with exact aperture."""
    ox0, ox1 = -outer_w * 0.5, outer_w * 0.5
    oz0, oz1 = -outer_h * 0.5, outer_h * 0.5
    y0, y1 = -thickness * 0.5, thickness * 0.5

    outer_pts = [(ox0, oz0), (ox1, oz0), (ox1, oz1), (ox0, oz1)]
    inner_pts = [(inner_x0, inner_z0), (inner_x1, inner_z0), (inner_x1, inner_z1), (inner_x0, inner_z1)]

    verts = []
    for y in (y0, y1):
        for x, z in outer_pts:
            verts.append((x, y, z))
        for x, z in inner_pts:
            verts.append((x, y, z))

    faces = []
    for i in range(4):
        j = (i + 1) % 4
        faces.append((i, j, 4 + j, 4 + i))
        faces.append((8 + j, 8 + i, 12 + i, 12 + j))
        faces.append((j, i, 8 + i, 8 + j))
        faces.append((4 + i, 4 + j, 12 + j, 12 + i))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        add_bevel_and_wn(obj, bevel, segments=segments)
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    extrude: float = 0.00028,
    align_x: str = "CENTER",
    resolution_u: int = 2,
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.00004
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


# Current UF55 drawing and photograph define the envelope and orientation.
# Panel, door, rib and control positions are photo fits (see research file).
steel = MAT_MEMMERT_TEXTURED_SS
liner = MAT_CHAMBER_SS
black = MAT_PLINTH_CHARCOAL
seal = MAT_SILICONE_GASKET
white = MAT_TEXT_WHITE
front = (math.pi/2,0,0)
red = make_material("red_wordmark", (.91,.085,.10), roughness=.35)
tile = make_material("tft_tile", (.16,.18,.20), roughness=.39)
collision_boxes = []
control_faces = {}
BUTTONS_1TO1 = {}
control_types = {}


def block(name,bounds,mat,bevel=.002,contact=True):
    x0,x1,y0,y1,z0,z1 = bounds
    assert min(x1-x0,y1-y0,z1-z0)>0
    if contact:
        collision_boxes.append(make_cbox(name,*bounds))
    return make_box(name,(x1-x0,y1-y0,z1-z0),((x1+x0)/2,(y1+y0)/2,(z1+z0)/2),
                    mat,bevel,segments=4)


# Cabinet, insulated opening and formed liner. Dimensions follow the manufacturer's
# W x D x H convention here, with the full closed assembly centered at the origin.
block("base",(-.285,.285,-.212,.268,-.386,-.359),black)
for x in (-.246,.246):
    for y in (-.153,.212):
        block("foot_%s_%s"%(x,y),(x-.029,x+.029,y-.042,y+.042,-.392,-.381),MAT_RUBBER)
for sign in (-1,1):
    a,b = sorted([sign*.2925,sign*.202])
    block("cabinet_%s"%sign,(a,b,-.170,.285,-.359,.224),steel)
    a,b = sorted([sign*.202,sign*.200])
    block("liner_%s"%sign,(a,b,-.170,.160,-.266,.134),liner,bevel=.0006,contact=False)
    collision_boxes.append(make_cbox("liner_side_%s"%sign,
        *sorted([sign*.210,sign*.200]),-.170,.160,-.266,.134))
block("floor",(-.202,.202,-.170,.285,-.359,-.266),steel)
block("ceiling",(-.202,.202,-.170,.285,.134,.224),steel)
block("rear",(-.202,.202,.160,.285,-.266,.134),liner)
block("controller",(-.2925,.2925,-.196,.285,.225,.390),steel)
block("lid",(-.2925,.2925,-.196,.285,.390,.392),steel,.0006,False)
make_hollow_frame("flange",.572,.568,-.2,.2,-.2,.2,.003,(0,-.1715,-.066),steel,.001)
make_hollow_frame("door_seal",.430,.430,-.2,.2,-.2,.2,.007,(0,-.1765,-.066),seal,.002)
# Four grid levels (D33363 p.14), one supplied grid on the second level.
for sign in (-1,1):
    for i in range(4):
        x = sign*.194
        z = SHELF_TOP-.018+(i-1)*.087
        block("support_%s_%s"%(sign,i),(x-.006,x+.006,-.142,.135,z-.008,z+.008),liner,.005)
for x in range(-165,166,33):
    make_box("floor_rib",(.014,.275,.006),(x*.001,-.002,-.263),liner,.0029,4)

# Central fan cover occupies the rear 39 mm. A single contact surface suffices.
block("fan_guard",(-.077,.077,.121,.160,-.215,.084),liner,.007)
for idx in range(-7,8):
    w = .116*math.sqrt(1-(idx/7.5)**2)
    for sign in (-1,1):
        make_box("vent",(.48*w,.0003,.003),(sign*w*.252,.1209,-.066+idx*.007),
                 MAT_DARK_RECESS,.0001)
for x in (-.060,.060):
    for z in (-.196,.065):
        make_cylinder("fastener",.003,.001,(x,.1207,z),MAT_CHROME,rot=front)

# Grid carries broad rigid objects. Collision deck is the support envelope,
# unsuitable for narrow objects that fit between the individual wires.
for x in (-.192,.192):
    make_cylinder("grid_runner",.003,.263,(x,-.018,SHELF_TOP-.007),MAT_SHELF_SS,rot=front)
for y in (-.147,-.021,.111):
    make_cylinder("crossbar",.003,.384,(0,y,SHELF_TOP-.007),MAT_SHELF_SS,rot=(0,math.pi/2,0))
for i in range(-16,17):
    make_cylinder("grid_wire",.002,.258,(i*.0117,-.018,SHELF_TOP-.002),MAT_SHELF_SS,
                  verts=12,bevel=.00025,rot=front)
collision_boxes.append(make_cbox("drying_oven_shelf_deck",-.195,.195,-.150,.114,SHELF_TOP-.010,SHELF_TOP))

# SingleDISPLAY, four capacitive brackets outside one TFT, one MENU key.
# D33363 figs. 2, 12 and 15. Text in the display is illustrative only.
block("cockpit",(-.231,.231,-.206,-.196,.270,.386),MAT_DARK_ANODIZED,.004)
make_box("black_fascia",(.458,.001,.111),(0,-.2065,.329),MAT_COCKPIT_GLASS,.0004)
make_box("single_tft",(.100,.0004,.059),(-.124,-.2072,.346),MAT_TFT_SCREEN_BG,.0001)
make_text_mesh("variant","UF 55",(-.181,-.2072,.293),.012,white)
make_text_mesh("brand","memmert",(.169,-.2072,.298),.020,red)
for x,z,title,readout in ((-.1485,.360,"TEMP","160 C"),(-.0995,.360,"FAN","20 %"),
                          (-.1485,.332,"TIMER","04:30"),(-.0995,.332,"FLAP","40 %")):
    make_box("display_"+title,(.047,.0003,.026),(x,-.20755,z),tile,.0001)
    make_text_mesh("field_"+title,title,(x,-.2078,z+.007),.005,white,extrude=.0001)
    make_text_mesh("example_"+title,readout,(x,-.2078,z-.0035),.011,white,extrude=.0001)


def panel_key(name, x, z, width, height, kind):
    BUTTONS_1TO1[name] = Vector((x,-.2075,z))
    control_faces[name] = dict(width_m=width,height_m=height,depth_m=.001)
    control_types[name] = kind


for key,x,z,sign in (("TEMP",-.187,.360,-1),("TIMER",-.187,.332,-1),
                     ("FAN",-.061,.360,1),("FLAP",-.061,.332,1)):
    panel_key(key,x,z,.015,.024,"capacitive")
    make_box(key+"_spine",(.001,.0005,.024),(x+sign*.007,-.20725,z),white,.0002)
    for delta in (-.0115,.0115):
        make_box(key+"_bar",(.015,.0005,.001),(x,-.20725,z+delta),white,.0002)
panel_key("MENU",0,.366,.031,.014,"capacitive")
make_hollow_frame("menu_outline",.031,.014,-.014,.014,-.006,.006,.0005,
                  (0,-.20725,.366),white,.0001)
make_text_mesh("menu_label","MENU",(0,-.20735,.366),.006,white,extrude=.00015)
panel_key("POWER",-.179,.276,.038,.011,"on_off_switch")
make_box("power_switch",(.038,.0015,.011),(-.179,-.20675,.276),MAT_DARK_RECESS,.0005)
make_text_mesh("switch_legend","ON    O    OFF",(-.179,-.20755,.276),.0058,white,extrude=.0001)
# The outer ring turns, the central key confirms. Do not invent duplicate controls.
make_cylinder("dial_base",.029,.009,(0,-.206,.281),black,rot=front)
make_hollow_ring("turn_control",.024,.018,.014,(0,-.217,.281),MAT_CHROME,bevel=.001)
make_cylinder("confirm",.0175,.016,(0,-.218,.281),MAT_DARK_ANODIZED,rot=front,role="push_key")
BUTTONS_1TO1["CONFIRM"] = Vector((0,-.226,.281))
control_faces["CONFIRM"] = dict(radius_m=.0175,depth_m=.016)
control_types["CONFIRM"] = "turn_control_center_key"

# D33363 fig. 13 shows a rightward handle swing before the door opens.
make_box("door",(.575,.048,.574),(0,-.205,-.066),MAT_DOOR_BRUSHED_SS,
         bevel=.003,segments=5,group="door")
make_box("inner_skin",(.436,.001,.436),(0,-.1805,-.066),liner,.0004,group="door")
for z in (-.337,.205):
    make_box("lock_plate",(.128,.010,.031),(-.220,-.234,z),black,.002,group="door")
    make_box("lever_arm",(.030,.045,.032),(-.196,-.260,z),black,.004,group="door",role="handle")
    make_cylinder("pivot",.009,.038,(.279,-.216,z),MAT_CHROME,group="door")
make_box("grip",(.029,.019,.518),HANDLE_CLOSED_1TO1,MAT_DOOR_BRUSHED_SS,
         bevel=.005,segments=6,group="door",role="handle")


# 6A. Export compact GLB of instrument only (CLOSED pose, before studio lights/floor!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "memmert_uf55_drying_oven.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 6B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Exact Hinge-Local Origin!)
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
        mats_list = [m.name if m else "memmert_textured_stainless_304" for m in mesh.materials] or ["memmert_textured_stainless_304"]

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


    submeshes: list[dict] = []
    for idx, (mname, b) in enumerate(sorted(buckets.items())):
        if not b["faces"]:
            continue
        fn = f"{prefix}_m{idx:02d}.obj"
        fpath = out_dir / fn
        lines = [f"# Memmert UF55 Drying Oven {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.77, 0.80, 0.83, 1.0], "specular": 0.75, "shininess": 0.70})
        submeshes.append({
            "obj": f"drying_oven/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


static_subs, s_min, s_max = _export_group_objs(
    STATIC_PARTS, "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
# Keep both groups hinge-local for existing closed-door mesh consumers.
door_subs = []
d_min, d_max = Vector((1.,)*3), Vector((-1.,)*3)
for prefix, moving in (("door", False), ("grip", True)):
    parts = [o for o in DOOR_PARTS if (o["role"] == "handle") == moving]
    subs, low, high = _export_group_objs(parts, prefix, HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR)
    door_subs.extend(subs)
    for i in range(3):
        d_min[i], d_max[i] = min(d_min[i], low[i]), max(d_max[i], high[i])

# Verify full combined 1:1 and normalized bounds in closed pose
hinge_norm = HINGE_ORIGIN_1TO1 * NORM_SCALE
comb_min = Vector((min(s_min.x, d_min.x + hinge_norm.x), min(s_min.y, d_min.y + hinge_norm.y), min(s_min.z, d_min.z + hinge_norm.z)))
comb_max = Vector((max(s_max.x, d_max.x + hinge_norm.x), max(s_max.y, d_max.y + hinge_norm.y), max(s_max.z, d_max.z + hinge_norm.z)))
comb_ext = comb_max - comb_min
print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door hinge-local min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")
print(f"[BOUNDS] Combined closed normalized ext={tuple(round(x, 5) for x in comb_ext)} vs NORM_SIZE={tuple(round(x, 5) for x in NORM_SIZE)}")


assert max(abs(comb_ext[i]-TARGET_SIZE[i]) for i in range(3)) < 1e-5
sample_port_norm = norm_pt(SAMPLE_PORT_1TO1)


def export_operation_model():
    """Exterior of an unlocked UF55, including lateral grip rotation."""
    def vec(v):
        return " ".join(f"{n:.9g}" for n in v)

    def box(parent, name, pos, half):
        ET.SubElement(parent, "geom", name=name, type="box", pos=vec(pos), size=vec(half),
                      rgba="0 0 0 0", group="3", mass="0", friction=".55 .005 .0001",
                      solref=".003 1", solimp=".98 .99 .0001")

    def site(body, name, pos):
        ET.SubElement(body, "site", name=name, pos=vec(pos), size=".002", rgba="0 0 0 0")

    model = ET.Element("mujoco", model="Memmert_UF55")
    ET.SubElement(model, "compiler", angle="radian")
    ET.SubElement(model, "option", timestep=".0002", integrator="implicitfast")
    assets = ET.SubElement(model, "asset")
    world = ET.SubElement(model, "worldbody")
    oven = ET.SubElement(world, "body", name="cabinet")
    for cb in collision_boxes:
        box(oven, cb["name"], cb["pos"], cb["half_size"])
    site(oven, "shelf_support", sample_port_norm)
    site(oven, "mouth", (0., -.180, -.066))
    door = ET.SubElement(oven, "body", name="door", pos=vec(hinge_norm))
    ET.SubElement(door, "joint", name="door_angle", type="hinge", axis="0 0 1",
                  range=vec((0., HINGE_OPEN_RAD)), damping=".8", frictionloss=".35", solreflimit=".003 1")
    ET.SubElement(door, "inertial", pos="-.279 .011 0", mass="7", diaginertia=".194 .195 .385")
    box(door, "outer_door", (-.279,.011,0), (.2875,.024,.287))
    box(door, "inner_skin", (-.279,.0355,0), (.218,.0005,.218))
    grip = ET.SubElement(door, "body", name="handle")
    ET.SubElement(grip, "joint", name="handle_angle", type="hinge", axis="0 0 1",
                  pos="-.475 -.0215 0", range="0 .70", damping=".025", frictionloss=".09",
                  solreflimit=".003 1")
    center = HANDLE_CLOSED_1TO1 - hinge_norm
    ET.SubElement(grip, "inertial", pos=vec(center), mass=".45", diaginertia=".011 .011 .00008")
    box(grip, "grip_bar", center, (.0145,.0095,.259))
    for end, z in (("bottom", -.271), ("top", .271)):
        box(door, end+"_lock_plate", (-.499,-.018,z), (.064,.005,.0155))
        box(grip, end+"_lever", (-.475,-.044,z), (.015,.0225,.016))
    site(grip, "grasp", center)
    for part in static_subs + door_subs:
        path = Path(part["obj"])
        body = {"static": oven, "door": door, "grip": grip}[path.stem.split("_")[0]]
        ET.SubElement(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
        ET.SubElement(body, "geom", type="mesh", mesh=path.stem, rgba=vec(part["rgba"]),
                      contype="0", conaffinity="0", mass="0", group="2")
    sensors = ET.SubElement(model, "sensor")
    for j in ("door_angle", "handle_angle"):
        ET.SubElement(sensors, "jointpos", name=j+"_rad", joint=j)
    path = HUB_EXPORT_DIR / "drying_oven.xml"
    ET.indent(model)
    ET.ElementTree(model).write(path, encoding="utf-8")
    return dict(mjcf=path.name, lid_joint="door_angle", handle_joint="handle_angle",
                handle_site="grasp", support_site="shelf_support", mouth_site="mouth",
                state="Unlocked. Handle swing is independent of the door. Fixed grid for broad specimens.")


articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "drying_oven",
    "commercial_model": "Memmert UF55 Universal Forced-Convection Laboratory Drying Oven",
    "manual_source": "assets/memmert_uf55_drying_oven_v1/equipment_research.json",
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
        "range_status": "estimated test pose",
        "prerequisite": "swing handle to the right per D33363 fig. 13, latch disengagement assumed",
        "entry_side": "front",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN_1TO1),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED_1TO1),
        "submeshes": door_subs,
    },
    "sample_port_local_m": sample_port_norm,
    "buttons_local_m": {k: norm_pt(v) for k, v in BUTTONS_1TO1.items()},
    "control_outward_normal": [0., -1., 0.],
    "control_faces": control_faces,
    "control_types": control_types,
    "rotary_control": {"center_key": "CONFIRM", "ring_outer_radius_m": .024,
                       "ring_inner_radius_m": .018, "rotation_modeled": False},
    "cabinet_size_m": [.585,.514,.784],
    "handle_projection_m": .056,
    "chamber_size_m": [.4,.33,.4],
    "fan_obstruction_m": .039,
    "collision_boxes_local": collision_boxes,
    "operation_model": export_operation_model(),
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 7. BRIGHT STUDIO CYCLORAMA & 3 CYCLES QA RENDERS (960x720)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.64, 0.68, 0.73), metallic=0.02, roughness=0.52)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((40.0, 40.0, 0.02)), verts=bm_fl.verts)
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


# Balanced bright wraparound studio softboxes crafted for brushed/embossed stainless steel
add_area_light("KeySoftboxFrontLeft", (-1.65, -1.65, 1.55), (-0.05, -0.02, 0.02), energy=205.0, size=1.95, color=(1.0, 0.995, 0.985))
add_area_light("RimSoftboxFrontRight", (1.85, -0.55, 1.45), (0.02, -0.02, 0.04), energy=180.0, size=1.65, color=(0.95, 0.98, 1.0))
add_area_light("OverheadSoftbox", (0.0, 0.15, 2.35), (0.0, 0.0, 0.0), energy=110.0, size=1.80, color=(0.98, 0.99, 1.0))
add_area_light("FillSoftboxRear", (-1.05, 1.75, 1.30), (0.0, 0.0, 0.02), energy=115.0, size=1.65, color=(0.93, 0.97, 1.0))
# Clean subtle off-axis chamber interior fill so ribbed stainless walls, turbine fan & shelves gleam without blowing out rear baffle!
add_area_light("ChamberInteriorFill", (-0.36, -1.25, 0.12), (CH_XC, +0.08, -0.02), energy=18.0, size=0.50, color=(1.0, 0.992, 0.978))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 52.0
cam_data.clip_start = 0.03
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


def render_view(filepath: Path, cam_pos: tuple[float, float, float], cam_tgt: tuple[float, float, float], lens: float = 52.0) -> None:
    cam_data.lens = lens
    p = Vector(cam_pos)
    t = Vector(cam_tgt)
    cam_obj.location = p
    cam_obj.rotation_euler = (t - p).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(filepath)
    bpy.ops.render.render(write_still=True)
    print(f"[RENDER] Saved: {filepath}")


# Save compact compressed .blend in CLOSED pose
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "memmert_uf55_drying_oven.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")


render_view(EVIDENCE_DIR / "hero_closed.png",(-.83,-2.02,.178),(0,-.024,0),59)
render_view(EVIDENCE_DIR / "controls.png",(0,-.864,.328),(0,-.196,.328),48)
DOOR_PIVOT.rotation_euler = (0.,0.,HINGE_OPEN_RAD)
bpy.context.view_layer.update()
render_view(EVIDENCE_DIR / "hero_open.png",(-.88,-2.28,.535),(.110,-.238,-.009),52)
DOOR_PIVOT.rotation_euler = (0.,0.,0.)
if (ASSET_ROOT / "references" / "product.png").exists():
    (EVIDENCE_DIR / "comparison.html").write_text("""<!doctype html>
<meta charset="utf-8"><title>Memmert UF55 SingleDISPLAY</title>
<style>body{font:18px system-ui;color:#27313e;margin:2em}main{display:grid;grid-template-columns:1fr 1fr;gap:1em}
img{display:block;width:100%;aspect-ratio:4/3;object-fit:contain;background:#eee;margin:10px 0}</style>
<h1>Memmert UF55 SingleDISPLAY</h1>
<main><div><a href="https://www.memmert.com/en/products/heating-drying-ovens/universal-oven/uf55-2">
Memmert product image</a><img src="../references/product.png"></div>
<div>Reconstruction with door closed<img src="hero_closed.png"></div>
<div>100° test pose with one grid<img src="hero_open.png"></div>
<div>Single display with illustrative readings<img src="controls.png"></div></main>
<a href="https://www.memmertusa.com/Content/files/Manuals/BA-UI-EN-D33363.pdf#page=27">
Operating manual, Fig. 15</a> · Door unlock and rotary adjustment remain untested.
""", encoding="utf-8")
print("UF55_BUILD_COMPLETE")
