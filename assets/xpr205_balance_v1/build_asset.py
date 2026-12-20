"""Isolated metre-scale XPR205 draft-shield model for Blender."""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

# ---------------------------------------------------------------------------
# Paths & Official Specifications (1:1 Metric Coordinates, Front = -Y, Z-Up)
# ---------------------------------------------------------------------------
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "analytical_balance"
for d in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Verified official Mettler Toledo XPR205 dimensions: 195 W x 485 D x 292 H mm
REAL_W = 0.195
REAL_D = 0.485
REAL_H = 0.292
Z_BOTTOM = -REAL_H * 0.5  # -0.1460 m
Z_TOP = +REAL_H * 0.5     # +0.1460 m

TARGET_SIZE = NORM_SIZE = (REAL_W, REAL_D, REAL_H)
NORM_SCALE = 1.0
# Articulated Top Sliding Draft-Shield Door parameters (1:1 meters)
DOOR_TRAVEL_1TO1 = 0.142  # slides backward along +Y over recessed rear MonoBloc deck
HANDLE_CLOSED_1TO1 = Vector((0.0, 0.0265, 0.14275))

# SmartGrid Suspended Weighing Pan top center (78 x 73 mm, centered inside chamber)
PAN_CENTER_X = 0.0
PAN_CENTER_Y = -0.0200
PAN_TOP_Z = -0.0805
SAMPLE_PORT_1TO1 = Vector((PAN_CENTER_X, PAN_CENTER_Y, PAN_TOP_Z))

# Front 7-inch XPR Touchscreen Terminal placement (tilted 32 deg toward operator)
TERM_TILT_DEG = 32.0
TERM_TILT_RAD = math.radians(TERM_TILT_DEG)
TERM_CENTER_1TO1 = Vector((0.0, -0.18818, -0.0940))
TERM_ROT_MAT = Matrix.Rotation(TERM_TILT_RAD, 3, "X")

# XPR analytical reference manual section 3.4. The two door keys are distinct.
BTN_LOCAL_X = dict(DOOR_LEFT=-.069,STANDBY=-.054,TARE=-.017,ZERO=.017,HOME=.054,DOOR_RIGHT=.069)
BTN_LOCAL_Y = -.039
BTN_LOCAL_Z = .001
BUTTONS_1TO1: dict[str, Vector] = {}
for _bname, _bx in BTN_LOCAL_X.items():
    BUTTONS_1TO1[_bname] = TERM_CENTER_1TO1 + TERM_ROT_MAT @ Vector((_bx, BTN_LOCAL_Y, BTN_LOCAL_Z))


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
scene.cycles.samples = int(os.getenv("SCIENCEGYM_RENDER_SAMPLES", "24"))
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
scene.cycles.transparent_max_bounces = 10

scene.render.resolution_x = 1280
scene.render.resolution_y = 960
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"

# Crisp premium architectural studio photography tone curve (matching MiniFlex/Spinsolve bar)
scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.88

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.14, 0.17, 0.21, 1.0)
bg.inputs[1].default_value = 0.46


# ---------------------------------------------------------------------------
# Material System (Cycles PBR + MuJoCo sRGB Export Metadata)
# ---------------------------------------------------------------------------
MATERIAL_SPECS: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(
    name: str,
    srgb: tuple[float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.35,
    coat: float = 0.0,
    alpha: float = 1.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    noise_strength: float = 0.0,
    noise_scale: float = 260.0,
    anisotropic_bump: bool = False,
    mujoco_rgba: tuple[float, float, float, float] | None = None,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    rgba_mj = mujoco_rgba if mujoco_rgba is not None else (srgb[0], srgb[1], srgb[2], alpha)
    mat.diffuse_color = (*lin, rgba_mj[3])
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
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
    if noise_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (1.0, 14.0, 1.0)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 4.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = noise_strength
        bump.inputs["Distance"].default_value = 0.00010
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in rgba_mj],
        "specular": round(min(0.92, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


# Authentic Mettler Toledo XPR205 Palette
MAT_PEARL_WHITE = make_material(
    "mt_pearl_white",
    (0.91, 0.92, 0.93),
    metallic=0.04,
    roughness=0.30,
    coat=0.16,
    noise_strength=0.022,
    noise_scale=300.0,
)
MAT_SILVER_BASE = make_material(
    "mt_silver_housing",
    (0.70, 0.73, 0.76),
    metallic=0.58,
    roughness=0.28,
    coat=0.10,
    noise_strength=0.028,
    noise_scale=280.0,
)
MAT_MT_BLUE = make_material(
    "mt_corporate_blue",
    (0.04, 0.19, 0.48),
    metallic=0.12,
    roughness=0.24,
    coat=0.32,
)
MAT_DARK_SLATE = make_material(
    "mt_dark_slate",
    (0.13, 0.15, 0.18),
    metallic=0.12,
    roughness=0.40,
    noise_strength=0.035,
)
MAT_RUBBER = make_material(
    "mt_rubber_foot",
    (0.06, 0.07, 0.08),
    metallic=0.0,
    roughness=0.80,
)
MAT_ANODIZED_ALU = make_material(
    "mt_anodized_alu",
    (0.77, 0.80, 0.84),
    metallic=0.88,
    roughness=0.23,
    noise_strength=0.032,
    noise_scale=360.0,
    anisotropic_bump=True,
)
MAT_BRUSHED_STEEL = make_material(
    "mt_stainless_steel",
    (0.80, 0.83, 0.86),
    metallic=0.95,
    roughness=0.20,
    noise_strength=0.045,
    noise_scale=380.0,
    anisotropic_bump=True,
)
MAT_POLISHED_STEEL = make_material(
    "mt_polished_steel",
    (0.88, 0.90, 0.93),
    metallic=0.98,
    roughness=0.12,
)
MAT_DARK_ANODIZED = make_material(
    "mt_dark_anodized",
    (0.18, 0.21, 0.25),
    metallic=0.78,
    roughness=0.30,
)
# A direct Principled alpha exports as glTF BLEND. LayerWeight/Transparent
# shader mixing previously exported opaque white panels. Values here are
# display approximations for thin double-sided panes, not measured optics.
MAT_DRAFT_GLASS = make_material(
    "mt_draft_glass", (.76, .89, .93), roughness=.10, coat=.35, alpha=.082,
)
MAT_TOP_DOOR_GLASS = make_material(
    "mt_top_door_glass", (.72, .88, .94), roughness=.10, coat=.35, alpha=.115,
)
MAT_STATUS_GREEN = make_material(
    "mt_status_green_led",
    (0.10, 0.90, 0.44),
    metallic=0.0,
    roughness=0.14,
    emission_srgb=(0.10, 0.94, 0.46),
    emission_strength=4.2,
)
MAT_STATIC_CYAN = make_material(
    "mt_staticdetect_cyan",
    (0.12, 0.72, 0.96),
    metallic=0.0,
    roughness=0.16,
    emission_srgb=(0.14, 0.76, 0.98),
    emission_strength=3.0,
)
MAT_LEVEL_FLUID = make_material(
    "mt_spirit_level_fluid",
    (0.58, 0.88, 0.18),
    metallic=0.0,
    roughness=0.10,
    coat=0.65,
    emission_srgb=(0.50, 0.84, 0.14),
    emission_strength=0.95,
)
MAT_LEVEL_BUBBLE = make_material(
    "mt_spirit_level_bubble",
    (0.95, 0.99, 0.88),
    metallic=0.0,
    roughness=0.08,
    emission_srgb=(0.95, 0.99, 0.86),
    emission_strength=1.4,
)
MAT_SMARTSENS_IR = make_material(
    "mt_smartsens_ir_lens",
    (0.03, 0.04, 0.07),
    metallic=0.08,
    roughness=0.06,
    coat=0.75,
)

MAT_UI_DIGITS_NAVY = make_material(
    "ui_digits_navy",
    (0.05, 0.14, 0.28),
    metallic=0.0,
    roughness=0.35,
    emission_srgb=(0.04, 0.11, 0.24),
    emission_strength=0.35,
)
MAT_UI_TEXT_WHITE = make_material(
    "ui_text_white",
    (0.97, 0.98, 1.00),
    metallic=0.0,
    roughness=0.30,
    emission_srgb=(0.98, 0.99, 1.00),
    emission_strength=1.10,
)
MAT_UI_TEXT_SUB = make_material(
    "ui_text_subtle",
    (0.30, 0.39, 0.50),
    metallic=0.0,
    roughness=0.35,
)
MAT_BRAND_NAVY = make_material(
    "mt_brand_navy",
    (0.05, 0.17, 0.42),
    metallic=0.10,
    roughness=0.28,
)
MAT_GOLD_PIN = make_material(
    "io_brass_contact",
    (0.84, 0.66, 0.22),
    metallic=0.95,
    roughness=0.22,
)


# ---------------------------------------------------------------------------
# Hierarchy & Clean Procedural Mesh Builders (Blender 5.3 Compatible)
# ---------------------------------------------------------------------------
def make_empty(name: str, loc=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), parent=None) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, None)
    scene.collection.objects.link(obj)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    return obj


ROOT_OBJ = make_empty("METTLER_TOLEDO_XPR205")
ROOT_OBJ["commercial_model"] = "Mettler Toledo XPR205"
ROOT_OBJ["device_type"] = "analytical_balance"

STATIC_ROOT = make_empty("static_assembly", parent=ROOT_OBJ)
SIDE_TRAVEL = .137
SIDE_ROOTS = {key: make_empty(key + "_assembly", parent=ROOT_OBJ) for key in ("left", "right")}
for side_root in SIDE_ROOTS.values():
    side_root["joint_kind"] = "slide"
    side_root["joint_axis"] = [0.0, 1.0, 0.0]
    side_root["joint_range_1to1_m"] = [0.0, SIDE_TRAVEL]
DOOR_ROOT = make_empty("door_assembly", parent=ROOT_OBJ)
DOOR_ROOT["joint_kind"] = "slide"
DOOR_ROOT["joint_axis"] = [0.0, 1.0, 0.0]
DOOR_ROOT["joint_range_1to1_m"] = [0.0, DOOR_TRAVEL_1TO1]


def _bind(name: str, mesh: bpy.types.Mesh, pos, mat, parent, rot=None) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector(pos)
    if rot is not None:
        obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    if mat is not None:
        obj.data.materials.append(mat)
    return obj


def add_box(name: str, size, pos, mat, parent, bevel: float = 0.0018, segments: int = 3, rot=None) -> bpy.types.Object:
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((sx, sy, sz)), verts=bm.verts)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0:
        b = min(bevel, min(sx, sy, sz) * 0.28)
        if b > 1e-5:
            mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = segments
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(30.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_cyl(name: str, radius: float, height: float, pos, mat, parent, rot=None, segs: int = 40, bevel: float = 0.0005) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=radius,
        radius2=radius,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = abs(poly.normal.z) < 0.5

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0:
        b = min(bevel, radius * 0.24, height * 0.24)
        if b > 1e-5:
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = 2
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(40.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_ring(name: str, r_in: float, r_out: float, height: float, pos, mat, parent, rot=None, segs: int = 48) -> bpy.types.Object:
    verts = []
    faces = []
    hh = height * 0.5
    for z, r in [(-hh, r_out), (hh, r_out), (-hh, r_in), (hh, r_in)]:
        for i in range(segs):
            a = 2.0 * math.pi * i / segs
            verts.append((r * math.cos(a), r * math.sin(a), z))
    for i in range(segs):
        j = (i + 1) % segs
        faces.append((i, j, segs + j, segs + i))
        faces.append((2 * segs + j, 2 * segs + i, 3 * segs + i, 3 * segs + j))
        faces.append((segs + i, segs + j, 3 * segs + j, 3 * segs + i))
        faces.append((j, i, 2 * segs + i, 2 * segs + j))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = abs(poly.normal.z) < 0.5
    return _bind(name, mesh, pos, mat, parent, rot=rot)


def add_extruded_profile_x(name: str, yz_pts: list[tuple[float, float]], width_x: float, pos, mat, parent, bevel: float = 0.002) -> bpy.types.Object:
    """Create a clean watertight prism extruded symmetrically along X from a 2D (y, z) polygon."""
    n = len(yz_pts)
    hx = width_x * 0.5
    verts = [(-hx, y, z) for y, z in yz_pts] + [(+hx, y, z) for y, z in yz_pts]
    faces = [
        tuple(range(n - 1, -1, -1)),  # -X cap
        tuple(range(n, 2 * n)),       # +X cap
    ]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = _bind(name, mesh, pos, mat, parent)
    if bevel > 0.0:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(28.0)
        wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        wn.keep_sharp = False
    return obj


def add_uv_quad(name: str, w: float, h: float, pos, mat, parent, rot=None) -> bpy.types.Object:
    """Flat UV-mapped rectangular plane in local XY facing +Z (u: 0..1 along +X, v: 0..1 along +Y)."""
    hw, hh = w * 0.5, h * 0.5
    verts = [(-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0)]
    faces = [(0, 1, 2, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    for loop_idx, uv in enumerate(uvs):
        uv_layer.data[loop_idx].uv = uv
    mesh.update()
    return _bind(name, mesh, pos, mat, parent, rot=rot)


def add_label(
    name: str,
    text: str,
    pos,
    size: float,
    mat,
    parent,
    align_x: str = "CENTER",
    rot=(0.0, 0.0, 0.0),
    extrude: float = 0.00018,
    offset: float = 0.0,
) -> bpy.types.Object:
    fc = bpy.data.curves.new(name, "FONT")
    fc.body = text
    fc.size = size
    fc.extrude = extrude
    fc.offset = offset
    fc.resolution_u = 3
    fc.align_x = align_x
    fc.align_y = "CENTER"
    obj = bpy.data.objects.new(name, fc)
    scene.collection.objects.link(obj)
    obj.location = Vector(pos)
    obj.rotation_euler = Euler(rot, "XYZ")
    obj.parent = parent
    obj.data.materials.append(mat)
    return obj


# ===========================================================================
# 1. BUILD STATIC CHASSIS, LEVELING FEET, BASE & REAR MONOBLOC TOWER
# ===========================================================================
def build_base_and_rear_tower(parent: bpy.types.Object) -> None:
    # 1A. 4 Adjustable Knurled Leveling Feet under main chassis (bottom strictly flush at Z_BOTTOM = -0.1460)
    foot_coords = [
        ("fl", -0.072, -0.092),
        ("fr", +0.072, -0.092),
        ("rl", -0.072, +0.214),
        ("rr", +0.072, +0.214),
    ]
    for tag, fx, fy in foot_coords:
        # Rubber pad: z in [-0.1460, -0.1422]
        add_cyl(f"level_foot_pad_{tag}", 0.0110, 0.0038, (fx, fy, -0.1441), MAT_RUBBER, parent, segs=32, bevel=0.0005)
        # Knurled metallic leveling thumbwheel: z in [-0.1422, -0.1376]
        add_cyl(f"level_foot_wheel_{tag}", 0.0135, 0.0046, (fx, fy, -0.1399), MAT_DARK_SLATE, parent, segs=36, bevel=0.0006)
        # Stainless threaded collar into chassis: z in [-0.1376, -0.1345]
        add_cyl(f"level_foot_stem_{tag}", 0.0055, 0.0032, (fx, fy, -0.1360), MAT_BRUSHED_STEEL, parent, segs=24, bevel=0.0003)

    # 2 Front anti-slip rubber pads under docked XPR terminal (strictly flush at Z_BOTTOM = -0.1460)
    for tag, fx in (("tl", -0.068), ("tr", +0.068)):
        add_cyl(f"terminal_foot_{tag}", 0.0085, 0.0045, (fx, -0.218, -0.14375), MAT_RUBBER, parent, segs=28, bevel=0.0006)

    # 1B. Lower Recessed Dark-Slate Sub-Plinth & Cast-Aluminum Metallic Weighing Deck
    #     Sub-plinth: y in [-0.108, +0.236], z in [-0.1380, -0.1245]
    add_box("base_sub_plinth", (0.180, 0.344, 0.0135), (0.0, 0.064, -0.13125), MAT_DARK_SLATE, parent, bevel=0.0025)

    #     Main die-cast metallic silver weighing base deck: y in [-0.114, +0.242], z in [-0.1245, -0.0985]
    add_box("base_weighing_deck", (0.193, 0.356, 0.0260), (0.0, 0.064, -0.1115), MAT_SILVER_BASE, parent, bevel=0.0042)

    #     Sleek pearl-white wrap side trim skirts on base flanks
    for sgn, tag in ((-1, "l"), (+1, "r")):
        add_box(f"base_side_accent_{tag}", (0.003, 0.160, 0.011), (sgn * 0.0959, -0.028, -0.1115), MAT_PEARL_WHITE, parent, bevel=0.0010)

    #     Forward aluminum terminal docking bridge arm connecting base to XPR terminal
    add_box("terminal_dock_arm", (0.110, 0.062, 0.015), (0.0, -0.126, -0.1265), MAT_DARK_SLATE, parent, bevel=0.0022)
    add_box("terminal_dock_arm_top", (0.092, 0.042, 0.004), (0.0, -0.118, -0.1180), MAT_ANODIZED_ALU, parent, bevel=0.0008)

    # 1C. Illuminated LevelControl Spirit Level Bubble on Front-Left Shoulder of Weighing Base
    #     Mounted prominently on the outer front-right base bezel shoulder so it is 100% visible!
    lx, ly, lz = -0.0825, -0.1065, -0.0980
    add_cyl("spirit_level_bezel", 0.0074, 0.0036, (lx, ly, lz + 0.0016), MAT_DARK_ANODIZED, parent, segs=32, bevel=0.0005)
    add_cyl("spirit_level_fluid", 0.0059, 0.0028, (lx, ly, lz + 0.0024), MAT_LEVEL_FLUID, parent, segs=32, bevel=0.0004)
    add_ring("spirit_level_reticle", 0.0025, 0.0031, 0.0005, (lx, ly, lz + 0.0040), MAT_DARK_SLATE, parent, segs=32)
    add_cyl("spirit_level_bubble", 0.0020, 0.0010, (lx + 0.0002, ly - 0.0001, lz + 0.0039), MAT_LEVEL_BUBBLE, parent, segs=24, bevel=0.0003)

    # Subtle brushed plate on front-right base shoulder matching visual balance
    add_box("front_right_shoulder_trim", (0.036, 0.009, 0.0020), (+0.063, -0.1065, -0.0978), MAT_ANODIZED_ALU, parent, bevel=0.0004)

    # XPR family photo: compact rear housing below the chamber roof.
    add_box('rear_casing',(.156,.161,.155),(0,.1395,-.024),MAT_PEARL_WHITE,parent,.005)
    add_box('rear_cap',(.158,.164,.006),(0,.140,.054),MAT_SILVER_BASE,parent,.002)
    for i in range(6):
        add_box(f'rear_fin_{i}',(.178,.003,.144),(0,.222+i*.0038,-.023),MAT_DARK_SLATE,parent,.0006)
    add_box('rear_core',(.166,.021,.142),(0,.231,-.023),MAT_RUBBER,parent,.002)
    add_label('side_brand','METTLER TOLEDO',(.0783,.207,-.019),.009,MAT_DARK_SLATE,parent,rot=(0,math.pi/2,0))
    add_box('partition',(.159,.019,.235),(0,.0565,.019),MAT_PEARL_WHITE,parent,.0015)
    add_box('upper_partition',(.150,.003,.103),(0,.046,.083),MAT_SILVER_BASE,parent,.001)
    add_box('model_plate',(.074,.001,.019),(0,.046,-.017),MAT_SILVER_BASE,parent,.0003)
    add_label('model','XPR205',(-.017,.0453,-.016),.007,MAT_DARK_SLATE,parent,rot=(math.pi/2,0,0))
    add_label('capacity','220 g / 0.01 mg',(.016,.0453,-.016),.0036,MAT_DARK_SLATE,parent,rot=(math.pi/2,0,0))


def build_chamber_and_draft_shield(parent: bpy.types.Object) -> None:
    # 2A. Removable Brushed Stainless Steel StaticDetect Drip Tray (floor z = -0.0985 m)
    #     Footprint: 154 x 132 mm (x in [-0.077, +0.077], y in [-0.090, +0.042])
    add_box("drip_tray_plate", (0.154, 0.132, 0.0022), (0.0, -0.024, -0.0974), MAT_BRUSHED_STEEL, parent, bevel=0.0006)
    # Low beveled perimeter containment rim around drip tray
    add_box("drip_tray_rim_f", (0.154, 0.0032, 0.0040), (0.0, -0.0884, -0.0965), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("drip_tray_rim_b", (0.154, 0.0032, 0.0040), (0.0, +0.0404, -0.0965), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("drip_tray_rim_l", (0.0032, 0.128, 0.0040), (-0.0754, -0.024, -0.0965), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("drip_tray_rim_r", (0.0032, 0.128, 0.0040), (+0.0754, -0.024, -0.0965), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    # Blue-slate polymer ergonomic lift tab at front of drip tray
    add_box("drip_tray_lift_tab", (0.032, 0.008, 0.0045), (0.0, -0.085, -0.0942), MAT_MT_BLUE, parent, bevel=0.0010)

    # 2B. Suspended Mettler Toledo SmartGrid Weighing Pan (78 x 73 mm, z_top = -0.0805 m!)
    #     Centered at (PAN_CENTER_X=0.0, PAN_CENTER_Y=-0.020, PAN_TOP_Z=-0.0805)
    pan_w, pan_d, pan_h = 0.078, 0.073, 0.0032
    pz = PAN_TOP_Z - pan_h * 0.5  # -0.0821 m
    rail_w = 0.0046

    # 4 outer perimeter rails of SmartGrid stainless frame
    add_box("smartgrid_frame_f", (pan_w, rail_w, pan_h), (PAN_CENTER_X, PAN_CENTER_Y - pan_d * 0.5 + rail_w * 0.5, pz), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("smartgrid_frame_b", (pan_w, rail_w, pan_h), (PAN_CENTER_X, PAN_CENTER_Y + pan_d * 0.5 - rail_w * 0.5, pz), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("smartgrid_frame_l", (rail_w, pan_d - 2 * rail_w, pan_h), (PAN_CENTER_X - pan_w * 0.5 + rail_w * 0.5, PAN_CENTER_Y, pz), MAT_POLISHED_STEEL, parent, bevel=0.0006)
    add_box("smartgrid_frame_r", (rail_w, pan_d - 2 * rail_w, pan_h), (PAN_CENTER_X + pan_w * 0.5 - rail_w * 0.5, PAN_CENTER_Y, pz), MAT_POLISHED_STEEL, parent, bevel=0.0006)

    # Crossbars with a central support. Only outer pan dimensions are specified.
    for i in range(-5,6):
        add_box(f"pan_rail_{i}",(pan_w-2*rail_w,.0026,.0026),
                (0,PAN_CENTER_Y+i*.006,PAN_TOP_Z-.0013),MAT_BRUSHED_STEEL,parent,.00045)
    add_cyl("grid_hub",.010,.001,(0,PAN_CENTER_Y,PAN_TOP_Z-.0005),MAT_POLISHED_STEEL,parent)
    for side in (-1,1):
        add_box("suspension",(.004,.029,.0032),(side*.033,.030,pz),MAT_POLISHED_STEEL,parent,.0005)
        add_box("suspension_arm",(.004,.004,.047),(side*.033,.042,-.059),MAT_POLISHED_STEEL,parent,.0005)
        add_box("hanger_slot",(.006,.002,.011),(side*.033,.045,-.035),MAT_DARK_SLATE,parent)
    add_box("hanger_bridge",(.070,.004,.004),(0,.042,-.035),MAT_POLISHED_STEEL,parent)
    # Glass-to-glass front corners with short metal top clips.
    add_box("front_glass",(.166,.003,.235),(0,-.0915,.019),MAT_DRAFT_GLASS,parent,0)
    for side in (-1,1):
        key = "left" if side < 0 else "right"
        slide = SIDE_ROOTS[key]
        # Travel between the two guide rails, outboard of the narrower rear casing.
        add_box(key + "_glass",(.003,.1368,.2238),(side*.0815,-.0215,.0195),MAT_DRAFT_GLASS,slide,0)
        add_box(key + "_handle",(.012,.008,.082),(side*.089,.037,.020),MAT_ANODIZED_ALU,slide,.001)
        add_box("guide_rail",(.009,.159,.006),(side*.084,-.014,-.0955),MAT_ANODIZED_ALU,parent)
        add_box("top_guide",(.009,.159,.008),(side*.084,-.014,.136),MAT_ANODIZED_ALU,parent)
        add_box("corner_clip",(.022,.008,.012),(side*.077,-.0965,.134),MAT_SILVER_BASE,parent)
        add_box("rear_jamb",(.009,.019,.232),(side*.075,.0565,.0175),MAT_PEARL_WHITE,parent)


def build_smartview_terminal(parent: bpy.types.Object) -> None:
    # Tilted faceplate local frame: origin = TERM_CENTER_1TO1, rotated +32 deg around +X
    # -> local +Z points forward/up (-Y, +Z) directly toward the operator!
    t_frame = make_empty(
        "smartview_terminal_frame",
        loc=tuple(TERM_CENTER_1TO1),
        rot=(TERM_TILT_RAD, 0.0, 0.0),
        parent=parent,
    )

    # 3A. Sleek Sculpted Dark-Slate Wedge Pedestal Base resting cleanly on the 2 front rubber feet
    #     World profile spans from y = -0.236 (front lip) to y = -0.124 (rear cradle), bottom at z = -0.1415 m
    pedestal_profile_yz = [
        (-0.2320, -0.1415),
        (-0.1260, -0.1415),
        (-0.1260, -0.0770),
        (-0.1420, -0.0720),
        (-0.2280, -0.1260),
        (-0.2355, -0.1345),
    ]
    add_extruded_profile_x("terminal_pedestal_shell", pedestal_profile_yz, 0.178, (0.0, 0.0, 0.0), MAT_DARK_SLATE, parent, bevel=0.0038)

    # Pearl-white sculpted side cheek panels flanking the terminal wedge (authentic Mettler Toledo XPR look!)
    cheek_profile_yz = [
        (-0.2300, -0.1390),
        (-0.1300, -0.1390),
        (-0.1300, -0.0790),
        (-0.2260, -0.1270),
    ]
    for sgn, tag in ((-1, "l"), (+1, "r")):
        add_extruded_profile_x(f"terminal_cheek_{tag}", cheek_profile_yz, 0.0055, (sgn * 0.0915, 0.0, 0.0), MAT_PEARL_WHITE, parent, bevel=0.0014)

    # Static illustrative weighing screen. The lower strip is touch-sensitive.
    add_box('terminal_body',(.195,.132,.016),(0,0,-.009),MAT_PEARL_WHITE,t_frame,.004)
    add_box('terminal_status_band',(.194,.132,.002),(0,-.0002,-.009),MAT_STATUS_GREEN,t_frame,.00045)
    add_box('terminal_bezel',(.192,.129,.004),(0,0,-.002),MAT_PEARL_WHITE,t_frame,.001)
    add_label('brand','METTLER TOLEDO',(0,.056,.0002),.006,MAT_BRAND_NAVY,t_frame)
    def plate(tag,x,y,w,h,mat,z=.00035):
        add_box(tag,(w,h,.00025),(x,y,z),mat,t_frame,.00005)
    def label(tag,text,x,y,size,mat=MAT_UI_DIGITS_NAVY):
        add_label(tag,text,(x,y,.001),size,mat,t_frame,extrude=.00005)
    plate('touchscreen',0,0,.155,.090,MAT_BRAND_NAVY)
    plate('main_page',-.015,.006,.122,.075,MAT_UI_TEXT_WHITE,.0006)
    plate('status',-.015,.040,.122,.008,MAT_SILVER_BASE,.0008)
    label('reading','0.00000 g',-.015,.020,.018)
    label('page','General weighing',-.041,.040,.0045)
    label('results','Results',.060,.039,.004,MAT_UI_TEXT_WHITE)
    for n in range(3):
        plate(f'row_{n}',-.015,.006-.010*n,.119,.0005,MAT_ANODIZED_ALU,.0008)
    plate('add_result',.062,-.027,.029,.009,MAT_STATUS_GREEN,.0008)
    label('add_result_label','+ Add result',.062,-.027,.0035,MAT_BRAND_NAVY)
    for key,x in BTN_LOCAL_X.items():
        if key.startswith('DOOR'):
            plate(key,x,BTN_LOCAL_Y,.00055,.006,MAT_UI_TEXT_WHITE,.0008)
            for sign in (-1,1):
                for dx in (-1,1):
                    add_box('arrow',(.0005,.0025,.00018),(x+dx*.00082,BTN_LOCAL_Y+sign*.002,.0008),
                            MAT_UI_TEXT_WHITE,t_frame,0,rot=(0,0,sign*dx*.8))
        elif key=='STANDBY':
            add_ring('power_ring',.0022,.0026,.0002,(x,BTN_LOCAL_Y,.0008),MAT_UI_TEXT_WHITE,t_frame)
            plate('power_mark',x,BTN_LOCAL_Y+.002,.00065,.0035,MAT_UI_TEXT_WHITE,.00095)
        elif key=='HOME':
            for dx in (-1,1):
                add_box('roof',(.0005,.004,.0002),(x+dx*.0014,BTN_LOCAL_Y+.001,.0008),
                        MAT_UI_TEXT_WHITE,t_frame,0,rot=(0,0,dx*.8))
            plate('home',x,BTN_LOCAL_Y-.0015,.004,.003,MAT_UI_TEXT_WHITE,.0008)
        else:
            label(key,'> T <' if key=='TARE' else '> 0 <',x,BTN_LOCAL_Y,.0055,MAT_UI_TEXT_WHITE)


def build_sliding_top_door(parent):
    add_box('top_glass',(.158,.142,.003),(0,-.021,.138),MAT_TOP_DOOR_GLASS,parent,0)
    add_box('top_lip',(.031,.006,.0065),HANDLE_CLOSED_1TO1,MAT_ANODIZED_ALU,parent,.00065)
    add_box('lip_mount',(.031,.019,.0015),(0,.033,.140),MAT_SILVER_BASE,parent,.0003)


# Assemble full Mettler Toledo XPR205 instrument
build_base_and_rear_tower(STATIC_ROOT)
build_chamber_and_draft_shield(STATIC_ROOT)
build_smartview_terminal(STATIC_ROOT)
build_sliding_top_door(DOOR_ROOT)

bpy.context.view_layer.update()


# ===========================================================================
# 5. EXPORT CLEAN GLB + NORMALIZED MUJOCO OBJS + ARTICULATION.JSON
# ===========================================================================
def collect_subtree_objects(parent_obj: bpy.types.Object) -> list[bpy.types.Object]:
    out = []
    for obj in scene.objects:
        p = obj.parent
        while p is not None:
            if p == parent_obj:
                out.append(obj)
                break
            p = p.parent
    return out


def export_subtree_to_mujoco_objs(
    subtree_root: bpy.types.Object,
    prefix: str,
    scale_factor: float,
) -> tuple[list[dict], Vector, Vector]:
    """Evaluate all renderable objects under subtree_root in local root space,
    scale uniformly by scale_factor, group by material name, and write clean
    triangulated Z-up Wavefront OBJ files into MUJOCO_DIR."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    inv_root = ROOT_OBJ.matrix_world.inverted()
    mat_buckets: dict[str, dict] = {}

    for obj in collect_subtree_objects(subtree_root):
        if obj.type not in ("MESH", "CURVE", "FONT"):
            continue
        eval_obj = obj.evaluated_get(depsgraph)
        try:
            mesh = eval_obj.to_mesh()
        except RuntimeError:
            continue
        if mesh is None or len(mesh.vertices) == 0:
            eval_obj.to_mesh_clear()
            continue

        mesh.calc_loop_triangles()
        local_mat = inv_root @ eval_obj.matrix_world
        normal_mat = local_mat.to_3x3().inverted_safe().transposed()
        verts_scaled = [(local_mat @ v.co) * scale_factor for v in mesh.vertices]
        mats = mesh.materials

        for tri in mesh.loop_triangles:
            v0, v1, v2 = (
                verts_scaled[tri.vertices[0]],
                verts_scaled[tri.vertices[1]],
                verts_scaled[tri.vertices[2]],
            )
            cross = (v1 - v0).cross(v2 - v0)
            if cross.length < 1e-12:
                continue

            mat_idx = tri.material_index
            if mats and 0 <= mat_idx < len(mats) and mats[mat_idx] is not None:
                mat_name = mats[mat_idx].name
            else:
                mat_name = "mt_pearl_white"

            bucket = mat_buckets.setdefault(mat_name, {"verts": [], "norms": [], "faces": []})
            poly = mesh.polygons[tri.polygon_index]
            face_n = cross.normalized()
            tri_indices = []
            for vi in tri.vertices:
                v_pos = verts_scaled[vi]
                if poly.use_smooth:
                    vn = normal_mat @ mesh.vertices[vi].normal
                    vn = vn.normalized() if vn.length > 1e-9 else face_n
                else:
                    vn = face_n
                bucket["verts"].append((v_pos.x, v_pos.y, v_pos.z))
                bucket["norms"].append((vn.x, vn.y, vn.z))
                tri_indices.append(len(bucket["verts"]))
            bucket["faces"].append(tuple(tri_indices))

        eval_obj.to_mesh_clear()

    submesh_entries = []
    bbox_min = Vector((1e9, 1e9, 1e9))
    bbox_max = Vector((-1e9, -1e9, -1e9))

    for idx, mat_name in enumerate(sorted(mat_buckets.keys())):
        bucket = mat_buckets[mat_name]
        if not bucket["faces"]:
            continue
        filename = f"{prefix}_m{idx:02d}.obj"
        out_path = MUJOCO_DIR / filename

        lines = [
            f"# Mettler Toledo XPR205 normalized Z-up mesh ({mat_name})",
            f"o {prefix}_m{idx:02d}",
        ]
        for vx, vy, vz in bucket["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
            bbox_min.x = min(bbox_min.x, vx)
            bbox_min.y = min(bbox_min.y, vy)
            bbox_min.z = min(bbox_min.z, vz)
            bbox_max.x = max(bbox_max.x, vx)
            bbox_max.y = max(bbox_max.y, vy)
            bbox_max.z = max(bbox_max.z, vz)
        for nx, ny, nz in bucket["norms"]:
            lines.append(f"vn {nx:.6f} {ny:.6f} {nz:.6f}")
        for i0, i1, i2 in bucket["faces"]:
            lines.append(f"f {i0}//{i0} {i1}//{i1} {i2}//{i2}")

        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        spec = MATERIAL_SPECS.get(
            mat_name,
            {"rgba": [0.88, 0.90, 0.92, 1.0], "specular": 0.45, "shininess": 0.60},
        )
        submesh_entries.append({
            "obj": f"analytical_balance/{filename}",
            "material": mat_name,
            "rgba": spec["rgba"],
            "specular": spec["specular"],
            "shininess": spec["shininess"],
            "tris": len(bucket["faces"]),
        })

    return submesh_entries, bbox_min, bbox_max


# Ensure door is strictly CLOSED (0.0 m) during OBJ & GLB exports
DOOR_ROOT.location = Vector((0.0, 0.0, 0.0))
bpy.context.view_layer.update()

static_submeshes, static_min, static_max = export_subtree_to_mujoco_objs(STATIC_ROOT, "static", NORM_SCALE)
door_submeshes, door_min, door_max = export_subtree_to_mujoco_objs(DOOR_ROOT, "door", NORM_SCALE)

side_submeshes = {key: export_subtree_to_mujoco_objs(obj, key, NORM_SCALE)[0]
                  for key, obj in SIDE_ROOTS.items()}

overall_min = Vector((min(static_min.x, door_min.x), min(static_min.y, door_min.y), min(static_min.z, door_min.z)))
overall_max = Vector((max(static_max.x, door_max.x), max(static_max.y, door_max.y), max(static_max.z, door_max.z)))


def scale_pt(pt) -> list[float]:
    return [round(float(c) * NORM_SCALE, 6) for c in pt]


COLLISION_BOXES_1TO1 = [
    {
        "name": "lower_weigh_base",
        "pos": (0.0000, -0.0310, -0.12225),
        "half_size": (0.0965, 0.0830, 0.02375),
    },
    {
        "name": "front_terminal_lower",
        "pos": (0.0000, -0.2070, -0.1305),
        "half_size": (0.0950, 0.0350, 0.0155),
    },
    {
        "name": "front_terminal_upper",
        "pos": (0.0000, -0.1480, -0.1145),
        "half_size": (0.0950, 0.0240, 0.0315),
    },
    {
        "name": "rear_monobloc_tower",
        "pos": (0.0000, +0.152, -0.045),
        "half_size": (0.079, 0.0905, 0.102),
    },
    {
        "name": "draft_shield_left_wall",
        "pos": (-0.0815, -0.0215, +0.0195),
        "half_size": (0.0015, 0.0684, 0.1119),
    },
    {
        "name": "draft_shield_right_wall",
        "pos": (+0.0815, -0.0215, +0.0195),
        "half_size": (0.0015, 0.0684, 0.1119),
    },
    {
        "name": "draft_shield_front_wall",
        "pos": (0.0000, -0.0915, +0.019),
        "half_size": (0.0830, 0.0015, 0.1174),
    },
    {
        "name": "smartgrid_pan_seat",
        "pos": (PAN_CENTER_X, PAN_CENTER_Y, -0.0895),
        "half_size": (0.0390, 0.0365, 0.0090),
    },
]

COLLISION_BOXES_1TO1.append(dict(name='rear_partition',pos=(0,.0565,.019),half_size=(.0795,.0095,.1174)))
collision_boxes_local = [
    {
        "name": b["name"],
        "pos": scale_pt(b["pos"]),
        "half_size": scale_pt(b["half_size"]),
    }
    for b in COLLISION_BOXES_1TO1
]

closed_size = [round(x, 6) for x in overall_max-overall_min]
if any(abs(a-b) > .0001 for a,b in zip(closed_size,TARGET_SIZE)):
    raise ValueError(f"Unexpected XPR205 bounds {closed_size}")
for key, point in BUTTONS_1TO1.items():
    if any(all(abs(p-c) <= h for p,c,h in zip(point,box["pos"],box["half_size"]))
           for box in collision_boxes_local):
        raise ValueError(f"Buried terminal key {key}")
def export_manual_loading():
    """Three manual draft-shield slides and the external SmartGrid bearing surfaces."""
    def vec(values):
        return " ".join(f"{v:.9g}" for v in values)

    root = ET.Element("mujoco", model="xpr205_manual_loading")
    ET.SubElement(root, "option", timestep=".0002", integrator="implicitfast")
    assets = ET.SubElement(root, "asset")
    base = ET.SubElement(ET.SubElement(root, "worldbody"), "body", name="balance")
    sensors = ET.SubElement(root, "sensor")

    def visual(body, parts):
        for part in parts:
            path = Path(part["obj"])
            ET.SubElement(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
            ET.SubElement(body, "geom", type="mesh", mesh=path.stem, rgba=vec(part["rgba"]),
                          group="2", contype="0", conaffinity="0", mass="0")

    def box(body, name, pos, half, **attrs):
        ET.SubElement(body, "geom", name=name, type="box", pos=vec(pos), size=vec(half),
                      group="3", rgba="0 0 0 0", solref=".001 1", solimp=".999 .9999 .00001", **attrs)

    visual(base, static_submeshes)
    for item in collision_boxes_local:
        if item["name"] not in {"draft_shield_left_wall", "draft_shield_right_wall", "smartgrid_pan_seat"}:
            box(base, item["name"], item["pos"], item["half_size"])

    # Mirror the visible outer frame and individual bars, leaving the gaps open.
    for obj in STATIC_ROOT.children:
        if obj.name.startswith(("smartgrid_frame_", "pan_rail_", "guide_rail", "top_guide",
                                "suspension", "hanger_bridge", "drip_tray_plate")):
            box(base, obj.name, obj.location, obj.dimensions * .5)
    ET.SubElement(base, "geom", name="pan_hub", type="cylinder", pos=vec((0, PAN_CENTER_Y, PAN_TOP_Z-.0005)),
                  size=".01 .0005", group="3", rgba="0 0 0 0", solref=".001 1", solimp=".999 .9999 .00001")
    ET.SubElement(base, "site", name="pan_top", pos=vec(SAMPLE_PORT_1TO1), size=".001", group="4")

    slides = {}
    for name, assembly, parts, travel in [
        ("top", DOOR_ROOT, door_submeshes, DOOR_TRAVEL_1TO1),
        *((key, obj, side_submeshes[key], SIDE_TRAVEL) for key, obj in SIDE_ROOTS.items()),
    ]:
        joint = name + "_slide"
        body = ET.SubElement(base, "body", name=name + "_door")
        ET.SubElement(body, "joint", name=joint, type="slide", axis="0 1 0", range=vec((0, travel)),
                      limited="true", damping="1.5", frictionloss=".35", solreflimit=".001 1")
        ET.SubElement(sensors, "jointpos", name=joint + "_m", joint=joint)
        visual(body, parts)
        for obj in assembly.children:
            box(body, obj.name, obj.location, obj.dimensions * .5, density="2500")
        handle = bpy.data.objects["top_lip" if name == "top" else name + "_handle"]
        ET.SubElement(body, "site", name=name + "_grip", pos=vec(handle.location), size=".001", group="4")
        slides[name] = dict(joint=joint, travel_m=travel, grip_site=name + "_grip",
                            handle_closed_m=scale_pt(handle.location), handle_size_m=scale_pt(handle.dimensions))

    ET.indent(root)
    path = MUJOCO_DIR / "analytical_balance.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return {"mjcf": path.name, "slides": slides, "opening_axis": [0, 1, 0],
            "pan_site": "pan_top", "mode": "manual doors, fixed support, no metrology"}


articulation_doc = {
    "operation_model": export_manual_loading(),
    "closed_mesh_extents_m": closed_size,
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "analytical_balance",
    "commercial_model": "Mettler Toledo XPR205",
    "manual_source": "assets/xpr205_balance_v1/equipment_research.json",
    "coordinate_frame": "Right-handed Z-up, front facing -Y, bottom leveling feet flush at z = -0.146000 m",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "uniform_scale_factor": round(NORM_SCALE, 8),
    "normalized_size_m": [round(x, 6) for x in NORM_SIZE],
    "actual_mesh_bounds_local_m": {
        "min": [round(overall_min.x, 6), round(overall_min.y, 6), round(overall_min.z, 6)],
        "max": [round(overall_max.x, 6), round(overall_max.y, 6), round(overall_max.z, 6)],
    },
    "normalization_scale": 1.0,
    "bottom_z_local_m": Z_BOTTOM,
    "control_outward_normal": list(TERM_ROT_MAT @ Vector((0,0,1))),
    "control_surface": "flat_touch_strip",
    # Legacy single-slide consumers see both side windows closed.
    "static_submeshes": static_submeshes + side_submeshes["left"] + side_submeshes["right"],
    "door_mechanism": {
        "kind": "slide",
        "entry_side": "top",
        "joint_axis": [0.0, 1.0, 0.0],
        "joint_range": [0.0, round(DOOR_TRAVEL_1TO1 * NORM_SCALE, 6)],
        "origin_local_m": [0.0, 0.0, 0.0],
        "handle_closed_local_m": scale_pt(HANDLE_CLOSED_1TO1),
        "door_bounds_closed_local_m": {
            "min": [round(door_min.x, 6), round(door_min.y, 6), round(door_min.z, 6)],
            "max": [round(door_max.x, 6), round(door_max.y, 6), round(door_max.z, 6)],
        },
        "submeshes": door_submeshes,
    },
    "sample_port_local_m": scale_pt(SAMPLE_PORT_1TO1),
    "sample_holder_size_local_m": scale_pt((0.078, 0.073, 0.0032)),
    "buttons_local_m": {k: scale_pt(v) for k, v in BUTTONS_1TO1.items()},
    "collision_boxes_local": collision_boxes_local,
}

art_path = MUJOCO_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation_doc, indent=2) + "\n", encoding="utf-8")

# Export Clean GLB (Instrument Only - Zero Studio Floor/Lights/Camera!)
bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
for o in collect_subtree_objects(ROOT_OBJ):
    o.select_set(True)

glb_path = GEOM_DIR / "xpr205_balance.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_extras=True,
    export_materials="EXPORT",
    export_yup=True,
)
# Check the exported bytes independently of the source node graph.
with glb_path.open("rb") as stream:
    stream.seek(12)
    chunk_length = int.from_bytes(stream.read(4), "little")
    if stream.read(4) != b"JSON":
        raise ValueError("Missing GLB JSON chunk")
    exported = json.loads(stream.read(chunk_length))
materials = {m["name"]: m for m in exported["materials"] if "name" in m}
for glass in (MAT_DRAFT_GLASS, MAT_TOP_DOOR_GLASS):
    entry = materials[glass.name]
    alpha = entry.get("pbrMetallicRoughness", {}).get("baseColorFactor", [1]*4)[3]
    if entry.get("alphaMode") != "BLEND" or abs(alpha - glass.diffuse_color[3]) > 1e-5:
        raise ValueError(f"Draft shield transparency lost in GLB for {glass.name}")
print(f"[EXPORT] GLB saved: {glb_path}")


# ===========================================================================
# 6. CLEAN ARCHITECTURAL STUDIO SWEEP, 3-POINT SOFTBOXES, SAVE .BLEND & RENDER
# ===========================================================================
studio_floor_mat = make_material(
    "studio_sweep_floor",
    (0.42, 0.45, 0.49),
    metallic=0.02,
    roughness=0.72,
)
# Large seamless studio floor right under rubber leveling feet (z = Z_BOTTOM = -0.1460 m)
add_box("StudioFloor", (24.0, 24.0, 0.02), (0.0, 0.0, Z_BOTTOM - 0.010), studio_floor_mat, None, bevel=0.0)


def add_area_light(name: str, pos, target, energy: float, size: float, color=(1.0, 1.0, 1.0)) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.size = size
    ldata.color = color
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


# Balanced 3-point studio softbox rig tailored for white housing, brushed stainless & crystal glass
add_area_light("KeySoftboxLeft", (-0.95, -1.05, 1.25), (0.0, -0.02, 0.00), energy=125.0, size=1.35, color=(1.00, 0.99, 0.97))
add_area_light("RimStripRight", (+1.18, +0.32, 1.05), (0.0, +0.02, 0.02), energy=115.0, size=0.90, color=(0.93, 0.97, 1.00))
add_area_light("ChamberFillFront", (-0.18, -1.15, 0.28), (0.0, -0.02, -0.03), energy=48.0, size=0.75, color=(0.98, 0.99, 1.00))
add_area_light("TopGlassHighlight", (+0.22, +0.85, 1.15), (0.0, 0.00, 0.10), energy=85.0, size=1.10, color=(0.95, 0.98, 1.00))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 68.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.02
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


def aim_camera(pos, target) -> None:
    cam_obj.location = Vector(pos)
    cam_obj.rotation_euler = (Vector(target) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()


# Elevated 3/4 front-right hero angle showing vibrant glare-free XPR UI, StatusLight, LevelControl bubble,
# crystal-clear glass draft shield, SmartGrid stainless pan, rear MonoBloc tower & top sliding door!
aim_camera((0.635, -1.10, 0.440), (0.00, -0.015, -0.012))

# Save canonical .blend in CLOSED resting pose
DOOR_ROOT.location = Vector((0.0, 0.0, 0.0))
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "xpr205_balance.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path}")

# Render 1: CLOSED State (1280 x 960 Cycles CPU + OIDN)
closed_png = EVIDENCE_DIR / "xpr205_closed.png"
scene.render.filepath = str(closed_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] CLOSED saved: {closed_png}")

aim_camera((0,-.380,.218), tuple(TERM_CENTER_1TO1))
scene.render.filepath = str(EVIDENCE_DIR/'xpr205_terminal.png')
bpy.ops.render.render(write_still=True)

# Render 2: OPEN State (top glass draft-shield door slid backward +0.142 m along +Y!)
# Slightly more elevated angle (+Z = 0.56) so BOTH the wide-open vertical chamber opening down to the
# SmartGrid pan AND the slid-back glass resting neatly over the rear MonoBloc deck read unmistakably!
DOOR_ROOT.location = Vector((0.0, DOOR_TRAVEL_1TO1, 0.0))
for slide in SIDE_ROOTS.values():
    slide.location.y = SIDE_TRAVEL
aim_camera((0.54, -0.87, 0.96), (0.00, -0.005, -0.008))
bpy.context.view_layer.update()

open_png = EVIDENCE_DIR / "xpr205_open.png"
scene.render.filepath = str(open_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] OPEN saved: {open_png}")

# Restore closed state in memory
for slide in SIDE_ROOTS.values():
    slide.location.y = 0
DOOR_ROOT.location = Vector((0.0, 0.0, 0.0))

total_static_tris = sum(s["tris"] for s in static_submeshes)
total_door_tris = sum(s["tris"] for s in door_submeshes)
print(
    f"XPR205_BUILD_COMPLETE | static_objs={len(static_submeshes)} ({total_static_tris} tris) "
    f"| door_objs={len(door_submeshes)} ({total_door_tris} tris) "
    f"| bounds_min={[round(c, 6) for c in overall_min]} bounds_max={[round(c, 6) for c in overall_max]}"
)
