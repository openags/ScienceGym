"""Form 4 study model. Build with Blender 5.3. See equipment_research.json for evidence and estimates."""
import json
import math
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

# ---------------------------------------------------------------------------
# Directories & Nominal Formlabs Form 4 Specifications (1:1 meters)
# Coordinate frame: Right-handed Z-up, front facing -Y, XY centered
# ---------------------------------------------------------------------------
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted/fabrication_station"

for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Official Formlabs Form 4 dimensions: 398 W x 367 D x 554 H mm
REAL_W = 0.398
REAL_D = 0.367
REAL_H = 0.554
Z_BOTTOM = -REAL_H * 0.5         # -0.2770 (4 adjustable leveling feet flush on bench)
Z_TOP = +REAL_H * 0.5            # +0.2770 (crown of beveled translucent orange UV hood)

Y_FRONT_EXT = -REAL_D * 0.5      # -0.1835 (nominal front extent)
Y_REAR_EXT = +REAL_D * 0.5       # +0.1835 (rear bulkhead ports & antenna/exhaust flange)

# Lower charcoal anodized-aluminum base geometry (1:1 meters)
Z_BASE_BOT = -0.2650             # 12 mm adjustable leveling feet height
Z_DECK = -0.1120                 # 165 mm total lower base deck height from floor
Y_BASE_FRONT = -0.1785           # Main monolithic front wall of charcoal lower chassis
Y_BASE_REAR = +0.1785            # Rear main wall of charcoal lower chassis
CORNER_R = 0.0145                # Signature Formlabs 14.5 mm corner radius

# Interior LFD Resin Tank, Rear Z-Tower & Flat Stainless Build Platform (1:1 meters)
Z_TANK_TOP = -0.0720             # 40 mm tall LFD flexible-film resin tank
Z_RESIN_SURF = -0.0870           # Photopolymer liquid resin surface inside tank
STAGE_X = 0.0
STAGE_Y = -0.0420                # Centered over LFD optical window & resin tank
STAGE_W = 0.2000                 # Exact 200 mm Form 4 build platform width
STAGE_D = 0.1250                 # Exact 125 mm Form 4 build platform depth
Z_STAGE_BOT = -0.0540            # 18 mm clear above resin tank rim
Z_STAGE_TOP = -0.0400            # Precision-ground flat stainless top surface!

Z_TOWER_FRONT_Y = +0.0880        # Front face of rear vertical Z-axis tower
Z_TOWER_REAR_Y = +0.1640         # Rear face of Z-tower (clears rear hinge cleanly!)
Z_TOWER_TOP = +0.1930            # 305 mm tall tower (30.5 mm clearance inside hood swing!)

# Rear-hinged translucent safety-orange UV hood kinematics (1:1 meters)
Y_HOOD_FRONT = -0.1765
Y_HOOD_REAR = +0.1680
HINGE_ORIGIN_1TO1 = Vector((0.0, Y_HOOD_REAR, -0.1060))
HINGE_AXIS = (-1.0, 0.0, 0.0)
HINGE_OPEN_RAD = 1.32            # 75.63 deg open (required exact joint_range [0.0, 1.32])
HANDLE_CLOSED_1TO1 = Vector((0.0, Y_HOOD_FRONT, -0.1060))
SAMPLE_PORT_1TO1 = Vector((STAGE_X, STAGE_Y, Z_STAGE_TOP))

# Manual section 2.2. Keep SI dimensions in the isolated export.
TARGET_SIZE = (REAL_W, REAL_D, REAL_H)
NORM_SCALE = 1.0
NORM_SIZE = (REAL_W * NORM_SCALE, REAL_D * NORM_SCALE, REAL_H * NORM_SCALE)


# ---------------------------------------------------------------------------
# Reset Scene & Configure Cycles (Blender 5.3.1, 1280x960, 48 samples denoised)
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.015
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 10
scene.cycles.diffuse_bounces = 4
scene.cycles.glossy_bounces = 5
scene.cycles.transmission_bounces = 8
scene.cycles.transparent_max_bounces = 12

scene.render.resolution_x = 1280
scene.render.resolution_y = 960
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"

scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.62

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.62, 0.65, 0.69, 1.0)
bg.inputs[1].default_value = 0.52


# ---------------------------------------------------------------------------
# Materials Registry (Blender PBR + MuJoCo sRGB metadata)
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
    alpha: float = 1.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    bump_strength: float = 0.0,
    bump_scale: float = 260.0,
    specular_ior_level: float | None = None,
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
    bsdf.inputs["Alpha"].default_value = alpha
    if "Specular IOR Level" in bsdf.inputs and specular_ior_level is not None:
        bsdf.inputs["Specular IOR Level"].default_value = specular_ior_level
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
        bmp.inputs["Distance"].default_value = 0.00010
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.92, 0.24 + 0.55 * metallic + 0.20 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


def make_formlabs_uv_orange_hood(name: str) -> bpy.types.Material:
    """Iconic Formlabs translucent safety-orange 405 nm UV-blocking acrylic hood:
    Crystal-clear warm safety-orange optical transparency with zero milky haze
    (so the stainless build platform, LFD resin tank, and rear Z-tower leadscrew
    read razor-sharp even through the closed hood), vivid Fresnel edge saturation,
    and glossy studio reflections."""
    mat = bpy.data.materials.new(name=name)
    srgb = (0.98, 0.53, 0.04)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, 0.26)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.032
    bsdf.inputs["IOR"].default_value = 1.54
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.95
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 1.0
        bsdf.inputs["Coat Roughness"].default_value = 0.018

    # Optical Fresnel-modulated alpha: transparent straight-through (~0.27) so interior
    # engineering shines through cleanly, deepening to rich Formlabs orange (~0.78) at grazing angles!
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.30
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.0
    mr.inputs["From Max"].default_value = 1.0
    mr.inputs["To Min"].default_value = 0.065
    mr.inputs["To Max"].default_value = 0.26
    nt.links.new(lw.outputs["Facing"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Alpha"])

    MAT_META[name] = {
        "rgba": [0.98, 0.53, 0.04, 0.26],
        "specular": 0.90,
        "shininess": 0.92,
    }
    return mat


# Authentic Formlabs Form 4 Industrial Material Palette
CHARCOAL_ALUM = make_material(
    "formlabs_charcoal_aluminum",
    (0.165, 0.175, 0.192),
    metallic=0.68,
    roughness=0.38,
    coat=0.06,
    bump_strength=0.022,
    bump_scale=460.0,
)
DARK_GUNMETAL = make_material(
    "formlabs_dark_gunmetal",
    (0.115, 0.125, 0.142),
    metallic=0.76,
    roughness=0.32,
    bump_strength=0.016,
    bump_scale=420.0,
)
MATTE_GRAPHITE = make_material(
    "matte_graphite_polymer",
    (0.095, 0.102, 0.115),
    metallic=0.06,
    roughness=0.52,
    bump_strength=0.028,
    bump_scale=340.0,
)
HOOD_DARK_FRAME = make_material(
    "hood_charcoal_frame",
    (0.105, 0.112, 0.126),
    metallic=0.38,
    roughness=0.36,
    coat=0.10,
)
VITON_RUBBER = make_material(
    "viton_black_elastomer",
    (0.042, 0.046, 0.052),
    metallic=0.0,
    roughness=0.74,
)
DARK_RECESS = make_material(
    "dark_shadow_recess",
    (0.022, 0.026, 0.032),
    metallic=0.05,
    roughness=0.62,
)
BRUSHED_STEEL = make_material(
    "brushed_stainless_steel",
    (0.77, 0.80, 0.83),
    metallic=0.95,
    roughness=0.21,
    bump_strength=0.026,
    bump_scale=520.0,
)
POLISHED_STEEL = make_material(
    "polished_stainless_steel",
    (0.87, 0.90, 0.93),
    metallic=0.98,
    roughness=0.11,
)
BRUSHED_ALUM = make_material(
    "brushed_silver_aluminum",
    (0.68, 0.71, 0.75),
    metallic=0.90,
    roughness=0.25,
    bump_strength=0.022,
    bump_scale=440.0,
)
ANODIZED_SILVER_TRIM = make_material(
    "anodized_silver_trim",
    (0.50, 0.53, 0.58),
    metallic=0.86,
    roughness=0.26,
)
UV_ORANGE_HOOD = make_formlabs_uv_orange_hood("formlabs_uv_orange_hood")
UV_ORANGE_EDGE = make_material(
    "formlabs_uv_orange_edge",
    (0.98, 0.34, 0.015),
    metallic=0.0,
    roughness=0.12,
    coat=0.85,
    alpha=0.82,
)
LFD_OPTICAL_GLASS = make_material(
    "lfd_optical_window_glass",
    (0.06, 0.08, 0.18),
    metallic=0.10,
    roughness=0.06,
    coat=0.90,
)
LIQUID_RESIN = make_material(
    "photopolymer_liquid_resin",
    (0.14, 0.16, 0.19),
    metallic=0.04,
    roughness=0.04,
    coat=1.0,
    alpha=0.90,
)
SCREEN_GLASS = make_material(
    "touchscreen_dark_glass",
    (0.008, 0.011, 0.018),
    metallic=0.0,
    roughness=0.18,
    coat=0.08,
    specular_ior_level=0.14,
)
UI_CYAN_GLOW = make_material(
    "ui_formlabs_cyan",
    (0.12, 0.78, 0.98),
    metallic=0.0,
    roughness=0.18,
    emission_srgb=(0.14, 0.80, 1.0),
    emission_strength=3.6,
)
UI_ORANGE_ACCENT = make_material(
    "ui_formlabs_orange",
    (0.98, 0.44, 0.08),
    metallic=0.0,
    roughness=0.20,
    emission_srgb=(1.0, 0.46, 0.08),
    emission_strength=3.2,
)
UI_WHITE_TEXT = make_material(
    "ui_panel_white",
    (0.95, 0.97, 0.99),
    metallic=0.0,
    roughness=0.24,
    emission_srgb=(0.94, 0.96, 1.0),
    emission_strength=1.9,
)
UI_CARD_SLATE = make_material(
    "ui_card_slate",
    (0.08, 0.11, 0.16),
    metallic=0.0,
    roughness=0.30,
    emission_srgb=(0.07, 0.10, 0.16),
    emission_strength=0.45,
)
SHELL = make_material("warm_silver", (.70, .685, .66), metallic=.38, roughness=.40)
CARTRIDGE_LABEL = make_material(
    "cartridge_label_white",
    (0.90, 0.92, 0.94),
    metallic=0.02,
    roughness=0.36,
)
CARTRIDGE_WINDOW = make_material(
    "cartridge_level_window",
    (0.62, 0.72, 0.80),
    metallic=0.05,
    roughness=0.10,
    alpha=0.52,
)



# ---------------------------------------------------------------------------
# Hierarchy & Mesh Authoring Helpers (Blender 5.3 Clean API)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("FORMLABS_FORM_4", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Formlabs Form 4 Precision Masked SLA 3D Printer & Fabrication Station"
ROOT_OBJ["device_type"] = "fabrication_station"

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
    mat: bpy.types.Material,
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
    segments: int = 3,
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
    pvec = Vector(pos)
    obj.location = (pvec - HINGE_ORIGIN_1TO1) if group == "door" else pvec
    obj.rotation_euler = rot
    if bevel > 0.0:
        add_bevel_and_wn(obj, min(bevel, min(size) * 0.34), segments=segments)
    return _register_part(obj, name, mat, group, role)


def make_cylinder(
    name: str,
    radius: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    verts: int = 44,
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
    pvec = Vector(pos)
    obj.location = (pvec - HINGE_ORIGIN_1TO1) if group == "door" else pvec
    obj.rotation_euler = rot
    if bevel > 0.0:
        bev = obj.modifiers.new("Bevel", "BEVEL")
        bev.width = min(bevel, height * 0.30, radius * 0.30)
        bev.segments = 2
        bev.limit_method = "ANGLE"
        bev.angle_limit = math.radians(35.0)
        bev.use_clamp_overlap = True
    return _register_part(obj, name, mat, group, role)


def rounded_rect_loop(
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    r: float,
    segs: int = 8,
) -> list[tuple[float, float]]:
    """Generate CCW 2D perimeter points for a rounded rectangle."""
    r = max(0.0005, min(r, (x_max - x_min) * 0.45, (y_max - y_min) * 0.45))
    corners = [
        (x_max - r, y_min + r, -math.pi * 0.5, 0.0),
        (x_max - r, y_max - r, 0.0, math.pi * 0.5),
        (x_min + r, y_max - r, math.pi * 0.5, math.pi),
        (x_min + r, y_min + r, math.pi, math.pi * 1.5),
    ]
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for k in range(segs + 1):
            a = a0 + (a1 - a0) * (k / segs)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def make_rounded_prism(
    name: str,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    z_min: float,
    z_max: float,
    corner_r: float,
    mat: bpy.types.Material,
    bevel: float = 0.0022,
    corner_segs: int = 8,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Create a solid rounded-corner rectangular body with optional bevel."""
    pts = rounded_rect_loop(x_min, x_max, y_min, y_max, corner_r, segs=corner_segs)
    bm = bmesh.new()
    v_bot = [bm.verts.new((x, y, z_min)) for x, y in pts]
    v_top = [bm.verts.new((x, y, z_max)) for x, y in pts]
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((v_bot[i], v_bot[j], v_top[j], v_top[i]))
    bm.faces.new(list(reversed(v_bot)))
    bm.faces.new(v_top)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    if group == "door":
        for v in bm.verts:
            v.co -= HINGE_ORIGIN_1TO1

    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector((0.0, 0.0, 0.0))
    if bevel > 0.0:
        add_bevel_and_wn(obj, bevel, segments=3, angle_deg=32.0)
    else:
        _set_smooth_by_angle(mesh, smooth_all=False)
    return _register_part(obj, name, mat, group, role)


def make_hollow_rounded_frame(
    name: str,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
    z_min: float,
    z_max: float,
    wall_t: float,
    corner_r: float,
    mat: bpy.types.Material,
    corner_segs: int = 8,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    """Create a manifold hollow rounded-rectangle ring/frame wall (open top & bottom)."""
    outer_pts = rounded_rect_loop(x_min, x_max, y_min, y_max, corner_r, segs=corner_segs)
    inner_pts = rounded_rect_loop(
        x_min + wall_t,
        x_max - wall_t,
        y_min + wall_t,
        y_max - wall_t,
        max(0.002, corner_r - wall_t),
        segs=corner_segs,
    )
    n = len(outer_pts)
    bm = bmesh.new()
    ob = [bm.verts.new((x, y, z_min)) for x, y in outer_pts]
    ot = [bm.verts.new((x, y, z_max)) for x, y in outer_pts]
    ib = [bm.verts.new((x, y, z_min)) for x, y in inner_pts]
    it = [bm.verts.new((x, y, z_max)) for x, y in inner_pts]
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
        bm.faces.new((ib[j], ib[i], it[i], it[j]))
        bm.faces.new((ot[i], ot[j], it[j], it[i]))
        bm.faces.new((ib[i], ib[j], ob[j], ob[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    if group == "door":
        for v in bm.verts:
            v.co -= HINGE_ORIGIN_1TO1

    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    _set_smooth_by_angle(mesh, smooth_all=False)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector((0.0, 0.0, 0.0))
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi * 0.5, 0.0, 0.0),
    extrude: float = 0.00035,
    align_x: str = "CENTER",
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.0
    font_curve.resolution_u = 3
    font_curve.align_x = align_x
    font_curve.align_y = "CENTER"
    fobj = bpy.data.objects.new(name + "_tmp", font_curve)
    scene.collection.objects.link(fobj)
    pvec = Vector(pos)
    fobj.location = (pvec - HINGE_ORIGIN_1TO1) if group == "door" else pvec
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    eval_obj = fobj.evaluated_get(dg)
    mesh = bpy.data.meshes.new_from_object(eval_obj)
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (pvec - HINGE_ORIGIN_1TO1) if group == "door" else pvec
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")


# ===========================================================================
# 1. LOWER CHARCOAL ANODIZED-ALUMINUM PRINTER BASE & ADJUSTABLE LEVELING FEET
# ===========================================================================
# 1A. 4x Formlabs Adjustable Circular Leveling Feet (bottom flush at Z_BOTTOM = -0.2770)
foot_coords = [
    (-0.156, -0.136),
    (+0.156, -0.136),
    (-0.156, +0.136),
    (+0.156, +0.136),
]
for idx, (fx, fy) in enumerate(foot_coords):
    # Viton non-slip rubber base disc: z in [-0.2770, -0.2710]
    make_cylinder(
        f"leveling_foot_pad_{idx}",
        radius=0.0195,
        height=0.0060,
        pos=(fx, fy, Z_BOTTOM + 0.0030),
        mat=VITON_RUBBER,
        verts=36,
        bevel=0.0008,
        role="leveling_foot",
    )
    # Machined anodized aluminum leveling disc collar: z in [-0.2710, -0.2640]
    make_cylinder(
        f"leveling_foot_collar_{idx}",
        radius=0.0175,
        height=0.0070,
        pos=(fx, fy, Z_BOTTOM + 0.0095),
        mat=DARK_GUNMETAL,
        verts=36,
        bevel=0.0006,
        role="leveling_foot",
    )

# Recessed dark under-chassis belly plinth: z in [-0.2680, -0.2620]
make_rounded_prism(
    "base_underbelly_plinth",
    x_min=-0.186,
    x_max=+0.186,
    y_min=Y_BASE_FRONT + 0.012,
    y_max=Y_BASE_REAR - 0.012,
    z_min=-0.2680,
    z_max=-0.2615,
    corner_r=0.012,
    mat=DARK_RECESS,
    bevel=0.0012,
    role="base_plinth",
)

# 1B. Iconic Monolithic Silver Anodized-Aluminum Lower Base Shell
# Spans exact 398 mm W (-0.199..+0.199), Y in [-0.1775, +0.1785], Z in [-0.2650, -0.1155]
make_rounded_prism(
    "base_silver_chassis",
    x_min=-REAL_W * 0.5 + .0002,
    x_max=+REAL_W * 0.5 - .0002,
    y_min=Y_BASE_FRONT,
    y_max=Y_BASE_REAR,
    z_min=Z_BASE_BOT,
    z_max=Z_DECK - 0.0035,
    corner_r=CORNER_R,
    mat=SHELL,
    bevel=0.0028,
    corner_segs=10,
    role="chassis_base",
)

# Signature Formlabs recessed gunmetal waistline shadow-reveal & top deck cap
make_rounded_prism(
    "base_waistline_reveal",
    x_min=-REAL_W * 0.5 + 0.0018,
    x_max=+REAL_W * 0.5 - 0.0018,
    y_min=Y_BASE_FRONT + 0.0018,
    y_max=Y_BASE_REAR - 0.0018,
    z_min=Z_DECK - 0.0040,
    z_max=Z_DECK,
    corner_r=CORNER_R - 0.0015,
    mat=DARK_GUNMETAL,
    bevel=0.0010,
    corner_segs=10,
    role="chassis_trim",
)

# Machined silver-anodized horizontal waistline accent strip along front & sides
make_box(
    "base_front_silver_accent",
    size=(0.366, 0.0022, 0.0028),
    pos=(0.0, Y_BASE_FRONT - 0.0005, Z_DECK - 0.0068),
    mat=ANODIZED_SILVER_TRIM,
    bevel=0.0004,
    segments=2,
    role="chassis_trim",
)

# Side ventilation intake louvers & ergonomic lift recesses (left -X and right +X)
for side_idx, sx in enumerate((-1.0, +1.0)):
    x_wall = sx * (REAL_W * 0.5)
    # Recessed lower grip pocket
    make_box(
        f"base_side_grip_recess_{side_idx}",
        size=(0.0040, 0.140, 0.022),
        pos=(x_wall - sx * 0.002, -0.005, -0.244),
        mat=DARK_RECESS,
        bevel=0.0010,
        segments=2,
        role="side_vent",
    )
    # 7 precision machined side intake louver bars
    for vi in range(7):
        vy = +0.036 + vi * 0.0155
        make_box(
            f"base_side_vent_{side_idx}_{vi}",
            size=(0.0030, 0.0065, 0.056),
            pos=(x_wall - sx * 0.0015, vy, -0.184),
            mat=DARK_RECESS,
            bevel=0.0004,
            segments=2,
            role="side_vent",
        )


# ===========================================================================
# Manual 2.3.1 item 5. Estimate the right-hand display surround from
# the manufacturer's front photograph. Show an idle screen, with no
# permanent touch targets for state-dependent software actions.
SCR_X, SCR_Z = .097, -.193
SCR_Y_GLASS = Y_BASE_FRONT - .004
make_box("display_surround", size=(.188, .003, .136),
         pos=(SCR_X, Y_BASE_FRONT - .0015, SCR_Z), mat=DARK_GUNMETAL,
         bevel=.0014, segments=4, role="front_console")
make_box("touchscreen_glass_bezel", size=(.181, .002, .128),
         pos=(SCR_X, SCR_Y_GLASS, SCR_Z), mat=SCREEN_GLASS,
         bevel=.0008, segments=4, role="touchscreen")
make_text_mesh("front_badge_form4", "Formlabs", pos=(-.17, Y_BASE_FRONT - .0003, -.238),
               size=.009, mat=BRUSHED_ALUM, rot=(math.pi*.5, 0., 0.),
               extrude=.00015, align_x="LEFT")

# 3. INTERIOR LFD OPTICAL WINDOW, REMOVABLE RESIN TANK & SWEEPING MIXER
# ===========================================================================
# 3A. Machined Dark Top Deck Perimeter Gasket Channel & Front Magnetic Interlock Sensor
make_hollow_rounded_frame(
    "deck_hood_seal_channel",
    x_min=-0.1950,
    x_max=+0.1950,
    y_min=Y_HOOD_FRONT + 0.0015,
    y_max=Y_HOOD_REAR - 0.0015,
    z_min=Z_DECK - 0.0010,
    z_max=Z_DECK + 0.0022,
    wall_t=0.0070,
    corner_r=CORNER_R - 0.002,
    mat=VITON_RUBBER,
    corner_segs=10,
    role="deck_seal",
)

# Front-center magnetic Hall-effect hood interlock sensor pad on deck
make_box(
    "deck_hood_interlock_sensor",
    size=(0.024, 0.010, 0.0026),
    pos=(0.0, Y_HOOD_FRONT + 0.010, Z_DECK + 0.0013),
    mat=ANODIZED_SILVER_TRIM,
    bevel=0.0005,
    role="safety_interlock",
)

# 3B. LFD Optical Light Processing Unit (LPU 4) Recessed Glass Window under Resin Tank
make_box(
    "lfd_optical_bezel",
    size=(0.244, 0.166, 0.0040),
    pos=(STAGE_X, STAGE_Y, Z_DECK + 0.0020),
    mat=BRUSHED_ALUM,
    bevel=0.0008,
    role="lfd_optics",
)
make_box(
    "lfd_optical_glass",
    size=(0.220, 0.142, 0.0048),
    pos=(STAGE_X, STAGE_Y, Z_DECK + 0.0024),
    mat=LFD_OPTICAL_GLASS,
    bevel=0.0004,
    role="lfd_optics",
)

# 3C. Formlabs Form 4 Dual-Film LFD Resin Tank (310 W x 225 D x 40 H mm, z in [-0.112, -0.072])
TANK_X0, TANK_X1 = -0.155, +0.155
TANK_Y0, TANK_Y1 = -0.154, +0.070
TANK_WALL = 0.016

# Hollow resin tank outer frame walls
make_hollow_rounded_frame(
    "resin_tank_walls",
    x_min=TANK_X0,
    x_max=TANK_X1,
    y_min=TANK_Y0,
    y_max=TANK_Y1,
    z_min=Z_DECK + 0.001,
    z_max=Z_TANK_TOP,
    wall_t=TANK_WALL,
    corner_r=0.010,
    mat=MATTE_GRAPHITE,
    corner_segs=8,
    role="resin_tank",
)
# Inner stepped chamfered tank rim lip
make_hollow_rounded_frame(
    "resin_tank_upper_lip",
    x_min=TANK_X0 - 0.004,
    x_max=TANK_X1 + 0.004,
    y_min=TANK_Y0 - 0.003,
    y_max=TANK_Y1 + 0.003,
    z_min=Z_TANK_TOP - 0.006,
    z_max=Z_TANK_TOP,
    wall_t=0.012,
    corner_r=0.011,
    mat=DARK_GUNMETAL,
    corner_segs=8,
    role="resin_tank",
)
# Iconic Form 4 front-left pouring spout extension on resin tank
make_box(
    "resin_tank_pour_spout",
    size=(0.036, 0.022, 0.012),
    pos=(TANK_X0 + 0.024, TANK_Y0 - 0.006, Z_TANK_TOP - 0.008),
    mat=MATTE_GRAPHITE,
    bevel=0.0018,
    rot=(0.0, 0.0, math.radians(-18.0)),
    role="resin_tank",
)
# Dark liquid photopolymer resin surface inside the hollow tank basin
make_box(
    "resin_tank_liquid_pool",
    size=(TANK_X1 - TANK_X0 - 2 * TANK_WALL + 0.002, TANK_Y1 - TANK_Y0 - 2 * TANK_WALL + 0.002, 0.016),
    pos=(0.0, (TANK_Y0 + TANK_Y1) * 0.5, Z_RESIN_SURF - 0.008),
    mat=LIQUID_RESIN,
    bevel=0.0006,
    role="resin_tank",
)
# Twin left & right brushed-aluminum spring-loaded Tank Locking Clamps
for side_idx, sx in enumerate((-1.0, +1.0)):
    cx = sx * (TANK_X1 + 0.011)
    make_box(
        f"resin_tank_clamp_body_{side_idx}",
        size=(0.014, 0.068, 0.044),
        pos=(cx, STAGE_Y, Z_DECK + 0.022),
        mat=DARK_GUNMETAL,
        bevel=0.0018,
        role="tank_clamp",
    )
    make_box(
        f"resin_tank_clamp_latch_{side_idx}",
        size=(0.018, 0.044, 0.007),
        pos=(cx - sx * 0.004, STAGE_Y, Z_TANK_TOP + 0.0035),
        mat=BRUSHED_ALUM,
        bevel=0.0012,
        role="tank_clamp",
    )

# 3D. Form 4 Sweeping Resin Mixer Bar (parked cleanly along right side of tank)
make_box(
    "resin_mixer_bar",
    size=(0.010, 0.186, 0.012),
    pos=(+0.128, STAGE_Y, Z_TANK_TOP - 0.009),
    mat=VITON_RUBBER,
    bevel=0.0015,
    role="resin_mixer",
)
make_box(
    "resin_mixer_carriage_arm",
    size=(0.018, 0.026, 0.018),
    pos=(+0.128, TANK_Y1 - 0.012, Z_TANK_TOP + 0.003),
    mat=BRUSHED_ALUM,
    bevel=0.0015,
    role="resin_mixer",
)


# ===========================================================================
# 4. REAR HEAVY-DUTY Z-AXIS TOWER, PRECISION LEADSCREW & BUILD PLATFORM STAGE
# ===========================================================================
TOWER_W = 0.152
TOWER_Y_MID = (Z_TOWER_FRONT_Y + Z_TOWER_REAR_Y) * 0.5  # +0.1260
TOWER_H = Z_TOWER_TOP - Z_DECK                          # 0.3050 m
TOWER_Z_MID = (Z_DECK + Z_TOWER_TOP) * 0.5              # +0.0405

# 4A. Structural Rear Z-Axis Column (twin chamfered side piers + rear spine -> deep open drive channel!)
# Rear structural spine behind leadscrew: y in [+0.114, +0.164]
make_box(
    "z_tower_rear_spine",
    size=(TOWER_W, 0.050, TOWER_H),
    pos=(0.0, +0.1390, TOWER_Z_MID),
    mat=CHARCOAL_ALUM,
    bevel=0.0028,
    segments=3,
    role="z_tower",
)
# Left & right vertical machined side cheeks framing the recessed central drive channel
for side_idx, sx in enumerate((-1.0, +1.0)):
    make_box(
        f"z_tower_side_cheek_{side_idx}",
        size=(0.036, 0.030, TOWER_H - 0.008),
        pos=(sx * 0.058, +0.1030, TOWER_Z_MID),
        mat=DARK_GUNMETAL,
        bevel=0.0022,
        segments=3,
        role="z_tower",
    )
# Dark recessed drive-channel backing plate
make_box(
    "z_tower_channel_back",
    size=(0.080, 0.006, TOWER_H - 0.016),
    pos=(0.0, +0.1120, TOWER_Z_MID),
    mat=DARK_RECESS,
    bevel=0.0005,
    role="z_tower",
)
# Top machined brushed-aluminum Z-tower bearing cap plate
make_box(
    "z_tower_top_cap",
    size=(TOWER_W + 0.004, 0.078, 0.012),
    pos=(0.0, TOWER_Y_MID, Z_TOWER_TOP - 0.006),
    mat=BRUSHED_ALUM,
    bevel=0.0018,
    segments=3,
    role="z_tower",
)
# 4 stainless socket-head cap bolts on top Z-tower bearing cap
for bx in (-0.062, +0.062):
    for by in (+0.098, +0.152):
        make_cylinder(
            f"z_tower_top_bolt_{bx:+.3f}_{by:+.3f}",
            radius=0.0038,
            height=0.0032,
            pos=(bx, by, Z_TOWER_TOP + 0.0012),
            mat=POLISHED_STEEL,
            verts=18,
            bevel=0.0004,
            role="fastener",
        )

# 4B. Central Precision Stainless-Steel Leadscrew & Twin Hardened Linear Guide Rails
LEADSCREW_Y = +0.0990
LEADSCREW_H = TOWER_H - 0.022
LEADSCREW_Z_MID = Z_DECK + 0.010 + LEADSCREW_H * 0.5

# Core polished stainless leadscrew shaft (Ø13 mm)
make_cylinder(
    "z_tower_leadscrew_shaft",
    radius=0.0065,
    height=LEADSCREW_H,
    pos=(0.0, LEADSCREW_Y, LEADSCREW_Z_MID),
    mat=POLISHED_STEEL,
    verts=32,
    bevel=0.0004,
    role="z_leadscrew",
)
# Sculpted annular machined trapezoidal leadscrew thread collars (38 crisp thread rings)
bm_th = bmesh.new()
n_threads = 38
z_th_start = Z_DECK + 0.024
z_th_end = Z_TOWER_TOP - 0.022
for ti in range(n_threads):
    zt = z_th_start + (z_th_end - z_th_start) * (ti / (n_threads - 1))
    ret = bmesh.ops.create_cone(
        bm_th,
        cap_ends=True,
        cap_tris=False,
        segments=24,
        radius1=0.0080,
        radius2=0.0076,
        depth=0.0028,
        matrix=Matrix.Translation((0.0, LEADSCREW_Y, zt)),
    )
mesh_th = bpy.data.meshes.new("z_tower_leadscrew_threads_mesh")
bm_th.to_mesh(mesh_th)
bm_th.free()
_set_smooth_by_angle(mesh_th, smooth_all=False)
obj_th = bpy.data.objects.new("z_tower_leadscrew_threads", mesh_th)
scene.collection.objects.link(obj_th)
_register_part(obj_th, "z_tower_leadscrew_threads", BRUSHED_STEEL, "static", "z_leadscrew")

# Lower aluminum flexible stepper shaft coupler + upper pillow bearing block
make_cylinder(
    "z_tower_lower_coupler",
    radius=0.0135,
    height=0.022,
    pos=(0.0, LEADSCREW_Y, Z_DECK + 0.012),
    mat=BRUSHED_ALUM,
    verts=32,
    bevel=0.0008,
    role="z_leadscrew",
)
make_box(
    "z_tower_upper_bearing_block",
    size=(0.044, 0.024, 0.018),
    pos=(0.0, LEADSCREW_Y + 0.002, Z_TOWER_TOP - 0.021),
    mat=BRUSHED_ALUM,
    bevel=0.0015,
    role="z_leadscrew",
)

# Twin hardened polished stainless linear guide rails (Ø9 mm at x = ±0.032)
for side_idx, sx in enumerate((-1.0, +1.0)):
    make_cylinder(
        f"z_tower_linear_rail_{side_idx}",
        radius=0.0046,
        height=LEADSCREW_H,
        pos=(sx * 0.031, LEADSCREW_Y + 0.001, LEADSCREW_Z_MID),
        mat=POLISHED_STEEL,
        verts=28,
        bevel=0.0004,
        role="z_linear_rail",
    )

# 4C. Machined Z-Axis Carriage & Precision Flat Stainless Build / Fabrication Platform
# Z-carriage riding on leadscrew & twin rails (top kept strictly <= Z_STAGE_TOP = -0.0400)
make_box(
    "z_carriage_drive_block",
    size=(0.088, 0.032, 0.036),
    pos=(0.0, +0.0880, Z_STAGE_BOT - 0.0040),
    mat=BRUSHED_ALUM,
    bevel=0.0020,
    segments=3,
    role="z_carriage",
)
# Rigid cantilever support arm linking Z-carriage to rear of stainless build platform
make_box(
    "z_carriage_cantilever_arm",
    size=(0.094, 0.068, 0.018),
    pos=(0.0, +0.0520, Z_STAGE_BOT + 0.0040),
    mat=DARK_GUNMETAL,
    bevel=0.0020,
    segments=3,
    role="z_carriage",
)
# Formlabs quick-release cam-lock clamping handle nestled neatly at rear-right of cantilever arm
make_box(
    "z_carriage_cam_lock_lever",
    size=(0.020, 0.036, 0.011),
    pos=(+0.056, +0.0560, Z_STAGE_TOP - 0.0060),
    mat=BRUSHED_STEEL,
    bevel=0.0016,
    role="z_carriage",
)

# Lower chamfered anodized-charcoal Build Platform carrier frame (196 x 121 x 10 mm)
make_rounded_prism(
    "build_platform_carrier_frame",
    x_min=STAGE_X - STAGE_W * 0.5 + 0.002,
    x_max=STAGE_X + STAGE_W * 0.5 - 0.002,
    y_min=STAGE_Y - STAGE_D * 0.5 + 0.002,
    y_max=STAGE_Y + STAGE_D * 0.5 - 0.002,
    z_min=Z_STAGE_BOT,
    z_max=Z_STAGE_TOP - 0.0040,
    corner_r=0.006,
    mat=DARK_GUNMETAL,
    bevel=0.0014,
    corner_segs=6,
    role="build_platform",
)

# Precision-Ground Flat Brushed Stainless-Steel Build / Fabrication Platen (200 x 125 x 4 mm)
# TOP SURFACE EXACTLY AT Z_STAGE_TOP = -0.0400 m (sample_port_local_m sits cleanly on top!)
make_rounded_prism(
    "build_platform_stainless_plate",
    x_min=STAGE_X - STAGE_W * 0.5,
    x_max=STAGE_X + STAGE_W * 0.5,
    y_min=STAGE_Y - STAGE_D * 0.5,
    y_max=STAGE_Y + STAGE_D * 0.5,
    z_min=Z_STAGE_TOP - 0.0040,
    z_max=Z_STAGE_TOP,
    corner_r=0.005,
    mat=BRUSHED_STEEL,
    bevel=0.0008,
    corner_segs=6,
    role="build_platform",
)

# Twin front magnetic Flex-Plate release pull tabs (flush below top surface so work plane stays 100% flat)
for side_idx, sx in enumerate((-1.0, +1.0)):
    make_box(
        f"build_platform_flex_tab_{side_idx}",
        size=(0.026, 0.009, 0.0032),
        pos=(sx * 0.072, STAGE_Y - STAGE_D * 0.5 - 0.0032, Z_STAGE_TOP - 0.0026),
        mat=POLISHED_STEEL,
        bevel=0.0006,
        role="build_platform",
    )

# Ultra-thin flush perimeter alignment frame / fiducial marks on stainless build plate
for side_idx, sx in enumerate((-1.0, +1.0)):
    make_box(
        f"build_platform_fiducial_x_{side_idx}",
        size=(0.0012, 0.098, 0.00018),
        pos=(sx * 0.088, STAGE_Y, Z_STAGE_TOP + 0.00008),
        mat=ANODIZED_SILVER_TRIM,
        bevel=0.0,
        role="build_platform",
    )
for side_idx, sy in enumerate((-1.0, +1.0)):
    make_box(
        f"build_platform_fiducial_y_{side_idx}",
        size=(0.174, 0.0012, 0.00018),
        pos=(STAGE_X, STAGE_Y + sy * 0.050, Z_STAGE_TOP + 0.00008),
        mat=ANODIZED_SILVER_TRIM,
        bevel=0.0,
        role="build_platform",
    )


# ===========================================================================
# 5. REAR RESIN CARTRIDGE SILO, REAR HINGE PEDESTALS & SERVICE BULKHEAD
# ===========================================================================
# 5A. Iconic Formlabs Rear RFID Resin Cartridge (tucked in rear-left chamber bay inside hood swing!)
CART_X = -0.132
CART_Y = +0.126
make_rounded_prism(
    "rear_resin_cartridge_body",
    x_min=CART_X - 0.036,
    x_max=CART_X + 0.036,
    y_min=CART_Y - 0.032,
    y_max=CART_Y + 0.032,
    z_min=Z_DECK + 0.001,
    z_max=+0.140,
    corner_r=0.008,
    mat=MATTE_GRAPHITE,
    bevel=0.0020,
    corner_segs=6,
    role="resin_cartridge",
)
# Cartridge top vent cap & brushed handle rib
make_box(
    "rear_resin_cartridge_cap",
    size=(0.056, 0.044, 0.010),
    pos=(CART_X, CART_Y, +0.145),
    mat=DARK_GUNMETAL,
    bevel=0.0015,
    role="resin_cartridge",
)
make_cylinder(
    "rear_resin_cartridge_vent",
    radius=0.009,
    height=0.006,
    pos=(CART_X + 0.014, CART_Y, +0.152),
    mat=ANODIZED_SILVER_TRIM,
    verts=24,
    bevel=0.0006,
    role="resin_cartridge",
)
# Crisp white Formlabs cartridge material label + resin accent band + transparent level viewing window
make_box(
    "rear_resin_cartridge_label",
    size=(0.052, 0.0020, 0.088),
    pos=(CART_X, CART_Y - 0.0322, +0.044),
    mat=CARTRIDGE_LABEL,
    bevel=0.0003,
    role="resin_cartridge",
)
make_box(
    "rear_resin_cartridge_band",
    size=(0.052, 0.0024, 0.016),
    pos=(CART_X, CART_Y - 0.0324, +0.072),
    mat=UI_ORANGE_ACCENT,
    bevel=0.0002,
    role="resin_cartridge",
)
make_box(
    "rear_resin_cartridge_stripe",
    size=(0.036, 0.0024, 0.005),
    pos=(CART_X - 0.005, CART_Y - 0.0324, +0.046),
    mat=DARK_GUNMETAL,
    bevel=0.0002,
    role="resin_cartridge",
)
make_box(
    "rear_resin_cartridge_level_slot",
    size=(0.010, 0.0026, 0.145),
    pos=(CART_X + 0.022, CART_Y - 0.0324, +0.028),
    mat=CARTRIDGE_WINDOW,
    bevel=0.0004,
    role="resin_cartridge",
)

# 5B. Right Rear Heater / Air Circulation & Optical Sensor Module (balances rear-right bay)
make_rounded_prism(
    "rear_heater_blower_housing",
    x_min=+0.092,
    x_max=+0.168,
    y_min=+0.104,
    y_max=+0.160,
    z_min=Z_DECK + 0.001,
    z_max=-0.014,
    corner_r=0.007,
    mat=DARK_GUNMETAL,
    bevel=0.0018,
    corner_segs=6,
    role="chamber_heater",
)
for gi in range(5):
    make_box(
        f"rear_heater_vent_slat_{gi}",
        size=(0.056, 0.003, 0.006),
        pos=(+0.130, +0.1035, -0.092 + gi * 0.014),
        mat=DARK_RECESS,
        bevel=0.0003,
        role="chamber_heater",
    )

# 5C. Static Rear Damped Hinge Pedestals (mounted on rear deck ledge at y = +0.1680, z = -0.1060)
HINGE_XS = (-0.134, +0.134)
for side_idx, hx in enumerate(HINGE_XS):
    # Static hinge mounting block bolted onto rear base deck
    make_box(
        f"static_hinge_pedestal_{side_idx}",
        size=(0.036, 0.016, 0.018),
        pos=(hx, Y_HOOD_REAR + 0.004, HINGE_ORIGIN_1TO1.z - 0.001),
        mat=DARK_GUNMETAL,
        bevel=0.0015,
        role="hinge_static",
    )
    # Polished stainless hinge pivot pin aligned along X axis!
    make_cylinder(
        f"static_hinge_pin_{side_idx}",
        radius=0.0042,
        height=0.044,
        pos=(hx, HINGE_ORIGIN_1TO1.y, HINGE_ORIGIN_1TO1.z),
        mat=POLISHED_STEEL,
        verts=24,
        bevel=0.0005,
        rot=(0.0, math.pi * 0.5, 0.0),
        role="hinge_static",
    )

# Manual 2.3.2 items 11–14. From the rear, viewer right is -X.
for label, x, z, w, h, finish in [
    ("filter", 0., -.189, .258, .122, DARK_GUNMETAL),
    ("switch", -.156, -.151, .019, .022, VITON_RUBBER),
    ("power", -.156, -.212, .03, .022, DARK_RECESS),
    ("usb_c", .156, -.165, .010, .004, DARK_RECESS),
    ("ethernet", .156, -.209, .016, .014, DARK_RECESS),
]:
    make_box("rear_"+label, size=(w, .005, h), pos=(x, Y_BASE_REAR+.0025, z),
             mat=finish, bevel=.001, role="rear_bulkhead")


# 6. MOVABLE REAR-HINGED TRANSLUCENT SAFETY-ORANGE UV HOOD (door_m*.obj)
#    All vertices authored cleanly in DOOR_PIVOT local frame relative to HINGE_ORIGIN_1TO1!
# ===========================================================================
HOOD_X0, HOOD_X1 = -0.1975, +0.1975
HOOD_Y0, HOOD_Y1 = Y_HOOD_FRONT, Y_HOOD_REAR
HOOD_Z_BOT = Z_DECK + 0.0015      # -0.1105 (seats flush on base deck gasket)
HOOD_Z_FRAME_TOP = -0.0890        # 21.5 mm dark perimeter base trim frame
HOOD_WALL_T = 0.0048              # Realistic 4.8 mm optical acrylic wall thickness

# 6A. Bottom Black Viton UV-Blocking Seal Gasket under Hood Frame
make_hollow_rounded_frame(
    "hood_bottom_viton_gasket",
    x_min=HOOD_X0 + 0.002,
    x_max=HOOD_X1 - 0.002,
    y_min=HOOD_Y0 + 0.002,
    y_max=HOOD_Y1 - 0.002,
    z_min=Z_DECK + 0.0004,
    z_max=HOOD_Z_BOT + 0.0012,
    wall_t=0.0085,
    corner_r=CORNER_R - 0.002,
    mat=VITON_RUBBER,
    corner_segs=10,
    group="door",
    role="hood_seal",
)

# 6B. Lower Wrap-Around Dark Charcoal Structural Hood Frame Rail (z in [-0.1105, -0.0890])
make_hollow_rounded_frame(
    "hood_lower_rim",
    x_min=HOOD_X0,
    x_max=HOOD_X1,
    y_min=HOOD_Y0,
    y_max=HOOD_Y1,
    z_min=HOOD_Z_BOT,
    z_max=HOOD_Z_FRAME_TOP,
    wall_t=0.0110,
    corner_r=CORNER_R - 0.0005,
    mat=SHELL,
    corner_segs=10,
    group="door",
    role="hood_frame",
)

# Subtle dark structural rear spine corner mullions tying lower frame to upper crown at rear corners
for side_idx, sx in enumerate((-1.0, +1.0)):
    make_box(
        f"hood_rear_corner_mullion_{side_idx}",
        size=(0.014, 0.012, Z_TOP - HOOD_Z_FRAME_TOP - 0.014),
        pos=(sx * (HOOD_X1 - 0.010), HOOD_Y1 - 0.006, (HOOD_Z_FRAME_TOP + Z_TOP - 0.014) * 0.5),
        mat=HOOD_DARK_FRAME,
        bevel=0.0015,
        group="door",
        role="hood_frame",
    )

# 6C. Iconic 5-Sided Hollow Translucent Safety-Orange UV-Blocking Acrylic Hood Shell
# Built as a genuine watertight 4.8 mm thick hollow shell with rounded vertical corners
# and a crisp 2-step beveled crown top up to Z_TOP = +0.2770 m!
def build_hollow_uv_orange_hood() -> bpy.types.Object:
    bm = bmesh.new()
    segs = 10
    r_base = CORNER_R - 0.0008

    # Outer shell vertical + beveled crown rings (world 1:1 coords before hinge shift)
    outer_specs = [
        (0.0000, HOOD_Z_FRAME_TOP - 0.0005),
        (0.0000, Z_TOP - 0.0130),
        (0.0042, Z_TOP - 0.0040),
        (0.0115, Z_TOP),
    ]
    # Inner hollow cavity rings (inset by HOOD_WALL_T = 4.8 mm)
    t = HOOD_WALL_T
    inner_specs = [
        (t + 0.0000, HOOD_Z_FRAME_TOP - 0.0005),
        (t + 0.0000, Z_TOP - 0.0130 - t * 0.70),
        (t + 0.0040, Z_TOP - 0.0040 - t * 0.85),
        (t + 0.0110, Z_TOP - t),
    ]

    outer_rings: list[list] = []
    for inset, z in outer_specs:
        pts = rounded_rect_loop(
            HOOD_X0 + inset,
            HOOD_X1 - inset,
            HOOD_Y0 + inset,
            HOOD_Y1 - inset,
            max(0.003, r_base - inset * 0.6),
            segs=segs,
        )
        outer_rings.append([bm.verts.new(Vector((x, y, z)) - HINGE_ORIGIN_1TO1) for x, y in pts])

    inner_rings: list[list] = []
    for inset, z in inner_specs:
        pts = rounded_rect_loop(
            HOOD_X0 + inset,
            HOOD_X1 - inset,
            HOOD_Y0 + inset,
            HOOD_Y1 - inset,
            max(0.002, r_base - inset * 0.6),
            segs=segs,
        )
        inner_rings.append([bm.verts.new(Vector((x, y, z)) - HINGE_ORIGIN_1TO1) for x, y in pts])

    n = len(outer_rings[0])
    # Outer walls + crown bevel bands
    for r_i in range(len(outer_rings) - 1):
        r0, r1 = outer_rings[r_i], outer_rings[r_i + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    # Outer flat top roof cap
    bm.faces.new(outer_rings[-1])

    # Inner hollow cavity walls + inner crown bevel (reversed winding for inward normals)
    for r_i in range(len(inner_rings) - 1):
        r0, r1 = inner_rings[r_i], inner_rings[r_i + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((r0[j], r0[i], r1[i], r1[j]))
    # Inner flat ceiling cap
    bm.faces.new(list(reversed(inner_rings[-1])))

    # Bottom rim connecting outer base ring to inner base ring
    ob, ib = outer_rings[0], inner_rings[0]
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((ib[i], ib[j], ob[j], ob[i]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("hood_uv_orange_shell_mesh")
    bm.to_mesh(mesh)
    bm.free()

    # Smooth curved corners & bevels while keeping flat faces optically crisp
    for p in mesh.polygons:
        nx, ny, nz = abs(p.normal.x), abs(p.normal.y), abs(p.normal.z)
        p.use_smooth = not (nx > 0.985 or ny > 0.985 or nz > 0.985)

    obj = bpy.data.objects.new("hood_uv_orange_shell", mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector((0.0, 0.0, 0.0))
    return _register_part(obj, "hood_uv_orange_shell", UV_ORANGE_HOOD, "door", "uv_hood")


build_hollow_uv_orange_hood()

# 6D. Luminous Deep-Orange Beveled Crown Trim Accent (highlights iconic Formlabs orange edge refraction!)
make_hollow_rounded_frame(
    "hood_crown_orange_edge_highlight",
    x_min=HOOD_X0 + 0.0085,
    x_max=HOOD_X1 - 0.0085,
    y_min=HOOD_Y0 + 0.0085,
    y_max=HOOD_Y1 - 0.0085,
    z_min=Z_TOP - 0.0046,
    z_max=Z_TOP - 0.0012,
    wall_t=0.0035,
    corner_r=0.008,
    mat=UV_ORANGE_EDGE,
    corner_segs=10,
    group="door",
    role="uv_hood_trim",
)

# 6E. Twin Machined Brushed-Aluminum Rear Hinge Straps (wrap cleanly onto static hinge pins!)
for side_idx, hx in enumerate(HINGE_XS):
    # Rotating hinge barrel knuckle centered ON HINGE_ORIGIN_1TO1 (y = +0.1680, z = -0.1060)
    make_cylinder(
        f"hood_hinge_knuckle_{side_idx}",
        radius=0.0078,
        height=0.022,
        pos=(hx, HINGE_ORIGIN_1TO1.y, HINGE_ORIGIN_1TO1.z),
        mat=BRUSHED_ALUM,
        verts=28,
        bevel=0.0008,
        rot=(0.0, math.pi * 0.5, 0.0),
        group="door",
        role="hinge_movable",
    )
    # Vertical reinforcement strap bolted up the rear frame of the orange hood
    make_box(
        f"hood_hinge_strap_{side_idx}",
        size=(0.020, 0.007, 0.056),
        pos=(hx, HOOD_Y1 + 0.0010, HINGE_ORIGIN_1TO1.z + 0.028),
        mat=DARK_GUNMETAL,
        bevel=0.0012,
        group="door",
        role="hinge_movable",
    )

# The cover lifts at the rim. Do not add a projecting central handle.
# Front-center underside magnetic safety-interlock striker tab
make_box(
    "hood_interlock_striker",
    size=(0.020, 0.008, 0.0022),
    pos=(0.0, HOOD_Y0 + 0.009, HOOD_Z_BOT + 0.0015),
    mat=POLISHED_STEEL,
    bevel=0.0004,
    group="door",
    role="safety_interlock",
)


# ===========================================================================
# 7. EXPORT CLEAN GLB (INSTRUMENT ONLY), NORMALIZED MUJOCO OBJS & ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 7A. Export GLB in closed state before adding studio cyclorama / lights / camera
bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "formlabs_form4_fab.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")

# Remove any stale legacy fabrication_station_m*.obj files before exporting fresh submeshes!
for stale in HUB_EXPORT_DIR.glob("fabrication_station_m*.obj"):
    stale.unlink()
    print(f"[CLEANUP] Removed stale legacy mesh: {stale.name}")


# 7B. Evaluated Triangle Mesh OBJ Exporter (Exact Z-up & Hinge-Local Origin for door!)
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
        mat_name = obj.data.materials[0].name if obj.data.materials else "formlabs_charcoal_aluminum"
        eval_obj = obj.evaluated_get(dg)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()

        if mat_name not in buckets:
            buckets[mat_name] = {"verts": [], "faces": []}
        b = buckets[mat_name]
        base_idx = len(b["verts"])

        mat_w = eval_obj.matrix_world
        local_verts: list[tuple[float, float, float]] = []
        for v in mesh.vertices:
            pw = mat_w @ v.co
            pn = (pw - origin_shift_1to1) * scale
            local_verts.append((pn.x, pn.y, pn.z))
            bmin.x = min(bmin.x, pn.x)
            bmin.y = min(bmin.y, pn.y)
            bmin.z = min(bmin.z, pn.z)
            bmax.x = max(bmax.x, pn.x)
            bmax.y = max(bmax.y, pn.y)
            bmax.z = max(bmax.z, pn.z)

        b["verts"].extend(local_verts)
        for tri in mesh.loop_triangles:
            i0, i1, i2 = tri.vertices[0], tri.vertices[1], tri.vertices[2]
            p0 = Vector(local_verts[i0])
            p1 = Vector(local_verts[i1])
            p2 = Vector(local_verts[i2])
            area = 0.5 * (p1 - p0).cross(p2 - p0).length
            if area < 1e-12:
                continue
            b["faces"].append((base_idx + i0 + 1, base_idx + i1 + 1, base_idx + i2 + 1))

        eval_obj.to_mesh_clear()

    for old_obj in out_dir.glob(f"{prefix}_m*.obj"):
        old_obj.unlink()

    submeshes: list[dict] = []
    for idx, (mname, b) in enumerate(sorted(buckets.items())):
        if not b["faces"]:
            continue
        fn = f"{prefix}_m{idx:02d}.obj"
        fpath = out_dir / fn
        lines = [f"# Formlabs Form 4 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.18, 0.19, 0.21, 1.0], "specular": 0.55, "shininess": 0.60})
        submeshes.append({
            "obj": f"fabrication_station/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


# Ensure UV hood is CLOSED (0.0 rad) during OBJ export!
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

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


def box_from_bounds_1to1(
    name: str,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
) -> dict:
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


# Hollow-chamber collision boxes in normalized local frame:
#   1. Outer housing and right display glass.
#   2. resin_tank_frame: LFD resin tank seated on deck below build platform
#   3. rear_z_tower: vertical rear Z-axis column + leadscrew behind build platform
#   4. rear_cartridge_silo: rear-left resin cartridge housing behind build platform
#   5. stainless_build_platform: precision flat stainless build stage whose top face sits
#      EXACTLY at Z_STAGE_TOP = -0.0400!
#   6. z_carriage_arm: rigid cantilever bridge behind platform (top flush <= Z_STAGE_TOP)
#   -> Entire upper & front build chamber above the flat stainless build platform is 100% HOLLOW!
collision_boxes = [
    box_from_bounds_1to1("lower_printer_base", -0.1970, +0.1970, Y_BASE_FRONT, +0.1780, Z_BOTTOM, Z_DECK),
    box_from_bounds_1to1("display", SCR_X-.0905, SCR_X+.0905, SCR_Y_GLASS-.001, Y_BASE_FRONT, SCR_Z-.064, SCR_Z+.064),
    box_from_bounds_1to1("resin_tank_frame", TANK_X0, TANK_X1, TANK_Y0, TANK_Y1, Z_DECK, Z_TANK_TOP),
    box_from_bounds_1to1("rear_z_tower", -0.0760, +0.0760, Z_TOWER_FRONT_Y, Z_TOWER_REAR_Y, Z_DECK, Z_TOWER_TOP),
    box_from_bounds_1to1("rear_cartridge_silo", -0.1680, -0.0960, +0.0940, +0.1580, Z_DECK, +0.1520),
    box_from_bounds_1to1(
        "stainless_build_platform",
        STAGE_X - STAGE_W * 0.5,
        STAGE_X + STAGE_W * 0.5,
        STAGE_Y - STAGE_D * 0.5,
        STAGE_Y + STAGE_D * 0.5,
        Z_STAGE_BOT,
        Z_STAGE_TOP,
    ),
    box_from_bounds_1to1("z_carriage_arm", -0.0470, +0.0470, STAGE_Y + STAGE_D * 0.5, Z_TOWER_FRONT_Y, Z_STAGE_BOT - 0.008, Z_STAGE_TOP),
]

articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "fabrication_station",
    "commercial_model": "Formlabs Form 4 Precision Masked SLA 3D Printer & Fabrication Station",
    "manual_source": "assets/formlabs_form4_fab_v1/equipment_research.json",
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
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN_1TO1),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED_1TO1),
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT_1TO1),
    "buttons_local_m": {},
    "touchscreen": {"center_local_m": norm_pt(Vector((SCR_X, SCR_Y_GLASS-.001, SCR_Z))),
                    "normal": [0, -1, 0], "size_m": [.181, .128],
                    "geometry": "photo_estimate", "ui_implemented": False},
    "collision_boxes_local": collision_boxes,
}

art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
# 8. BRIGHT STUDIO CYCLORAMA SWEEP, 3-POINT SOFTBOXES & CYCLES RENDERS
# ===========================================================================
studio_sweep_mat = make_material("studio_bright_sweep", (0.76, 0.79, 0.82), metallic=0.0, roughness=0.78)


def build_studio_sweep() -> bpy.types.Object:
    bm = bmesh.new()
    prof_yz: list[tuple[float, float]] = [(-3.4, Z_BOTTOM), (1.15, Z_BOTTOM)]
    r_curve = 1.55
    cy = 1.15
    cz = Z_BOTTOM + r_curve
    for k in range(1, 17):
        ang = -math.pi * 0.5 + (math.pi * 0.5) * (k / 16)
        prof_yz.append((cy + r_curve * math.cos(ang), cz + r_curve * math.sin(ang)))
    prof_yz.append((cy + r_curve, cz + 2.0))

    half_w = 4.6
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
    obj = bpy.data.objects.new("StudioSweep", mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(studio_sweep_mat)
    return obj


build_studio_sweep()


def add_area_light(
    name: str,
    pos: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    size: float,
    size_y: float | None = None,
    color: tuple[float, float, float] = (1.0, 1.0, 1.0),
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


# Crisp Formlabs industrial product studio lighting:
# Warm key softbox left-front, cool rim strip right to catch beveled orange acrylic & stainless steel,
# bright overhead chamber fill to illuminate build platform & leadscrew inside the open bay!
add_area_light("KeySoftboxLeft", (-1.45, -0.55, 1.25), (0.0, 0.0, 0.0), energy=185.0, size=1.15, color=(1.0, 0.99, 0.97))
add_area_light("RimStripRight", (+1.45, +0.25, 1.05), (0.0, 0.02, 0.04), energy=165.0, size=0.55, size_y=1.55, color=(0.91, 0.96, 1.0))
add_area_light("BackSweepGlow", (0.0, +1.70, 1.30), (0.0, +0.75, 0.12), energy=125.0, size=2.10, color=(0.97, 0.98, 1.0))
add_area_light("ChamberSpotFill", (-0.18, -0.45, 1.25), (STAGE_X, STAGE_Y, Z_STAGE_TOP), energy=75.0, size=0.45, color=(1.0, 1.0, 1.0))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 48.0
cam_data.clip_start = 0.05
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

# Elevated 3/4 front-right hero camera framing BOTH closed & 75.6 deg open hood cleanly!
cam_pos = Vector((0.86, -1.32, 0.44))
cam_target = Vector((0.0, +0.045, +0.020))
cam_obj.location = cam_pos
cam_obj.rotation_euler = (cam_target - cam_pos).to_track_quat("-Z", "Y").to_euler()

# Save compact native .blend in CLOSED pose
# Upgrade UV_ORANGE_HOOD node tree for physically accurate Beer-Lambert optical amber-orange
# UV-filtering acrylic in Cycles (after glTF-standard Principled BSDF GLB export!)
def _upgrade_uv_orange_for_cycles(mat: bpy.types.Material) -> None:
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    # Tinted Transparent BSDF gives true optical 405nm-blocking safety-orange transmission with ZERO milky haze!
    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    trans.inputs["Color"].default_value = (
        srgb_to_linear(0.99),
        srgb_to_linear(0.42),
        srgb_to_linear(0.055),
        1.0,
    )
    gloss = nt.nodes.new("ShaderNodeBsdfPrincipled")
    gloss.inputs["Base Color"].default_value = (
        srgb_to_linear(0.96),
        srgb_to_linear(0.24),
        srgb_to_linear(0.008),
        1.0,
    )
    gloss.inputs["Metallic"].default_value = 0.0
    gloss.inputs["Roughness"].default_value = 0.032
    gloss.inputs["IOR"].default_value = 1.54
    if "Specular IOR Level" in gloss.inputs:
        gloss.inputs["Specular IOR Level"].default_value = 1.0
    if "Coat Weight" in gloss.inputs:
        gloss.inputs["Coat Weight"].default_value = 1.0
        gloss.inputs["Coat Roughness"].default_value = 0.018

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.28
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.0
    mr.inputs["From Max"].default_value = 1.0
    mr.inputs["To Min"].default_value = 0.14
    mr.inputs["To Max"].default_value = 0.62
    nt.links.new(lw.outputs["Facing"], mr.inputs["Value"])

    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(mr.outputs["Result"], mix.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix.inputs[1])
    nt.links.new(gloss.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])


_upgrade_uv_orange_for_cycles(UV_ORANGE_HOOD)

DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "formlabs_form4_fab.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

# Render 1: CLOSED pose (iconic translucent safety-orange UV hood seated flush on charcoal base)
closed_png = EVIDENCE_DIR / "formlabs_form4_closed.png"
scene.render.filepath = str(closed_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] CLOSED saved: {closed_png}")

# Render 2: OPEN pose (+1.32 rad around axis [-1, 0, 0] == Euler X = -1.32 rad!)
DOOR_PIVOT.rotation_euler = (-HINGE_OPEN_RAD, 0.0, 0.0)
bpy.context.view_layer.update()
handle_open_world = DOOR_PIVOT.matrix_world @ (HANDLE_CLOSED_1TO1 - HINGE_ORIGIN_1TO1)
print(f"[VERIFY] Open cover rim 1:1 world pos (should rise in +Z!): {tuple(round(c, 4) for c in handle_open_world)}")

open_png = EVIDENCE_DIR / "formlabs_form4_open.png"
scene.render.filepath = str(open_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] OPEN saved: {open_png}")

# Restore closed pose in memory
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
print("FORMLABS_FORM4_BUILD_COMPLETE")
