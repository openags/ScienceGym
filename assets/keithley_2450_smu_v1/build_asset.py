"""Keithley 2450 only. Millimetre specifications converted to native metres.
Bare instrument and removable hardware envelopes follow 1KW-60904-01.
Key and jack locations are photo estimates. The display is static.
"""
from __future__ import annotations

import json
import math
import struct
import zlib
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
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "sourcemeter_smu"

for d in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    d.mkdir(parents=True, exist_ok=True)

# Datasheet dimensions include protruding controls/connectors. Panel positions
# follow the modeled outermost navigation wheel and rear triax contact.
BARE_SIZE = (.213, .403, .088)
FULL_SIZE = (.255, .425, .106)
Z_BOTTOM = -FULL_SIZE[2] / 2
SMU_W = .226  # estimated rubber surround width from photograph
FACE_Y = -BARE_SIZE[1]/2 + .0116
REAR_Y = BARE_SIZE[1]/2 - .0138
# Move the original local panel drawing origin to the unit's geometric centre.
SMU_X = -.0761
PANEL_Z = .02015
OFFSET = Vector((-SMU_X, 0., -PANEL_Z))

# Estimated front centres (metres) projected from the 2450 datasheet photograph,
# page 1. These are visual/contact targets, not calibrated travel or switch force.
KEYS = {
    "HOME": (-.164, .051), "MENU": (-.164, .0415),
    "QUICKSET": (-.164, .032), "HELP": (-.164, .0225),
    "ENTER": (-.031, .0175), "EXIT": (-.031, .008),
    "FUNCTION": (-.031, -.0015), "TRIGGER": (-.031, -.011),
    "OUTPUT": (-.0025, .049),
}
BUTTONS_1TO1 = {name: Vector((x, FACE_Y-.005, z)) for name, (x,z) in KEYS.items()}
BUTTONS_1TO1.update({
    "POWER": Vector((-.164, FACE_Y-.005, -.011)),
    "TERMINALS": Vector((-.008, FACE_Y-.005, -.011)),
})
JACK_CENTRES = {
    "sense_hi": (-.008, .026), "force_hi": (.0105, .026),
    "sense_lo": (-.008, .0075), "force_lo": (.0105, .0075),
}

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
scene.cycles.samples = 16
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.014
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
scene.view_settings.exposure = -0.68

world = bpy.data.worlds.new("BrightStudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.82, 0.85, 0.90, 1.0)
bg.inputs[1].default_value = 0.54


# ---------------------------------------------------------------------------
# Material System (Cycles PBR + Zero-TIR Acrylic + MuJoCo Export Specs)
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
    noise_scale: float = 280.0,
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
        bsdf.inputs["Coat Roughness"].default_value = 0.08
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
        "specular": round(min(0.94, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.95, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


def make_clear_acrylic(
    name: str,
    tint_rgb: tuple[float, float, float] = (0.92, 0.96, 0.99),
    mujoco_rgba: tuple[float, float, float, float] = (0.80, 0.90, 0.96, 0.26),
) -> bpy.types.Material:
    """Zero-TIR clear optical acrylic inspection window material."""
    mat = bpy.data.materials.new(name=name)
    if mat.node_tree is None:
        mat.use_nodes = True
    mat.diffuse_color = (*tint_rgb, mujoco_rgba[3])
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    transp.inputs["Color"].default_value = (*tint_rgb, 1.0)
    glossy = nt.nodes.new("ShaderNodeBsdfGlossy")
    glossy.inputs["Color"].default_value = (0.97, 0.99, 1.0, 1.0)
    glossy.inputs["Roughness"].default_value = 0.025

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.45
    pow_n = nt.nodes.new("ShaderNodeMath")
    pow_n.operation = "POWER"
    pow_n.inputs[1].default_value = 2.0
    mul_g = nt.nodes.new("ShaderNodeMath")
    mul_g.operation = "MULTIPLY"
    mul_g.inputs[1].default_value = 0.36
    add_b = nt.nodes.new("ShaderNodeMath")
    add_b.operation = "ADD"
    add_b.inputs[1].default_value = 0.06
    sub_bf = nt.nodes.new("ShaderNodeMath")
    sub_bf.operation = "SUBTRACT"
    sub_bf.inputs[0].default_value = 1.0
    gate = nt.nodes.new("ShaderNodeMath")
    gate.operation = "MULTIPLY"
    gate.use_clamp = True

    nt.links.new(lw.outputs["Facing"], pow_n.inputs[0])
    nt.links.new(pow_n.outputs["Value"], mul_g.inputs[0])
    nt.links.new(mul_g.outputs["Value"], add_b.inputs[0])
    nt.links.new(geom.outputs["Backfacing"], sub_bf.inputs[1])
    nt.links.new(add_b.outputs["Value"], gate.inputs[0])
    nt.links.new(sub_bf.outputs["Value"], gate.inputs[1])
    nt.links.new(gate.outputs["Value"], mix.inputs["Fac"])
    nt.links.new(transp.outputs["BSDF"], mix.inputs[1])
    nt.links.new(glossy.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])

    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in mujoco_rgba],
        "specular": 0.92,
        "shininess": 0.95,
    }
    return mat


# ---------------------------------------------------------------------------
# Procedural High-DPI Keithley 2450 Capacitive Touchscreen UI Texture
# ---------------------------------------------------------------------------
def _write_rgba_png(path: Path, rgba_bottom_up: np.ndarray) -> None:
    h, w, _ = rgba_bottom_up.shape
    u8 = np.clip(np.round(rgba_bottom_up[::-1] * 255.0), 0, 255).astype(np.uint8)
    raw = b"".join(b"\x00" + u8[y].tobytes() for y in range(h))

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b"")
    path.write_bytes(png_bytes)


# Clean crisp vector stroke font (normalized cell x in [0,1], y in [0,1] bottom-to-top)
_STROKE_FONT: dict[str, list[list[tuple[float, float]]]] = {
    "0": [[(0.15, 0.05), (0.85, 0.05), (0.95, 0.2), (0.95, 0.8), (0.85, 0.95), (0.15, 0.95), (0.05, 0.8), (0.05, 0.2), (0.15, 0.05)], [(0.2, 0.2), (0.8, 0.8)]],
    "1": [[(0.25, 0.78), (0.55, 0.95), (0.55, 0.05)], [(0.22, 0.05), (0.85, 0.05)]],
    "2": [[(0.08, 0.78), (0.25, 0.95), (0.78, 0.95), (0.92, 0.78), (0.92, 0.60), (0.08, 0.05), (0.94, 0.05)]],
    "3": [[(0.10, 0.84), (0.25, 0.95), (0.78, 0.95), (0.92, 0.78), (0.78, 0.52), (0.38, 0.52)], [(0.78, 0.52), (0.94, 0.30), (0.78, 0.05), (0.22, 0.05), (0.08, 0.18)]],
    "4": [[(0.76, 0.05), (0.76, 0.95), (0.08, 0.34), (0.95, 0.34)]],
    "5": [[(0.90, 0.95), (0.14, 0.95), (0.10, 0.54), (0.74, 0.54), (0.92, 0.38), (0.92, 0.20), (0.76, 0.05), (0.18, 0.05), (0.08, 0.16)]],
    "6": [[(0.86, 0.86), (0.72, 0.95), (0.25, 0.95), (0.08, 0.72), (0.08, 0.22), (0.25, 0.05), (0.76, 0.05), (0.92, 0.22), (0.92, 0.42), (0.76, 0.56), (0.10, 0.56)]],
    "7": [[(0.08, 0.95), (0.94, 0.95), (0.36, 0.05)]],
    "8": [[(0.24, 0.52), (0.10, 0.66), (0.10, 0.82), (0.26, 0.95), (0.74, 0.95), (0.90, 0.82), (0.90, 0.66), (0.76, 0.52), (0.24, 0.52), (0.08, 0.36), (0.08, 0.20), (0.24, 0.05), (0.76, 0.05), (0.92, 0.20), (0.92, 0.36), (0.76, 0.52)]],
    "9": [[(0.14, 0.14), (0.28, 0.05), (0.75, 0.05), (0.92, 0.28), (0.92, 0.78), (0.75, 0.95), (0.24, 0.95), (0.08, 0.78), (0.08, 0.58), (0.24, 0.44), (0.90, 0.44)]],
    "+": [[(0.50, 0.20), (0.50, 0.80)], [(0.15, 0.50), (0.85, 0.50)]],
    "-": [[(0.15, 0.50), (0.85, 0.50)]],
    ".": [[(0.42, 0.06), (0.58, 0.06), (0.58, 0.16), (0.42, 0.16), (0.42, 0.06)]],
    "/": [[(0.14, 0.05), (0.86, 0.95)]],
    ":": [[(0.44, 0.72), (0.56, 0.72)], [(0.44, 0.22), (0.56, 0.22)]],
    "=": [[(0.14, 0.62), (0.86, 0.62)], [(0.14, 0.36), (0.86, 0.36)]],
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
    "X": [[(0.10, 0.95), (0.90, 0.05)], [(0.90, 0.95), (0.10, 0.05)]],
    "Y": [[(0.08, 0.95), (0.50, 0.48), (0.92, 0.95)], [(0.50, 0.48), (0.50, 0.05)]],
    "Z": [[(0.08, 0.95), (0.92, 0.95), (0.08, 0.05), (0.92, 0.05)]],
    "m": [[(0.06, 0.05), (0.06, 0.66)], [(0.06, 0.54), (0.22, 0.66), (0.42, 0.66), (0.50, 0.54), (0.50, 0.05)], [(0.50, 0.54), (0.64, 0.66), (0.84, 0.66), (0.94, 0.54), (0.94, 0.05)]],
    "Ω": [[(0.06, 0.08), (0.34, 0.08), (0.34, 0.20), (0.14, 0.40), (0.14, 0.72), (0.34, 0.92), (0.66, 0.92), (0.86, 0.72), (0.86, 0.40), (0.66, 0.20), (0.66, 0.08), (0.94, 0.08)]],
}


def generate_keithley_2450_touchscreen_material(name: str = "keithley_2450_touchscreen_ui") -> bpy.types.Material:
    """Illustrative home screen with no measured data or enabled output."""
    W, H = 1024, 576
    xs = np.arange(W, dtype=np.float32)[None, :] + 0.5
    ys = np.arange(H, dtype=np.float32)[:, None] + 0.5  # 0=bottom, H=top

    img = np.zeros((H, W, 4), dtype=np.float32)
    img[:, :, 3] = 1.0

    def _col(r: float, g: float, b: float) -> np.ndarray:
        return np.array([r, g, b], dtype=np.float32)

    def _fill_rrect(x0: float, y0: float, x1: float, y1: float, rad: float, col: np.ndarray, alpha: float = 1.0) -> None:
        cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
        hx = max(1.0, 0.5 * (x1 - x0) - rad)
        hy = max(1.0, 0.5 * (y1 - y0) - rad)
        qx = np.abs(xs - cx) - hx
        qy = np.abs(ys - cy) - hy
        dist = np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2) + np.minimum(np.maximum(qx, qy), 0.0) - rad
        cov = np.clip(0.5 - dist * 0.85, 0.0, 1.0) * alpha
        img[:, :, :3] = img[:, :, :3] * (1.0 - cov[:, :, None]) + col[None, None, :] * cov[:, :, None]

    def _fill_circle(cx: float, cy: float, r: float, col: np.ndarray, alpha: float = 1.0) -> None:
        dist = np.sqrt((xs - cx) ** 2 + (ys - cy) ** 2) - r
        cov = np.clip(0.5 - dist * 0.85, 0.0, 1.0) * alpha
        img[:, :, :3] = img[:, :, :3] * (1.0 - cov[:, :, None]) + col[None, None, :] * cov[:, :, None]

    def _stroke_polyline(pts: np.ndarray, thick: float, col: np.ndarray, alpha: float = 1.0, glow_r: float = 0.0) -> None:
        x_min = max(0, int(np.floor(pts[:, 0].min() - thick - glow_r - 4)))
        x_max = min(W, int(np.ceil(pts[:, 0].max() + thick + glow_r + 4)))
        y_min = max(0, int(np.floor(pts[:, 1].min() - thick - glow_r - 4)))
        y_max = min(H, int(np.ceil(pts[:, 1].max() + thick + glow_r + 4)))
        if x_min >= x_max or y_min >= y_max:
            return
        sub_x = xs[:, x_min:x_max]
        sub_y = ys[y_min:y_max, :]
        d2_min = np.full((y_max - y_min, x_max - x_min), 1e12, dtype=np.float32)
        for i in range(len(pts) - 1):
            ax, ay = float(pts[i, 0]), float(pts[i, 1])
            bx, by = float(pts[i + 1, 0]), float(pts[i + 1, 1])
            dx, dy = bx - ax, by - ay
            len2 = dx * dx + dy * dy + 1e-8
            t = np.clip(((sub_x - ax) * dx + (sub_y - ay) * dy) / len2, 0.0, 1.0)
            px = ax + t * dx
            py = ay + t * dy
            d2 = (sub_x - px) ** 2 + (sub_y - py) ** 2
            d2_min = np.minimum(d2_min, d2)
        d = np.sqrt(d2_min)
        if glow_r > 0.0:
            glow = np.exp(-0.5 * (d / glow_r) ** 2) * 0.36 * alpha
            img[y_min:y_max, x_min:x_max, :3] = np.clip(
                img[y_min:y_max, x_min:x_max, :3] + col[None, None, :] * glow[:, :, None],
                0.0,
                1.0,
            )
        cov = np.clip(0.5 - (d - thick * 0.5) * 0.9, 0.0, 1.0) * alpha
        img[y_min:y_max, x_min:x_max, :3] = (
            img[y_min:y_max, x_min:x_max, :3] * (1.0 - cov[:, :, None]) + col[None, None, :] * cov[:, :, None]
        )

    def _draw_text(text: str, x0: float, y0: float, char_w: float, char_h: float, thick: float, col: np.ndarray, tracking: float = 1.32, glow_r: float = 0.0) -> None:
        cur_x = x0
        for ch in text:
            if ch == " ":
                cur_x += char_w * 0.72
                continue
            glyph = _STROKE_FONT.get(ch) or _STROKE_FONT.get(ch.upper())
            if glyph:
                for stroke in glyph:
                    arr = np.array([[cur_x + px * char_w, y0 + py * char_h] for px, py in stroke], dtype=np.float32)
                    _stroke_polyline(arr, thick=thick, col=col, alpha=1.0, glow_r=glow_r)
            cur_x += char_w * tracking

    # 1. Deep charcoal-navy capacitive touchscreen background
    t_v = ys / float(H)
    img[:, :, 0] = 0.018 + 0.010 * t_v
    img[:, :, 1] = 0.028 + 0.018 * t_v
    img[:, :, 2] = 0.048 + 0.028 * t_v

    # Home-screen hierarchy follows the product photo, with blank readings.
    white, green, cyan = _col(.85,.88,.92), _col(.36,.97,.28), _col(.11,.77,1.)
    _draw_text("LOCAL     DEFBUFFER1     NO SCRIPT     CONT", 20, 536, 15, 21, 2.7, white)
    for y in (522, 266):
        _fill_rrect(0, y, W, y+2, 0, _col(.34,.36,.42))
    _draw_text("MEASURE CURRENT 4-WIRE", 20, 481, 17, 25, 3, green)
    _draw_text("------- A", 20, 356, 81, 97, 8, green)
    _draw_text("RANGE   AUTO", 20, 289, 16, 26, 2.8, white)
    for i in range(5):
        _fill_circle(458+i*25, 268, 5, white if not i else _col(.32,.35,.44))
    _draw_text("SOURCE VOLTAGE", 20, 219, 17, 25, 3, cyan)
    _draw_text("------- V", 20, 96, 81, 97, 8, cyan)
    _draw_text("RANGE   AUTO            OUTPUT OFF", 20, 24, 17, 26, 3, white)

    tmp_png = GEOM_DIR / "_tmp_keithley_2450_ui.png"
    _write_rgba_png(tmp_png, img)
    bimg = bpy.data.images.load(str(tmp_png))
    bimg.name = "keithley_2450_tft_ui"
    bimg.colorspace_settings.name = "sRGB"
    bimg.pack()
    try:
        tmp_png.unlink()
    except OSError:
        pass

    mat = bpy.data.materials.new(name=name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = bimg
    tex.interpolation = "Linear"

    bsdf.inputs["Base Color"].default_value = (0.006, 0.008, 0.014, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.14
    bsdf.inputs["Metallic"].default_value = 0.0
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.22
    if "Emission Color" in bsdf.inputs:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 2.15
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.28
        bsdf.inputs["Coat Roughness"].default_value = 0.06

    MATERIAL_SPECS[name] = {
        "rgba": [0.06, 0.22, 0.38, 1.0],
        "specular": 0.84,
        "shininess": 0.90,
    }
    return mat


# ---------------------------------------------------------------------------
# Front-panel and chassis material palette
# ---------------------------------------------------------------------------
MAT_ESD_BASE = make_material(
    "esd_anodized_baseplate",
    (0.095, 0.108, 0.130),
    metallic=0.76,
    roughness=0.35,
    noise_strength=0.024,
    noise_scale=340.0,
)
MAT_KELVIN_BLOCK = make_material(
    "kelvin_anodized_black",
    (0.082, 0.092, 0.110),
    metallic=0.74,
    roughness=0.32,
    coat=0.08,
    noise_strength=0.020,
    noise_scale=360.0,
)
MAT_KEITHLEY_GREY = make_material(
    "keithley_chassis_light_grey",
    (0.76, 0.785, 0.815),
    metallic=0.14,
    roughness=0.34,
    coat=0.08,
    noise_strength=0.022,
    noise_scale=420.0,
)
MAT_KEITHLEY_BUMPER = make_material(
    "keithley_bumper_charcoal",
    (0.115, 0.128, 0.148),
    metallic=0.02,
    roughness=0.58,
    noise_strength=0.030,
    noise_scale=480.0,
)
MAT_KEITHLEY_FACE = make_material(
    "keithley_faceplate_dark",
    (0.145, 0.162, 0.188),
    metallic=0.22,
    roughness=0.38,
    noise_strength=0.018,
    noise_scale=380.0,
)
MAT_KEITHLEY_BLUE = make_material(
    "tektronix_keithley_blue",
    (0.035, 0.275, 0.680),
    metallic=0.18,
    roughness=0.24,
    coat=0.34,
)
MAT_KEITHLEY_CYAN = make_material(
    "tektronix_cyan_accent",
    (0.08, 0.66, 0.94),
    metallic=0.10,
    roughness=0.22,
    coat=0.28,
    emission_srgb=(0.10, 0.72, 0.98),
    emission_strength=0.55,
)
MAT_RUBBER = make_material(
    "esd_rubber_feet",
    (0.048, 0.054, 0.062),
    metallic=0.0,
    roughness=0.82,
)
MAT_GLASS_SURROUND = make_material(
    "touchscreen_black_glass",
    (0.025, 0.030, 0.038),
    metallic=0.02,
    roughness=0.07,
    coat=0.82,
)
MAT_BRUSHED_ALUM = make_material(
    "brushed_aluminum_handle",
    (0.75, 0.78, 0.82),
    metallic=0.92,
    roughness=0.24,
    noise_strength=0.034,
    noise_scale=380.0,
    anisotropic_bump=True,
)
MAT_STAINLESS = make_material(
    "stainless_connector_steel",
    (0.78, 0.81, 0.85),
    metallic=0.96,
    roughness=0.18,
)
MAT_GOLD_BRASS = make_material(
    "gold_plated_brass_kelvin",
    (0.90, 0.72, 0.22),
    metallic=0.96,
    roughness=0.16,
    coat=0.10,
)
MAT_PTFE_WHITE = make_material(
    "ptfe_ceramic_platen_white",
    (0.90, 0.92, 0.94),
    metallic=0.0,
    roughness=0.28,
    coat=0.14,
    noise_strength=0.015,
    noise_scale=420.0,
)
MAT_PEEK_INSULATOR = make_material(
    "peek_insulator_dark",
    (0.16, 0.14, 0.12),
    metallic=0.02,
    roughness=0.34,
    coat=0.18,
)
MAT_VENT_RECESS = make_material(
    "chassis_vent_recess",
    (0.032, 0.038, 0.046),
    metallic=0.10,
    roughness=0.72,
)
MAT_HARD_KEY = make_material(
    "hard_key_elastomer",
    (0.22, 0.25, 0.29),
    metallic=0.04,
    roughness=0.40,
)
MAT_PCB_GREEN = make_material(
    "cal_pcb_emerald",
    (0.05, 0.34, 0.18),
    metallic=0.06,
    roughness=0.28,
    coat=0.30,
)
MAT_RES_TAN = make_material(
    "precision_resistor_ceramic",
    (0.84, 0.76, 0.58),
    metallic=0.0,
    roughness=0.32,
)
MAT_INTERLOCK_GREEN = make_material(
    "phoenix_interlock_green",
    (0.07, 0.56, 0.24),
    metallic=0.0,
    roughness=0.34,
)
MAT_ACRYLIC_WINDOW = make_clear_acrylic("cal_acrylic_window")

# Color-Coded 4-Wire Safety Banana Jacks & Silicone Test Leads
MAT_LEAD_RED = make_material("banana_force_hi_red", (0.84, 0.09, 0.11), metallic=0.0, roughness=0.28, coat=0.20)
MAT_LEAD_BLACK = make_material("banana_force_lo_black", (0.065, 0.072, 0.084), metallic=0.0, roughness=0.36, coat=0.12)
MAT_LEAD_WHITE = make_material("banana_sense_hi_white", (0.88, 0.90, 0.93), metallic=0.0, roughness=0.30, coat=0.18)
MAT_LEAD_GREEN = make_material("banana_sense_lo_green", (0.06, 0.58, 0.26), metallic=0.0, roughness=0.28, coat=0.20)
MAT_TRIAX_SHEATH = make_material("triax_cable_sheath", (0.085, 0.095, 0.112), metallic=0.0, roughness=0.48)

# Tactile Console Buttons & Illuminated Indicators
MAT_BTN_OUTPUT_GLOW = make_material(
    "btn_output_illuminated_blue",
    (0.10, 0.64, 0.98),
    metallic=0.02,
    roughness=0.16,
    coat=0.40,
    emission_srgb=(0.14, 0.72, 1.00),
    emission_strength=2.6,
)
MAT_LED_GREEN = make_material(
    "led_status_green",
    (0.12, 0.94, 0.44),
    roughness=0.12,
    emission_srgb=(0.14, 0.98, 0.46),
    emission_strength=5.2,
)
MAT_LED_AMBER = make_material(
    "led_status_amber",
    (1.00, 0.74, 0.12),
    roughness=0.12,
    emission_srgb=(1.00, 0.78, 0.14),
    emission_strength=5.0,
)
MAT_LED_CYAN = make_material(
    "led_status_cyan",
    (0.14, 0.80, 1.00),
    roughness=0.12,
    emission_srgb=(0.16, 0.84, 1.00),
    emission_strength=5.0,
)
MAT_WHITE_TEXT = make_material(
    "panel_silkscreen_white",
    (0.95, 0.97, 0.99),
    roughness=0.28,
    emission_srgb=(0.94, 0.96, 0.99),
    emission_strength=0.35,
)
MAT_DARK_TEXT = make_material(
    "chassis_silkscreen_charcoal",
    (0.16, 0.19, 0.24),
    roughness=0.36,
)
MAT_TOUCHSCREEN_UI = generate_keithley_2450_touchscreen_material("keithley_2450_touchscreen_ui")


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


ROOT_OBJ = make_empty("KEITHLEY_2450_SMU")
ROOT_OBJ["commercial_model"] = "Keithley 2450 SourceMeter SMU"
ROOT_OBJ["device_type"] = "sourcemeter_smu"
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


def add_box(name: str, size, pos, mat, parent, bevel: float = 0.0016, segments: int = 2, rot=None) -> bpy.types.Object:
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
    segs: int = 28,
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
        poly.use_smooth = abs(poly.normal.z) < 0.55

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0:
        b = min(bevel, min(radius, max(r2, 1e-4)) * 0.24, height * 0.24)
        if b > 1e-5:
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = 2
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(40.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_ring(name: str, r_in: float, r_out: float, height: float, pos, mat, parent, rot=None, segs: int = 28) -> bpy.types.Object:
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


def add_uv_quad_front_y(name: str, w: float, h: float, pos, mat, parent) -> bpy.types.Object:
    hw, hh = w * 0.5, h * 0.5
    verts = [(-hw, 0.0, -hh), (+hw, 0.0, -hh), (+hw, 0.0, +hh), (-hw, 0.0, +hh)]
    faces = [(0, 1, 2, 3)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for loop_idx, uv in enumerate(((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))):
        uv_layer.data[loop_idx].uv = uv
    mesh.update()
    return _bind(name, mesh, pos, mat, parent)


def add_hollow_frame_y(
    name: str,
    outer_w: float,
    outer_h: float,
    inner_w: float,
    inner_h: float,
    depth_y: float,
    pos,
    mat,
    parent,
    bevel: float = 0.0022,
    segments: int = 2,
) -> bpy.types.Object:
    """Create a seamless single-piece hollow rectangular bezel/bumper frame extruded along Y
    so all 4 outer corners are continuous molded curves with zero corner seams or notches."""
    hw_o, hh_o = outer_w * 0.5, outer_h * 0.5
    hw_i, hh_i = inner_w * 0.5, inner_h * 0.5
    hy = depth_y * 0.5
    # 8 front (-Y) verts: 0..3 outer CCW, 4..7 inner CCW; 8..15 rear (+Y) verts
    verts = [
        (-hw_o, -hy, -hh_o), (+hw_o, -hy, -hh_o), (+hw_o, -hy, +hh_o), (-hw_o, -hy, +hh_o),
        (-hw_i, -hy, -hh_i), (+hw_i, -hy, -hh_i), (+hw_i, -hy, +hh_i), (-hw_i, -hy, +hh_i),
        (-hw_o, +hy, -hh_o), (+hw_o, +hy, -hh_o), (+hw_o, +hy, +hh_o), (-hw_o, +hy, +hh_o),
        (-hw_i, +hy, -hh_i), (+hw_i, +hy, -hh_i), (+hw_i, +hy, +hh_i), (-hw_i, +hy, +hh_i),
    ]
    faces = []
    for k in range(4):
        kn = (k + 1) % 4
        # Front face (-Y)
        faces.append((k, kn, 4 + kn, 4 + k))
        # Rear face (+Y)
        faces.append((8 + kn, 8 + k, 12 + k, 12 + kn))
        # Outer perimeter
        faces.append((k, 8 + k, 8 + kn, kn))
        # Inner perimeter
        faces.append((4 + kn, 12 + kn, 12 + k, 4 + k))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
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
        mod.segments = segments
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(30.0)
        wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        wn.keep_sharp = False
    return obj


def add_label(
    name: str,
    text: str,
    pos,
    size: float,
    mat,
    parent,
    align_x: str = "CENTER",
    rot=(math.pi / 2, 0.0, 0.0),
    extrude: float = 0.00014,
) -> bpy.types.Object:
    fc = bpy.data.curves.new(name, "FONT")
    fc.body = text
    fc.size = size
    fc.extrude = extrude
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
# Front terminals and chassis
# ===========================================================================
def add_banana_jack(name: str, x: float, y_face: float, z: float, mat_col: bpy.types.Material, parent: bpy.types.Object) -> None:
    """4 mm shrouded safety banana terminal facing strictly -Y."""
    # Outer insulating hex/cylindrical shroud protruding 4.5 mm from front panel
    add_cyl(f"{name}_body", 0.0054, 0.0050, (x, y_face - 0.0022, z), mat_col, parent, rot=(math.pi / 2, 0.0, 0.0), segs=22, bevel=0.0005)
    # Recessed dark annular shroud bore
    add_cyl(f"{name}_bore", 0.0036, 0.0020, (x, y_face - 0.0040, z), MAT_VENT_RECESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=18, bevel=0.0)
    # Inner gold-plated 4 mm contact sleeve
    add_ring(f"{name}_gold", 0.0017, 0.0025, 0.0032, (x, y_face - 0.0034, z), MAT_GOLD_BRASS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=16)


def build_keithley_2450_smu(parent: bpy.types.Object) -> None:
    sx, bz = SMU_X, PANEL_Z
    sy = (FACE_Y+REAR_Y)/2
    bh = .100
    add_box("keithley_2450_grey_shell", (BARE_SIZE[0], REAR_Y-FACE_Y-.012, BARE_SIZE[2]),
            (sx, sy, bz), MAT_KEITHLEY_GREY, parent, bevel=.002, segments=3)
    for side, tag in ((-1, "l"), (1, "r")):
        for i in range(10):
            add_box(f"smu_side_vent_{tag}_{i}", (.0004, .0072, .052),
                    (sx + side * .1063, -.105+i*.0185, bz),
                    MAT_VENT_RECESS, parent, bevel=.00015)

    # Front panel, Figure 26 in 2450-901-01E and 1KW-60904-01 p.1.
    y = FACE_Y
    ry = (math.pi / 2, 0., 0.)
    add_box("smu_front_faceplate", (SMU_W-.0156, .006, bh-.0156), (sx,y+.003,bz),
            MAT_KEITHLEY_GREY, parent, bevel=.0008)
    for name, label, x, w, mat in (("brand","KEITHLEY",-.141,.021,MAT_LEAD_RED),
                                  ("model","2450 SourceMeter",-.066,.035,MAT_KEITHLEY_BLUE)):
        add_box(name+"_plaque", (w,.001,.006), (x,y-.0004,.056), mat, parent, bevel=.0002)
        add_label(name+"_legend", label, (x,y-.0011,.056), .0034, MAT_WHITE_TEXT, parent)
    add_label("brand_sub", "A Tektronix Company", (-.141,y-.0003,.0517), .00175, MAT_DARK_TEXT, parent)
    # Left USB-A socket, front power button and two vertical key banks.
    add_box("usb_rim", (.0075,.002,.0165), (-.164,y-.001,.006), MAT_STAINLESS, parent, bevel=.0008)
    add_box("usb_recess", (.006,.002,.0145), (-.164,y-.0015,.006), MAT_VENT_RECESS, parent, bevel=.0005)
    add_box("usb_tongue", (.0013,.002,.011), (-.1625,y-.0017,.006), MAT_HARD_KEY, parent, bevel=.0002)
    for key, (x,z) in KEYS.items():
        output = key == "OUTPUT"
        h = .0083 if output else .0067
        add_box("key_trim_"+key, (.0138,.002,h+.001), (x,y-.001,z), MAT_VENT_RECESS, parent, bevel=.0007)
        add_box("btn_cap_"+key, (.0127,.004,h), (x,y-.003,z),
                MAT_BRUSHED_ALUM if output else MAT_HARD_KEY, parent, bevel=.0008)
        add_label("legend_"+key, "ON/OFF" if output else key, (x,y-.00515,z),
                  .00215 if len(key)>6 else .0025, MAT_DARK_TEXT if output else MAT_WHITE_TEXT, parent)
    add_label("output_title", "OUTPUT", (-.0025,y-.0003,.056), .0026, MAT_DARK_TEXT, parent)
    for i, label in enumerate(("REMOTE","LAN","1588","INTERLOCK")):
        add_label("indicator_"+label, label, (.012,y-.0003,.057-i*.0047), .00195, MAT_DARK_TEXT, parent)
    for key, mat in (("POWER", MAT_BRUSHED_ALUM), ("TERMINALS", MAT_HARD_KEY)):
        x, _, z = BUTTONS_1TO1[key]
        add_cyl("rim_"+key, .005, .002, (x,y-.001,z), MAT_VENT_RECESS, parent, rot=ry, segs=28, bevel=.0004)
        add_cyl("btn_cap_"+key, .00445, .004, (x,y-.003,z), mat, parent, rot=ry, segs=28, bevel=.0004)
        add_label("legend_"+key, key, (x,y-.0003,z-.0067), .0023, MAT_DARK_TEXT, parent)
    add_label("term_select", "FRONT/REAR", (-.008,y-.0003,-.020), .00165, MAT_DARK_TEXT, parent)
    add_label("front_led", "F", (-.016,y-.0003,-.008), .0033, MAT_LED_GREEN, parent)
    add_label("rear_led", "R", (-.016,y-.0003,-.014), .0033, MAT_DARK_TEXT, parent)
    add_box("touchscreen_glass_bezel", (.106,.0024,.064), (-.100,y-.0008,.0165), MAT_GLASS_SURROUND, parent, bevel=.0006)
    add_uv_quad_front_y("touchscreen_active_tft", .103, .061, (-.100,y-.00215,.0165), MAT_TOUCHSCREEN_UI, parent)
    kx, kz = -.030, .044
    # Dark elastomer knurled outer knob body
    add_cyl("rotary_knob_body", 0.0102, 0.0095, (kx, FACE_Y - 0.0052, kz), MAT_KEITHLEY_BUMPER, parent, rot=(math.pi / 2, 0.0, 0.0), segs=26, bevel=0.0008)
    # 14 subtle knurl grip ribs around outer circumference
    for ki in range(14):
        ka = 2.0 * math.pi * ki / 14.0
        add_box(
            f"rotary_knurl_{ki}",
            (0.0011, 0.0072, 0.0011),
            (kx + 0.0101 * math.cos(ka), FACE_Y - 0.0052, kz + 0.0101 * math.sin(ka)),
            MAT_RUBBER,
            parent,
            bevel=0.0,
            rot=(0.0, ka, 0.0),
        )
    # Satin brushed-aluminum rotary center cap + tactile finger recess
    add_cyl("rotary_knob_cap", 0.0074, 0.0020, (kx, FACE_Y - 0.0102, kz), MAT_BRUSHED_ALUM, parent, rot=(math.pi / 2, 0.0, 0.0), segs=24, bevel=0.0005)
    add_cyl("rotary_knob_dimple", 0.0018, 0.0012, (kx + 0.0036, FACE_Y - 0.0110, kz + 0.0020), MAT_KEITHLEY_FACE, parent, rot=(math.pi / 2, 0.0, 0.0), segs=14, bevel=0.0002)

    # Red high pair, black low pair. Green jack is chassis, not a guard.
    for key,(x,z) in JACK_CENTRES.items():
        high = key.endswith("hi")
        add_banana_jack("jack_"+key, x, y, z, MAT_LEAD_RED if high else MAT_LEAD_BLACK, parent)
        add_label("label_"+key,key.replace("_"," ").upper(),(x,y-.0003,z+(.0087 if high else -.0087)),
                  .0024, MAT_DARK_TEXT, parent)
    add_banana_jack("jack_chassis", .0105, y, -.011, MAT_LEAD_GREEN, parent)
    add_label("label_chassis","CHASSIS",(.0105,y-.0003,-.019),.0022,MAT_DARK_TEXT,parent)

    add_box("smu_rear_panel", (SMU_W - 0.0156, 0.0060, bh - 0.0156), (sx, REAR_Y - 0.0030, bz), MAT_KEITHLEY_FACE, parent, bevel=0.0008)

    # Rear 60 mm Cooling Fan Grille (x = -0.138, z = +0.022)
    fx, fz = -0.1380, +0.0220
    add_cyl("rear_fan_cavity", 0.0250, 0.0040, (fx, REAR_Y - 0.0004, fz), MAT_VENT_RECESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=26, bevel=0.0)
    add_cyl("rear_fan_hub", 0.0085, 0.0046, (fx, REAR_Y - 0.0002, fz), MAT_KEITHLEY_BUMPER, parent, rot=(math.pi / 2, 0.0, 0.0), segs=18, bevel=0.0004)
    for bi in range(7):
        ba = 2.0 * math.pi * bi / 7.0
        bx = fx + 0.0155 * math.cos(ba)
        bz_b = fz + 0.0155 * math.sin(ba)
        add_box(f"rear_fan_blade_{bi}", (0.0145, 0.0022, 0.0070), (bx, REAR_Y - 0.0004, bz_b), MAT_RUBBER, parent, bevel=0.0002, rot=(0.45, ba, 0.0))
    # Protective concentric chrome finger guard rings + cross struts
    for ri, rr in enumerate((0.0105, 0.0170, 0.0235)):
        add_ring(f"rear_fan_ring_{ri}", rr - 0.0008, rr + 0.0008, 0.0018, (fx, REAR_Y + 0.0020, fz), MAT_STAINLESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=24)
    for si, sang in enumerate((0.0, math.pi / 2)):
        add_box(f"rear_fan_strut_{si}", (0.0490, 0.0016, 0.0018), (fx, REAR_Y + 0.0024, fz), MAT_STAINLESS, parent, bevel=0.0002, rot=(0.0, sang, 0.0))
    for scx in (-0.024, +0.024):
        for scz in (-0.024, +0.024):
            add_cyl(f"rear_fan_screw_{scx:+.3f}_{scz:+.3f}", 0.0020, 0.0018, (fx + scx, REAR_Y + 0.0012, fz + scz), MAT_STAINLESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=12, bevel=0.0002)

    # 4 Rear 3-Lug Guarded Triaxial Connectors (FORCE HI/LO, SENSE HI/LO)
    triax_coords = [
        ("t_force_hi", -0.090, +0.036), ("t_sense_hi", -0.064, +0.036),
        ("t_force_lo", -0.090, +0.010), ("t_sense_lo", -0.064, +0.010),
    ]
    for ttag, tx, tz in triax_coords:
        add_cyl(f"rear_{ttag}_flange", 0.0080, 0.0032, (tx, REAR_Y + 0.0016, tz), MAT_STAINLESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=20, bevel=0.0003)
        add_cyl(f"rear_{ttag}_barrel", 0.0056, 0.0110, (tx, REAR_Y + 0.0065, tz), MAT_STAINLESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=20, bevel=0.0003)
        add_cyl(f"rear_{ttag}_ptfe", 0.0040, 0.0020, (tx, REAR_Y + 0.0114, tz), MAT_PTFE_WHITE, parent, rot=(math.pi / 2, 0.0, 0.0), segs=16, bevel=0.0)
        add_cyl(f"rear_{ttag}_pin", 0.0011, 0.0040, (tx, REAR_Y + 0.0118, tz), MAT_GOLD_BRASS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=12, bevel=0.0)

    # 6-Pin Green Phoenix High-Voltage Interlock Block
    add_box("rear_interlock_block", (0.0260, 0.0090, 0.0088), (-0.077, REAR_Y + 0.0045, -0.0105), MAT_INTERLOCK_GREEN, parent, bevel=0.0006)
    for ii in range(6):
        add_cyl(f"rear_interlock_pin_{ii}", 0.0011, 0.0020, (-0.087 + ii * 0.0040, REAR_Y + 0.0092, -0.0105), MAT_GOLD_BRASS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=10, bevel=0.0)

    # IEEE-488 GPIB 24-Pin Metallic Connector + Jackscrews
    add_box("rear_gpib_shell", (0.0440, 0.0082, 0.0155), (-0.025, REAR_Y + 0.0040, +0.0365), MAT_STAINLESS, parent, bevel=0.0008)
    add_box("rear_gpib_core", (0.0330, 0.0050, 0.0086), (-0.025, REAR_Y + 0.0062, +0.0365), MAT_KEITHLEY_BLUE, parent, bevel=0.0003)
    for gs in (-1, +1):
        add_cyl(f"rear_gpib_screw_{gs}", 0.0028, 0.0100, (-0.025 + gs * 0.0245, REAR_Y + 0.0052, +0.0365), MAT_STAINLESS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=14, bevel=0.0003)

    # Rear RJ-45 LAN (LXI) + USB-B + Dual TSP-Link Ports
    for ptag, px_r, pw, ph in (("lan", -0.039, 0.0135, 0.0125), ("usbb", -0.023, 0.0105, 0.0105), ("tsplink1", -0.008, 0.0125, 0.0120)):
        add_box(f"rear_{ptag}_shell", (pw, 0.0040, ph), (px_r, REAR_Y + 0.0020, +0.0105), MAT_STAINLESS, parent, bevel=0.0004)
        add_box(f"rear_{ptag}_hole", (pw - 0.0030, 0.0025, ph - 0.0032), (px_r, REAR_Y + 0.0032, +0.0105), MAT_VENT_RECESS, parent, bevel=0.0)
    add_cyl("rear_lan_led_g", 0.0012, 0.0016, (-0.043, REAR_Y + 0.0038, +0.0152), MAT_LED_GREEN, parent, rot=(math.pi / 2, 0.0, 0.0), segs=10, bevel=0.0)
    add_cyl("rear_lan_led_a", 0.0012, 0.0016, (-0.035, REAR_Y + 0.0038, +0.0152), MAT_LED_AMBER, parent, rot=(math.pi / 2, 0.0, 0.0), segs=10, bevel=0.0)

    # IEC C14 AC Power Inlet (far-right rear) + Brass Chassis Ground Stud
    add_box("rear_iec_shroud", (0.0270, 0.0068, 0.0200), (+0.0055, REAR_Y + 0.0034, -0.0050), MAT_RUBBER, parent, bevel=0.0008)
    add_box("rear_iec_cavity", (0.0210, 0.0040, 0.0142), (+0.0055, REAR_Y + 0.0052, -0.0050), MAT_VENT_RECESS, parent, bevel=0.0)
    for pnx, pnz in ((-0.0060, -0.0072), (+0.0060, -0.0072), (0.0, -0.0022)):
        add_box(f"rear_iec_prong_{pnx:+.3f}", (0.0018, 0.0065, 0.0036), (+0.0055 + pnx, REAR_Y + 0.0042, pnz), MAT_GOLD_BRASS, parent, bevel=0.0002)
    add_cyl("rear_gnd_stud", 0.0034, 0.0085, (-0.026, REAR_Y + 0.0042, -0.0120), MAT_GOLD_BRASS, parent, rot=(math.pi / 2, 0.0, 0.0), segs=16, bevel=0.0004)


# ===========================================================================
def build_removable_hardware(parent):
    # The outer 425 mm depth includes both bumpers. Their hollow sections
    # deliberately leave the recessed front controls exposed.
    for tag, side in (("front", -1), ("rear", 1)):
        add_hollow_frame_y("smu_bumper_"+tag, outer_w=SMU_W, outer_h=.100,
            inner_w=.208, inner_h=.086, depth_y=.034,
            pos=(0, side*.1955, .003), mat=MAT_KEITHLEY_BUMPER, parent=parent,
            bevel=.0024, segments=3)
        for x in (-.090,.090):
            add_box(f"foot_{tag}_{x}", (.022,.028,.006), (x,side*.1955,-.050),
                    MAT_RUBBER, parent, bevel=.001)
    # Rear-folded handle. Side pivots define the published 255 mm width.
    for sign in [-1,1]:
        add_cyl(f"pivot_{sign}", .013, .021, (sign*.117,-.014,-.018),
                MAT_KEITHLEY_BUMPER, parent, rot=(0,math.pi/2,0), segs=40, bevel=.001)
        rise, run = .064, .191
        add_box(f"handle_side_{sign}", (.008,math.hypot(rise,run),.010),
                (sign*.120,-.014+run/2,-.018+rise/2), MAT_KEITHLEY_BUMPER,
                parent, rot=(math.atan2(rise,run),0,0), bevel=.001)
    add_box("handle_crossbar", (.248,.012,.009), (0,.177,.046),
            MAT_KEITHLEY_BUMPER, parent, bevel=.002)


BARE_ROOT = make_empty("bare_2450",parent=STATIC_ROOT)
BARE_ROOT.location = OFFSET
build_keithley_2450_smu(BARE_ROOT)
build_removable_hardware(STATIC_ROOT)
bpy.context.view_layer.update()


# 6. EXPORT CLEAN GLB + METRIC Z-UP MUJOCO OBJs + ARTICULATION.JSON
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
    pivot=(0., 0., 0.),
) -> tuple[list[dict], Vector, Vector]:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    inv_root = Matrix.Translation(-Vector(pivot)) @ ROOT_OBJ.matrix_world.inverted()
    mat_buckets: dict[str, dict] = {}

    for obj in collect_subtree_objects(subtree_root):
        if moving_parts.get(obj.name, "static") != prefix:
            continue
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
                mat_name = "keithley_chassis_light_grey"

            bucket = mat_buckets.setdefault(mat_name, {"verts": [], "norms": [], "vmap": {}, "faces": []})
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
                key = (
                    round(v_pos.x, 5),
                    round(v_pos.y, 5),
                    round(v_pos.z, 5),
                    round(vn.x, 3),
                    round(vn.y, 3),
                    round(vn.z, 3),
                )
                idx_v = bucket["vmap"].get(key)
                if idx_v is None:
                    bucket["verts"].append((v_pos.x, v_pos.y, v_pos.z))
                    bucket["norms"].append((vn.x, vn.y, vn.z))
                    idx_v = len(bucket["verts"])
                    bucket["vmap"][key] = idx_v
                tri_indices.append(idx_v)
            bucket["faces"].append(tuple(tri_indices))

        eval_obj.to_mesh_clear()

    for old_obj in MUJOCO_DIR.glob(f"{prefix}_m*.obj"):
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
            f"# Keithley 2450 SourceMeter SMU metric Z-up mesh ({mat_name})",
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
            lines.append(f"vn {nx:.5f} {ny:.5f} {nz:.5f}")
        for i0, i1, i2 in bucket["faces"]:
            lines.append(f"f {i0}//{i0} {i1}//{i1} {i2}//{i2}")

        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        spec = MATERIAL_SPECS.get(
            mat_name,
            {"rgba": [0.76, 0.785, 0.815, 1.0], "specular": 0.60, "shininess": 0.68},
        )
        submesh_entries.append({
            "obj": f"sourcemeter_smu/{filename}",
            "material": mat_name,
            "rgba": spec["rgba"],
            "specular": spec["specular"],
            "shininess": spec["shininess"],
            "tris": len(bucket["faces"]),
        })

    return submesh_entries, bbox_min, bbox_max


# Separate only the travelling geometry. POWER and the printed TERMINALS
# legend stay on the housing. The wheel ribs and dimple rotate with its cap.
moving_parts = {"btn_cap_"+key: key for key in (*KEYS, "TERMINALS")}
moving_parts.update({"legend_"+key: key for key in KEYS})
moving_parts.update({obj.name: "NAVIGATION" for obj in BARE_ROOT.children if obj.name.startswith("rotary_")})
static_submeshes, overall_min, overall_max = export_subtree_to_mujoco_objs(STATIC_ROOT, "static", 1.0)


def check_envelope(root, expected):
    deps = bpy.context.evaluated_depsgraph_get()
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for child in collect_subtree_objects(root):
        if child.type not in ("MESH", "FONT", "CURVE"):
            continue
        obj = child.evaluated_get(deps)
        mesh = obj.to_mesh()
        try:
            points = np.array([obj.matrix_world @ v.co for v in mesh.vertices])
            if len(points):
                lo, hi = np.minimum(lo, points.min(0)), np.maximum(hi, points.max(0))
        finally:
            obj.to_mesh_clear()
    print("METRIC", root.name, lo, hi, hi-lo)
    if not (np.allclose(lo, -np.asarray(expected)/2, rtol=0, atol=1e-6)
            and np.allclose(hi, np.asarray(expected)/2, rtol=0, atol=1e-6)):
        raise ValueError("Unexpected envelope for "+root.name)
    return (hi-lo).round(6).tolist()


def local(pt):
    return [round(float(c),6) for c in Vector(pt)+OFFSET]


bare_size = check_envelope(BARE_ROOT, BARE_SIZE)
full_size = check_envelope(STATIC_ROOT, FULL_SIZE)
# Keep the face clear: no collision hull across the open centre of the bumper.
boxes = [dict(name="chassis", pos=[0,round((FACE_Y+REAR_Y)/2,6),0],
              half_size=[.1065,round((REAR_Y-FACE_Y)/2,6),.044])]
for side in (-1,1):
    for edge in (-1,1):
        boxes.append(dict(name=f"bumper_side_{side}_{edge}",pos=[edge*.1085, side*.1955,.003],
                          half_size=[.0045,.017,.050]))
        boxes.append(dict(name=f"bumper_rail_{side}_{edge}",
                          pos=[0,side*.1955,round(.003+edge*.0465,6)],half_size=[.104,.017,.0035]))
        boxes.append(dict(name=f"foot_{side}_{edge}",pos=[edge*.090,side*.1955,-.050],
                          half_size=[.011,.014,.003]))
def operation_model():
    root = ET.Element("mujoco", model="keithley_2450")
    ET.SubElement(root, "compiler", angle="radian")
    ET.SubElement(root, "option", timestep=".0001", integrator="implicitfast")
    assets = ET.SubElement(root, "asset")
    panel = ET.SubElement(ET.SubElement(root, "worldbody"), "body", name="housing")
    sensors = ET.SubElement(root, "sensor")

    def vec(v):
        return " ".join(f"{x:.10g}" for x in v)

    def visual(body, meshes):
        for part in meshes:
            file = Path(part["obj"])
            ET.SubElement(assets, "mesh", file=file.name, name=file.stem, inertia="shell")
            ET.SubElement(body, "geom", type="mesh", mesh=file.stem, rgba=vec(part["rgba"]),
                          contype="0", conaffinity="0", mass="0", group="2")

    def surface(body, name, pos, size, **attrs):
        if len(size) == 2:
            attrs["zaxis"] = "0 -1 0"
        ET.SubElement(body, "geom", name=name, type="cylinder" if len(size)==2 else "box",
                      pos=vec(pos), size=vec(size), rgba="0 0 0 0", group="3",
                      solref=".001 1", solimp=".999 .9999 .00001", **attrs)

    visual(panel, static_submeshes)
    for box in boxes:
        surface(panel, box["name"], box["pos"], box["half_size"])
    surface(panel, "power_off", local((-.164, FACE_Y-.003, -.011)), (.00445,.002))
    surface(panel, "glass", local((-.100, FACE_Y-.001075, .0165)), (.053,.001075,.032))
    surface(panel, "usb", local((-.164, FACE_Y-.00125, .006)), (.00375,.00125,.00825))
    for jack, (x,z) in dict(JACK_CENTRES, chassis_ground=(.0105,-.011)).items():
        surface(panel, jack, local((x, FACE_Y-.0025, z)), (.0054,.0025))

    controls = {}
    for key in (*KEYS, "TERMINALS", "NAVIGATION"):
        wheel = key == "NAVIGATION"
        pivot = local((-.030,FACE_Y,.044)) if wheel else local(BUTTONS_1TO1[key])
        moving = ET.SubElement(panel, "body", name="moving_"+key, pos=vec(pivot))
        visual(moving, export_subtree_to_mujoco_objs(STATIC_ROOT, key, 1., pivot)[0])
        press = key.lower()+"_press"
        stroke = .0004 if wheel else .0007
        ET.SubElement(moving, "joint", name=press, type="slide", axis="0 1 0",
                      range=vec((0,stroke)), limited="true", stiffness="1700",
                      damping="6" if wheel else "3", solreflimit=".0006 1")
        controls[key] = dict(press_joint=press, cap_site=key, estimated_stroke_m=stroke)
        if wheel:
            turn = "navigation_turn"
            ET.SubElement(moving, "joint", name=turn, type="hinge", axis="0 -1 0",
                          limited="false", frictionloss=".00045", damping=".00012")
            surface(moving, "knurled_grip", (0,-.0052,0), (.0105,.00475), mass=".008", friction="1 .0001 .00001")
            surface(moving, press+"_cap", (0,-.010575,0), (.0074,.000625), mass=".002")
            controls[key]["turn_joint"] = turn
            ET.SubElement(sensors, "jointpos", name=turn+"_position", joint=turn)
        else:
            size = (.00445,.002) if key=="TERMINALS" else (.00635,.002,.00415 if key=="OUTPUT" else .00335)
            surface(moving, press+"_cap", (0,.002,0), size, mass=".002")
        ET.SubElement(moving, "site", name=key, pos="0 -.0112 0" if wheel else "0 0 0", size=".0005", rgba="0 0 0 0")
        ET.SubElement(sensors, "jointpos", name=press+"_position", joint=press)
    ET.indent(root)
    path = MUJOCO_DIR / "sourcemeter_smu.xml"
    ET.ElementTree(root).write(path, encoding="utf-8")
    return dict(mjcf=path.name, passive=True, controls=controls,
                scope="Estimated mechanical travel and return, including TERMINALS. POWER fixed OFF. No routing, firmware, lead insertion or measurement.")


articulation_doc = {
    "schema":"sciencegym.articulated_instrument.v1",
    "device_type":"sourcemeter_smu",
    "commercial_model":"Keithley 2450 SourceMeter SMU",
    "manual_source":"assets/keithley_2450_smu_v1/equipment_research.json",
    "coordinate_frame":"Metres, +Z up, -Y front, origin at installed envelope centre",
    "real_dimensions_m":full_size,
    "bare_instrument_dimensions_m":bare_size,
    "uniform_scale_factor":1.0,
    "normalized_size_m":full_size,
    "actual_mesh_bounds_local_m":{"min":[round(v,6) for v in overall_min],
                                  "max":[round(v,6) for v in overall_max]},
    "static_submeshes":static_submeshes,
    "door_mechanism":None,
    "sample_port_local_m":None,
    "sample_holder_size_local_m":None,
    "sample_interface":"External wiring and separate test fixture required",
    "operation_model":operation_model(),
    "fixed_switches_local_m":{"POWER":local(BUTTONS_1TO1["POWER"])},
    "control_outward_normal":[0,-1,0],
    "nonbutton_controls_local_m":{
        "navigation_wheel":local((-.030,FACE_Y-.0112,.044)),
        "touchscreen":local((-.100,FACE_Y-.00215,.0165)),
    },
    "control_faces": {
        k: ({"radius_m": .00445, "depth_m": .004} if k in ("POWER", "TERMINALS")
            else {"width_m": .0127, "height_m": .0083 if k == "OUTPUT" else .0067, "depth_m": .004})
        for k in BUTTONS_1TO1 if k != "POWER"
    },
    "buttons_local_m":{k:local(v) for k,v in BUTTONS_1TO1.items() if k != "POWER"},
    "collision_boxes_local":boxes,
}

art_path = MUJOCO_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation_doc, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")

# Export Clean GLB (Instrument Only - Zero Studio Floor/Lights/Camera!)
bpy.ops.object.select_all(action="DESELECT")
for obj in [BARE_ROOT, *collect_subtree_objects(BARE_ROOT)]:
    obj.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR / "keithley_2450_bare.glb"), export_format="GLB",
                          use_selection=True, export_apply=True, export_yup=True)
ROOT_OBJ.select_set(True)
for obj in collect_subtree_objects(ROOT_OBJ):
    obj.select_set(True)

glb_path = GEOM_DIR / "keithley_2450_smu.glb"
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
# 7. BRIGHT WHITE CYCLES STUDIO FLOOR, 3-POINT SOFTBOXES, .BLEND & RENDERS
# ===========================================================================
studio_white_mat = make_material(
    "studio_bright_white_floor",
    (0.87, 0.89, 0.91),
    metallic=0.0,
    roughness=0.72,
)
add_box("StudioFloor", (20.0, 20.0, 0.02), (0.0, 0.0, Z_BOTTOM - 0.010), studio_white_mat, None, bevel=0.0)


def add_area_light(name: str, pos, target, energy: float, size: float, size_y: float | None = None, color=(1.0, 1.0, 1.0)) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.size = size
    ldata.color = color
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


add_area_light("KeySoftboxFrontLeft", (-0.88, -1.12, 1.18), (0.00, -0.02, -0.01), energy=120.0, size=1.35, color=(1.00, 0.995, 0.985))
add_area_light("RimStripRight", (+1.12, +0.20, 0.92), (+0.08, -0.04, -0.01), energy=108.0, size=0.65, size_y=1.25, color=(0.94, 0.975, 1.00))
add_area_light("BackSweepGlow", (-0.05, +1.40, 1.08), (0.00, +0.16, -0.01), energy=96.0, size=1.75, color=(0.96, 0.985, 1.00))
add_area_light("FrontFillSoft", (+0.12, -1.25, 0.34), (-0.02, -0.14, -0.02), energy=36.0, size=0.95, color=(0.98, 0.99, 1.00))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 62.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.02
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


def aim_camera(pos, target, lens: float = 62.0) -> None:
    cam_data.lens = lens
    cam_obj.location = Vector(pos)
    cam_obj.rotation_euler = (Vector(target) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()


# Save canonical compact .blend
aim_camera((+0.30, -0.96, +0.36), (0.000, -0.030, -0.012), lens=64.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "keithley_2450_smu.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

# Orthogonal inspection of front-panel landmarks in native model coordinates.
aim_camera((0,-.74,0), (0,FACE_Y,0), lens=80)
cam_data.type = "ORTHO"
cam_data.ortho_scale = .272
scene.render.resolution_x, scene.render.resolution_y = 1440, 720
scene.render.filepath = str(EVIDENCE_DIR / "front_panel.png")
bpy.ops.render.render(write_still=True)
cam_data.type = "PERSP"
scene.render.resolution_x, scene.render.resolution_y = 960, 720
aim_camera((+.30,-.96,+.36), (.0,-.030,-.012), lens=64)
# Render 1: Assembled instrument
hero_png = EVIDENCE_DIR / "keithley_2450_smu_hero.png"
scene.render.filepath = str(hero_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] HERO saved: {hero_png}")

# Rear connector layout inspection.
aim_camera((-0.44, +0.86, +0.34), (-0.010, +0.060, -0.008), lens=62.0)
bpy.context.view_layer.update()
rear_png = EVIDENCE_DIR / "keithley_2450_smu_rear_view.png"
scene.render.filepath = str(rear_png)
bpy.ops.render.render(write_still=True)
print(f"[RENDER] REAR VIEW saved: {rear_png}")

total_tris = sum(s["tris"] for s in static_submeshes)
print(
    f"KEITHLEY_2450_SMU_BUILD_COMPLETE | static_objs={len(static_submeshes)} ({total_tris} tris) "
    f"| bounds_min={[round(c, 6) for c in overall_min]} bounds_max={[round(c, 6) for c in overall_max]}"
)
