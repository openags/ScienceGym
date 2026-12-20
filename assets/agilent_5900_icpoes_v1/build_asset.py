"""Datasheet-grounded, mechanically articulated 3D asset builder for
ScienceGym Phase 3 Wave D #3 (Instrument #63):

  device_type      = "icp_oes"
  commercial_model = "Agilent 5900 ICP-OES (SVDV) with Agilent SPS 4 Autosampler"

Grounding (see equipment_research.json):
  * Agilent 5800/5900 ICP-OES Site Preparation Guide:
      spectrometer 625 W x 740 D x 887 H mm, 90 kg; SPS 4 600 W x 363 D (320 body) x 510 H mm, 15 kg
      power switch on LEFT side; exhaust duct on top; rear gas / water / mains / LAN connections
  * Agilent 5900 brochure / user guide: vertical torch in a FRONT-LEFT torch compartment behind an
    interlocked side-hinged door (vertical axis, left edge, swings outward); plug-and-play torch loader;
    copper RF load coil; cooled-cone interface; cyclonic glass spray chamber + concentric nebulizer;
    front-left peristaltic pump.
  * Agilent SPS 4: 4 x 60-position racks (16 mm tubes), central standards rack + rinse station,
    XYZ probe arm on rear tower.

Target: Blender 5.3 (headless).  No legacy `use_auto_smooth`.  Cycles CPU + OpenImageDenoise, 960x720.

Run:
  "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" --background --python build_asset.py

Outputs:
  geometry/agilent_5900_icpoes.{blend,glb}
  evidence/{hero_closed,hero_open,autosampler_closeup,rear_io}.png
  lab_meshes_extracted/icp_oes/{static_mXX.obj, door_mXX.obj, articulation.json}
"""
from __future__ import annotations

import json
import os
import math
import struct
import sys
import zlib
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector

# ===========================================================================
# 0. PATHS & 1:1 METRIC COORDINATE ARCHITECTURE (Z-up, front = -Y, centred XY, bottom flush)
# ===========================================================================
ASSET_ROOT = Path(__file__).resolve().parent
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
OUTPUT_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
GEOM_DIR = OUTPUT_ROOT / ASSET_ROOT.name / "geometry"
EVIDENCE_DIR = OUTPUT_ROOT / ASSET_ROOT.name / "evidence"
HUB_EXPORT_DIR = OUTPUT_ROOT / "lab_meshes_extracted" / "icp_oes"
for _d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

SKIP_RENDER = "--skip-render" in sys.argv

# Assembly envelope: SPS 4 (600) + 25 mm gap + Agilent 5900 (625) = 1250 W; 740 D; 887 H
REAL_W, REAL_D, REAL_H = 1.2500, 0.7400, 0.8870
X_MIN, X_MAX = -REAL_W * 0.5, REAL_W * 0.5
Y_MIN, Y_MAX = -REAL_D * 0.5, REAL_D * 0.5
ZB = -REAL_H * 0.5           # -0.4435 bench plane
Z_TOP = REAL_H * 0.5

TARGET_SIZE = (0.6000, 0.4000, 0.4500)
NORM_SCALE = min(TARGET_SIZE[0] / REAL_W, TARGET_SIZE[1] / REAL_D, TARGET_SIZE[2] / REAL_H)  # 0.48 (width-limited)
NORM_SIZE = (REAL_W * NORM_SCALE, REAL_D * NORM_SCALE, REAL_H * NORM_SCALE)


def Z(h: float) -> float:
    """Absolute Z for a height `h` (m) above the bench."""
    return ZB + h


# --- Spectrometer stations (1:1 m) ---
XI0, XI1 = 0.0, 0.625          # spectrometer X span
XI_CORE = 0.621                # core body; 4 mm side cladding reaches X_MAX
Y_FRONT = -0.352               # main front face
Y_FASCIA_BACK = -0.350         # lower body face behind charcoal fascia
Y_REAR = 0.362                 # rear cover face; connectors protrude to Y_MAX = +0.370
H_PLINTH0, H_PLINTH1 = 0.012, 0.060
H_LOWER_TOP = 0.290
H_OPEN0, H_OPEN1 = 0.300, 0.740        # torch compartment opening (440 mm)
X_OPEN0, X_OPEN1 = 0.012, 0.300        # (288 mm)
Y_CAVITY_BACK = -0.080                 # 272 mm deep cavity
H_BODY_TOP = 0.860
H_COVER_TOP = 0.872
H_CHIMNEY_TOP = 0.887                  # = REAL_H

# Torch compartment door (side-hinged, vertical axis on LEFT edge, swings outward)
DOOR_X0, DOOR_X1 = 0.0105, 0.308
DOOR_H0, DOOR_H1 = 0.292, 0.748
DOOR_Y_OUT, DOOR_Y_IN = -0.360, -0.354
HINGE_ORIGIN_1TO1 = Vector((0.004, -0.360, Z(0.520)))
HINGE_AXIS = (0.0, 0.0, -1.0)
HINGE_OPEN_RAD = 1.75
KNUCKLE_R = 0.0045
HINGE_CENTERS_H = (0.340, 0.700)
HANDLE_X, HANDLE_Y, HANDLE_H = 0.285, -0.3645, 0.520
HANDLE_CLOSED_1TO1 = Vector((HANDLE_X, HANDLE_Y, Z(HANDLE_H)))

# Torch / sample-introduction internals
TORCH_X, TORCH_Y = 0.156, -0.200

# Proxy console buttons (proud at Y_MIN, 50 mm pitch)
BTN_H = 0.158
BUTTONS_1TO1 = {
    "PLASMA": Vector((0.415, Y_MIN, Z(BTN_H))),
    "CAL": Vector((0.465, Y_MIN, Z(BTN_H))),
    "RUN": Vector((0.515, Y_MIN, Z(BTN_H))),
    "STOP": Vector((0.565, Y_MIN, Z(BTN_H))),
}

# --- SPS 4 autosampler stations (1:1 m) ---
XS0, XS1 = -0.625, -0.025
YS0, YS1 = -0.350, -0.004            # body (320 mm incl. tower) ; rear rinse pump to +0.013 (363 mm)
DECK_TOP = -0.1695 / NORM_SCALE      # -0.353125 -> 90.375 mm above bench
RACK_TOP = -0.1195 / NORM_SCALE      # -0.248958 -> 194.542 mm above bench (= sample port plane)
RACK_W, RACK_D = 0.118, 0.250
RACK_PX, RACK_PY = 0.0185, 0.023
RACK_COLS, RACK_ROWS = 6, 10
RACK_Y = -0.1965
RACK_XS = (-0.55075, -0.42775, -0.22225, -0.09925)
CENTER_X0, CENTER_X1 = -0.365, -0.285
TOWER_Y0, TOWER_Y1 = -0.064, -0.004
H_TOWER_TOP = 0.440
H_SPS_TOP = 0.510
PROBE_X, PROBE_Y = -0.325, -0.094

# Sample port: rack 1 / row 1 (front) / column 3 -> exact normalized (-0.2688, -0.144, -0.1195)
SAMPLE_PORT_NORM = [-0.2688, -0.144, -0.1195]
# Check analytically derived coordinates before Blender's float32 conversion.
SAMPLE_PORT_1TO1 = tuple(v / NORM_SCALE for v in SAMPLE_PORT_NORM)
PORT_RACK, PORT_COL, PORT_ROW = 0, 2, 0


def rack_hole_xy(rack_i: int, col: int, row: int) -> tuple[float, float]:
    return (RACK_XS[rack_i] + (col - 2.5) * RACK_PX, RACK_Y + (row - 4.5) * RACK_PY)


assert abs(rack_hole_xy(PORT_RACK, PORT_COL, PORT_ROW)[0] - SAMPLE_PORT_1TO1[0]) < 1e-9
assert abs(rack_hole_xy(PORT_RACK, PORT_COL, PORT_ROW)[1] - SAMPLE_PORT_1TO1[1]) < 1e-9
assert abs(RACK_TOP - SAMPLE_PORT_1TO1[2]) < 1e-12

# ===========================================================================
# 1. BLENDER 5.3 SCENE + CYCLES CPU / OIDN
# ===========================================================================
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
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
scene.cycles.max_bounces = 8
scene.cycles.diffuse_bounces = 4
scene.cycles.glossy_bounces = 4
scene.cycles.transmission_bounces = 8
scene.cycles.transparent_max_bounces = 12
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
scene.view_settings.exposure = -1.9
bpy.context.preferences.filepaths.save_version = 0

world = bpy.data.worlds.new("StudioWorld5900")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
_bg = world.node_tree.nodes.get("Background")
_bg.inputs[0].default_value = (0.86, 0.89, 0.93, 1.0)
_bg.inputs[1].default_value = 0.70

# ===========================================================================
# 2. MATERIALS
# ===========================================================================
MAT_META: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(name, srgb, metallic=0.0, roughness=0.35, coat=0.0, emission_srgb=None,
                  emission_strength=0.0, bump_strength=0.0, bump_scale=340.0, anisotropic_bump=False):
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.06
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (14.0, 1.0, 1.0)
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = bump_scale
        tex.inputs["Detail"].default_value = 4.0
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = bump_strength
        bmp.inputs["Distance"].default_value = 0.0001
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])
    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), 1.0],
        "specular": round(min(0.94, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.95, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


def make_glass(name, srgb, alpha_meta=0.35, roughness=0.02, ior=1.46, tint_strength=1.0):
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha_meta)
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = ior
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = tint_strength
    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), alpha_meta],
        "specular": 0.92,
        "shininess": 0.94,
    }
    return mat


def _write_rgba_png(path: Path, rgba_bottom_up: np.ndarray) -> None:
    h, w, _ = rgba_bottom_up.shape
    u8 = np.clip(np.round(rgba_bottom_up[::-1] * 255.0), 0, 255).astype(np.uint8)
    raw = b"".join(b"\x00" + u8[y].tobytes() for y in range(h))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))


_STROKE_FONT: dict[str, list[list[tuple[float, float]]]] = {
    "0": [[(0.16, 0.05), (0.84, 0.05), (0.94, 0.22), (0.94, 0.78), (0.84, 0.95), (0.16, 0.95), (0.06, 0.78), (0.06, 0.22), (0.16, 0.05)], [(0.24, 0.22), (0.76, 0.78)]],
    "1": [[(0.24, 0.78), (0.54, 0.95), (0.54, 0.05)], [(0.22, 0.05), (0.84, 0.05)]],
    "2": [[(0.08, 0.78), (0.24, 0.95), (0.78, 0.95), (0.92, 0.78), (0.92, 0.60), (0.08, 0.05), (0.94, 0.05)]],
    "3": [[(0.10, 0.84), (0.24, 0.95), (0.78, 0.95), (0.92, 0.78), (0.78, 0.52), (0.36, 0.52)], [(0.78, 0.52), (0.94, 0.30), (0.78, 0.05), (0.22, 0.05), (0.08, 0.18)]],
    "4": [[(0.76, 0.05), (0.76, 0.95), (0.08, 0.34), (0.94, 0.34)]],
    "5": [[(0.90, 0.95), (0.14, 0.95), (0.10, 0.54), (0.74, 0.54), (0.92, 0.38), (0.92, 0.20), (0.76, 0.05), (0.18, 0.05), (0.08, 0.16)]],
    "6": [[(0.86, 0.86), (0.72, 0.95), (0.24, 0.95), (0.08, 0.72), (0.08, 0.22), (0.24, 0.05), (0.76, 0.05), (0.92, 0.22), (0.92, 0.42), (0.76, 0.56), (0.10, 0.56)]],
    "7": [[(0.08, 0.95), (0.94, 0.95), (0.36, 0.05)]],
    "8": [[(0.24, 0.52), (0.10, 0.66), (0.10, 0.82), (0.26, 0.95), (0.74, 0.95), (0.90, 0.82), (0.90, 0.66), (0.76, 0.52), (0.24, 0.52), (0.08, 0.36), (0.08, 0.20), (0.24, 0.05), (0.76, 0.05), (0.92, 0.20), (0.92, 0.36), (0.76, 0.52)]],
    "9": [[(0.14, 0.14), (0.28, 0.05), (0.75, 0.05), (0.92, 0.28), (0.92, 0.78), (0.75, 0.95), (0.24, 0.95), (0.08, 0.78), (0.08, 0.58), (0.24, 0.44), (0.90, 0.44)]],
    ".": [[(0.40, 0.06), (0.60, 0.06), (0.60, 0.18), (0.40, 0.18), (0.40, 0.06)]],
    ":": [[(0.42, 0.72), (0.58, 0.72)], [(0.42, 0.22), (0.58, 0.22)]],
    "|": [[(0.50, 0.02), (0.50, 0.98)]],
    "-": [[(0.15, 0.50), (0.85, 0.50)]],
    "+": [[(0.16, 0.50), (0.84, 0.50)], [(0.50, 0.16), (0.50, 0.84)]],
    "/": [[(0.14, 0.05), (0.86, 0.95)]],
    ">": [[(0.16, 0.82), (0.84, 0.50), (0.16, 0.18)]],
    "A": [[(0.06, 0.05), (0.50, 0.95), (0.94, 0.05)], [(0.22, 0.36), (0.78, 0.36)]],
    "B": [[(0.10, 0.05), (0.10, 0.95), (0.72, 0.95), (0.88, 0.80), (0.88, 0.64), (0.72, 0.52), (0.10, 0.52)], [(0.72, 0.52), (0.92, 0.38), (0.92, 0.20), (0.74, 0.05), (0.10, 0.05)]],
    "C": [[(0.90, 0.80), (0.74, 0.95), (0.28, 0.95), (0.08, 0.74), (0.08, 0.26), (0.28, 0.05), (0.74, 0.05), (0.90, 0.20)]],
    "D": [[(0.10, 0.05), (0.10, 0.95), (0.64, 0.95), (0.90, 0.72), (0.90, 0.28), (0.64, 0.05), (0.10, 0.05)]],
    "E": [[(0.88, 0.95), (0.10, 0.95), (0.10, 0.05), (0.88, 0.05)], [(0.10, 0.52), (0.74, 0.52)]],
    "F": [[(0.88, 0.95), (0.10, 0.95), (0.10, 0.05)], [(0.10, 0.52), (0.72, 0.52)]],
    "G": [[(0.88, 0.80), (0.72, 0.95), (0.28, 0.95), (0.08, 0.74), (0.08, 0.26), (0.28, 0.05), (0.76, 0.05), (0.92, 0.22), (0.92, 0.48), (0.54, 0.48)]],
    "H": [[(0.10, 0.05), (0.10, 0.95)], [(0.90, 0.05), (0.90, 0.95)], [(0.10, 0.52), (0.90, 0.52)]],
    "I": [[(0.24, 0.95), (0.76, 0.95)], [(0.50, 0.95), (0.50, 0.05)], [(0.24, 0.05), (0.76, 0.05)]],
    "J": [[(0.24, 0.95), (0.86, 0.95)], [(0.70, 0.95), (0.70, 0.24), (0.52, 0.05), (0.24, 0.05), (0.10, 0.22)]],
    "K": [[(0.10, 0.05), (0.10, 0.95)], [(0.90, 0.95), (0.14, 0.48), (0.92, 0.05)]],
    "L": [[(0.12, 0.95), (0.12, 0.05), (0.88, 0.05)]],
    "M": [[(0.08, 0.05), (0.08, 0.95), (0.50, 0.40), (0.92, 0.95), (0.92, 0.05)]],
    "N": [[(0.10, 0.05), (0.10, 0.95), (0.90, 0.05), (0.90, 0.95)]],
    "O": [[(0.24, 0.05), (0.76, 0.05), (0.92, 0.26), (0.92, 0.74), (0.76, 0.95), (0.24, 0.95), (0.08, 0.74), (0.08, 0.26), (0.24, 0.05)]],
    "P": [[(0.10, 0.05), (0.10, 0.95), (0.72, 0.95), (0.90, 0.80), (0.90, 0.60), (0.72, 0.48), (0.10, 0.48)]],
    "Q": [[(0.24, 0.05), (0.76, 0.05), (0.92, 0.26), (0.92, 0.74), (0.76, 0.95), (0.24, 0.95), (0.08, 0.74), (0.08, 0.26), (0.24, 0.05)], [(0.58, 0.28), (0.94, 0.02)]],
    "R": [[(0.10, 0.05), (0.10, 0.95), (0.72, 0.95), (0.90, 0.80), (0.90, 0.62), (0.72, 0.48), (0.10, 0.48)], [(0.54, 0.48), (0.92, 0.05)]],
    "S": [[(0.88, 0.82), (0.74, 0.95), (0.24, 0.95), (0.08, 0.80), (0.08, 0.64), (0.24, 0.54), (0.74, 0.46), (0.92, 0.34), (0.92, 0.18), (0.74, 0.05), (0.24, 0.05), (0.08, 0.18)]],
    "T": [[(0.06, 0.95), (0.94, 0.95)], [(0.50, 0.95), (0.50, 0.05)]],
    "U": [[(0.10, 0.95), (0.10, 0.24), (0.28, 0.05), (0.72, 0.05), (0.90, 0.24), (0.90, 0.95)]],
    "V": [[(0.08, 0.95), (0.50, 0.05), (0.92, 0.95)]],
    "W": [[(0.06, 0.95), (0.24, 0.05), (0.50, 0.58), (0.76, 0.05), (0.94, 0.95)]],
    "X": [[(0.10, 0.95), (0.90, 0.05)], [(0.90, 0.95), (0.10, 0.05)]],
    "Y": [[(0.08, 0.95), (0.50, 0.48), (0.92, 0.95)], [(0.50, 0.48), (0.50, 0.05)]],
    "Z": [[(0.08, 0.95), (0.92, 0.95), (0.08, 0.05), (0.92, 0.05)]],
    " ": [],
}


def make_status_display_material(name: str) -> bpy.types.Material:
    """Emissive status display UI rendered to a packed PNG (legible text)."""
    w, h = 1000, 500
    img = np.zeros((h, w, 4), dtype=np.float32)
    img[:, :, 0], img[:, :, 1], img[:, :, 2], img[:, :, 3] = 0.012, 0.020, 0.035, 1.0

    def fill_rect(x0, y0, x1, y1, col):
        img[max(0, y0):min(h, y1), max(0, x0):min(w, x1), :3] = col

    def draw_seg(x0, y0, x1, y1, radius, col):
        ix0 = max(0, int(math.floor(min(x0, x1) - radius - 1)))
        ix1 = min(w - 1, int(math.ceil(max(x0, x1) + radius + 1)))
        iy0 = max(0, int(math.floor(min(y0, y1) - radius - 1)))
        iy1 = min(h - 1, int(math.ceil(max(y0, y1) + radius + 1)))
        if ix1 < ix0 or iy1 < iy0:
            return
        xs = np.arange(ix0, ix1 + 1, dtype=np.float32)[None, :]
        ys = np.arange(iy0, iy1 + 1, dtype=np.float32)[:, None]
        dx, dy = x1 - x0, y1 - y0
        l2 = dx * dx + dy * dy
        if l2 < 1e-6:
            dist = np.sqrt((xs - x0) ** 2 + (ys - y0) ** 2)
        else:
            t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / l2, 0.0, 1.0)
            dist = np.sqrt((xs - (x0 + t * dx)) ** 2 + (ys - (y0 + t * dy)) ** 2)
        cov = np.clip((radius + 0.65 - dist) / 1.30, 0.0, 1.0)
        sub = img[iy0:iy1 + 1, ix0:ix1 + 1, :3]
        for c_i in range(3):
            sub[:, :, c_i] = sub[:, :, c_i] * (1.0 - cov) + col[c_i] * cov

    def draw_text(text, x_start, y_bot, ch_h, col, thickness=2.2, aspect=0.56, tracking=1.24):
        ch_w = ch_h * aspect
        cx = x_start
        for ch in text:
            if ch == " ":
                cx += ch_w * 0.6
                continue
            glyph = _STROKE_FONT.get(ch) or _STROKE_FONT.get(ch.upper())
            if glyph:
                for st in glyph:
                    for i in range(len(st) - 1):
                        draw_seg(cx + st[i][0] * ch_w, y_bot + st[i][1] * ch_h,
                                 cx + st[i + 1][0] * ch_w, y_bot + st[i + 1][1] * ch_h, thickness, col)
            cx += ch_w * (0.68 if ch in ".:" else tracking)

    # Header band (Agilent blue)
    fill_rect(8, 400, w - 8, 492, (0.00, 0.30, 0.62))
    draw_text("AGILENT 5900 ICP-OES", 26, 424, 46, (0.97, 0.98, 1.0), thickness=3.4)
    draw_text("SVDV", 840, 428, 38, (0.70, 0.90, 1.0), thickness=3.0)
    # Plasma state pill
    fill_rect(20, 300, 480, 385, (0.03, 0.28, 0.14))
    draw_text("PLASMA: OFF", 40, 322, 44, (0.30, 1.0, 0.58), thickness=3.4)
    fill_rect(500, 300, 980, 385, (0.05, 0.08, 0.14))
    draw_text("RF OFF", 520, 322, 42, (0.98, 0.84, 0.30), thickness=3.2)
    # Gas / pump telemetry
    draw_text("DEMO   STANDBY", 26, 222, 38, (0.78, 0.90, 1.0), thickness=2.8)
    draw_text("PUMP OFF   AVS OFF", 26, 152, 38, (0.78, 0.90, 1.0), thickness=2.8)
    # Status strip
    fill_rect(14, 22, w - 14, 118, (0.02, 0.05, 0.09))
    draw_text("IDLE", 32, 46, 50, (0.30, 1.0, 0.58), thickness=3.6)
    draw_text("SPS 4 RACK 1 POS 03", 300, 50, 40, (0.88, 0.94, 1.0), thickness=3.0)
    for (x0, x1) in ((8, 12), (w - 12, w - 8)):
        fill_rect(x0, 8, x1, h - 8, (0.10, 0.55, 0.95))

    tex_path = EVIDENCE_DIR / "_icp_oes_status_ui.png"
    _write_rgba_png(tex_path, img)
    mat = bpy.data.materials.new(name=name)
    mat.diffuse_color = (0.02, 0.05, 0.1, 1.0)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.10
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.8
    tex = nt.nodes.new("ShaderNodeTexImage")
    b_img = bpy.data.images.load(str(tex_path), check_existing=True)
    b_img.pack()
    try:
        tex_path.unlink(missing_ok=True)
    except OSError:
        pass
    tex.image = b_img
    tex.extension = "CLIP"
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 1.4
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    MAT_META[name] = {"rgba": [0.06, 0.22, 0.42, 1.0], "specular": 0.88, "shininess": 0.92}
    return mat


MAT_WHITE = make_material("agilent_pearl_white_cover", (0.905, 0.915, 0.925), metallic=0.0, roughness=0.36, coat=0.25, bump_strength=0.01, bump_scale=500.0)
MAT_WHITE2 = make_material("agilent_light_gray_trim", (0.80, 0.82, 0.845), metallic=0.0, roughness=0.40)
MAT_CHARCOAL = make_material("agilent_charcoal_fascia", (0.150, 0.160, 0.178), metallic=0.10, roughness=0.42, coat=0.2)
MAT_RECESS = make_material("charcoal_recess_black", (0.035, 0.038, 0.045), metallic=0.05, roughness=0.60)
MAT_BLUE = make_material("agilent_brand_blue", (0.000, 0.400, 0.760), metallic=0.10, roughness=0.30, coat=0.4)
MAT_LINER = make_material("torch_box_steel_liner", (0.235, 0.250, 0.270), metallic=0.75, roughness=0.42, bump_strength=0.02, bump_scale=420.0)
MAT_STEEL = make_material("brushed_stainless_304", (0.86, 0.88, 0.91), metallic=0.94, roughness=0.22, bump_strength=0.015, bump_scale=320.0, anisotropic_bump=True)
MAT_ALU = make_material("brushed_aluminium", (0.80, 0.83, 0.87), metallic=0.90, roughness=0.24, bump_strength=0.02, bump_scale=280.0, anisotropic_bump=True)
MAT_COPPER = make_material("ofhc_copper_rf_coil", (0.88, 0.50, 0.30), metallic=0.96, roughness=0.18)
MAT_NICKEL = make_material("nickel_cooled_cone", (0.74, 0.72, 0.68), metallic=0.95, roughness=0.20)
MAT_BRASS = make_material("brass_gas_fittings", (0.86, 0.68, 0.24), metallic=0.94, roughness=0.22)
MAT_LOADER = make_material("torch_loader_black_peek", (0.045, 0.048, 0.055), metallic=0.0, roughness=0.34, coat=0.3)
MAT_CERAMIC = make_material("torch_base_white_ceramic", (0.93, 0.92, 0.88), metallic=0.0, roughness=0.45)
MAT_RUBBER = make_material("epdm_feet_rubber", (0.04, 0.045, 0.05), metallic=0.0, roughness=0.80)
MAT_QUARTZ = make_glass("fused_quartz_torch", (0.93, 0.96, 1.00), alpha_meta=0.35, roughness=0.015, ior=1.46)
MAT_BORO = make_glass("borosilicate_spray_chamber", (0.90, 0.95, 0.98), alpha_meta=0.38, roughness=0.02, ior=1.47)
MAT_SMOKE = make_glass("smoked_uv_viewing_window", (0.30, 0.33, 0.38), alpha_meta=0.55, roughness=0.03, ior=1.58)
MAT_PP_TUBE = make_glass("polypropylene_sample_tube", (0.83, 0.90, 0.96), alpha_meta=0.55, roughness=0.27, ior=1.49, tint_strength=0.62)
MAT_LIQ_A = make_glass("sample_liquid_clear_hno3", (0.80, 0.92, 0.98), alpha_meta=0.6, roughness=0.02, ior=1.34)
MAT_LIQ_B = make_glass("sample_liquid_cu_blue", (0.30, 0.70, 0.90), alpha_meta=0.65, roughness=0.02, ior=1.34)
MAT_LIQ_C = make_glass("sample_liquid_fe_amber", (0.96, 0.74, 0.30), alpha_meta=0.65, roughness=0.02, ior=1.34)
MAT_TYGON = make_material("pvc_pump_tubing_clear", (0.86, 0.90, 0.92), metallic=0.0, roughness=0.25)
MAT_PTFE_BLUE = make_material("ptfe_argon_line_blue", (0.10, 0.45, 0.85), metallic=0.0, roughness=0.32)
MAT_TAB_ORG = make_material("pump_tube_bridge_orange", (0.95, 0.50, 0.08), metallic=0.0, roughness=0.35)
MAT_TAB_WHT = make_material("pump_tube_bridge_white", (0.96, 0.96, 0.94), metallic=0.0, roughness=0.35)
MAT_RACK = make_material("sps4_rack_polypropylene_white", (0.93, 0.93, 0.91), metallic=0.0, roughness=0.42)
MAT_DECK = make_material("sps4_spill_tray_gray", (0.42, 0.45, 0.49), metallic=0.05, roughness=0.48)
MAT_HOLE = make_material("rack_hole_shadow", (0.05, 0.055, 0.06), metallic=0.0, roughness=0.7)
MAT_SILK_DARK = make_material("panel_silkscreen_dark", (0.10, 0.12, 0.15), metallic=0.0, roughness=0.34)
MAT_SILK_WHITE = make_material("panel_silkscreen_white", (0.96, 0.97, 0.99), metallic=0.0, roughness=0.28)
MAT_YELLOW = make_material("hot_surface_warning_yellow", (0.97, 0.78, 0.06), metallic=0.0, roughness=0.3)
MAT_RED_CAP = make_material("water_return_red", (0.82, 0.12, 0.12), metallic=0.0, roughness=0.3)
MAT_BTN_PLASMA = make_material("button_plasma_blue", (0.05, 0.42, 0.86), metallic=0.05, roughness=0.24, coat=0.55)
MAT_BTN_CAL = make_material("button_cal_amber", (0.90, 0.56, 0.06), metallic=0.05, roughness=0.24, coat=0.55)
MAT_BTN_RUN = make_material("button_run_green", (0.06, 0.64, 0.32), metallic=0.05, roughness=0.24, coat=0.55)
MAT_BTN_STOP = make_material("button_stop_red", (0.86, 0.10, 0.12), metallic=0.05, roughness=0.24, coat=0.55)
MAT_LED_BLUE = make_material("led_status_blue", (0.15, 0.60, 1.0), roughness=0.15, emission_srgb=(0.15, 0.62, 1.0), emission_strength=5.0)
MAT_LED_GREEN = make_material("led_status_green", (0.10, 0.96, 0.45), roughness=0.15, emission_srgb=(0.10, 0.96, 0.45), emission_strength=4.5)
MAT_DISPLAY = make_status_display_material("status_display_screen")
MAT_BEZEL = make_material("display_obsidian_bezel", (0.02, 0.024, 0.03), metallic=0.1, roughness=0.10, coat=0.9)

# ===========================================================================
# 3. SCENE GRAPH & BMESH HELPERS
# ===========================================================================
ROOT_OBJ = bpy.data.objects.new("AGILENT_5900_ICPOES_SPS4", None)
scene.collection.objects.link(ROOT_OBJ)
STATIC_ROOT = bpy.data.objects.new("STATIC_SPECTROMETER_AND_SPS4", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ
DOOR_PIVOT = bpy.data.objects.new("TORCH_COMPARTMENT_DOOR_HINGE_PIVOT", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN_1TO1.copy()

STATIC_PARTS: list = []
DOOR_PARTS: list = []


def _to_group_loc(pos, group):
    v = Vector(pos)
    return (v - HINGE_ORIGIN_1TO1) if group == "door" else v


def _finish(bm, name, pos, rot, mat, group, role, smooth):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    obj.data.materials.append(mat)
    if smooth:
        for p in obj.data.polygons:
            p.use_smooth = True
    obj["sciencegym_role"] = role
    if group == "door":
        obj.parent = DOOR_PIVOT
        DOOR_PARTS.append(obj)
    else:
        obj.parent = STATIC_ROOT
        STATIC_PARTS.append(obj)
    return obj


def box(name, x0, x1, y0, y1, z0, z1, mat, bevel=0.0, segments=2, group="static", role="chassis"):
    """Axis-aligned box from absolute 1:1 extents."""
    size = (abs(x1 - x0), abs(y1 - y0), abs(z1 - z0))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel > 0.0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=min(bevel, 0.42 * min(size)), offset_type="OFFSET",
                        segments=segments, profile=0.5, affect="EDGES", clamp_overlap=True)
    pos = (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1))
    return _finish(bm, name, pos, (0.0, 0.0, 0.0), mat, group, role, bevel > 0.0 and segments >= 2)


def box_c(name, size, pos, mat, rot=(0.0, 0.0, 0.0), bevel=0.0, segments=1, group="static", role="detail"):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel > 0.0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=min(bevel, 0.42 * min(size)), offset_type="OFFSET",
                        segments=segments, profile=0.5, affect="EDGES", clamp_overlap=True)
    return _finish(bm, name, pos, rot, mat, group, role, bevel > 0.0 and segments >= 2)


AX_ROT = {"z": (0.0, 0.0, 0.0), "y": (math.pi * 0.5, 0.0, 0.0), "x": (0.0, math.pi * 0.5, 0.0)}


def cyl(name, radius, height, pos, mat, axis="z", verts=32, radius2=None, bevel=0.0, group="static", role="detail"):
    r2 = radius if radius2 is None else radius2
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=verts, radius1=radius, radius2=r2, depth=height)
    if bevel > 0.0:
        cap_edges = [e for e in bm.edges if len(e.link_faces) == 2 and abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-7]
        if cap_edges:
            bmesh.ops.bevel(bm, geom=cap_edges, offset=min(bevel, 0.3 * height, 0.3 * max(radius, r2)),
                            offset_type="OFFSET", segments=2, profile=0.5, affect="EDGES", clamp_overlap=True)
    return _finish(bm, name, pos, AX_ROT[axis], mat, group, role, True)


def cyl_span(name, radius, axis, a0, a1, c1, c2, mat, verts=32, bevel=0.0, group="static", role="detail"):
    """Cylinder spanning [a0,a1] along `axis`; (c1,c2) are the other two coords in xyz order."""
    mid = 0.5 * (a0 + a1)
    if axis == "x":
        pos = (mid, c1, c2)
    elif axis == "y":
        pos = (c1, mid, c2)
    else:
        pos = (c1, c2, mid)
    return cyl(name, radius, abs(a1 - a0), pos, mat, axis=axis, verts=verts, bevel=bevel, group=group, role=role)


def ring(name, r_in, r_out, height, pos, mat, axis="z", verts=48, group="static", role="detail"):
    bm = bmesh.new()
    hz = height * 0.5
    ti, to, bi, bo = [], [], [], []
    for i in range(verts):
        a = 2.0 * math.pi * i / verts
        ca, sa = math.cos(a), math.sin(a)
        ti.append(bm.verts.new((r_in * ca, r_in * sa, hz)))
        to.append(bm.verts.new((r_out * ca, r_out * sa, hz)))
        bi.append(bm.verts.new((r_in * ca, r_in * sa, -hz)))
        bo.append(bm.verts.new((r_out * ca, r_out * sa, -hz)))
    for i in range(verts):
        j = (i + 1) % verts
        bm.faces.new((ti[i], to[i], to[j], ti[j]))
        bm.faces.new((bo[i], bi[i], bi[j], bo[j]))
        bm.faces.new((to[i], bo[i], bo[j], to[j]))
        bm.faces.new((bi[i], ti[i], ti[j], bi[j]))
    return _finish(bm, name, pos, AX_ROT[axis], mat, group, role, True)


def multi_cyl(name, centers, radius, z0, z1, mat, verts=16, open_top=False, r_inner=None, group="static", role="detail"):
    """Merge many vertical cylinders (or open tubes when r_inner is given) into one mesh object."""
    bm = bmesh.new()
    cx = sum(c[0] for c in centers) / len(centers)
    cy = sum(c[1] for c in centers) / len(centers)
    for (px, py) in centers:
        ox, oy = px - cx, py - cy
        if r_inner is None:
            vb = [bm.verts.new((ox + radius * math.cos(2 * math.pi * i / verts), oy + radius * math.sin(2 * math.pi * i / verts), z0)) for i in range(verts)]
            vt = [bm.verts.new((ox + radius * math.cos(2 * math.pi * i / verts), oy + radius * math.sin(2 * math.pi * i / verts), z1)) for i in range(verts)]
            bm.faces.new(list(reversed(vb)))
            bm.faces.new(vt)
            for i in range(verts):
                j = (i + 1) % verts
                bm.faces.new((vb[i], vb[j], vt[j], vt[i]))
        else:
            ob = [bm.verts.new((ox + radius * math.cos(2 * math.pi * i / verts), oy + radius * math.sin(2 * math.pi * i / verts), z0)) for i in range(verts)]
            ot = [bm.verts.new((ox + radius * math.cos(2 * math.pi * i / verts), oy + radius * math.sin(2 * math.pi * i / verts), z1)) for i in range(verts)]
            it = [bm.verts.new((ox + r_inner * math.cos(2 * math.pi * i / verts), oy + r_inner * math.sin(2 * math.pi * i / verts), z1)) for i in range(verts)]
            ib = [bm.verts.new((ox + r_inner * math.cos(2 * math.pi * i / verts), oy + r_inner * math.sin(2 * math.pi * i / verts), z0 + 0.0012)) for i in range(verts)]
            bm.faces.new(list(reversed(ob)))
            bm.faces.new(ib)
            for i in range(verts):
                j = (i + 1) % verts
                bm.faces.new((ob[i], ob[j], ot[j], ot[i]))
                bm.faces.new((ot[i], ot[j], it[j], it[i]))
                bm.faces.new((it[i], it[j], ib[j], ib[i]))
    return _finish(bm, name, (cx, cy, 0.0), (0.0, 0.0, 0.0), mat, group, role, True)


def tube_path(name, pts, radius, mat, segs=12, group="static", role="tubing"):
    bm = bmesh.new()
    vecs = [Vector(p) for p in pts]
    center = sum(vecs, Vector((0.0, 0.0, 0.0))) / len(vecs)
    lv = [v - center for v in vecs]
    rings = []
    for idx, p in enumerate(lv):
        if idx == 0:
            tang = (lv[1] - lv[0]).normalized()
        elif idx == len(lv) - 1:
            tang = (lv[-1] - lv[-2]).normalized()
        else:
            tang = ((lv[idx + 1] - lv[idx]).normalized() + (lv[idx] - lv[idx - 1]).normalized()).normalized()
        ref = Vector((0.0, 0.0, 1.0)) if abs(tang.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        u = tang.cross(ref).normalized()
        v = tang.cross(u).normalized()
        rings.append([bm.verts.new(p + radius * (math.cos(2 * math.pi * s / segs) * u + math.sin(2 * math.pi * s / segs) * v)) for s in range(segs)])
    for i in range(len(rings) - 1):
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new((rings[i][s], rings[i][sn], rings[i + 1][sn], rings[i + 1][s]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    return _finish(bm, name, center, (0.0, 0.0, 0.0), mat, group, role, True)


def smooth_path(ctrl, n_per=6):
    """Catmull-Rom densification of a control polyline."""
    pts = [Vector(c) for c in ctrl]
    out = []
    for i in range(len(pts) - 1):
        p0 = pts[i - 1] if i > 0 else pts[i]
        p1, p2 = pts[i], pts[i + 1]
        p3 = pts[i + 2] if i + 2 < len(pts) else pts[i + 1]
        for k in range(n_per):
            t = k / n_per
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(pts[-1])
    return [tuple(p) for p in out]


def text_mesh(name, text, pos, char_h, mat, facing="-Y", depth=0.0004, stroke_ratio=0.15, aspect=0.58, tracking=1.22,
              group="static", role="silkscreen"):
    char_w = char_h * aspect
    sw = max(0.00025, char_h * stroke_ratio)
    advances = []
    for ch in text:
        advances.append(char_w * (0.56 if ch == " " else (0.68 if ch in ".:" else tracking)))
    total_w = sum(advances) - (advances[-1] - char_w if advances else 0.0)
    bm = bmesh.new()
    cur_u = -0.5 * total_w
    for ch, adv in zip(text, advances):
        glyph = _STROKE_FONT.get(ch) or _STROKE_FONT.get(ch.upper())
        if glyph:
            for stroke in glyph:
                for i in range(len(stroke) - 1):
                    u0, v0 = cur_u + stroke[i][0] * char_w, (stroke[i][1] - 0.5) * char_h
                    u1, v1 = cur_u + stroke[i + 1][0] * char_w, (stroke[i + 1][1] - 0.5) * char_h
                    du, dv = u1 - u0, v1 - v0
                    sl = math.hypot(du, dv)
                    if sl < 1e-7:
                        continue
                    nu, nv = -dv / sl * sw * 0.5, du / sl * sw * 0.5
                    eu, ev = du / sl * sw * 0.35, dv / sl * sw * 0.35
                    p2 = [(u0 - eu + nu, v0 - ev + nv), (u0 - eu - nu, v0 - ev - nv), (u1 + eu - nu, v1 + ev - nv), (u1 + eu + nu, v1 + ev + nv)]
                    vb = [bm.verts.new((a, b, 0.0)) for a, b in p2]
                    vt = [bm.verts.new((a, b, depth)) for a, b in p2]
                    bm.faces.new(list(reversed(vb)))
                    bm.faces.new(vt)
                    for k in range(4):
                        kn = (k + 1) % 4
                        bm.faces.new((vb[k], vb[kn], vt[kn], vt[k]))
        cur_u += adv
    rot = {"-Y": (math.pi * 0.5, 0.0, 0.0), "+Y": (math.pi * 0.5, 0.0, math.pi), "+Z": (0.0, 0.0, 0.0),
           "-X": (math.pi * 0.5, 0.0, -math.pi * 0.5), "+X": (math.pi * 0.5, 0.0, math.pi * 0.5)}[facing]
    return _finish(bm, name, pos, rot, mat, group, role, False)


def quad_xz(name, x0, x1, z0, z1, y, mat, group="static", role="display"):
    """UV-mapped quad facing -Y at plane y."""
    bm = bmesh.new()
    hx, hz = 0.5 * (x1 - x0), 0.5 * (z1 - z0)
    v = [bm.verts.new((-hx, 0.0, -hz)), bm.verts.new((hx, 0.0, -hz)), bm.verts.new((hx, 0.0, hz)), bm.verts.new((-hx, 0.0, hz))]
    f = bm.faces.new(v)
    uv = bm.loops.layers.uv.new("UVMap")
    for loop, c in zip(f.loops, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop[uv].uv = c
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc((0.5 * (x0 + x1), y, 0.5 * (z0 + z1)), group)
    obj.data.materials.append(mat)
    obj["sciencegym_role"] = role
    obj.parent = STATIC_ROOT if group != "door" else DOOR_PIVOT
    (STATIC_PARTS if group != "door" else DOOR_PARTS).append(obj)
    # ensure normal faces -Y
    if obj.data.polygons[0].normal.y > 0:
        obj.data.flip_normals() if hasattr(obj.data, "flip_normals") else None
    return obj


# ===========================================================================
# 4. STATIC SPECTROMETER (Agilent 5900)
# ===========================================================================
# 4A. Feet + plinth
for fx in (0.045, 0.580):
    for fy in (-0.310, 0.320):
        cyl_span(f"icp_foot_{fx:.3f}_{fy:.3f}", 0.020, "z", Z(0.0), Z(H_PLINTH0), fx, fy, MAT_RUBBER, verts=24, role="foot")
box("icp_plinth", 0.008, 0.617, -0.344, 0.354, Z(H_PLINTH0), Z(H_PLINTH1), MAT_CHARCOAL, bevel=0.004)

# 4B. Lower body (houses RF generator / gas box) + charcoal fascia
box("icp_lower_body", XI0, XI_CORE, Y_FASCIA_BACK, Y_REAR, Z(H_PLINTH1), Z(H_LOWER_TOP), MAT_WHITE, bevel=0.003)
box("icp_lower_fascia", XI0 + 0.002, XI_CORE - 0.002, Y_FRONT, Y_FASCIA_BACK, Z(H_PLINTH1 + 0.004), Z(H_LOWER_TOP - 0.004), MAT_CHARCOAL, bevel=0.0015)
box("icp_sill_strip", XI0, X_OPEN1, Y_FRONT, Y_REAR, Z(H_LOWER_TOP), Z(H_OPEN0), MAT_WHITE, bevel=0.002)

# 4C. Torch compartment surround (separate blocks -> true hollow cavity)
box("icp_left_jamb", XI0, X_OPEN0, Y_FRONT, Y_CAVITY_BACK, Z(H_OPEN0), Z(H_OPEN1), MAT_WHITE, bevel=0.002)
box("icp_cavity_rear_block", XI0, X_OPEN1, Y_CAVITY_BACK, Y_REAR, Z(H_OPEN0), Z(H_OPEN1), MAT_WHITE, bevel=0.002)
box("icp_header", XI0, X_OPEN1, Y_FRONT, Y_REAR, Z(H_OPEN1), Z(H_BODY_TOP), MAT_WHITE, bevel=0.003)
box("icp_right_body", X_OPEN1, XI_CORE, Y_FRONT, Y_REAR, Z(H_LOWER_TOP), Z(H_BODY_TOP), MAT_WHITE, bevel=0.003)
box("icp_top_cover", XI0, XI1, Y_FRONT, Y_REAR, Z(H_BODY_TOP), Z(H_COVER_TOP), MAT_WHITE, bevel=0.006, segments=3)

# Right-side cladding with louvred vent (x 0.621 .. 0.625 = X_MAX)
box("icp_side_clad_front", XI_CORE, XI1, Y_FRONT, 0.000, Z(H_PLINTH1), Z(H_BODY_TOP), MAT_WHITE2, bevel=0.0012)
box("icp_side_clad_rear", XI_CORE, XI1, 0.200, Y_REAR, Z(H_PLINTH1), Z(H_BODY_TOP), MAT_WHITE2, bevel=0.0012)
box("icp_side_clad_low", XI_CORE, XI1, 0.000, 0.200, Z(H_PLINTH1), Z(0.300), MAT_WHITE2, bevel=0.0012)
box("icp_side_clad_high", XI_CORE, XI1, 0.000, 0.200, Z(0.700), Z(H_BODY_TOP), MAT_WHITE2, bevel=0.0012)
box("icp_side_vent_back", XI_CORE - 0.001, XI_CORE + 0.0005, 0.000, 0.200, Z(0.300), Z(0.700), MAT_RECESS)
for i in range(20):
    hz = 0.310 + i * 0.0195
    box(f"icp_side_louvre_{i:02d}", XI_CORE, XI1 - 0.0005, 0.004, 0.196, Z(hz), Z(hz + 0.007), MAT_WHITE2, bevel=0.0008, segments=1)

# 4D. Torch compartment liner (dark steel) and internals
box("cavity_liner_back", X_OPEN0, X_OPEN1, Y_CAVITY_BACK - 0.0015, Y_CAVITY_BACK, Z(H_OPEN0), Z(H_OPEN1), MAT_LINER)
box("cavity_liner_floor", X_OPEN0, X_OPEN1, Y_FRONT + 0.004, Y_CAVITY_BACK - 0.0015, Z(H_OPEN0), Z(H_OPEN0 + 0.002), MAT_LINER)
box("cavity_liner_ceiling", X_OPEN0, X_OPEN1, Y_FRONT + 0.004, Y_CAVITY_BACK - 0.0015, Z(H_OPEN1 - 0.002), Z(H_OPEN1), MAT_LINER)
box("cavity_liner_left", X_OPEN0, X_OPEN0 + 0.0015, Y_FRONT + 0.004, Y_CAVITY_BACK - 0.0015, Z(H_OPEN0 + 0.002), Z(H_OPEN1 - 0.002), MAT_LINER)
box("cavity_liner_right", X_OPEN1 - 0.0015, X_OPEN1, Y_FRONT + 0.004, Y_CAVITY_BACK - 0.0015, Z(H_OPEN0 + 0.002), Z(H_OPEN1 - 0.002), MAT_LINER)
# Door seal frame (black EPDM gasket around opening on the front face)
for nm, (x0, x1, z0, z1) in {
    "bot": (X_OPEN0, X_OPEN1, H_OPEN0 - 0.004, H_OPEN0),
    "top": (X_OPEN0, X_OPEN1, H_OPEN1, H_OPEN1 + 0.004),
    "rgt": (X_OPEN1, X_OPEN1 + 0.004, H_OPEN0 - 0.004, H_OPEN1 + 0.004),
}.items():
    box(f"door_seal_{nm}", x0, x1, Y_FRONT - 0.0008, Y_FRONT + 0.001, Z(z0), Z(z1), MAT_RUBBER)

# Plug-and-play torch loader (black) on rear wall
box("torch_loader_backplate", 0.096, 0.216, Y_CAVITY_BACK - 0.030, Y_CAVITY_BACK - 0.0015, Z(0.392), Z(0.462), MAT_LOADER, bevel=0.003)
box("torch_loader_arm", 0.138, 0.174, -0.168, Y_CAVITY_BACK - 0.030, Z(0.414), Z(0.444), MAT_LOADER, bevel=0.003)
box("torch_loader_clamp", 0.124, 0.188, -0.234, -0.166, Z(0.410), Z(0.448), MAT_LOADER, bevel=0.004)
box("torch_loader_lever", 0.188, 0.246, -0.214, -0.198, Z(0.422), Z(0.436), MAT_ALU, bevel=0.002)
cyl_span("torch_loader_lever_knob", 0.009, "x", 0.246, 0.266, -0.206, Z(0.429), MAT_BLUE, verts=24, bevel=0.002)
text_mesh("torch_loader_label", "TORCH LOADER", (0.156, -0.2343, Z(0.4535)), 0.0042, MAT_SILK_WHITE, facing="-Y", depth=0.0003)
for gi, gx in enumerate((0.110, 0.122, 0.202)):
    tube_path(f"torch_gas_line_{gi}", smooth_path([(gx, Y_CAVITY_BACK - 0.002, Z(0.470 + gi * 0.012)), (gx, -0.120, Z(0.468 + gi * 0.010)), (0.150 + gi * 0.006, -0.150, Z(0.446))], 4), 0.0022, MAT_PTFE_BLUE, segs=10)

# Vertical quartz torch (outer / intermediate / injector) + ceramic base
cyl_span("torch_ceramic_base", 0.0125, "z", Z(0.448), Z(0.462), TORCH_X, TORCH_Y, MAT_CERAMIC, verts=32, bevel=0.0015)
ring("torch_outer_tube", 0.0088, 0.0100, 0.105, (TORCH_X, TORCH_Y, Z(0.5145)), MAT_QUARTZ, verts=40)
ring("torch_intermediate_tube", 0.0064, 0.0074, 0.088, (TORCH_X, TORCH_Y, Z(0.506)), MAT_QUARTZ, verts=32)
cyl_span("torch_injector", 0.0022, "z", Z(0.455), Z(0.548), TORCH_X, TORCH_Y, MAT_QUARTZ, verts=16)
cyl_span("torch_aux_gas_arm", 0.0028, "y", TORCH_Y - 0.026, TORCH_Y - 0.009, TORCH_X, Z(0.472), MAT_QUARTZ, verts=16)

# Copper RF load coil (3 turns) with leads to the RF feedthrough block
coil_pts = []
for i in range(3 * 24 + 1):
    a = 2.0 * math.pi * i / 24.0 + math.pi * 0.5
    coil_pts.append((TORCH_X + 0.0165 * math.cos(a), TORCH_Y + 0.0165 * math.sin(a), Z(0.532 + 0.026 * i / 72.0)))
tube_path("rf_load_coil", coil_pts, 0.0024, MAT_COPPER, segs=12)
box("rf_feedthrough_block", 0.126, 0.186, Y_CAVITY_BACK - 0.022, Y_CAVITY_BACK - 0.0015, Z(0.516), Z(0.580), MAT_COPPER, bevel=0.003)
box("rf_feedthrough_insulator", 0.132, 0.180, Y_CAVITY_BACK - 0.030, Y_CAVITY_BACK - 0.022, Z(0.524), Z(0.572), MAT_CERAMIC, bevel=0.002)
tube_path("rf_coil_lead_a", [(TORCH_X, TORCH_Y + 0.0165, Z(0.532)), (TORCH_X - 0.004, -0.150, Z(0.532)), (TORCH_X - 0.010, Y_CAVITY_BACK - 0.031, Z(0.534))], 0.0024, MAT_COPPER)
tube_path("rf_coil_lead_b", [(TORCH_X, TORCH_Y + 0.0165, Z(0.558)), (TORCH_X + 0.004, -0.150, Z(0.560)), (TORCH_X + 0.010, Y_CAVITY_BACK - 0.031, Z(0.562))], 0.0024, MAT_COPPER)

# Cooled-cone interface (CCI) above plasma + water-cooled block + snout to rear optics
cyl("cooled_cone", 0.022, 0.026, (TORCH_X, TORCH_Y, Z(0.603)), MAT_NICKEL, verts=40, radius2=0.010)
box("cci_cooling_block", TORCH_X - 0.034, TORCH_X + 0.034, TORCH_Y - 0.030, TORCH_Y + 0.030, Z(0.616), Z(0.642), MAT_COPPER, bevel=0.003)
box("cci_snout_to_optics", TORCH_X - 0.022, TORCH_X + 0.022, TORCH_Y + 0.030, Y_CAVITY_BACK - 0.0015, Z(0.618), Z(0.640), MAT_LINER, bevel=0.003)
for wi, wx in enumerate((TORCH_X - 0.020, TORCH_X + 0.020)):
    tube_path(f"cci_water_line_{wi}", smooth_path([(wx, TORCH_Y, Z(0.642)), (wx, TORCH_Y + 0.02, Z(0.668)), (wx, Y_CAVITY_BACK - 0.002, Z(0.676))], 4), 0.0030, MAT_RED_CAP if wi else MAT_PTFE_BLUE, segs=10)
# Radial-view pre-optics port on right wall
cyl_span("radial_view_port", 0.013, "x", TORCH_X + 0.050, X_OPEN1 - 0.0015, TORCH_Y, Z(0.578), MAT_LINER, verts=28, bevel=0.002)
cyl_span("radial_view_window", 0.0095, "x", TORCH_X + 0.0485, TORCH_X + 0.0500, TORCH_Y, Z(0.578), MAT_SMOKE, verts=24)

# Cyclonic spray chamber + concentric nebulizer + drain
cyl_span("spray_chamber_body", 0.024, "z", Z(0.335), Z(0.395), TORCH_X, TORCH_Y, MAT_BORO, verts=40, bevel=0.006)
cyl("spray_chamber_neck", 0.006, 0.055, (TORCH_X, TORCH_Y, Z(0.4215)), MAT_BORO, verts=20, radius2=0.0045)
cyl_span("spray_chamber_drain", 0.0035, "z", Z(H_OPEN0 + 0.002), Z(0.336), TORCH_X, TORCH_Y, MAT_BORO, verts=16)
cyl_span("nebulizer_body", 0.0042, "x", TORCH_X + 0.020, TORCH_X + 0.085, TORCH_Y - 0.018, Z(0.378), MAT_BORO, verts=20)
cyl_span("nebulizer_gas_arm", 0.0022, "y", TORCH_Y - 0.040, TORCH_Y - 0.018, TORCH_X + 0.072, Z(0.378), MAT_BORO, verts=12)
box("spray_chamber_clamp", TORCH_X - 0.010, TORCH_X + 0.010, TORCH_Y + 0.020, Y_CAVITY_BACK - 0.0015, Z(0.352), Z(0.372), MAT_LOADER, bevel=0.002)
tube_path("nebulizer_sample_line", smooth_path([(TORCH_X + 0.085, TORCH_Y - 0.018, Z(0.378)), (0.262, -0.230, Z(0.360)), (0.272, -0.300, Z(0.320)), (0.272, -0.320, Z(H_OPEN0 + 0.002))], 5), 0.0016, MAT_TYGON, segs=10)
tube_path("nebulizer_ar_line", smooth_path([(TORCH_X + 0.072, TORCH_Y - 0.040, Z(0.378)), (0.240, -0.250, Z(0.400)), (0.282, -0.150, Z(0.380)), (0.290, Y_CAVITY_BACK - 0.002, Z(0.360))], 5), 0.0018, MAT_PTFE_BLUE, segs=10)

# 4E. Front-left peristaltic pump (below door, proud of fascia, >= -0.370)
box("pump_housing", 0.030, 0.240, -0.364, Y_FRONT, Z(0.150), Z(0.270), MAT_CHARCOAL, bevel=0.004)
cyl_span("pump_roller_drum", 0.031, "y", -0.3675, -0.364, 0.105, Z(0.210), MAT_ALU, verts=40, bevel=0.0015)
for ri in range(8):
    a = 2.0 * math.pi * ri / 8.0
    cyl_span(f"pump_roller_{ri}", 0.0045, "y", -0.3685, -0.3675, 0.105 + 0.024 * math.cos(a), Z(0.210) + 0.024 * math.sin(a), MAT_STEEL, verts=14)
for ti, th in enumerate((0.192, 0.210, 0.228)):
    tube_path(f"pump_tube_{ti}", [(0.050, -0.3666, Z(th)), (0.105, -0.3696 + 0.0, Z(th)) if False else (0.105, -0.3668, Z(th)), (0.200, -0.3666, Z(th))], 0.0016, MAT_TYGON, segs=10)
    box(f"pump_bridge_l_{ti}", 0.046, 0.054, -0.3690, -0.3644, Z(th - 0.004), Z(th + 0.004), MAT_TAB_ORG if ti != 1 else MAT_TAB_WHT, bevel=0.0008, segments=1)
    box(f"pump_bridge_r_{ti}", 0.196, 0.204, -0.3690, -0.3644, Z(th - 0.004), Z(th + 0.004), MAT_TAB_ORG if ti != 1 else MAT_TAB_WHT, bevel=0.0008, segments=1)
    box(f"pump_clamp_{ti}", 0.140, 0.188, -0.3698, -0.3684, Z(th - 0.0065), Z(th + 0.0065), MAT_LIQ_A if False else MAT_WHITE2, bevel=0.001, segments=1)
    box(f"pump_clamp_lever_{ti}", 0.188, 0.194, -0.3696, -0.3640, Z(th - 0.003), Z(th + 0.003), MAT_BLUE, bevel=0.0008, segments=1)
text_mesh("pump_label", "PERISTALTIC PUMP", (0.135, -0.3641, Z(0.258)), 0.0060, MAT_SILK_WHITE, facing="-Y", depth=0.0003)
cyl_span("pump_grommet", 0.007, "y", -0.354, Y_FRONT, 0.226, Z(0.282), MAT_RUBBER, verts=20)
tube_path("pump_to_compartment_tube", smooth_path([(0.200, -0.3666, Z(0.210)), (0.222, -0.362, Z(0.235)), (0.226, -0.356, Z(0.270)), (0.226, -0.352, Z(0.282))], 5), 0.0016, MAT_TYGON, segs=10)

# 4F. Front right panel: branding, status LED bar, status display, proxy console
text_mesh("brand_agilent", "AGILENT", (0.470, Y_FRONT - 0.0001, Z(0.805)), 0.026, MAT_BLUE, facing="-Y", depth=0.0006, stroke_ratio=0.17)
for k in range(12):
    a = 2 * math.pi * k / 12
    box_c(f"agilent_spark_ray_{k}", (0.0018, 0.0006, 0.0115), (0.370 + 0.010 * math.sin(a), Y_FRONT - 0.0003, Z(0.805) + 0.010 * math.cos(a)), MAT_BLUE, rot=(0.0, a, 0.0))
text_mesh("model_5900", "5900 ICP-OES", (0.470, Y_FRONT - 0.0001, Z(0.765)), 0.017, MAT_SILK_DARK, facing="-Y", depth=0.0005, stroke_ratio=0.16)
text_mesh("model_svdv", "SYNCHRONOUS VERTICAL DUAL VIEW", (0.470, Y_FRONT - 0.0001, Z(0.738)), 0.0072, MAT_SILK_DARK, facing="-Y", depth=0.0004)
box("status_led_bar_bezel", 0.322, 0.338, Y_FRONT - 0.0025, Y_FRONT, Z(0.395), Z(0.725), MAT_BEZEL, bevel=0.001, segments=1)
box("status_led_bar", 0.325, 0.335, Y_FRONT - 0.0032, Y_FRONT - 0.0024, Z(0.400), Z(0.720), MAT_LED_BLUE)
box("display_bezel", 0.385, 0.595, -0.358, Y_FRONT, Z(0.585), Z(0.695), MAT_BEZEL, bevel=0.003)
quad_xz("status_display", 0.391, 0.589, Z(0.591), Z(0.689), -0.3582, MAT_DISPLAY)
text_mesh("display_caption", "INSTRUMENT STATUS", (0.490, Y_FRONT - 0.0001, Z(0.572)), 0.0068, MAT_SILK_DARK, facing="-Y", depth=0.0004)
# Proxy console strip (PLASMA / CAL / RUN / STOP)
box("console_strip", 0.380, 0.600, -0.362, Y_FRONT, Z(0.126), Z(0.200), MAT_BEZEL, bevel=0.003)
_btn_mats = {"PLASMA": MAT_BTN_PLASMA, "CAL": MAT_BTN_CAL, "RUN": MAT_BTN_RUN, "STOP": MAT_BTN_STOP}
for bname, bpos in BUTTONS_1TO1.items():
    ring(f"button_bezel_{bname}", 0.0112, 0.0138, 0.002, (bpos.x, -0.363, bpos.z), MAT_ALU, axis="y", verts=36)
    cyl_span(f"button_{bname}", 0.0110, "y", Y_MIN, -0.362, bpos.x, bpos.z, _btn_mats[bname], verts=36, bevel=0.0015, role="console_button")
    text_mesh(f"button_label_{bname}", bname, (bpos.x, -0.3621, Z(0.186)), 0.0064, MAT_SILK_WHITE, facing="-Y", depth=0.0003)
cyl_span("console_ready_led", 0.0030, "y", -0.3645, -0.362, 0.392, Z(0.186), MAT_LED_GREEN, verts=16)
text_mesh("fascia_label", "ICP EXPERT CONSOLE", (0.490, Y_FRONT - 0.0001, Z(0.110)), 0.0060, MAT_SILK_WHITE, facing="-Y", depth=0.0003)

# Static hinge knuckles + leaves (interleaved with door knuckles)
for hi, hh in enumerate(HINGE_CENTERS_H):
    cyl_span(f"hinge_static_knuckle_{hi}", KNUCKLE_R, "z", Z(hh - 0.010), Z(hh + 0.010), HINGE_ORIGIN_1TO1.x, HINGE_ORIGIN_1TO1.y, MAT_STEEL, verts=20, role="hinge_static_knuckle")
    box(f"hinge_static_leaf_{hi}", 0.0000, 0.0030, -0.3580, Y_FRONT, Z(hh - 0.010), Z(hh + 0.010), MAT_STEEL, role="hinge_static_leaf")

# Left-side mains power switch (site prep: power switch on LEFT side)
box("power_switch_bezel", -0.004, XI0, 0.270, 0.310, Z(0.120), Z(0.160), MAT_BEZEL, bevel=0.001, segments=1)
box("power_switch_rocker", -0.007, -0.004, 0.276, 0.304, Z(0.126), Z(0.154), MAT_BTN_STOP, bevel=0.001, segments=1)

# 4G. Top: exhaust chimney collar (top of envelope = 887 mm) + top vents
ring("exhaust_chimney_collar", 0.058, 0.068, H_CHIMNEY_TOP - H_COVER_TOP, (TORCH_X, -0.150, Z(0.5 * (H_COVER_TOP + H_CHIMNEY_TOP))), MAT_ALU, verts=56)
cyl_span("exhaust_chimney_throat", 0.058, "z", Z(H_COVER_TOP), Z(H_CHIMNEY_TOP - 0.004), TORCH_X, -0.150, MAT_RECESS, verts=48)
for i in range(9):
    yv = 0.060 + i * 0.026
    box(f"top_vent_slot_{i}", 0.360, 0.580, yv, yv + 0.012, Z(H_COVER_TOP), Z(H_COVER_TOP + 0.0008), MAT_RECESS)

# 4H. Rear I/O
box("rear_io_plate", 0.040, 0.585, Y_REAR, Y_REAR + 0.002, Z(0.080), Z(0.520), MAT_CHARCOAL, bevel=0.001, segments=1)
for gi, (gx, lbl) in enumerate(((0.090, "AR IN"), (0.140, "PURGE"))):
    cyl_span(f"rear_gas_inlet_{gi}", 0.0065, "y", Y_REAR + 0.002, Y_MAX, gx, Z(0.460), MAT_BRASS, verts=6)
    text_mesh(f"rear_gas_label_{gi}", lbl, (gx, Y_REAR + 0.0021, Z(0.440)), 0.0065, MAT_SILK_WHITE, facing="+Y", depth=0.0003)
for wi, (wx, lbl, m) in enumerate(((0.200, "H2O IN", MAT_PTFE_BLUE), (0.250, "H2O OUT", MAT_RED_CAP))):
    cyl_span(f"rear_water_qc_{wi}", 0.0085, "y", Y_REAR + 0.002, Y_MAX - 0.001, wx, Z(0.460), m, verts=24, bevel=0.001)
    text_mesh(f"rear_water_label_{wi}", lbl, (wx, Y_REAR + 0.0021, Z(0.440)), 0.0065, MAT_SILK_WHITE, facing="+Y", depth=0.0003)
box("rear_iec_inlet", 0.480, 0.530, Y_REAR + 0.002, Y_REAR + 0.006, Z(0.120), Z(0.160), MAT_RECESS, bevel=0.001, segments=1)
text_mesh("rear_mains_label", "MAINS 200-240V", (0.505, Y_REAR + 0.0021, Z(0.105)), 0.0060, MAT_SILK_WHITE, facing="+Y", depth=0.0003)
for pi_, (px, lbl) in enumerate(((0.320, "LAN"), (0.370, "SPS"), (0.420, "AUX"))):
    box(f"rear_port_{pi_}", px - 0.010, px + 0.010, Y_REAR + 0.002, Y_REAR + 0.0045, Z(0.300), Z(0.316), MAT_RECESS)
    text_mesh(f"rear_port_label_{pi_}", lbl, (px, Y_REAR + 0.0021, Z(0.290)), 0.0060, MAT_SILK_WHITE, facing="+Y", depth=0.0003)
for fi, fx in enumerate((0.150, 0.270)):
    cyl_span(f"rear_fan_hole_{fi}", 0.048, "y", Y_REAR + 0.002, Y_REAR + 0.0025, fx, Z(0.230), MAT_RECESS, verts=40)
    ring(f"rear_fan_guard_{fi}", 0.044, 0.050, 0.004, (fx, Y_REAR + 0.004, Z(0.230)), MAT_ALU, axis="y", verts=40)
    for k in range(3):
        ring(f"rear_fan_guard_{fi}_{k}", 0.010 + 0.011 * k, 0.012 + 0.011 * k, 0.002, (fx, Y_REAR + 0.0035, Z(0.230)), MAT_ALU, axis="y", verts=32)
box("rear_spec_plate", 0.440, 0.570, Y_REAR + 0.002, Y_REAR + 0.0028, Z(0.380), Z(0.450), MAT_ALU)
text_mesh("rear_spec_text", "5900 ICP-OES", (0.505, Y_REAR + 0.0029, Z(0.430)), 0.0080, MAT_SILK_DARK, facing="+Y", depth=0.0003)
text_mesh("rear_spec_text2", "G8020A  90 KG", (0.505, Y_REAR + 0.0029, Z(0.400)), 0.0065, MAT_SILK_DARK, facing="+Y", depth=0.0003)
for i in range(12):
    hz = 0.560 + i * 0.022
    box(f"rear_exhaust_louvre_{i}", 0.060, 0.560, Y_REAR, Y_REAR + 0.003, Z(hz), Z(hz + 0.009), MAT_RECESS)

# ===========================================================================
# 5. STATIC SPS 4 AUTOSAMPLER (left of spectrometer)
# ===========================================================================
H_DECK = DECK_TOP - ZB  # 0.090375
H_RACK = RACK_TOP - ZB  # 0.194542
for fx in (XS0 + 0.040, XS1 - 0.040):
    for fy in (YS0 + 0.040, YS1 - 0.040):
        cyl_span(f"sps_foot_{fx:.3f}_{fy:.3f}", 0.016, "z", Z(0.0), Z(0.012), fx, fy, MAT_RUBBER, verts=20, role="foot")
box("sps_base_housing", XS0, XS1, YS0, YS1, Z(0.012), Z(0.080), MAT_WHITE, bevel=0.006, segments=3)
box("sps_spill_tray", XS0 + 0.005, XS1 - 0.005, YS0 + 0.004, TOWER_Y0 - 0.002, Z(0.080), DECK_TOP, MAT_DECK, bevel=0.002)
for nm, (x0, x1, y0, y1) in {
    "front": (XS0 + 0.005, XS1 - 0.005, YS0 + 0.004, YS0 + 0.009),
    "left": (XS0 + 0.005, XS0 + 0.010, YS0 + 0.009, TOWER_Y0 - 0.002),
    "right": (XS1 - 0.010, XS1 - 0.005, YS0 + 0.009, TOWER_Y0 - 0.002),
}.items():
    box(f"sps_tray_rim_{nm}", x0, x1, y0, y1, DECK_TOP, DECK_TOP + 0.008, MAT_DECK, bevel=0.001, segments=1)
text_mesh("sps_front_brand", "AGILENT SPS 4", (XS0 + 0.300, YS0 - 0.0001, Z(0.046)), 0.016, MAT_BLUE, facing="-Y", depth=0.0005, stroke_ratio=0.16)
cyl_span("sps_front_led", 0.004, "y", YS0 - 0.0006, YS0 + 0.001, XS1 - 0.040, Z(0.046), MAT_LED_GREEN, verts=16)

# Racks 1..4 (60-position, 16 mm tubes)
_liq_mats = (MAT_LIQ_A, MAT_LIQ_B, MAT_LIQ_C)
for ri, rx in enumerate(RACK_XS):
    rx0, rx1 = rx - RACK_W * 0.5, rx + RACK_W * 0.5
    ry0, ry1 = RACK_Y - RACK_D * 0.5, RACK_Y + RACK_D * 0.5
    upper = box(f"rack{ri + 1}_top_plate", rx0, rx1, ry0, ry1, RACK_TOP - 0.004, RACK_TOP, MAT_RACK, bevel=0.0012, segments=1, role="sample_rack")
    middle = box(f"rack{ri + 1}_mid_plate", rx0 + 0.002, rx1 - 0.002, ry0 + 0.004, ry1 - 0.004, Z(0.140), Z(0.144), MAT_RACK, bevel=0.001, segments=1)
    box(f"rack{ri + 1}_base_plate", rx0, rx1, ry0, ry1, DECK_TOP, DECK_TOP + 0.004, MAT_RACK, bevel=0.001, segments=1)
    box(f"rack{ri + 1}_end_front", rx0, rx1, ry0, ry0 + 0.004, DECK_TOP + 0.004, RACK_TOP - 0.004, MAT_RACK, bevel=0.001, segments=1)
    box(f"rack{ri + 1}_end_rear", rx0, rx1, ry1 - 0.004, ry1, DECK_TOP + 0.004, RACK_TOP - 0.004, MAT_RACK, bevel=0.001, segments=1)
    text_mesh(f"rack{ri + 1}_number", str(ri + 1), (rx, ry0 - 0.0001, Z(0.150)), 0.030, MAT_BLUE, facing="-Y", depth=0.0005, stroke_ratio=0.17)
    holes = [rack_hole_xy(ri, c, r) for c in range(RACK_COLS) for r in range(RACK_ROWS)]
    # Cut real openings through both plates, leaving the supporting floor intact.
    cutter = multi_cyl("rack_drill", holes, 0.0085, Z(0.13), RACK_TOP + 0.01, MAT_HOLE, verts=16)
    bpy.context.view_layer.update()
    for plate in (upper, middle):
        cut = plate.modifiers.new("Tube guides", "BOOLEAN")
        cut.operation = "DIFFERENCE"
        cut.solver = "EXACT"
        cut.object = cutter
        bpy.context.view_layer.objects.active = plate
        bpy.ops.object.modifier_apply(modifier=cut.name)
        assert len(plate.data.vertices) >= 2 * len(holes) * 16
    STATIC_PARTS.remove(cutter)
    bpy.data.objects.remove(cutter, do_unlink=True)
    tubes, liq = [], {0: [], 1: [], 2: []}
    for c in range(RACK_COLS):
        for r in range(RACK_ROWS):
            if ri == 0 and r < 2:
                continue  # rack 1 front rows kept empty (robot tube-drop port at row 1 / col 3)
            if (c * 7 + r * 3 + ri * 5) % 10 in (3, 8):
                continue
            p = rack_hole_xy(ri, c, r)
            tubes.append(p)
            liq[(c + r + ri) % 3].append(p)
    if tubes:
        multi_cyl(f"rack{ri + 1}_sample_tubes", tubes, 0.0080, DECK_TOP + 0.010, DECK_TOP + 0.135, MAT_PP_TUBE, verts=18, r_inner=0.0072, role="sample_tube")
        for li, pts in liq.items():
            if pts:
                multi_cyl(f"rack{ri + 1}_liquid_{li}", pts, 0.0071, DECK_TOP + 0.0115, DECK_TOP + 0.085 + 0.008 * li, _liq_mats[li], verts=14, role="sample_liquid")

# Central standards rack (12 x 29 mm wells) + flowing rinse station
CENTER_XC = 0.5 * (CENTER_X0 + CENTER_X1)
STD_Y0, STD_Y1 = RACK_Y - RACK_D * 0.5, -0.1215
box("center_standards_rack", CENTER_X0, CENTER_X1, STD_Y0, STD_Y1, DECK_TOP, RACK_TOP, MAT_RACK, bevel=0.002)
std_pts = [(CENTER_XC + sx * 0.019, STD_Y0 + 0.0155 + k * 0.0315) for sx in (-1, 1) for k in range(6)]
multi_cyl("center_std_well_shadows", std_pts, 0.0145, RACK_TOP - 0.0029, RACK_TOP + 0.0001, MAT_HOLE, verts=24)
multi_cyl("center_std_bottles", std_pts[1:], 0.0140, RACK_TOP - 0.002, RACK_TOP + 0.040, MAT_PP_TUBE, verts=24, r_inner=0.0130)
multi_cyl("center_std_liquid", std_pts[1:], 0.0128, RACK_TOP - 0.0005, RACK_TOP + 0.024, MAT_LIQ_B, verts=20)
text_mesh("center_std_label", "STD", (CENTER_XC, STD_Y0 - 0.0001, Z(0.150)), 0.016, MAT_BLUE, facing="-Y", depth=0.0005)
RINSE_Y0, RINSE_Y1 = -0.1165, RACK_Y + RACK_D * 0.5
box("rinse_station_block", CENTER_X0, CENTER_X1, RINSE_Y0, RINSE_Y1, DECK_TOP, Z(0.170), MAT_RACK, bevel=0.002)
cyl_span("rinse_well_rim", 0.016, "z", Z(0.170), Z(0.176), PROBE_X, PROBE_Y, MAT_BLUE, verts=32, bevel=0.001)
cyl_span("rinse_well_water", 0.0125, "z", Z(0.1735), Z(0.1765), PROBE_X, PROBE_Y, MAT_LIQ_A, verts=28)
cyl_span("rinse_overflow_port", 0.0045, "y", RINSE_Y0 - 0.006, RINSE_Y0, CENTER_X1 - 0.012, Z(0.150), MAT_PTFE_BLUE, verts=14)

# Rear tower + X rail + carriage + Y arm + probe (parked over rinse station)
box("sps_rear_tower", XS0, XS1, TOWER_Y0, TOWER_Y1, Z(0.080), Z(H_TOWER_TOP), MAT_WHITE, bevel=0.006, segments=3)
box("sps_tower_fascia", XS0 + 0.015, XS1 - 0.015, TOWER_Y0 - 0.0015, TOWER_Y0, Z(0.215), Z(0.390), MAT_CHARCOAL, bevel=0.0008, segments=1)
text_mesh("sps_tower_brand", "SPS 4", (XS0 + 0.090, TOWER_Y0 - 0.0016, Z(0.360)), 0.018, MAT_SILK_WHITE, facing="-Y", depth=0.0004, stroke_ratio=0.16)
cyl_span("sps_tower_status_led", 0.004, "y", TOWER_Y0 - 0.0025, TOWER_Y0 - 0.001, XS1 - 0.050, Z(0.360), MAT_LED_GREEN, verts=16)
box("sps_x_rail", XS0 + 0.020, XS1 - 0.020, TOWER_Y0 - 0.006, TOWER_Y0, Z(0.405), Z(0.425), MAT_ALU, bevel=0.0015)
box("sps_carriage", PROBE_X - 0.026, PROBE_X + 0.026, TOWER_Y0 - 0.020, TOWER_Y0 - 0.006, Z(0.395), Z(H_SPS_TOP), MAT_WHITE, bevel=0.003)
box("sps_y_arm", PROBE_X - 0.020, PROBE_X + 0.020, -0.116, TOWER_Y0 - 0.020, Z(0.470), Z(0.500), MAT_WHITE, bevel=0.004)
box("sps_y_arm_cap", PROBE_X - 0.016, PROBE_X + 0.016, -0.112, TOWER_Y0 - 0.022, Z(0.500), Z(0.503), MAT_CHARCOAL, bevel=0.001, segments=1)
box("sps_z_probe_guide", PROBE_X - 0.008, PROBE_X + 0.008, PROBE_Y - 0.008, PROBE_Y + 0.008, Z(0.440), Z(0.470), MAT_CHARCOAL, bevel=0.002)
cyl_span("sps_probe", 0.0016, "z", Z(0.210), Z(0.505), PROBE_X, PROBE_Y, MAT_STEEL, verts=12)
box("sps_rear_rinse_pump", -0.200, -0.080, TOWER_Y1, 0.013, Z(0.030), Z(0.130), MAT_CHARCOAL, bevel=0.003)
# Keep the original continuous spline. Bound the tower and pump spans
# separately so the empty diagonal of a single box cannot block the hinge.
feed_line = smooth_path([
    (PROBE_X, PROBE_Y, Z(0.505)), (PROBE_X + 0.010, PROBE_Y + 0.008, Z(0.520)), (-0.250, -0.080, Z(0.516)),
    (-0.120, -0.074, Z(0.490)), (-0.040, -0.075, Z(0.420)), (-0.030, -0.150, Z(0.260)),
    (-0.012, -0.300, Z(0.212)), (0.010, -0.340, Z(0.208)), (0.032, -0.364, Z(0.210)), (0.050, -0.3666, Z(0.210))], 6)
feed_split = next(i for i, p in enumerate(feed_line) if p[2] < Z(0.265))
for span, pts in enumerate((feed_line[:feed_split+1], feed_line[feed_split:])):
    tube_path(f"sps_probe_to_pump_line_{span}", pts, 0.0016, MAT_TYGON, segs=10)

# ===========================================================================
# 6. ARTICULATED TORCH COMPARTMENT DOOR (hinge, vertical axis on LEFT edge, -Z axis => swings out)
# ===========================================================================
WIN_X0, WIN_X1, WIN_H0, WIN_H1 = 0.106, 0.206, 0.470, 0.640
DG = dict(group="door")
box("door_stile_left", DOOR_X0, WIN_X0, DOOR_Y_OUT, DOOR_Y_IN, Z(DOOR_H0), Z(DOOR_H1), MAT_WHITE, bevel=0.002, role="door_panel", **DG)
box("door_stile_right", WIN_X1, DOOR_X1, DOOR_Y_OUT, DOOR_Y_IN, Z(DOOR_H0), Z(DOOR_H1), MAT_WHITE, bevel=0.002, role="door_panel", **DG)
box("door_rail_bottom", WIN_X0 - 0.001, WIN_X1 + 0.001, DOOR_Y_OUT, DOOR_Y_IN, Z(DOOR_H0), Z(WIN_H0), MAT_WHITE, bevel=0.002, role="door_panel", **DG)
box("door_rail_top", WIN_X0 - 0.001, WIN_X1 + 0.001, DOOR_Y_OUT, DOOR_Y_IN, Z(WIN_H1), Z(DOOR_H1), MAT_WHITE, bevel=0.002, role="door_panel", **DG)
box("door_window_pane", WIN_X0 - 0.004, WIN_X1 + 0.004, -0.3585, -0.3555, Z(WIN_H0 - 0.004), Z(WIN_H1 + 0.004), MAT_SMOKE, role="door_window", **DG)
for nm, (x0, x1, h0, h1) in {
    "l": (WIN_X0 - 0.004, WIN_X0, WIN_H0 - 0.004, WIN_H1 + 0.004),
    "r": (WIN_X1, WIN_X1 + 0.004, WIN_H0 - 0.004, WIN_H1 + 0.004),
    "b": (WIN_X0, WIN_X1, WIN_H0 - 0.004, WIN_H0),
    "t": (WIN_X0, WIN_X1, WIN_H1, WIN_H1 + 0.004),
}.items():
    box(f"door_window_gasket_{nm}", x0, x1, -0.3606, DOOR_Y_OUT + 0.0005, Z(h0), Z(h1), MAT_RUBBER, role="door_window", **DG)
box("door_charcoal_band", DOOR_X0 + 0.004, DOOR_X1 - 0.004, -0.3604, DOOR_Y_OUT + 0.0005, Z(DOOR_H0 + 0.010), Z(DOOR_H0 + 0.060), MAT_CHARCOAL, bevel=0.0006, segments=1, role="door_panel", **DG)
text_mesh("door_title", "TORCH COMPARTMENT", (0.159, -0.3605, Z(DOOR_H0 + 0.040)), 0.0085, MAT_SILK_WHITE, facing="-Y", depth=0.0003, **DG)
text_mesh("door_warning", "HOT SURFACE - RF INTERLOCK", (0.159, -0.3605, Z(DOOR_H0 + 0.022)), 0.0058, MAT_YELLOW, facing="-Y", depth=0.0003, **DG)
box("door_warning_badge", 0.140, 0.178, -0.3604, DOOR_Y_OUT + 0.0005, Z(0.700), Z(0.730), MAT_YELLOW, bevel=0.0006, segments=1, role="door_panel", **DG)
text_mesh("door_warning_badge_txt", "HOT", (0.159, -0.3606, Z(0.715)), 0.0090, MAT_SILK_DARK, facing="-Y", depth=0.0002, **DG)
# Handle bar on free (right) edge
cyl_span("door_handle_bar", 0.0050, "z", Z(HANDLE_H - 0.070), Z(HANDLE_H + 0.070), HANDLE_X, HANDLE_Y, MAT_ALU, verts=24, bevel=0.0015, role="door_handle", **DG)
for sz in (-0.058, 0.058):
    cyl_span(f"door_handle_standoff_{sz:+.3f}", 0.0042, "y", HANDLE_Y, DOOR_Y_OUT, HANDLE_X, Z(HANDLE_H + sz), MAT_STEEL, verts=18, role="door_handle", **DG)
# Door knuckles + leaves
for hi, hh in enumerate(HINGE_CENTERS_H):
    for si, (h0, h1) in enumerate(((hh + 0.0115, hh + 0.0265), (hh - 0.0265, hh - 0.0115))):
        cyl_span(f"door_knuckle_{hi}_{si}", KNUCKLE_R, "z", Z(h0), Z(h1), HINGE_ORIGIN_1TO1.x, HINGE_ORIGIN_1TO1.y, MAT_STEEL, verts=20, role="hinge_moving", **DG)
        box(f"door_leaf_{hi}_{si}", 0.0060, 0.0130, -0.3600, -0.3565, Z(h0), Z(h1), MAT_STEEL, role="hinge_moving", **DG)

# ===========================================================================
# 7. KINEMATIC SWEEP CLEARANCE AUDIT (numpy, exact rigid rotation about the hinge line)
# ===========================================================================
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()


def obj_world_verts(obj):
    ev = obj.evaluated_get(dg)
    m = ev.to_mesh()
    mw = np.array(ev.matrix_world)
    co = np.empty(len(m.vertices) * 3, dtype=np.float64)
    m.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ev.to_mesh_clear()
    return co @ mw[:3, :3].T + mw[:3, 3]


door_v = np.vstack([obj_world_verts(o) for o in DOOR_PARTS])
door_v_noknuckle = np.vstack([obj_world_verts(o) for o in DOOR_PARTS if o["sciencegym_role"] != "hinge_moving"])
door_v_knuckle = np.vstack([obj_world_verts(o) for o in DOOR_PARTS if o["sciencegym_role"] == "hinge_moving"])
static_aabbs = []
knuckles = []
for o in STATIC_PARTS:
    v = obj_world_verts(o)
    if o["sciencegym_role"] == "hinge_static_knuckle":
        knuckles.append((v[:, 2].min(), v[:, 2].max()))
    else:
        static_aabbs.append((o.name, v.min(axis=0), v.max(axis=0)))
O = np.array(HINGE_ORIGIN_1TO1)


def rotate_about_hinge(pts, theta):
    # rotation by +theta about axis (0,0,-1) == rotation by -theta about +Z
    c, s = math.cos(-theta), math.sin(-theta)
    d = pts - O
    out = d.copy()
    out[:, 0] = c * d[:, 0] - s * d[:, 1]
    out[:, 1] = s * d[:, 0] + c * d[:, 1]
    return out + O


min_clear = 1e9
min_clear_obj = ""
min_knuckle_clear = 1e9
max_door_y = -1e9
angles = np.linspace(0.0, HINGE_OPEN_RAD, 36)
for th in angles:
    pv = rotate_about_hinge(door_v, th)
    pv_nk = rotate_about_hinge(door_v_noknuckle, th)
    max_door_y = max(max_door_y, pv[:, 1].max())
    for (nm, lo, hi) in static_aabbs:
        if nm.startswith("hinge_static_leaf"):
            pts = pv_nk  # moving knuckles/leaves sit in different z-bands; panel tested against leaves
            # also test moving knuckles/leaves against static leaves
            pts = np.vstack([pv_nk, rotate_about_hinge(door_v_knuckle, th)])
        else:
            pts = pv
        d = np.maximum(np.maximum(lo - pts, 0.0), pts - hi)
        dist = np.sqrt((d * d).sum(axis=1)).min()
        if dist < min_clear:
            min_clear, min_clear_obj = dist, nm
    for (kz0, kz1) in knuckles:
        for pts in (pv_nk, rotate_about_hinge(door_v_knuckle, th)):
            rr = np.sqrt((pts[:, 0] - O[0]) ** 2 + (pts[:, 1] - O[1]) ** 2)
            dz = np.maximum(np.maximum(kz0 - pts[:, 2], 0.0), pts[:, 2] - kz1)
            dr = np.maximum(rr - KNUCKLE_R, 0.0)
            dk = np.sqrt(dz * dz + dr * dr).min()
            min_knuckle_clear = min(min_knuckle_clear, dk)

DOOR_MIN_CLEAR_MM = min(min_clear, min_knuckle_clear) * 1000.0
print(f"[KINEMATICS] Door sweep 0..{math.degrees(HINGE_OPEN_RAD):.1f} deg ({len(angles)} poses): min AABB clearance "
      f"{min_clear * 1000:.3f} mm (nearest: {min_clear_obj}); min knuckle clearance {min_knuckle_clear * 1000:.3f} mm; "
      f"max door Y {max_door_y:.4f} vs front face {Y_FRONT}")
assert DOOR_MIN_CLEAR_MM >= 1.0, f"Door sweep clips static geometry: {DOOR_MIN_CLEAR_MM:.3f} mm"

# Port unobstructed from +Z
px, py, pz = SAMPLE_PORT_1TO1
blockers = [nm for (nm, lo, hi) in static_aabbs if lo[0] - 0.009 < px < hi[0] + 0.009 and lo[1] - 0.009 < py < hi[1] + 0.009 and hi[2] > pz + 0.0005]
print(f"[PORT] Sample port 1:1 {tuple(round(c, 6) for c in SAMPLE_PORT_1TO1)} blockers above (+Z, 9 mm radius): {blockers}")
assert not blockers, f"Sample port obstructed from +Z by {blockers}"

# Buttons: nothing static proud of the button plane, nothing overhanging above buttons
all_static_min_y = min(lo[1] for (_, lo, _) in static_aabbs)
over = [nm for (nm, lo, hi) in static_aabbs if not nm.startswith("button_") and lo[1] < Y_MIN + 0.0005
        and any(lo[0] - 0.02 < b.x < hi[0] + 0.02 for b in BUTTONS_1TO1.values()) and hi[2] > Z(BTN_H)]
print(f"[BUTTONS] min static Y {all_static_min_y:.4f} (button plane {Y_MIN}); overhang offenders: {over}")
assert not over
btn_list = list(BUTTONS_1TO1.values())
min_pitch = min((btn_list[i] - btn_list[j]).length for i in range(4) for j in range(i + 1, 4))
assert min_pitch >= 0.040 - 1e-9

# ===========================================================================
# 8. GLB + OBJ EXPORT + articulation.json
# ===========================================================================
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
bpy.ops.object.select_all(action="DESELECT")
for _o in [ROOT_OBJ, STATIC_ROOT, DOOR_PIVOT] + STATIC_PARTS + DOOR_PARTS:
    _o.select_set(True)
glb_path = GEOM_DIR / "agilent_5900_icpoes.glb"
bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=True, export_extras=True, export_apply=True)
glb_kb = glb_path.stat().st_size / 1024.0
print(f"[EXPORT] GLB {glb_path} ({glb_kb:.1f} KB)")
assert glb_kb < 4096.0


def export_group(objs, prefix, origin, scale, out_dir):
    dgx = bpy.context.evaluated_depsgraph_get()
    buckets: dict[str, dict] = {}
    bmin = np.array([1e9] * 3)
    bmax = np.array([-1e9] * 3)
    for obj in objs:
        ev = obj.evaluated_get(dgx)
        mesh = ev.to_mesh()
        mesh.calc_loop_triangles()
        mw = ev.matrix_world
        mats = [m.name if m else "agilent_pearl_white_cover" for m in mesh.materials] or ["agilent_pearl_white_cover"]
        vn = []
        for v in mesh.vertices:
            p = (mw @ v.co - origin) * scale
            vn.append((p.x, p.y, p.z))
        arr = np.array(vn)
        bmin = np.minimum(bmin, arr.min(axis=0))
        bmax = np.maximum(bmax, arr.max(axis=0))
        by_mat: dict[str, list] = {}
        for tri in mesh.loop_triangles:
            i0, i1, i2 = tri.vertices
            a, b, c = Vector(vn[i0]), Vector(vn[i1]), Vector(vn[i2])
            if (b - a).cross(c - a).length < 1e-14:
                continue
            mi = tri.material_index
            by_mat.setdefault(mats[mi] if 0 <= mi < len(mats) else mats[0], []).append((i0, i1, i2))
        for mname, tris in by_mat.items():
            bk = buckets.setdefault(mname, {"verts": [], "faces": []})
            remap: dict[int, int] = {}
            for t in tris:
                f = []
                for vi in t:
                    if vi not in remap:
                        remap[vi] = len(bk["verts"]) + 1
                        bk["verts"].append(vn[vi])
                    f.append(remap[vi])
                bk["faces"].append(tuple(f))
        ev.to_mesh_clear()
    for old in out_dir.glob(f"{prefix}_m*.obj"):
        old.unlink()
    subs = []
    for idx, (mname, bk) in enumerate(sorted(buckets.items())):
        fn = f"{prefix}_m{idx:02d}.obj"
        lines = [f"# Agilent 5900 ICP-OES + SPS 4 {prefix} submesh ({mname}: {len(bk['verts'])} verts, {len(bk['faces'])} tris)"]
        lines += [f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in bk["verts"]]
        lines += [f"f {a} {b} {c}" for a, b, c in bk["faces"]]
        (out_dir / fn).write_text("\n".join(lines) + "\n", encoding="utf-8")
        meta = MAT_META.get(mname, {"rgba": [0.8, 0.8, 0.8, 1.0], "specular": 0.5, "shininess": 0.6})
        subs.append({"obj": f"icp_oes/{fn}", "material": mname, "rgba": meta["rgba"], "specular": meta["specular"],
                     "shininess": meta["shininess"], "tris": len(bk["faces"])})
    return subs, bmin, bmax


static_subs, s_min, s_max = export_group(STATIC_PARTS, "static", Vector((0, 0, 0)), NORM_SCALE, HUB_EXPORT_DIR)
door_subs, d_min, d_max = export_group(DOOR_PARTS, "door", HINGE_ORIGIN_1TO1, NORM_SCALE, HUB_EXPORT_DIR)
hn = np.array(HINGE_ORIGIN_1TO1) * NORM_SCALE
c_min = np.minimum(s_min, d_min + hn)
c_max = np.maximum(s_max, d_max + hn)
drift = {}
for i, ax in enumerate("XYZ"):
    ds = abs((s_max[i] - s_min[i]) - NORM_SIZE[i]) * 1000.0
    dc = abs((c_max[i] - c_min[i]) - NORM_SIZE[i]) * 1000.0
    drift[ax] = (ds, dc)
    print(f"[BOUNDS] {ax}: static extent {s_max[i] - s_min[i]:.6f} combined {c_max[i] - c_min[i]:.6f} target {NORM_SIZE[i]:.6f} -> drift {ds:.4f}/{dc:.4f} mm")
    assert ds < 0.0005 and dc < 0.0005, f"extent drift on {ax}"
bottom_drift = abs(c_min[2] - (-0.5 * NORM_SIZE[2])) * 1000.0
centre_drift = [abs(c_min[i] + c_max[i]) * 500.0 for i in range(3)]
print(f"[BOUNDS] bottom drift {bottom_drift:.4f} mm; centre drift {centre_drift}")
assert bottom_drift < 0.0005 and max(centre_drift) < 0.0005


def npt(v):
    return [round(v[0] * NORM_SCALE, 6), round(v[1] * NORM_SCALE, 6), round(v[2] * NORM_SCALE, 6)]


def cbox(name, x0, x1, y0, y1, z0, z1):
    return {"name": name,
            "pos": [round((x0 + x1) * 0.5 * NORM_SCALE, 6), round((y0 + y1) * 0.5 * NORM_SCALE, 6), round((z0 + z1) * 0.5 * NORM_SCALE, 6)],
            "half_size": [round(abs(x1 - x0) * 0.5 * NORM_SCALE, 6), round(abs(y1 - y0) * 0.5 * NORM_SCALE, 6), round(abs(z1 - z0) * 0.5 * NORM_SCALE, 6)]}


G = 0.0005  # 0.5 mm separation -> strictly disjoint boxes
r1x0, r1x1 = RACK_XS[0] - RACK_W * 0.5, RACK_XS[0] + RACK_W * 0.5
r2x0, r2x1 = RACK_XS[1] - RACK_W * 0.5, RACK_XS[1] + RACK_W * 0.5
r3x0, r4x1 = RACK_XS[2] - RACK_W * 0.5, RACK_XS[3] + RACK_W * 0.5
ry0, ry1 = RACK_Y - RACK_D * 0.5, RACK_Y + RACK_D * 0.5
# One active insertion channel. Other wells are visual only.
port_x, port_y, _ = SAMPLE_PORT_1TO1
r = 0.0085
seat = DECK_TOP + 0.004
assert min(port_x-r-r1x0, r1x1-port_x-r, port_y-r-ry0, ry1-port_y-r) > 0.010
port_boxes = [
    cbox("rack1_left", r1x0, port_x-r, ry0, ry1, DECK_TOP, RACK_TOP),
    cbox("rack1_right", port_x+r, r1x1, ry0, ry1, DECK_TOP, RACK_TOP),
    cbox("rack1_front", port_x-r, port_x+r, ry0, port_y-r, DECK_TOP, RACK_TOP),
    cbox("rack1_back", port_x-r, port_x+r, port_y+r, ry1, DECK_TOP, RACK_TOP),
]
collision_boxes = [
    cbox("sps4_base_and_spill_tray", XS0, XS1, YS0, TOWER_Y0 - G, Z(0.0), DECK_TOP - 0.009),
    cbox("rack1_stop", port_x-r, port_x+r, port_y-r, port_y+r, seat-0.012, seat),
    *port_boxes,
    cbox("sps4_rack2", r2x0, r2x1, ry0, ry1, DECK_TOP, RACK_TOP),
    cbox("sps4_center_standards_rinse", CENTER_X0, CENTER_X1, ry0, ry1, DECK_TOP, RACK_TOP),
    cbox("sps4_racks3_4", r3x0, r4x1, ry0, ry1, DECK_TOP, RACK_TOP),
    cbox("sps4_rear_tower", XS0, XS1, TOWER_Y0, TOWER_Y1, Z(0.0), Z(H_TOWER_TOP)),
    cbox("sps4_rear_rinse_pump", -0.200, -0.080, TOWER_Y1 + G, 0.013, Z(0.030), Z(0.130)),
    cbox("sps4_probe_arm_carriage", PROBE_X - 0.026, PROBE_X + 0.026, -0.116, TOWER_Y0 - G, Z(H_TOWER_TOP + 0.001), Z(H_SPS_TOP)),
    cbox("icp_lower_body_plinth", XI0, XI1, Y_FRONT, Y_REAR, Z(0.0), Z(H_OPEN0)),
    cbox("icp_right_body", X_OPEN1, XI1, Y_FRONT, Y_REAR, Z(H_OPEN0) + G, Z(H_BODY_TOP)),
    cbox("icp_torch_compartment_left_jamb", XI0, X_OPEN0, Y_FRONT, Y_CAVITY_BACK - G, Z(H_OPEN0) + G, Z(H_OPEN1)),
    cbox("icp_torch_compartment_rear_block", XI0, X_OPEN1 - G, Y_CAVITY_BACK, Y_REAR, Z(H_OPEN0) + G, Z(H_OPEN1)),
    cbox("icp_header_above_compartment", XI0, X_OPEN1 - G, Y_FRONT, Y_REAR, Z(H_OPEN1) + G, Z(H_BODY_TOP)),
    cbox("icp_top_cover_and_chimney", XI0, XI1, Y_FRONT, Y_REAR, Z(H_BODY_TOP) + G, Z(H_CHIMNEY_TOP)),
]
for i in range(len(collision_boxes)):
    for j in range(i + 1, len(collision_boxes)):
        a, b = collision_boxes[i], collision_boxes[j]
        ov = all(abs(a["pos"][k] - b["pos"][k]) < a["half_size"][k] + b["half_size"][k] - 1e-9 for k in range(3))
        assert not ov, f"collision boxes overlap: {a['name']} / {b['name']}"

articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "icp_oes",
    "commercial_model": "Agilent 5900 ICP-OES (Synchronous Vertical Dual View) Benchtop Optical Emission Spectrometer with Agilent SPS 4 Autosampler",
    "manual_source": "assets/agilent_5900_icpoes_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "real_component_dimensions_m": {"agilent_5900_icp_oes": [0.625, 0.74, 0.887], "agilent_sps4_autosampler": [0.6, 0.363, 0.51]},
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 8),
    "normalized_size_m": [round(x, 6) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(ZB * NORM_SCALE, 6),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "name": "torch_compartment_door",
        "entry_side": "front",
        "hinge_edge": "left",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": npt(HINGE_ORIGIN_1TO1),
        "handle_closed_local_m": npt(HANDLE_CLOSED_1TO1),
        "min_sweep_clearance_mm_1to1": round(DOOR_MIN_CLEAR_MM, 3),
        "submeshes_frame": "hinge-local (vertices relative to origin_local_m)",
        "submeshes": door_subs,
    },
    "sample_port_local_m": list(SAMPLE_PORT_NORM),
    "insertion_test": {"tube_od_mm": 16, "bore_diameter_mm": 17, "depth_mm": (RACK_TOP-seat)*1000,
                       "basis": "reconstructed fixture, only rack 1 row 1 column 3 has collision clearance"},
    "controls_basis": "Illustrative console buttons, not verified manufacturer controls",
    "sample_port_description": "SPS 4 rack 1, row 1 (front), column 3: top of 60-position 16 mm tube rack (robot tube-drop position)",
    "buttons_local_m": {k: npt(v) for k, v in BUTTONS_1TO1.items()},
    "status_display_local_m": npt((0.490, -0.3582, Z(0.640))),
    "collision_boxes_local": collision_boxes,
}
art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json -> {art_path}")
print(f"[EXPORT] static submeshes {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris); door submeshes {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")
print(f"[SUMMARY] port {SAMPLE_PORT_NORM} buttons {articulation['buttons_local_m']} hinge {articulation['door_mechanism']['origin_local_m']} handle {articulation['door_mechanism']['handle_closed_local_m']}")

# ===========================================================================
# 9. STUDIO + RENDERS
# ===========================================================================
floor_mat = make_material("studio_floor", (0.31, 0.36, 0.43), metallic=0.02, roughness=0.6)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((300.0, 300.0, 0.02)), verts=bm_fl.verts)
fl_mesh = bpy.data.meshes.new("studio_floor_mesh")
bm_fl.to_mesh(fl_mesh)
bm_fl.free()
fl = bpy.data.objects.new("StudioFloor", fl_mesh)
scene.collection.objects.link(fl)
fl.location = (0.0, 0.0, ZB - 0.010)
fl.data.materials.append(floor_mat)


def area_light(name, pos, target, energy, size, color=(1.0, 1.0, 1.0)):
    ld = bpy.data.lights.new(name=name, type="AREA")
    ld.energy, ld.size, ld.color = energy, size, color
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = Vector(pos)
    lo.rotation_euler = (Vector(target) - lo.location).to_track_quat("-Z", "Y").to_euler()
    return lo


area_light("Key", (-1.6, -2.0, 1.8), (0.0, 0.0, 0.0), 420.0, 2.0, (1.0, 0.99, 0.97))
area_light("Fill", (1.9, -1.6, 1.3), (0.0, 0.0, 0.0), 260.0, 1.8, (0.95, 0.98, 1.0))
area_light("Rim", (0.8, 2.2, 1.6), (0.0, 0.0, 0.0), 300.0, 1.8)
area_light("Top", (0.0, 0.0, 2.4), (0.0, 0.0, 0.0), 160.0, 2.4)
cav = area_light("CavityLamp", (TORCH_X, -0.260, Z(0.730)), (TORCH_X, -0.200, Z(0.40)), 3.0, 0.12, (1.0, 0.98, 0.95))

cam_d = bpy.data.cameras.new("Cam")
cam_d.clip_start, cam_d.clip_end = 0.02, 60.0
cam = bpy.data.objects.new("Cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam
cam.location = Vector((-1.25, -2.45, 0.95))
cam.rotation_euler = (Vector((0.0, 0.0, -0.06)) - cam.location).to_track_quat("-Z", "Y").to_euler()
cam_d.lens = 40


def render(fp, pos, tgt, lens):
    cam_d.lens = lens
    cam.location = Vector(pos)
    cam.rotation_euler = (Vector(tgt) - Vector(pos)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    scene.render.filepath = str(fp)
    bpy.ops.render.render(write_still=True)
    print(f"[RENDER] {fp}")


DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "agilent_5900_icpoes.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

if not SKIP_RENDER:
    render(EVIDENCE_DIR / "hero_closed.png", (-1.25, -2.45, 0.95), (0.0, 0.0, -0.06), 40.0)
    DOOR_PIVOT.rotation_euler = (0.0, 0.0, -HINGE_OPEN_RAD)
    bpy.context.view_layer.update()
    render(EVIDENCE_DIR / "hero_open.png", (0.76, -1.68, 0.48), (0.10, -0.24, 0.00), 38.0)
    render(EVIDENCE_DIR / "autosampler_closeup.png", (-0.62, -1.05, 0.30), (-0.33, -0.19, -0.27), 42.0)
    DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()
    render(EVIDENCE_DIR / "rear_io.png", (1.35, 1.75, 0.55), (0.0, 0.10, -0.05), 38.0)

print("AGILENT_5900_ICPOES_BUILD_COMPLETE")
