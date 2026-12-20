"""BINDER VD 23 E3.1, standard RD4, metric manufacturer envelope."""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "vacuum_oven"

for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (.523, .596, .720)
NORM_SCALE = 1.
Z_BOTTOM = -.360
SAMPLE_PORT_1TO1 = Vector((0,-.021,-.096))
HINGE_ORIGIN_1TO1 = Vector((.241,-.2095,-.0905))
HINGE_AXIS = (0.,0.,1.)
HINGE_OPEN_RAD = math.radians(110)
HANDLE_CLOSED_1TO1 = Vector((-.231,-.2885,-.105))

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

# Clean bright laboratory product photography tone mapping
scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.82

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.50, 0.54, 0.60, 1.0)
bg.inputs[1].default_value = 0.56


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
    bump_scale: float = 260.0,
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
        bsdf.inputs["Coat Roughness"].default_value = 0.10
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
            mp.inputs["Scale"].default_value = (1.0, 12.0, 1.0)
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


def make_safety_glass(name: str, alpha: float = 0.14) -> bpy.types.Material:
    """Tempered shatterproof safety-glass pane: clean Principled BSDF alpha blend
    with dark cool optical tint so reflections stay crisp without milky haze in Cycles & GLB."""
    mat = bpy.data.materials.new(name=name)
    srgb = (0.16, 0.24, 0.30)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha)
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.05
    bsdf.inputs["Roughness"].default_value = 0.03
    bsdf.inputs["IOR"].default_value = 1.52
    bsdf.inputs["Alpha"].default_value = alpha
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.92
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.72
        bsdf.inputs["Coat Roughness"].default_value = 0.02
    if hasattr(mat, "blend_method"):
        try:
            mat.blend_method = "BLEND"
        except Exception:
            pass
    MAT_META[name] = {
        "rgba": [*srgb, alpha],
        "specular": 0.92,
        "shininess": 0.94,
    }
    return mat


# Estimated Binder VD 23 palette ( light-gray powder-coated steel + dark charcoal + Binder Crimson Red)
MAT_CABINET_GRAY = make_material(
    "binder_powder_light_gray",
    (0.84, 0.86, 0.88),
    metallic=0.06,
    roughness=0.34,
    coat=0.14,
    bump_strength=0.022,
    bump_scale=300.0,
)
MAT_TRIM_GRAY = make_material(
    "binder_medium_gray_trim",
    (0.64, 0.67, 0.70),
    metallic=0.12,
    roughness=0.38,
    coat=0.08,
)
MAT_CHARCOAL_FASCIA = make_material(
    "binder_charcoal_fascia",
    (0.14, 0.16, 0.19),
    metallic=0.10,
    roughness=0.38,
    coat=0.10,
    bump_strength=0.025,
)
MAT_PLINTH_DARK = make_material(
    "binder_dark_plinth",
    (0.18, 0.20, 0.23),
    metallic=0.12,
    roughness=0.44,
    bump_strength=0.030,
)
MAT_DARK_RECESS = make_material(
    "dark_shadow_recess",
    (0.04, 0.05, 0.06),
    metallic=0.06,
    roughness=0.62,
)
MAT_BINDER_RED = make_material(
    "binder_brand_red",
    (0.72, 0.026, 0.055),
    metallic=0.0,
    roughness=0.54,
)
MAT_BINDER_RED.node_tree.nodes.get("Principled BSDF").inputs["Specular IOR Level"].default_value=.08
MAT_RUBBER = make_material(
    "leveling_rubber_black",
    (0.07, 0.08, 0.09),
    metallic=0.0,
    roughness=0.78,
)
MAT_SILICONE_GASKET = make_material(
    "silicone_vacuum_gasket",
    (0.16, 0.17, 0.19),
    metallic=0.0,
    roughness=0.58,
    bump_strength=0.02,
)
MAT_STAINLESS_CHAMBER = make_material(
    "brushed_stainless_316ti",
    (0.78, 0.81, 0.84),
    metallic=0.94,
    roughness=0.22,
    bump_strength=0.040,
    bump_scale=320.0,
    anisotropic_bump=True,
)
MAT_POLISHED_STEEL = make_material(
    "polished_stainless_hardware",
    (0.88, 0.90, 0.93),
    metallic=0.97,
    roughness=0.13,
)
MAT_ANODIZED_ALU = make_material(
    "anodized_aluminum_shelf",
    (0.68, 0.72, 0.76),
    metallic=0.86,
    roughness=0.27,
    bump_strength=0.028,
    bump_scale=280.0,
)
MAT_DARK_ANODIZED = make_material(
    "dark_anodized_bezel",
    (0.16, 0.18, 0.22),
    metallic=0.68,
    roughness=0.30,
)
MAT_SAFETY_GLASS = make_safety_glass("tempered_safety_glass", alpha=0.14)
MAT_TEXT_WHITE = make_material("crisp_white_label", (0.94, 0.96, 0.98), metallic=0.02, roughness=0.28)

# ---------------------------------------------------------------------------
# Hierarchy & Clean Procedural Mesh Builders (Blender 5.3 Safe)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("BINDER_VD23_VACUUM_OVEN", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Binder VD 23"
ROOT_OBJ["device_type"] = "vacuum_oven"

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
    bevel: float = 0.0012,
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
    verts: int = 36,
    bevel: float = 0.0005,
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


def make_ring(
    name: str,
    r_in: float,
    r_out: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    segs: int = 56,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.0004,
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
    segments: int = 3,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Single watertight manifold rectangular frame (X-Z plane, depth along Y) with exact window cutout."""
    ox0, ox1 = -outer_w * 0.5, outer_w * 0.5
    oz0, oz1 = -outer_h * 0.5, outer_h * 0.5
    y0, y1 = -thickness * 0.5, thickness * 0.5

    def corners(x0,x1,z0,z1,r):
        pts=[]
        for k,(x,z) in enumerate(((x0+r,z0+r),(x1-r,z0+r),(x1-r,z1-r),(x0+r,z1-r))):
            for i in range(9):
                angle=math.pi*(1+k/2+i/16)
                pts.append((x+r*math.cos(angle),z+r*math.sin(angle)))
        return pts
    outer_radius={"outer_door":.004,"window_mount":.008,"silicone_seal":.035}[name]
    outer_pts = corners(ox0,ox1,oz0,oz1,outer_radius)
    inner_pts = corners(inner_x0,inner_x1,inner_z0,inner_z1,.008 if name=="outer_door" else .025)

    verts = []
    for y in (y0, y1):
        for x, z in outer_pts:
            verts.append((x, y, z))
        for x, z in inner_pts:
            verts.append((x, y, z))

    faces = []
    n=len(inner_pts)
    for i in range(n):
        j=(i+1)%n
        faces.extend(((i,j,n+j,n+i),(2*n+j,2*n+i,3*n+i,3*n+j),
                      (j,i,2*n+i,2*n+j),(n+i,n+j,3*n+j,3*n+i)))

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
    font_curve.bevel_depth = 0.00005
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

# RD4 standard VD 23 (E3.1). See research metadata for page references.
shell, steel, alu = MAT_CABINET_GRAY, MAT_STAINLESS_CHAMBER, MAT_ANODIZED_ALU
dark, black = MAT_DARK_ANODIZED, MAT_DARK_RECESS
ink, red = MAT_TEXT_WHITE, MAT_BINDER_RED
front = (math.pi/2,0,0)
rack_top = -.096  # section 27.6.1: 45 + 51 + 41 above chamber floor
collision_boxes = []
BUTTONS_1TO1 = {}


def slab(name,bounds,material,bevel=.002):
    x0,x1,y0,y1,z0,z1=bounds
    assert x1>x0 and y1>y0 and z1>z0
    collision_boxes.append(make_cbox(name,*bounds))
    return make_box(name,(x1-x0,y1-y0,z1-z0),((x0+x1)/2,(y0+y1)/2,(z0+z1)/2),
                    material,bevel,segments=4)


def door_box(name,size,pos,material,bevel=.001,**kwargs):
    return make_box(name,size,pos,material,bevel,segments=4,group="door",**kwargs)


def door_label(name,text,x,y,z,size,material=ink):
    return make_text_mesh(name,text,(x,y,z),size,material,extrude=.00015,group="door")


def door_prism(name,outline,y0,y1,material,radius):
    """Extrude a counterclockwise X-Z polygon in the door frame."""
    n=len(outline)
    verts=[(x,y,z) for y in (y0,y1) for x,z in outline]
    faces=[tuple(range(n)),tuple(reversed(range(n,2*n)))]
    for i in range(n):
        j=(i+1)%n
        faces.append((j,i,i+n,j+n))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    obj.location=-HINGE_ORIGIN_1TO1
    add_bevel_and_wn(obj,radius,segments=6)
    return _register_part(obj,name,material,"door")


# Casing and steel chamber. The 295 mm nominal internal depth includes
# the 8 mm front throat, leaving the 287 mm section in the drawing.
slab("cabinet_bottom",(-.260,.260,-.166,.245,-.338,-.235),shell)
slab("cabinet_top",(-.260,.260,-.166,.245,.054,.360),shell)
slab("floor",(-.1425,.1425,-.174,.121,-.243,-.233),steel,.0008)
slab("ceiling",(-.1425,.1425,-.174,.121,.052,.062),steel,.0008)
slab("rear_wall",(-.1425,.1425,.121,.243,-.235,.054),steel)
make_box("rear_skin",(.285,.002,.289),(0,.244,-.0905),shell,.0006)
for side in (-1,1):
    a,b=sorted((side*.1445,side*.260))
    slab("side_%s"%side,(a,b,-.166,.245,-.235,.054),shell)
    a,b=sorted((side*.1425,side*.1525))
    slab("liner_%s"%side,(a,b,-.174,.121,-.233,.052),steel,.0006)
    for y in (-.108,.202):
        x=side*.228
        slab("foot_%s_%s"%(x,y),(x-.023,x+.023,y-.023,y+.023,-.360,-.338),MAT_RUBBER,.005)
    for dz in (0.,.010):
        for n in range(8):
            make_box("side_louver",(.0005,.043,.004),(side*.260, -.135+n*.048,.169+dz),dark,.0002)
    make_box("service_seam",(.0005,.002,.174),(side*.260,-.084,.273),MAT_TRIM_GRAY,.0001)
    for z in (-.279,.275):
        make_box("latch_or_hinge",(.052,.006,.055),(side*.231,-.169,z),dark)
        for dx in (-.016,.016):
            for dz in (-.017,.017):
                make_cylinder("plate_screw",.004,.002,(side*.231+dx,-.173,z+dz),steel,rot=front)

make_hollow_frame("silicone_seal",.315,.315,-.1425,.1425,-.1425,.1425,.010,
                  (0,-.171,-.0905),MAT_SILICONE_GASKET,.004)
# Front and rear wire ladders and four shelf levels. Only one solid
# expansion rack is supplied. Keep the top at the optical drawing height.
for sign in (-1,1):
    for y in (-.132,.083):
        make_cylinder("rail",.002,.245,(sign*.139,y,-.090),steel)
        collision_boxes.append(make_cbox(f"rack_post_{sign}_{y}",sign*.139-.002,sign*.139+.002,
                                          y-.002,y+.002,-.2125,.0325))
    for i in range(4):
        z=-.188+i*.051
        make_cylinder("rack_guide",.0018,.243,(sign*.126,-.022,z),steel,rot=front)
        for y in (-.132,.083):
            make_cylinder("guide_return",.0018,.014,(sign*.133,y,z),steel,rot=(0,math.pi/2,0))
        a,b=sorted([sign*.124,sign*.1425])
        collision_boxes.append(make_cbox("guide_%s_%s"%(i,sign),a,b,-.144,.100,z-.005,z+.005))
# Fig. 11: one removable deck with lateral wall contacts between the upright posts.
rack_parts = {
    "deck": slab("vacuum_oven_shelf_deck",(-.121,.121,-.147,.105,rack_top-.010,rack_top),alu,.001),
    "rack_tab": make_box("expander_tab",(.026,.014,.018),(0,-.153,-.116),dark),
}
for sign, name in ((-1,"left_shoe"),(1,"right_shoe")):
    rack_parts[name] = make_box(name,(.0215,.196,.026),(sign*.13175,-.021,-.119),alu,.0006)
make_cylinder("rear_bore",.008,.0008,(0,.1208,-.123),black,rot=front)

# Rear VD 23 (non-UL). Rear view left corresponds to positive world X.
# Dosing and vacuum are solenoid controlled. The manual vent is a plug.
ports={"VACUUM_DN16":(.229,.298,.225),"MEASUREMENT_DN16":(0,.273,-.123),
       "GAS_AIR":(.211,.294,.263),"MANUAL_VENT_PLUG":(.155,.261,.263)}
for key in ("VACUUM_DN16","MEASUREMENT_DN16"):
    x,y,z=ports[key]
    make_ring(key+"_pipe",.008,.011,y-.249,(x,(.245+y-.004)/2,z),steel,rot=front)
    make_ring(key+"_flange",.008,.015,.004,(x,y-.002,z),MAT_POLISHED_STEEL,rot=front)
    make_cylinder(key+"_bore",.008,.001,(x,.2455,z),black,rot=front)
    collision_boxes.append(make_cbox(key,x-.015,x+.015,.245,y,z-.015,z+.015))
x,y,z=ports["GAS_AIR"]
make_cylinder("gas_union",.011,.025,(x,.2575,z),steel,verts=6,rot=front)
make_ring("hose_olive",.002,.004,.024,(x,.282,z),steel,rot=front)
collision_boxes.append(make_cbox("gas_air",x-.009,x+.009,.245,y,z-.009,z+.009))
x,y,z=ports["MANUAL_VENT_PLUG"]
make_cylinder("emergency_plug",.010,.016,(x,.253,z),dark,verts=6,rot=front)
collision_boxes.append(make_cbox("manual_vent",x-.010,x+.010,.245,y,z-.010,z+.010))
for label,pos,size in (("IEC",.227,.028),("ethernet",.171,.015),("pump_module",-.006,.031)):
    make_box(label,(size,.004,.020),(pos,.247,.313),dark)
    make_box(label+"_insert",(size-.004,.0006,.015),(pos,.2493,.313),black,.0002)
for offset in (-.008,0,.008):
    make_box("power_contact",(.002,.001,.005),(.227+offset,.2498,.313),steel,.0002)
for z,n in ((.311,4),(.315,5)):
    for i in range(n):
        make_cylinder("DB9_hole",.00085,.0004,(-.006+.003*(i-(n-1)/2),.2498,z),steel,rot=front)
for z in (.300,.328):
    make_cylinder("fuse",.007,.005,(.198,.2475,z),dark,rot=front)
for i in range(5):
    make_box("rear_grille",(.064,.001,.006),(-.194,.2455,.235+i*.014),dark,.0003)
for i in range(11):
    make_box("vent_slot",(.042,.001,.009),(-.23+.046*i,.2455,.176),dark,.00025)

# Door net front y=-245 mm. Outer cutout follows the drawing, inner clear
# opening is 265 mm square per the manual. No backing plate behind the glass.
make_hollow_frame("outer_door",.523,.698,-.1525,.1525,-.254,.051,.065,
                  (0,-.2125,.011),shell,.004,group="door")
make_hollow_frame("window_mount",.305,.305,-.1325,.1325,-.1325,.1325,.044,
                  (0,-.202,-.0905),dark,.003,group="door")
door_box("ESG_glass",(.273,.010,.273),(0,-.229,-.0905),MAT_SAFETY_GLASS,.001)
for z in (-.279,.275):
    make_cylinder("hinge",.010,.054,(.241,-.2095,z),steel,group="door")
    door_box("hinge_strap",(.040,.007,.045),(.235,-.179,z),dark,.001)
for i in range(6):
    door_box("upper_vent",(.057,.0005,.008),(-.169+i*.067,-.1798,.310),dark,.0002)
# Upper boss, tapering black lever and exposed grip space.
make_cylinder("latch_boss",.017,.038,(-.231,-.264,-.029),dark,rot=front,group="door")
lever_obj = door_prism("lever",[(-.243,-.168),(-.219,-.168),(-.214,-.020),(-.248,-.020)],
           -.298,-.279,dark,.006)
# Triangular panel and molded lip rotate with the door.
lip=make_material("bevel_red",(.82,.10,.110),roughness=.48)
door_prism("control_pod",[(-.260,.039),(.059,.358),(-.260,.358)],-.275,-.245,lip,.011)
door_prism("RD4_panel",[(-.259,.067),(.032,.358),(-.259,.358)],-.284,-.274,red,.005)
door_box("usb_recess",(.058,.001,.007),(-.137,-.2755,.174),dark,.0004,rot=(0,-math.pi/4,0))
door_label("brand","BINDER",-.193,-.2842,.342,.018,black)
door_box("RD4_LCD",(.079,.002,.052),(-.187,-.285,.288),black,.0008)
door_label("temperature","28.6 C",-.180,-.2862,.302,.016)
door_label("pressure","12.0",-.178,-.2862,.284,.017)
door_label("units","Pressure (mbar)",-.187,-.2862,.269,.007)
key_parts = {}
for i,key in enumerate(("UP","DOWN","OK","BACK","STANDBY")):
    first_part = len(DOOR_PARTS)
    x=-.219+.016*i
    BUTTONS_1TO1[key]=Vector((x,-.287,.249))
    door_box("key_"+key,(.012,.003,.012),(x,-.2855,.249),dark,.001,role="key_face")
    if key in ("UP","DOWN"):
        sign=1 if key=="UP" else -1
        outline=[(x-.003,.249-sign*.0025),(x+.003,.249-sign*.0025),(x,.249+sign*.0025)]
        door_prism(key+"_mark",outline[::sign],-.28725,-.287,ink,.00005)
    elif key=="STANDBY":
        make_ring("standby_mark",.0025,.003,.00025,(x,-.287125,.249),ink,rot=front,group="door")
        door_box("standby_bar",(.0005,.0003,.003),(x,-.28715,.251),ink,.00005)
    elif key=="BACK":
        door_label("back_mark","<",x-.001,-.2872,.250,.008)
        for dz in (.001,-.002):
            door_box("back_bar",(.005,.00025,.0007),(x+.0006,-.28715,.249+dz),ink,.00005)
        door_box("back_return",(.0007,.00025,.003),(x+.003,-.28715,.2485),ink,.00005)
    else:
        door_label("ok_mark","OK",x,-.2872,.249,.006)
    key_parts[key] = DOOR_PARTS[first_part:]


# 6A. Export compact GLB of instrument only (CLOSED pose, before studio lights/floor!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "binder_vd23_oven.glb"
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
        mats_list = [m.name if m else "binder_powder_light_gray" for m in mesh.materials] or ["binder_powder_light_gray"]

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
        lines = [f"# Binder VD 23 Vacuum Drying Oven {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.84, 0.86, 0.88, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"vacuum_oven/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


case_subs, s_min, s_max = _export_group_objs(
    [obj for obj in STATIC_PARTS if obj not in rack_parts.values()],
    "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
rack_subs = {name: _export_group_objs([obj], name, Vector((0,0,0)), NORM_SCALE, HUB_EXPORT_DIR)[0]
             for name,obj in rack_parts.items()}
static_subs = case_subs + [part for parts in rack_subs.values() for part in parts]
key_objects = {obj for parts in key_parts.values() for obj in parts}
frame_subs, f_min, f_max = _export_group_objs(
    [obj for obj in DOOR_PARTS if obj != lever_obj and obj not in key_objects],
    "door", HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR
)
key_subs = {key: _export_group_objs(parts, "key_"+key, HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR)[0]
            for key, parts in key_parts.items()}
lever_subs, l_min, l_max = _export_group_objs(
    [lever_obj], "lever", HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR
)
# Legacy single-hinge consumers still see the complete door including its handle.
door_subs = frame_subs + lever_subs + [part for parts in key_subs.values() for part in parts]
d_min = Vector(tuple(map(min, f_min, l_min)))
d_max = Vector(tuple(map(max, f_max, l_max)))

print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door hinge-local min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")

combined = [max(s_max[i],d_max[i]+HINGE_ORIGIN_1TO1[i]) -
            min(s_min[i],d_min[i]+HINGE_ORIGIN_1TO1[i]) for i in range(3)]
assert max(abs(combined[i]-TARGET_SIZE[i]) for i in range(3)) < 1e-5, combined
# At 90 degrees the door's left edge swings along -Y. The dimension
# drawing measures to the rear wall, excluding the projecting fittings.
assert abs(.245-(HINGE_ORIGIN_1TO1.y+d_min.x)-.957)<1e-5
assert HINGE_ORIGIN_1TO1.x-d_max.y > .1425
def export_loading_model():
    """Ambient, unlatched mechanical loading state. The lever has no interlock."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root = ET.Element("mujoco", model="binder_vd23_loading")
    ET.SubElement(root, "compiler", angle="radian")
    ET.SubElement(root, "option", timestep=".0002", integrator="implicitfast")
    assets = ET.SubElement(root, "asset")
    world = ET.SubElement(root, "worldbody")
    base = ET.SubElement(world, "body", name="oven")
    sensors = ET.SubElement(root, "sensor")
    door = ET.SubElement(base, "body", name="door", pos=vec(HINGE_ORIGIN_1TO1))
    lever = ET.SubElement(door, "body", name="lever")
    pivot = Vector((-.231, -.2885, -.029)) - HINGE_ORIGIN_1TO1
    grip = HANDLE_CLOSED_1TO1 - HINGE_ORIGIN_1TO1
    for body, joint, origin, axis, limit, damping, friction in (
        (door, "door_angle", (0, 0, 0), HINGE_AXIS, HINGE_OPEN_RAD, "1.2", ".45"),
        (lever, "lever_angle", pivot, (0, -1, 0), math.pi/2, ".035", ".09"),
    ):
        ET.SubElement(body, "joint", name=joint, type="hinge", pos=vec(origin), axis=vec(axis),
                      range=vec((0, limit)), damping=damping, frictionloss=friction, solreflimit=".001 1")
        ET.SubElement(sensors, "jointpos", name=joint + "_rad", joint=joint)
    ET.SubElement(door, "inertial", mass="8.995", pos="-.241 -.008 .10", diaginertia=".37 .58 .215")
    ET.SubElement(lever, "inertial", mass=".16", pos=vec(grip), diaginertia=".00030 .00031 .000016")
    key_bodies = {key: ET.SubElement(door, "body", name="rd4_"+key) for key in key_parts}
    # Only the rack's internal stroke relation is constrained. The oven and
    # rack interact exclusively at physical contacts on the guides and walls.
    rack = ET.SubElement(world, "body", name="expansion_rack")
    ET.SubElement(rack, "freejoint", name="rack_pose")
    rack_bodies = {"deck": rack}
    linkage = ET.SubElement(root, "equality")
    for name, axis in (("rack_tab","0 1 0"), ("left_shoe","1 0 0"), ("right_shoe","-1 0 0")):
        body = rack_bodies[name] = ET.SubElement(rack, "body", name=name)
        tab = name == "rack_tab"
        ET.SubElement(body, "joint", name=name, type="slide", axis=axis,
                      range="0 .020" if tab else "-.001 .009", frictionloss="3" if tab else "0",
                      damping="8", solreflimit=".001 1", solreffriction=".001 1",
                      solimpfriction=".999 .9999 .00001")
        ET.SubElement(sensors,"jointpos",name=name+"_m",joint=name)
        if not tab:
            # Estimated compliant transmission. Pulling the tab to its stop
            # demands a small overtravel, resisted by each real chamber wall.
            ET.SubElement(linkage,"joint",joint1=name,joint2="rack_tab",
                          polycoef="-.0005 .02 20 0 0",solref=".002 1",solimp=".5 .5 .001")
    visuals = [(base, case_subs), (door, frame_subs), (lever, lever_subs)]
    visuals.extend((rack_bodies[name],parts) for name,parts in rack_subs.items())
    visuals.extend((key_bodies[key], parts) for key, parts in key_subs.items())
    for parent, parts in visuals:
        for part in parts:
            path = Path(part["obj"])
            ET.SubElement(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
            ET.SubElement(parent, "geom", type="mesh", mesh=path.stem, rgba=vec(part["rgba"]),
                          group="2", contype="0", conaffinity="0", mass="0")

    def contact(parent, name, pos, half=None, kind="box", **attrs):
        if half:
            attrs["size"] = vec(half)
        ET.SubElement(parent, "geom", name=name, pos=vec(pos), type=kind, group="3", rgba="0 0 0 0",
                      solref=".001 1", solimp=".999 .9999 .00001", **attrs)

    for item in collision_boxes:
        if item["name"] != "vacuum_oven_shelf_deck":
            contact(base, item["name"], item["pos"], item["half_size"])
    for name, obj in rack_parts.items():
        geom = "vacuum_oven_shelf_deck" if name == "deck" else name+"_face"
        contact(rack_bodies[name],geom,obj.location,tuple(obj.dimensions*.5),
                mass={"deck":"1.55","rack_tab":".032"}.get(name,".18"))
    # Preserve the recessed 265 mm viewing pane and the clear gap behind the grip.
    for name, center, half in (
        ("door_head", (0, -.2125, .201), (.2615, .0325, .159)),
        ("door_sill", (0, -.2125, -.2805), (.2615, .0325, .0575)),
        ("left_stile", (-.197, -.2125, -.0905), (.0645, .0325, .1325)),
        ("right_stile", (.197, -.2125, -.0905), (.0645, .0325, .1325)),
        ("glass", (0, -.229, -.0905), (.1325, .005, .1325)),
    ):
        contact(door, name, Vector(center) - HINGE_ORIGIN_1TO1, half)
    contact(door, "lever_boss", Vector((-.231, -.264, -.029)) - HINGE_ORIGIN_1TO1,
            (.017, .019), "cylinder", euler=vec((math.pi/2, 0, 0)))
    contact(lever, "lever_grip", pivot + Vector((0, 0, -.065)), (.014, .0095, .074))

    # One convex shell for the exposed triangular controller face.
    points = [(x, y, z) for y in (-.284, -.245) for x,z in ((-.260,.039),(.059,.358),(-.260,.358))]
    ET.SubElement(assets, "mesh", name="pod", vertex=vec(v for pt in points for v in pt))
    contact(door, "panel_face", -HINGE_ORIGIN_1TO1, kind="mesh", mesh="pod")
    # RD4 section 5.1 identifies the keys. Travel and passive response are estimates.
    controls = {}
    stroke = .0006
    for key, body in key_bodies.items():
        press = "press_" + key
        face = BUTTONS_1TO1[key] - HINGE_ORIGIN_1TO1
        ET.SubElement(body, "joint", name=press, type="slide", axis="0 1 0",
                      range=vec((0, stroke)), stiffness="2000", damping="2.8", solreflimit=".001 1")
        contact(body, press+"_cap", face + Vector((0,.0015,0)), (.006,.0015,.006), mass=".001")
        ET.SubElement(body, "site", name=key, pos=vec(face), size=".0005", group="4")
        ET.SubElement(sensors, "jointpos", name=press+"_m", joint=press)
        controls[key] = dict(press_joint=press, cap_site=key, estimated_stroke_m=stroke)
    for parent, name, pos in ((rack, "shelf_top", SAMPLE_PORT_1TO1),
                              (rack_bodies["rack_tab"], "rack_push", (0,-.160,-.116)),
                              (rack_bodies["rack_tab"], "rack_pull", (0,-.146,-.116)),
                              (lever, "grip", grip),
                              (lever, "pull", grip + Vector((0,.0095,0))),
                              (lever, "push", grip - Vector((0,.0095,0))),
                              (door, "close_stile", Vector((-.231, -.245, -.206)) - HINGE_ORIGIN_1TO1)):
        ET.SubElement(parent, "site", name=name, pos=vec(pos), size=".002", group="4")

    ET.indent(root)
    path = HUB_EXPORT_DIR / "vacuum_oven.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return {"mjcf": path.name, "state": "unlatched, ambient pressure",
            "joints": ["door_angle", "lever_angle", "rack_pose", "rack_tab", "left_shoe", "right_shoe"]
                      + [c["press_joint"] for c in controls.values()],
            "expansion_rack": {"free_joint": "rack_pose", "push_site": "rack_push", "pull_site": "rack_pull",
                               "push_to_release_m": .020, "initial_level_from_bottom": 2,
                               "side_contacts": ["left_shoe_face", "right_shoe_face"]},
            "controls": controls, "handle_sites": ["grip", "pull", "push"],
            "lever_travel_estimate_rad": math.pi / 2, "shelf_site": "shelf_top",
            "door_close_site": "close_stile",
            "shelf_size_m": [.242, .252, .010]}


articulation = {
    "operation_model": export_loading_model(),
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "vacuum_oven",
    "commercial_model": "Binder VD 23",
    "manual_source": "assets/binder_vd23_oven_v1/equipment_research.json",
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
        "origin_local_m": norm_pt(HINGE_ORIGIN_1TO1),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED_1TO1),
        "buttons_local_m": {k: norm_pt(v-HINGE_ORIGIN_1TO1) for k,v in BUTTONS_1TO1.items()},
        "control_outward_normal": [0.,-1.,0.],
        "control_faces": {key: dict(width_m=.012,height_m=.012,depth_m=.003) for key in BUTTONS_1TO1},
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT_1TO1),
    "buttons_local_m": {k: norm_pt(v) for k, v in BUTTONS_1TO1.items()},
    "control_outward_normal": [0.,-1.,0.],
    "rear_interfaces_local_m": ports,
    "net_depth_m": .490,
    "clear_window_size_m": [.265,.265],
    "chamber_size_m": [.285,.295,.285],
    "collision_boxes_local": collision_boxes,
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 7. BRIGHT CLEAN STUDIO CYCLORAMA & DUAL-STATE CYCLES RENDERS (960x720)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.58, 0.62, 0.67), metallic=0.02, roughness=0.58)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((36.0, 36.0, 0.02)), verts=bm_fl.verts)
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


add_area_light("KeySoftboxFrontLeft", (-1.15, -1.55, 1.45), (0.0, -0.04, 0.04), energy=148.0, size=1.50, color=(1.0, 0.995, 0.98))
add_area_light("RimSoftboxRight", (1.45, -0.40, 1.25), (0.0, -0.02, 0.05), energy=125.0, size=1.15, color=(0.95, 0.98, 1.0))
add_area_light("FillSoftboxRear", (-0.85, 1.35, 1.15), (0.0, 0.0, 0.02), energy=78.0, size=1.35, color=(0.92, 0.96, 1.0))
# Gentle angled chamber fill light so brushed stainless walls, shelves & rear DN16 port gleam cleanly without washout!
add_area_light("ChamberInteriorFill", (-0.30, -1.10, 0.22), (0.02, 0.04, 0.08), energy=14.0, size=0.45, color=(1.0, 0.99, 0.97))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 52.0
cam_data.clip_start = 0.05
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

# Save compact compressed .blend in CLOSED pose
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "binder_vd23_oven.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)

def render(name,eye,target,lens):
    cam_data.lens=lens
    cam_obj.location=Vector(eye)
    cam_obj.rotation_euler=(Vector(target)-Vector(eye)).to_track_quat("-Z","Y").to_euler()
    scene.render.filepath=str(EVIDENCE_DIR/name)
    bpy.ops.render.render(write_still=True)


render("binder_vd23_closed.png",(.36,-1.92,.148),(0,-.045,0),57)
render("controls.png",(-.138,-.961,.216),(-.103,-.240,.196),52)
render("rear.png",(.59,1.68,.35),(0,0,0),52)
DOOR_PIVOT.rotation_euler=(0,0,math.pi/2)
bpy.context.view_layer.update()
render("binder_vd23_open.png",(-.80,-2.11,.297),(.084,-.243,-.030),53)
DOOR_PIVOT.rotation_euler=(0,0,0)
if (ASSET_ROOT/"references"/"0.jpg").exists():
    pairs=(("0","binder_vd23_closed","Closed"),("1","binder_vd23_open","Open at 90°"),
           ("3","controls","RD4 with example readout"),("2","rear","Drawing and rear view"))
    rows="".join(f'<h2>{label}</h2><div><img src="../references/{ref}.jpg"><img src="{name}.png"></div>'
                 for ref,name,label in pairs)
    (EVIDENCE_DIR/"comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>BINDER VD 23</title>'
        '<style>body{font:17px system-ui;color:#172536}div{display:flex}img{width:49%;object-fit:contain}</style>'
        '<h1>BINDER VD 23 E3.1</h1><a href="https://www.binder-world.com/int-en/products/drying-ovens/vacuum-drying-chambers/product/vd-23">Manufacturer references</a>'
        ' (left) and reconstruction (right)'+rows, encoding="utf-8")
print("VD23_BUILD_COMPLETE")
