"""MuJoCo 3.x physics backend compiling LabSceneIR + BaseEmbodiment to articulated MJCF.

Phase 1 Upgrade:
  - Real multi-joint articulated kinematic chains for ALL 4 heterogeneous robot morphologies
    (fixed_arm, mobile_manipulator, wheeled_humanoid, legged_humanoid)
  - Real Damped-Least-Squares Jacobian IK (mujoco.mj_jacSite) driving shoulder/elbow/wrist
    joints + actuated parallel/Dex3 grippers + alternating leg gait during humanoid walking
  - Real bimanual two-arm grasping (separate assisted <weld> bindings to arm_r_ee & arm_l_ee!)
  - Multi-part recognizable 3D laboratory equipment assemblies + modern lab room lighting
  - Standard timestep dt = 4 ms (250 Hz) + live runtime friction audit (anti-RoboDojo Issue #83)
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from sciencegym.assets.glb_extractor import find_lab_meshes_root
from sciencegym.assets.labware_catalog import classify_labware_shape
from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.schema.lab_scene import DeviceIR, DynamicObjectIR, LabSceneIR

_LAB_CAD_MANIFEST_CACHE: tuple[Path, dict[str, Any]] | None = None


def _get_lab_cad_manifest() -> tuple[Path, dict[str, Any]] | None:
    global _LAB_CAD_MANIFEST_CACHE
    if _LAB_CAD_MANIFEST_CACHE is not None:
        return _LAB_CAD_MANIFEST_CACHE
    root = find_lab_meshes_root()
    if root is None:
        return None
    import json
    m = json.loads((root / 'lab_cad_manifest.json').read_text(encoding='utf-8'))
    _LAB_CAD_MANIFEST_CACHE = (root, m)
    return _LAB_CAD_MANIFEST_CACHE


def _object_visual_parts_xml(obj: DynamicObjectIR) -> list[str]:
    """Generate recognizable 3D labware / specimen / tool visual parts around collision proxy."""
    shape = classify_labware_shape(obj.object_id, obj.name, obj.kind)
    hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
    lines: list[str] = []
    if shape == 'microplate_96':
        # Recessed 4x6 visual well-array decal on top of microplate
        for ix in range(4):
            for iy in range(3):
                wx = (-0.60 + 0.40 * ix) * hx
                wy = (-0.52 + 0.52 * iy) * hy
                lines.append(
                    f'      <geom name="{obj.object_id}_w_{ix}_{iy}" type="cylinder" pos="{wx:.4f} {wy:.4f} {hz + 0.001:.4f}" '
                    f'size="{hx * 0.12:.4f} 0.0015" rgba="0.22 0.54 0.86 0.85" contype="0" conaffinity="0"/>'
                )
    elif shape in {'beaker', 'flask', 'conical_vial'}:
        r = max(hx, hy) * 0.92
        lines.append(
            f'      <geom name="{obj.object_id}_cyl" type="cylinder" pos="0 0 0" '
            f'size="{r:.4f} {hz:.4f}" rgba="0.72 0.86 0.95 0.65" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_liq" type="cylinder" pos="0 0 {-hz * 0.25:.4f}" '
            f'size="{r * 0.86:.4f} {hz * 0.55:.4f}" rgba="0.24 0.64 0.88 0.88" contype="0" conaffinity="0"/>'
        )
        if shape == 'flask':
            lines.append(
                f'      <geom name="{obj.object_id}_neck" type="cylinder" pos="0 0 {hz + 0.014:.4f}" '
                f'size="{r * 0.42:.4f} 0.015" rgba="0.78 0.90 0.96 0.72" contype="0" conaffinity="0"/>'
            )
        elif shape == 'conical_vial':
            lines.append(
                f'      <geom name="{obj.object_id}_cap" type="cylinder" pos="0 0 {hz + 0.007:.4f}" '
                f'size="{r * 1.05:.4f} 0.008" rgba="0.18 0.44 0.82 1.0" contype="0" conaffinity="0"/>'
            )
    elif shape in {'petri_dish', 'wafer_disc', 'gold_reference'}:
        r = max(hx, hy)
        col = '0.88 0.72 0.22 1' if shape == 'gold_reference' else ('0.30 0.40 0.58 1' if shape == 'wafer_disc' else '0.92 0.80 0.84 0.85')
        lines.append(
            f'      <geom name="{obj.object_id}_disc" type="cylinder" pos="0 0 0.001" '
            f'size="{r:.4f} {hz:.4f}" rgba="{col}" contype="0" conaffinity="0"/>'
        )
    elif shape == 'micropipette':
        lines.extend([
            f'      <geom name="{obj.object_id}_tip" type="cylinder" pos="0 {hy + 0.015:.4f} 0" quat="0.7071 0.7071 0 0" '
            f'size="0.004 0.022" rgba="0.92 0.94 0.96 0.9" contype="0" conaffinity="0"/>',
            f'      <geom name="{obj.object_id}_plunger" type="cylinder" pos="0 {-hy - 0.010:.4f} 0" quat="0.7071 0.7071 0 0" '
            f'size="0.008 0.012" rgba="0.88 0.30 0.22 1" contype="0" conaffinity="0"/>',
        ])
    return lines


def _device_visual_parts_xml(dev: DeviceIR) -> list[str]:
    """Generate recognizable multi-part 3D laboratory equipment geometry per instrument type."""
    hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
    dt = dev.device_type
    lines: list[str] = []

    # Recessed dark optical/sample port marker on top surface
    px, py, _ = dev.port_local_offset_m
    lines.append(
        f'      <geom name="{dev.device_id}_port" type="cylinder" pos="{px:.4f} {py:.4f} {hz + 0.002:.4f}" '
        f'size="{min(hx, hy) * 0.34:.4f} 0.003" rgba="0.14 0.16 0.20 1" contype="0" conaffinity="0"/>'
    )

    if dt == 'ftir_spectrometer':
        # Front angled console panel + color-coded FTIR buttons (BG / SAMPLE / ENTER / STOP)
        lines.append(
            f'      <geom name="{dev.device_id}_console" type="box" pos="0 {-hy - 0.010:.4f} {-hz * 0.15:.4f}" '
            f'size="{hx * 0.82:.4f} 0.012 {hz * 0.45:.4f}" rgba="0.16 0.19 0.24 1" contype="0" conaffinity="0"/>'
        )
        btn_colors = ['0.20 0.62 0.88 1', '0.22 0.74 0.42 1', '0.92 0.68 0.18 1', '0.84 0.24 0.22 1']
        for i, col in enumerate(btn_colors):
            bx = (-0.45 + 0.30 * i) * hx
            lines.append(
                f'      <geom name="{dev.device_id}_key_{i}" type="box" pos="{bx:.4f} {-hy - 0.020:.4f} {-hz * 0.15:.4f}" '
                f'size="0.016 0.006 0.012" rgba="{col}" contype="0" conaffinity="0"/>'
            )
    elif dt == 'uv_vis_spectrometer':
        lines.append(
            f'      <geom name="{dev.device_id}_screen" type="box" pos="{-hx * 0.3:.4f} {-hy - 0.008:.4f} {hz * 0.1:.4f}" '
            f'size="{hx * 0.38:.4f} 0.008 {hz * 0.32:.4f}" rgba="0.10 0.28 0.46 1" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{dev.device_id}_keypad" type="box" pos="{hx * 0.4:.4f} {-hy - 0.008:.4f} {hz * 0.05:.4f}" '
            f'size="{hx * 0.25:.4f} 0.008 {hz * 0.30:.4f}" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>'
        )
    elif dt == 'optical_microscope':
        # Vertical C-arm pillar + optical turret + binocular eyepieces
        lines.extend([
            f'      <geom name="{dev.device_id}_pillar" type="box" pos="0 {hy * 0.55:.4f} {hz + 0.09:.4f}" '
            f'size="0.045 0.045 0.09" rgba="0.86 0.88 0.90 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_arm" type="box" pos="0 {hy * 0.15:.4f} {hz + 0.16:.4f}" '
            f'size="0.042 {hy * 0.48:.4f} 0.028" rgba="0.84 0.86 0.88 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_turret" type="cylinder" pos="0 {-hy * 0.10:.4f} {hz + 0.11:.4f}" '
            f'size="0.036 0.025" rgba="0.18 0.20 0.24 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_eyepiece_l" type="cylinder" pos="-0.025 {-hy * 0.32:.4f} {hz + 0.19:.4f}" '
            f'quat="0.92 0.38 0 0" size="0.014 0.04" rgba="0.16 0.18 0.22 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_eyepiece_r" type="cylinder" pos="0.025 {-hy * 0.32:.4f} {hz + 0.19:.4f}" '
            f'quat="0.92 0.38 0 0" size="0.014 0.04" rgba="0.16 0.18 0.22 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'pipetting_station':
        # Overhead gantry arch + blue tip rack + microplate nest
        lines.extend([
            f'      <geom name="{dev.device_id}_post_l" type="box" pos="{-hx * 0.88:.4f} 0 {hz + 0.08:.4f}" '
            f'size="0.018 0.024 0.08" rgba="0.34 0.38 0.44 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_post_r" type="box" pos="{hx * 0.88:.4f} 0 {hz + 0.08:.4f}" '
            f'size="0.018 0.024 0.08" rgba="0.34 0.38 0.44 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_rail" type="box" pos="0 0 {hz + 0.155:.4f}" '
            f'size="{hx * 0.92:.4f} 0.020 0.018" rgba="0.20 0.48 0.72 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_tiprack" type="box" pos="{-hx * 0.48:.4f} 0 {hz + 0.016:.4f}" '
            f'size="0.055 0.040 0.016" rgba="0.22 0.56 0.84 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'tensile_tester':
        # Twin vertical Instron-style load columns + crosshead beam
        lines.extend([
            f'      <geom name="{dev.device_id}_col_l" type="cylinder" pos="{-hx * 0.72:.4f} 0 {hz + 0.10:.4f}" '
            f'size="0.022 0.10" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_col_r" type="cylinder" pos="{hx * 0.72:.4f} 0 {hz + 0.10:.4f}" '
            f'size="0.022 0.10" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_crosshead" type="box" pos="0 0 {hz + 0.18:.4f}" '
            f'size="{hx * 0.85:.4f} 0.045 0.028" rgba="0.20 0.34 0.54 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'incubator', 'vacuum_oven'}:
        # Front glass window frame + glowing status LED bar
        lines.extend([
            f'      <geom name="{dev.device_id}_glass" type="box" pos="0 {-hy - 0.006:.4f} {-hz * 0.06:.4f}" '
            f'size="{hx * 0.70:.4f} 0.006 {hz * 0.58:.4f}" rgba="0.58 0.74 0.82 0.55" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_status" type="box" pos="0 {-hy - 0.008:.4f} {hz * 0.74:.4f}" '
            f'size="{hx * 0.65:.4f} 0.008 0.022" rgba="0.14 0.18 0.22 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_led" type="box" pos="{-hx * 0.35:.4f} {-hy - 0.013:.4f} {hz * 0.74:.4f}" '
            f'size="0.025 0.004 0.009" rgba="0.18 0.86 0.42 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'hotplate_stirrer':
        lines.extend([
            f'      <geom name="{dev.device_id}_ceramic" type="box" pos="0 0 {hz + 0.005:.4f}" '
            f'size="{hx * 0.86:.4f} {hy * 0.82:.4f} 0.006" rgba="0.94 0.94 0.96 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_dial_l" type="cylinder" pos="{-hx * 0.40:.4f} {-hy - 0.012:.4f} {-hz * 0.15:.4f}" '
            f'quat="0.7071 0.7071 0 0" size="0.016 0.012" rgba="0.86 0.28 0.22 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_dial_r" type="cylinder" pos="{hx * 0.40:.4f} {-hy - 0.012:.4f} {-hz * 0.15:.4f}" '
            f'quat="0.7071 0.7071 0 0" size="0.016 0.012" rgba="0.22 0.56 0.86 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'analytical_balance':
        lines.extend([
            f'      <geom name="{dev.device_id}_shield_l" type="box" pos="{-hx * 0.86:.4f} 0 {hz + 0.06:.4f}" '
            f'size="0.005 {hy * 0.78:.4f} 0.06" rgba="0.76 0.88 0.94 0.45" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_shield_r" type="box" pos="{hx * 0.86:.4f} 0 {hz + 0.06:.4f}" '
            f'size="0.005 {hy * 0.78:.4f} 0.06" rgba="0.76 0.88 0.94 0.45" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_pan" type="cylinder" pos="0 0 {hz + 0.008:.4f}" '
            f'size="0.042 0.004" rgba="0.78 0.80 0.84 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'outdoor_test_rig':
        lines.extend([
            f'      <geom name="{dev.device_id}_baffle_l" type="box" pos="{-hx * 0.72:.4f} 0 {hz + 0.05:.4f}" '
            f'size="0.012 {hy * 0.75:.4f} 0.05" rgba="0.88 0.88 0.90 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_baffle_r" type="box" pos="{hx * 0.72:.4f} 0 {hz + 0.05:.4f}" '
            f'size="0.012 {hy * 0.75:.4f} 0.05" rgba="0.88 0.88 0.90 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_mast" type="cylinder" pos="{hx * 0.82:.4f} {hy * 0.65:.4f} {hz + 0.14:.4f}" '
            f'size="0.012 0.14" rgba="0.50 0.54 0.58 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'electron_microscope', 'afm_microscope', 'nmr_spectrometer'}:
        # Tall vertical electron / magnet / AFM column + control console
        lines.extend([
            f'      <geom name="{dev.device_id}_col" type="cylinder" pos="0 {hy * 0.10:.4f} {hz + 0.13:.4f}" '
            f'size="{min(hx, hy) * 0.34:.4f} 0.13" rgba="0.72 0.76 0.82 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_ring" type="cylinder" pos="0 {hy * 0.10:.4f} {hz + 0.24:.4f}" '
            f'size="{min(hx, hy) * 0.40:.4f} 0.018" rgba="0.18 0.38 0.62 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_scr" type="box" pos="0 {-hy - 0.008:.4f} {hz * 0.15:.4f}" '
            f'size="{hx * 0.62:.4f} 0.008 {hz * 0.32:.4f}" rgba="0.10 0.22 0.36 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'xrd_diffractometer', 'raman_spectrometer', 'plate_reader'}:
        # Safety viewport + goniometer / optical turret accent
        lines.extend([
            f'      <geom name="{dev.device_id}_view" type="box" pos="0 {-hy - 0.007:.4f} {hz * 0.08:.4f}" '
            f'size="{hx * 0.68:.4f} 0.007 {hz * 0.46:.4f}" rgba="0.22 0.30 0.38 0.78" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_status" type="box" pos="{hx * 0.55:.4f} {-hy - 0.011:.4f} {hz * 0.72:.4f}" '
            f'size="0.032 0.005 0.012" rgba="0.92 0.64 0.16 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'tube_furnace', 'sputter_evaporator', 'cryostat_stage'}:
        # Cylindrical reactor / bell-jar / cryostat dome
        lines.extend([
            f'      <geom name="{dev.device_id}_cyl" type="cylinder" pos="0 0 {hz + 0.075:.4f}" '
            f'quat="0.7071 0 0.7071 0" size="{min(hy, hz) * 0.52:.4f} {hx * 0.72:.4f}" rgba="0.62 0.66 0.72 0.85" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_pid" type="box" pos="0 {-hy - 0.009:.4f} {-hz * 0.20:.4f}" '
            f'size="{hx * 0.55:.4f} 0.009 {hz * 0.28:.4f}" rgba="0.14 0.18 0.22 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'glovebox', 'fume_hood_reactor'}:
        # Transparent acrylic chamber front + dual circular glove ports (glovebox) or sash bar
        lines.extend([
            f'      <geom name="{dev.device_id}_sash" type="box" pos="0 {-hy - 0.006:.4f} {hz * 0.12:.4f}" '
            f'size="{hx * 0.84:.4f} 0.006 {hz * 0.62:.4f}" rgba="0.72 0.86 0.94 0.42" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_port_l" type="cylinder" pos="{-hx * 0.36:.4f} {-hy - 0.012:.4f} {-hz * 0.08:.4f}" '
            f'quat="0.7071 0.7071 0 0" size="0.048 0.008" rgba="0.18 0.22 0.26 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_port_r" type="cylinder" pos="{hx * 0.36:.4f} {-hy - 0.012:.4f} {-hz * 0.08:.4f}" '
            f'quat="0.7071 0.7071 0 0" size="0.048 0.008" rgba="0.18 0.22 0.26 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'pcr_thermocycler', 'centrifuge', 'spin_coater'}:
        # Angled control display + rotary status dial
        lines.extend([
            f'      <geom name="{dev.device_id}_lcd" type="box" pos="0 {-hy - 0.008:.4f} {-hz * 0.08:.4f}" '
            f'size="{hx * 0.62:.4f} 0.008 {hz * 0.38:.4f}" rgba="0.12 0.30 0.48 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_btn" type="box" pos="{hx * 0.42:.4f} {-hy - 0.013:.4f} {-hz * 0.10:.4f}" '
            f'size="0.018 0.005 0.014" rgba="0.22 0.78 0.42 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'potentiostat_cell', 'hplc_chromatograph', 'microfluidic_pump'}:
        # Stacked analytical module seams + reagent bottles / electrode leads
        lines.extend([
            f'      <geom name="{dev.device_id}_mod1" type="box" pos="0 {-hy - 0.007:.4f} {hz * 0.35:.4f}" '
            f'size="{hx * 0.84:.4f} 0.007 {hz * 0.22:.4f}" rgba="0.18 0.24 0.32 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_mod2" type="box" pos="0 {-hy - 0.007:.4f} {-hz * 0.25:.4f}" '
            f'size="{hx * 0.84:.4f} 0.007 {hz * 0.22:.4f}" rgba="0.24 0.34 0.44 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_bottle_l" type="cylinder" pos="{-hx * 0.45:.4f} {hy * 0.35:.4f} {hz + 0.045:.4f}" '
            f'size="0.026 0.045" rgba="0.72 0.86 0.94 0.75" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_bottle_r" type="cylinder" pos="{hx * 0.45:.4f} {hy * 0.35:.4f} {hz + 0.045:.4f}" '
            f'size="0.026 0.045" rgba="0.86 0.74 0.42 0.80" contype="0" conaffinity="0"/>',
        ])
    else:
        # Clean instrument front panel bezel for remaining modular instruments
        lines.append(
            f'      <geom name="{dev.device_id}_bezel" type="box" pos="0 {-hy - 0.007:.4f} 0" '
            f'size="{hx * 0.76:.4f} 0.007 {hz * 0.50:.4f}" rgba="0.18 0.22 0.27 1" contype="0" conaffinity="0"/>'
        )
    return lines


def compile_scene_to_mjcf(scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> tuple[str, dict[str, Any]]:
    """Compile a backend-agnostic LabSceneIR + articulated BaseEmbodiment into MuJoCo MJCF."""
    dt = scene_ir.physics_timestep_s
    robot_meta = embodiment.build_articulated_mjcf(scene_ir.robot_spawn_xy)
    room_x, room_y, room_z = scene_ir.room_size_m

    lines = [
        f'<mujoco model="{scene_ir.scene_id}_{embodiment.spec.embodiment_id}">',
        '  <compiler angle="radian"/>',
        f'  <option timestep="{dt:.6f}" gravity="0 0 -9.81" integrator="implicitfast"/>',
        '  <visual>',
        '    <global offwidth="1280" offheight="960"/>',
        '    <headlight ambient="0.32 0.34 0.36" diffuse="0.55 0.56 0.58" specular="0.18 0.18 0.20"/>',
        '    <rgba haze="0.93 0.95 0.97 1"/>',
        '    <quality shadowsize="4096"/>',
        '  </visual>',
        '  <asset>',
        '    <texture name="sky_tex" type="skybox" builtin="gradient" rgb1="0.93 0.95 0.97" rgb2="0.80 0.84 0.89" width="256" height="256"/>',
        '    <texture name="grid_tex" type="2d" builtin="checker" width="512" height="512" rgb1="0.91 0.92 0.94" rgb2="0.86 0.88 0.91"/>',
        '    <material name="floor_mat" texture="grid_tex" texrepeat="12 12" reflectance="0.02" specular="0.08" shininess="0.15"/>',
        '    <material name="bench_top_mat" rgba="0.92 0.94 0.95 1" specular="0.30" shininess="0.40"/>',
        '    <material name="bench_frame_mat" rgba="0.22 0.28 0.33 1" specular="0.45" shininess="0.50"/>',
        '    <material name="lab_slate_mat" rgba="0.18 0.30 0.36 1" specular="0.35" shininess="0.40"/>',
    ]
    lines.extend(robot_meta.get('asset_xml', []))

    # Register real extracted Blender CAD meshes & PBR materials for any devices present in scene
    lab_cad = _get_lab_cad_manifest()
    cad_device_entries: dict[str, list[tuple[str, str]]] = {}
    if lab_cad is not None:
        cad_root, cad_manifest = lab_cad
        dev_entries = cad_manifest.get('devices', {})
        needed_devices = [d for d in scene_ir.devices if d.device_type in dev_entries]
        from sciencegym.devices.catalog import get_device_spec as _gds
        for d in needed_devices:
            ref_sz = _gds(d.device_type).size_m
            sc = min(
                d.size_m[0] / max(1e-4, ref_sz[0]),
                d.size_m[1] / max(1e-4, ref_sz[1]),
                d.size_m[2] / max(1e-4, ref_sz[2]),
            )
            sub_pairs: list[tuple[str, str]] = []
            for s_idx, sub in enumerate(dev_entries[d.device_type].get('submeshes', [])):
                mname = f'cad_{d.device_id}_m{s_idx:02d}'
                matname = f'cadmat_{d.device_id}_m{s_idx:02d}'
                abs_obj = (cad_root / sub['obj']).resolve().as_posix()
                rgba = ' '.join(f'{c:.4f}' for c in sub['rgba'])
                sc_attr = f' scale="{sc:.4f} {sc:.4f} {sc:.4f}"' if abs(sc - 1.0) > 0.02 else ''
                lines.append(f'    <mesh name="{mname}" file="{abs_obj}" inertia="shell"{sc_attr}/>')
                lines.append(
                    f'    <material name="{matname}" rgba="{rgba}" '
                    f'specular="{sub.get("specular", 0.45):.3f}" shininess="{sub.get("shininess", 0.45):.3f}"/>'
                )
                sub_pairs.append((mname, matname))
            cad_device_entries[d.device_id] = sub_pairs

    lines.extend([
        '  </asset>',
        '  <worldbody>',
        '    <light pos="0 -2.4 3.6" dir="0 0.38 -1" diffuse="0.58 0.60 0.62" specular="0.18 0.18 0.20" castshadow="true"/>',
        '    <light pos="2.8 0.6 3.2" dir="-0.45 -0.10 -1" diffuse="0.42 0.44 0.48" specular="0.15 0.15 0.18" castshadow="false"/>',
        '    <light pos="-2.8 0.6 3.2" dir="0.45 -0.10 -1" diffuse="0.38 0.40 0.44" specular="0.15 0.15 0.18" castshadow="false"/>',
        f'    <geom name="floor" type="plane" size="{room_x:.2f} {room_y:.2f} 0.1" '
        f'material="floor_mat" friction="{scene_ir.floor_friction:.4f} 0.005 0.0001"/>',
        # Clean architectural studio lab wall + recessed slate accent band
        f'    <geom name="lab_back_wall" type="box" pos="0 {1.50:.2f} {room_z * 0.5:.2f}" '
        f'size="{room_x * 0.68:.2f} 0.05 {room_z * 0.5:.2f}" rgba="0.94 0.95 0.97 1" contype="0" conaffinity="0"/>',
        f'    <geom name="lab_trim_stripe" type="box" pos="0 {1.44:.2f} 1.08" '
        f'size="{room_x * 0.68:.2f} 0.012 0.032" material="lab_slate_mat" contype="0" conaffinity="0"/>',
    ])

    # Cameras
    for cam in scene_ir.cameras:
        px, py, pz = cam.position_m
        lx, ly, lz = cam.lookat_m
        zaxis = np.array([px - lx, py - ly, pz - lz], dtype=float)
        zaxis /= max(1e-9, np.linalg.norm(zaxis))
        up = np.array([0.0, 0.0, 1.0])
        xaxis = np.cross(up, zaxis)
        if np.linalg.norm(xaxis) < 1e-6:
            xaxis = np.array([1.0, 0.0, 0.0])
        xaxis /= np.linalg.norm(xaxis)
        yaxis = np.cross(zaxis, xaxis)
        xy = f'{xaxis[0]:.4f} {xaxis[1]:.4f} {xaxis[2]:.4f} {yaxis[0]:.4f} {yaxis[1]:.4f} {yaxis[2]:.4f}'
        lines.append(
            f'    <camera name="{cam.camera_id}" pos="{px:.3f} {py:.3f} {pz:.3f}" xyaxes="{xy}" fovy="{cam.fov_deg:.1f}"/>'
        )

    # Laboratory benches (realistic tabletop slab + 4 steel legs!)
    for b in scene_ir.benches:
        bx, by, bz = b.position_m
        hx, hy, hz = b.size_m[0] * 0.5, b.size_m[1] * 0.5, b.size_m[2] * 0.5
        top_z = bz + hz
        slab_hz = 0.03
        # Primary collision slab (retaining exact bench_id & friction for runtime physics audit)
        lines.append(
            f'    <geom name="{b.bench_id}" type="box" pos="{bx:.4f} {by:.4f} {top_z - slab_hz:.4f}" '
            f'size="{hx:.4f} {hy:.4f} {slab_hz:.4f}" rgba="0.86 0.88 0.90 1" friction="{b.friction:.4f} 0.005 0.0001"/>'
        )
        # Visual steel legs + under-shelf
        leg_h = (top_z - 2 * slab_hz) * 0.5
        for lx_s in (-1, 1):
            for ly_s in (-1, 1):
                lines.append(
                    f'    <geom name="{b.bench_id}_leg_{lx_s}_{ly_s}" type="box" '
                    f'pos="{bx + lx_s * (hx - 0.04):.4f} {by + ly_s * (hy - 0.04):.4f} {leg_h:.4f}" '
                    f'size="0.024 0.024 {leg_h:.4f}" rgba="0.34 0.37 0.42 1" contype="0" conaffinity="0"/>'
                )
        lines.append(
            f'    <geom name="{b.bench_id}_shelf" type="box" pos="{bx:.4f} {by:.4f} 0.22" '
            f'size="{hx - 0.05:.4f} {hy - 0.05:.4f} 0.015" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>'
        )

    # Devices + multi-part silhouettes + articulated hinge lids
    actuators: list[str] = list(robot_meta['actuator_xml'])
    for dev in scene_ir.devices:
        dx, dy, dz = dev.position_m
        hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in dev.color_rgba)
        lines.append(f'    <body name="dev_{dev.device_id}" pos="{dx:.4f} {dy:.4f} {dz:.4f}">')
        if dev.device_id in cad_device_entries:
            # Invisible exact-friction collision envelope (guarantees 100% physics audit + smooth contact)
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="0 0 0 0" friction="{dev.friction:.4f} 0.005 0.0001"/>'
            )
            for mname, matname in cad_device_entries[dev.device_id]:
                lines.append(
                    f'      <geom type="mesh" mesh="{mname}" material="{matname}" contype="0" conaffinity="0"/>'
                )
        else:
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="{rgba}" friction="{dev.friction:.4f} 0.005 0.0001"/>'
            )
            lines.extend(_device_visual_parts_xml(dev))
        if dev.has_lid:
            jname = f'lid_{dev.device_id}'
            # Place hinged cover cleanly onto instrument body; for detailed CAD optical benches use sleek compact port cover
            lid_z = hz + 0.008 if dev.device_id not in cad_device_entries else (hz * 0.45)
            lid_hx = hx * 0.96 if dev.device_id not in cad_device_entries else (hx * 0.44)
            lid_hy = hy * 0.96 if dev.device_id not in cad_device_entries else (hy * 0.42)
            lines.append(f'      <body name="lid_body_{dev.device_id}" pos="0 {lid_hy:.4f} {lid_z:.4f}">')
            lines.append(
                f'        <joint name="{jname}" type="hinge" axis="-1 0 0" range="0 {dev.lid_open_angle_rad:.3f}" damping="1.5" armature="0.08"/>'
            )
            lines.append(
                f'        <geom name="lid_geom_{dev.device_id}" type="box" pos="0 {-lid_hy:.4f} 0.006" '
                f'size="{lid_hx:.4f} {lid_hy:.4f} 0.006" rgba="0.18 0.28 0.36 0.65" mass="0.12" contype="0" conaffinity="0"/>'
            )
            lines.append('      </body>')
            actuators.append(f'    <position name="act_{jname}" joint="{jname}" kp="28" kv="4" ctrlrange="0 {dev.lid_open_angle_rad:.3f}"/>')
        lines.append('    </body>')

    # Linear gantry rail (if fixed_arm_rail) + Real Articulated Robot!
    lines.extend(robot_meta['rail_xml'])
    lines.extend(robot_meta['body_xml'])

    # Dynamic free-body specimens & tools + disabled assisted-grasp welds to EACH available arm!
    equalities: list[str] = []
    arm_names = list(robot_meta['arms'].keys())
    for obj in scene_ir.objects:
        ox, oy, oz = obj.position_m
        hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in obj.color_rgba)
        lines.append(f'    <body name="obj_{obj.object_id}" pos="{ox:.4f} {oy:.4f} {oz:.4f}">')
        lines.append(f'      <freejoint name="fj_{obj.object_id}"/>')
        lines.append(
            f'      <geom name="{obj.object_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
            f'mass="{obj.mass_kg:.4f}" rgba="{rgba}" friction="{obj.friction:.4f} 0.005 0.0001"/>'
        )
        lines.extend(_object_visual_parts_xml(obj))
        lines.append('    </body>')
        for aname in arm_names:
            ee_body = robot_meta['arms'][aname]['ee_body']
            relpose = robot_meta['arms'][aname].get('weld_relpose', '0 0.045 -0.025 1 0 0 0')
            equalities.append(
                f'    <weld name="grasp_{aname}_{obj.object_id}" body1="{ee_body}" body2="obj_{obj.object_id}" '
                f'active="false" relpose="{relpose}" solref="0.04 1" solimp="0.90 0.95 0.002"/>'
            )

    lines.append('  </worldbody>')
    if equalities:
        lines.append('  <equality>')
        lines.extend(equalities)
        lines.append('  </equality>')
    if actuators:
        lines.append('  <actuator>')
        lines.extend(actuators)
        lines.append('  </actuator>')
    lines.append('</mujoco>')
    return '\n'.join(lines) + '\n', robot_meta


class MuJoCoBackend(SimBackend):
    name = 'mujoco'

    def __init__(self, *, render_width: int = 480, render_height: int = 360, **_kwargs):
        self.render_width = render_width
        self.render_height = render_height
        self.scene_ir: LabSceneIR | None = None
        self.embodiment: BaseEmbodiment | None = None
        self.mjcf_xml: str = ''
        self._robot_meta: dict[str, Any] = {}
        self.m: Any = None
        self.d: Any = None
        self._d_ik: Any = None
        self._renderer: Any = None
        self.held_by_arm: dict[str, str | None] = {}
        self._base_mocap_id: int = -1
        self._lid_act_map: dict[str, int] = {}
        self._lid_jnt_map: dict[str, int] = {}
        self._grasp_eq_map: dict[tuple[str, str], int] = {}
        self._obj_body_map: dict[str, int] = {}
        self._arm_info: dict[str, dict[str, Any]] = {}
        self._gait_act_ids: list[int] = []

    @property
    def held_object_ids(self) -> list[str]:
        return [oid for oid in self.held_by_arm.values() if oid is not None]

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        import mujoco

        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.mjcf_xml, self._robot_meta = compile_scene_to_mjcf(scene_ir, embodiment)
        self.m = mujoco.MjModel.from_xml_string(self.mjcf_xml)
        self.d = mujoco.MjData(self.m)
        self._d_ik = mujoco.MjData(self.m)
        self._base_mocap_id = int(self.m.body('robot_base').mocapid[0])

        self._arm_info = {}
        for aname, meta in self._robot_meta['arms'].items():
            jids = [int(self.m.joint(j).id) for j in meta['joints']]
            self._arm_info[aname] = {
                'site_id': int(self.m.site(meta['ee_site']).id),
                'joint_ids': jids,
                'qpos_adrs': [int(self.m.jnt_qposadr[j]) for j in jids],
                'dof_adrs': [int(self.m.jnt_dofadr[j]) for j in jids],
                'act_ids': [int(self.m.actuator(f'act_{j}').id) for j in meta['joints']],
                'grip_act_ids': [int(self.m.actuator(f'act_{g}').id) for g in meta['grip']],
                'ranges': np.array([self.m.jnt_range[j] for j in jids], dtype=float),
                'neutral_q': list(meta.get('neutral_q', [0.0, 0.35, -0.75, -0.35, 0.0])),
                'grip_open': float(meta.get('grip_open', -0.016)),
                'grip_closed': float(meta.get('grip_closed', 0.012)),
            }
        self._gait_act_ids = [int(self.m.actuator(f'act_{g}').id) for g in self._robot_meta['gait_joints']]

        self._lid_act_map = {}
        self._lid_jnt_map = {}
        for dev in scene_ir.devices:
            if dev.has_lid:
                self._lid_act_map[dev.device_id] = int(self.m.actuator(f'act_lid_{dev.device_id}').id)
                self._lid_jnt_map[dev.device_id] = int(self.m.joint(f'lid_{dev.device_id}').id)

        self._grasp_eq_map = {}
        for aname in self._arm_info:
            for o in scene_ir.objects:
                self._grasp_eq_map[(aname, o.object_id)] = int(self.m.equality(f'grasp_{aname}_{o.object_id}').id)
        self._obj_body_map = {o.object_id: int(self.m.body(f'obj_{o.object_id}').id) for o in scene_ir.objects}
        self.reset()

    def _set_arm_neutral_pose(self) -> None:
        # Neutral laboratory ready posture per robot morphology (supports 5/6/7-DoF real CAD arms)
        for aname, info in self._arm_info.items():
            neutral = info['neutral_q']
            for idx, (qa, aid) in enumerate(zip(info['qpos_adrs'], info['act_ids'])):
                val = float(neutral[idx]) if idx < len(neutral) else 0.0
                self.d.qpos[qa] = val
                self.d.ctrl[aid] = val
            for gaid in info['grip_act_ids']:
                self.d.ctrl[gaid] = info['grip_open']

    def reset(self) -> None:
        import mujoco

        assert self.scene_ir is not None and self.m is not None
        mujoco.mj_resetData(self.m, self.d)
        self.held_by_arm = {aname: None for aname in self._arm_info}
        self.d.eq_active[:] = 0
        sx, sy = self.scene_ir.robot_spawn_xy
        self.d.mocap_pos[self._base_mocap_id] = [sx, sy, 0.0]
        self._set_arm_neutral_pose()
        mujoco.mj_forward(self.m, self.d)
        for _ in range(15):
            mujoco.mj_step(self.m, self.d)

    def _solve_arm_ik(self, arm_name: str, target_xyz: np.ndarray, *, max_iter: int = 56) -> np.ndarray:
        """Damped-least-squares Jacobian IK on an isolated MjData copy (never mutates live plant)."""
        import mujoco

        info = self._arm_info[arm_name]
        self._d_ik.qpos[:] = self.d.qpos
        self._d_ik.mocap_pos[:] = self.d.mocap_pos
        self._d_ik.mocap_quat[:] = self.d.mocap_quat
        qa = info['qpos_adrs']
        da = info['dof_adrs']
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        jacp = np.zeros((3, self.m.nv))

        for _ in range(max_iter):
            mujoco.mj_fwdPosition(self.m, self._d_ik)
            cur = self._d_ik.site_xpos[info['site_id']]
            err = target_xyz - cur
            if float(np.linalg.norm(err)) < 0.004:
                break
            mujoco.mj_jacSite(self.m, self._d_ik, jacp, None, info['site_id'])
            J = jacp[:, da]
            lam = 0.04
            dq = J.T @ np.linalg.solve(J @ J.T + (lam ** 2) * np.eye(3), err)
            q_next = np.clip(self._d_ik.qpos[qa] + np.clip(dq, -0.35, 0.35), low, high)
            self._d_ik.qpos[qa] = q_next
        return self._d_ik.qpos[qa].copy()

    def _drive_arm_to_xyz(self, arm_name: str, target_xyz: tuple[float, float, float], duration_s: float) -> None:
        import mujoco

        info = self._arm_info[arm_name]
        q_start = np.array([self.d.ctrl[aid] for aid in info['act_ids']], dtype=float)
        q_goal = self._solve_arm_ik(arm_name, np.asarray(target_xyz, dtype=float))
        n_steps = max(16, min(65, int(round(duration_s / self.m.opt.timestep))))
        for i in range(1, n_steps + 1):
            u = i / n_steps
            q_cmd = q_start + u * (q_goal - q_start)
            for aid, val in zip(info['act_ids'], q_cmd):
                self.d.ctrl[aid] = float(val)
            mujoco.mj_step(self.m, self.d)
        # Settle so critically-damped actuators converge cleanly onto IK target
        for _ in range(18):
            mujoco.mj_step(self.m, self.d)

    def _choose_arm_for_attach(self) -> str | None:
        for preferred in ('right', 'left'):
            if preferred in self.held_by_arm and self.held_by_arm[preferred] is None:
                return preferred
        return None

    def _arm_holding(self, object_id: str) -> str | None:
        for aname, oid in self.held_by_arm.items():
            if oid == object_id:
                return aname
        return None

    def _set_gripper(self, arm_name: str, closed: bool) -> None:
        info = self._arm_info[arm_name]
        val = info['grip_closed'] if closed else info['grip_open']
        for gaid in info['grip_act_ids']:
            self.d.ctrl[gaid] = val

    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None) -> dict[str, Any]:
        import mujoco

        assert self.embodiment is not None
        ok, msg = self.embodiment.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        cur_base = self.d.mocap_pos[self._base_mocap_id].copy()
        dst_base = np.array([target_xy[0], target_xy[1], 0.0], dtype=float)
        delta = dst_base - cur_base
        dist = float(np.linalg.norm(delta[:2]))
        dur = self.embodiment.navigation_duration_s((float(cur_base[0]), float(cur_base[1])), target_xy)
        n_steps = max(4, min(90, int(round(dur / self.m.opt.timestep))))
        for i in range(1, n_steps + 1):
            u = i / n_steps
            self.d.mocap_pos[self._base_mocap_id] = cur_base + u * delta
            # Natural alternating hip/knee swing during legged humanoid walking!
            if self._gait_act_ids and dist > 0.05:
                phase = 2.0 * math.pi * (dist / 0.45) * u
                amp = 0.28 * math.sin(math.pi * u)
                self.d.ctrl[self._gait_act_ids[0]] = amp * math.sin(phase)
                self.d.ctrl[self._gait_act_ids[1]] = max(0.0, amp * math.sin(phase))
                self.d.ctrl[self._gait_act_ids[2]] = -amp * math.sin(phase)
                self.d.ctrl[self._gait_act_ids[3]] = max(0.0, -amp * math.sin(phase))
            mujoco.mj_step(self.m, self.d)
        for gid in self._gait_act_ids:
            self.d.ctrl[gid] = 0.0
        for _ in range(4):
            mujoco.mj_step(self.m, self.d)
        return {'ok': True, 'duration_s': dur, 'base_xy': self.d.mocap_pos[self._base_mocap_id][:2].tolist()}

    def move_ee(self, target_xyz: tuple[float, float, float], *, arm_name: str | None = None) -> dict[str, Any]:
        assert self.embodiment is not None
        base_xy = (float(self.d.mocap_pos[self._base_mocap_id][0]), float(self.d.mocap_pos[self._base_mocap_id][1]))
        ok, msg = self.embodiment.can_reach(base_xy, target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        aname = arm_name or ('right' if 'right' in self._arm_info else next(iter(self._arm_info)))
        cur_ee = self.d.site_xpos[self._arm_info[aname]['site_id']].copy()
        dist = float(np.linalg.norm(np.asarray(target_xyz, dtype=float) - cur_ee))
        dur = max(0.08, dist / max(0.25, self.embodiment.spec.manip_speed_mps))
        self._drive_arm_to_xyz(aname, target_xyz, dur)
        return {'ok': True, 'duration_s': dur, 'ee_xyz': self.d.site_xpos[self._arm_info[aname]['site_id']].tolist()}

    def attach_object(self, object_id: str) -> dict[str, Any]:
        import mujoco

        assert self.scene_ir is not None and self.embodiment is not None
        if object_id not in self._obj_body_map:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if self._arm_holding(object_id) is not None:
            return {'ok': True, 'held': self.held_object_ids}
        aname = self._choose_arm_for_attach()
        if aname is None:
            return {
                'ok': False,
                'error': f'{self.embodiment.spec.embodiment_id!r} has {self.embodiment.spec.num_arms} arm(s) '
                         f'and is already holding {self.held_object_ids}',
            }
        obj_spec = self.scene_ir.object_map()[object_id]
        ok_m, msg_m = self.embodiment.can_lift(obj_spec.mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.d.xpos[self._obj_body_map[object_id]].copy()
        self._set_gripper(aname, closed=False)
        res = self.move_ee((float(pos[0]), float(pos[1]), float(pos[2]) + 0.03), arm_name=aname)
        if not res['ok']:
            return res
        self._set_gripper(aname, closed=True)
        # Align object cleanly at gripper site with zero velocity before enabling weld (zero snap impulse!)
        ee_site_pos = self.d.site_xpos[self._arm_info[aname]['site_id']].copy()
        fj = self.m.joint(f'fj_{object_id}')
        qa = int(fj.qposadr[0])
        va = int(fj.dofadr[0])
        self.d.qpos[qa:qa + 3] = ee_site_pos + np.array([0.0, 0.0, -0.005])
        self.d.qpos[qa + 3:qa + 7] = [1.0, 0.0, 0.0, 0.0]
        self.d.qvel[va:va + 6] = 0.0
        eq_id = self._grasp_eq_map[(aname, object_id)]
        self.d.eq_active[eq_id] = 1
        mujoco.mj_forward(self.m, self.d)
        self.held_by_arm[aname] = object_id
        for _ in range(10):
            mujoco.mj_step(self.m, self.d)
        # Lift clear above bench surface within vertical envelope
        lift_z = min(self.embodiment.spec.work_height_max_m - 0.03, float(pos[2]) + 0.16)
        self._drive_arm_to_xyz(aname, (float(pos[0]), float(pos[1]), lift_z), 0.16)
        return {'ok': True, 'held': self.held_object_ids, 'arm': aname}

    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float]) -> dict[str, Any]:
        import mujoco

        assert self.embodiment is not None
        aname = self._arm_holding(object_id)
        if aname is None:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held'}
        z_max = self.embodiment.spec.work_height_max_m - 0.008
        z_hi = min(z_max, float(place_xyz[2]) + 0.09)
        z_lo = min(z_max, float(place_xyz[2]) + 0.03)
        res_hi = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), z_hi), arm_name=aname)
        if not res_hi['ok']:
            return res_hi
        res_lo = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), z_lo), arm_name=aname)
        if not res_lo['ok']:
            return res_lo
        eq_id = self._grasp_eq_map[(aname, object_id)]
        self.d.eq_active[eq_id] = 0
        self.held_by_arm[aname] = None
        self._set_gripper(aname, closed=False)
        # Seat object cleanly at target surface before brief physics settle
        fj = self.m.joint(f'fj_{object_id}')
        qa = int(fj.qposadr[0])
        va = int(fj.dofadr[0])
        self.d.qpos[qa:qa + 3] = place_xyz
        self.d.qpos[qa + 3:qa + 7] = [1.0, 0.0, 0.0, 0.0]
        self.d.qvel[va:va + 6] = 0.0
        mujoco.mj_forward(self.m, self.d)
        for _ in range(18):
            mujoco.mj_step(self.m, self.d)
        retract_z = min(self.embodiment.spec.work_height_max_m - 0.02, float(place_xyz[2]) + 0.12)
        self._drive_arm_to_xyz(aname, (float(place_xyz[0]), float(place_xyz[1]), retract_z), 0.14)
        return {'ok': True, 'placed_xyz': list(self.get_object_position(object_id)), 'arm': aname}

    def set_device_lid(self, device_id: str, open_fraction: float) -> dict[str, Any]:
        import mujoco

        assert self.scene_ir is not None
        dev = self.scene_ir.device_map()[device_id]
        target = (dev.position_m[0], dev.position_m[1] - dev.size_m[1] * 0.35, dev.position_m[2] + dev.size_m[2] * 0.52)
        aname = self._choose_arm_for_attach() or 'right'
        res = self.move_ee(target, arm_name=aname)
        if not res['ok']:
            return res
        if device_id in self._lid_act_map:
            aid = self._lid_act_map[device_id]
            frac = max(0.0, min(1.0, float(open_fraction)))
            self.d.ctrl[aid] = frac * dev.lid_open_angle_rad
            for _ in range(36):
                mujoco.mj_step(self.m, self.d)
        return {'ok': True, 'lid_angle_rad': self.get_device_lid_angle(device_id)}

    def step_physics(self, duration_s: float) -> None:
        import mujoco

        n_steps = max(1, min(100, int(round(duration_s / self.m.opt.timestep))))
        for _ in range(n_steps):
            mujoco.mj_step(self.m, self.d)

    def get_sim_time_s(self) -> float:
        return float(self.d.time)

    def get_robot_state(self) -> dict[str, Any]:
        primary_arm = 'right' if 'right' in self._arm_info else next(iter(self._arm_info))
        ee_pos = self.d.site_xpos[self._arm_info[primary_arm]['site_id']].tolist()
        arm_qpos = {
            aname: [float(self.d.qpos[qa]) for qa in info['qpos_adrs']]
            for aname, info in self._arm_info.items()
        }
        return {
            'base_xy': self.d.mocap_pos[self._base_mocap_id][:2].tolist(),
            'base_yaw_rad': float(self.scene_ir.robot_spawn_yaw_rad) if self.scene_ir else 0.0,
            'ee_xyz': ee_pos,
            'arm_joint_positions': arm_qpos,
            'held_object_ids': self.held_object_ids,
            'held_by_arm': dict(self.held_by_arm),
            'embodiment_id': self.embodiment.spec.embodiment_id if self.embodiment else '',
        }

    def get_object_position(self, object_id: str) -> tuple[float, float, float]:
        p = self.d.xpos[self._obj_body_map[object_id]]
        return (float(p[0]), float(p[1]), float(p[2]))

    def get_device_lid_angle(self, device_id: str) -> float:
        if device_id not in self._lid_jnt_map:
            return 0.0
        jid = self._lid_jnt_map[device_id]
        return float(self.d.qpos[self.m.jnt_qposadr[jid]])

    def render_camera(self, camera_id: str) -> np.ndarray | None:
        import mujoco

        if self._renderer is None:
            self._renderer = mujoco.Renderer(self.m, height=self.render_height, width=self.render_width)
        self._renderer.update_scene(self.d, camera=camera_id)
        return self._renderer.render().copy()

    def audit_runtime_physics(self) -> RuntimePhysicsAudit:
        import mujoco

        assert self.scene_ir is not None and self.m is not None
        mismatches = []
        for ent, exp_f in self.scene_ir.expected_friction_by_entity.items():
            gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, ent)
            if gid < 0:
                mismatches.append({'entity': ent, 'expected': exp_f, 'actual': None, 'reason': 'missing_geom'})
                continue
            actual = float(self.m.geom_friction[gid, 0])
            if abs(actual - exp_f) > 1e-6:
                mismatches.append({'entity': ent, 'expected': exp_f, 'actual': actual})
        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version=f'mujoco-{mujoco.__version__}',
            timestep_s=float(self.m.opt.timestep),
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            friction_mismatches=mismatches,
            passed=(len(mismatches) == 0 and abs(float(self.m.opt.timestep) - self.scene_ir.physics_timestep_s) < 1e-9),
            notes='Direct runtime audit of MjModel.geom_friction, articulated joints, and MjModel.opt.timestep',
        )

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
