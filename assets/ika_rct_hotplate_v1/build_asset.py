"""Studio-grade, manual-grounded 3D asset builder for the
IKA RCT basic Safety Control Magnetic Hotplate Stirrer
(device_type = "hotplate_stirrer").

Target environment: Blender 5.3+ (headless --background --python build_asset.py)
Zero legacy mesh.use_auto_smooth calls (uses smooth shading + Bevel + WeightedNormal).

Outputs are stored under the configured asset build root.
Legacy 0003810000 panel reference: see equipment_research.json.
Coordinate convention:
  - Right-handed Z-up, front facing -Y, centered in XY at (0, 0).
  - Official 1:1 IKA RCT basic Safety Control envelope: W = 160 mm (X), D = 270 mm (Y), H = 85 mm (Z),
    with 135 mm circular brushed aluminum-alloy heating plate framed by chamfered dark thermal isolator.
  - Metric export at unit scale, bench z=-0.0425 m and plate z=+0.0425 m.
  - Open-top architecture (`door_mechanism`: null, `has_lid`: False):
    - `sample_port_local_m` dead-center on top of the 135 mm circular heating plate, 100% unobstructed;
    - Standalone MJCF adds passive rotary and axial joints for C and D.
    - The static import retains its original box proxies and resting cap centers.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import xml.etree.ElementTree as ET

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

# ---------------------------------------------------------------------------
# Paths & Verified Official IKA RCT basic Specifications (1:1 Metric, Z-Up)
# ---------------------------------------------------------------------------
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "hotplate_stirrer"

for d in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Official IKA RCT basic outer dimensions (160 W x 270 D x 85 H mm)
REAL_W = 0.160  # 160.0 mm (X in [-0.080, +0.080])
REAL_D = 0.270  # 270.0 mm (Y in [-0.135, +0.135], front = -Y)
REAL_H = 0.085  # 85.0 mm from bottom of rubber feet flush on bench to heating plate top

TARGET_SIZE = NORM_SIZE = (REAL_W, REAL_D, REAL_H)
NORM_SCALE = 1.0
Z_BOTTOM = -0.5 * REAL_H
Z_PLATE_TOP = Z_BOTTOM + REAL_H

PLATE_DIAM = 0.1350
PLATE_RADIUS = PLATE_DIAM * 0.5   # 0.0675 m
PLATE_CENTER_Y = +0.0335          # Rear-biased circular plate leaving clean rear M10 boss shelf & front console
DECK_TOP_H = 0.0685               # Upper IKA royal blue horizontal deck height above bench (68.5 mm)

# Dead-center on top of the 135 mm circular aluminum heating plate (100% unobstructed from above!)
SAMPLE_PORT_1TO1 = Vector((0.0, PLATE_CENTER_Y, Z_PLATE_TOP))

# Sloped Front Blue Control Fascia (1:1 meters)
FASCIA_Y_BOT = -0.1330
FASCIA_H_BOT = 0.0265
FASCIA_Y_TOP = -0.0430
FASCIA_H_TOP = DECK_TOP_H
_f_dy = FASCIA_Y_TOP - FASCIA_Y_BOT   # +0.0920 m
_f_dh = FASCIA_H_TOP - FASCIA_H_BOT   # +0.0420 m
FASCIA_SLANT_H = math.hypot(_f_dy, _f_dh)       # 0.101134 m (101.1 mm)
FASCIA_TILT_RAD = math.atan2(_f_dh, _f_dy)      # 0.428301 rad (24.54 deg around +X)
FASCIA_CENTER_1TO1 = Vector((
    0.0,
    0.5 * (FASCIA_Y_BOT + FASCIA_Y_TOP),
    Z_BOTTOM + 0.5 * (FASCIA_H_BOT + FASCIA_H_TOP),
))
FASCIA_ROT_MAT = Matrix.Rotation(FASCIA_TILT_RAD, 3, "X")

# C and D in Fig. 1. Positions estimated from the product photograph.
KNOB_U = {"HEAT_PUSH": -0.016, "STIR_PUSH": 0.043}
KNOB_V = -0.021
CAP_TOP = 0.0021 + 0.0128 + 0.0024 / 2
BUTTONS_1TO1 = {key: FASCIA_CENTER_1TO1 + FASCIA_ROT_MAT @ Vector((u, KNOB_V, CAP_TOP))
                for key, u in KNOB_U.items()}

def h_to_z(h_m: float) -> float:
    """Convert height above bench surface (m) into 1:1 root Z coordinate."""
    return Z_BOTTOM + h_m


def deck_h_at_y(y: float) -> float:
    """Upper die-cast body top surface height above bench along Y (flat rear deck + sloped front)."""
    if y >= FASCIA_Y_TOP:
        return DECK_TOP_H
    t = max(0.0, min(1.0, (y - FASCIA_Y_BOT) / (FASCIA_Y_TOP - FASCIA_Y_BOT)))
    return FASCIA_H_BOT + t * (FASCIA_H_TOP - FASCIA_H_BOT)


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
scene.render.image_settings.color_mode = "RGB"

scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.45

world = bpy.data.worlds.new("BrightStudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.94, 0.96, 0.99, 1.0)
bg.inputs[1].default_value = 0.48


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
    coat_roughness: float = 0.12,
    alpha: float = 1.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    noise_strength: float = 0.0,
    noise_scale: float = 360.0,
    radial_brushed: bool = False,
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
        bsdf.inputs["Coat Roughness"].default_value = coat_roughness
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength

    if radial_brushed:
        # Authentic circular lathe-turned brushed aluminum-alloy micro-grain
        tc = nt.nodes.new("ShaderNodeTexCoord")
        wave = nt.nodes.new("ShaderNodeTexWave")
        wave.wave_type = "RINGS"
        wave.rings_direction = "Z"
        wave.wave_profile = "SIN"
        wave.inputs["Scale"].default_value = 42.0
        wave.inputs["Distortion"].default_value = 0.4
        wave.inputs["Detail"].default_value = 4.0
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 480.0
        noise.inputs["Detail"].default_value = 5.0
        mix_h = nt.nodes.new("ShaderNodeMath")
        mix_h.operation = "MULTIPLY_ADD"
        mix_h.inputs[1].default_value = 0.55
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.045
        bump.inputs["Distance"].default_value = 0.00010
        nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(wave.outputs["Fac"], mix_h.inputs[0])
        nt.links.new(noise.outputs["Fac"], mix_h.inputs[2])
        nt.links.new(mix_h.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    elif noise_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 4.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = noise_strength
        bump.inputs["Distance"].default_value = 0.00012
        nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in rgba_mj],
        "specular": round(min(0.92, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


# Authentic IKA RCT basic Safety Control Palette (rich German industrial royal cobalt blue & matte charcoal)
MAT_IKA_ROYAL_BLUE = make_material(
    "ika_royal_blue_diecast",
    (0.026, 0.205, 0.525),
    metallic=0.18,
    roughness=0.38,
    coat=0.15,
    coat_roughness=0.20,
    noise_strength=0.036,
    noise_scale=440.0,
)
MAT_IKA_BLUE_CAP = make_material(
    "ika_knob_blue_cap",
    (0.022, 0.255, 0.640),
    metallic=0.32,
    roughness=0.26,
    coat=0.25,
)
MAT_CHARCOAL_MATTE = make_material(
    "ika_charcoal_matte",
    (0.115, 0.132, 0.160),
    metallic=0.12,
    roughness=0.48,
    noise_strength=0.042,
    noise_scale=380.0,
)
MAT_DARK_ANODIZED = make_material(
    "ika_dark_anodized",
    (0.090, 0.105, 0.128),
    metallic=0.58,
    roughness=0.34,
)
MAT_RUBBER = make_material(
    "ika_epdm_rubber",
    (0.050, 0.055, 0.064),
    metallic=0.0,
    roughness=0.78,
    noise_strength=0.045,
    noise_scale=500.0,
)
MAT_WHITE_CERAMIC = make_material(
    "ika_white_ceramic_collar",
    (0.955, 0.962, 0.975),
    metallic=0.0,
    roughness=0.16,
    coat=0.52,
    coat_roughness=0.07,
)
MAT_HEATING_PLATE_ALU = make_material(
    "ika_brushed_alu_plate",
    (0.61, 0.65, 0.70),
    metallic=0.88,
    roughness=0.27,
    radial_brushed=True,
)
MAT_LASER_RING = make_material(
    "ika_plate_centering_ring",
    (0.20, 0.23, 0.27),
    metallic=0.55,
    roughness=0.42,
)
MAT_STAINLESS_STEEL = make_material(
    "ika_stainless_steel",
    (0.84, 0.87, 0.90),
    metallic=0.95,
    roughness=0.18,
    noise_strength=0.018,
    noise_scale=520.0,
)
MAT_BRUSHED_SILVER = make_material(
    "ika_brushed_silver_trim",
    (0.70, 0.74, 0.78),
    metallic=0.85,
    roughness=0.26,
)
MAT_GOLD_PIN = make_material(
    "ika_din_brass_pin",
    (0.86, 0.68, 0.22),
    metallic=0.95,
    roughness=0.20,
)
MAT_SAFETY_YELLOW = make_material(
    "ika_safety_limit_yellow",
    (0.96, 0.78, 0.05),
    metallic=0.02,
    roughness=0.28,
    coat=0.22,
)
MAT_LED_GREEN = make_material(
    "ika_led_green",
    (0.08, 0.95, 0.42),
    metallic=0.0,
    roughness=0.14,
    emission_srgb=(0.08, 0.98, 0.44),
    emission_strength=4.6,
)
MAT_LED_AMBER = make_material(
    "ika_led_amber",
    (1.00, 0.62, 0.06),
    metallic=0.0,
    roughness=0.14,
    emission_srgb=(1.00, 0.60, 0.05),
    emission_strength=4.8,
)
MAT_LED_AMBER_HOT = make_material(
    "ika_led_hot_warning",
    (1.00, 0.46, 0.04),
    metallic=0.0,
    roughness=0.14,
    emission_srgb=(1.00, 0.44, 0.02),
    emission_strength=5.2,
)
MAT_LED_RED = make_material(
    "ika_led_red",
    (0.98, 0.16, 0.18),
    metallic=0.0,
    roughness=0.14,
    emission_srgb=(1.00, 0.16, 0.18),
    emission_strength=4.4,
)
MAT_POWER_ROCKER_GREEN = make_material(
    "ika_power_rocker_green",
    (0.06, 0.66, 0.28),
    metallic=0.0,
    roughness=0.22,
    coat=0.35,
    emission_srgb=(0.08, 0.78, 0.34),
    emission_strength=1.4,
)
MAT_WHITE_TXT = make_material(
    "ika_white_text",
    (0.97, 0.98, 1.00),
    metallic=0.0,
    roughness=0.26,
    emission_srgb=(0.96, 0.98, 1.00),
    emission_strength=1.15,
)
MAT_SUB_TXT = make_material(
    "ika_sub_text",
    (0.76, 0.82, 0.90),
    metallic=0.0,
    roughness=0.30,
    emission_srgb=(0.74, 0.80, 0.88),
    emission_strength=0.45,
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


ROOT_OBJ = make_empty("IKA_RCT_BASIC_HOTPLATE")
ROOT_OBJ["commercial_model"] = "IKA RCT basic Safety Control Magnetic Hotplate Stirrer"
ROOT_OBJ["device_type"] = "hotplate_stirrer"

STATIC_ROOT = make_empty("static_assembly", parent=ROOT_OBJ)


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


def add_box(name: str, size, pos, mat, parent, bevel: float = 0.0012, segments: int = 2, rot=None) -> bpy.types.Object:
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


def add_cyl(
    name: str,
    radius: float,
    height: float,
    pos,
    mat,
    parent,
    rot=None,
    segs: int = 36,
    bevel: float = 0.0005,
    radius2: float | None = None,
) -> bpy.types.Object:
    r2 = radius if radius2 is None else radius2
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=radius,
        radius2=r2,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = abs(poly.normal.z) < 0.65

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0 and abs(radius - r2) < 1e-5:
        b = min(bevel, radius * 0.22, height * 0.24)
        if b > 1e-5:
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = 2
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(40.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_revolved_ring(
    name: str,
    rz_profile: list[tuple[float, float]],
    pos,
    mat,
    parent,
    segs: int = 64,
    closed_profile: bool = True,
    rot=None,
) -> bpy.types.Object:
    """Create a smooth axisymmetric ring/collar/plate by revolving a closed (r, z) polygon around +Z."""
    bm = bmesh.new()
    n_p = len(rz_profile)
    rings: list[list[bmesh.types.BMVert]] = []
    for s in range(segs):
        ang = 2.0 * math.pi * s / segs
        ca, sa = math.cos(ang), math.sin(ang)
        ring = [bm.verts.new((r * ca, r * sa, z)) for r, z in rz_profile]
        rings.append(ring)

    p_end = n_p if closed_profile else n_p - 1
    for s in range(segs):
        sn = (s + 1) % segs
        for p in range(p_end):
            pn = (p + 1) % n_p
            v0, v1, v2, v3 = rings[s][p], rings[sn][p], rings[sn][pn], rings[s][pn]
            try:
                bm.faces.new((v0, v1, v2, v3))
            except ValueError:
                pass

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False
    return obj


def add_knurled_cylinder(
    name: str,
    r_outer: float,
    r_inner: float,
    height: float,
    pos,
    mat,
    parent,
    flutes: int = 28,
    taper: float = 0.96,
    rot=None,
) -> bpy.types.Object:
    """Create a crisp physically knurled rotary knob grip barrel with alternating ridges & flutes."""
    bm = bmesh.new()
    n = flutes * 2
    hz = height * 0.5
    bot_ring = []
    top_ring = []
    for i in range(n):
        ang = 2.0 * math.pi * i / n
        r = r_outer if (i % 2 == 0) else r_inner
        ca, sa = math.cos(ang), math.sin(ang)
        bot_ring.append(bm.verts.new((r * ca, r * sa, -hz)))
        top_ring.append(bm.verts.new((r * taper * ca, r * taper * sa, +hz)))

    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bot_ring[i], bot_ring[j], top_ring[j], top_ring[i]))
    bm.faces.new(list(reversed(bot_ring)))
    bm.faces.new(top_ring)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    # Flat-shaded flutes catch crisp industrial specular highlights!
    for poly in mesh.polygons:
        poly.use_smooth = False

    return _bind(name, mesh, pos, mat, parent, rot=rot)


def _rounded_rect_pts(
    hw: float,
    y_front: float,
    y_rear: float,
    r_front: float,
    r_rear: float,
    arc_segs: int = 8,
    front_taper_x: float = 0.0,
) -> list[tuple[float, float]]:
    """Generate CCW perimeter (x, y) vertices for a sleek die-cast rounded-corner body planform."""
    hw_f = hw - front_taper_x
    rf = min(r_front, hw_f * 0.45)
    rr = min(r_rear, hw * 0.48)
    pts: list[tuple[float, float]] = []

    # 4 corner arcs in CCW order: front-right, rear-right, rear-left, front-left
    corners = [
        (+(hw_f - rf), y_front + rf, rf, -math.pi * 0.5, 0.0),
        (+(hw - rr), y_rear - rr, rr, 0.0, +math.pi * 0.5),
        (-(hw - rr), y_rear - rr, rr, +math.pi * 0.5, math.pi),
        (-(hw_f - rf), y_front + rf, rf, math.pi, math.pi * 1.5),
    ]
    for cx, cy, rad, a0, a1 in corners:
        for k in range(arc_segs + 1):
            ang = a0 + (a1 - a0) * (k / arc_segs)
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    return pts


def add_sculpted_body_loft(
    name: str,
    ring_specs: list[dict],
    mat,
    parent,
    arc_segs: int = 8,
) -> bpy.types.Object:
    """Loft a smooth multi-tier sculpted die-cast housing with rounded planform corners
    and optional sloped top surface height h(y)."""
    bm = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    for sp in ring_specs:
        xy_pts = _rounded_rect_pts(
            hw=sp["hw"],
            y_front=sp["y_front"],
            y_rear=sp["y_rear"],
            r_front=sp["r_front"],
            r_rear=sp["r_rear"],
            arc_segs=arc_segs,
            front_taper_x=sp.get("front_taper_x", 0.0),
        )
        z_fn = sp["z_fn"]
        rings.append([bm.verts.new((x, y, z_fn(x, y))) for x, y in xy_pts])

    n_pts = len(rings[0])
    for ri in range(len(rings) - 1):
        r0, r1 = rings[ri], rings[ri + 1]
        for i in range(n_pts):
            j = (i + 1) % n_pts
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))

    # Cap bottom cleanly
    bm.faces.new(list(reversed(rings[0])))

    # Cap top cleanly: split flat rear deck vs sloped front plane along y = FASCIA_Y_TOP
    # by adding a crisp crease ridge across the top if sloped, otherwise single flat cap
    top_ring = rings[-1]
    if any(sp.get("sloped_cap", False) for sp in ring_specs[-1:]):
        # Project an inner inset ring slightly below/on slope for super clean triangulation & shading
        sp_top = ring_specs[-1]
        z_fn = sp_top["z_fn"]
        # Add 2 clean crease points at left/right slope hinge (y = FASCIA_Y_TOP) to guarantee zero folding!
        # Instead of one non-planar ngon, stitch across left-to-right pairs ordered by Y!
        bm.faces.new(top_ring)
        # Triangulate the top ngon cleanly so the crease at y=FASCIA_Y_TOP stays razor-crisp!
        top_face = bm.faces[-1]
        bmesh.ops.triangulate(bm, faces=[top_face], quad_method="BEAUTY", ngon_method="BEAUTY")
    else:
        bm.faces.new(top_ring)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = True

    obj = _bind(name, mesh, (0.0, 0.0, 0.0), mat, parent)
    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False
    return obj


def add_uv_quad(name: str, w: float, h: float, pos, mat, parent, rot=None) -> bpy.types.Object:
    hw, hh = w * 0.5, h * 0.5
    verts = [(-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0)]
    faces = [(0, 1, 2, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for idx, uv in enumerate(((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))):
        uv_layer.data[idx].uv = uv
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
    extrude: float = 0.00014,
    offset: float = 0.0,
) -> bpy.types.Object:
    fc = bpy.data.curves.new(name, "FONT")
    fc.body = text
    fc.size = size
    fc.extrude = extrude
    fc.offset = offset
    fc.resolution_u = 2
    fc.align_x = align_x
    fc.align_y = "CENTER"
    obj = bpy.data.objects.new(name, fc)
    scene.collection.objects.link(obj)
    obj.location = Vector(pos)
    obj.rotation_euler = Euler(rot, "XYZ")
    obj.parent = parent
    obj.data.materials.append(mat)
    return obj


def add_7seg_string(
    name: str,
    text: str,
    center_uv: tuple[float, float],
    z_loc: float,
    digit_h: float,
    digit_w: float,
    spacing: float,
    mat,
    parent,
    italic_shear: float = 0.11,
) -> bpy.types.Object:
    """Build crisp authentic hexagonal-bar 3D 7-segment LED digits (e.g., '85.0', '500')
    in a single ultra-lightweight mesh — razor-sharp in both Cycles and MuJoCo!"""
    SEG_MAP = {
        "0": ("a", "b", "c", "d", "e", "f"),
        "1": ("b", "c"),
        "2": ("a", "b", "g", "e", "d"),
        "3": ("a", "b", "g", "c", "d"),
        "4": ("f", "g", "b", "c"),
        "5": ("a", "f", "g", "c", "d"),
        "6": ("a", "f", "e", "d", "c", "g"),
        "7": ("a", "b", "c"),
        "8": ("a", "b", "c", "d", "e", "f", "g"),
        "9": ("a", "b", "c", "d", "f", "g"),
    }

    # Compute total advance width for crisp horizontal centering
    advs = [spacing * 0.42 if ch == "." else spacing for ch in text]
    total_w = sum(advs)
    cursor = center_uv[0] - total_w * 0.5
    cv = center_uv[1]
    t = digit_h * 0.115  # segment thickness
    g = t * 0.28         # miter corner air gap
    hw = digit_w * 0.5
    hh = digit_h * 0.5
    thick_z = 0.00022

    bm = bmesh.new()

    def _add_poly(pts_2d: list[tuple[float, float]]) -> None:
        # Apply subtle authentic 7-segment LED italic slant
        bot = [bm.verts.new((u + (v - cv) * italic_shear, v, z_loc)) for u, v in pts_2d]
        top = [bm.verts.new((u + (v - cv) * italic_shear, v, z_loc + thick_z)) for u, v in pts_2d]
        n = len(pts_2d)
        bm.faces.new(top)
        bm.faces.new(list(reversed(bot)))
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((bot[i], bot[j], top[j], top[i]))

    def _horiz_bar(cx: float, cy: float, half_len: float) -> None:
        ht = t * 0.5
        tip = ht * 0.95
        _add_poly([
            (cx - half_len, cy),
            (cx - half_len + tip, cy - ht),
            (cx + half_len - tip, cy - ht),
            (cx + half_len, cy),
            (cx + half_len - tip, cy + ht),
            (cx - half_len + tip, cy + ht),
        ])

    def _vert_bar(cx: float, cy: float, half_len: float) -> None:
        ht = t * 0.5
        tip = ht * 0.95
        _add_poly([
            (cx, cy - half_len),
            (cx + ht, cy - half_len + tip),
            (cx + ht, cy + half_len - tip),
            (cx, cy + half_len),
            (cx - ht, cy + half_len - tip),
            (cx - ht, cy - half_len + tip),
        ])

    for ch, adv in zip(text, advs):
        cu = cursor + adv * 0.5
        if ch == ".":
            r = t * 0.62
            _add_poly([
                (cu - r, cv - hh - r * 0.1),
                (cu + r, cv - hh - r * 0.1),
                (cu + r, cv - hh + r * 1.9),
                (cu - r, cv - hh + r * 1.9),
            ])
        elif ch in SEG_MAP:
            segs = SEG_MAP[ch]
            hlen_h = hw - g
            hlen_v = hh * 0.5 - g
            if "a" in segs:
                _horiz_bar(cu, cv + hh, hlen_h)
            if "g" in segs:
                _horiz_bar(cu, cv, hlen_h)
            if "d" in segs:
                _horiz_bar(cu, cv - hh, hlen_h)
            if "f" in segs:
                _vert_bar(cu - hw, cv + hh * 0.5, hlen_v)
            if "b" in segs:
                _vert_bar(cu + hw, cv + hh * 0.5, hlen_v)
            if "e" in segs:
                _vert_bar(cu - hw, cv - hh * 0.5, hlen_v)
            if "c" in segs:
                _vert_bar(cu + hw, cv - hh * 0.5, hlen_v)
        cursor += adv

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    return _bind(name, mesh, (0.0, 0.0, 0.0), mat, parent)


# ===========================================================================
# 1. BUILD SCULPTED IKA ROYAL BLUE & CHARCOAL MATTE DIE-CAST ALUMINUM BODY
# ===========================================================================
def build_diecast_chassis(parent: bpy.types.Object) -> None:
    """Signature IKA RCT basic two-tone die-cast aluminum housing:
      - 4 EPDM anti-slip rubber feet strictly flush on bench (Z_BOTTOM);
      - Matte-charcoal tapered lower base pan with recessed cooling louvers & side power rocker switch;
      - Dark recessed waist shadow-seam reveal;
      - Signature IKA royal blue contoured sloped upper die-cast cowling."""

    # 1A. Four Anti-Slip EPDM Rubber Feet strictly flush at Z_BOTTOM (h = 0.0 .. 5.5 mm)
    foot_coords = [
        ("fl", -0.055, -0.105),
        ("fr", +0.055, -0.105),
        ("rl", -0.054, +0.100),
        ("rr", +0.054, +0.100),
    ]
    for ftag, fx, fy in foot_coords:
        add_cyl(
            f"rubber_foot_{ftag}",
            radius=0.0092,
            radius2=0.0108,
            height=0.0055,
            pos=(fx, fy, h_to_z(0.00275)),
            mat=MAT_RUBBER,
            parent=parent,
            segs=24,
            bevel=0.0,
        )
        add_cyl(
            f"rubber_foot_ring_{ftag}",
            radius=0.0114,
            height=0.0014,
            pos=(fx, fy, h_to_z(0.0056)),
            mat=MAT_CHARCOAL_MATTE,
            parent=parent,
            segs=24,
            bevel=0.0003,
        )

    # 1B. Lower Matte-Charcoal Die-Cast Base Pan (h = 5.5 mm up to waist seam 21..30 mm)
    def waist_h(y: float) -> float:
        t = max(0.0, min(1.0, (y - (-0.132)) / (0.134 - (-0.132))))
        return 0.0190 + 0.0115 * (t ** 0.75)

    add_sculpted_body_loft(
        "lower_charcoal_base_pan",
        [
            {"hw": 0.0725, "y_front": -0.1280, "y_rear": +0.1268, "r_front": 0.012, "r_rear": 0.028, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(0.0055)},
            {"hw": 0.0760, "y_front": -0.1310, "y_rear": +0.1296, "r_front": 0.013, "r_rear": 0.030, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(0.0090)},
            {"hw": 0.0785, "y_front": -0.1335, "y_rear": +0.1312, "r_front": 0.013, "r_rear": 0.031, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(waist_h(y) - 0.0010)},
            {"hw": 0.0762, "y_front": -0.1318, "y_rear": +0.1296, "r_front": 0.013, "r_rear": 0.030, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(waist_h(y) + 0.0012)},
        ],
        MAT_CHARCOAL_MATTE,
        parent,
        arc_segs=10,
    )

    # 1C. Crisp Dark Recessed Waist Gasket Shadow Seam
    add_sculpted_body_loft(
        "waist_gasket_seam",
        [
            {"hw": 0.0766, "y_front": -0.1322, "y_rear": +0.1300, "r_front": 0.013, "r_rear": 0.030, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(waist_h(y) - 0.0004)},
            {"hw": 0.0766, "y_front": -0.1322, "y_rear": +0.1300, "r_front": 0.013, "r_rear": 0.030, "front_taper_x": 0.002, "z_fn": lambda x, y: h_to_z(waist_h(y) + 0.0024)},
        ],
        MAT_DARK_ANODIZED,
        parent,
        arc_segs=10,
    )

    # 1D. Upper Signature IKA Royal Blue Sculpted Sloped Die-Cast Body Shell
    #     Carefully segmented in Y so the fold along y = FASCIA_Y_TOP (-0.041 m) is crisp & clean!
    #     We construct the upper body in two seamless matched sections (rear horizontal deck + front sloped nose)
    #     so every single top polygon is 100% planar with silky beveled chamfers!
    # Rear horizontal upper body (y in [FASCIA_Y_TOP, +0.1316], h from waist up to DECK_TOP_H = 68.5 mm)
    add_sculpted_body_loft(
        "upper_ika_blue_rear_shell",
        [
            {"hw": 0.0785, "y_front": FASCIA_Y_TOP - 0.0005, "y_rear": +0.1308, "r_front": 0.001, "r_rear": 0.031, "z_fn": lambda x, y: h_to_z(waist_h(y) + 0.0016)},
            {"hw": 0.0800, "y_front": FASCIA_Y_TOP - 0.0005, "y_rear": +0.1316, "r_front": 0.001, "r_rear": 0.032, "z_fn": lambda x, y: h_to_z(waist_h(y) + 0.0050)},
            {"hw": 0.0800, "y_front": FASCIA_Y_TOP - 0.0005, "y_rear": +0.1314, "r_front": 0.001, "r_rear": 0.032, "z_fn": lambda x, y: h_to_z(DECK_TOP_H - 0.0045)},
            {"hw": 0.0784, "y_front": FASCIA_Y_TOP - 0.0005, "y_rear": +0.1304, "r_front": 0.001, "r_rear": 0.031, "z_fn": lambda x, y: h_to_z(DECK_TOP_H - 0.0012)},
            {"hw": 0.0762, "y_front": FASCIA_Y_TOP - 0.0005, "y_rear": +0.1288, "r_front": 0.001, "r_rear": 0.030, "z_fn": lambda x, y: h_to_z(DECK_TOP_H)},
        ],
        MAT_IKA_ROYAL_BLUE,
        parent,
        arc_segs=10,
    )

    # Front sloped upper IKA Royal Blue console cowling (y in [-0.1350, FASCIA_Y_TOP], exact 24.54 deg top plane!)
    def sloped_h(y: float, offset: float = 0.0) -> float:
        t = max(0.0, min(1.0, (y - FASCIA_Y_BOT) / (FASCIA_Y_TOP - FASCIA_Y_BOT)))
        return FASCIA_H_BOT + t * (FASCIA_H_TOP - FASCIA_H_BOT) + offset

    add_sculpted_body_loft(
        "upper_ika_blue_front_wedge",
        [
            {"hw": 0.0785, "y_front": -0.1342, "y_rear": FASCIA_Y_TOP + 0.0010, "r_front": 0.013, "r_rear": 0.001, "front_taper_x": 0.0020, "z_fn": lambda x, y: h_to_z(waist_h(y) + 0.0016)},
            {"hw": 0.0800, "y_front": -0.1350, "y_rear": FASCIA_Y_TOP + 0.0010, "r_front": 0.013, "r_rear": 0.001, "front_taper_x": 0.0020, "z_fn": lambda x, y: h_to_z(min(sloped_h(y, -0.0038), waist_h(y) + 0.0055))},
            {"hw": 0.0800, "y_front": -0.1348, "y_rear": FASCIA_Y_TOP + 0.0010, "r_front": 0.013, "r_rear": 0.001, "front_taper_x": 0.0020, "z_fn": lambda x, y: h_to_z(sloped_h(y, -0.0035))},
            {"hw": 0.0784, "y_front": -0.1338, "y_rear": FASCIA_Y_TOP + 0.0010, "r_front": 0.012, "r_rear": 0.001, "front_taper_x": 0.0020, "z_fn": lambda x, y: h_to_z(sloped_h(y, -0.0010))},
            {"hw": 0.0762, "y_front": -0.1325, "y_rear": FASCIA_Y_TOP + 0.0010, "r_front": 0.011, "r_rear": 0.001, "front_taper_x": 0.0020, "z_fn": lambda x, y: h_to_z(sloped_h(y, 0.0))},
        ],
        MAT_IKA_ROYAL_BLUE,
        parent,
        arc_segs=10,
    )

    # 1E. Sculpted Side Matte-Charcoal Accent Inlays & Flush Cooling Vent Slats (Left & Right Flanks)
    for side in (-1.0, +1.0):
        stag = "l" if side < 0 else "r"
        # Sleek flush charcoal cooling grille strip with 6 fine recessed dark intake slots
        add_box(
            f"side_vent_frame_{stag}",
            (0.0018, 0.096, 0.0085),
            (side * 0.0766, +0.028, h_to_z(0.0168)),
            MAT_CHARCOAL_MATTE,
            parent,
            bevel=0.0005,
        )
        for li in range(6):
            ly = -0.011 + li * 0.0155
            add_box(
                f"side_louver_{stag}_{li}",
                (0.0010, 0.0072, 0.0054),
                (side * 0.0773, ly, h_to_z(0.0168)),
                MAT_RUBBER,
                parent,
                bevel=0.0002,
            )

    # A and B on the side illustrated by the manual. Positions approximate.
    sw_x = -0.0762
    sw_y = -0.0820
    sw_z = h_to_z(0.0168)
    add_box("main_pwr_bezel", (0.0040, 0.0220, 0.0125), (sw_x, sw_y, sw_z), MAT_DARK_ANODIZED, parent, bevel=0.0008)
    add_box(
        "main_pwr_rocker",
        (0.0042, 0.0162, 0.0086),
        (sw_x - 0.0006, sw_y, sw_z),
        MAT_CHARCOAL_MATTE,
        parent,
        bevel=0.0007,
        rot=(0.0, 0.0, math.radians(-8.0)),
    )

    add_cyl("safety_limit_B", .0048, .002, (-.078, -.110, sw_z),
            MAT_DARK_ANODIZED, parent, segs=24, rot=(0, math.pi/2, 0))
    add_box("safety_adjust_slot", (.0005,.006,.001), (-.079, -.110, sw_z),
            MAT_BRUSHED_SILVER, parent, bevel=.0001)

# 2. BUILD RAISED 135 MM CIRCULAR ALUMINUM HEATING PLATE & DARK BASE
# ===========================================================================
def build_heating_plate_assembly(parent: bpy.types.Object) -> None:
    """Iconic raised 135 mm circular brushed aluminum-alloy heating plate framed by
    a dark thermal isolator."""
    pc = (0.0, PLATE_CENTER_Y, 0.0)

    # 2A. Matte-Charcoal Thermal Isolation Shadow Ring sitting cleanly on upper IKA blue deck
    add_revolved_ring(
        "plate_thermal_shadow_ring",
        [
            (0.0640, h_to_z(DECK_TOP_H - 0.0008)),
            (0.0772, h_to_z(DECK_TOP_H - 0.0008)),
            (0.0768, h_to_z(DECK_TOP_H + 0.0018)),
            (0.0752, h_to_z(DECK_TOP_H + 0.0032)),
            (0.0640, h_to_z(DECK_TOP_H + 0.0032)),
        ],
        pc,
        MAT_CHARCOAL_MATTE,
        parent,
        segs=72,
    )

    # 2C. Recessed Dark-Anodized Heating Element Pedestal inside 1 mm thermal expansion gap
    add_cyl(
        "heating_element_pedestal",
        radius=0.0630,
        height=0.0090,
        pos=(0.0, PLATE_CENTER_Y, h_to_z(0.0735)),
        mat=MAT_DARK_ANODIZED,
        parent=parent,
        segs=48,
        bevel=0.0,
    )

    # 2D. 135.0 mm Circular Brushed Aluminum-Alloy Heating Plate (top surface strictly at Z_PLATE_TOP!)
    #     Revolved solid disc with crisp 3-step micro-chamfered top perimeter catching studio highlights!
    r_p = PLATE_RADIUS  # 0.0675 m exact!
    z_t = Z_PLATE_TOP
    add_revolved_ring(
        "circular_alu_heating_plate",
        [
            (0.0002, h_to_z(0.0762)),
            (r_p - 0.0012, h_to_z(0.0762)),
            (r_p, h_to_z(0.0774)),
            (r_p, z_t - 0.0016),
            (r_p - 0.0006, z_t - 0.0006),
            (r_p - 0.0016, z_t),
            (0.0002, z_t),
        ],
        pc,
        MAT_HEATING_PLATE_ALU,
        parent,
        segs=72,
    )


def build_front_control_panel(parent: bpy.types.Object) -> None:
    """Legacy RCT basic Safety Control with illustrative red LED values."""
    c_frame = make_empty(
        "front_control_panel_frame",
        loc=tuple(FASCIA_CENTER_1TO1),
        rot=(FASCIA_TILT_RAD, 0.0, 0.0),
        parent=parent,
    )


    add_box("blue_fascia", (.150,.094,.002), (0,0,.001), MAT_IKA_ROYAL_BLUE, c_frame, bevel=.0007)
    add_box("white_print", (.117,.043,.0002), (.013,.003,.0021), MAT_WHITE_TXT, c_frame, bevel=0.)
    add_box("led_window", (.101,.019,.0003), (.013,.011,.00235), MAT_RUBBER, c_frame, bevel=0.)
    add_box("header_rule", (.146,.00045,.0002), (0,.025,.0021), MAT_WHITE_TXT, c_frame, bevel=0.)
    # Printed warning outlines and indicator marks are not controls.
    for i, x in enumerate((-.066, -.055)):
        for j, (dx, dy, tilt) in enumerate(((0, -.003, 0), (-.0022, .0008, 60), (.0022, .0008, -60))):
            add_box(f"warning_{i}_{j}", (.009,.00065,.0002), (x+dx,.033+dy,.0022),
                    MAT_WHITE_TXT, c_frame, bevel=0., rot=(0,0,math.radians(tilt)))
        add_label(f"warning_icon_{i}", "!" if i == 0 else "|||", (x,.032,.0024), .0042, MAT_WHITE_TXT, c_frame)
    for i, y in enumerate((.018,.010)):
        add_cyl(f"indicator_{i}", .0011,.0003,(-.071,y,.0022), MAT_WHITE_TXT, c_frame, segs=16, bevel=0.)
    add_label("ika_logo", "IKA  RCT basic", (.041,.038,.00225), .0065, MAT_WHITE_TXT, c_frame)
    add_label("safety_brand", "safety control", (.047,.030,.00225), .0037, MAT_WHITE_TXT, c_frame)
    for tag, text, pos in [
            ("power", "Power", (-.059,.018)), ("safe", "Safe temp", (-.059,.010)),
            ("press", "On/Off", (.013,-.022)), ("push", "Push", (.013,-.027))]:
        add_label(tag, text, (*pos,.0023), .0034, MAT_WHITE_TXT, c_frame)
    for tag, text, pos in [
            ("heater", "Temp. 0...310 °C", (-.016,-.002)), ("motor", "Max. 1500 rpm", (.043,-.002)),
            ("set", "Set", (-.042,.006)), ("sensor", "°C", (.067,.012))]:
        add_label(tag, text, (*pos,.00255), .0032, MAT_IKA_ROYAL_BLUE, c_frame)
    add_cyl("sensor_indicator_J", .0014,.0004,(.013,-.034,.0023), MAT_RUBBER, c_frame, segs=20, bevel=0.)
    for ktag, ku in KNOB_U.items():
        add_7seg_string("led_"+ktag, "300" if ktag=="HEAT_PUSH" else "600",
                        center_uv=(ku,.011), z_loc=.00265, digit_h=.012,
                        digit_w=.006, spacing=.008, mat=MAT_LED_RED, parent=c_frame)
        k_root = make_empty("rotary_"+ktag, loc=(ku,KNOB_V,.0021), parent=c_frame)
        add_cyl("base_"+ktag, .017, .0006, (0,0,.0003), MAT_IKA_ROYAL_BLUE, k_root, segs=48, bevel=.0002)
        # Blue knurled barrel (28 crisp vertical ridges)
        add_knurled_cylinder(
            f"knob_{ktag}_knurl",
            r_outer=0.0144,
            r_inner=0.0141,
            height=0.0112,
            pos=(0.0, 0.0, 0.0068),
            mat=MAT_IKA_BLUE_CAP,
            parent=k_root,
            flutes=28,
            taper=0.95,
        )
        # Signature IKA Royal Blue chamfered anodized top cap
        add_cyl(
            f"knob_{ktag}_blue_cap",
            radius=0.0136,
            height=0.0024,
            pos=(0.0, 0.0, 0.0128),
            mat=MAT_IKA_BLUE_CAP,
            parent=k_root,
            segs=36,
            bevel=0.0006,
        )
# 4. BUILD REAR STAINLESS M10 SUPPORT ROD BOSS & COMPACT PT1000 DIN SOCKET
# ===========================================================================
def build_rear_hardware(parent: bpy.types.Object) -> None:
    """Rear laboratory hardware (strictly <= 74.5 mm high, well below 85 mm plate top
    in the metric model):
      - Stainless M10 threaded support rod mounting boss (for H 16 V rod);
      - Compact PT 1000 / DIN 12878 6-pin external temperature sensor socket;
      - Rear IEC C14 AC mains power inlet & technical rating nameplate."""

    # 4A. Rear Stainless M10 Support Rod Mounting Boss (rear-right, estimated, top at h=74.5 mm)
    boss_xy = (+0.058, +0.110)
    # Molded charcoal-blue reinforced boss base flange on rear upper deck
    add_cyl(
        "m10_boss_housing_collar",
        radius=0.0100,
        radius2=0.0092,
        height=0.0032,
        pos=(boss_xy[0], boss_xy[1], h_to_z(DECK_TOP_H + 0.0012)),
        mat=MAT_CHARCOAL_MATTE,
        parent=parent,
        segs=36,
        bevel=0.0,
    )
    # Precision machined stainless-steel M10 flanged bushing (hollow revolved ring with internal M10 bore!)
    add_revolved_ring(
        "m10_stainless_support_boss",
        [
            (0.0050, h_to_z(DECK_TOP_H + 0.0015)),
            (0.0090, h_to_z(DECK_TOP_H + 0.0015)),
            (0.0090, h_to_z(0.0736)),
            (0.0082, h_to_z(0.0745)),
            (0.0058, h_to_z(0.0745)),
            (0.0050, h_to_z(0.0736)),
        ],
        (boss_xy[0], boss_xy[1], 0.0),
        MAT_STAINLESS_STEEL,
        parent,
        segs=40,
    )
    # Dark recessed M10 internal threaded bore core + subtle machined stainless thread rings
    add_cyl(
        "m10_bore_core",
        radius=0.0049,
        height=0.0042,
        pos=(boss_xy[0], boss_xy[1], h_to_z(0.0706)),
        mat=MAT_DARK_ANODIZED,
        parent=parent,
        segs=28,
        bevel=0.0,
    )
    for ti in range(3):
        add_revolved_ring(
            f"m10_thread_ring_{ti}",
            [
                (0.0045, h_to_z(0.0710 + ti * 0.0010)),
                (0.0051, h_to_z(0.0710 + ti * 0.0010)),
                (0.0051, h_to_z(0.0714 + ti * 0.0010)),
                (0.0045, h_to_z(0.0714 + ti * 0.0010)),
            ],
            (boss_xy[0], boss_xy[1], 0.0),
            MAT_BRUSHED_SILVER,
            parent,
            segs=28,
        )

    # 4B. Recessed Rear Matte-Charcoal I/O Bulkhead Plate (flush inside rear contour y <= +0.1350 m)
    y_rear_plate = +0.1307
    add_box("rear_io_bulkhead", (0.106, 0.0048, 0.0320), (0.0, y_rear_plate, h_to_z(0.0445)), MAT_CHARCOAL_MATTE, parent, bevel=0.0009)

    # 4C. Compact PT 1000 External Temperature Sensor DIN 12878 6-Pin Circular Socket (+X right rear)
    din_pos = (+0.0355, y_rear_plate + 0.0026, h_to_z(0.0455))
    din_rot = (-math.pi * 0.5, 0.0, 0.0)
    # Stainless outer locking ring (protruding cleanly to y = +0.1348 m <= +0.1350 m!)
    add_cyl("pt1000_din_collar", 0.0072, 0.0030, din_pos, MAT_STAINLESS_STEEL, parent, rot=din_rot, segs=32, bevel=0.0004)
    # Dark polymer socket insulator core
    add_cyl("pt1000_din_core", 0.0054, 0.0024, (+0.0355, y_rear_plate + 0.0028, h_to_z(0.0455)), MAT_RUBBER, parent, rot=din_rot, segs=28, bevel=0.0)
    # 6 gold-plated DIN 12878 contact pins (5 perimeter + 1 center)
    pin_pts = [(0.0, 0.0)] + [
        (0.0030 * math.cos(2.0 * math.pi * k / 5.0), 0.0030 * math.sin(2.0 * math.pi * k / 5.0))
        for k in range(5)
    ]
    for pi, (px, pz) in enumerate(pin_pts):
        add_cyl(
            f"pt1000_din_pin_{pi}",
            radius=0.00055,
            height=0.0018,
            pos=(+0.0355 + px, y_rear_plate + 0.0034, h_to_z(0.0455) + pz),
            mat=MAT_GOLD_PIN,
            parent=parent,
            rot=din_rot,
            segs=10,
            bevel=0.0,
        )
    add_label(
        "pt1000_rear_lbl",
        "PT1000",
        (+0.0355, y_rear_plate + 0.0026, h_to_z(0.0562)),
        0.0034,
        MAT_WHITE_TXT,
        parent,
        align_x="CENTER",
        rot=(math.pi * 0.5, 0.0, math.pi),
        extrude=0.00008,
    )

    # 4D. Rear IEC C14 AC Mains Socket + Brass Prongs (-X left rear)
    iec_x = -0.0350
    iec_z = h_to_z(0.0445)
    add_box("rear_iec_frame", (0.0250, 0.0036, 0.0180), (iec_x, y_rear_plate + 0.0014, iec_z), MAT_DARK_ANODIZED, parent, bevel=0.0005)
    add_box("rear_iec_cavity", (0.0205, 0.0020, 0.0135), (iec_x, y_rear_plate + 0.0024, iec_z), MAT_RUBBER, parent, bevel=0.0002)
    for pi, (px, pz) in enumerate(((-0.0055, -0.0020), (+0.0055, -0.0020), (0.0, +0.0032))):
        add_box(f"rear_iec_pin_{pi}", (0.0016, 0.0026, 0.0038), (iec_x + px, y_rear_plate + 0.0028, iec_z + pz), MAT_GOLD_PIN, parent, bevel=0.0002)

    # 4E. Rear Brushed-Silver Technical Rating Plate (Center)
    add_box("rear_rating_plate", (0.0280, 0.0014, 0.0170), (0.0, y_rear_plate + 0.0024, h_to_z(0.0450)), MAT_BRUSHED_SILVER, parent, bevel=0.0003)
    add_label(
        "rear_rating_lbl",
        "IKA RCT basic",
        (0.0, y_rear_plate + 0.0032, h_to_z(0.0485)),
        0.0030,
        MAT_DARK_ANODIZED,
        parent,
        align_x="CENTER",
        rot=(math.pi * 0.5, 0.0, math.pi),
        extrude=0.00006,
    )
    add_label(
        "rear_rating_spec",
        "650W  IP42",
        (0.0, y_rear_plate + 0.0032, h_to_z(0.0422)),
        0.0026,
        MAT_DARK_ANODIZED,
        parent,
        align_x="CENTER",
        rot=(math.pi * 0.5, 0.0, math.pi),
        extrude=0.00006,
    )


# Assemble Complete IKA RCT basic Safety Control Magnetic Hotplate Stirrer
build_diecast_chassis(STATIC_ROOT)
build_heating_plate_assembly(STATIC_ROOT)
build_front_control_panel(STATIC_ROOT)
build_rear_hardware(STATIC_ROOT)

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
    *,
    knob_local: bool = False,
) -> tuple[list[dict], Vector, Vector]:
    """Evaluate all renderable objects under subtree_root in local root space,
    scale uniformly by scale_factor, group by material name, and write clean
    triangulated Z-up Wavefront OBJ files into MUJOCO_DIR."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    inv_root = (subtree_root if knob_local else ROOT_OBJ).matrix_world.inverted()
    mat_buckets: dict[str, dict] = {}

    for obj in collect_subtree_objects(subtree_root):
        if obj.type not in ("MESH", "CURVE", "FONT"):
            continue
        if knob_local and obj.active_material != MAT_IKA_BLUE_CAP:
            continue  # The mounting collar is stationary.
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
                mat_name = "ika_royal_blue_diecast"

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

    # Clean stale legacy hotplate_stirrer_m*.obj AND old static_m*.obj files!
    for pattern in (f"{prefix}_m*.obj", "hotplate_stirrer_m*.obj"):
        for old_obj in MUJOCO_DIR.glob(pattern):
            old_obj.unlink()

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
            f"# IKA RCT basic Safety Control Magnetic Hotplate Stirrer metric Z-up mesh ({mat_name})",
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
            {"rgba": [0.06, 0.30, 0.62, 1.0], "specular": 0.55, "shininess": 0.68},
        )
        submesh_entries.append({
            "obj": f"hotplate_stirrer/{filename}",
            "material": mat_name,
            "rgba": spec["rgba"],
            "specular": spec["specular"],
            "shininess": spec["shininess"],
            "tris": len(bucket["faces"]),
        })

    return submesh_entries, bbox_min, bbox_max


static_submeshes, overall_min, overall_max = export_subtree_to_mujoco_objs(STATIC_ROOT, "static", NORM_SCALE)
knob_meshes, _, _ = export_subtree_to_mujoco_objs(
    scene.objects["rotary_HEAT_PUSH"], "rotary", NORM_SCALE, knob_local=True)

# Check both extrema, including the side trim and rear socket pins.
actual_span = overall_max - overall_min
print(
    f"[BOUNDS] normalized min={[round(c, 6) for c in overall_min]} "
    f"max={[round(c, 6) for c in overall_max]} "
    f"span={[round(c, 6) for c in actual_span]}"
)
for axis, nominal in enumerate(TARGET_SIZE):
    for measured, expected in ((overall_min[axis], -nominal / 2), (overall_max[axis], nominal / 2)):
        if not math.isclose(measured, expected, rel_tol=0, abs_tol=1e-6):
            raise ValueError(f"Unexpected metric bound on axis {axis}: {measured} vs {expected}")


def scale_pt(pt) -> list[float]:
    return [round(float(c) * NORM_SCALE, 6) for c in pt]


# Clean collision boxes covering the die-cast body & circular heating plate up to EXACTLY 1.0 mm
# below sample_port_local_m.z (+0.041500 m), stepping down cleanly beneath the sloped front console
PLATE_COLL_TOP_1TO1 = Z_PLATE_TOP - (0.0010 / NORM_SCALE)  # normalized top = sample_port.z - 0.0010 m!
MAIN_BODY_Z_CENTER = 0.5 * (Z_BOTTOM + PLATE_COLL_TOP_1TO1)
MAIN_BODY_Z_HALF = 0.5 * (PLATE_COLL_TOP_1TO1 - Z_BOTTOM)

FRONT_BASE_TOP_1TO1 = h_to_z(0.0255)
FRONT_BASE_Z_CENTER = 0.5 * (Z_BOTTOM + FRONT_BASE_TOP_1TO1)
FRONT_BASE_Z_HALF = 0.5 * (FRONT_BASE_TOP_1TO1 - Z_BOTTOM)

FRONT_MID_TOP_1TO1 = h_to_z(0.0480)
FRONT_MID_Z_CENTER = 0.5 * (Z_BOTTOM + FRONT_MID_TOP_1TO1)
FRONT_MID_Z_HALF = 0.5 * (FRONT_MID_TOP_1TO1 - Z_BOTTOM)

COLLISION_BOXES_1TO1 = [
    {
        "name": "main_body_and_heating_plate",
        "pos": (0.0000, +0.0460, MAIN_BODY_Z_CENTER),
        "half_size": (0.0795, 0.0880, MAIN_BODY_Z_HALF),  # y in [-0.0420, +0.1340], top = sample_port.z - 1.0 mm!
    },
    {
        "name": "front_console_mid_wedge",
        "pos": (0.0000, -0.0650, FRONT_MID_Z_CENTER),
        "half_size": (0.0770, 0.0230, FRONT_MID_Z_HALF),
    },
    {
        "name": "front_console_lower_base",
        "pos": (0.0000, -0.11075, FRONT_BASE_Z_CENTER),
        "half_size": (0.0760, 0.02275, FRONT_BASE_Z_HALF),
    },
]

collision_boxes_local = [
    {
        "name": b["name"],
        "pos": scale_pt(b["pos"]),
        "half_size": scale_pt(b["half_size"]),
    }
    for b in COLLISION_BOXES_1TO1
]

# Verify collision box top is strictly 1.0 mm below sample_port_local_m.z
sp_norm = scale_pt(SAMPLE_PORT_1TO1)
plate_cb_top = collision_boxes_local[0]["pos"][2] + collision_boxes_local[0]["half_size"][2]
assert abs((sp_norm[2] - plate_cb_top) - 0.0010) < 0.00015, (
    f"Collision box top {plate_cb_top:.6f} not 1 mm below sample_port.z {sp_norm[2]:.6f}!"
)

def export_operation_model():
    """Use the same collar and cap frames as the Blender assembly."""
    xml = ET.Element("mujoco", model="ika_rct_basic")
    ET.SubElement(xml, "compiler", angle="radian")
    ET.SubElement(xml, "option", timestep="0.0002", integrator="implicitfast")
    assets = ET.SubElement(xml, "asset")
    body = ET.SubElement(ET.SubElement(xml, "worldbody"), "body", name="hotplate_stirrer")
    sensors = ET.SubElement(xml, "sensor")

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    def visual(parent, part):
        file = Path(part["obj"])
        if assets.find(f"mesh[@name='{file.stem}']") is None:
            ET.SubElement(assets, "mesh", name=file.stem, file=file.name, inertia="shell")
        ET.SubElement(parent, "geom", type="mesh", mesh=file.stem, rgba=vec(part["rgba"]),
                      contype="0", conaffinity="0", mass="0", group="2")

    def surface(parent, name, kind, pos, size, **attrs):
        ET.SubElement(parent, "geom", name=name, type=kind, pos=vec(pos), size=vec(size),
                      rgba="0 0 0 0", group="3", **attrs)

    # The original static OBJ bucket contains both knobs. Replace it with
    # two instances of the local barrel and cap, leaving all printing fixed.
    for part in static_submeshes:
        if part["material"] != MAT_IKA_BLUE_CAP.name:
            visual(body, part)
    surface(body, "housing", "box", (0, .046, (Z_BOTTOM+h_to_z(DECK_TOP_H))/2),
            (.0795, .089, DECK_TOP_H/2))
    surface(body, "console", "box", (0, -.089, FRONT_BASE_Z_CENTER),
            (.077, .046, FRONT_BASE_Z_HALF))
    tilt = vec((FASCIA_TILT_RAD, 0, 0))
    surface(body, "panel", "box", FASCIA_CENTER_1TO1 + FASCIA_ROT_MAT @ Vector((0, 0, -.004)),
            (.076, .047, .006), euler=tilt)
    plate_half = (REAL_H-DECK_TOP_H)/2
    surface(body, "plate", "cylinder", (0, PLATE_CENTER_Y, Z_PLATE_TOP-plate_half),
            (PLATE_RADIUS, plate_half))
    ET.SubElement(body, "site", name="sample_port", pos=vec(SAMPLE_PORT_1TO1), size=".001", rgba="0 0 0 0")

    controls = {}
    for name, u in KNOB_U.items():
        pivot = FASCIA_CENTER_1TO1 + FASCIA_ROT_MAT @ Vector((u, KNOB_V, .0021))
        knob = ET.SubElement(body, "body", name="rotary_"+name, pos=vec(pivot), euler=tilt)
        # Stroke fits inside the 0.6 mm modeled clearance behind the knurl.
        # Mechanical parameters are estimates, unrelated to process setpoints.
        press, turn = name.lower(), name.split("_")[0].lower()+"_turn"
        ET.SubElement(knob, "joint", name=press, type="slide", axis="0 0 -1",
                      limited="true", range="0 .0004", stiffness="1800", damping="6.5",
                      solreflimit=".001 1")
        ET.SubElement(knob, "joint", name=turn, type="hinge", axis="0 0 1",
                      limited="false", damping=".0003", frictionloss=".0015")
        for part in knob_meshes:
            visual(knob, part)
        contact = dict(solref=".001 1", solimp=".999 .9999 .00001")
        surface(knob, press+"_grip", "cylinder", (0, 0, .0064), (.0143, .0052), mass=".008", **contact)
        surface(knob, press+"_cap", "cylinder", (0, 0, .0128), (.0136, .0012), mass=".002", **contact)
        ET.SubElement(knob, "site", name=name, pos="0 0 .014", size=".001", rgba="0 0 0 0")
        for joint in (press, turn):
            ET.SubElement(sensors, "jointpos", name=joint+"_position", joint=joint)
        controls[name] = dict(press_joint=press, turn_joint=turn, cap_site=name, estimated_stroke_m=.0004)
    ET.indent(xml)
    path = MUJOCO_DIR / "hotplate_stirrer.xml"
    ET.ElementTree(xml).write(path, encoding="utf-8")
    return dict(mjcf=path.name, controls=controls, passive=True)


articulation_doc = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "hotplate_stirrer",
    "commercial_model": "IKA RCT basic Safety Control Magnetic Hotplate Stirrer",
    "manual_source": "assets/ika_rct_hotplate_v1/equipment_research.json",
    "coordinate_frame": "Right-handed Z-up, front facing -Y, anti-slip rubber feet flush at z = -0.042500 m",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "uniform_scale_factor": round(NORM_SCALE, 8),
    "normalized_size_m": [round(x, 6) for x in NORM_SIZE],
    "actual_mesh_bounds_local_m": {
        "min": [round(overall_min.x, 6), round(overall_min.y, 6), round(overall_min.z, 6)],
        "max": [round(overall_max.x, 6), round(overall_max.y, 6), round(overall_max.z, 6)],
        "note": "Rubber feet strictly flush at z=-0.042500 m; 135 mm circular heating plate top at z=+0.042500 m.",
    },
    "static_submeshes": static_submeshes,
    "door_mechanism": None,
    "sample_port_local_m": sp_norm,
    "sample_holder_size_local_m": scale_pt((PLATE_DIAM, PLATE_DIAM, 0.0085)),
    "control_faces": {k: {"radius_m": .0136, "depth_m": .0024} for k in BUTTONS_1TO1},
    "buttons_local_m": {k: scale_pt(v) for k, v in BUTTONS_1TO1.items()},
    "panel_reference": "0003810000",
    "control_modes": {"HEAT_PUSH": "C heater toggle", "STIR_PUSH": "D motor toggle"},
    "control_outward_normal": list(FASCIA_ROT_MAT @ Vector((0, 0, 1))),
    "operation_model": export_operation_model(),
    "control_limitations": "Estimated joint mechanics. No heating, stirring, display updates or side switch actuation.",
    "collision_boxes_local": collision_boxes_local,
}

art_path = MUJOCO_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation_doc, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")

# Export Clean GLB (Instrument Only — Zero Studio Floor/Lights/Camera!)
bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
for o in collect_subtree_objects(ROOT_OBJ):
    o.select_set(True)

glb_path = GEOM_DIR / "ika_rct_hotplate.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_apply=True,
    export_extras=True,
    export_materials="EXPORT",
    export_yup=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# ===========================================================================
# 6. BRIGHT WHITE CYCLORAMA STUDIO FLOOR, 3-POINT SOFTBOXES, .BLEND & RENDERS
# ===========================================================================
studio_floor_mat = make_material(
    "studio_bright_white_sweep",
    (0.90, 0.92, 0.94),
    metallic=0.0,
    roughness=0.82,
)


def build_studio_sweep() -> bpy.types.Object:
    """Seamless bright white curved cyclorama floor strictly flush under rubber feet (Z_BOTTOM)."""
    bm = bmesh.new()
    prof_yz: list[tuple[float, float]] = [(-2.5, Z_BOTTOM), (0.65, Z_BOTTOM)]
    r_curve = 1.00
    cy = 0.65
    cz = Z_BOTTOM + r_curve
    for k in range(1, 17):
        ang = -math.pi * 0.5 + (math.pi * 0.5) * (k / 16)
        prof_yz.append((cy + r_curve * math.cos(ang), cz + r_curve * math.sin(ang)))
    prof_yz.append((cy + r_curve, cz + 1.6))

    half_w = 3.2
    v_l = [bm.verts.new((-half_w, y, z)) for y, z in prof_yz]
    v_r = [bm.verts.new((+half_w, y, z)) for y, z in prof_yz]
    for i in range(len(prof_yz) - 1):
        bm.faces.new((v_l[i], v_r[i], v_r[i + 1], v_l[i + 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("studio_sweep_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new("StudioWhiteSweep", mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(studio_floor_mat)
    return obj


build_studio_sweep()


def add_area_light(
    name: str,
    pos,
    target,
    energy: float,
    size: float,
    size_y: float | None = None,
    color=(1.0, 1.0, 1.0),
) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = color
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.size = size
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


# Balanced bright white studio lighting positioned strictly OFF the 25 deg dark-glass glare reflection
# vector for BOTH hero and top-detail views — keeps obsidian glass ultra-contrasty while highlighting
# brushed silumin aluminum plate, glossy dark thermal isolator, and rich IKA royal blue die-cast body!
add_area_light("KeySoftboxLeft", (-1.10, +0.08, 0.92), (0.0, 0.00, -0.01), energy=105.0, size=0.90, color=(1.00, 0.99, 0.98))
add_area_light("RimStripRight", (+1.10, +0.42, 0.65), (0.0, 0.02, 0.00), energy=82.0, size=0.55, size_y=1.05, color=(0.95, 0.98, 1.00))
add_area_light("BackSweepGlow", (0.00, +1.20, 0.85), (0.0, 0.45, 0.05), energy=92.0, size=1.65, color=(0.98, 0.99, 1.00))
add_area_light("SidePlateSheen", (-0.58, +0.45, 0.55), (0.0, +0.03, +0.02), energy=34.0, size=0.65, color=(1.00, 1.00, 1.00))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 58.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.01
cam_data.clip_end = 30.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


def aim_camera(pos, target) -> None:
    cam_obj.location = Vector(pos)
    cam_obj.rotation_euler = (Vector(target) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()


aim_camera((-0.245, -0.450, 0.228), (0.000, -0.006, -0.018))
bpy.context.view_layer.update()

# Save compact native .blend in hero studio framing
blend_path = GEOM_DIR / "ika_rct_hotplate.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

hero_png = EVIDENCE_DIR / "ika_rct_hero.png"
scene.render.filepath = str(hero_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] HERO saved: {hero_png}")

# View 2: High-Elevation Top-Detail 3/4 Shot with generous bright studio margins on all 4 sides!
#         chamfered dark thermal isolator, rear stainless M10 support rod boss, side power switch & front console!
cam_data.lens = 48.0
aim_camera((+0.135, -0.285, 0.455), (0.000, -0.002, -0.015))
bpy.context.view_layer.update()

top_png = EVIDENCE_DIR / "ika_rct_top_detail.png"
scene.render.filepath = str(top_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] TOP_DETAIL saved: {top_png}")

total_static_tris = sum(s["tris"] for s in static_submeshes)
print(
    f"IKA_RCT_HOTPLATE_BUILD_COMPLETE | static_objs={len(static_submeshes)} ({total_static_tris} tris) "
    f"| bounds_min={[round(c, 6) for c in overall_min]} bounds_max={[round(c, 6) for c in overall_max]} "
    f"| blend_kb={blend_path.stat().st_size / 1024:.1f} glb_kb={glb_path.stat().st_size / 1024:.1f}"
)
