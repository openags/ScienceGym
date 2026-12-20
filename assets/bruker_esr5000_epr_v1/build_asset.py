"""Datasheet-grounded, articulated Blender 5.3 asset builder for the
Bruker Magnettech ESR5000 Benchtop X-band CW EPR/ESR Spectrometer (device_type = "epr_spectrometer").

Run:  "C:\\Program Files\\Blender Foundation\\Blender 5.3\\blender.exe" --background --python build_asset.py

Real envelope (Bruker datasheet): 397 W x 262 D x 192 H mm, 45 kg.
Right-handed Z-up, front = -Y, centred in XY, feet flush at z = -0.5 * H.
target_size_m = [0.36, 0.24, 0.1728] -> normalization_scale = 0.9 -> normalized [0.3573, 0.2358, 0.1728] m.

Articulation: flip-up sample-port cover recessed flush in the top deck, rear hinge about -X,
0 .. 100 deg, swept clearance verified numerically against the static pocket geometry.
No legacy mesh.use_auto_smooth (smooth shading + Bevel + WeightedNormal modifiers).
"""
from __future__ import annotations

import json
import os
import math
import struct
import zlib
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

# ---------------------------------------------------------------------------
# Paths & dimensions (1:1 metres)
# ---------------------------------------------------------------------------
ASSET_ROOT = Path(__file__).resolve().parent
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
OUTPUT_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
GEOM_DIR = OUTPUT_ROOT / ASSET_ROOT.name / "geometry"
EVIDENCE_DIR = OUTPUT_ROOT / ASSET_ROOT.name / "evidence"
DEVICE = "epr_spectrometer"
MUJOCO_DIR = OUTPUT_ROOT / "lab_meshes_extracted" / DEVICE
for d in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    d.mkdir(parents=True, exist_ok=True)

REAL_W, REAL_D, REAL_H = 0.397, 0.262, 0.192
TARGET_SIZE = (0.36, 0.24, 0.1728)
NORM_SCALE = min(TARGET_SIZE[0] / REAL_W, TARGET_SIZE[1] / REAL_D, TARGET_SIZE[2] / REAL_H)
NORM_SIZE = (REAL_W * NORM_SCALE, REAL_D * NORM_SCALE, REAL_H * NORM_SCALE)

X_ENV = REAL_W * 0.5            # 0.1985  (side louvre bars flush)
Y_MIN = -REAL_D * 0.5           # -0.131  (front press faces of the 4 proud keys)
Y_MAX = +REAL_D * 0.5           # +0.131  (rear rocker switch face)
Z_BOT = -REAL_H * 0.5           # -0.096  (rubber feet)
Z_TOP = +REAL_H * 0.5           # +0.096  (top deck + cover hinge barrel)

BODY_X = 0.1965
BODY_YF = -0.121                # housing front face
BODY_YR = +0.123                # housing rear face
Z_FEET_TOP = -0.088
Z_DECK0 = 0.078                 # top deck plate underside

# Sample port (on magnet-gap axis)
PX, PY = 0.000, 0.012
Z_FLOOR = 0.0875                # clear the rotating hinge envelope
Z_PORT = 0.0889                 # chrome collet ring top, fixed sample datum
COLLET_R_OUT, COLLET_R_IN, GUIDE_R_IN = 0.013, 0.005, 0.0022

# Flip cover (door)
COVER_HALF_W = 0.037
COVER_L = 0.064
COVER_R = 0.003                 # barrel radius == half thickness
GAP = 0.0015
HINGE_Y = PY + COVER_L * 0.5    # 0.044
HINGE_Z = Z_TOP - COVER_R       # 0.093
POCKET_X = COVER_HALF_W + GAP   # 0.0385
POCKET_Y0 = HINGE_Y - COVER_L - GAP          # -0.0215
POCKET_Y1 = HINGE_Y + math.sqrt(2) * COVER_R + GAP
BOSS_WIDTH = 0.0005  # keep the stationary supports outside the lid sweep
HINGE_RANGE = (0.0, round(math.radians(100.0), 4))
DOOR_ORIGIN_1TO1 = Vector((0.0, HINGE_Y, HINGE_Z))
HANDLE_CLOSED_1TO1 = Vector((0.0, HINGE_Y - COVER_L + 0.006, Z_TOP - 0.0005))

SAMPLE_PORT_1TO1 = Vector((PX, PY, Z_PORT))
PORT_BLOCK_HALF = COLLET_R_OUT
PORT_BLOCK_DEPTH = 0.050  # demonstration fixture, not a factory tolerance
ZC = Z_PORT - PORT_BLOCK_DEPTH

# Console keys
BTN_Z = -0.045
BUTTONS_1TO1 = {
    "TUNE": Vector((-0.1500, Y_MIN, BTN_Z)),
    "SCAN": Vector((-0.1050, Y_MIN, BTN_Z)),
    "SAVE": Vector((-0.0600, Y_MIN, BTN_Z)),
    "STOP": Vector((-0.0150, Y_MIN, BTN_Z)),
}
FASCIA_Y = -0.1222

# ---------------------------------------------------------------------------
# Scene / Cycles
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
scene.cycles.use_adaptive_sampling = True
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 8
scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
for vt in ("AgX", "Filmic"):
    try:
        scene.view_settings.view_transform = vt
        break
    except Exception:
        pass
try:
    scene.view_settings.look = "AgX - Medium High Contrast" if scene.view_settings.view_transform == "AgX" else "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -2.0
bpy.context.preferences.filepaths.save_version = 0

world = bpy.data.worlds.new("StudioWorldESR5000")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.78, 0.82, 0.87, 1.0)
bg.inputs[1].default_value = 0.65

# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------
MATERIAL_SPECS: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(name, srgb, metallic=0.0, roughness=0.35, coat=0.0, alpha=1.0,
                  emission=None, emission_strength=0.0, noise=0.0, noise_scale=300.0):
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if coat > 0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.08
    if emission is not None and emission_strength > 0:
        bsdf.inputs["Emission Color"].default_value = (*[srgb_to_linear(c) for c in emission], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    if noise > 0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = noise_scale
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = noise
        bump.inputs["Distance"].default_value = 0.0001
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in (*srgb, alpha)],
        "specular": round(min(0.94, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.95, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


M_WHITE = make_material("esr_housing_white", (0.915, 0.925, 0.935), roughness=0.38, coat=0.15, noise=0.012, noise_scale=420)
M_ANTH = make_material("esr_anthracite_fascia", (0.135, 0.145, 0.165), metallic=0.05, roughness=0.42, coat=0.1, noise=0.015)
M_BLUE = make_material("bruker_blue_accent", (0.0, 0.30, 0.60), metallic=0.1, roughness=0.3, coat=0.3)
M_COVER = make_material("sample_cover_anodized_graphite", (0.22, 0.24, 0.27), metallic=0.7, roughness=0.32, noise=0.02, noise_scale=260)
M_CHROME = make_material("polished_chrome_collet", (0.93, 0.94, 0.96), metallic=0.96, roughness=0.08)
M_PTFE = make_material("ptfe_tube_guide", (0.95, 0.955, 0.96), roughness=0.3)
M_BLACK = make_material("recess_black", (0.02, 0.022, 0.026), roughness=0.75)
M_POCKET = make_material("pocket_floor_dark_grey", (0.30, 0.31, 0.33), metallic=0.3, roughness=0.5)
M_RUBBER = make_material("rubber_feet", (0.05, 0.05, 0.055), roughness=0.85)
M_TXT_W = make_material("silkscreen_white", (0.97, 0.98, 0.99), roughness=0.25)
M_TXT_D = make_material("silkscreen_dark", (0.08, 0.09, 0.11), roughness=0.35)
M_LABEL = make_material("rating_label_silver", (0.78, 0.80, 0.83), metallic=0.8, roughness=0.3)
M_SWITCH = make_material("rocker_switch_red", (0.80, 0.08, 0.08), roughness=0.3, coat=0.3)
M_BTN = {
    "TUNE": make_material("key_tune_blue", (0.05, 0.36, 0.80), roughness=0.22, coat=0.3),
    "SCAN": make_material("key_scan_green", (0.02, 0.55, 0.30), roughness=0.22, coat=0.3),
    "SAVE": make_material("key_save_amber", (0.88, 0.52, 0.04), roughness=0.22, coat=0.3),
    "STOP": make_material("key_stop_red", (0.80, 0.07, 0.10), roughness=0.22, coat=0.3),
}
M_LED_G = make_material("led_green", (0.15, 0.95, 0.45), roughness=0.1, emission=(0.15, 0.95, 0.45), emission_strength=4.0)
M_LED_B = make_material("led_blue", (0.20, 0.60, 1.00), roughness=0.1, emission=(0.20, 0.60, 1.00), emission_strength=4.0)
M_LED_A = make_material("led_amber", (1.00, 0.70, 0.10), roughness=0.1, emission=(1.00, 0.70, 0.10), emission_strength=3.5)

# ---------------------------------------------------------------------------
# Procedural display texture (stroke font)
# ---------------------------------------------------------------------------
FONT = {
    "0": [[(0.16, 0.05), (0.84, 0.05), (0.94, 0.22), (0.94, 0.78), (0.84, 0.95), (0.16, 0.95), (0.06, 0.78), (0.06, 0.22), (0.16, 0.05)]],
    "1": [[(0.24, 0.78), (0.54, 0.95), (0.54, 0.05)], [(0.22, 0.05), (0.84, 0.05)]],
    "2": [[(0.08, 0.78), (0.24, 0.95), (0.78, 0.95), (0.92, 0.78), (0.92, 0.60), (0.08, 0.05), (0.94, 0.05)]],
    "3": [[(0.10, 0.84), (0.24, 0.95), (0.78, 0.95), (0.92, 0.78), (0.78, 0.52), (0.36, 0.52)], [(0.78, 0.52), (0.94, 0.30), (0.78, 0.05), (0.22, 0.05), (0.08, 0.18)]],
    "4": [[(0.76, 0.05), (0.76, 0.95), (0.08, 0.34), (0.94, 0.34)]],
    "5": [[(0.90, 0.95), (0.14, 0.95), (0.10, 0.54), (0.74, 0.54), (0.92, 0.38), (0.92, 0.20), (0.76, 0.05), (0.18, 0.05), (0.08, 0.16)]],
    "6": [[(0.86, 0.86), (0.72, 0.95), (0.24, 0.95), (0.08, 0.72), (0.08, 0.22), (0.24, 0.05), (0.76, 0.05), (0.92, 0.22), (0.92, 0.42), (0.76, 0.56), (0.10, 0.56)]],
    "7": [[(0.08, 0.95), (0.94, 0.95), (0.36, 0.05)]],
    "8": [[(0.24, 0.52), (0.10, 0.66), (0.10, 0.82), (0.26, 0.95), (0.74, 0.95), (0.90, 0.82), (0.90, 0.66), (0.76, 0.52), (0.24, 0.52), (0.08, 0.36), (0.08, 0.20), (0.24, 0.05), (0.76, 0.05), (0.92, 0.20), (0.92, 0.36), (0.76, 0.52)]],
    "9": [[(0.14, 0.14), (0.28, 0.05), (0.75, 0.05), (0.92, 0.28), (0.92, 0.78), (0.75, 0.95), (0.24, 0.95), (0.08, 0.78), (0.08, 0.58), (0.24, 0.44), (0.90, 0.44)]],
    ".": [[(0.40, 0.05), (0.60, 0.05), (0.60, 0.19), (0.40, 0.19), (0.40, 0.05)]],
    ":": [[(0.42, 0.72), (0.58, 0.72)], [(0.42, 0.22), (0.58, 0.22)]],
    "-": [[(0.12, 0.50), (0.88, 0.50)]],
    "/": [[(0.14, 0.05), (0.86, 0.95)]],
    "=": [[(0.14, 0.36), (0.86, 0.36)], [(0.14, 0.64), (0.86, 0.64)]],
    "A": [[(0.06, 0.05), (0.50, 0.95), (0.94, 0.05)], [(0.22, 0.36), (0.78, 0.36)]],
    "B": [[(0.10, 0.05), (0.10, 0.95), (0.72, 0.95), (0.88, 0.80), (0.88, 0.64), (0.72, 0.52), (0.10, 0.52)], [(0.72, 0.52), (0.92, 0.38), (0.92, 0.18), (0.74, 0.05), (0.10, 0.05)]],
    "C": [[(0.90, 0.82), (0.74, 0.95), (0.28, 0.95), (0.08, 0.75), (0.08, 0.25), (0.28, 0.05), (0.74, 0.05), (0.90, 0.18)]],
    "D": [[(0.10, 0.05), (0.10, 0.95), (0.64, 0.95), (0.92, 0.72), (0.92, 0.28), (0.64, 0.05), (0.10, 0.05)]],
    "E": [[(0.88, 0.95), (0.12, 0.95), (0.12, 0.05), (0.88, 0.05)], [(0.12, 0.52), (0.72, 0.52)]],
    "F": [[(0.88, 0.95), (0.12, 0.95), (0.12, 0.05)], [(0.12, 0.52), (0.70, 0.52)]],
    "G": [[(0.88, 0.82), (0.72, 0.95), (0.26, 0.95), (0.08, 0.74), (0.08, 0.26), (0.26, 0.05), (0.76, 0.05), (0.92, 0.22), (0.92, 0.48), (0.52, 0.48)]],
    "H": [[(0.12, 0.05), (0.12, 0.95)], [(0.88, 0.05), (0.88, 0.95)], [(0.12, 0.52), (0.88, 0.52)]],
    "I": [[(0.24, 0.95), (0.76, 0.95)], [(0.50, 0.95), (0.50, 0.05)], [(0.24, 0.05), (0.76, 0.05)]],
    "K": [[(0.12, 0.05), (0.12, 0.95)], [(0.88, 0.95), (0.14, 0.46), (0.90, 0.05)]],
    "L": [[(0.14, 0.95), (0.14, 0.05), (0.88, 0.05)]],
    "M": [[(0.08, 0.05), (0.08, 0.95), (0.50, 0.36), (0.92, 0.95), (0.92, 0.05)]],
    "N": [[(0.12, 0.05), (0.12, 0.95), (0.88, 0.05), (0.88, 0.95)]],
    "O": [[(0.24, 0.05), (0.76, 0.05), (0.92, 0.24), (0.92, 0.76), (0.76, 0.95), (0.24, 0.95), (0.08, 0.76), (0.08, 0.24), (0.24, 0.05)]],
    "P": [[(0.12, 0.05), (0.12, 0.95), (0.74, 0.95), (0.90, 0.80), (0.90, 0.62), (0.74, 0.48), (0.12, 0.48)]],
    "R": [[(0.12, 0.05), (0.12, 0.95), (0.72, 0.95), (0.88, 0.80), (0.88, 0.62), (0.72, 0.48), (0.12, 0.48)], [(0.56, 0.48), (0.90, 0.05)]],
    "S": [[(0.88, 0.84), (0.72, 0.95), (0.24, 0.95), (0.10, 0.82), (0.10, 0.64), (0.24, 0.52), (0.76, 0.48), (0.92, 0.34), (0.92, 0.18), (0.74, 0.05), (0.24, 0.05), (0.08, 0.18)]],
    "T": [[(0.06, 0.95), (0.94, 0.95)], [(0.50, 0.95), (0.50, 0.05)]],
    "U": [[(0.12, 0.95), (0.12, 0.24), (0.28, 0.05), (0.72, 0.05), (0.88, 0.24), (0.88, 0.95)]],
    "V": [[(0.08, 0.95), (0.50, 0.05), (0.92, 0.95)]],
    "W": [[(0.05, 0.95), (0.26, 0.05), (0.50, 0.58), (0.74, 0.05), (0.95, 0.95)]],
    "X": [[(0.08, 0.95), (0.92, 0.05)], [(0.92, 0.95), (0.08, 0.05)]],
    "Y": [[(0.08, 0.95), (0.50, 0.48), (0.92, 0.95)], [(0.50, 0.48), (0.50, 0.05)]],
    "Z": [[(0.08, 0.95), (0.92, 0.95), (0.08, 0.05), (0.92, 0.05)]],
}


def _write_png(path: Path, rgb_bottom_up: np.ndarray) -> None:
    h, w, _ = rgb_bottom_up.shape
    u8 = np.clip(np.round(rgb_bottom_up[::-1] * 255.0), 0, 255).astype(np.uint8)
    raw = b"".join(b"\x00" + u8[y].tobytes() for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def build_display_material() -> bpy.types.Material:
    W, H = 1400, 620
    img = np.zeros((H, W, 3), dtype=np.float32)
    xs = np.arange(W, dtype=np.float32)[None, :] + 0.5
    ys = np.arange(H, dtype=np.float32)[:, None] + 0.5
    t = ys / H
    img[:, :, 0] = 0.012 + 0.012 * t
    img[:, :, 1] = 0.030 + 0.020 * t
    img[:, :, 2] = 0.060 + 0.040 * t

    def rrect(x0, y0, x1, y1, rad, col):
        cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        hx, hy = max(1.0, 0.5 * (x1 - x0) - rad), max(1.0, 0.5 * (y1 - y0) - rad)
        qx, qy = np.abs(xs - cx) - hx, np.abs(ys - cy) - hy
        dist = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2) + np.minimum(np.maximum(qx, qy), 0) - rad
        cov = np.clip(0.5 - dist, 0, 1)[:, :, None]
        img[:] = img * (1 - cov) + np.array(col, np.float32) * cov

    def poly(pts, thick, col):
        pts = np.asarray(pts, np.float32)
        x0 = max(0, int(pts[:, 0].min() - thick - 3)); x1 = min(W, int(pts[:, 0].max() + thick + 3))
        y0 = max(0, int(pts[:, 1].min() - thick - 3)); y1 = min(H, int(pts[:, 1].max() + thick + 3))
        if x0 >= x1 or y0 >= y1:
            return
        sx, sy = xs[:, x0:x1], ys[y0:y1, :]
        d2 = np.full((y1 - y0, x1 - x0), 1e12, np.float32)
        for i in range(len(pts) - 1):
            ax, ay = pts[i]; bx, by = pts[i + 1]
            dx, dy = bx - ax, by - ay
            tt = np.clip(((sx - ax) * dx + (sy - ay) * dy) / (dx * dx + dy * dy + 1e-8), 0, 1)
            d2 = np.minimum(d2, (sx - ax - tt * dx) ** 2 + (sy - ay - tt * dy) ** 2)
        cov = np.clip(0.5 - (np.sqrt(d2) - thick * 0.5), 0, 1)[:, :, None]
        img[y0:y1, x0:x1] = img[y0:y1, x0:x1] * (1 - cov) + np.array(col, np.float32) * cov

    def text(s, x, y, cw, ch, th, col, trk=1.2):
        for c in s:
            if c == " ":
                x += cw * 0.6
                continue
            for stroke in FONT.get(c, []):
                poly([(x + px * cw, y + py * ch) for px, py in stroke], th, col)
            x += cw * (0.7 if c in ".:" else trk)

    # header
    rrect(0, 540, W, H, 0, (0.0, 0.22, 0.48))
    rrect(0, 534, W, 541, 0, (0.2, 0.75, 1.0))
    text("BRUKER  ESR5000", 30, 560, 30, 44, 6, (1, 1, 1))
    rrect(1130, 552, 1376, 608, 14, (0.03, 0.30, 0.18))
    text("READY", 1180, 563, 28, 34, 5, (0.75, 1.0, 0.85))
    # spectrum panel
    rrect(24, 150, 900, 516, 14, (0.10, 0.36, 0.64))
    rrect(29, 155, 895, 511, 11, (0.010, 0.025, 0.055))
    for gx in range(80, 900, 100):
        poly([(gx, 165), (gx, 500)], 1.2, (0.07, 0.14, 0.24))
    poly([(40, 333), (884, 333)], 1.5, (0.12, 0.22, 0.36))
    # TEMPO nitroxide triplet, first-derivative Lorentzian lines
    bx = np.linspace(40, 884, 700)
    yv = np.zeros_like(bx)
    for c0, amp in ((240.0, 1.0), (462.0, 0.97), (684.0, 0.88)):
        u = (bx - c0) / 18.0
        yv += amp * (-2 * u / (1 + u * u) ** 2)
    yv = 333 + yv / np.abs(yv).max() * 150
    poly(np.stack([bx, yv], 1), 4.5, (0.35, 0.95, 1.0))
    text("TEMPO  AN 1.72 MT", 50, 470, 18, 26, 3.6, (0.6, 0.85, 1.0))
    # right readouts
    rows = [("MW", "9.4512 GHZ", (1.0, 0.85, 0.35)), ("B0", "336.8 MT", (0.95, 0.98, 1.0)),
            ("G", "2.0058", (0.35, 1.0, 0.65)), ("POWER", "10 MW", (0.9, 0.95, 1.0))]
    for i, (lab, val, col) in enumerate(rows):
        y0 = 420 - i * 90
        rrect(920, y0, 1376, y0 + 80, 12, (0.03, 0.09, 0.17))
        text(lab, 940, y0 + 24, 18, 30, 3.6, (0.55, 0.80, 1.0))
        text(val, 1080, y0 + 18, 24, 42, 5.2, col)
    # footer
    rrect(24, 24, 1376, 132, 12, (0.03, 0.08, 0.16))
    text("SCAN 3/8", 50, 58, 26, 42, 5.5, (0.95, 0.98, 1.0))
    rrect(330, 60, 1000, 98, 10, (0.06, 0.14, 0.24))
    rrect(330, 60, 330 + 670 * 0.375, 98, 10, (0.15, 0.80, 1.0))
    text("MOD 0.10 MT", 1040, 58, 22, 40, 5.0, (0.75, 0.9, 1.0))

    tmp = GEOM_DIR / "_tmp_esr5000_display.png"
    _write_png(tmp, img)
    bimg = bpy.data.images.load(str(tmp))
    bimg.name = "esr5000_status_display"
    bimg.pack()
    try:
        tmp.unlink()
    except OSError:
        pass
    mat = bpy.data.materials.new("esr5000_status_display")
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bimg
    bsdf.inputs["Base Color"].default_value = (0.005, 0.01, 0.02, 1)
    bsdf.inputs["Roughness"].default_value = 0.18
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 2.2
    MATERIAL_SPECS[mat.name] = {"rgba": [0.05, 0.22, 0.45, 1.0], "specular": 0.85, "shininess": 0.92}
    return mat


M_DISPLAY = build_display_material()

# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------
ROOT = bpy.data.objects.new("BRUKER_MAGNETTECH_ESR5000", None)
scene.collection.objects.link(ROOT)
STATIC = bpy.data.objects.new("STATIC_ASSEMBLY", None)
scene.collection.objects.link(STATIC)
STATIC.parent = ROOT
DOOR = bpy.data.objects.new("SAMPLE_PORT_COVER_HINGE", None)
scene.collection.objects.link(DOOR)
DOOR.parent = ROOT
DOOR.location = DOOR_ORIGIN_1TO1


def _link(obj, parent, loc=(0, 0, 0), rot=(0, 0, 0)):
    scene.collection.objects.link(obj)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    return obj


def _finish(obj, mat, bevel=0.0, segs=2, smooth=True, angle=32.0):
    obj.data.materials.append(mat)
    if smooth:
        for p in obj.data.polygons:
            p.use_smooth = True
    if bevel > 0:
        b = obj.modifiers.new("Bevel", "BEVEL")
        b.width = bevel
        b.segments = segs
        b.limit_method = "ANGLE"
        b.angle_limit = math.radians(angle)
        obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    return obj


def box(name, x0, x1, y0, y1, z0, z1, mat, parent=STATIC, bevel=0.0008, segs=2):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((x1 - x0, y1 - y0, z1 - z0)), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)))
    return _finish(obj, mat, bevel, segs, smooth=bevel > 0)


def frame_plate(name, x0, x1, y0, y1, hx0, hx1, hy0, hy1, z0, z1, mat, parent=STATIC, bevel=0.002):
    """Rectangular plate with a rectangular through-hole (no booleans)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    outer = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    inner = [(hx0, hy0), (hx1, hy0), (hx1, hy1), (hx0, hy1)]
    ob = [bm.verts.new((x, y, z0)) for x, y in outer]
    ot = [bm.verts.new((x, y, z1)) for x, y in outer]
    ib = [bm.verts.new((x, y, z0)) for x, y in inner]
    it = [bm.verts.new((x, y, z1)) for x, y in inner]
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((ob[i], ob[j], ot[j], ot[i]))      # outer wall
        bm.faces.new((it[i], it[j], ib[j], ib[i]))      # inner wall
        bm.faces.new((ot[i], ot[j], it[j], it[i]))      # top
        bm.faces.new((ib[i], ib[j], ob[j], ob[i]))      # bottom
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent)
    return _finish(obj, mat, bevel, 2, smooth=bevel > 0)


def cyl(name, r, depth, loc, mat, parent=STATIC, rot=(0, 0, 0), segs=32, bevel=0.0003):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=depth)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    return _finish(obj, mat, bevel, 2, smooth=True)


def ring(name, r_in, r_out, depth, loc, mat, parent=STATIC, rot=(0, 0, 0), segs=48, bevel=0.0002):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    hz = depth * 0.5
    vb_i, vb_o, vt_i, vt_o = [], [], [], []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        c, s = math.cos(a), math.sin(a)
        vb_i.append(bm.verts.new((r_in * c, r_in * s, -hz)))
        vb_o.append(bm.verts.new((r_out * c, r_out * s, -hz)))
        vt_i.append(bm.verts.new((r_in * c, r_in * s, hz)))
        vt_o.append(bm.verts.new((r_out * c, r_out * s, hz)))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((vb_o[i], vb_o[j], vt_o[j], vt_o[i]))
        bm.faces.new((vt_i[i], vt_i[j], vb_i[j], vb_i[i]))
        bm.faces.new((vt_o[i], vt_o[j], vt_i[j], vt_i[i]))
        bm.faces.new((vb_i[i], vb_i[j], vb_o[j], vb_o[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    return _finish(obj, mat, bevel, 2, smooth=True)


def text(name, body, size, loc, rot, mat, parent=STATIC, extrude=0.00015, align="CENTER"):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.align_x = align
    cu.align_y = "CENTER"
    cu.resolution_u = 3
    tmp = bpy.data.objects.new(name + "_crv", cu)
    scene.collection.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp, do_unlink=True)
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    obj.data.materials.clear()
    return _finish(obj, mat, 0.0, smooth=False)


FRONT_ROT = (math.pi / 2, 0.0, 0.0)          # text facing -Y
REAR_ROT = (math.pi / 2, 0.0, math.pi)       # text facing +Y

# ---------------------------------------------------------------------------
# STATIC: housing
# ---------------------------------------------------------------------------
for i, (fx, fy) in enumerate(((-0.170, -0.100), (0.170, -0.100), (-0.170, 0.100), (0.170, 0.100))):
    cyl(f"foot_{i}", 0.012, Z_FEET_TOP - Z_BOT, (fx, fy, 0.5 * (Z_BOT + Z_FEET_TOP)), M_RUBBER, bevel=0.001)

frame_plate("housing_lower_body", -BODY_X, BODY_X, BODY_YF, BODY_YR,
            PX - COLLET_R_IN, PX + COLLET_R_IN, PY - COLLET_R_IN, PY + COLLET_R_IN,
            Z_FEET_TOP, Z_DECK0, M_WHITE, bevel=0.0015)
frame_plate("top_deck_plate", -BODY_X, BODY_X, BODY_YF, BODY_YR,
            -POCKET_X, POCKET_X, POCKET_Y0, POCKET_Y1, Z_DECK0, Z_TOP, M_WHITE, bevel=0.0025)
# pocket floor with square opening under the collet
frame_plate("sample_pocket_floor", -POCKET_X + 0.0002, POCKET_X - 0.0002, POCKET_Y0 + 0.0002, POCKET_Y1 - 0.0002,
            PX - 0.009, PX + 0.009, PY - 0.009, PY + 0.009, Z_DECK0 + 0.0002, Z_FLOOR, M_POCKET, bevel=0.0004)
# blue sample-port marker ring and collet
ring("collet_chrome_ring", COLLET_R_IN, COLLET_R_OUT, Z_PORT - 0.0800, (PX, PY, 0.5 * (Z_PORT + 0.0800)), M_CHROME, segs=56)
ring("ptfe_tube_guide", GUIDE_R_IN, COLLET_R_IN, Z_PORT - 0.0004 - ZC,
     (PX, PY, 0.5 * (Z_PORT - 0.0004 + ZC)), M_PTFE, segs=40)
cyl("resonator_bore_stop", COLLET_R_IN, 0.004, (PX, PY, ZC - 0.002), M_BLACK, segs=24)
ring("pocket_blue_marker", COLLET_R_OUT + 0.0015, COLLET_R_OUT + 0.0035, 0.0003, (PX, PY, Z_FLOOR + 0.00015), M_BLUE, segs=56)
# hinge bosses at rear of pocket (static knuckle look, below the door barrel clearance)
for sx in (-1, 1):
    box(f"hinge_boss_{sx}", sx * POCKET_X - (BOSS_WIDTH if sx > 0 else 0.0), sx * POCKET_X + (0.0 if sx > 0 else BOSS_WIDTH),
        HINGE_Y - 0.004, POCKET_Y1, Z_FLOOR, Z_FLOOR + 0.0012, M_CHROME, bevel=0.0002)

# front fascia
box("front_fascia_panel", -0.188, 0.188, FASCIA_Y, BODY_YF + 0.0005, -0.080, 0.072, M_ANTH, bevel=0.002)
box("front_blue_stripe", -0.188, 0.188, FASCIA_Y - 0.0003, FASCIA_Y + 0.0002, -0.0745, -0.0715, M_BLUE, bevel=0.0)
box("display_bezel", -0.170, -0.020, FASCIA_Y - 0.0014, FASCIA_Y + 0.0002, -0.004, 0.068, M_BLACK, bevel=0.0012)
# UV-mapped display quad
_dme = bpy.data.meshes.new("status_display_screen")
_sy = FASCIA_Y - 0.0016
_dme.from_pydata([(-0.165, _sy, 0.001), (-0.025, _sy, 0.001), (-0.025, _sy, 0.063), (-0.165, _sy, 0.063)], [], [(0, 1, 2, 3)])
_uv = _dme.uv_layers.new(name="UVMap")
for li, uv in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
    _uv.data[li].uv = uv
_disp = _link(bpy.data.objects.new("status_display_screen", _dme), STATIC)
_finish(_disp, M_DISPLAY, 0.0, smooth=False)

# console keys (proud -Y, 9 mm ahead of fascia, nothing above them protrudes further)
for name, p in BUTTONS_1TO1.items():
    box(f"key_bezel_{name}", p.x - 0.018, p.x + 0.018, FASCIA_Y - 0.0006, FASCIA_Y + 0.0002, p.z - 0.011, p.z + 0.011, M_CHROME, bevel=0.0004)
    box(f"key_cap_{name}", p.x - 0.015, p.x + 0.015, Y_MIN, FASCIA_Y - 0.0006, p.z - 0.008, p.z + 0.008, M_BTN[name], bevel=0.0015, segs=3)
    text(f"key_label_{name}", name, 0.0072, (p.x, FASCIA_Y - 0.00016, p.z + 0.0185), FRONT_ROT, M_TXT_W)

# brand, LEDs
text("brand_bruker", "BRUKER", 0.024, (0.105, FASCIA_Y - 0.00016, 0.045), FRONT_ROT, M_TXT_W)
box("brand_blue_bar", 0.040, 0.170, FASCIA_Y - 0.0003, FASCIA_Y + 0.0002, 0.0275, 0.0300, M_BLUE, bevel=0.0)
text("brand_model", "Magnettech ESR5000", 0.0088, (0.105, FASCIA_Y - 0.00016, 0.016), FRONT_ROT, M_TXT_W)
text("brand_sub", "X-band EPR Spectrometer", 0.0058, (0.105, FASCIA_Y - 0.00016, 0.003), FRONT_ROT, M_TXT_W)
for (lx, mat, lab) in ((0.060, M_LED_G, "POWER"), (0.105, M_LED_B, "MW"), (0.150, M_LED_A, "FIELD")):
    ring(f"led_bezel_{lab}", 0.0032, 0.0045, 0.0010, (lx, FASCIA_Y - 0.0004, -0.040), M_CHROME, rot=FRONT_ROT, segs=28)
    cyl(f"led_{lab}", 0.0032, 0.0016, (lx, FASCIA_Y - 0.0006, -0.040), mat, rot=FRONT_ROT, segs=24, bevel=0.0004)
    text(f"led_label_{lab}", lab, 0.0050, (lx, FASCIA_Y - 0.00016, -0.053), FRONT_ROT, M_TXT_W)

# side cooling vents (louvres reach the +/-X envelope)
for sx in (-1, 1):
    xin, xmid, xout = sx * (BODY_X - 0.0002), sx * (BODY_X + 0.0010), sx * X_ENV
    box(f"side_vent_panel_{sx}", min(xin, xmid), max(xin, xmid), -0.075, 0.095, -0.060, 0.050, M_ANTH, bevel=0.0006)
    for k in range(11):
        zc = -0.054 + k * 0.0096
        box(f"side_louvre_{sx}_{k}", min(xmid, xout), max(xmid, xout), -0.070, 0.090, zc - 0.0021, zc + 0.0021, M_WHITE, bevel=0.0005)
    text(f"side_logo_{sx}", "BRUKER", 0.012, (sx * (BODY_X + 0.00015), 0.010, 0.064),
         (math.pi / 2, 0.0, sx * math.pi / 2), M_BLUE)

# rear panel & I/O
RP = BODY_YR + 0.0010
box("rear_panel", -0.185, 0.185, BODY_YR - 0.0005, RP, -0.080, 0.070, M_ANTH, bevel=0.0015)
box("iec_inlet_module", 0.115, 0.170, RP, 0.1300, -0.070, -0.025, M_BLACK, bevel=0.0012)
box("iec_inlet_socket", 0.120, 0.142, 0.1300, 0.1303, -0.062, -0.038, M_RUBBER, bevel=0.0)
for k, (dx, dz) in enumerate(((-0.006, -0.046), (0.006, -0.046), (0.0, -0.053))):
    box(f"iec_pin_{k}", 0.131 + dx - 0.0012, 0.131 + dx + 0.0012, 0.1302, 0.1305, dz - 0.002, dz + 0.002, M_CHROME, bevel=0.0)
box("mains_rocker_switch", 0.150, 0.162, 0.1290, Y_MAX, -0.059, -0.041, M_SWITCH, bevel=0.001)
box("usb_b_shell", 0.080, 0.092, RP, 0.1275, -0.050, -0.039, M_LABEL, bevel=0.0005)
box("usb_b_insert", 0.0825, 0.0895, 0.1275, 0.1278, -0.0475, -0.0415, M_BLACK, bevel=0.0)
box("rj45_shell", 0.050, 0.067, RP, 0.1280, -0.053, -0.037, M_LABEL, bevel=0.0005)
box("rj45_socket", 0.0525, 0.0645, 0.1280, 0.1283, -0.0505, -0.0395, M_BLACK, bevel=0.0)
cyl("rj45_led_g", 0.0012, 0.0006, (0.0535, 0.1283, -0.0385), M_LED_G, rot=FRONT_ROT, segs=12, bevel=0.0)
cyl("rj45_led_a", 0.0012, 0.0006, (0.0635, 0.1283, -0.0385), M_LED_A, rot=FRONT_ROT, segs=12, bevel=0.0)
cyl("bnc_trigger_body", 0.0055, 0.0060, (0.028, RP + 0.0030, -0.045), M_CHROME, rot=FRONT_ROT, segs=28)
cyl("bnc_trigger_pin", 0.0016, 0.0063, (0.028, RP + 0.00315, -0.045), M_BLACK, rot=FRONT_ROT, segs=16, bevel=0.0)
cyl("fan_backing", 0.042, 0.0006, (-0.110, RP + 0.0003, -0.005), M_BLACK, rot=FRONT_ROT, segs=64, bevel=0.0)
for k, rr in enumerate((0.010, 0.018, 0.026, 0.034, 0.041)):
    ring(f"fan_guard_ring_{k}", rr - 0.0011, rr + 0.0011, 0.0030, (-0.110, RP + 0.0015, -0.005), M_LABEL, rot=FRONT_ROT, segs=64)
for k in range(4):
    a = k * math.pi / 4
    sp = box(f"fan_guard_spoke_{k}", -0.110 - 0.041, -0.110 + 0.041, RP, RP + 0.0024, -0.006, -0.004, M_LABEL, bevel=0.0)
    sp.rotation_euler = Euler((0.0, a, 0.0), "XYZ")
cyl("fan_hub", 0.0085, 0.0030, (-0.110, RP + 0.0015, -0.005), M_ANTH, rot=FRONT_ROT, segs=40)
box("rating_label_plate", -0.040, 0.040, RP, RP + 0.0004, 0.014, 0.058, M_LABEL, bevel=0.0)
for k, (s, sz) in enumerate((("BRUKER BIOSPIN", 0.0060), ("Magnettech ESR5000", 0.0052), ("100-240V~ 50/60Hz 45 kg", 0.0040), ("Made in Germany  CE", 0.0040))):
    text(f"rating_text_{k}", s, sz, (0.0, RP + 0.00055, 0.050 - k * 0.0095), REAR_ROT, M_TXT_D)
for (lx, lab) in ((0.1425, "100-240V~"), (0.086, "USB"), (0.0585, "LAN"), (0.028, "TRIG")):
    text(f"rear_label_{lab}", lab, 0.0045, (lx, RP + 0.00016, -0.016 if lab == "100-240V~" else -0.030), REAR_ROT, M_TXT_W)
for k in range(9):
    box(f"rear_vent_slot_{k}", -0.050 + k * 0.011 - 0.003, -0.050 + k * 0.011 + 0.003, RP, RP + 0.0003, -0.070, -0.030, M_BLACK, bevel=0.0)

# ---------------------------------------------------------------------------
# DOOR: flip cover (local frame = hinge axis, closed pose extends toward -Y)
# ---------------------------------------------------------------------------
box("cover_plate", -COVER_HALF_W, COVER_HALF_W, -COVER_L, 0.0, -COVER_R, COVER_R - 0.0005, M_COVER, parent=DOOR, bevel=0.0009)
for sx in (-1, 1):
    cyl(f"cover_hinge_knuckle_{sx}", COVER_R, 0.014, (sx * (COVER_HALF_W - 0.007), 0.0, 0.0), M_CHROME, parent=DOOR,
        rot=(0.0, math.pi / 2, 0.0), segs=24, bevel=0.0002)
cyl("cover_hinge_center", COVER_R * 0.999, 2 * COVER_HALF_W - 0.028, (0.0, 0.0, 0.0), M_COVER, parent=DOOR,
    rot=(0.0, math.pi / 2, 0.0), segs=24, bevel=0.0)
INLAY_Z = COVER_R - 0.0005 + 0.00017
box("cover_grip_strip", -0.020, 0.020, -COVER_L + 0.003, -COVER_L + 0.009, COVER_R - 0.0006, COVER_R - 0.0002, M_BLACK, parent=DOOR, bevel=0.0)
for k in range(5):
    box(f"cover_grip_rib_{k}", -0.018 + k * 0.009 - 0.0008, -0.018 + k * 0.009 + 0.0008, -COVER_L + 0.0035, -COVER_L + 0.0085,
        COVER_R - 0.0004, COVER_R - 0.0001, M_LABEL, parent=DOOR, bevel=0.0)
text("cover_label", "SAMPLE", 0.0080, (0.0, -0.030, INLAY_Z), (0, 0, 0), M_TXT_W, parent=DOOR, extrude=0.00012)
ring("cover_tube_icon", 0.0030, 0.0045, 0.00024, (0.0, -0.045, INLAY_Z), M_BLUE, parent=DOOR, segs=32, bevel=0.0)
text("cover_label_sub", "4 mm QUARTZ", 0.0045, (0.0, -0.017, INLAY_Z), (0, 0, 0), M_TXT_W, parent=DOOR, extrude=0.00012)

bpy.context.view_layer.update()


def subtree(root_obj):
    out = []
    for o in scene.objects:
        p = o.parent
        while p is not None:
            if p == root_obj:
                out.append(o)
                break
            p = p.parent
    return out


# ---------------------------------------------------------------------------
# Hinge sweep clearance (1:1): door points vs static AABBs + static verts vs door slab
# ---------------------------------------------------------------------------
def gather_points(root_obj, frame_inv):
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in subtree(root_obj):
        if o.type != "MESH":
            continue
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        m = frame_inv @ ev.matrix_world
        vs = np.array([tuple(m @ v.co) for v in me.vertices])
        me.calc_loop_triangles()
        if len(me.loop_triangles):
            tri = np.array([t.vertices[:] for t in me.loop_triangles])
            a, b, c = vs[tri[:, 0]], vs[tri[:, 1]], vs[tri[:, 2]]
            pts += [vs, (a + b + c) / 3, (a + b) / 2, (b + c) / 2, (a + c) / 2]
        ev.to_mesh_clear()
    return np.vstack(pts)


DOOR.rotation_euler = Euler((0, 0, 0))
bpy.context.view_layer.update()
door_pts_local = gather_points(DOOR, DOOR.matrix_world.inverted())
static_pts = gather_points(STATIC, ROOT.matrix_world.inverted())
near = (np.abs(static_pts[:, 0]) < 0.08) & (static_pts[:, 1] > -0.06) & (static_pts[:, 1] < 0.09) & (static_pts[:, 2] > 0.07)
static_near = static_pts[near]

OBST = [  # conservative AABBs of the static solids around the pocket (x0,x1,y0,y1,z0,z1)
    (-BODY_X, -POCKET_X, BODY_YF, BODY_YR, Z_DECK0, Z_TOP),
    (POCKET_X, BODY_X, BODY_YF, BODY_YR, Z_DECK0, Z_TOP),
    (-POCKET_X, POCKET_X, BODY_YF, POCKET_Y0, Z_DECK0, Z_TOP),
    (-POCKET_X, POCKET_X, POCKET_Y1, BODY_YR, Z_DECK0, Z_TOP),
    (-POCKET_X, POCKET_X, POCKET_Y0, POCKET_Y1, Z_DECK0, Z_FLOOR),
    (PX - COLLET_R_OUT, PX + COLLET_R_OUT, PY - COLLET_R_OUT, PY + COLLET_R_OUT, Z_DECK0, Z_PORT),
    (-POCKET_X, -POCKET_X + BOSS_WIDTH, HINGE_Y - 0.004, POCKET_Y1, Z_FLOOR, Z_FLOOR + 0.0012),
    (POCKET_X - BOSS_WIDTH, POCKET_X, HINGE_Y - 0.004, POCKET_Y1, Z_FLOOR, Z_FLOOR + 0.0012),
]


def sd_box(p, b):
    lo = np.array([b[0], b[2], b[4]]); hi = np.array([b[1], b[3], b[5]])
    c, h = (lo + hi) / 2, (hi - lo) / 2
    q = np.abs(p - c) - h
    return np.linalg.norm(np.maximum(q, 0), axis=1) + np.minimum(q.max(axis=1), 0)


def rot_open(theta):  # rotation about -X by theta
    return np.array(Matrix.Rotation(-theta, 3, "X"))


dmin_l, dmax_l = door_pts_local.min(0), door_pts_local.max(0)
door_box_local = (dmin_l[0], dmax_l[0], dmin_l[1], dmax_l[1], dmin_l[2], dmax_l[2])
min_clear = 1e9
theta_at_min = 0.0
origin = np.array(DOOR_ORIGIN_1TO1)
for theta in np.linspace(HINGE_RANGE[0], HINGE_RANGE[1], 201):
    R = rot_open(theta)
    pw = door_pts_local @ R.T + origin
    d1 = min(sd_box(pw, b).min() for b in OBST)
    sl = (static_near - origin) @ R          # inverse rotation into door frame
    d2 = sd_box(sl, door_box_local).min()
    d = min(d1, d2)
    if d < min_clear:
        min_clear, theta_at_min = d, theta
print(f"[CLEARANCE] hinge sweep 0..{math.degrees(HINGE_RANGE[1]):.1f} deg: min clearance = {min_clear*1000:.3f} mm (1:1) at {math.degrees(theta_at_min):.1f} deg")
assert min_clear > 0.0008, f"Cover clips static body: {min_clear*1000:.3f} mm"

# Port unobstructed from +Z when open
R = rot_open(HINGE_RANGE[1])
pw_open = door_pts_local @ R.T + origin
col_r = np.hypot(pw_open[:, 0] - PX, pw_open[:, 1] - PY)
port_column_clear = float(col_r.min())
assert port_column_clear > COLLET_R_OUT, f"open cover obstructs the port column ({port_column_clear})"
print(f"[PORT] open-cover min horizontal distance from port axis = {port_column_clear*1000:.2f} mm")

# ---------------------------------------------------------------------------
# GLB export (closed pose, instrument only)
# ---------------------------------------------------------------------------
DOOR.rotation_euler = Euler((0, 0, 0))
bpy.context.view_layer.update()
bpy.ops.object.select_all(action="DESELECT")
for o in [ROOT, STATIC, DOOR] + subtree(ROOT):
    o.select_set(True)
glb_path = GEOM_DIR / "bruker_esr5000_epr.glb"
bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=True,
                          export_apply=True, export_extras=True, export_yup=True)
glb_kb = glb_path.stat().st_size / 1024
print(f"[EXPORT] GLB {glb_path} {glb_kb:.1f} KB")
assert glb_kb < 4096


# ---------------------------------------------------------------------------
# MuJoCo OBJ export
# ---------------------------------------------------------------------------
def export_objs(sub_root, prefix, origin_shift):
    dg = bpy.context.evaluated_depsgraph_get()
    inv_root = ROOT.matrix_world.inverted()
    buckets: dict[str, dict] = {}
    for obj in subtree(sub_root):
        if obj.type != "MESH":
            continue
        ev = obj.evaluated_get(dg)
        me = ev.to_mesh()
        if me is None or not len(me.vertices):
            ev.to_mesh_clear()
            continue
        me.calc_loop_triangles()
        lm = inv_root @ ev.matrix_world
        nm = lm.to_3x3().inverted_safe().transposed()
        vs = [((lm @ v.co) - origin_shift) * NORM_SCALE for v in me.vertices]
        mats = me.materials
        for tri in me.loop_triangles:
            v0, v1, v2 = (vs[i] for i in tri.vertices)
            cr = (v1 - v0).cross(v2 - v0)
            if cr.length < 1e-14:
                continue
            mi = tri.material_index
            mname = mats[mi].name if mats and mi < len(mats) and mats[mi] else "esr_housing_white"
            b = buckets.setdefault(mname, {"v": [], "n": [], "map": {}, "f": []})
            fn = cr.normalized()
            smooth = me.polygons[tri.polygon_index].use_smooth
            idx = []
            for k, vi in enumerate(tri.vertices):
                p = vs[vi]
                if smooth:
                    n = nm @ Vector(me.corner_normals[tri.loops[k]].vector) if hasattr(me, "corner_normals") else nm @ me.vertices[vi].normal
                    n = n.normalized() if n.length > 1e-9 else fn
                else:
                    n = fn
                key = (round(p.x, 6), round(p.y, 6), round(p.z, 6), round(n.x, 3), round(n.y, 3), round(n.z, 3))
                j = b["map"].get(key)
                if j is None:
                    b["v"].append((p.x, p.y, p.z)); b["n"].append((n.x, n.y, n.z))
                    j = len(b["v"]); b["map"][key] = j
                idx.append(j)
            b["f"].append(idx)
        ev.to_mesh_clear()
    for old in MUJOCO_DIR.glob(f"{prefix}_m*.obj"):
        old.unlink()
    entries, bmin, bmax = [], np.full(3, 1e9), np.full(3, -1e9)
    for i, mname in enumerate(sorted(buckets)):
        b = buckets[mname]
        fn_ = f"{prefix}_m{i:02d}.obj"
        V = np.array(b["v"])
        bmin, bmax = np.minimum(bmin, V.min(0)), np.maximum(bmax, V.max(0))
        lines = [f"# Bruker Magnettech ESR5000 normalized Z-up {prefix} submesh ({mname})", f"o {prefix}_m{i:02d}"]
        lines += [f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in b["v"]]
        lines += [f"vn {x:.5f} {y:.5f} {z:.5f}" for x, y, z in b["n"]]
        lines += [f"f {a}//{a} {c}//{c} {d}//{d}" for a, c, d in b["f"]]
        (MUJOCO_DIR / fn_).write_text("\n".join(lines) + "\n", encoding="utf-8")
        spec = MATERIAL_SPECS.get(mname, {"rgba": [0.9, 0.9, 0.9, 1.0], "specular": 0.4, "shininess": 0.6})
        entries.append({"obj": f"{DEVICE}/{fn_}", "material": mname, **spec, "tris": len(b["f"])})
    return entries, bmin, bmax


static_subs, s_min, s_max = export_objs(STATIC, "static", Vector((0, 0, 0)))
door_subs, d_min, d_max = export_objs(DOOR, "door", DOOR_ORIGIN_1TO1)
door_orig_n = np.array(DOOR_ORIGIN_1TO1) * NORM_SCALE
c_min = np.minimum(s_min, d_min + door_orig_n)
c_max = np.maximum(s_max, d_max + door_orig_n)
for ax in range(3):
    ds = abs((s_max[ax] - s_min[ax]) - NORM_SIZE[ax]) * 1000
    dc = abs((c_max[ax] - c_min[ax]) - NORM_SIZE[ax]) * 1000
    print(f"[BOUNDS] axis {'XYZ'[ax]}: static drift {ds:.4f} mm, combined drift {dc:.4f} mm")
    assert ds < 0.0015 and dc < 0.0015, "mesh bounds drift"
    assert abs(c_min[ax] + NORM_SIZE[ax] / 2) < 1.5e-6 and abs(c_max[ax] - NORM_SIZE[ax] / 2) < 1.5e-6, f"not centred on {ax}"
Z_BOT_N = round(-0.5 * NORM_SIZE[2], 6)


def sp(v):
    return [round(float(c) * NORM_SCALE, 6) for c in v]


def nbox(name, x0, x1, y0, y1, z0, z1, z1_exact=None):
    nx0, nx1, ny0, ny1 = (round(c * NORM_SCALE, 6) for c in (x0, x1, y0, y1))
    nz0 = round(z0 * NORM_SCALE, 6)
    nz1 = z1_exact if z1_exact is not None else round(z1 * NORM_SCALE, 6)
    pz = round(0.5 * (nz0 + nz1), 6)
    return {"name": name, "pos": [round(0.5 * (nx0 + nx1), 6), round(0.5 * (ny0 + ny1), 6), pz],
            "half_size": [round(0.5 * (nx1 - nx0), 6), round(0.5 * (ny1 - ny0), 6), round(nz1 - pz, 6)]}


port_n = sp(SAMPLE_PORT_1TO1)
# Four staggered walls avoid the 5 mm minimum collider half-size clamp.
r, h = GUIDE_R_IN, PORT_BLOCK_HALF
assert h - r >= 0.010 and r > 0.002
guide = [
    nbox("guide_left", PX-h, PX-r, PY-h, PY+r, ZC, Z_PORT),
    nbox("guide_rear", PX-h, PX+r, PY+r, PY+h, ZC, Z_PORT),
    nbox("guide_right", PX+r, PX+h, PY-r, PY+h, ZC, Z_PORT),
    nbox("guide_front", PX-r, PX+h, PY-h, PY-r, ZC, Z_PORT),
]

colliders = [
    nbox("chassis_lower_magnet_block", -X_ENV, X_ENV, BODY_YF, BODY_YR, Z_BOT, ZC),
    *guide,
    nbox("upper_deck_left", -X_ENV, -POCKET_X, BODY_YF, BODY_YR, ZC, Z_TOP),
    nbox("upper_deck_right", POCKET_X, X_ENV, BODY_YF, BODY_YR, ZC, Z_TOP),
    nbox("upper_deck_front_of_port", -POCKET_X, POCKET_X, BODY_YF, POCKET_Y0, ZC, Z_TOP),
    nbox("upper_deck_rear_of_port", -POCKET_X, POCKET_X, POCKET_Y1, BODY_YR, ZC, Z_TOP),
]
for i in range(len(colliders)):
    for j in range(i + 1, len(colliders)):
        a, b = colliders[i], colliders[j]
        ov = [min(a["pos"][k] + a["half_size"][k], b["pos"][k] + b["half_size"][k]) - max(a["pos"][k] - a["half_size"][k], b["pos"][k] - b["half_size"][k]) for k in range(3)]
        assert min(ov) <= 1e-6, f"collider overlap {a['name']} / {b['name']}"

btn_x = sorted(v.x for v in BUTTONS_1TO1.values())
btn_pitch_mm = min(btn_x[i + 1] - btn_x[i] for i in range(3)) * 1000
assert btn_pitch_mm >= 40.0
assert BODY_YF - Y_MIN >= 0.009

art = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": DEVICE,
    "commercial_model": "Bruker Magnettech ESR5000 Benchtop X-band CW EPR/ESR Spectrometer (permanent magnet, top-loading 4 mm quartz tube collet port)",
    "manual_source": "assets/bruker_esr5000_epr_v1/equipment_research.json",
    "coordinate_frame": f"Right-handed Z-up, front facing -Y, rubber feet flush at z = {Z_BOT_N:.6f} m",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "real_mass_kg": 45.0,
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 8),
    "uniform_scale_factor": round(NORM_SCALE, 8),
    "normalized_size_m": [round(x, 6) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": Z_BOT_N,
    "actual_mesh_bounds_local_m": {"min": [round(float(c), 6) for c in c_min], "max": [round(float(c), 6) for c in c_max],
                                   "note": "Uniform 0.9x of 397 x 262 x 192 mm Bruker ESR5000; 0.000 mm mesh-bounds drift."},
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "name": "sample_port_flip_cover",
        "entry_side": "top",
        "joint_axis": [-1.0, 0.0, 0.0],
        "joint_range": list(HINGE_RANGE),
        "origin_local_m": sp(DOOR_ORIGIN_1TO1),
        "handle_closed_local_m": sp(HANDLE_CLOSED_1TO1),
        "door_bounds_closed_local_m": {"min": [round(float(door_orig_n[i] + d_min[i]), 6) for i in range(3)],
                                       "max": [round(float(door_orig_n[i] + d_max[i]), 6) for i in range(3)]},
        "sweep_min_clearance_1to1_mm": round(min_clear * 1000, 3),
        "sweep_min_clearance_norm_mm": round(min_clear * 1000 * NORM_SCALE, 3),
        "open_port_axis_clearance_norm_mm": round(port_column_clear * 1000 * NORM_SCALE, 2),
        "submeshes": door_subs,
    },
    "sample_port_local_m": port_n,
    "insertion_test": {"tube_od_mm": 4, "bore_diameter_mm": 4.4, "depth_mm": 50,
                       "basis": "reconstructed test fixture, not manufacturer tolerances"},
    "controls_basis": "Illustrative front controls, not verified manufacturer controls",
    "sample_port_note": "Top of chrome collet / PTFE guide for 4 mm OD quartz EPR tubes on the magnet-gap axis; tube inserted along -Z.",
    "sample_insertion_axis": [0.0, 0.0, -1.0],
    "sample_holder_size_local_m": sp((2 * PORT_BLOCK_HALF, 2 * PORT_BLOCK_HALF, PORT_BLOCK_DEPTH)),
    "buttons_local_m": {k: sp(v) for k, v in BUTTONS_1TO1.items()},
    "button_pitch_1to1_mm": round(btn_pitch_mm, 2),
    "button_proud_1to1_mm": round((BODY_YF - Y_MIN) * 1000, 2),
    "display_local_m": {"center": sp((-0.095, FASCIA_Y - 0.0016, 0.032)), "size": sp((0.140, 0.0, 0.062))},
    "collision_boxes_local": colliders,
}
(MUJOCO_DIR / "articulation.json").write_text(json.dumps(art, indent=2) + "\n", encoding="utf-8")
static_tris = sum(s["tris"] for s in static_subs)
door_tris = sum(s["tris"] for s in door_subs)
print(f"[EXPORT] static {len(static_subs)} objs / {static_tris} tris | door {len(door_subs)} objs / {door_tris} tris")

# ---------------------------------------------------------------------------
# Studio, .blend, renders
# ---------------------------------------------------------------------------
floor_mat = make_material("studio_floor", (0.17, 0.21, 0.27), roughness=0.65)
box("StudioFloor", -30, 30, -30, 30, Z_BOT - 0.02, Z_BOT, floor_mat, parent=None, bevel=0.0)

# render-only quartz EPR tube (not exported)
glass = bpy.data.materials.new("render_quartz_tube")
glass.use_nodes = True
gb = glass.node_tree.nodes["Principled BSDF"]
gb.inputs["Base Color"].default_value = (0.95, 0.97, 1.0, 1)
gb.inputs["Roughness"].default_value = 0.02
gb.inputs["Transmission Weight"].default_value = 1.0
gb.inputs["IOR"].default_value = 1.46
tube = cyl("RENDER_quartz_tube", 0.002, 0.16, (PX, PY, Z_PORT + 0.03), glass, parent=None, segs=24, bevel=0.0)
cap = cyl("RENDER_tube_cap", 0.0026, 0.010, (PX, PY, Z_PORT + 0.115), M_BTN["STOP"], parent=None, segs=24)
sample_fill = cyl("RENDER_sample_powder", 0.0017, 0.012, (PX, PY, Z_PORT - 0.03), M_LED_A, parent=None, segs=16, bevel=0.0)
RENDER_PROPS = [tube, cap, sample_fill]


def show_props(flag):
    for o in RENDER_PROPS:
        o.hide_render = not flag


def area(name, pos, tgt, energy, size):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy
    ld.size = size
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = Vector(pos)
    lo.rotation_euler = (Vector(tgt) - lo.location).to_track_quat("-Z", "Y").to_euler()


area("Key", (-0.9, -0.9, 1.0), (0, 0, 0), 110, 1.2)
area("Rim", (1.1, -0.2, 0.7), (0, 0, 0), 80, 0.8)
area("Back", (-0.2, 1.3, 0.9), (0, 0, 0), 85, 1.2)
area("Fill", (0.0, -1.2, 0.1), (0, -0.1, 0), 30, 0.9)
area("Top", (0.0, 0.0, 1.2), (0, 0, 0), 40, 0.6)

cam_d = bpy.data.cameras.new("Cam")
cam_d.sensor_width = 36
cam_d.clip_start = 0.01
cam = bpy.data.objects.new("Cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam


def render(path, pos, tgt, lens, theta):
    DOOR.rotation_euler = Euler((-theta, 0, 0))
    cam_d.lens = lens
    cam.location = Vector(pos)
    cam.rotation_euler = (Vector(tgt) - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print(f"[RENDER] {path}")


show_props(False)
DOOR.rotation_euler = Euler((0, 0, 0))
cam.location = Vector((0.42, -0.85, 0.42))
cam.rotation_euler = (Vector((0, 0, -0.005)) - cam.location).to_track_quat("-Z", "Y").to_euler()
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "bruker_esr5000_epr.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)

render(EVIDENCE_DIR / "hero_closed.png", (0.42, -0.85, 0.42), (0, 0, -0.005), 50, 0.0)
render(EVIDENCE_DIR / "hero_open.png", (0.42, -0.85, 0.42), (0, 0, -0.005), 50, HINGE_RANGE[1])
show_props(True)
render(EVIDENCE_DIR / "sample_port_closeup.png", (0.13, -0.20, 0.30), (0.0, 0.015, 0.095), 50, HINGE_RANGE[1])
show_props(False)
render(EVIDENCE_DIR / "rear_io.png", (-0.38, 0.78, 0.26), (0.0, 0.05, -0.01), 50, 0.0)

print(f"ESR5000_BUILD_COMPLETE static_tris={static_tris} door_tris={door_tris} glb_kb={glb_kb:.1f} "
      f"min_clear_mm={min_clear*1000:.3f} port={port_n}")
