"""Studio-grade, manual-grounded, mechanically articulated 3D asset builder
for the Eppendorf Centrifuge 5425 R (Refrigerated Microcentrifuge with FA-24x2 Rotor,
device_type = "centrifuge").

Blender 5.3 compatible (zero legacy mesh.use_auto_smooth calls).
Run:
  "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" --background --python build_asset.py

Outputs are stored under the configured asset build root.
"""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

# ---------------------------------------------------------------------------
# Directories & Verified Commercial Specifications (1:1 metric, front = -Y)
# ---------------------------------------------------------------------------
SOURCE_ROOT = Path(__file__).resolve().parent
RESEARCH = json.loads((SOURCE_ROOT / "equipment_research.json").read_text(encoding="utf-8"))
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "centrifuge"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Verified Eppendorf Centrifuge 5425 R (Refrigerated) outer dimensions: 290 x 480 x 260 mm
REAL_W = 0.290
REAL_D = 0.480
REAL_H = 0.260
Z_BOTTOM = -0.130
Z_TOP = +0.130

# All collision and visual geometry uses metres without a display-fit scale.
TARGET_SIZE = (REAL_W, REAL_D, REAL_H)
NORM_SCALE = 1.0
NORM_SIZE = TARGET_SIZE
HOUSING_HALF_WIDTH = REAL_W / 2 - 0.001  # allow 1 mm for louvers on both sides

# Rotor chamber & FA-24x2 24-place fixed-angle rotor geometry (1:1 meters)
ROTOR_X = 0.0
ROTOR_Y = -0.044
Z_DECK = +0.082
Z_BOWL_FLOOR = -0.010
BOWL_R = 0.0985          # 197 mm ID refrigerated OptiBowl chamber
ROTOR_OUTER_R = 0.0870   # FA-24x2 anodized aluminum drum (84 mm max tube radius)
ROTOR_BORE_RING_R = 0.0620
ROTOR_TOP_Z = +0.0540
NUM_TUBE_BORES = 24

# Rear-hinged top safety lid kinematics (1:1 meters)
HINGE_ORIGIN_1TO1 = Vector((0.0, +0.076, +0.116))
HINGE_AXIS = (-1.0, 0.0, 0.0)
HINGE_OPEN_RAD = 1.45  # ~83.1 deg open
# Figure and product image show a smooth lid. Contact target is the
# midpoint of the white front brow, not a protruding handle.
LID_CONTACT = Vector((0.0, -0.145, +0.106))

# Front-accessible rotor tube loading slot (k=0 at -90 deg -> y = -0.106 <= 0, clear of rear open lid!)
SAMPLE_PORT_1TO1 = Vector((ROTOR_X, ROTOR_Y - ROTOR_BORE_RING_R, ROTOR_TOP_Z))

# Sloped front control fascia plane geometry:
#   Bottom edge: (y = -0.2394, z = -0.048) -> Top edge: (y = -0.162, z = +0.066)
PANEL_Y0, PANEL_Z0 = -0.2394, -0.048
PANEL_Y1, PANEL_Z1 = -0.162, +0.066
_PDY = PANEL_Y1 - PANEL_Y0  # +0.076
_PDZ = PANEL_Z1 - PANEL_Z0  # +0.114
PANEL_LEN = math.hypot(_PDY, _PDZ)  # 0.13701 m
PANEL_TILT = math.atan2(_PDY, _PDZ)  # 0.5880 rad (~33.69 deg from vertical)
PANEL_UP = Vector((0.0, _PDY / PANEL_LEN, _PDZ / PANEL_LEN))
PANEL_OUT = Vector((0.0, -_PDZ / PANEL_LEN, _PDY / PANEL_LEN))


def panel_pt(x: float, s_up: float, out_off: float = 0.0) -> Vector:
    """Return 1:1 world point on sloped front control panel at lateral x, distance s_up up slope, offset out_off."""
    return Vector((
        x,
        PANEL_Y0 + s_up * PANEL_UP.y + out_off * PANEL_OUT.y,
        PANEL_Z0 + s_up * PANEL_UP.z + out_off * PANEL_OUT.z,
    ))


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
scene.cycles.samples = int(os.getenv("SCIENCEGYM_RENDER_SAMPLES", "48"))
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
scene.cycles.transmission_bounces = 4

scene.render.resolution_x = 1280
scene.render.resolution_y = 960
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

# Clean bright laboratory product photography tone mapping (crisp white contrast + deep darks)
scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.85

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.34, 0.38, 0.44, 1.0)
bg.inputs[1].default_value = 0.46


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
    bump_scale: float = 240.0,
    alpha: float = 1.0,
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
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.12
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
        bmp.inputs["Distance"].default_value = 0.00010
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.90, 0.24 + 0.55 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.92, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


# Authentic Eppendorf Centrifuge 5425 R Palette
EPP_WHITE = make_material("eppendorf_lab_white", (0.91, 0.92, 0.935), metallic=0.04, roughness=0.30, coat=0.14, bump_strength=0.018)
EPP_COOL_GRAY = make_material("eppendorf_cool_gray", (0.74, 0.77, 0.80), metallic=0.06, roughness=0.38, coat=0.08)
EPP_ROYAL_BLUE = make_material("eppendorf_royal_blue", (0.02, 0.27, 0.62), metallic=0.10, roughness=0.28, coat=0.20)
EPP_BLUE_ACCENT = make_material("eppendorf_bright_blue", (0.06, 0.42, 0.82), metallic=0.08, roughness=0.26, coat=0.18)
EPP_NAVY_TEXT = make_material("eppendorf_navy_text", (0.05, 0.12, 0.24), metallic=0.05, roughness=0.32)
DARK_PLINTH = make_material("dark_charcoal_plinth", (0.18, 0.20, 0.24), metallic=0.10, roughness=0.44, bump_strength=0.035)
DARK_RUBBER = make_material("vibration_rubber", (0.08, 0.09, 0.10), metallic=0.0, roughness=0.78)
DARK_RECESS = make_material("dark_shadow_recess", (0.05, 0.06, 0.08), metallic=0.05, roughness=0.60)
SMOKED_VIEWPORT = make_material("smoked_monitoring_glass", (0.03, 0.05, 0.085), metallic=0.05, roughness=0.18, coat=0.22)

# Refrigerated OptiBowl & FA-24x2 Rotor Metals
BRUSHED_STAINLESS = make_material("brushed_stainless_steel", (0.78, 0.81, 0.84), metallic=0.94, roughness=0.23, bump_strength=0.035, bump_scale=420.0)
POLISHED_STEEL = make_material("polished_stainless_spindle", (0.88, 0.90, 0.93), metallic=0.98, roughness=0.12)
ROTOR_ANODIZED = make_material("fa24x2_anodized_aluminum", (0.32, 0.36, 0.42), metallic=0.88, roughness=0.25, bump_strength=0.025, bump_scale=380.0)
ROTOR_BORE_INTERIOR = make_material("fa24x2_bore_cavity", (0.035, 0.042, 0.052), metallic=0.45, roughness=0.55)
WHITE_TEXT = make_material("crisp_white_legend", (0.94, 0.96, 0.98), metallic=0.02, roughness=0.28)

# Backlit Blue LCD & Status LEDs
LCD_BACKLIGHT_BLUE = make_material(
    "lcd_backlit_blue",
    (0.24, 0.68, 0.96),
    metallic=0.0,
    roughness=0.14,
    coat=0.35,
    emission_srgb=(0.24, 0.68, 0.98),
    emission_strength=1.55,
)
LCD_DARK_DIGIT = make_material("lcd_dark_navy_digits", (0.03, 0.07, 0.16), metallic=0.0, roughness=0.25)
KEY_GREEN = make_material("rear_power_green", (0.10, 0.54, 0.28), metallic=0.05, roughness=0.30, coat=0.12)


# ---------------------------------------------------------------------------
# Hierarchy & Mesh Authoring Helpers (Blender 5.3 Clean API)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("EPPENDORF_CENTRIFUGE_5425R", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Eppendorf Centrifuge 5425 R"
ROOT_OBJ["device_type"] = "centrifuge"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN_1TO1
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
DOOR_PIVOT["joint_kind"] = "hinge"
DOOR_PIVOT["joint_axis"] = list(HINGE_AXIS)
DOOR_PIVOT["joint_range_rad"] = [0.0, HINGE_OPEN_RAD]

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
    bevel: float = 0.001,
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
    obj.location = (Vector(pos) - HINGE_ORIGIN_1TO1) if group == "door" else Vector(pos)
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
    verts: int = 48,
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
    _set_smooth_by_angle(mesh, smooth_all=False)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - HINGE_ORIGIN_1TO1) if group == "door" else Vector(pos)
    obj.rotation_euler = rot
    if bevel > 0.0:
        bev = obj.modifiers.new("Bevel", "BEVEL")
        bev.width = min(bevel, height * 0.35, radius * 0.35)
        bev.segments = 2
        bev.limit_method = "ANGLE"
        bev.angle_limit = math.radians(35.0)
        bev.use_clamp_overlap = True
    return _register_part(obj, name, mat, group, role)


def make_revolved(
    name: str,
    profile_rz: list[tuple[float, float]],
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    segments: int = 64,
    closed: bool = True,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Create a clean manifold lathe/revolved solid around local Z from a 2D (r, z) profile."""
    bm = bmesh.new()
    n_p = len(profile_rz)
    rings: list[list] = []
    for r, z in profile_rz:
        ring = []
        for s in range(segments):
            ang = 2.0 * math.pi * s / segments
            ring.append(bm.verts.new((r * math.cos(ang), r * math.sin(ang), z)))
        rings.append(ring)
    bm.verts.ensure_lookup_table()

    count_loops = n_p if closed else (n_p - 1)
    for i in range(count_loops):
        r0 = rings[i]
        r1 = rings[(i + 1) % n_p]
        for s in range(segments):
            s_next = (s + 1) % segments
            v0, v1, v2, v3 = r0[s], r0[s_next], r1[s_next], r1[s]
            try:
                bm.faces.new((v0, v1, v2, v3))
            except ValueError:
                pass
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.85
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - HINGE_ORIGIN_1TO1) if group == "door" else Vector(pos)
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    extrude: float = 0.0003,
    align_x: str = "CENTER",
    resolution_u: int = 3,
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
    fobj.location = (Vector(pos) - HINGE_ORIGIN_1TO1) if group == "door" else Vector(pos)
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(fobj.evaluated_get(dg))
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (Vector(pos) - HINGE_ORIGIN_1TO1) if group == "door" else Vector(pos)
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")


def bake_modifiers(obj: bpy.types.Object) -> None:
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    new_mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    obj.modifiers.clear()
    old_mesh = obj.data
    obj.data = new_mesh
    bpy.data.meshes.remove(old_mesh, do_unlink=True)


# ===========================================================================
# 1. STATIC CHASSIS, RUBBER FEET, PLINTH, MAIN HOUSING, LOUVERS & REAR PANEL
# ===========================================================================

# 1A. Four Rubber Vibration-Damping Feet (flush bottom at Z = -0.130 m)
for sx in (-1, 1):
    for sy_tag, fy in (("front", -0.182), ("rear", +0.186)):
        fx = sx * 0.110
        make_cylinder(
            f"rubber_foot_{sx}_{sy_tag}",
            radius=0.017,
            height=0.014,
            pos=(fx, fy, Z_BOTTOM + 0.007),
            mat=DARK_RUBBER,
            verts=32,
            bevel=0.0018,
            role="vibration_foot",
        )
        make_cylinder(
            f"foot_steel_collar_{sx}_{sy_tag}",
            radius=0.015,
            height=0.003,
            pos=(fx, fy, Z_BOTTOM + 0.0155),
            mat=BRUSHED_STAINLESS,
            verts=32,
            bevel=0.0004,
            role="vibration_foot",
        )

# 1B. Dark Cool-Charcoal Lower Refrigeration Plinth & Shadow Seam
make_box(
    "lower_refrigeration_plinth",
    size=(0.278, 0.464, 0.028),
    pos=(0.0, 0.0, -0.103),
    mat=DARK_PLINTH,
    bevel=0.006,
    segments=3,
    role="base_plinth",
)
make_box(
    "plinth_shadow_seam",
    size=(0.272, 0.456, 0.008),
    pos=(0.0, 0.0, -0.090),
    mat=DARK_RECESS,
    bevel=0.0015,
    segments=2,
    role="base_plinth",
)

# 1C. Sculpted Eppendorf Lab-White Main Housing with Real Recessed Cylindrical Rotor Bowl
def build_main_housing() -> bpy.types.Object:
    bm = bmesh.new()
    # Authentic Eppendorf 5425 R Y-Z side silhouette (X in [-0.144, +0.144]):
    # Vertical front chin -> 33.7-deg sloped front control console -> horizontal rotor deck
    # -> recessed rear hinge channel -> elevated rear refrigeration compressor housing
    profile_yz = [
        (-0.2394, -0.090),  # 0: bottom-front chin
        (-0.2394, -0.048),  # 1: bottom of sloped control panel
        (-0.162, +0.066),  # 2: top of sloped control panel
        (-0.158, +0.082),  # 3: front lip of horizontal rotor deck
        (+0.070, +0.082),  # 4: rear edge of horizontal rotor deck
        (+0.074, +0.100),  # 5: front wall of recessed hinge channel
        (+0.098, +0.100),  # 6: back of recessed hinge channel
        (+0.108, +0.116),  # 7: front shoulder of rear compressor bay
        (+0.240, +0.116),  # 8: rear top corner of compressor bay
        (+0.240, -0.090),  # 9: bottom-rear
    ]
    v_left = [bm.verts.new((-HOUSING_HALF_WIDTH, y, z)) for y, z in profile_yz]
    v_right = [bm.verts.new((+HOUSING_HALF_WIDTH, y, z)) for y, z in profile_yz]
    bm.faces.new(list(reversed(v_left)))
    bm.faces.new(v_right)
    n = len(profile_yz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((v_left[i], v_left[j], v_right[j], v_right[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    mesh = bpy.data.meshes.new("eppendorf_main_housing_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("eppendorf_main_housing", mesh)
    scene.collection.objects.link(obj)
    for p in obj.data.polygons:
        p.use_smooth = True

    # Crisp Eppendorf industrial-design outer corner fillets
    bev = obj.modifiers.new("OuterBevel", "BEVEL")
    bev.width = 0.0055
    bev.segments = 4
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(12.0)
    bev.use_clamp_overlap = True
    bake_modifiers(obj)

    # Boolean-subtract the REAL circular refrigerated OptiBowl rotor cavity (r = 98.5 mm, depth = 92 mm)
    bm_cut = bmesh.new()
    bmesh.ops.create_cone(
        bm_cut,
        cap_ends=True,
        cap_tris=False,
        segments=72,
        radius1=BOWL_R + 0.0004,
        radius2=BOWL_R + 0.0004,
        depth=0.140,
    )
    cut_mesh = bpy.data.meshes.new("bowl_cutter_mesh")
    bm_cut.to_mesh(cut_mesh)
    bm_cut.free()
    cutter = bpy.data.objects.new("bowl_cutter_tmp", cut_mesh)
    scene.collection.objects.link(cutter)
    cutter.location = Vector((ROTOR_X, ROTOR_Y, Z_BOWL_FLOOR + 0.070))

    b_mod = obj.modifiers.new("BowlCut", "BOOLEAN")
    b_mod.operation = "DIFFERENCE"
    b_mod.solver = "EXACT"
    b_mod.object = cutter
    bake_modifiers(obj)

    bpy.data.objects.remove(cutter, do_unlink=True)
    bpy.data.meshes.remove(cut_mesh, do_unlink=True)

    # Keep large planar panels crisp and bevel fillets silky smooth
    for p in obj.data.polygons:
        nx, ny, nz = abs(p.normal.x), abs(p.normal.y), abs(p.normal.z)
        # Check cardinal planes AND the sloped control panel plane
        dot_panel = abs(p.normal.dot(PANEL_OUT))
        is_flat = (nx > 0.992) or (ny > 0.992) or (nz > 0.992) or (dot_panel > 0.992)
        p.use_smooth = not is_flat

    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False
    return _register_part(obj, "eppendorf_main_housing", EPP_WHITE, "static", "main_chassis")


build_main_housing()

# 1D. Subtle Cool-Gray Architectural Side Body Line Trim & Side Compressor Cooling Louvers
for side, sx in (("left", -1), ("right", 1)):
    x_face = sx * (HOUSING_HALF_WIDTH)
    # Recessed dark cooling louver backing frame on rear compressor flank (0.2 mm proud of white flank)
    make_box(
        f"side_vent_recess_{side}",
        size=(0.0024, 0.118, 0.132),
        pos=(x_face - sx * 0.0010, +0.168, +0.006),
        mat=DARK_RECESS,
        bevel=0.0006,
        segments=2,
        role="cooling_vent",
    )
    # 11 precision angled horizontal cooling intake slats (0.8 mm proud of dark recess -> razor-sharp ribs!)
    for li in range(11):
        lz = -0.050 + li * 0.0112
        make_box(
            f"side_vent_slat_{side}_{li:02d}",
            size=(0.0024, 0.110, 0.0040),
            pos=(x_face - sx * 0.0002, +0.168, lz),
            mat=EPP_COOL_GRAY,
            bevel=0.0005,
            segments=2,
            role="cooling_vent",
        )
    # Front-side recessed benchtop lifting grip pocket near plinth
    make_box(
        f"side_grip_pocket_{side}",
        size=(0.0030, 0.092, 0.014),
        pos=(x_face - sx * 0.0012, -0.055, -0.072),
        mat=DARK_RECESS,
        bevel=0.0010,
        segments=2,
        role="ergonomic_grip",
    )

# 1F. Rear Compressor Service Panel (+Y <= +0.240): Exhaust Fan Grille, IEC Mains, Rocker Switch, USB
make_box(
    "rear_service_plate",
    size=(0.240, 0.004, 0.168),
    pos=(0.0, +0.2365, +0.008),
    mat=DARK_PLINTH,
    bevel=0.0016,
    segments=2,
    role="rear_panel",
)
# Circular refrigeration exhaust fan grille (left-center rear)
make_cylinder(
    "rear_exhaust_cavity",
    radius=0.046,
    height=0.004,
    pos=(-0.052, +0.2375, +0.018),
    mat=DARK_RECESS,
    verts=40,
    bevel=0.0004,
    rot=(math.pi / 2.0, 0.0, 0.0),
    role="cooling_fan",
)
for ri, rg in enumerate((0.014, 0.026, 0.038, 0.046)):
    g = make_revolved(
        f"rear_fan_guard_{ri}",
        [(rg - 0.0013, -0.0010), (rg + 0.0013, -0.0010), (rg + 0.0013, +0.0010), (rg - 0.0013, +0.0010)],
        pos=(-0.052, +0.2388, +0.018),
        mat=BRUSHED_STAINLESS,
        segments=36,
        role="cooling_fan",
    )
    g.rotation_euler = (math.pi / 2.0, 0.0, 0.0)
# IEC C14 mains socket + illuminated green power rocker + service USB port + stainless rating plate
make_box("rear_iec_socket", (0.036, 0.005, 0.028), (+0.072, +0.2375, -0.038), DARK_RECESS, bevel=0.0008, role="electrical_port")
make_box("rear_power_rocker", (0.020, 0.006, 0.026), (+0.032, +0.2370, -0.038), KEY_GREEN, bevel=0.0008, role="power_switch")
make_box("rear_usb_service", (0.016, 0.004, 0.010), (+0.072, +0.2378, +0.024), BRUSHED_STAINLESS, bevel=0.0004, role="data_port")
make_box("rear_rating_plate", (0.064, 0.002, 0.030), (+0.062, +0.2385, +0.062), EPP_COOL_GRAY, bevel=0.0006, role="rating_plate")


# ===========================================================================
# 2. FRONT SLOPED CONTROL CONSOLE: BRANDING, BACKLIT BLUE LCD & FOIL KEYPAD
# ===========================================================================
PANEL_BOX_ROT = (-PANEL_TILT, 0.0, 0.0)
PANEL_TXT_ROT = (math.pi / 2.0 - PANEL_TILT, 0.0, 0.0)

# Figure 5-1, keypad variant. Locations inferred from the drawing, not measured.
for name, text, x in [('eppendorf', 'eppendorf', -0.101), ('model', 'Centrifuge 5425 R', 0.084)]:
    make_text_mesh('brand_' + name, text, (x, -0.23964, -0.072), 0.010, EPP_NAVY_TEXT)

make_box("control_panel_foil_frame", (0.266, 0.0036, 0.104), panel_pt(0, 0.068, 0.0012),
         EPP_WHITE, bevel=0.0016, rot=PANEL_BOX_ROT, role="control_panel")
make_box("lcd_glass_bezel", (0.143, 0.0032, 0.021), panel_pt(0, 0.092, 0.0026),
         DARK_RECESS, bevel=0.0012, rot=PANEL_BOX_ROT, role="lcd_display")
make_box("lcd_backlit_screen", (0.140, 0.0022, 0.018), panel_pt(0, 0.092, 0.0036),
         LCD_BACKLIGHT_BLUE, bevel=0.0006, rot=PANEL_BOX_ROT, role="lcd_display")


def foil_text(name, text, x, y, size, ink=EPP_NAVY_TEXT, height=0.0048):
    make_text_mesh(name, text, panel_pt(x, y, height), size, ink,
                   rot=PANEL_TXT_ROT, extrude=0.00008, resolution_u=2)


BUTTONS_1TO1 = {}
KEY_FACES = {}
OPEN_TEAL = make_material("foil_open_teal", (0.22, 0.72, 0.78), roughness=0.37)


def foil_key(name, x, y, labels, face=EPP_ROYAL_BLUE, radius=0.0082, direction=0):
    # Key face and contact point share the same dimensions and local frame.
    if name in BUTTONS_1TO1:
        raise ValueError(f"Duplicate physical control {name}")
    KEY_FACES[name] = {"radius_m": radius, "depth_m": .0016}
    BUTTONS_1TO1[name] = panel_pt(x, y, 0.0046)
    make_cylinder("foil_key_" + name, radius, 0.0016, panel_pt(x, y, 0.0038),
                  face, rot=PANEL_TXT_ROT, bevel=0.0003, role="push_button")
    ink = EPP_NAVY_TEXT if face == EPP_WHITE else WHITE_TEXT
    if face == EPP_WHITE:
        make_cylinder("foil_rim_" + name, radius + 0.00045, 0.0005, panel_pt(x, y, 0.0033),
                      EPP_NAVY_TEXT, rot=PANEL_TXT_ROT, bevel=0.0001, role="control_panel")
    if direction:
        make_cylinder("arrow_" + name, 0.0045, 0.00025, panel_pt(x, y, 0.00475),
                      ink, verts=3, rot=(PANEL_TXT_ROT[0], 0, 0) if direction > 0
                      else (PANEL_TXT_ROT[0] + math.pi, 0, 0), bevel=0, role="control_panel")
    else:
        size = 0.0054 if radius > 0.01 else 0.0044
        for i, label in enumerate(labels):
            foil_text(f"legend_{name}_{i}", label, x, y + (0.5 * (len(labels) - 1) - i) * size, size, ink)


foil_key('MENU_ENTER', -0.107, 0.099, ['menu', 'enter'])
foil_key('MENU_DOWN', -0.107, 0.078, [], direction=-1)
foil_key('RPM_RCF', -0.086, 0.065, ['rpm', 'rcf'], EPP_WHITE)
foil_key('FAST_TEMP', -0.086, 0.044, ['fast', 'temp'], EPP_WHITE)
for field, x, display in [('TIME', -0.043, '05:00'), ('TEMP', 0, '4 °C'), ('SPEED', 0.043, '15000 rpm')]:
    foil_text('lcd_' + field, display, x, 0.092, 0.0084, LCD_DARK_DIGIT, 0.0050)
    foil_text('title_' + field, field.lower(), x, 0.078, 0.0054, height=0.00325)
    foil_key(field + '_UP', x, 0.065, [], direction=1)
    foil_key(field + '_DOWN', x, 0.044, [], direction=-1)
foil_key('OPEN', 0.110, 0.099, ['open'], OPEN_TEAL)
foil_key('SHORT', 0.093, 0.078, ['short'])
foil_key('START_STOP', 0.110, 0.055, ['start', 'stop'], EPP_BLUE_ACCENT, 0.012)
if set(BUTTONS_1TO1) != set(RESEARCH['control_panel_and_ui']['buttons']):
    raise ValueError("Model and evidence disagree on keypad controls")


# ===========================================================================
# 3. RECESSED REFRIGERATED OPTIBOWL CHAMBER & 24-PLACE FA-24x2 ROTOR (STATIC)
# ===========================================================================

# 3A. Stainless-Steel Refrigerated OptiBowl Liner, Rim Flange & Gasket Channel
optibowl_profile = [
    # Inner floor around central drive spindle aperture
    (0.0160, Z_BOWL_FLOOR - 0.002),
    (BOWL_R + 0.0005, Z_BOWL_FLOOR - 0.002),
    # Outer vertical jacket wall (matches boolean cavity)
    (BOWL_R + 0.0005, Z_DECK + 0.0005),
    # Machined stainless top bezel rim resting flush atop the white deck
    (BOWL_R + 0.0090, Z_DECK + 0.0005),
    (BOWL_R + 0.0090, Z_DECK + 0.0022),
    (BOWL_R + 0.0074, Z_DECK + 0.0034),
    (BOWL_R - 0.0020, Z_DECK + 0.0034),
    (BOWL_R - 0.0038, Z_DECK + 0.0014),
    # Inner cylindrical refrigerated stainless steel bowl wall with subtle curved bottom cove
    (BOWL_R - 0.0038, Z_BOWL_FLOOR + 0.012),
    (BOWL_R - 0.0090, Z_BOWL_FLOOR + 0.004),
    (BOWL_R - 0.0180, Z_BOWL_FLOOR + 0.0015),
    (0.0160, Z_BOWL_FLOOR + 0.0015),
]
make_revolved(
    "optibowl_stainless_liner",
    optibowl_profile,
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=BRUSHED_STAINLESS,
    segments=72,
    role="rotor_chamber",
)

# Dark elastomer perimeter lid-seal gasket seated in the rim step around the OptiBowl
deck_gasket_profile = [
    (BOWL_R + 0.0092, Z_DECK + 0.0002),
    (BOWL_R + 0.0132, Z_DECK + 0.0002),
    (BOWL_R + 0.0132, Z_DECK + 0.0028),
    (BOWL_R + 0.0092, Z_DECK + 0.0028),
]
make_revolved(
    "optibowl_deck_gasket",
    deck_gasket_profile,
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=DARK_RUBBER,
    segments=72,
    role="chamber_gasket",
)

# Twin front motorized safety lid-lock striker slots cleanly centered on front-left & front-right deck flats
for side, sx in (("L", -1), ("R", 1)):
    make_box(
        f"lid_lock_striker_bezel_{side}",
        size=(0.018, 0.0085, 0.0022),
        pos=(sx * 0.098, -0.140, Z_DECK + 0.0008),
        mat=BRUSHED_STAINLESS,
        bevel=0.0005,
        segments=2,
        role="safety_interlock",
    )
    make_box(
        f"lid_lock_striker_slot_{side}",
        size=(0.012, 0.0040, 0.0026),
        pos=(sx * 0.098, -0.140, Z_DECK + 0.0014),
        mat=DARK_RECESS,
        bevel=0.0003,
        segments=2,
        role="safety_interlock",
    )

# Central Stainless Motor Drive Hub & Spindle Shaft rising from OptiBowl Floor
spindle_profile = [
    (0.0006, Z_BOWL_FLOOR),
    (0.0220, Z_BOWL_FLOOR),
    (0.0220, Z_BOWL_FLOOR + 0.008),
    (0.0155, Z_BOWL_FLOOR + 0.012),
    (0.0155, +0.0620),
    (0.0095, +0.0660),
    (0.0006, +0.0660),
]
make_revolved(
    "motor_drive_spindle",
    spindle_profile,
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=POLISHED_STEEL,
    segments=48,
    role="drive_spindle",
)

BORE_R = RESEARCH["rotor_and_sample_interface"]["tube_bore_diameter_mm"] / 2000
BORE_TILT = math.radians(RESEARCH["rotor_and_sample_interface"]["rotor_fixed_angle_deg"])
BORE_DEPTH = (.084 - ROTOR_BORE_RING_R) / math.sin(BORE_TILT)


def slot_frame(k):
    angle = 2 * math.pi * k / NUM_TUBE_BORES
    origin = Vector((ROTOR_X + ROTOR_BORE_RING_R * math.sin(angle),
                     ROTOR_Y - ROTOR_BORE_RING_R * math.cos(angle), ROTOR_TOP_Z))
    return origin, Matrix.Rotation(angle, 3, "Z") @ Matrix.Rotation(-BORE_TILT, 3, "X")


# 3B. 24-Place FA-24x2 Fixed-Angle Anodized Aluminum Rotor with 24 REAL 45-deg Microtube Bores!
def build_fa24x2_rotor() -> bpy.types.Object:
    # Machined anodized aluminum rotor body (r = 87 mm, z in [+0.005, +0.054])
    rotor_profile = [
        (0.0155, +0.0050),
        (0.0720, +0.0050),
        (0.0855, +0.0135),  # 45-deg aerodynamic lower chamfer skirt
        (ROTOR_OUTER_R, +0.0220),
        (ROTOR_OUTER_R, +0.0365),
        # Sloped upper shoulder hosting the 24 angled microtube bores
        (0.0765, +0.0490),
        (0.0680, ROTOR_TOP_Z),
        (0.0410, ROTOR_TOP_Z),
        # Recessed central hub pocket
        (0.0385, +0.0450),
        (0.0155, +0.0450),
    ]
    rotor = make_revolved(
        "fa24x2_rotor_body",
        rotor_profile,
        pos=(ROTOR_X, ROTOR_Y, 0.0),
        mat=ROTOR_ANODIZED,
        segments=72,
        role="fa24x2_rotor",
    )
    # Add dark anodized bore cavity material as slot 1 so boolean transfers it cleanly to bore walls!
    rotor.data.materials.append(ROTOR_BORE_INTERIOR)

    bm_cut = bmesh.new()
    bore_r, bore_len = BORE_R, BORE_DEPTH + .009
    for k in range(NUM_TUBE_BORES):
        origin, rot = slot_frame(k)
        rot_m = rot.to_4x4()
        rot_m.translation = origin + rot @ Vector((0, 0, .009 - bore_len/2))
        ret = bmesh.ops.create_cone(
            bm_cut,
            cap_ends=True,
            cap_tris=False,
            segments=18,
            radius1=bore_r,
            radius2=bore_r,
            depth=bore_len,
            matrix=rot_m,
        )
        # Ensure all cutter faces carry material index 0 on cutter (mapped to ROTOR_BORE_INTERIOR)
        for v in ret["verts"]:
            for f in v.link_faces:
                f.material_index = 0

    bmesh.ops.recalc_face_normals(bm_cut, faces=bm_cut.faces)
    cut_mesh = bpy.data.meshes.new("fa24x2_bores_cutter_mesh")
    bm_cut.to_mesh(cut_mesh)
    bm_cut.free()
    cut_mesh.materials.append(ROTOR_BORE_INTERIOR)

    cutter_obj = bpy.data.objects.new("fa24x2_bores_cutter_tmp", cut_mesh)
    scene.collection.objects.link(cutter_obj)

    bool_m = rotor.modifiers.new("Bore24Cut", "BOOLEAN")
    bool_m.operation = "DIFFERENCE"
    bool_m.solver = "EXACT"
    bool_m.object = cutter_obj
    bake_modifiers(rotor)

    bpy.data.objects.remove(cutter_obj, do_unlink=True)
    bpy.data.meshes.remove(cut_mesh, do_unlink=True)

    # Crisp shading: flat on top deck, smooth on curved cylindrical surfaces
    for p in rotor.data.polygons:
        p.use_smooth = abs(p.normal.z) < 0.96

    return rotor


build_fa24x2_rotor()

# Operating manual pp. 27–28: the detachable QuickLock lid is absent for loading.
make_cylinder("rotor_retaining_nut", radius=.0156, height=.015, pos=(ROTOR_X, ROTOR_Y, .048),
              mat=POLISHED_STEEL, verts=12, bevel=.0005, role="rotor_fastener")

# Crisp top laser-etched model marking on front rotor face ("FA-24x2", clear of all 24 bores!)
make_text_mesh(
    "rotor_label_fa24x2",
    "FA-24x2",
    pos=(ROTOR_X, ROTOR_Y - 0.0512, ROTOR_TOP_Z + 0.0003),
    size=0.0042,
    mat=WHITE_TEXT,
    rot=(0.0, 0.0, 0.0),
    extrude=0.00018,
    align_x="CENTER",
    resolution_u=2,
)

# 3D. Static Rear Hinge Clevis Brackets & Stainless Hinge Pins (inside rear hinge channel!)
for side, sx in (("L", -1), ("R", 1)):
    hx = sx * 0.078
    # Base saddle inside recessed hinge gutter (z = +0.100)
    make_box(
        f"hinge_static_saddle_{side}",
        size=(0.038, 0.020, 0.005),
        pos=(hx, HINGE_ORIGIN_1TO1.y + 0.004, +0.102),
        mat=DARK_PLINTH,
        bevel=0.0010,
        segments=2,
        role="hinge_mount",
    )
    # Pair of static clevis ears flanking each movable lid knuckle
    for ear_tag, ex_off in (("out", -0.0145), ("in", +0.0145)):
        make_box(
            f"hinge_clevis_stem_{side}_{ear_tag}",
            size=(0.006, 0.012, 0.014),
            pos=(hx + ex_off, HINGE_ORIGIN_1TO1.y, +0.1095),
            mat=BRUSHED_STAINLESS,
            bevel=0.0008,
            segments=2,
            role="hinge_mount",
        )
        make_cylinder(
            f"hinge_clevis_eye_{side}_{ear_tag}",
            radius=0.0062,
            height=0.006,
            pos=(hx + ex_off, HINGE_ORIGIN_1TO1.y, HINGE_ORIGIN_1TO1.z),
            mat=BRUSHED_STAINLESS,
            verts=32,
            bevel=0.0005,
            rot=(0.0, math.pi / 2.0, 0.0),
            role="hinge_mount",
        )
    # Continuous polished stainless hinge pivot pin
    make_cylinder(
        f"hinge_pivot_pin_{side}",
        radius=0.0028,
        height=0.040,
        pos=(hx, HINGE_ORIGIN_1TO1.y, HINGE_ORIGIN_1TO1.z),
        mat=POLISHED_STEEL,
        verts=28,
        bevel=0.0004,
        rot=(0.0, math.pi / 2.0, 0.0),
        role="hinge_pin",
    )


# ===========================================================================
# 4. ARTICULATED HINGED TOP SAFETY LID (`door_assembly`)
#    Hinged at (0.0, +0.076, +0.116), axis [-1, 0, 0], range [0.0, 1.45] rad
# ===========================================================================

# 4A. Sculpted Contoured White Outer Lid Shell with Recessed Underside Chamber Pocket
def build_hinged_lid_shell() -> bpy.types.Object:
    bm = bmesh.new()
    # Sleek forward-sloping crowned Y-Z profile of Eppendorf 5425 R safety lid (x in [-0.143, +0.143])
    # Crown leaves clearance for the monitoring window; rear clears hinge channel across full 0 -> 83.1 deg swing!
    lid_w = 0.286
    profile_yz = [
        (-0.158, +0.084),  # 0: front underside seat on rotor deck
        (-0.162, +0.094),  # 1: front nose chamfer
        (-0.128, +0.118),  # 2: sloped front brow
        (-0.068, +0.1278),  # 3: front crown
        (+0.028, +0.1278),  # 4: rear crown
        (+0.072, +0.122),  # 5: rear chamfered hinge tail
        (+0.070, +0.084),  # 6: rear underside seat on rotor deck
    ]
    v_left = [bm.verts.new((-lid_w * 0.5, y, z)) for y, z in profile_yz]
    v_right = [bm.verts.new((+lid_w * 0.5, y, z)) for y, z in profile_yz]
    bm.faces.new(list(reversed(v_left)))
    bm.faces.new(v_right)
    n = len(profile_yz)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((v_left[i], v_left[j], v_right[j], v_right[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    mesh = bpy.data.meshes.new("safety_lid_outer_shell_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("safety_lid_outer_shell", mesh)
    scene.collection.objects.link(obj)
    for p in obj.data.polygons:
        p.use_smooth = True

    bev = obj.modifiers.new("LidBevel", "BEVEL")
    bev.width = 0.0055
    bev.segments = 4
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(10.0)
    bev.use_clamp_overlap = True
    bake_modifiers(obj)

    # Boolean-subtract the underside circular OptiBowl clearance pocket (r = 99 mm, z from +0.084 to +0.104)
    bm_cut = bmesh.new()
    bmesh.ops.create_cone(
        bm_cut,
        cap_ends=True,
        cap_tris=False,
        segments=64,
        radius1=0.0990,
        radius2=0.0990,
        depth=0.044,
    )
    cut_mesh = bpy.data.meshes.new("lid_underside_cutter_mesh")
    bm_cut.to_mesh(cut_mesh)
    bm_cut.free()
    cutter = bpy.data.objects.new("lid_underside_cutter_tmp", cut_mesh)
    scene.collection.objects.link(cutter)
    cutter.location = Vector((ROTOR_X, ROTOR_Y, +0.082))

    b_mod = obj.modifiers.new("LidPocketCut", "BOOLEAN")
    b_mod.operation = "DIFFERENCE"
    b_mod.solver = "EXACT"
    b_mod.object = cutter
    bake_modifiers(obj)

    bpy.data.objects.remove(cutter, do_unlink=True)
    bpy.data.meshes.remove(cut_mesh, do_unlink=True)

    # Shift vertices into hinge-local frame cleanly via object offset before parenting to DOOR_PIVOT!
    for v in obj.data.vertices:
        v.co -= HINGE_ORIGIN_1TO1
    obj.data.update()
    obj.location = Vector((0.0, 0.0, 0.0))

    for p in obj.data.polygons:
        nx, ny, nz = abs(p.normal.x), abs(p.normal.y), abs(p.normal.z)
        p.use_smooth = not ((nx > 0.992) or (ny > 0.992) or (nz > 0.992))

    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False
    return _register_part(obj, "safety_lid_outer_shell", EPP_WHITE, "door", "hinged_safety_lid")


build_hinged_lid_shell()

# 4B. Top Circular Stroboscopic Monitoring Window Port (centered directly over rotor axis!)
make_revolved(
    "lid_viewport_bezel",
    [(0.0205, +0.1270), (0.0265, +0.1270), (0.0265, +0.1288), (0.0245, +0.1300), (0.0205, +0.1300)],
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=EPP_COOL_GRAY,
    segments=56,
    group="door",
    role="monitoring_window",
)
make_cylinder(
    "lid_viewport_smoked_glass",
    radius=0.0204,
    height=0.0020,
    pos=(ROTOR_X, ROTOR_Y, +0.1284),
    mat=SMOKED_VIEWPORT,
    verts=56,
    bevel=0.0003,
    group="door",
    role="monitoring_window",
)

# 4C. Underside Brushed Stainless-Steel OptiBowl Acoustic Lid Liner & Rubber Gasket Seal
#     (Clearly displayed when lid hinges open 83 deg!)
lid_liner_profile = [
    (0.0010, +0.1025),
    (0.0360, +0.1025),
    (0.0440, +0.0985),
    (0.0880, +0.0985),
    (0.0940, +0.0865),
    (0.0985, +0.0842),
    (0.1035, +0.0842),
    (0.1035, +0.0868),
    (0.0975, +0.0868),
    (0.0920, +0.1020),
    (0.0390, +0.1020),
    (0.0340, +0.1055),
    (0.0010, +0.1055),
]
make_revolved(
    "lid_underside_stainless_liner",
    lid_liner_profile,
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=BRUSHED_STAINLESS,
    segments=72,
    group="door",
    role="lid_inner_liner",
)
# Underside black elastomer perimeter sealing gasket ring
lid_gasket_profile = [
    (0.0990, +0.0826),
    (0.1045, +0.0826),
    (0.1050, +0.0846),
    (0.0985, +0.0846),
]
make_revolved(
    "lid_underside_rubber_gasket",
    lid_gasket_profile,
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=DARK_RUBBER,
    segments=64,
    group="door",
    role="lid_gasket",
)
# Underside central QuickLock clearance dome trim ring
make_revolved(
    "lid_underside_center_ring",
    [(0.0345, +0.0980), (0.0378, +0.0980), (0.0378, +0.1028), (0.0345, +0.1028)],
    pos=(ROTOR_X, ROTOR_Y, 0.0),
    mat=POLISHED_STEEL,
    segments=48,
    group="door",
    role="lid_inner_liner",
)
# Twin underside steel safety interlock latch hooks engaging the front deck striker slots cleanly
for side, sx in (("L", -1), ("R", 1)):
    make_box(
        f"lid_interlock_hook_{side}",
        size=(0.0085, 0.0038, 0.0085),
        pos=(sx * 0.098, -0.140, +0.0820),
        mat=POLISHED_STEEL,
        bevel=0.0008,
        segments=2,
        group="door",
        role="safety_interlock",
    )

# 4E. Rear Movable Hinge Arms & Central Knuckle Barrels (nest cleanly inside static clevis brackets!)
for side, sx in (("L", -1), ("R", 1)):
    hx = sx * 0.078
    make_box(
        f"lid_hinge_arm_{side}",
        size=(0.021, 0.018, 0.009),
        pos=(hx, HINGE_ORIGIN_1TO1.y - 0.008, HINGE_ORIGIN_1TO1.z),
        mat=BRUSHED_STAINLESS,
        bevel=0.0014,
        segments=2,
        group="door",
        role="hinge_knuckle",
    )
    make_cylinder(
        f"lid_hinge_knuckle_{side}",
        radius=0.0058,
        height=0.021,
        pos=(hx, HINGE_ORIGIN_1TO1.y, HINGE_ORIGIN_1TO1.z),
        mat=BRUSHED_STAINLESS,
        verts=32,
        bevel=0.0005,
        rot=(0.0, math.pi / 2.0, 0.0),
        group="door",
        role="hinge_knuckle",
    )


# ===========================================================================
# 5. EXPORT CLEAN GLB + NORMALIZED MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 5A. Export compact GLB of instrument only (CLOSED pose, before studio lights/floor!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "eppendorf5425r_centrifuge.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 5B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Exact Hinge-Local Origin!)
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
        mats_list = [m.name if m else "eppendorf_lab_white" for m in mesh.materials] or ["eppendorf_lab_white"]

        # Pre-transform all vertices into normalized shifted frame once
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

        # Bucket per-triangle by polygon material_index (handles multi-material boolean rotor cleanly!)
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
            # Remap only referenced vertices to keep OBJ files compact!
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
        lines = [f"# Eppendorf Centrifuge 5425 R {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.90, 0.91, 0.92, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"centrifuge/{fn}",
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
door_subs, d_min, d_max = _export_group_objs(
    DOOR_PARTS, "door", HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR
)

print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door hinge-local min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")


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


# Hollow recessed rotor-chamber collision boxes in normalized local frame:
#   - Lower solid refrigeration compressor & motor chassis below bowl floor, inset at console
#   - Rear full-height compressor bay behind rotor chamber (y in [+0.068, +0.238])
#   - Left & right upper insulated chamber rim walls (|x| in [0.100, 0.143])
#   - Front sloped control console & front rim wall (y in [-0.2394, -0.154])
#   - Lower rotor support below the angled sample seats.
collision_boxes = [
    make_cbox("lower_compressor_motor_chassis", -0.143, +0.143, -0.2394, +0.238, Z_BOTTOM, PANEL_Z0),
    make_cbox("chassis_under_bowl", -0.143, +0.143, -0.154, +0.238, PANEL_Z0, Z_BOWL_FLOOR),
    make_cbox("rear_compressor_housing", -0.143, +0.143, +0.098, +0.238, Z_BOWL_FLOOR, +0.114),
    make_cbox("rotor_rim_wall_left", -0.143, -0.100, -0.154, +0.068, Z_BOWL_FLOOR, Z_DECK),
    make_cbox("rotor_rim_wall_right", +0.100, +0.143, -0.154, +0.068, Z_BOWL_FLOOR, Z_DECK),
    make_cbox("front_console_lip", -0.143, +0.143, PANEL_Y1, -0.154, PANEL_Z1, +0.072),
    make_cbox("rotor_base", -0.085, +0.085, -0.129, +0.041, Z_BOWL_FLOOR, +0.024),
]

# The legacy upright front box buried the entire sloped keypad. Keep each
# strip inside the fascia profile, using the upper edge as its front limit.
for index in range(16):
    z0 = PANEL_Z0 + index * _PDZ / 16
    z1 = PANEL_Z0 + (index + 1) * _PDZ / 16
    y0 = PANEL_Y0 + (index + 1) * _PDY / 16
    collision_boxes.append(make_cbox(f"fascia_{index}", -0.143, 0.143, y0, -0.154, z0, z1))
for key, center in BUTTONS_1TO1.items():
    point = norm_pt(center)
    for box in collision_boxes:
        if all(abs(p - c) <= h for p, c, h in zip(point, box["pos"], box["half_size"])):
            raise ValueError(f"Button {key} buried inside {box['name']}")

closed_bounds_m = [
    round(max(s_max[i], d_max[i] + HINGE_ORIGIN_1TO1[i]) -
          min(s_min[i], d_min[i] + HINGE_ORIGIN_1TO1[i]), 6)
    for i in range(3)
]
if max(abs(a - b) for a, b in zip(closed_bounds_m, TARGET_SIZE)) > 0.0001:
    raise ValueError(f"Closed model exceeds 0.1 mm envelope tolerance: {closed_bounds_m}")

def export_loading_model():
    """Use the split OBJ frames directly. The safety lid is unlocked for loading."""
    def vec(values):
        return " ".join(f"{x:.10g}" for x in values)

    xml = ET.Element("mujoco", model="eppendorf_5425r_loading")
    ET.SubElement(xml, "compiler", angle="radian")
    ET.SubElement(xml, "option", timestep="0.0002", integrator="implicitfast")
    assets = ET.SubElement(xml, "asset")
    base = ET.SubElement(ET.SubElement(xml, "worldbody"), "body", name="centrifuge")
    lid = ET.SubElement(base, "body", name="safety_lid", pos=vec(HINGE_ORIGIN_1TO1), gravcomp="1")
    ET.SubElement(lid, "inertial", mass=".72", pos="0 -.119 -.011", diaginertia=".015 .006 .020")
    ET.SubElement(lid, "joint", name="lid_angle", type="hinge", axis=vec(HINGE_AXIS),
                  range=vec((0, HINGE_OPEN_RAD)), damping=".07", frictionloss=".035", solreflimit=".001 1")
    ET.SubElement(ET.SubElement(xml, "sensor"), "jointpos", name="lid_angle_rad", joint="lid_angle")
    for parent, parts in ((base, static_subs), (lid, door_subs)):
        for part in parts:
            path = Path(part["obj"])
            ET.SubElement(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
            ET.SubElement(parent, "geom", type="mesh", mesh=path.stem, rgba=vec(part["rgba"]),
                          contype="0", conaffinity="0", mass="0", group="2")

    def contact(parent, name, pos, size, kind="box", **attrs):
        ET.SubElement(parent, "geom", name=name, type=kind, pos=vec(pos), size=vec(size),
                      group="3", rgba="0 0 0 0", solref=".001 1", solimp=".999 .9999 .00001", **attrs)

    for box in collision_boxes:
        contact(base, box["name"], box["pos"], box["half_size"])
    for name, pos, size in (
        ("lid_shell", (0, -.030, .105), (.142, .097, .021)),
        ("lid_lip", (0, -.143, .090), (.142, .015, .006)),
    ):
        contact(lid, name, Vector(pos) - HINGE_ORIGIN_1TO1, size)
    tilt = math.atan2(.024, .034)
    contact(lid, "lid_brow", LID_CONTACT - HINGE_ORIGIN_1TO1 - Vector((0, -math.sin(tilt), math.cos(tilt))) * .002,
            (.142, .0208, .002), euler=vec((tilt, 0, 0)))
    for name, pt in (("lift_edge", Vector((0, -.151, .084))), ("close_brow", LID_CONTACT)):
        ET.SubElement(lid, "site", name=name, pos=vec(pt - HINGE_ORIGIN_1TO1), size=".001", group="4")

    # A shared frame for the visual cut, opening and four planar guide faces.
    # The outer (-Y) wall starts lower along the axis to clear the rotor top.
    contact(base, "rotor_center", (ROTOR_X, ROTOR_Y, .039), (.049, .015), "cylinder")
    r, t = BORE_R, .00075
    for k in range(NUM_TUBE_BORES):
        origin, rotation = slot_frame(k)
        tag = f"slot_{k + 1:02d}"
        seat = ET.SubElement(base, "body", name=tag, pos=vec(origin), quat=vec(rotation.to_quaternion()))
        ET.SubElement(seat, "site", name=tag, size=".001", group="4")
        for face, x, y, hx, hy, start in (
            ("left", -r-t, 0, t, r, r), ("right", r+t, 0, t, r, r),
            ("outer", 0, -r-t, r+2*t, t, r+2*t), ("inner", 0, r+t, r+2*t, t, -r),
        ):
            contact(seat, tag + "_" + face, (x, y, -(BORE_DEPTH + start)/2),
                    (hx, hy, (BORE_DEPTH - start)/2), friction=".25 .001 .0001", priority="1")
        contact(seat, tag + "_stop", (0, 0, -BORE_DEPTH-t), (r, r, t))

    ET.indent(xml)
    path = HUB_EXPORT_DIR / "centrifuge.xml"
    ET.ElementTree(xml).write(path, encoding="utf-8", xml_declaration=True)
    return {
        "mjcf": path.name, "state": "unlatched, stationary FA-24x2 without rotor lid",
        "lid_joint": "lid_angle", "lid_sites": ["lift_edge", "close_brow"],
        "slot_sites": [f"slot_{k + 1:02d}" for k in range(NUM_TUBE_BORES)],
        "slot_frame": "Mouth at site origin. Insert along local -Z. Opposite slot offset 12.",
        "tube_od_m": .011, "guide_width_m": 2*BORE_R, "seat_depth_m": BORE_DEPTH,
    }


articulation = {
    "operation_model": export_loading_model(),
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "centrifuge",
    "commercial_model": "Eppendorf Centrifuge 5425 R",
    "manual_source": "assets/eppendorf5425r_centrifuge_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "closed_mesh_extents_m": closed_bounds_m,
    "control_outward_normal": list(PANEL_OUT),
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN_1TO1),
        "handle_closed_local_m": norm_pt(LID_CONTACT),
        "contact_type": "smooth_lid_brow",
        "has_protruding_handle": False,
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT_1TO1),
    "control_faces": KEY_FACES,
    "buttons_local_m": {k: norm_pt(v) for k, v in BUTTONS_1TO1.items()},
    "collision_boxes_local": collision_boxes,
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 6. BRIGHT CLEAN STUDIO CYCLORAMA & DUAL-STATE CYCLES RENDERS (1280x960)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.52, 0.56, 0.61), metallic=0.02, roughness=0.58)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((16.0, 16.0, 0.02)), verts=bm_fl.verts)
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


add_area_light("KeySoftboxFrontLeft", (-0.85, -1.05, 1.35), (0.0, -0.02, 0.03), energy=92.0, size=1.25, color=(1.0, 0.995, 0.98))
add_area_light("RimSoftboxRight", (1.25, -0.05, 1.15), (0.0, -0.02, 0.04), energy=98.0, size=0.90, color=(0.94, 0.98, 1.0))
add_area_light("FillSoftboxRearLeft", (-1.05, 0.90, 0.95), (0.0, 0.0, 0.02), energy=54.0, size=1.20, color=(0.91, 0.95, 1.0))
add_area_light("RotorChamberAccent", (0.14, -0.34, 1.08), (ROTOR_X, ROTOR_Y, 0.04), energy=42.0, size=0.45, color=(1.0, 1.0, 1.0))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 54.0
cam_data.clip_start = 0.05
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

# Save native .blend in CLOSED pose (compact compressed)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "eppendorf5425r_centrifuge.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

target = panel_pt(0, 0.068)
cam_obj.location = target + PANEL_OUT * 0.46
cam_obj.rotation_euler = (-PANEL_OUT).to_track_quat("-Z", "Y").to_euler()
scene.render.resolution_y = 580
scene.render.filepath = str(EVIDENCE_DIR / "eppendorf5425r_panel.png")
bpy.ops.render.render(write_still=True)
scene.render.resolution_y = 960

# Render 1: CLOSED pose (sleek 3/4 hero angle showcasing sloped foil control panel, backlit LCD & contoured lid)
cam_closed_pos = Vector((0.55, -0.92, 0.45))
cam_closed_tgt = Vector((0.0, -0.02, 0.008))
cam_obj.location = cam_closed_pos
cam_obj.rotation_euler = (cam_closed_tgt - cam_closed_pos).to_track_quat("-Z", "Y").to_euler()

closed_png = EVIDENCE_DIR / "eppendorf5425r_closed.png"
scene.render.filepath = str(closed_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] CLOSED saved: {closed_png}")

# Render 2: OPEN pose (+1.45 rad around axis [-1, 0, 0] == Euler X = -1.45 rad!)
# Elevated 3/4 angle showcasing ALL 24 angled microtube bores on the FA-24x2 rotor, retaining nut,
# brushed stainless OptiBowl interior, 83-deg open lid with stainless underside liner & gasket, and backlit LCD!
DOOR_PIVOT.rotation_euler = (-HINGE_OPEN_RAD, 0.0, 0.0)
bpy.context.view_layer.update()
contact_open_world = DOOR_PIVOT.matrix_world @ (LID_CONTACT - HINGE_ORIGIN_1TO1)
print(f"[VERIFY] Open lid contact 1:1 world pos (should rise in +Z): {tuple(round(c, 4) for c in contact_open_world)}")

cam_open_pos = Vector((0.56, -0.96, 0.84))
cam_open_tgt = Vector((0.0, -0.02, 0.068))
cam_obj.location = cam_open_pos
cam_obj.rotation_euler = (cam_open_tgt - cam_open_pos).to_track_quat("-Z", "Y").to_euler()

open_png = EVIDENCE_DIR / "eppendorf5425r_open.png"
scene.render.filepath = str(open_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] OPEN saved: {open_png}")

DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
print("EPPENDORF_5425R_BUILD_COMPLETE")
