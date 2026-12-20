"""MuJoCo 3.x physics backend compiling LabSceneIR + single or multi-robot deployments to MJCF.

Capabilities:
  - Single-robot (`all_mobile` / `single_robot`) AND Multi-Robot Hybrid Workcells (`hybrid_workcell`:
    1..N rear-mounted fixed Franka Panda workcell arms + 1 flexible mobile/humanoid courier robot)
  - Official high-detail Menagerie CAD robots + 22 extracted Blender `.glb` CAD lab instruments
  - Real Damped-Least-Squares Jacobian IK with nullspace elbow-up posture regularization
  - Clearance-aware 3-stage collision-free Cartesian arm transit (lift -> overhead transit -> descend)
    plus pre-navigation arm retract and object-aware fingertip grasp standoff
  - Live robot-vs-environment collision detection (`contype="2" conaffinity="4"` vs benches/devices
    `contype="4" conaffinity="3"`) integrated into `audit_runtime_physics()` (anti-clipping + anti-Issue-#83)
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from sciencegym.assets.glb_extractor import find_lab_meshes_root
from sciencegym.assets.labware_catalog import classify_labware_shape, get_labware_spec, load_labware_asset_contract
from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.embodiments.catalog import create_embodiment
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


def _object_visual_parts_xml(obj: DynamicObjectIR) -> tuple[list[str], bool]:
    """Generate recognizable 3D labware / specimen / tool visual parts around collision proxy.

    Returns `(visual_geom_lines, hide_collision_box)` so glass vials, NMR tubes, and metallic
    coupons render as authentic laboratory containers rather than opaque rectangular bricks.
    """
    shape = classify_labware_shape(obj.object_id, obj.name, obj.kind)
    oid_lo = f'{obj.object_id} {obj.name}'.lower()
    hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
    lines: list[str] = []
    hide_proxy = False
    if shape == 'microplate_96':
        for ix in range(4):
            for iy in range(3):
                wx = (-0.60 + 0.40 * ix) * hx
                wy = (-0.52 + 0.52 * iy) * hy
                lines.append(
                    f'      <geom name="{obj.object_id}_w_{ix}_{iy}" type="cylinder" pos="{wx:.4f} {wy:.4f} {hz + 0.001:.4f}" '
                    f'size="{hx * 0.12:.4f} 0.0015" mass="0" rgba="0.22 0.54 0.86 0.88" contype="0" conaffinity="0"/>'
                )
    elif shape in {'beaker', 'flask', 'conical_vial'} or any(t in oid_lo for t in ('vial', 'tube', 'nmr', 'electrolyte', 'aliquot')):
        hide_proxy = True
        r = max(hx, hy) * 0.90
        is_nmr = ('nmr' in oid_lo) or ('tube' in oid_lo)
        liq_col = '0.18 0.58 0.82 0.86' if 'anodic' in oid_lo else ('0.86 0.62 0.22 0.84' if 'cathodic' in oid_lo else '0.26 0.68 0.88 0.84')
        cap_col = '0.82 0.22 0.20 1.0' if is_nmr else '0.12 0.34 0.68 1.0'
        # Clear borosilicate glass body (mass="0" so collision proxy preserves exact rigid-body inertia!)
        lines.append(
            f'      <geom name="{obj.object_id}_glass" type="cylinder" pos="0 0 {-hz * 0.08:.4f}" '
            f'size="{r:.4f} {hz * 0.86:.4f}" mass="0" rgba="0.80 0.90 0.96 0.42" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_base" type="cylinder" pos="0 0 {-hz * 0.90:.4f}" '
            f'size="{r * 0.98:.4f} {max(0.002, hz * 0.08):.4f}" mass="0" rgba="0.86 0.93 0.98 0.72" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_liq" type="cylinder" pos="0 0 {-hz * 0.34:.4f}" '
            f'size="{r * 0.84:.4f} {hz * 0.48:.4f}" mass="0" rgba="{liq_col}" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_label" type="cylinder" pos="0 0 {hz * 0.12:.4f}" '
            f'size="{r * 1.015:.4f} {hz * 0.24:.4f}" mass="0" rgba="0.96 0.97 0.98 0.95" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_neck" type="cylinder" pos="0 0 {hz * 0.76:.4f}" '
            f'size="{r * 0.64:.4f} {max(0.003, hz * 0.10):.4f}" mass="0" rgba="0.76 0.80 0.84 0.92" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_cap" type="cylinder" pos="0 0 {hz * 0.90:.4f}" '
            f'size="{r * 0.78:.4f} {max(0.004, hz * 0.14):.4f}" mass="0" rgba="{cap_col}" contype="0" conaffinity="0"/>'
        )
    elif shape in {'petri_dish', 'wafer_disc', 'gold_reference'}:
        hide_proxy = True
        r = max(hx, hy)
        col = '0.88 0.72 0.22 1' if shape == 'gold_reference' else ('0.28 0.36 0.52 1' if shape == 'wafer_disc' else '0.92 0.80 0.84 0.85')
        lines.append(
            f'      <geom name="{obj.object_id}_disc" type="cylinder" pos="0 0 0" '
            f'size="{r:.4f} {hz:.4f}" mass="0" rgba="{col}" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_rim" type="cylinder" pos="0 0 {-hz * 0.65:.4f}" '
            f'size="{r * 1.03:.4f} {max(0.001, hz * 0.35):.4f}" mass="0" rgba="0.76 0.78 0.82 1" contype="0" conaffinity="0"/>'
        )
    elif any(t in oid_lo for t in ('coupon', 'catalyst', 'electrode', 'substrate', 'film')):
        hide_proxy = True
        top_col = '0.22 0.26 0.34 1' if ('co3o4' in oid_lo or 'catalyst' in oid_lo) else '0.86 0.88 0.90 1'
        lines.append(
            f'      <geom name="{obj.object_id}_carrier" type="box" pos="0 0 {-hz * 0.22:.4f}" '
            f'size="{hx:.4f} {hy:.4f} {hz * 0.72:.4f}" mass="0" rgba="0.78 0.80 0.84 1" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'      <geom name="{obj.object_id}_film" type="box" pos="0 0 {hz * 0.64:.4f}" '
            f'size="{hx * 0.82:.4f} {hy * 0.82:.4f} {max(0.0015, hz * 0.34):.4f}" mass="0" rgba="{top_col}" contype="0" conaffinity="0"/>'
        )
    elif shape == 'micropipette':
        lines.extend([
            f'      <geom name="{obj.object_id}_tip" type="cylinder" pos="0 {hy + 0.015:.4f} 0" quat="0.7071 0.7071 0 0" '
            f'size="0.004 0.022" mass="0" rgba="0.92 0.94 0.96 0.9" contype="0" conaffinity="0"/>',
            f'      <geom name="{obj.object_id}_plunger" type="cylinder" pos="0 {-hy - 0.010:.4f} 0" quat="0.7071 0.7071 0 0" '
            f'size="0.008 0.012" mass="0" rgba="0.88 0.30 0.22 1" contype="0" conaffinity="0"/>',
        ])
    return lines, hide_proxy


def control_faces_xml(device_id: str, art: dict, scale: float) -> dict[str, str]:
    """Emit only explicitly modeled contact surfaces, with no synthetic key travel."""
    faces = art.get("control_faces")
    if faces is None:
        return {}
    buttons = art.get("buttons_local_m") or {}
    moving = (art.get('door_mechanism') or {}).get('buttons_local_m') or {}
    buttons = {key: value for key, value in buttons.items() if key not in moving}
    if set(faces) != set(buttons) or not np.isfinite(scale) or scale <= 0:
        raise ValueError("Physical control faces must match the button map and have positive scale")
    if not faces:
        return {}
    normal = np.asarray(art["control_outward_normal"], dtype=float)
    if normal.shape != (3,) or not np.isclose(np.linalg.norm(normal), 1., atol=1e-6):
        raise ValueError("Expected unit control normal")
    result = {}
    for key, face in faces.items():
        if not key.replace("_", "").isalnum():
            raise ValueError("Unsafe control identifier")
        half_depth = face["depth_m"] / 2
        center = (np.asarray(buttons[key], dtype=float) - normal * half_depth) * scale
        if "radius_m" in face:
            kind = "cylinder"
            size = np.array([face["radius_m"], half_depth]) * scale
        else:
            if abs(normal[0]) > 1e-8:
                raise ValueError("Rectangular keys require a horizontal local X axis")
            kind = "box"
            size = np.array([face["width_m"]/2, face["height_m"]/2, half_depth]) * scale
        if center.shape != (3,) or not np.isfinite(center).all() or not np.isfinite(size).all() or min(size) <= 0:
            raise ValueError("Invalid physical control geometry")
        name = f"{device_id}_control_{key}"
        pos, axis, dims = (" ".join(f"{v:.10g}" for v in vec) for vec in (center, normal, size))
        result[name] = (
            f'<geom name="{name}" type="{kind}" pos="{pos}" zaxis="{axis}" size="{dims}" '
            # Stiff face on a fixed support. This bounds numerical penetration,
            # without modeling switch travel or a calibrated force threshold.
            'solref=".002 1" solmix="100" solimp=".99 .99 .0001" '
            'contype="4" conaffinity="3" rgba="0 0 0 0"/>'
        )
    return result


def _contact_ids(contact) -> tuple[int, int]:
    """Reserve negative obstacle IDs for flexes, whose native geom entry is -1."""
    a, b = int(contact.geom1), int(contact.geom2)
    return (a if a >= 0 else -1 - int(contact.flex[0]),
            b if b >= 0 else -1 - int(contact.flex[1]))


def collect_control_loads(model, data, controls, hands, loads):
    """Record force-bearing key contacts from the selected hand during this move."""
    import mujoco

    step_loads = {}
    for index, c in enumerate(data.contact):
        a, b = map(int, c.geom)
        if a in controls:
            a, b = b, a
        if a not in hands or b not in controls or c.efc_address < 0:
            continue
        wrench = np.empty(6)
        mujoco.mj_contactForce(model, data, index, wrench)
        if not np.isfinite(wrench).all():
            raise ValueError("Invalid contact force")
        if wrench[0] > 0:
            key = controls[b]
            step_loads[key] = step_loads.get(key, 0.) + float(wrench[0])
    for key, total in step_loads.items():
        loads[key] = max(loads.get(key, 0.), total)
    return step_loads


def device_contact_xml(dev: DeviceIR, art: dict, sc: float) -> dict[str, str]:
    """Stationary enclosure and key contacts shared by scene compilation and diagnostics."""
    hx, hy, hz = (v / 2 for v in dev.size_m)
    result = {}
    cboxes = art.get('collision_boxes_local') or [{'pos': [0.0, 0.0, 0.0], 'half_size': [hx / sc, hy / sc, hz / sc]}]
    for cb_i, cb in enumerate(cboxes):
        gname = dev.device_id if cb_i == 0 else f'{dev.device_id}_wall_{cb_i}'
        cp = [c * sc for c in cb['pos']]
        # Preserve thin fascia strips. Enlarging them can bury protruding keys.
        min_half = 1e-6 if art.get("control_faces") else .005
        ch = [max(min_half, c * sc) for c in cb['half_size']]
        result[gname] = (
            f'      <geom name="{gname}" type="box" pos="{cp[0]:.4f} {cp[1]:.4f} {cp[2]:.4f}" '
            f'size="{ch[0]:.4f} {ch[1]:.4f} {ch[2]:.4f}" rgba="0 0 0 0" '
            f'friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
        )
    result.update(control_faces_xml(dev.device_id, art, sc))
    return result


def _device_visual_parts_xml(dev: DeviceIR) -> list[str]:
    """Generate recognizable multi-part 3D laboratory equipment geometry per instrument type."""
    hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
    dt = dev.device_type
    lines: list[str] = []

    if dev.port_local_offset_m is not None:
        px, py, _ = dev.port_local_offset_m
        lines.append(
            f'      <geom name="{dev.device_id}_port" type="cylinder" pos="{px:.4f} {py:.4f} {hz + 0.002:.4f}" '
            f'size="{min(hx, hy) * 0.34:.4f} 0.003" rgba="0.14 0.16 0.20 1" contype="0" conaffinity="0"/>'
        )

    if dt == 'ftir_spectrometer':
        lines.append(
            f'      <geom name="{dev.device_id}_console" type="box" pos="0 {-hy - 0.010:.4f} {-hz * 0.15:.4f}" '
            f'size="{hx * 0.82:.4f} 0.012 {hz * 0.45:.4f}" rgba="0.16 0.19 0.24 1" contype="0" conaffinity="0"/>'
        )
    elif dt == 'uv_vis_spectrometer':
        lines.append(
            f'      <geom name="{dev.device_id}_screen" type="box" pos="{-hx * 0.3:.4f} {-hy - 0.008:.4f} {hz * 0.1:.4f}" '
            f'size="{hx * 0.38:.4f} 0.008 {hz * 0.32:.4f}" rgba="0.10 0.28 0.46 1" contype="0" conaffinity="0"/>'
        )
    elif dt == 'optical_microscope':
        lines.extend([
            f'      <geom name="{dev.device_id}_pillar" type="box" pos="0 {hy * 0.55:.4f} {hz + 0.09:.4f}" '
            f'size="0.045 0.045 0.09" rgba="0.86 0.88 0.90 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_arm" type="box" pos="0 {hy * 0.15:.4f} {hz + 0.16:.4f}" '
            f'size="0.042 {hy * 0.48:.4f} 0.028" rgba="0.84 0.86 0.88 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_turret" type="cylinder" pos="0 {-hy * 0.10:.4f} {hz + 0.11:.4f}" '
            f'size="0.036 0.025" rgba="0.18 0.20 0.24 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'pipetting_station':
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
        lines.extend([
            f'      <geom name="{dev.device_id}_col_l" type="cylinder" pos="{-hx * 0.72:.4f} 0 {hz + 0.10:.4f}" '
            f'size="0.022 0.10" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_col_r" type="cylinder" pos="{hx * 0.72:.4f} 0 {hz + 0.10:.4f}" '
            f'size="0.022 0.10" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_crosshead" type="box" pos="0 0 {hz + 0.18:.4f}" '
            f'size="{hx * 0.85:.4f} 0.045 0.028" rgba="0.20 0.34 0.54 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'incubator', 'vacuum_oven'}:
        lines.extend([
            f'      <geom name="{dev.device_id}_glass" type="box" pos="0 {-hy - 0.006:.4f} {-hz * 0.06:.4f}" '
            f'size="{hx * 0.70:.4f} 0.006 {hz * 0.58:.4f}" rgba="0.58 0.74 0.82 0.55" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_status" type="box" pos="0 {-hy - 0.008:.4f} {hz * 0.74:.4f}" '
            f'size="{hx * 0.65:.4f} 0.008 0.022" rgba="0.14 0.18 0.22 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'hotplate_stirrer':
        lines.extend([
            f'      <geom name="{dev.device_id}_ceramic" type="box" pos="0 0 {hz + 0.005:.4f}" '
            f'size="{hx * 0.86:.4f} {hy * 0.82:.4f} 0.006" rgba="0.94 0.94 0.96 1" contype="0" conaffinity="0"/>',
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
    elif dt in {'pcr_thermocycler', 'centrifuge', 'spin_coater'}:
        lines.extend([
            f'      <geom name="{dev.device_id}_lcd" type="box" pos="0 {-hy - 0.008:.4f} {-hz * 0.08:.4f}" '
            f'size="{hx * 0.62:.4f} 0.008 {hz * 0.38:.4f}" rgba="0.12 0.30 0.48 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_ring" type="cylinder" pos="0 {-hy * 0.14:.4f} {hz + 0.003:.4f}" '
            f'size="{min(hx, hy) * 0.46:.4f} 0.004" rgba="0.30 0.36 0.44 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'xrd_diffractometer':
        lines.extend([
            f'      <geom name="{dev.device_id}_win" type="box" pos="{-hx * 0.14:.4f} {-hy - 0.007:.4f} {hz * 0.12:.4f}" '
            f'size="{hx * 0.56:.4f} 0.007 {hz * 0.46:.4f}" rgba="0.12 0.18 0.24 0.92" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_gonio" type="cylinder" pos="0 {-hy * 0.14:.4f} {hz + 0.003:.4f}" '
            f'size="{min(hx, hy) * 0.42:.4f} 0.005" rgba="0.72 0.76 0.80 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_screen" type="box" pos="{hx * 0.66:.4f} {-hy - 0.008:.4f} {hz * 0.16:.4f}" '
            f'size="{hx * 0.22:.4f} 0.008 {hz * 0.34:.4f}" rgba="0.08 0.38 0.56 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_trim" type="box" pos="0 {-hy - 0.006:.4f} {-hz * 0.66:.4f}" '
            f'size="{hx * 0.94:.4f} 0.006 {hz * 0.12:.4f}" rgba="0.18 0.32 0.44 1" contype="0" conaffinity="0"/>',
        ])
    elif dt == 'nmr_spectrometer':
        lines.extend([
            f'      <geom name="{dev.device_id}_turret" type="cylinder" pos="0 {-hy * 0.14:.4f} {hz + 0.005:.4f}" '
            f'size="{min(hx, hy) * 0.38:.4f} 0.006" rgba="0.22 0.44 0.64 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_screen" type="box" pos="{-hx * 0.22:.4f} {-hy - 0.008:.4f} {hz * 0.14:.4f}" '
            f'size="{hx * 0.48:.4f} 0.008 {hz * 0.36:.4f}" rgba="0.10 0.26 0.42 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_stripe" type="box" pos="0 {-hy - 0.006:.4f} {-hz * 0.68:.4f}" '
            f'size="{hx * 0.92:.4f} 0.006 {hz * 0.12:.4f}" rgba="0.16 0.48 0.54 1" contype="0" conaffinity="0"/>',
        ])
    elif dt in {'hplc_chromatograph', 'tube_furnace', 'microfluidic_pump', 'acoustic_rig'}:
        lines.extend([
            f'      <geom name="{dev.device_id}_panel" type="box" pos="0 {-hy - 0.008:.4f} {hz * 0.08:.4f}" '
            f'size="{hx * 0.76:.4f} 0.008 {hz * 0.44:.4f}" rgba="0.14 0.22 0.30 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_disp" type="box" pos="{-hx * 0.28:.4f} {-hy - 0.013:.4f} {hz * 0.12:.4f}" '
            f'size="{hx * 0.34:.4f} 0.004 {hz * 0.26:.4f}" rgba="0.12 0.54 0.76 1" contype="0" conaffinity="0"/>',
        ])
    else:
        lines.extend([
            f'      <geom name="{dev.device_id}_bezel" type="box" pos="0 {-hy - 0.007:.4f} 0" '
            f'size="{hx * 0.76:.4f} 0.007 {hz * 0.50:.4f}" rgba="0.18 0.22 0.27 1" contype="0" conaffinity="0"/>',
        ])
    return lines


def _compute_object_weld_relpose(arm_meta: dict[str, Any], obj: DynamicObjectIR) -> str:
    """Compute zero-clipping fingertip grasp standoff `relpose` per robot wrist frame and object geometry."""
    mode = arm_meta.get('grasp_mode')
    sx, sy, sz = obj.size_m
    if not mode:
        return str(arm_meta.get('weld_relpose', '0 0.045 -0.025 1 0 0 0'))
    kind = mode[0]
    if kind == 'z+':
        # Downward-facing parallel gripper (Franka Panda, UR5e + Robotiq): object hangs cleanly below fingertips
        z_off = float(mode[1]) + sz * 0.5 + 0.008
        return f'0 0 {z_off:.4f} 1 0 0 0'
    if kind == 'x+z-':
        # Forward-facing humanoid Dex3-1 hand (Unitree G1): hold cleanly at fingertip pad clear of palm
        x_off = float(mode[1]) + max(sx, sy) * 0.32 + 0.014
        y_off = float(mode[2])
        z_off = -sz * 0.5 - 0.008
        return f'{x_off:.4f} {y_off:.4f} {z_off:.4f} 1 0 0 0'
    if kind == 'z-':
        y_off = float(mode[1])
        z_off = float(mode[2]) - sz * 0.5 - 0.008
        return f'0 {y_off:.4f} {z_off:.4f} 1 0 0 0'
    return str(arm_meta.get('weld_relpose', '0 0.045 -0.025 1 0 0 0'))


def _dedupe_asset_lines(raw_lines: list[str]) -> list[str]:
    """Deduplicate shared `<mesh>` and `<material>` XML declarations across multiple robots."""
    out: list[str] = []
    seen: set[str] = set()
    for line in raw_lines:
        key = line.strip()
        if key not in seen:
            seen.add(key)
            out.append(line)
    return out


def _labware_contact_xml(obj: DynamicObjectIR, art: dict[str, Any]) -> list[str]:
    """Use authored SI component frames without the generic box mass/size floors."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return ' '.join(f'{x:.12g}' for x in values)

    parts = []
    if inertia := art.get('inertial_local'):
        parts.append(ET.Element('inertial', mass=str(inertia['mass']), pos=vec(inertia['pos']),
                                diaginertia=vec(inertia['diaginertia'])))
    for i, shape in enumerate(art['collision_geoms_local']):
        name = obj.object_id if i == 0 else f"{obj.object_id}_{shape['name']}"
        geom = ET.Element('geom', name=name, type=shape['type'], pos=vec(shape['pos']),
                          size=vec(shape['size']), solref=vec(art['solref']), solimp=vec(art['solimp']),
                          rgba='0 0 0 0', friction=f'{obj.friction} .005 .0001', contype='1', conaffinity='5')
        if 'mass' in shape:
            geom.set('mass', str(shape['mass']))
        parts.append(geom)
    for name, pos in art['sites_local_m'].items():
        parts.append(ET.Element('site', name=f'{obj.object_id}__{name}', pos=vec(pos),
                                rgba='0 0 0 0', size='.0006', group='4'))
    return [ET.tostring(node, encoding='unicode') for node in parts]


def compile_scene_to_mjcf(scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> tuple[str, dict[str, Any]]:
    """Compile LabSceneIR + single or multi-robot deployment into MuJoCo MJCF with collision bitmasks."""
    import xml.etree.ElementTree as ET
    from sciencegym.assets.articulated_contract import load_articulated_instrument, operation_mjcf

    dt = scene_ir.physics_timestep_s
    variants = {}
    for obj in scene_ir.objects:
        variant = obj.labware_variant
        if variant is None:
            continue
        spec = get_labware_spec(variant)
        art = load_labware_asset_contract(variant)
        if not art or art.get('kind') != variant or not art.get('collision_geoms_local'):
            raise FileNotFoundError(f'Missing mechanical labware asset: {variant}/asset.json')
        mass = (art['inertial_local']['mass'] if art.get('inertial_local') else
                sum(g['mass'] for g in art['collision_geoms_local']))
        if (tuple(obj.size_m) != tuple(art['real_dimensions_m']) or tuple(obj.size_m) != spec.default_size_m
                or not math.isclose(mass, obj.mass_kg)):
            raise ValueError(f'{obj.object_id} must use {variant} dimensions and mass without scaling')
        variants[obj.object_id] = art
        dt = min(dt, art['timestep_s'])
    operations, operation_meta = {}, {}
    flex_options = {}
    for dev in scene_ir.devices:
        art = load_articulated_instrument(dev.device_type)
        if art and art.get('operation_model'):
            model, meta = operation_mjcf(art, dev.device_id, dev.position_m)
            # Native volumetric seals need their authored discrete integrator.
            if model.find('.//flexcomp') is not None:
                for key in ('integrator', 'cone', 'impratio', 'solver', 'iterations', 'tolerance'):
                    value = model.find('option').get(key)
                    if value is not None and flex_options.setdefault(key, value) != value:
                        raise ValueError(f'Conflicting flex solver option {key} on {dev.device_id}')
            # Keep the explicitly surveyed membrane faces that were supplied
            # separately from the loading mechanism. Never duplicate a moving cap.
            for surface, body in ((art, model.find('worldbody/frame/body')),
                                  (art.get('door_mechanism') or {}, None)):
                if not surface.get('control_faces'):
                    continue
                if body is None:
                    body = next(b for b in model.iter('body')
                                if any(j.get('name') == meta['lid_joint'] for j in b.findall('joint')))
                for name, xml in control_faces_xml(dev.device_id, surface, 1.).items():
                    if name not in meta['contact_geoms']:
                        face = ET.fromstring(xml)
                        face.set('mass', '0')
                        body.append(face)
                        meta['contact_geoms'].append(name)
            operations[dev.device_id] = model
            operation_meta[dev.device_id] = meta
            dt = min(dt, meta['timestep_s'])
    room_x, room_y, room_z = scene_ir.room_size_m

    # Build 1 (legacy single robot) or N (multi-robot hybrid_workcell) articulated robot descriptors
    robots_meta: dict[str, dict[str, Any]] = {}
    primary_robot_id = 'robot_0'
    all_asset_lines: list[str] = []
    all_rail_lines: list[str] = []
    all_body_lines: list[str] = []
    all_act_lines: list[str] = []
    all_col_geoms: list[str] = []

    if scene_ir.robots:
        # Pick mobile/generalist robot as primary camera carrier when present
        prim_idx = next(
            (i for i, rp in enumerate(scene_ir.robots) if rp.role != 'fixed_workcell'),
            0,
        )
        primary_robot_id = scene_ir.robots[prim_idx].robot_id
        for idx, rp in enumerate(scene_ir.robots):
            r_emb = embodiment if (len(scene_ir.robots) == 1 and rp.embodiment_id == embodiment.spec.embodiment_id) else create_embodiment(rp.embodiment_id)
            r_emb.bind_spawn(rp.spawn_xy)
            rm = r_emb.build_articulated_mjcf(
                rp.spawn_xy,
                robot_id=rp.robot_id,
                spawn_yaw_rad=rp.spawn_yaw_rad,
                primary=(idx == prim_idx),
            )
            rm['robot_id'] = rp.robot_id
            rm['embodiment_id'] = rp.embodiment_id
            rm['role'] = rp.role
            rm['spawn_xy'] = tuple(rp.spawn_xy)
            rm['spawn_yaw_rad'] = float(rp.spawn_yaw_rad)
            rm['mount_mode'] = rp.mount_mode
            robots_meta[rp.robot_id] = rm
            all_asset_lines.extend(rm.get('asset_xml', []))
            all_rail_lines.extend(rm.get('rail_xml', []))
            all_body_lines.extend(rm.get('body_xml', []))
            all_act_lines.extend(rm.get('actuator_xml', []))
            all_col_geoms.extend(rm.get('col_geoms', []))
    else:
        rm = embodiment.build_articulated_mjcf(
            scene_ir.robot_spawn_xy,
            robot_id=None,
            spawn_yaw_rad=scene_ir.robot_spawn_yaw_rad,
            primary=True,
        )
        rm['robot_id'] = primary_robot_id
        rm['embodiment_id'] = embodiment.spec.embodiment_id
        rm['role'] = 'mobile_generalist' if embodiment.spec.can_navigate else 'fixed_workcell'
        rm['spawn_xy'] = tuple(scene_ir.robot_spawn_xy)
        rm['spawn_yaw_rad'] = float(scene_ir.robot_spawn_yaw_rad)
        rm['mount_mode'] = 'floor'
        robots_meta[primary_robot_id] = rm
        all_asset_lines.extend(rm.get('asset_xml', []))
        all_rail_lines.extend(rm.get('rail_xml', []))
        all_body_lines.extend(rm.get('body_xml', []))
        all_act_lines.extend(rm.get('actuator_xml', []))
        all_col_geoms.extend(rm.get('col_geoms', []))

    option = f'  <option timestep="{dt:.12g}" gravity="0 0 -9.81" integrator="implicitfast"/>'
    if flex_options:
        node = ET.fromstring(option)
        node.attrib.update(flex_options)
        option = '  ' + ET.tostring(node, encoding='unicode')
    lines = [
        f'<mujoco model="{scene_ir.scene_id}_{embodiment.spec.embodiment_id}">',
        '  <compiler angle="radian"/>',
        option,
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
    lines.extend(_dedupe_asset_lines(all_asset_lines))

    # Register real extracted Blender CAD meshes & articulated commercial instruments
    for model in operations.values():
        lines.extend(ET.tostring(node, encoding='unicode') for node in model.findall('asset/*'))
    lab_cad = _get_lab_cad_manifest()
    cad_root_any = lab_cad[0] if lab_cad is not None else find_lab_meshes_root()
    cad_device_entries: dict[str, list[tuple[str, str]]] = {}
    articulated_entries: dict[str, dict[str, Any]] = {}
    if cad_root_any is not None:
        dev_entries = lab_cad[1].get('devices', {}) if lab_cad is not None else {}
        from sciencegym.devices.catalog import get_device_spec as _gds
        for d in scene_ir.devices:
            if d.device_id in operations:
                continue
            art = load_articulated_instrument(d.device_type, cad_root_any)
            if art is not None:
                asz = art['normalized_size_m']
                sc = min(
                    d.size_m[0] / max(1e-4, asz[0]),
                    d.size_m[1] / max(1e-4, asz[1]),
                    d.size_m[2] / max(1e-4, asz[2]),
                )
                sc_attr = f' scale="{sc:.4f} {sc:.4f} {sc:.4f}"' if abs(sc - 1.0) > 0.015 else ''
                stat_pairs: list[tuple[str, str]] = []
                for s_idx, sub in enumerate(art.get('static_submeshes', [])):
                    mname = f'art_{d.device_id}_s{s_idx:02d}'
                    matname = f'artmat_{d.device_id}_s{s_idx:02d}'
                    abs_obj = (cad_root_any / sub['obj']).resolve().as_posix()
                    rgba = ' '.join(f'{c:.4f}' for c in sub['rgba'])
                    lines.append(f'    <mesh name="{mname}" file="{abs_obj}" inertia="shell"{sc_attr}/>')
                    lines.append(
                        f'    <material name="{matname}" rgba="{rgba}" '
                        f'specular="{sub.get("specular", 0.45):.3f}" shininess="{sub.get("shininess", 0.45):.3f}"/>'
                    )
                    stat_pairs.append((mname, matname))
                door_pairs: list[tuple[str, str]] = []
                door_v_min: list[float] | None = None
                door_v_max: list[float] | None = None
                dm = art.get('door_mechanism')
                if dm:
                    for s_idx, sub in enumerate(dm.get('submeshes', [])):
                        mname = f'art_{d.device_id}_d{s_idx:02d}'
                        matname = f'artmat_{d.device_id}_d{s_idx:02d}'
                        abs_obj_p = (cad_root_any / sub['obj']).resolve()
                        abs_obj = abs_obj_p.as_posix()
                        rgba = ' '.join(f'{c:.4f}' for c in sub['rgba'])
                        lines.append(f'    <mesh name="{mname}" file="{abs_obj}" inertia="shell"{sc_attr}/>')
                        lines.append(
                            f'    <material name="{matname}" rgba="{rgba}" '
                            f'specular="{sub.get("specular", 0.45):.3f}" shininess="{sub.get("shininess", 0.45):.3f}"/>'
                        )
                        door_pairs.append((mname, matname))
                        # Measure exact local bounding box of movable door submeshes for real moving collider!
                        try:
                            for ln in abs_obj_p.read_text(encoding='utf-8', errors='ignore').splitlines():
                                if ln.startswith('v '):
                                    parts = ln.split()
                                    if len(parts) >= 4:
                                        vx, vy, vz = float(parts[1]), float(parts[2]), float(parts[3])
                                        if door_v_min is None:
                                            door_v_min = [vx, vy, vz]
                                            door_v_max = [vx, vy, vz]
                                        else:
                                            door_v_min[0] = min(door_v_min[0], vx)
                                            door_v_min[1] = min(door_v_min[1], vy)
                                            door_v_min[2] = min(door_v_min[2], vz)
                                            door_v_max[0] = max(door_v_max[0], vx)
                                            door_v_max[1] = max(door_v_max[1], vy)
                                            door_v_max[2] = max(door_v_max[2], vz)
                        except OSError:
                            pass
                articulated_entries[d.device_id] = {
                    'art': art,
                    'scale': sc,
                    'static_pairs': stat_pairs,
                    'door_pairs': door_pairs,
                    'door_bbox_local': (door_v_min, door_v_max) if door_v_min is not None else None,
                }
            elif d.device_type in dev_entries:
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
                    abs_obj = (cad_root_any / sub['obj']).resolve().as_posix()
                    rgba = ' '.join(f'{c:.4f}' for c in sub['rgba'])
                    sc_attr = f' scale="{sc:.4f} {sc:.4f} {sc:.4f}"' if abs(sc - 1.0) > 0.02 else ''
                    lines.append(f'    <mesh name="{mname}" file="{abs_obj}" inertia="shell"{sc_attr}/>')
                    lines.append(
                        f'    <material name="{matname}" rgba="{rgba}" '
                        f'specular="{sub.get("specular", 0.45):.3f}" shininess="{sub.get("shininess", 0.45):.3f}"/>'
                    )
                    sub_pairs.append((mname, matname))
                cad_device_entries[d.device_id] = sub_pairs

    # Multi-part commercial 3D CAD meshes for labware, specimens, fixtures, and hand tools (`sciencegym.labware_asset.v1`)
    labware_cad_entries: dict[str, dict[str, Any]] = {}
    for obj in scene_ir.objects:
        lw_kind = classify_labware_shape(obj.object_id, obj.name, obj.kind)
        lw_art = variants.get(obj.object_id) or load_labware_asset_contract(lw_kind)
        if lw_art is None:
            continue
        lw_root = Path(lw_art['_mesh_root'])
        rdim = lw_art.get('real_dimensions_m') or list(obj.size_m)
        sc_x = float(obj.size_m[0]) / max(1e-4, float(rdim[0]))
        sc_y = float(obj.size_m[1]) / max(1e-4, float(rdim[1]))
        sc_z = float(obj.size_m[2]) / max(1e-4, float(rdim[2]))
        sc_attr = (
            f' scale="{sc_x:.4f} {sc_y:.4f} {sc_z:.4f}"'
            if (abs(sc_x - 1.0) > 0.015 or abs(sc_y - 1.0) > 0.015 or abs(sc_z - 1.0) > 0.015)
            else ''
        )
        pairs: list[tuple[str, str]] = []
        ok_all = True
        for s_idx, sub in enumerate(lw_art.get('submeshes', [])):
            abs_obj_p = (lw_root / sub['obj']).resolve()
            if not abs_obj_p.exists():
                if obj.labware_variant:
                    raise FileNotFoundError(abs_obj_p)
                ok_all = False
                break
            mname = f'lw_{obj.object_id}_m{s_idx:02d}'
            matname = f'lwmat_{obj.object_id}_m{s_idx:02d}'
            rgba_s = ' '.join(f'{c:.4f}' for c in sub['rgba'])
            lines.append(f'    <mesh name="{mname}" file="{abs_obj_p.as_posix()}" inertia="shell"{sc_attr}/>')
            lines.append(
                f'    <material name="{matname}" rgba="{rgba_s}" '
                f'specular="{sub.get("specular", 0.45):.3f}" shininess="{sub.get("shininess", 0.55):.3f}"/>'
            )
            pairs.append((mname, matname))
        if ok_all and pairs:
            labware_cad_entries[obj.object_id] = {
                'art': lw_art,
                'pairs': pairs,
                'scale_xyz': (sc_x, sc_y, sc_z),
            }

    lines.extend([
        '  </asset>',
        '  <worldbody>',
        '    <light pos="0 -2.4 3.6" dir="0 0.38 -1" diffuse="0.58 0.60 0.62" specular="0.18 0.18 0.20" castshadow="true"/>',
        '    <light pos="2.8 0.6 3.2" dir="-0.45 -0.10 -1" diffuse="0.42 0.44 0.48" specular="0.15 0.15 0.18" castshadow="false"/>',
        '    <light pos="-2.8 0.6 3.2" dir="0.45 -0.10 -1" diffuse="0.38 0.40 0.44" specular="0.15 0.15 0.18" castshadow="false"/>',
        # Floor collides only with dynamic objects (contype=1, conaffinity=1 -> zero spurious robot base contacts)
        f'    <geom name="floor" type="plane" size="{room_x:.2f} {room_y:.2f} 0.1" '
        f'material="floor_mat" friction="{scene_ir.floor_friction:.4f} 0.005 0.0001" contype="1" conaffinity="1"/>',
        # Studio lab back wall pushed cleanly behind rear-mounted hybrid workcell arms (y = 1.88)
        f'    <geom name="lab_back_wall" type="box" pos="0 1.88 {room_z * 0.5:.2f}" '
        f'size="{room_x * 0.72:.2f} 0.05 {room_z * 0.5:.2f}" rgba="0.94 0.95 0.97 1" contype="0" conaffinity="0"/>',
        f'    <geom name="lab_trim_stripe" type="box" pos="0 1.82 1.08" '
        f'size="{room_x * 0.72:.2f} 0.012 0.032" material="lab_slate_mat" contype="0" conaffinity="0"/>',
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

    obstacle_geoms: list[str] = []

    # Laboratory benches (contype=4, conaffinity=3 -> supports dynamic objects AND detects robot clipping!)
    for b in scene_ir.benches:
        bx, by, bz = b.position_m
        hx, hy, hz = b.size_m[0] * 0.5, b.size_m[1] * 0.5, b.size_m[2] * 0.5
        top_z = bz + hz
        slab_hz = 0.03
        obstacle_geoms.append(b.bench_id)
        lines.append(
            f'    <geom name="{b.bench_id}" type="box" pos="{bx:.4f} {by:.4f} {top_z - slab_hz:.4f}" '
            f'size="{hx:.4f} {hy:.4f} {slab_hz:.4f}" rgba="0.86 0.88 0.90 1" '
            f'friction="{b.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
        )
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

    # Visual Handoff Bay Pads (for hybrid_workcell fixed-arm <-> mobile courier sample transfer!)
    for st_id, (hx_p, hy_p, hz_p) in scene_ir.handoff_zones.items():
        lines.append(
            f'    <geom name="handoff_pad_{st_id}" type="box" pos="{hx_p:.4f} {hy_p:.4f} {hz_p + 0.002:.4f}" '
            f'size="0.095 0.075 0.002" rgba="0.14 0.76 0.68 0.95" contype="0" conaffinity="0"/>'
        )
        lines.append(
            f'    <geom name="handoff_rim_{st_id}" type="box" pos="{hx_p:.4f} {hy_p:.4f} {hz_p + 0.001:.4f}" '
            f'size="0.108 0.088 0.001" rgba="0.94 0.68 0.16 0.95" contype="0" conaffinity="0"/>'
        )

    # Devices + Articulated Commercial Assets / CAD meshes / articulated doors & lids (contype=4, conaffinity=3)
    actuators: list[str] = list(all_act_lines)
    articulated_door_meta: dict[str, dict[str, Any]] = {}
    for dev in scene_ir.devices:
        if dev.device_id in operations:
            model = operations[dev.device_id]
            lines.extend(ET.tostring(node, encoding='unicode') for node in model.find('worldbody'))
            obstacle_geoms.extend(operation_meta[dev.device_id]['contact_geoms'])
            continue
        dx, dy, dz = dev.position_m
        hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in dev.color_rgba)
        lines.append(f'    <body name="dev_{dev.device_id}" pos="{dx:.10g} {dy:.10g} {dz:.10g}">')
        if dev.device_id in articulated_entries:
            ae = articulated_entries[dev.device_id]
            art = ae['art']
            sc = float(ae['scale'])
            for name, xml in device_contact_xml(dev, art, sc).items():
                obstacle_geoms.append(name)
                lines.append(xml)
            for mname, matname in ae['static_pairs']:
                lines.append(
                    f'      <geom type="mesh" mesh="{mname}" material="{matname}" contype="0" conaffinity="0"/>'
                )
            dm = art.get('door_mechanism')
            if dev.has_lid and dm is not None:
                jname = f'lid_{dev.device_id}'
                dkind = dm['kind']
                ax = [float(v) for v in dm['joint_axis']]
                orig = [float(v) * sc for v in dm['origin_local_m']]
                jr = [float(v) * (sc if dkind == 'slide' else 1.0) for v in dm['joint_range']]
                handle = dm.get('handle_closed_local_m')
                h_loc = None if handle is None else [float(v) * sc for v in handle]
                lines.append(f'      <body name="lid_body_{dev.device_id}" pos="{orig[0]:.10g} {orig[1]:.10g} {orig[2]:.10g}">')
                if dkind == 'slide':
                    is_vert_slide = abs(ax[2]) > 0.5
                    s_kp = 900 if is_vert_slide else 220
                    s_kv = 55 if is_vert_slide else 28
                    lines.append(
                        f'        <joint name="{jname}" type="slide" axis="{ax[0]:.10g} {ax[1]:.10g} {ax[2]:.10g}" '
                        f'range="{jr[0]:.4f} {jr[1]:.4f}" damping="6.0" armature="0.06"/>'
                    )
                    actuators.append(f'    <position name="act_{jname}" joint="{jname}" kp="{s_kp}" kv="{s_kv}" ctrlrange="{jr[0]:.4f} {jr[1]:.4f}"/>')
                else:
                    lines.append(
                        f'        <joint name="{jname}" type="hinge" axis="{ax[0]:.10g} {ax[1]:.10g} {ax[2]:.10g}" '
                        f'range="{jr[0]:.4f} {jr[1]:.4f}" damping="2.0" armature="0.08"/>'
                    )
                    actuators.append(f'    <position name="act_{jname}" joint="{jname}" kp="55" kv="10" ctrlrange="{jr[0]:.4f} {jr[1]:.4f}"/>')
                # Compute realistic hollow-shell door mass & inertia + real moving collision box (contype=4, conaffinity=3)
                # so closed doors physically block chamber entry and open lids hold cleanly without gravity droop!
                dbbox = ae.get('door_bbox_local')
                if dbbox is not None and dbbox[0] is not None and dbbox[1] is not None:
                    bmin = [v * sc for v in dbbox[0]]
                    bmax = [v * sc for v in dbbox[1]]
                    # Door submeshes are authored directly in lid_body's local frame (relative to origin_local_m)
                    d_pos = [0.5 * (bmin[i] + bmax[i]) for i in range(3)]
                    d_hs = [max(0.004, 0.5 * (bmax[i] - bmin[i])) for i in range(3)]
                    d_vol = (2.0 * d_hs[0]) * (2.0 * d_hs[1]) * (2.0 * d_hs[2])
                    d_mass = max(0.18, min(1.2, d_vol * 280.0))
                    ixx = max(1e-4, d_mass * ((2.0 * d_hs[1]) ** 2 + (2.0 * d_hs[2]) ** 2) / 12.0)
                    iyy = max(1e-4, d_mass * ((2.0 * d_hs[0]) ** 2 + (2.0 * d_hs[2]) ** 2) / 12.0)
                    izz = max(1e-4, d_mass * ((2.0 * d_hs[0]) ** 2 + (2.0 * d_hs[1]) ** 2) / 12.0)
                    lines.append(
                        f'        <inertial pos="{d_pos[0]:.4f} {d_pos[1]:.4f} {d_pos[2]:.4f}" '
                        f'mass="{d_mass:.4f}" diaginertia="{ixx:.5f} {iyy:.5f} {izz:.5f}"/>'
                    )
                    is_front_door_early = (
                        str(dm.get('entry_side', '')).lower() == 'front'
                        or (dkind == 'slide' and abs(ax[0]) > 0.5)
                        or (dkind == 'hinge' and abs(ax[2]) > 0.5)
                    )
                    col_name = f'lid_col_{dev.device_id}'
                    obstacle_geoms.append(col_name)
                    if (not is_front_door_early) and d_hs[2] > 0.060:
                        # Deep hollow bell-jar / UV hood (e.g. Formlabs Form 4, Quorum Q150T, Cryostation):
                        # author hollow roof collider so closed hood blocks overhead entry without crushing samples inside or blocking front handles!
                        roof_hz = 0.014
                        roof_z = bmax[2] - roof_hz
                        lines.append(
                            f'        <geom name="{col_name}" type="box" '
                            f'pos="{d_pos[0]:.4f} {d_pos[1]:.4f} {roof_z:.4f}" '
                            f'size="{d_hs[0]:.4f} {d_hs[1]:.4f} {roof_hz:.4f}" rgba="0 0 0 0" '
                            f'friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
                        )
                    else:
                        lines.append(
                            f'        <geom name="{col_name}" type="box" '
                            f'pos="{d_pos[0]:.4f} {d_pos[1]:.4f} {d_pos[2]:.4f}" '
                            f'size="{d_hs[0]:.4f} {d_hs[1]:.4f} {d_hs[2]:.4f}" rgba="0 0 0 0" '
                            f'friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
                        )
                else:
                    lines.append('        <inertial pos="0 0 0" mass="0.25" diaginertia="0.001 0.001 0.001"/>')
                for mname, matname in ae['door_pairs']:
                    lines.append(
                        f'        <geom type="mesh" mesh="{mname}" material="{matname}" contype="0" conaffinity="0"/>'
                    )
                for name, xml in control_faces_xml(dev.device_id, dm, sc).items():
                    obstacle_geoms.append(name)
                    lines.append(xml)
                lines.append('      </body>')
                is_front_door = (
                    str(dm.get('entry_side', '')).lower() == 'front'
                    or (dkind == 'slide' and abs(ax[0]) > 0.5)
                    or (dkind == 'hinge' and abs(ax[2]) > 0.5)
                )
                articulated_door_meta[dev.device_id] = {
                    'kind': dkind,
                    'origin_world': (dx + orig[0], dy + orig[1], dz + orig[2]),
                    'axis': tuple(ax),
                    'joint_range': (jr[0], jr[1]),
                    'handle_closed_world': None if h_loc is None else (dx + h_loc[0], dy + h_loc[1], dz + h_loc[2]),
                    'front_entry_y': (dy - hy - 0.09) if is_front_door else None,
                }
        elif dev.device_id in cad_device_entries:
            obstacle_geoms.append(dev.device_id)
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="0 0 0 0" friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
            )
            for mname, matname in cad_device_entries[dev.device_id]:
                lines.append(
                    f'      <geom type="mesh" mesh="{mname}" material="{matname}" contype="0" conaffinity="0"/>'
                )
        else:
            obstacle_geoms.append(dev.device_id)
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="{rgba}" friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
            )
            lines.extend(_device_visual_parts_xml(dev))
        if dev.has_lid and dev.device_id not in articulated_door_meta:
            jname = f'lid_{dev.device_id}'
            is_open_cad_lid = (
                dev.device_id in cad_device_entries
                and dev.device_type in {
                    'fume_hood_reactor', 'plate_reader', 'analytical_balance',
                    'sputter_evaporator', 'vacuum_oven', 'cryostat_stage',
                    'raman_spectrometer', 'afm_microscope', 'electron_microscope',
                }
            )
            lid_z = hz + 0.012
            lid_hx = hx * 0.92 if dev.device_id not in cad_device_entries else (hx * 0.44)
            lid_hy = hy * 0.92 if dev.device_id not in cad_device_entries else (hy * 0.42)
            lid_rgba = '0 0 0 0' if is_open_cad_lid else '0.18 0.28 0.36 0.65'
            lines.append(f'      <body name="lid_body_{dev.device_id}" pos="0 {lid_hy:.4f} {lid_z:.4f}">')
            lines.append(
                f'        <joint name="{jname}" type="hinge" axis="-1 0 0" range="0 {dev.lid_open_angle_rad:.3f}" damping="1.5" armature="0.08"/>'
            )
            lines.append(
                f'        <geom name="lid_geom_{dev.device_id}" type="box" pos="0 {-lid_hy:.4f} 0.006" '
                f'size="{lid_hx:.4f} {lid_hy:.4f} 0.006" rgba="{lid_rgba}" mass="0.12" contype="0" conaffinity="0"/>'
            )
            if not is_open_cad_lid:
                lines.append(
                    f'        <geom name="lid_handle_{dev.device_id}" type="box" pos="0 {-lid_hy * 1.82:.4f} 0.018" '
                    f'size="0.045 0.008 0.008" rgba="0.82 0.85 0.88 1" contype="0" conaffinity="0"/>'
                )
            lines.append('      </body>')
            actuators.append(f'    <position name="act_{jname}" joint="{jname}" kp="28" kv="4" ctrlrange="0 {dev.lid_open_angle_rad:.3f}"/>')
        lines.append('    </body>')

    # Rails + ALL Articulated Robots!
    lines.extend(all_rail_lines)
    lines.extend(all_body_lines)

    # Dynamic free-body specimens & tools (contype=1, conaffinity=5 -> rests on floor & benches/devices, zero wrist bounce!)
    equalities: list[str] = []
    for obj in scene_ir.objects:
        ox, oy, oz = obj.position_m
        hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
        lw_entry = labware_cad_entries.get(obj.object_id)
        if lw_entry is not None:
            hide_proxy = True
            vis_parts = [
                f'      <geom name="{obj.object_id}_cad_{s_idx:02d}" type="mesh" mesh="{mname}" material="{matname}" '
                f'mass="0" contype="0" conaffinity="0"/>'
                for s_idx, (mname, matname) in enumerate(lw_entry['pairs'])
            ]
        else:
            vis_parts, hide_proxy = _object_visual_parts_xml(obj)
        rgba = '0 0 0 0' if hide_proxy else ' '.join(f'{c:.3f}' for c in obj.color_rgba)
        position = (' '.join(f'{x:.12g}' for x in obj.position_m) if obj.labware_variant
                    else f'{ox:.4f} {oy:.4f} {oz:.4f}')
        lines.append(f'    <body name="obj_{obj.object_id}" pos="{position}">')
        lines.append(f'      <freejoint name="fj_{obj.object_id}"/>')
        cboxes = (lw_entry['art'].get('collision_boxes_local') or []) if lw_entry is not None else []
        if obj.labware_variant:
            lines.extend(_labware_contact_xml(obj, variants[obj.object_id]))
        elif cboxes:
            sc_x, sc_y, sc_z = lw_entry['scale_xyz']
            box_mass = max(0.002, obj.mass_kg / len(cboxes))
            for ci, cb in enumerate(cboxes):
                gname = obj.object_id if ci == 0 else f'{obj.object_id}_cbox_{ci}'
                cx, cy, cz = cb['pos'][0] * sc_x, cb['pos'][1] * sc_y, cb['pos'][2] * sc_z
                bhx, bhy, bhz = max(0.002, cb['half_size'][0] * sc_x), max(0.002, cb['half_size'][1] * sc_y), max(0.002, cb['half_size'][2] * sc_z)
                lines.append(
                    f'      <geom name="{gname}" type="box" pos="{cx:.4f} {cy:.4f} {cz:.4f}" '
                    f'size="{bhx:.4f} {bhy:.4f} {bhz:.4f}" mass="{box_mass:.4f}" rgba="0 0 0 0" '
                    f'friction="{obj.friction:.4f} 0.005 0.0001" contype="1" conaffinity="5"/>'
                )
        # Preserve the legacy square stabilizer only for generic slender objects.
        is_slender_tube = (hz / max(1e-4, max(hx, hy)) > 5.0) and not cboxes and not obj.labware_variant
        if not cboxes and not obj.labware_variant:
            stem_mass = 0.002 if is_slender_tube else obj.mass_kg
            lines.append(
                f'      <geom name="{obj.object_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'mass="{stem_mass:.4f}" rgba="{rgba}" friction="{obj.friction:.4f} 0.005 0.0001" contype="1" conaffinity="5"/>'
            )
        if is_slender_tube:
            lines.append(
                f'      <geom name="{obj.object_id}_holder_base" type="box" pos="0 0 {-hz + 0.007:.4f}" '
                f'size="0.014 0.014 0.007" mass="0.0240" '
                f'rgba="0.10 0.48 0.56 0.94" friction="{obj.friction:.4f} 0.005 0.0001" contype="1" conaffinity="5"/>'
            )
        lines.extend(vis_parts)
        lines.append('    </body>')
        for rid, rm in robots_meta.items():
            for aname, arm_m in rm['arms'].items():
                ee_body = arm_m['ee_body']
                relpose = _compute_object_weld_relpose(arm_m, obj)
                eq_name = f'grasp_{aname}_{obj.object_id}' if len(robots_meta) == 1 and not scene_ir.robots else f'grasp_{rid}_{aname}_{obj.object_id}'
                equalities.append(
                    f'    <weld name="{eq_name}" body1="{ee_body}" body2="obj_{obj.object_id}" '
                    f'active="false" relpose="{relpose}" solref="0.015 1" solimp="0.95 0.99 0.001"/>'
                )

    lines.append('  </worldbody>')
    for model in operations.values():
        equalities.extend(ET.tostring(node, encoding='unicode') for node in model.findall('equality/joint'))
        for section in ('contact', 'sensor'):
            lines.extend(ET.tostring(node, encoding='unicode') for node in model.findall(section))
    if equalities:
        lines.append('  <equality>')
        lines.extend(equalities)
        lines.append('  </equality>')
    if actuators:
        lines.append('  <actuator>')
        lines.extend(actuators)
        lines.append('  </actuator>')
    lines.append('</mujoco>')

    # Backwards-compatible metadata dict (keeps top-level 'arms' for primary robot + adds 'robots' for multi-robot!)
    prim_rm = robots_meta[primary_robot_id]
    combined_meta = {
        'primary_robot_id': primary_robot_id,
        'robots': robots_meta,
        'arms': prim_rm['arms'],
        'gait_joints': prim_rm['gait_joints'],
        'col_geoms': all_col_geoms,
        'obstacle_geoms': obstacle_geoms,
        'articulated_doors': articulated_door_meta,
        'operation_models': operation_meta,
        'legacy_single': (len(robots_meta) == 1 and not scene_ir.robots),
    }
    return '\n'.join(lines) + '\n', combined_meta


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
        self._primary_robot_id: str = 'robot_0'
        self._robots: dict[str, dict[str, Any]] = {}
        self._lid_act_map: dict[str, int] = {}
        self._lid_jnt_map: dict[str, int] = {}
        self._obj_body_map: dict[str, int] = {}
        self._robot_col_geom_ids: set[int] = set()
        self._obstacle_geom_ids: set[int] = set()
        self._geom_names_by_id: dict[int, str] = {}
        self._collision_events: list[dict[str, Any]] = []
        self._max_penetration_m: float = 0.0
        self._raw_max_penetration_m: float = 0.0
        self._collision_threshold_m: float = 0.015  # flag genuine >1.5 cm solid clipping, while logging raw_max_penetration_m for all contacts > 0
        self._max_grasp_contact_gap_m: float = 0.0
        self._max_place_error_m: float = 0.0
        self._max_lid_contact_gap_m: float = 0.0
        self._object_teleport_count: int = 0
        self._teleport_events: list[dict[str, Any]] = []
        self._teleport_step_threshold_m: float = 0.08  # >8 cm in a single 4 ms step (>20 m/s) flags unheld object teleportation
        self._prev_obj_xpos: dict[str, np.ndarray] = {}
        self._lid_meta: dict[str, dict[str, Any]] = {}

    def _resolve_rid(self, robot_id: str | None) -> str:
        if robot_id is None:
            return self._primary_robot_id
        if robot_id in self._robots:
            return robot_id
        return self._primary_robot_id

    @property
    def held_object_ids(self) -> list[str]:
        out: list[str] = []
        for r in self._robots.values():
            for oid in r['held_by_arm'].values():
                if oid is not None:
                    out.append(oid)
        return out

    # Legacy alias properties used by vla_wrapper.py for single-robot control
    @property
    def _arm_info(self) -> dict[str, dict[str, Any]]:
        return self._robots[self._primary_robot_id]['arms']

    @property
    def _base_mocap_id(self) -> int:
        return int(self._robots[self._primary_robot_id]['mocap_id'])

    @property
    def held_by_arm(self) -> dict[str, str | None]:
        return self._robots[self._primary_robot_id]['held_by_arm']

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        import mujoco

        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.mjcf_xml, self._robot_meta = compile_scene_to_mjcf(scene_ir, embodiment)
        self.m = mujoco.MjModel.from_xml_string(self.mjcf_xml)
        self.d = mujoco.MjData(self.m)
        self._d_ik = mujoco.MjData(self.m)
        self._primary_robot_id = self._robot_meta['primary_robot_id']
        legacy_single = bool(self._robot_meta.get('legacy_single', True))

        self._robots = {}
        for rid, rmeta in self._robot_meta['robots'].items():
            r_emb = embodiment if (rid == self._primary_robot_id and rmeta['embodiment_id'] == embodiment.spec.embodiment_id) else create_embodiment(rmeta['embodiment_id'])
            r_emb.bind_spawn(rmeta['spawn_xy'])
            r_col_ids: set[int] = set()
            r_hand_col_ids: set[int] = set()
            r_upper_col_ids: set[int] = set()
            for gname in rmeta.get('col_geoms', []):
                gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, gname)
                if gid >= 0:
                    r_col_ids.add(int(gid))
                    if 'hand' in gname:
                        r_hand_col_ids.add(int(gid))
                    else:
                        r_upper_col_ids.add(int(gid))
            arms_info: dict[str, dict[str, Any]] = {}
            for aname, am in rmeta['arms'].items():
                jids = [int(self.m.joint(j).id) for j in am['joints']]
                arms_info[aname] = {
                    'site_id': int(self.m.site(am['ee_site']).id),
                    'joint_ids': jids,
                    'qpos_adrs': [int(self.m.jnt_qposadr[j]) for j in jids],
                    'dof_adrs': [int(self.m.jnt_dofadr[j]) for j in jids],
                    'act_ids': [int(self.m.actuator(f'act_{j}').id) for j in am['joints']],
                    'grip_act_ids': [int(self.m.actuator(f'act_{g}').id) for g in am['grip']],
                    'ranges': np.array([self.m.jnt_range[j] for j in jids], dtype=float),
                    'neutral_q': list(am.get('neutral_q', [0.0, 0.35, -0.75, -0.35, 0.0])),
                    'grip_open': float(am.get('grip_open', -0.016)),
                    'grip_closed': float(am.get('grip_closed', 0.012)),
                }
            grasp_eq: dict[tuple[str, str], int] = {}
            for aname in arms_info:
                for o in scene_ir.objects:
                    eq_name = f'grasp_{aname}_{o.object_id}' if legacy_single else f'grasp_{rid}_{aname}_{o.object_id}'
                    grasp_eq[(aname, o.object_id)] = int(self.m.equality(eq_name).id)

            waist_pitch_act = None
            for cand_act in (
                f'act_{rid}_wg1_waist_pitch_joint',
                f'act_{rid}_g1_waist_pitch_joint',
                'act_wg1_waist_pitch_joint',
                'act_g1_waist_pitch_joint',
            ):
                aid_wp = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_ACTUATOR, cand_act)
                if aid_wp >= 0:
                    waist_pitch_act = int(aid_wp)
                    break

            self._robots[rid] = {
                'robot_id': rid,
                'embodiment': r_emb,
                'role': rmeta.get('role', 'mobile_generalist'),
                'mount_mode': rmeta.get('mount_mode', 'floor'),
                'spawn_xy': tuple(rmeta['spawn_xy']),
                'spawn_yaw_rad': float(rmeta['spawn_yaw_rad']),
                'mocap_id': int(self.m.body(rmeta['base_body']).mocapid[0]),
                'arms': arms_info,
                'held_by_arm': {aname: None for aname in arms_info},
                'gait_act_ids': [int(self.m.actuator(f'act_{g}').id) for g in rmeta['gait_joints']],
                'waist_pitch_act_id': waist_pitch_act,
                'grasp_eq_map': grasp_eq,
                'nav_distance_m': 0.0,
                'col_geom_ids': r_col_ids,
                'upper_col_geom_ids': r_upper_col_ids,
                'hand_col_geom_ids': r_hand_col_ids,
                'cad_model': rmeta.get('cad_model', ''),
            }

        self._lid_act_map = {}
        self._lid_jnt_map = {}
        self._lid_col_gid_map: dict[str, int] = {}
        self._lid_meta = {}
        art_doors = self._robot_meta.get('articulated_doors', {})
        lab_cad = _get_lab_cad_manifest()
        cad_types = set(lab_cad[1].get('devices', {}).keys()) if lab_cad is not None else set()
        for dev in scene_ir.devices:
            op = self._robot_meta['operation_models'].get(dev.device_id)
            if op is not None:
                if op['lid_joint']:
                    self._lid_jnt_map[dev.device_id] = int(self.m.joint(op['lid_joint']).id)
                continue
            if dev.has_lid:
                self._lid_act_map[dev.device_id] = int(self.m.actuator(f'act_lid_{dev.device_id}').id)
                self._lid_jnt_map[dev.device_id] = int(self.m.joint(f'lid_{dev.device_id}').id)
                lgid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, f'lid_col_{dev.device_id}')
                if lgid >= 0:
                    self._lid_col_gid_map[dev.device_id] = int(lgid)
                if dev.device_id in art_doors:
                    self._lid_meta[dev.device_id] = dict(art_doors[dev.device_id])
                else:
                    has_cad = dev.device_type in cad_types
                    hz = dev.size_m[2] * 0.5
                    hy = dev.size_m[1] * 0.5
                    # Keep legacy lid hinge cleanly ABOVE the solid device roof (zero roof-box self-collision)
                    # while capping open angle so the open handle stays within G1 & Panda work envelope!
                    lid_z = hz + 0.016
                    lid_hy = min(0.065, hy * 0.45)
                    top_z = dev.position_m[2] + hz
                    max_ang = 0.52 if top_z > 0.99 else 0.72
                    self._lid_meta[dev.device_id] = {
                        'kind': 'legacy_hinge',
                        'hinge_xyz': (dev.position_m[0], dev.position_m[1] - 0.02, dev.position_m[2] + lid_z),
                        'lid_hy': lid_hy,
                        'open_angle_rad': min(max_ang, float(dev.lid_open_angle_rad)),
                    }

        self._obj_body_map = {o.object_id: int(self.m.body(f'obj_{o.object_id}').id) for o in scene_ir.objects}
        self._obj_col_gids: dict[str, list[int]] = {}
        for oid, bid in self._obj_body_map.items():
            self._obj_col_gids[oid] = [
                gid for gid in range(int(self.m.ngeom))
                if int(self.m.geom_bodyid[gid]) == bid and int(self.m.geom_contype[gid]) != 0
            ]

        self._robot_col_geom_ids = set()
        self._obstacle_geom_ids = set()
        self._control_geom_ids = {}
        self._press_contacts = None
        self._geom_names_by_id = {}
        for gname in self._robot_meta.get('col_geoms', []):
            gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, gname)
            if gid >= 0:
                self._robot_col_geom_ids.add(int(gid))
                self._geom_names_by_id[int(gid)] = gname
        for gname in self._robot_meta.get('obstacle_geoms', []):
            gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, gname)
            if gid >= 0:
                self._obstacle_geom_ids.add(int(gid))
                if '_control_' in gname:
                    self._control_geom_ids[int(gid)] = gname
                self._geom_names_by_id[int(gid)] = gname

        for fid in range(self.m.nflex):
            self._obstacle_geom_ids.add(-1 - fid)
            self._geom_names_by_id[-1 - fid] = mujoco.mj_id2name(self.m, mujoco.mjtObj.mjOBJ_FLEX, fid)

        self.reset()

    def _sim_step(self, *, check_collisions: bool = True, check_teleports: bool = True) -> None:
        import mujoco

        mujoco.mj_step(self.m, self.d)
        if self._press_contacts is not None:
            hands, loads = self._press_contacts
            collect_control_loads(self.m, self.d, self._control_geom_ids, hands, loads)
        # Independent per-step free-body teleportation anomaly detector
        if self._obj_body_map:
            held_set = set(self.held_object_ids)
            for oid, bid in self._obj_body_map.items():
                cur_pos = self.d.xpos[bid].copy()
                if check_teleports and oid not in held_set and oid in self._prev_obj_xpos:
                    jump = float(np.linalg.norm(cur_pos - self._prev_obj_xpos[oid]))
                    if jump > self._teleport_step_threshold_m:
                        self._object_teleport_count += 1
                        if len(self._teleport_events) < 32:
                            self._teleport_events.append({
                                'time_s': round(float(self.d.time), 4),
                                'object_id': oid,
                                'jump_m': round(jump, 4),
                                'from_xyz': [round(float(v), 4) for v in self._prev_obj_xpos[oid]],
                                'to_xyz': [round(float(v), 4) for v in cur_pos],
                            })
                self._prev_obj_xpos[oid] = cur_pos
        if not check_collisions or not self._robot_col_geom_ids:
            return
        for idx in range(int(self.d.ncon)):
            c = self.d.contact[idx]
            g1, g2 = _contact_ids(c)
            pen = -float(c.dist)
            if pen <= 0.0:
                continue
            hit = (
                (g1 in self._robot_col_geom_ids and g2 in self._obstacle_geom_ids)
                or (g2 in self._robot_col_geom_ids and g1 in self._obstacle_geom_ids)
            )
            if hit:
                if pen > self._raw_max_penetration_m:
                    self._raw_max_penetration_m = pen
                if pen <= self._collision_threshold_m:
                    continue
                if pen > self._max_penetration_m:
                    self._max_penetration_m = pen
                if len(self._collision_events) < 32:
                    r_g = self._geom_names_by_id.get(g1 if g1 in self._robot_col_geom_ids else g2, str(g1))
                    o_g = self._geom_names_by_id.get(g2 if g1 in self._robot_col_geom_ids else g1, str(g2))
                    # Deduplicate back-to-back steps on the exact same pair
                    if not self._collision_events or (
                        self._collision_events[-1]['robot_geom'] != r_g
                        or self._collision_events[-1]['obstacle_geom'] != o_g
                        or (float(self.d.time) - self._collision_events[-1]['time_s']) > 0.25
                    ):
                        self._collision_events.append({
                            'time_s': round(float(self.d.time), 4),
                            'robot_geom': r_g,
                            'obstacle_geom': o_g,
                            'penetration_m': round(pen, 4),
                        })

    def _set_robot_neutral_pose(self, rid: str, *, instant: bool = True) -> None:
        r = self._robots[rid]
        for aname, info in r['arms'].items():
            neutral = info['neutral_q']
            for idx, (qa, aid) in enumerate(zip(info['qpos_adrs'], info['act_ids'])):
                val = float(neutral[idx]) if idx < len(neutral) else 0.0
                if instant:
                    self.d.qpos[qa] = val
                self.d.ctrl[aid] = val
            if r['held_by_arm'][aname] is None:
                for gaid in info['grip_act_ids']:
                    self.d.ctrl[gaid] = info['grip_open']

    def _project_q_collision_free(
        self,
        rid: str,
        arm_name: str,
        q_cmd: np.ndarray,
        *,
        margin_m: float = 0.022,
        hand_margin_m: float | None = None,
        max_iters: int = 8,
        ignore_hand_obs_gid: int = -1,
    ) -> np.ndarray:
        """C1-smooth signed-distance CBF joint filter via MuJoCo geom_margin (separate upper-link vs hand margin)."""
        import mujoco

        r = self._robots[rid]
        all_r_cols = r.get('col_geom_ids') or self._robot_col_geom_ids
        if not all_r_cols or not self._obstacle_geom_ids:
            return q_cmd
        # Filter ONLY geoms belonging to the moving arm (ignore wheel base / pedestal / opposite arm!)
        r_cols = set()
        for gid in all_r_cols:
            gn = self._geom_names_by_id.get(gid, '')
            if any(tok in gn for tok in ('wheel_base', 'pedestal', 'chassis', 'torso')):
                continue
            if arm_name == 'right' and ('_left_' in gn or '_l_hand' in gn):
                continue
            if arm_name == 'left' and ('_right_' in gn or '_r_hand' in gn):
                continue
            r_cols.add(gid)
        if not r_cols:
            return q_cmd
        hand_cols = r.get('hand_col_geom_ids', set())
        h_margin = margin_m if hand_margin_m is None else hand_margin_m
        info = r['arms'][arm_name]
        qa = info['qpos_adrs']
        da = info['dof_adrs']
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        self._d_ik.qpos[:] = self.d.qpos
        self._d_ik.mocap_pos[:] = self.d.mocap_pos
        self._d_ik.mocap_quat[:] = self.d.mocap_quat
        q = np.clip(q_cmd.copy(), low, high)
        jacp = np.zeros((3, self.m.nv))
        eye3 = np.eye(3)

        for gid in r_cols:
            self.m.geom_margin[gid] = h_margin if gid in hand_cols else margin_m
        try:
            for _ in range(max_iters):
                self._d_ik.qpos[qa] = q
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                mujoco.mj_collision(self.m, self._d_ik)
                dq = np.zeros(len(da), dtype=float)
                worst_v = 0.0
                for i in range(int(self._d_ik.ncon)):
                    con = self._d_ik.contact[i]
                    g1, g2 = _contact_ids(con)
                    if g1 in r_cols and g2 in self._obstacle_geom_ids:
                        rg, og = g1, g2
                        n_out = -np.asarray(con.frame[:3], dtype=float)
                    elif g2 in r_cols and g1 in self._obstacle_geom_ids:
                        rg, og = g2, g1
                        n_out = np.asarray(con.frame[:3], dtype=float)
                    else:
                        continue
                    if ignore_hand_obs_gid >= 0 and og == ignore_hand_obs_gid and rg in hand_cols:
                        continue
                    eff_m = h_margin if rg in hand_cols else margin_m
                    violation = eff_m - float(con.dist)
                    if violation <= 0.001:
                        continue
                    bid = int(self.m.geom_bodyid[rg])
                    mujoco.mj_jac(self.m, self._d_ik, jacp, None, con.pos, bid)
                    Jc = jacp[:, da]
                    if float(np.linalg.norm(Jc)) < 1e-6:
                        continue
                    dq += Jc.T @ np.linalg.solve(Jc @ Jc.T + 0.010 * eye3, n_out * violation)
                    worst_v = max(worst_v, violation)
                if worst_v <= 0.001:
                    break
                q = np.clip(q + np.clip(dq, -0.10, 0.10), low, high)
        finally:
            for gid in r_cols:
                self.m.geom_margin[gid] = 0.0
        return q

    def _ik_path_max_violation(
        self,
        rid: str,
        qa: list[int],
        q_start: np.ndarray,
        q_goal: np.ndarray,
        margin_m: float = 0.022,
        hand_margin_m: float | None = None,
    ) -> float:
        """Check worst signed-distance margin violation along q_start -> q_goal on _d_ik."""
        import mujoco

        r = self._robots[rid]
        all_r_cols = r.get('col_geom_ids') or self._robot_col_geom_ids
        if not all_r_cols or not self._obstacle_geom_ids:
            return 0.0
        r_cols = {
            gid for gid in all_r_cols
            if not any(tok in self._geom_names_by_id.get(gid, '') for tok in ('wheel_base', 'pedestal', 'chassis', 'torso'))
        }
        if not r_cols:
            return 0.0
        hand_cols = r.get('hand_col_geom_ids', set())
        h_margin = margin_m if hand_margin_m is None else hand_margin_m
        self._d_ik.qpos[:] = self.d.qpos
        self._d_ik.mocap_pos[:] = self.d.mocap_pos
        self._d_ik.mocap_quat[:] = self.d.mocap_quat
        worst = 0.0
        for gid in r_cols:
            self.m.geom_margin[gid] = h_margin if gid in hand_cols else margin_m
        try:
            for u in (0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95, 1.0):
                self._d_ik.qpos[qa] = q_start + u * (q_goal - q_start)
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                mujoco.mj_collision(self.m, self._d_ik)
                for i in range(int(self._d_ik.ncon)):
                    con = self._d_ik.contact[i]
                    g1, g2 = _contact_ids(con)
                    if g1 in r_cols and g2 in self._obstacle_geom_ids:
                        rg = g1
                    elif g2 in r_cols and g1 in self._obstacle_geom_ids:
                        rg = g2
                    else:
                        continue
                    eff_m = h_margin if rg in hand_cols else margin_m
                    v = eff_m - float(con.dist)
                    if v > worst:
                        worst = v
        finally:
            for gid in r_cols:
                self.m.geom_margin[gid] = 0.0
        return worst

    def _retract_arms_for_transit(self, rid: str, *, only_free: bool = False, only_arms: list[str] | None = None) -> None:
        """Smoothly tuck arm(s) to neutral posture with C1-smooth SDF CBF projection & bounded tracking lag."""
        r = self._robots[rid]
        active_arms = [
            a for a in r['arms']
            if (only_arms is None or a in only_arms)
            and ((not only_free) or (r['held_by_arm'].get(a) is None))
        ]
        if not active_arms:
            return
        starts: dict[str, np.ndarray] = {}
        goals: dict[str, np.ndarray] = {}
        need_filter: dict[str, bool] = {}
        max_dq = 0.0
        for aname in active_arms:
            info = r['arms'][aname]
            starts[aname] = np.array([self.d.qpos[q] for q in info['qpos_adrs']], dtype=float)
            n_q = info['neutral_q']
            goals[aname] = np.array([float(n_q[i]) if i < len(n_q) else 0.0 for i in range(len(info['act_ids']))], dtype=float)
            max_dq = max(max_dq, float(np.max(np.abs(goals[aname] - starts[aname]))))
            need_filter[aname] = self._ik_path_max_violation(rid, info['qpos_adrs'], starts[aname], goals[aname], margin_m=0.048) > 0.002
        if all(float(np.linalg.norm(goals[a] - starts[a])) < 0.08 for a in active_arms):
            return
        n_steps = max(24, int(math.ceil(max_dq / 0.05)))
        n_steps = min(90, n_steps)
        prev_cmds: dict[str, np.ndarray] = {a: starts[a].copy() for a in active_arms}
        for i in range(1, n_steps + 1):
            u = i / n_steps
            for aname in active_arms:
                info = r['arms'][aname]
                q_target = starts[aname] + u * (goals[aname] - starts[aname])
                if need_filter[aname]:
                    q_raw = prev_cmds[aname] + np.clip(q_target - prev_cmds[aname], -0.06, 0.06)
                    q_cmd = self._project_q_collision_free(rid, aname, q_raw, margin_m=0.044, max_iters=12)
                else:
                    q_cmd = q_target
                prev_cmds[aname] = q_cmd
                for aid, val in zip(info['act_ids'], q_cmd):
                    self.d.ctrl[aid] = float(val)
            self._sim_step()
            for _ in range(6):
                lag = max(
                    float(np.max(np.abs(prev_cmds[a] - np.array([self.d.qpos[q] for q in r['arms'][a]['qpos_adrs']]))))
                    for a in active_arms
                )
                if lag <= 0.10:
                    break
                self._sim_step()
        for _ in range(10):
            self._sim_step()

    def _set_object_collision_mode(self, object_id: str, *, held: bool) -> None:
        """Toggle collision bitmask for ALL physical collision geoms on `obj_{object_id}` (solid, hollow tray/ring, or holder base)."""
        ct, ca = (2, 4) if held else (1, 5)
        for gid in self._obj_col_gids.get(object_id, []):
            self.m.geom_contype[gid] = ct
            self.m.geom_conaffinity[gid] = ca

    def reset(self) -> None:
        import mujoco

        assert self.scene_ir is not None and self.m is not None
        # Model defaults disable grasp welds while keeping mechanical threads active.
        mujoco.mj_resetData(self.m, self.d)
        self._collision_events = []
        self._max_penetration_m = 0.0
        self._raw_max_penetration_m = 0.0
        self._max_grasp_contact_gap_m = 0.0
        self._max_place_error_m = 0.0
        self._max_lid_contact_gap_m = 0.0
        self._object_teleport_count = 0
        self._teleport_events = []
        self._prev_obj_xpos = {}
        for obj in self.scene_ir.objects:
            self._set_object_collision_mode(obj.object_id, held=False)
        for rid, r in self._robots.items():
            r['held_by_arm'] = {aname: None for aname in r['arms']}
            r['nav_distance_m'] = 0.0
            sx, sy = r['spawn_xy']
            self.d.mocap_pos[r['mocap_id']] = [sx, sy, 0.0]
            delta = r['spawn_yaw_rad'] - (math.pi * 0.5)
            self.d.mocap_quat[r['mocap_id']] = [math.cos(delta * 0.5), 0.0, 0.0, math.sin(delta * 0.5)]
            self._set_robot_neutral_pose(rid, instant=True)
        mujoco.mj_forward(self.m, self.d)
        for _ in range(15):
            self._sim_step(check_collisions=False, check_teleports=False)
        self._prev_obj_xpos = {oid: self.d.xpos[bid].copy() for oid, bid in self._obj_body_map.items()}

    def _ik_max_obstacle_penetration(self) -> float:
        """Evaluate worst robot-vs-obstacle penetration on isolated _d_ik copy."""
        import mujoco

        mujoco.mj_fwdPosition(self.m, self._d_ik)
        mujoco.mj_collision(self.m, self._d_ik)
        worst = 0.0
        for i in range(int(self._d_ik.ncon)):
            con = self._d_ik.contact[i]
            if con.dist >= 0.0:
                continue
            g1, g2 = _contact_ids(con)
            if (g1 in self._robot_col_geom_ids and g2 in self._obstacle_geom_ids) or (
                g2 in self._robot_col_geom_ids and g1 in self._obstacle_geom_ids
            ):
                worst = max(worst, float(-con.dist))
        return worst

    def _ik_path_max_penetration(self, qa: np.ndarray, q_start: np.ndarray, q_goal: np.ndarray) -> float:
        """Evaluate worst robot-vs-obstacle penetration along joint-space path q_start -> q_goal."""
        self._d_ik.qpos[:] = self.d.qpos
        self._d_ik.mocap_pos[:] = self.d.mocap_pos
        self._d_ik.mocap_quat[:] = self.d.mocap_quat
        worst = 0.0
        for u in (0.20, 0.40, 0.60, 0.80, 1.0):
            self._d_ik.qpos[qa] = q_start + u * (q_goal - q_start)
            worst = max(worst, self._ik_max_obstacle_penetration())
        return worst

    def _solve_arm_ik(
        self,
        arm_name: str,
        target_xyz: np.ndarray,
        *,
        robot_id: str | None = None,
        max_iter: int = 72,
        seed_q: np.ndarray | None = None,
        orient_mode: str = 'top_down',
    ) -> np.ndarray:
        """Collision-aware 6-DoF damped-least-squares Jacobian IK (position + natural gripper orientation)."""
        import mujoco

        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        info = r['arms'][arm_name]
        qa = info['qpos_adrs']
        da = info['dof_adrs']
        q_start = np.array([self.d.ctrl[aid] for aid in info['act_ids']], dtype=float)
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        base_nq = np.array([float(info['neutral_q'][i]) if i < len(info['neutral_q']) else 0.0 for i in range(len(qa))], dtype=float)
        jacp = np.zeros((3, self.m.nv))
        jacr = np.zeros((3, self.m.nv))
        eye_n = np.eye(len(qa))
        cad = r.get('cad_model', '')
        is_g1 = 'g1' in cad
        if is_g1 and len(low) >= 1:
            # Prevent G1 shoulder_pitch from flipping behind the head (< -129 deg) into inverted elbow-up branches
            low = low.copy()
            low[0] = max(float(low[0]), -2.25)
        is_topdown_jaw = ('panda' in cad) or ('ur5e' in cad)
        yaw = float(r.get('spawn_yaw_rad', math.pi * 0.5))
        fwd_xy = np.array([math.cos(yaw), math.sin(yaw)], dtype=float)
        g1_x_des = np.array([fwd_xy[0] * 0.88, fwd_xy[1] * 0.88, -0.47], dtype=float)
        g1_z_des = np.array([fwd_xy[0] * 0.47, fwd_xy[1] * 0.47, 0.88], dtype=float)
        if orient_mode == 'level':
            g1_x_des = np.array([fwd_xy[0] * 0.985, fwd_xy[1] * 0.985, -0.174], dtype=float)
            g1_z_des = np.array([fwd_xy[0] * 0.174, fwd_xy[1] * 0.174, 0.985], dtype=float)
        elif orient_mode == 'level_flat':
            g1_x_des = np.array([fwd_xy[0], fwd_xy[1], 0.0], dtype=float)
            g1_z_des = np.array([0.0, 0.0, 1.0], dtype=float)
        elif orient_mode == 'press_top':
            g1_x_des = np.array([fwd_xy[0] * 0.707, fwd_xy[1] * 0.707, -0.707], dtype=float)
            g1_z_des = np.array([fwd_xy[0] * 0.707, fwd_xy[1] * 0.707, 0.707], dtype=float)
        z_down = np.array([0.0, 0.0, -1.0], dtype=float)

        def _run_dls(start_q: np.ndarray | None, n_q: np.ndarray, null_w: float, rot_scale: float = 1.0) -> tuple[np.ndarray, float]:
            self._d_ik.qpos[:] = self.d.qpos
            self._d_ik.mocap_pos[:] = self.d.mocap_pos
            self._d_ik.mocap_quat[:] = self.d.mocap_quat
            if start_q is not None:
                self._d_ik.qpos[qa] = np.clip(start_q, low, high)
            err_norm = 1.0
            for _ in range(max_iter):
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                cur = self._d_ik.site_xpos[info['site_id']]
                pos_err = target_xyz - cur
                err_norm = float(np.linalg.norm(pos_err))
                mujoco.mj_jacSite(self.m, self._d_ik, jacp, jacr, info['site_id'])
                Jp = jacp[:, da]
                if orient_mode in ('top_down', 'level', 'level_flat', 'press_top') and rot_scale > 0.0 and (is_topdown_jaw or is_g1) and len(qa) >= 6:
                    R = self._d_ik.site_xmat[info['site_id']].reshape(3, 3)
                    Jr = jacr[:, da]
                    if is_topdown_jaw:
                        rot_err = np.cross(R[:, 2], z_down)
                        w_rot = 0.22 * rot_scale
                    else:
                        rot_err = 0.5 * (np.cross(R[:, 0], g1_x_des) + np.cross(R[:, 2], g1_z_des))
                        w_rot = 0.14 * rot_scale
                    if err_norm < 0.003 and float(np.linalg.norm(rot_err)) < 0.06:
                        break
                    J = np.vstack([Jp, w_rot * Jr])
                    e = np.concatenate([pos_err, w_rot * rot_err])
                    lam = 0.045
                    J_pinv = J.T @ np.linalg.solve(J @ J.T + (lam ** 2) * np.eye(6), np.eye(6))
                    dq_task = J_pinv @ e
                    q_cur = self._d_ik.qpos[qa]
                    dq_null = null_w * ((eye_n - J_pinv @ J) @ (n_q - q_cur))
                else:
                    if err_norm < 0.003:
                        break
                    lam = 0.045
                    J_pinv = Jp.T @ np.linalg.solve(Jp @ Jp.T + (lam ** 2) * np.eye(3), np.eye(3))
                    dq_task = J_pinv @ pos_err
                    q_cur = self._d_ik.qpos[qa]
                    dq_null = null_w * ((eye_n - J_pinv @ Jp) @ (n_q - q_cur))
                dq = np.clip(dq_task + dq_null, -0.32, 0.32)
                self._d_ik.qpos[qa] = np.clip(q_cur + dq, low, high)
            return self._d_ik.qpos[qa].copy(), err_norm

        # Try BOTH current posture AND clean neutral_q seed so IK NEVER gets trapped in flipped-elbow local minima!
        q_cur_sol, err_cur = _run_dls(seed_q, base_nq, 0.05)
        q_neu_sol, err_neu = _run_dls(base_nq, base_nq, 0.05)
        if err_neu + 0.005 < err_cur:
            best_q, best_err = q_neu_sol, err_neu
        else:
            best_q, best_err = q_cur_sol, err_cur
        # If strict top-down orientation sacrifices >1.5 cm of reach at workspace boundary (e.g. rear Panda reaching far front corners),
        # allow a natural slight wrist tilt so fingertips still physically reach the target cleanly!
        if best_err > 0.015 and orient_mode in ('top_down', 'level', 'level_flat', 'press_top'):
            r_scales = (0.55, 0.35) if orient_mode == 'level_flat' else (0.18, 0.0)
            for rs in r_scales:
                rq, rerr = _run_dls(best_q, base_nq, 0.03, rot_scale=rs)
                if rerr < best_err - 0.004:
                    best_q, best_err = rq, rerr
                if best_err <= 0.008:
                    break
        if not self._robot_col_geom_ids or not self._obstacle_geom_ids or len(qa) < 6:
            return best_q
        best_pen = self._ik_path_max_penetration(qa, q_start, best_q)
        if best_pen <= 0.010 and best_err <= 0.012:
            return best_q

        # Search smooth 7-DoF elbow-swivel branches if path clips or misses target
        cand_nulls: list[np.ndarray] = []
        if len(qa) >= 7:
            for sw in (-0.45, 0.45, -0.85, 0.85, 0.0):
                nq = base_nq.copy()
                nq[1] = max(low[1], base_nq[1] - 0.30)
                nq[2] = sw
                cand_nulls.append(nq)
        else:
            nq = base_nq.copy()
            nq[1] = max(low[1], base_nq[1] - 0.30)
            cand_nulls.append(nq)

        for nq in cand_nulls:
            cq, cerr = _run_dls(base_nq, nq, 0.14)
            cpen = self._ik_path_max_penetration(qa, q_start, cq)
            if (cerr < best_err - 0.005 and cpen <= 0.012) or (cerr < max(0.020, best_err + 0.008) and cpen < best_pen - 0.002):
                best_q, best_err, best_pen = cq, cerr, cpen
                if best_pen <= 0.008 and best_err <= 0.008:
                    return best_q
        return best_q

    def _segment_clearance_z(self, rid: str, p0: np.ndarray, p1: np.ndarray) -> float:
        """Compute safe overhead transit Z clearing all benches and devices along the XY path."""
        assert self.scene_ir is not None
        emb = self._robots[rid]['embodiment']
        z_max = emb.spec.work_height_max_m - 0.025
        top_obs = 0.90
        x0, y0 = float(p0[0]), float(p0[1])
        x1, y1 = float(p1[0]), float(p1[1])
        seg_xmin, seg_xmax = min(x0, x1) - 0.10, max(x0, x1) + 0.10
        seg_ymin, seg_ymax = min(y0, y1) - 0.10, max(y0, y1) + 0.10
        for dev in self.scene_ir.devices:
            dx, dy, dz = dev.position_m
            hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
            if (dx + hx >= seg_xmin and dx - hx <= seg_xmax) and (dy + hy >= seg_ymin and dy - hy <= seg_ymax):
                # For wide asymmetric or deep top-bay benchtop instruments (Cary 5000 UV-Vis, FLS1000 PL,
                # Enlitech EQE, Woollam Ellipsometer), use actual front-bay rim height rather than rear tower roof!
                if dev.device_type == 'uv_vis_spectrometer' and self._robots[rid]['mount_mode'] != 'rear_pedestal' and min(x0, x1) > dx - 0.02:
                    top_obs = max(top_obs, dz + 0.142)
                elif dev.device_type == 'pl_fluorometer' and self._robots[rid]['mount_mode'] != 'rear_pedestal':
                    top_obs = max(top_obs, dz + 0.118)
                elif dev.device_type == 'ipce_eqe_system' and self._robots[rid]['mount_mode'] != 'rear_pedestal':
                    top_obs = max(top_obs, dz + 0.065)
                elif dev.device_type == 'ellipsometer' and self._robots[rid]['mount_mode'] != 'rear_pedestal':
                    top_obs = max(top_obs, dz + 0.06)
                else:
                    top_obs = max(top_obs, dz + hz)
                # Rear-pedestal fixed arms reach OVER rear-hinged open lids; front-aisle humanoids enter from front!
                if self._robots[rid]['mount_mode'] == 'rear_pedestal':
                    lid_gid = self._lid_col_gid_map.get(dev.device_id, -1) if hasattr(self, '_lid_col_gid_map') else -1
                    if lid_gid >= 0:
                        lpos = self.d.geom_xpos[lid_gid]
                        lmat = self.d.geom_xmat[lid_gid].reshape(3, 3)
                        lsz = self.m.geom_size[lid_gid]
                        l_top = float(lpos[2] + np.sum(np.abs(lmat[2, :]) * lsz))
                        top_obs = max(top_obs, l_top)
        held_drop = 0.0
        for an_h, oid_h in self._robots[rid]['held_by_arm'].items():
            if oid_h is not None:
                ospec_h = self.scene_ir.object_map().get(oid_h)
                if ospec_h is not None:
                    ee_z_h = float(self.d.site_xpos[self._robots[rid]['arms'][an_h]['site_id']][2])
                    obj_z_h = float(self.d.xpos[self._obj_body_map[oid_h]][2])
                    held_drop = max(held_drop, float(ospec_h.size_m[2] * 0.5 + max(0.0, ee_z_h - obj_z_h)))
        cad_c = self._robots[rid].get('cad_model', '')
        min_clear = 0.095 if ('g1' in cad_c and 'wheeled' not in cad_c) else 0.14
        return float(min(z_max, max(float(p0[2]), float(p1[2]), top_obs + max(min_clear, held_drop + 0.06))))

    def _drive_arm_segment(
        self,
        rid: str,
        arm_name: str,
        target_xyz: tuple[float, float, float],
        duration_s: float,
        *,
        tight_hand_margin: bool = False,
        orient_mode: str = 'top_down',
        ignore_hand_obs_gid: int = -1,
        cartesian_trim: bool = False,
    ) -> None:
        info = self._robots[rid]['arms'][arm_name]
        qa = info['qpos_adrs']
        q_start = np.array([self.d.qpos[q] for q in qa], dtype=float)
        q_goal = self._solve_arm_ik(
            arm_name, np.asarray(target_xyz, dtype=float), robot_id=rid, orient_mode=orient_mode,
        )
        m_upper = 0.008 if tight_hand_margin else 0.028
        if tight_hand_margin and orient_mode in ('press_front', 'press_top'):
            m_hand = 0.001
        else:
            m_hand = 0.006 if tight_hand_margin else 0.022
        need_filter = self._ik_path_max_violation(rid, qa, q_start, q_goal, margin_m=m_upper, hand_margin_m=m_hand) > 0.002
        if need_filter:
            q_goal = self._project_q_collision_free(
                rid, arm_name, q_goal, margin_m=m_upper, hand_margin_m=m_hand, max_iters=10,
                ignore_hand_obs_gid=ignore_hand_obs_gid,
            )
        max_dq = float(np.max(np.abs(q_goal - q_start)))
        n_steps = min(85, max(14, int(round(duration_s / self.m.opt.timestep)), int(math.ceil(max_dq / 0.055))))
        q_prev = q_start.copy()
        for i in range(1, n_steps + 1):
            u = i / n_steps
            q_target = q_start + u * (q_goal - q_start)
            if need_filter:
                step_lim = 0.14 if float(np.linalg.norm(q_target - q_prev)) > 0.35 else 0.06
                q_raw = q_prev + np.clip(q_target - q_prev, -step_lim, step_lim)
                q_cmd = self._project_q_collision_free(
                    rid, arm_name, q_raw, margin_m=m_upper, hand_margin_m=m_hand, max_iters=10,
                    ignore_hand_obs_gid=ignore_hand_obs_gid,
                )
            else:
                q_cmd = q_target
            q_prev = q_cmd
            for aid, val in zip(info['act_ids'], q_cmd):
                self.d.ctrl[aid] = float(val)
            self._sim_step()
            for _ in range(6):
                lag = float(np.max(np.abs(q_prev - np.array([self.d.qpos[q] for q in qa]))))
                if lag <= 0.09:
                    break
                self._sim_step()
        settle_max = 22 if (tight_hand_margin and orient_mode in ('press_top', 'press_front')) else 12
        for s_i in range(settle_max):
            self._sim_step()
            if s_i >= 11:
                lag_end = float(np.max(np.abs(q_prev - np.array([self.d.qpos[q] for q in qa]))))
                if lag_end <= 0.028:
                    break
        # Closed-loop Cartesian fingertip trim for precision button contact & deep front-entry chambers:
        # cancels steady-state gravity/PD droop while keeping collision projection strictly active!
        if (tight_hand_margin and orient_mode in ('press_top', 'press_front')) or cartesian_trim:
            import mujoco
            tgt_v = np.asarray(target_xyz, dtype=float)
            da = info['dof_adrs']
            low = info['ranges'][:, 0]
            high = info['ranges'][:, 1]
            jacp = np.zeros((3, self.m.nv), dtype=float)
            jacr = np.zeros((3, self.m.nv), dtype=float)
            max_trim_err = 0.120 if cartesian_trim else 0.060
            for _ in range(5):
                ee_live = self.d.site_xpos[info['site_id']].copy()
                err_v = tgt_v - ee_live
                err_n = float(np.linalg.norm(err_v))
                if err_n <= 0.0025 or err_n > max_trim_err:
                    break
                mujoco.mj_jacSite(self.m, self.d, jacp, jacr, info['site_id'])
                Jp = jacp[:, da]
                dq_t = Jp.T @ np.linalg.solve(Jp @ Jp.T + (0.035 ** 2) * np.eye(3), 0.85 * err_v)
                q_cand = np.clip(q_prev + np.clip(dq_t, -0.075, 0.075), low, high)
                q_safe = self._project_q_collision_free(
                    rid, arm_name, q_cand, margin_m=m_upper, hand_margin_m=m_hand, max_iters=8,
                    ignore_hand_obs_gid=ignore_hand_obs_gid,
                )
                if float(np.max(np.abs(q_safe - q_prev))) < 1e-4:
                    break
                q_prev = q_safe
                for aid, val in zip(info['act_ids'], q_prev):
                    self.d.ctrl[aid] = float(val)
                for _ in range(6):
                    self._sim_step()

    def _drive_arm_to_xyz(
        self,
        arm_name: str,
        target_xyz: tuple[float, float, float],
        duration_s: float,
        *,
        robot_id: str | None = None,
        collision_free: bool = True,
        tight_hand_margin: bool = False,
        orient_mode: str = 'top_down',
    ) -> None:
        rid = self._resolve_rid(robot_id)
        info = self._robots[rid]['arms'][arm_name]
        cur_ee = self.d.site_xpos[info['site_id']].copy()
        dst = np.asarray(target_xyz, dtype=float)
        horiz = float(np.linalg.norm(dst[:2] - cur_ee[:2]))

        if not collision_free or horiz < 0.085:
            self._drive_arm_segment(
                rid, arm_name, target_xyz, duration_s,
                tight_hand_margin=tight_hand_margin, orient_mode=orient_mode,
            )
            return

        z_safe = self._segment_clearance_z(rid, cur_ee, dst)
        waypoints: list[tuple[float, float, float]] = []
        if (
            orient_mode == 'press_front'
            and self._robots[rid]['mount_mode'] != 'rear_pedestal'
            and float(dst[2]) < 0.88
            and self._front_entry_y_for_point((float(dst[0]), float(dst[1]) + 0.08, float(dst[2]) + 0.16)) is not None
        ):
            # Tall front-loading closed-roof cabinets (e.g. Binder VD 23 vacuum oven lower controller):
            # pull into the clear front aisle, descend in open air to button height, then approach horizontally!
            base_y = float(self.d.mocap_pos[self._robots[rid]['mocap_id']][1])
            aisle_y = min(float(dst[1]) - 0.06, base_y + 0.22)
            waypoints.append((float(cur_ee[0]), aisle_y, float(cur_ee[2])))
            waypoints.append((float(dst[0]), aisle_y, float(dst[2])))
            waypoints.append((float(dst[0]), float(dst[1]), float(dst[2])))
        else:
            if float(cur_ee[2]) < z_safe - 0.03:
                # If lifting up from low neutral pose right beside a bench front edge, step 4 cm back into aisle while lifting!
                lift_y = min(float(cur_ee[1]), float(self.d.mocap_pos[self._robots[rid]['mocap_id']][1]) + 0.16) if (float(cur_ee[2]) < 0.84 and self._robots[rid]['mount_mode'] != 'rear_pedestal') else float(cur_ee[1])
                waypoints.append((float(cur_ee[0]), lift_y, z_safe))
            if horiz > 0.34:
                mx = 0.5 * (float(cur_ee[0]) + float(dst[0]))
                my = 0.5 * (float(cur_ee[1]) + float(dst[1]))
                waypoints.append((mx, my, z_safe))
            if float(dst[2]) < z_safe - 0.03:
                waypoints.append((float(dst[0]), float(dst[1]), z_safe))
            waypoints.append((float(dst[0]), float(dst[1]), float(dst[2])))

        seg_dur = max(0.08, duration_s / max(1, len(waypoints)))
        for idx, wp in enumerate(waypoints):
            is_last = (idx == len(waypoints) - 1)
            wp_orient = 'top_down' if (not is_last and orient_mode == 'press_top') else orient_mode
            self._drive_arm_segment(
                rid, arm_name, wp, seg_dur,
                tight_hand_margin=(tight_hand_margin and is_last),
                orient_mode=wp_orient,
            )

    def _choose_arm_for_attach(self, rid: str, target_x: float | None = None) -> str | None:
        r = self._robots[rid]
        held = r['held_by_arm']
        free = [a for a in ('right', 'left') if a in held and held[a] is None]
        if not free:
            return None
        if len(free) == 1 or target_x is None:
            return free[0]
        base_x = float(self.d.mocap_pos[r['mocap_id']][0])
        return 'right' if target_x >= base_x else 'left'

    def _arm_holding(self, rid: str, object_id: str) -> str | None:
        for aname, oid in self._robots[rid]['held_by_arm'].items():
            if oid == object_id:
                return aname
        return None

    def _set_gripper(self, rid: str, arm_name: str, closed: bool) -> None:
        info = self._robots[rid]['arms'][arm_name]
        val = info['grip_closed'] if closed else info['grip_open']
        for gaid in info['grip_act_ids']:
            self.d.ctrl[gaid] = val

    def _set_waist_lean(self, rid: str, target_rad: float, steps: int = 12) -> None:
        """Smoothly actuate humanoid torso pitch joint (real whole-body forward lean for deep 1:1 instruments)."""
        r = self._robots[rid]
        aid = r.get('waist_pitch_act_id')
        if aid is None:
            return
        clamped = max(0.0, min(0.44, float(target_rad)))
        cur = float(self.d.ctrl[aid])
        if abs(clamped - cur) < 0.015:
            return
        for i in range(1, max(2, steps) + 1):
            u = i / max(2, steps)
            self.d.ctrl[aid] = cur + u * (clamped - cur)
            for an_cb, info_cb in r['arms'].items():
                q_cur_cb = np.array([self.d.ctrl[a_id] for a_id in info_cb['act_ids']], dtype=float)
                q_safe_cb = self._project_q_collision_free(rid, an_cb, q_cur_cb, margin_m=0.036, hand_margin_m=0.032, max_iters=10)
                if float(np.max(np.abs(q_safe_cb - q_cur_cb))) > 1e-3:
                    for a_id, val in zip(info_cb['act_ids'], q_safe_cb):
                        self.d.ctrl[a_id] = float(val)
            self._sim_step()
        for _ in range(4):
            self._sim_step()

    def _open_front_door_min_y(self, x_lo: float, x_hi: float, *, exclude_device_id: str | None = None) -> float | None:
        """Return the frontmost world Y of any open front-hinged instrument door along [x_lo, x_hi]."""
        if self.scene_ir is None or not hasattr(self, '_lid_col_gid_map'):
            return None
        min_y: float | None = None
        for dev in self.scene_ir.devices:
            if dev.device_id == exclude_device_id:
                continue
            lmeta = self._lid_meta.get(dev.device_id)
            if not lmeta or lmeta.get('front_entry_y') is None:
                continue
            if abs(self.get_device_lid_angle(dev.device_id)) < 0.25:
                continue
            lgid = self._lid_col_gid_map.get(dev.device_id, -1)
            if lgid < 0:
                continue
            lpos = self.d.geom_xpos[lgid]
            lmat = self.d.geom_xmat[lgid].reshape(3, 3)
            lsz = self.m.geom_size[lgid]
            dx_ext = float(np.sum(np.abs(lmat[0, :]) * lsz))
            dy_ext = float(np.sum(np.abs(lmat[1, :]) * lsz))
            if (float(lpos[0]) + dx_ext >= x_lo - 0.36) and (float(lpos[0]) - dx_ext <= x_hi + 0.36):
                tip_y = float(lpos[1]) - dy_ext
                min_y = tip_y if min_y is None else min(min_y, tip_y)
        return min_y

    def _approach_base_for_target(
        self,
        rid: str,
        target_xyz: tuple[float, float, float],
        arm_name: str,
    ) -> None:
        """For mobile robots, smoothly step base right in front of `target_xyz` so real CAD arms physically reach it!"""
        assert self.scene_ir is not None
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        if not emb.spec.can_navigate:
            return
        cur_base = self.d.mocap_pos[r['mocap_id']].copy()
        tx, ty, _ = float(target_xyz[0]), float(target_xyz[1]), float(target_xyz[2])
        # Find nearest bench in X
        bench = min(self.scene_ir.benches, key=lambda b: abs(b.position_m[0] - tx))
        front_y = float(bench.position_m[1] - bench.size_m[1] * 0.5)
        cad = r.get('cad_model', '')
        if 'g1' in cad:
            sh_x = 0.10 if arm_name == 'right' else -0.10
            base_r = 0.195 if 'wheeled' in cad else 0.230
            stand_back = 0.32
        else:
            sh_x = 0.0
            base_r = 0.295
            stand_back = 0.42
        # Span the full width of dynamically sized 1:1 commercial benches (never clamp at legacy 0.56 m!)
        x_span = max(0.56, bench.size_m[0] * 0.5 - 0.14)
        desired_x = max(bench.position_m[0] - x_span, min(bench.position_m[0] + x_span, tx - sh_x))
        max_y = front_y - base_r
        min_y = front_y - 0.42
        desired_y = max(min_y, min(max_y, ty - stand_back))
        dst_base = np.array([desired_x, desired_y, 0.0], dtype=float)
        delta = dst_base - cur_base
        dist = float(np.linalg.norm(delta[:2]))
        if dist >= 0.025:
            # Return torso upright before walking laterally
            self._set_waist_lean(rid, 0.0, steps=8)
            # If repositioning while standing flush against the bench, dip cleanly back into the clear front aisle first!
            gait_ids = r['gait_act_ids']
            transit_door_y = self._open_front_door_min_y(min(float(cur_base[0]), desired_x), max(float(cur_base[0]), desired_x))
            if dist > 0.05 and (cur_base[1] > front_y - base_r - 0.14 or transit_door_y is not None):
                self._retract_arms_for_transit(rid, only_free=True)
                y_dip = front_y - base_r - 0.22
                if transit_door_y is not None:
                    y_dip = min(y_dip, transit_door_y - 0.34)
                wps = [
                    np.array([cur_base[0], y_dip, 0.0], dtype=float),
                    np.array([desired_x, y_dip, 0.0], dtype=float),
                    dst_base,
                ]
            else:
                wps = [dst_base]
            seg_start = cur_base.copy()
            for wp_idx, wp in enumerate(wps):
                sd = wp - seg_start
                sdist = float(np.linalg.norm(sd[:2]))
                if sdist >= 1e-4:
                    sdur = emb.navigation_duration_s((float(seg_start[0]), float(seg_start[1])), (float(wp[0]), float(wp[1])))
                    n_steps = max(4, min(45, int(round(sdur / self.m.opt.timestep))))
                    for i in range(1, n_steps + 1):
                        u = i / n_steps
                        # Whole-body C1-CBF guard during base approach: yield any arm cleanly clear BEFORE base steps forward!
                        self.d.mocap_pos[r['mocap_id']] = seg_start + u * sd
                        yielded_arms: list[tuple[str, np.ndarray]] = []
                        for an_cb, info_cb in r['arms'].items():
                            q_cur_cb = np.array([self.d.ctrl[aid] for aid in info_cb['act_ids']], dtype=float)
                            q_safe_cb = self._project_q_collision_free(rid, an_cb, q_cur_cb, margin_m=0.040, hand_margin_m=0.040, max_iters=14)
                            if float(np.max(np.abs(q_safe_cb - q_cur_cb))) > 1e-3:
                                for aid, val in zip(info_cb['act_ids'], q_safe_cb):
                                    self.d.ctrl[aid] = float(val)
                                yielded_arms.append((an_cb, q_safe_cb))
                        if yielded_arms:
                            # Hold base at previous safe pose until PD servo actually clears the obstacle!
                            self.d.mocap_pos[r['mocap_id']] = seg_start + ((i - 1) / n_steps) * sd
                            for _ in range(18):
                                self._sim_step()
                                lag_cb = max(
                                    float(np.max(np.abs(qs - np.array([self.d.qpos[q] for q in r['arms'][an]['qpos_adrs']]))))
                                    for an, qs in yielded_arms
                                )
                                if lag_cb <= 0.03:
                                    break
                            self.d.mocap_pos[r['mocap_id']] = seg_start + u * sd
                        if gait_ids and sdist > 0.05:
                            phase = 2.0 * math.pi * (sdist / 0.45) * u
                            amp = 0.24 * math.sin(math.pi * u)
                            self.d.ctrl[gait_ids[0]] = amp * math.sin(phase)
                            self.d.ctrl[gait_ids[1]] = max(0.0, amp * math.sin(phase))
                            self.d.ctrl[gait_ids[2]] = -amp * math.sin(phase)
                            self.d.ctrl[gait_ids[3]] = max(0.0, -amp * math.sin(phase))
                        self._sim_step()
                seg_start = wp.copy()
                if len(wps) > 1 and wp_idx == 0:
                    # While standing in clear aisle before approaching tall 1:1 instruments, raise held tall vessels to chest carry pose!
                    for an_h, oid_h in r['held_by_arm'].items():
                        if oid_h is not None:
                            bx_c = float(self.d.mocap_pos[r['mocap_id']][0]) + (0.12 if an_h == 'right' else -0.12)
                            by_c = float(self.d.mocap_pos[r['mocap_id']][1]) + 0.24
                            bz_c = min(emb.spec.work_height_max_m - 0.04, max(1.06, float(target_xyz[2]) + 0.08))
                            self._drive_arm_segment(rid, an_h, (bx_c, by_c, bz_c), 0.16, tight_hand_margin=False, orient_mode='level')
            for gid in gait_ids:
                self.d.ctrl[gid] = 0.0
            for _ in range(4):
                self._sim_step()
            r['nav_distance_m'] += dist

        # Engage natural forward waist-pitch lean when reaching deep 1:1 commercial instrument handles/ports!
        final_y = float(self.d.mocap_pos[r['mocap_id']][1])
        reach_y = ty - final_y
        if r.get('waist_pitch_act_id') is not None:
            # Natural ergonomic torso lean when reaching deep (>0.47 m) OR low-bench thin objects (<0.66 m)!
            lean_y = max(0.0, (reach_y - 0.47) * 2.6)
            lean_z = max(0.0, (0.66 - float(target_xyz[2])) * 3.5)
            lean = min(0.36, max(lean_y, lean_z))
            cur_lean = float(self.d.ctrl[r['waist_pitch_act_id']])
            if lean > 0.05 and abs(lean - cur_lean) > 0.04 and r['held_by_arm'].get(arm_name) is None:
                # Raise a hanging neutral arm cleanly above the bench front edge BEFORE leaning torso forward!
                cur_ee_w = self.d.site_xpos[r['arms'][arm_name]['site_id']].copy()
                if float(cur_ee_w[2]) < 0.90:
                    bx_w = float(self.d.mocap_pos[r['mocap_id']][0]) + (0.10 if arm_name == 'right' else -0.10)
                    self._drive_arm_segment(
                        rid, arm_name, (bx_w, final_y + 0.16, 1.04), 0.16,
                        tight_hand_margin=True, orient_mode='position',
                    )
            self._set_waist_lean(rid, lean, steps=12)

    def move_base(
        self,
        target_xy: tuple[float, float],
        target_yaw: float | None = None,
        *,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        ok, msg = emb.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        self._set_waist_lean(rid, 0.0, steps=8)
        cur_base = self.d.mocap_pos[r['mocap_id']].copy()
        dst_base = np.array([target_xy[0], target_xy[1], 0.0], dtype=float)
        delta = dst_base - cur_base
        dist = float(np.linalg.norm(delta[:2]))
        dur = emb.navigation_duration_s((float(cur_base[0]), float(cur_base[1])), target_xy)
        gait_ids = r['gait_act_ids']
        holding_any = any(v is not None for v in r['held_by_arm'].values())
        lateral_transit = dist > 0.22 and abs(float(delta[0])) > 0.20 and emb.spec.can_navigate
        if lateral_transit:
            open_door_y = self._open_front_door_min_y(min(float(cur_base[0]), float(dst_base[0])), max(float(cur_base[0]), float(dst_base[0])))
            if (not holding_any) or open_door_y is not None:
                # With a front-hinged door standing open beside us (the hand may be reaching in behind its plate),
                # withdraw BOTH arms first -- even a loaded one (the specimen stays welded to the hand) -- before
                # the base backs out; otherwise the base drags the arm into the open door leaf.
                self._retract_arms_for_transit(rid)
            y_corridor = min(float(cur_base[1]), float(dst_base[1])) - 0.24
            if open_door_y is not None:
                y_corridor = min(y_corridor, open_door_y - 0.34)
            nav_waypoints = [
                np.array([float(cur_base[0]), y_corridor, 0.0], dtype=float),
                np.array([float(dst_base[0]), y_corridor, 0.0], dtype=float),
                dst_base,
            ]
        else:
            if dist > 0.08 and not holding_any:
                self._retract_arms_for_transit(rid)
            nav_waypoints = [dst_base]

        seg_start = cur_base.copy()
        for wp_idx, wp in enumerate(nav_waypoints):
            seg_delta = wp - seg_start
            seg_dist = float(np.linalg.norm(seg_delta[:2]))
            if seg_dist >= 1e-4:
                seg_dur = emb.navigation_duration_s((float(seg_start[0]), float(seg_start[1])), (float(wp[0]), float(wp[1])))
                n_steps = max(4, min(65, int(round(seg_dur / self.m.opt.timestep))))
                for i in range(1, n_steps + 1):
                    u = i / n_steps
                    self.d.mocap_pos[r['mocap_id']] = seg_start + u * seg_delta
                    if gait_ids and seg_dist > 0.05:
                        phase = 2.0 * math.pi * (seg_dist / 0.45) * u
                        amp = 0.28 * math.sin(math.pi * u)
                        self.d.ctrl[gait_ids[0]] = amp * math.sin(phase)
                        self.d.ctrl[gait_ids[1]] = max(0.0, amp * math.sin(phase))
                        self.d.ctrl[gait_ids[2]] = -amp * math.sin(phase)
                        self.d.ctrl[gait_ids[3]] = max(0.0, -amp * math.sin(phase))
                    self._sim_step()
            seg_start = wp.copy()
            if lateral_transit and holding_any and wp_idx == 0:
                # Hold object comfortably in front of chest while walking between stations
                for aname, held_oid in r['held_by_arm'].items():
                    if held_oid is not None:
                        bx = float(self.d.mocap_pos[r['mocap_id']][0]) + (0.12 if aname == 'right' else -0.12)
                        by = float(self.d.mocap_pos[r['mocap_id']][1]) + 0.28
                        self._drive_arm_segment(rid, aname, (bx, by, 1.00), 0.14, tight_hand_margin=False)
        for gid in gait_ids:
            self.d.ctrl[gid] = 0.0
        for _ in range(4):
            self._sim_step()
        r['nav_distance_m'] += dist
        return {'ok': True, 'duration_s': dur, 'robot_id': rid, 'base_xy': self.d.mocap_pos[r['mocap_id']][:2].tolist()}

    def move_ee(
        self,
        target_xyz: tuple[float, float, float],
        *,
        arm_name: str | None = None,
        robot_id: str | None = None,
        orient_mode: str = 'top_down',
    ) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        aname = arm_name or self._choose_arm_for_attach(rid, target_x=float(target_xyz[0])) or ('right' if 'right' in r['arms'] else next(iter(r['arms'])))
        self._approach_base_for_target(rid, target_xyz, aname)
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok, msg = emb.can_reach(base_xy, target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        cur_ee = self.d.site_xpos[r['arms'][aname]['site_id']].copy()
        dist = float(np.linalg.norm(np.asarray(target_xyz, dtype=float) - cur_ee))
        dur = max(0.08, dist / max(0.25, emb.spec.manip_speed_mps))
        loads = {}
        if orient_mode in ('press_front', 'press_top'):
            hands = r['hand_col_geom_ids']
            other = '_col_l_hand' if aname == 'right' else '_col_r_hand'
            self._press_contacts = ({g for g in hands if not self.m.geom(g).name.endswith(other)}, loads)
        try:
            self._drive_arm_to_xyz(
                aname, target_xyz, dur, robot_id=rid, collision_free=True,
                tight_hand_margin=True, orient_mode=orient_mode,
            )
        finally:
            self._press_contacts = None
        return {
            'ok': True,
            'control_peak_n': loads,
            'duration_s': dur,
            'robot_id': rid,
            'arm': aname,
            'ee_xyz': self.d.site_xpos[r['arms'][aname]['site_id']].tolist(),
        }

    def step_ee_delta(
        self,
        target_xyz: tuple[float, float, float],
        *,
        arm_name: str | None = None,
        robot_id: str | None = None,
        n_sim_steps: int = 6,
    ) -> dict[str, Any]:
        """Fast 40 Hz continuous VLA delta-EE step (1 DLS IK solve + 6 real MuJoCo physics steps)."""
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok, msg = emb.can_reach(base_xy, target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        aname = arm_name or ('right' if 'right' in r['arms'] else next(iter(r['arms'])))
        info = r['arms'][aname]
        q_goal = self._solve_arm_ik(aname, np.asarray(target_xyz, dtype=float), robot_id=rid, max_iter=24)
        q_start = np.array([self.d.qpos[q] for q in info['qpos_adrs']], dtype=float)
        for i in range(1, max(2, n_sim_steps) + 1):
            u = i / max(2, n_sim_steps)
            q_cmd = q_start + u * (q_goal - q_start)
            for aid, val in zip(info['act_ids'], q_cmd):
                self.d.ctrl[aid] = float(val)
            self._sim_step()
        return {'ok': True, 'robot_id': rid, 'ee_xyz': self.d.site_xpos[info['site_id']].tolist()}

    def _device_at_point(self, xyz: tuple[float, float, float]) -> DeviceIR | None:
        if self.scene_ir is None:
            return None
        px, py, pz = float(xyz[0]), float(xyz[1]), float(xyz[2])
        for dev in self.scene_ir.devices:
            dx, dy, dz = dev.position_m
            hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
            if abs(px - dx) <= hx + 0.02 and abs(py - dy) <= hy + 0.02 and abs(pz - dz) <= hz + 0.03:
                return dev
        return None

    def _front_entry_y_for_point(self, xyz: tuple[float, float, float]) -> float | None:
        """If `xyz` lies inside a front-loading cabinet or under-lamp open-front stage, return safe front entry Y."""
        if self.scene_ir is None:
            return None
        px, py, pz = float(xyz[0]), float(xyz[1]), float(xyz[2])
        for dev in self.scene_ir.devices:
            dx, dy, dz = dev.position_m
            hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
            if not (abs(px - dx) <= hx + 0.02 and abs(py - dy) <= hy + 0.02 and abs(pz - dz) <= hz + 0.02):
                continue
            lmeta = self._lid_meta.get(dev.device_id)
            if lmeta and lmeta.get('front_entry_y') is not None:
                return float(lmeta['front_entry_y'])
            if dev.device_type in {'outdoor_test_rig', 'ellipsometer'}:
                # Overhanging xenon lamp head / dual tilted goniometer arms: slide horizontally from front!
                return float(dy - hy - 0.04)
        return None

    def attach_object(self, object_id: str, *, robot_id: str | None = None) -> dict[str, Any]:
        """Physically descend gripper onto specimen, verify <= 3.5 cm fingertip contact (ZERO telekinesis!), close jaws, lift."""
        import mujoco

        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        if object_id not in self._obj_body_map:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if self._arm_holding(rid, object_id) is not None:
            return {'ok': True, 'held': self.held_object_ids, 'robot_id': rid}
        obj_spec = self.scene_ir.object_map()[object_id]
        ok_m, msg_m = emb.can_lift(obj_spec.mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.d.xpos[self._obj_body_map[object_id]].copy()
        fe_y_pre = self._front_entry_y_for_point((float(pos[0]), float(pos[1]), float(pos[2])))
        if fe_y_pre is not None and 'right' in r['held_by_arm'] and r['held_by_arm']['right'] is None:
            # Left-hinged front doors swing outward to -X; always use the free right arm from the open front/right corridor!
            aname = 'right'
        else:
            aname = self._choose_arm_for_attach(rid, target_x=float(pos[0]))
        if aname is None:
            return {
                'ok': False,
                'error': f'{emb.spec.embodiment_id!r} ({rid}) has {emb.spec.num_arms} arm(s) '
                         f'and is already holding {list(r["held_by_arm"].values())}',
            }

        # 1. Step mobile base right up in front of object so real CAD arm reaches cleanly
        self._approach_base_for_target(rid, (float(pos[0]), float(pos[1]), float(pos[2])), aname)
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok_r, msg_r = emb.can_reach(base_xy, (float(pos[0]), float(pos[1]), float(pos[2])))
        if not ok_r:
            return {'ok': False, 'error': msg_r}

        # 2. Open jaws, hover directly above object, then descend straight onto object center!
        self._set_gripper(rid, aname, closed=False)
        for _ in range(6):
            self._sim_step()
        pos = self.d.xpos[self._obj_body_map[object_id]].copy()
        z_max = emb.spec.work_height_max_m - 0.02
        thin_lift = max(0.002, 0.026 - obj_spec.size_m[2] * 0.5) if ('g1' in r.get('cad_model', '') and obj_spec.size_m[2] < 0.030) else 0.002
        grasp_z = min(z_max, float(pos[2]) + thin_lift)
        fe_y = self._front_entry_y_for_point((float(pos[0]), float(pos[1]), float(pos[2])))
        in_narrow_top_chamber = False
        dev_here = None
        if fe_y is not None:
            # Front-loading sliding-door/hinged chamber (e.g. Rigaku MiniFlex 600, Binder VD 23, MBRAUN Glovebox, Labconco Fume Hood):
            # lift in clear front aisle above front sill (>= base_y + 0.20 m), slide in above specimen, then lower straight to grasp!
            aisle_y_in = max(fe_y, float(self.d.mocap_pos[r['mocap_id']][1]) + 0.20)
            entry_z = min(z_max, grasp_z + 0.055)
            self._drive_arm_segment(rid, aname, (float(pos[0]), aisle_y_in, entry_z), 0.24, tight_hand_margin=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), entry_z), 0.20, tight_hand_margin=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), grasp_z), 0.16, tight_hand_margin=True, orient_mode='position', cartesian_trim=True)
        else:
            dev_here = self._device_at_point((float(pos[0]), float(pos[1]), float(pos[2])))
            in_narrow_top_chamber = (dev_here is not None and dev_here.device_type == 'analytical_balance')
            if 'g1' in r.get('cad_model', '') and obj_spec.size_m[2] >= 0.12:
                g_orient = 'level_flat'
            elif dev_here is not None and dev_here.device_type in {'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system'} and r['mount_mode'] != 'rear_pedestal':
                g_orient = 'position'
            elif 'g1' in r.get('cad_model', '') and not in_narrow_top_chamber and obj_spec.size_m[0] >= 0.050 and obj_spec.size_m[2] >= 0.068:
                g_orient = 'level_flat'
            elif 'g1' in r.get('cad_model', '') and not in_narrow_top_chamber and obj_spec.size_m[2] >= 0.075:
                g_orient = 'level'
            else:
                g_orient = 'top_down'
            if 'g1' in r.get('cad_model', '') and obj_spec.size_m[2] >= 0.12:
                # Tall slender tubes (e.g. 178 mm NMR tubes): approach horizontally dead-vertical (`level_flat`, 0 deg)
                pre_xyz = (float(pos[0]), float(pos[1]) - 0.14, min(z_max, grasp_z + 0.02))
                self._drive_arm_to_xyz(aname, pre_xyz, 0.24, robot_id=rid, collision_free=True, orient_mode='level_flat')
                self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), grasp_z), 0.24, tight_hand_margin=True, orient_mode='level_flat')
            else:
                hover_z = max(float(pos[2]) + obj_spec.size_m[2] * 0.5 + 0.13, self._segment_clearance_z(rid, self.d.site_xpos[r['arms'][aname]['site_id']].copy(), pos) if r['mount_mode'] == 'rear_pedestal' else 0.0)
                if dev_here is not None and dev_here.device_type in {'analytical_balance', 'uv_vis_spectrometer', 'ipce_eqe_system', 'pl_fluorometer', 'spin_coater', 'centrifuge'}:
                    rim_off = {'uv_vis_spectrometer': 0.142, 'pl_fluorometer': 0.118, 'ipce_eqe_system': 0.065}.get(dev_here.device_type, dev_here.size_m[2] * 0.5)
                    wall_top_z = dev_here.position_m[2] + rim_off
                    hover_z = max(hover_z, wall_top_z + obj_spec.size_m[2] * 0.5 + 0.04)
                hover_z = min(z_max, hover_z)
                self._drive_arm_to_xyz(aname, (float(pos[0]), float(pos[1]), hover_z), 0.26, robot_id=rid, collision_free=True, orient_mode=g_orient)
                self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), grasp_z), 0.26, tight_hand_margin=True, orient_mode=g_orient, cartesian_trim=(dev_here is not None and dev_here.device_type in {'analytical_balance', 'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system'}))

        # 3. HARD ANTI-TELEKINESIS CONTACT GATE: fingertips MUST physically reach specimen (<= 3.5 cm surface gap)!
        info = r['arms'][aname]
        ee_site_p = self.d.site_xpos[info['site_id']].copy()
        obj_p = self.d.xpos[self._obj_body_map[object_id]].copy()
        if fe_y is None and float(np.linalg.norm(ee_site_p - obj_p)) - 0.5 * float(max(obj_spec.size_m)) > 0.035:
            # The planner's orientation-constrained IK stopped short of a deep sample bay: finish the reach with a
            # position-only Jacobian servo of the fingertip site (real joint motion, collision-projected).
            self._servo_site_to(rid, aname, (float(obj_p[0]), float(obj_p[1]), float(grasp_z)))
            ee_site_p = self.d.site_xpos[info['site_id']].copy()
            obj_p = self.d.xpos[self._obj_body_map[object_id]].copy()
        ee_dist = float(np.linalg.norm(ee_site_p - obj_p))
        obj_rad = 0.5 * float(max(obj_spec.size_m))
        contact_gap = max(0.0, ee_dist - obj_rad)
        self._max_grasp_contact_gap_m = max(self._max_grasp_contact_gap_m, contact_gap)
        if contact_gap > 0.035:
            return {
                'ok': False,
                'error': f'grasp_contact_missed: {rid}/{aname} ee_dist={ee_dist:.3f}m surface_gap={contact_gap:.3f}m (>0.035m)',
            }

        # 4. Physically close jaws around specimen and lock contact grasp weld at true fingertip pose!
        self._set_gripper(rid, aname, closed=True)
        for _ in range(16):
            self._sim_step()
        obj_p = self.d.xpos[self._obj_body_map[object_id]].copy()
        eq_id = r['grasp_eq_map'][(aname, object_id)]
        ee_bid = int(self.m.eq_obj1id[eq_id])
        ee_p = self.d.xpos[ee_bid].copy()
        ee_R = self.d.xmat[ee_bid].reshape(3, 3).copy()
        ee_q = self.d.xquat[ee_bid].copy()
        obj_q = self.d.xquat[self._obj_body_map[object_id]].copy()
        rel_p = ee_R.T @ (obj_p - ee_p)
        ee_q_inv = np.zeros(4, dtype=float)
        rel_q = np.zeros(4, dtype=float)
        mujoco.mju_negQuat(ee_q_inv, ee_q)
        mujoco.mju_mulQuat(rel_q, ee_q_inv, obj_q)
        self.m.eq_data[eq_id, 3:6] = rel_p
        self.m.eq_data[eq_id, 6:10] = rel_q
        self.d.eq_active[eq_id] = 1
        self._set_object_collision_mode(object_id, held=True)
        mujoco.mj_forward(self.m, self.d)
        r['held_by_arm'][aname] = object_id
        for _ in range(8):
            self._sim_step()

        # 5. Smoothly extract grasped object (horizontally out of front-loading chamber, or straight up off bench!)
        if fe_y is not None:
            self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), min(z_max, grasp_z + 0.025)), 0.12, tight_hand_margin=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, (float(pos[0]), fe_y, min(z_max, grasp_z + 0.025)), 0.18, tight_hand_margin=True, orient_mode='position')
        else:
            lift_z = float(pos[2]) + (0.11 if ('g1' in r.get('cad_model', '') and obj_spec.size_m[2] >= 0.068) else 0.15)
            if dev_here is not None and dev_here.device_type in {'analytical_balance', 'uv_vis_spectrometer', 'ipce_eqe_system', 'pl_fluorometer', 'spin_coater', 'centrifuge'}:
                rim_off = {'uv_vis_spectrometer': 0.142, 'pl_fluorometer': 0.118, 'ipce_eqe_system': 0.065}.get(dev_here.device_type, dev_here.size_m[2] * 0.5)
                wall_top_z = dev_here.position_m[2] + rim_off
                lift_z = max(lift_z, wall_top_z + obj_spec.size_m[2] * 0.5 + 0.04)
            lift_z = min(z_max, lift_z)
            if 'g1' in r.get('cad_model', '') and obj_spec.size_m[2] >= 0.12:
                l_orient = 'level_flat'
            elif dev_here is not None and dev_here.device_type in {'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system'} and r['mount_mode'] != 'rear_pedestal':
                l_orient = 'position'
            elif 'g1' in r.get('cad_model', '') and not in_narrow_top_chamber and obj_spec.size_m[0] >= 0.050 and obj_spec.size_m[2] >= 0.068:
                l_orient = 'level_flat'
            elif 'g1' in r.get('cad_model', '') and not in_narrow_top_chamber and obj_spec.size_m[2] >= 0.075:
                l_orient = 'level'
            else:
                l_orient = 'top_down'
            self._drive_arm_segment(rid, aname, (float(pos[0]), float(pos[1]), lift_z), 0.18, tight_hand_margin=True, orient_mode=l_orient)
        return {
            'ok': True,
            'held': self.held_object_ids,
            'arm': aname,
            'robot_id': rid,
            'contact_gap_m': round(contact_gap, 4),
        }

    def _servo_site_to(
        self,
        rid: str,
        aname: str,
        target_xyz: tuple[float, float, float],
        *,
        iters: int = 70,
        tol_m: float = 0.006,
    ) -> float:
        """Position-only damped-Jacobian servo of the arm's fingertip site (orientation left free).

        Each step is a small joint increment sent to the position actuators, passed through the collision
        projection, followed by real physics steps. Keeps the best configuration seen. Returns final distance.
        """
        import mujoco

        r = self._robots[rid]
        info = r['arms'][aname]
        da = info['dof_adrs']
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        jacp = np.zeros((3, self.m.nv))
        jacr = np.zeros((3, self.m.nv))
        tgt = np.asarray(target_xyz, dtype=float)
        best_d = float(np.linalg.norm(tgt - self.d.site_xpos[info['site_id']]))
        best_q = np.array([self.d.ctrl[a] for a in info['act_ids']], dtype=float)
        for _ in range(iters):
            err = tgt - self.d.site_xpos[info['site_id']]
            if float(np.linalg.norm(err)) < tol_m:
                break
            mujoco.mj_jacSite(self.m, self.d, jacp, jacr, info['site_id'])
            Jp = jacp[:, da]
            dq = Jp.T @ np.linalg.solve(Jp @ Jp.T + (0.05 ** 2) * np.eye(3), np.clip(err, -0.012, 0.012))
            dq = np.clip(0.6 * dq, -0.03, 0.03)
            q_cur = np.array([self.d.ctrl[a] for a in info['act_ids']], dtype=float)
            q_cmd = np.clip(q_cur + dq, low, high)
            q_cmd = self._project_q_collision_free(rid, aname, q_cmd, margin_m=0.016, hand_margin_m=0.004, max_iters=6)
            for a, v in zip(info['act_ids'], q_cmd):
                self.d.ctrl[a] = float(v)
            for _ in range(8):
                self._sim_step()
            d_now = float(np.linalg.norm(tgt - self.d.site_xpos[info['site_id']]))
            if d_now < best_d:
                best_d, best_q = d_now, q_cmd.copy()
            elif d_now > best_d + 0.03:
                break
        for a, v in zip(info['act_ids'], best_q):
            self.d.ctrl[a] = float(v)
        for _ in range(20):
            self._sim_step()
        return float(np.linalg.norm(tgt - self.d.site_xpos[info['site_id']]))

    def _upright_held_object(
        self,
        rid: str,
        aname: str,
        object_id: str,
        hold_xyz: tuple[float, float, float],
        *,
        iters: int = 60,
        tol_rad: float = 0.12,
        w_rot: float = 0.6,
        pos_w: float = 4.0,
    ) -> float:
        """Rotate the wrist so a welded held object's own +Z axis points straight up, holding its centre at hold_xyz.

        Uses the arm Jacobian of the OBJECT body (point + rotation), small damped steps, and the existing
        collision projection, so the correction is a real joint-space motion (no pose teleport). Returns final tilt.
        """
        import mujoco

        r = self._robots[rid]
        info = r['arms'][aname]
        da = info['dof_adrs']
        bid = self._obj_body_map[object_id]
        ee_bid = int(self.m.eq_obj1id[r['grasp_eq_map'][(aname, object_id)]])
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        jacp = np.zeros((3, self.m.nv))
        jacr = np.zeros((3, self.m.nv))
        z_up = np.array([0.0, 0.0, 1.0], dtype=float)
        hold = np.asarray(hold_xyz, dtype=float)

        def _tilt() -> float:
            return math.acos(max(-1.0, min(1.0, float(self.d.xmat[bid].reshape(3, 3)[2, 2]))))

        def _score() -> float:
            return _tilt() + pos_w * float(np.linalg.norm(hold - self.d.xpos[bid]))

        best_score = _score()
        best_q = np.array([self.d.ctrl[a] for a in info['act_ids']], dtype=float)
        for _ in range(iters):
            R = self.d.xmat[bid].reshape(3, 3)
            rot_err = np.cross(R[:, 2], z_up)
            pos_err = hold - self.d.xpos[bid]
            if float(np.linalg.norm(rot_err)) < math.sin(tol_rad) and float(R[2, 2]) > 0.0 and float(np.linalg.norm(pos_err)) < 0.006:
                break
            # The object is a free body welded to the hand, so its own Jacobian has no arm columns. Use the HAND
            # body's Jacobian evaluated at the object's centre (same rigid motion while the weld holds).
            mujoco.mj_jac(self.m, self.d, jacp, jacr, self.d.xpos[bid], ee_bid)
            J = np.vstack([jacp[:, da], w_rot * jacr[:, da]])
            e = np.concatenate([np.clip(pos_err, -0.01, 0.01), w_rot * np.clip(rot_err, -0.12, 0.12)])
            dq = J.T @ np.linalg.solve(J @ J.T + (0.08 ** 2) * np.eye(6), e)
            dq = np.clip(0.5 * dq, -0.03, 0.03)
            q_cur = np.array([self.d.ctrl[a] for a in info['act_ids']], dtype=float)
            q_cmd = np.clip(q_cur + dq, low, high)
            q_cmd = self._project_q_collision_free(rid, aname, q_cmd, margin_m=0.018, hand_margin_m=0.004, max_iters=6)
            for a, v in zip(info['act_ids'], q_cmd):
                self.d.ctrl[a] = float(v)
            for _ in range(8):
                self._sim_step()
            sc = _score()
            if sc < best_score:
                best_score, best_q = sc, q_cmd.copy()
            elif sc > best_score + 0.15:
                break  # diverging: fall back to the best configuration seen
        for a, v in zip(info['act_ids'], best_q):
            self.d.ctrl[a] = float(v)
        for _ in range(40):
            self._sim_step()
        return _tilt()

    def detach_object(
        self,
        object_id: str,
        place_xyz: tuple[float, float, float],
        *,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        """Physically lower held specimen to 6 mm above target, open jaws, let REAL GRAVITY drop & settle (ZERO teleport!)."""
        import mujoco

        rid = self._resolve_rid(robot_id)
        aname = self._arm_holding(rid, object_id)
        if aname is None and robot_id is None:
            for cand_rid in self._robots:
                cand_arm = self._arm_holding(cand_rid, object_id)
                if cand_arm is not None:
                    rid = cand_rid
                    aname = cand_arm
                    break
        if aname is None:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held by {rid!r}'}
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        info = r['arms'][aname]

        # 1. Step mobile base right in front of target placement spot
        self._approach_base_for_target(rid, place_xyz, aname)
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok_r, msg_r = emb.can_reach(base_xy, place_xyz)
        if not ok_r:
            return {'ok': False, 'error': msg_r}

        # 2. Compute live offset from held object center to ee_site so object itself descends to exact place_xyz!
        ee_cur = self.d.site_xpos[info['site_id']].copy()
        obj_cur = self.d.xpos[self._obj_body_map[object_id]].copy()
        ee_minus_obj = ee_cur - obj_cur
        z_max = emb.spec.work_height_max_m - 0.02
        px, py, pz = float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2])
        fe_y = self._front_entry_y_for_point((px, py, pz))
        obj_spec_p = self.scene_ir.object_map()[object_id] if self.scene_ir is not None else None
        if fe_y is not None:
            # Enter front-loading cabinet cleanly: 1) safe transit to aisle front, 2) lower in aisle, 3) slide straight in ABOVE floating shelf!
            fe_drop = 0.032 if (obj_spec_p is not None and obj_spec_p.size_m[2] < 0.025) else 0.018
            ee_entry_z = min(z_max, pz + float(ee_minus_obj[2]) + max(0.022, fe_drop))
            aisle_y = fe_y + float(ee_minus_obj[1]) - 0.04
            self._drive_arm_to_xyz(aname, (px + float(ee_minus_obj[0]), aisle_y, min(z_max, ee_entry_z + 0.05)), 0.22, robot_id=rid, collision_free=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, (px + float(ee_minus_obj[0]), aisle_y, ee_entry_z), 0.16, tight_hand_margin=True, orient_mode='position')
            ee_cur2 = self.d.site_xpos[info['site_id']].copy()
            obj_cur2 = self.d.xpos[self._obj_body_map[object_id]].copy()
            ee_minus_obj2 = ee_cur2 - obj_cur2
            ee_lo = (px + float(ee_minus_obj2[0]), py + float(ee_minus_obj2[1]), min(z_max, pz + float(ee_minus_obj2[2]) + fe_drop))
            self._drive_arm_segment(rid, aname, ee_lo, 0.28, tight_hand_margin=True, orient_mode='position', cartesian_trim=True)
        else:
            dev_dst = self._device_at_point((px, py, pz))
            dst_narrow_top_chamber = (dev_dst is not None and dev_dst.device_type == 'analytical_balance')
            is_slender_tall_g1 = (
                'g1' in r.get('cad_model', '')
                and obj_spec_p is not None
                and obj_spec_p.size_m[2] >= 0.12
            )
            is_wide_tall_g1 = (
                'g1' in r.get('cad_model', '')
                and not dst_narrow_top_chamber
                and obj_spec_p is not None
                and obj_spec_p.size_m[0] >= 0.050
                and obj_spec_p.size_m[2] >= 0.068
            )
            if is_slender_tall_g1 or is_wide_tall_g1:
                p_orient = 'level_flat'
            elif dev_dst is not None and dev_dst.device_type in {'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system'} and r['mount_mode'] != 'rear_pedestal':
                p_orient = 'position'
            elif 'g1' in r.get('cad_model', '') and not dst_narrow_top_chamber and obj_spec_p is not None and obj_spec_p.size_m[2] >= 0.075:
                p_orient = 'level'
            else:
                p_orient = 'top_down'
            is_thin_g1 = ('g1' in r.get('cad_model', '') and obj_spec_p is not None and obj_spec_p.size_m[2] < 0.030)
            hi_dz = 0.075 if is_thin_g1 else 0.14
            # Clear recessed top-loading chamber walls (e.g. XPR205 glass draft shield, Cary 5000 front bezel lip)
            # vertically BEFORE moving horizontally over the sample port!
            chamber_clear_z = pz + float(ee_minus_obj[2]) + hi_dz
            if dev_dst is not None and dev_dst.device_type in {'analytical_balance', 'uv_vis_spectrometer', 'ipce_eqe_system', 'pl_fluorometer', 'spin_coater', 'centrifuge'}:
                obj_h_half = float(obj_spec_p.size_m[2] * 0.5) if obj_spec_p is not None else 0.03
                rim_off = {'uv_vis_spectrometer': 0.142, 'pl_fluorometer': 0.118, 'ipce_eqe_system': 0.065}.get(dev_dst.device_type, dev_dst.size_m[2] * 0.5)
                wall_top_z = dev_dst.position_m[2] + rim_off
                extra_clear = 0.025 if dev_dst.device_type in {'uv_vis_spectrometer', 'pl_fluorometer', 'ipce_eqe_system'} else 0.045
                chamber_clear_z = max(chamber_clear_z, wall_top_z + obj_h_half + float(ee_minus_obj[2]) + extra_clear)
            ee_hi = (px + float(ee_minus_obj[0]), py + float(ee_minus_obj[1]), min(z_max, chamber_clear_z))
            self._drive_arm_to_xyz(aname, ee_hi, 0.26, robot_id=rid, collision_free=True, tight_hand_margin=is_thin_g1, orient_mode=p_orient)
            ee_cur2 = self.d.site_xpos[info['site_id']].copy()
            obj_cur2 = self.d.xpos[self._obj_body_map[object_id]].copy()
            ee_minus_obj2 = ee_cur2 - obj_cur2
            ee_mid = (px + float(ee_minus_obj2[0]), py + float(ee_minus_obj2[1]), min(z_max, pz + float(ee_minus_obj2[2]) + 0.045))
            self._drive_arm_segment(rid, aname, ee_mid, 0.16, tight_hand_margin=True, orient_mode=p_orient)
            ee_cur3 = self.d.site_xpos[info['site_id']].copy()
            obj_cur3 = self.d.xpos[self._obj_body_map[object_id]].copy()
            ee_minus_obj3 = ee_cur3 - obj_cur3
            if obj_spec_p is not None and obj_spec_p.size_m[2] < 0.012:
                drop_off = 0.018
            elif is_wide_tall_g1 or is_slender_tall_g1:
                drop_off = 0.008
            else:
                drop_off = 0.006
            ee_lo = (px + float(ee_minus_obj3[0]), py + float(ee_minus_obj3[1]), min(z_max, pz + float(ee_minus_obj3[2]) + drop_off))
            self._drive_arm_segment(rid, aname, ee_lo, 0.22, tight_hand_margin=True, orient_mode=p_orient)
            is_upright_critical = (
                'g1' in r.get('cad_model', '')
                and obj_spec_p is not None
                and obj_spec_p.size_m[2] >= 1.8 * max(obj_spec_p.size_m[0], obj_spec_p.size_m[1])
            )
            if is_upright_critical:
                # Tall vessels (178 mm NMR tubes, 45 mm cuvettes, vials) must be released UPRIGHT. Their pose relative
                # to the hand is fixed at grasp time, so leveling the HAND is not enough. Only when the vessel is
                # clearly tilted (> 17 deg), lift it a few cm, servo the VESSEL's own axis to vertical, then lower it
                # upright before letting go.
                bid_t = self._obj_body_map[object_id]
                up_tilt = math.acos(max(-1.0, min(1.0, float(self.d.xmat[bid_t].reshape(3, 3)[2, 2]))))
                if up_tilt > 0.30:
                    up_tilt = self._upright_held_object(rid, aname, object_id, (px, py, pz + 0.07), iters=80)
                    for dz in (0.045, 0.025, drop_off):
                        up_tilt = self._upright_held_object(rid, aname, object_id, (px, py, pz + dz), iters=20)
                    o_xy = self.d.xpos[bid_t][:2]
                    if float(np.linalg.norm(o_xy - np.array([px, py]))) > 0.025:
                        # Upright but short of the slot (e.g. at the bench edge): trade a little tilt for position.
                        up_tilt = self._upright_held_object(
                            rid, aname, object_id, (px, py, pz + drop_off),
                            iters=45, tol_rad=0.20, w_rot=0.25, pos_w=12.0,
                        )
                self._last_release_tilt_rad = float(up_tilt)
            if is_wide_tall_g1 or is_slender_tall_g1:
                for _ in range(8):
                    self._sim_step()

        # 3. Release grasp weld + open fingers + restore rigid-body physics -> REAL GRAVITY DROP (ZERO qpos teleport!)
        eq_id = r['grasp_eq_map'][(aname, object_id)]
        release_z = float(self.d.xpos[self._obj_body_map[object_id]][2])
        self.d.eq_active[eq_id] = 0
        r['held_by_arm'][aname] = None
        self._set_gripper(rid, aname, closed=False)
        self._set_object_collision_mode(object_id, held=False)
        mujoco.mj_forward(self.m, self.d)
        for _ in range(30):
            self._sim_step()
        # Wait until the specimen has genuinely come to rest (a drop from a few cm is still in flight after 30 steps;
        # judging placement mid-air would be measuring the fall, not the final seating).
        obj_bid = self._obj_body_map[object_id]
        calm = 0
        for _ in range(420):
            if float(np.linalg.norm(self.d.cvel[obj_bid][3:6])) < 0.01:
                calm += 1
                if calm >= 8:
                    break
            else:
                calm = 0
            self._sim_step()
        release_drop_m = release_z - float(self.d.xpos[obj_bid][2])

        # 4. Measure real physically settled placement accuracy!
        settled = self.d.xpos[self._obj_body_map[object_id]].copy()
        xy_err = float(np.linalg.norm(settled[:2] - np.array([px, py], dtype=float)))
        self._max_place_error_m = max(self._max_place_error_m, xy_err)

        # 5. Smoothly retract empty gripper (horizontally out of front-loading chamber, or straight up & clear of tall flasks!)
        if fe_y is not None:
            cur_z = float(self.d.site_xpos[info['site_id']][2])
            self._drive_arm_segment(rid, aname, (px, fe_y, cur_z), 0.18, tight_hand_margin=True, orient_mode='position')
        else:
            obj_spec_r = self.scene_ir.object_map()[object_id] if self.scene_ir is not None else None
            obj_half_h = float(obj_spec_r.size_m[2] * 0.5) if obj_spec_r is not None else 0.04
            r_orient = 'level' if ('g1' in r.get('cad_model', '') and obj_spec_r is not None and obj_spec_r.size_m[2] >= 0.068) else 'top_down'
            retract_z = min(z_max, max(float(self.d.site_xpos[info['site_id']][2]) + (0.22 if obj_half_h >= 0.035 else 0.16), pz + obj_half_h + (0.18 if obj_half_h >= 0.035 else 0.13)))
            self._drive_arm_segment(rid, aname, (px, py, retract_z), 0.18, tight_hand_margin=True, orient_mode=r_orient)
            if r['mount_mode'] != 'rear_pedestal' and obj_half_h >= 0.035:
                # Pull empty hand back toward aisle above tall flasks/beakers & draft shields so subsequent neutral retract never bats them!
                self._drive_arm_segment(rid, aname, (px, py - 0.12, retract_z), 0.14, tight_hand_margin=False, orient_mode=r_orient)
        if len(self._robots) > 1:
            self._retract_arms_for_transit(rid)

        if xy_err > 0.065 or float(settled[2]) < pz - 0.055:
            return {
                'ok': False,
                'error': f'gravity_place_missed: {rid}/{aname} xy_err={xy_err:.3f}m settled_z={settled[2]:.3f}m (target_z={pz:.3f}m)',
            }
        return {
            'ok': True,
            'placed_xyz': [float(settled[0]), float(settled[1]), float(settled[2])],
            'place_error_m': round(xy_err, 4),
            'release_drop_m': round(release_drop_m, 4),
            'arm': aname,
            'robot_id': rid,
        }

    def set_device_lid(
        self,
        device_id: str,
        open_fraction: float,
        *,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        """Physically grip the instrument lid handle and sweep hand along the exact circular hinge arc to open/close."""
        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        dev = self.scene_ir.device_map()[device_id]
        if dev.device_type == 'spin_coater' and 'right' in r['held_by_arm'] and r['held_by_arm']['right'] is None:
            aname = 'right'
        else:
            aname = self._choose_arm_for_attach(rid, target_x=dev.position_m[0]) or 'right'

        if device_id in self._robot_meta['operation_models']:
            return {'ok': False, 'error': 'passive_joint_requires_contact', 'robot_id': rid,
                    'device_id': device_id, 'lid_angle_rad': self.get_device_lid_angle(device_id)}
        if device_id not in self._lid_act_map or device_id not in self._lid_meta:
            return {'ok': True, 'lid_angle_rad': 0.0, 'robot_id': rid}

        lmeta = self._lid_meta[device_id]
        if lmeta.get('kind') in ('slide', 'hinge') and lmeta.get('handle_closed_world') is None:
            return {'ok': False, 'error': 'no_manual_lid_handle', 'robot_id': rid,
                    'device_id': device_id}
        dkind = lmeta.get('kind', 'legacy_hinge')
        z_max = emb.spec.work_height_max_m - 0.02

        if dkind == 'slide':
            h0 = np.asarray(lmeta['handle_closed_world'], dtype=float)
            ax = np.asarray(lmeta['axis'], dtype=float)
            ax = ax / max(1e-9, float(np.linalg.norm(ax)))
            jr = lmeta['joint_range']
            # For deep +Y sliding draft shields on analytical balances, keep open stroke within front-aisle reach;
            # for 1:1 FTIR sliding optical bay covers (17.9 cm travel), slide open 11.5 cm (fully clears 45 mm optical
            # port while keeping open handle within standing G1 <= 45 mm contact gap!)
            if ax[1] > 0.5 and r['mount_mode'] != 'rear_pedestal':
                slide_cap = 0.105 if dev.device_type == 'analytical_balance' else 0.115
                eff_max = min(float(jr[1]), slide_cap)
            else:
                eff_max = float(jr[1])
            theta_1 = float(jr[0]) + max(0.0, min(1.0, float(open_fraction))) * (eff_max - float(jr[0]))

            def _handle_xyz(q_val: float) -> tuple[float, float, float]:
                p = h0 + ax * float(q_val)
                return (float(p[0]), float(p[1]), min(z_max, float(p[2])))
        elif dkind == 'hinge':
            orig = np.asarray(lmeta['origin_world'], dtype=float)
            h0 = np.asarray(lmeta['handle_closed_world'], dtype=float)
            ax = np.asarray(lmeta['axis'], dtype=float)
            ax = ax / max(1e-9, float(np.linalg.norm(ax)))
            jr = lmeta['joint_range']
            raw_r = h0 - orig
            is_top_hood = (abs(ax[0]) > 0.5) and (lmeta.get('front_entry_y') is None)
            # For top-hinged hoods opened from the front aisle: ALWAYS grab the real front handle (`r_vec = raw_r`,
            # NEVER shorten toward the rear hinge which pulls the grasp target behind the instrument!), and cap the
            # open angle smoothly so long 1:1 lids (e.g. 55 cm Cary 5000 UV-Vis) lift >= 38 cm clear within arm reach!
            r_len = float(np.linalg.norm(raw_r))
            if r_len > 0.35:
                avail_dz = max(0.20, (z_max - 0.01) - float(orig[2]))
                sin_lim = max(0.0, min(0.80, avail_dz / max(1e-6, r_len)))
                hood_cap = max(0.78, min(0.90, math.asin(sin_lim)))
            elif float(orig[2]) <= 1.08:
                hood_cap = 1.38
            else:
                hood_cap = 0.92
            eff_max = min(float(jr[1]), hood_cap) if (is_top_hood and r['mount_mode'] != 'rear_pedestal') else float(jr[1])
            theta_1 = float(jr[0]) + max(0.0, min(1.0, float(open_fraction))) * (eff_max - float(jr[0]))
            if r['mount_mode'] == 'rear_pedestal':
                r_vec = raw_r * 0.68
            else:
                r_vec = raw_r

            def _handle_xyz(q_val: float) -> tuple[float, float, float]:
                # Exact 3D Rodrigues rotation of handle point around hinge origin & axis!
                c, s = math.cos(float(q_val)), math.sin(float(q_val))
                v_rot = r_vec * c + np.cross(ax, r_vec) * s + ax * (float(np.dot(ax, r_vec)) * (1.0 - c))
                p = orig + v_rot
                if abs(float(ax[2])) > 0.5 and lmeta.get('front_entry_y') is not None:
                    # Vertical-axis front doors: pinch the handle's outer (aisle-facing) surface instead of its
                    # centreline, so the fingers do not sink >15 mm into the door's solid collision envelope.
                    n0 = np.array([0.0, -0.011, 0.0], dtype=float)
                    n_rot = n0 * c + np.cross(ax, n0) * s + ax * (float(np.dot(ax, n0)) * (1.0 - c))
                    p = p + n_rot
                return (float(p[0]), float(p[1]), min(z_max, float(p[2])))
        else:
            hx, hy, hz = lmeta['hinge_xyz']
            lid_hy = float(lmeta['lid_hy'])
            lever_r = min(0.085, lid_hy * 1.20) if r['mount_mode'] != 'rear_pedestal' else min(0.068, lid_hy * 0.85)
            max_safe_ang = min(0.72, float(lmeta['open_angle_rad']))
            theta_1 = max(0.0, min(1.0, float(open_fraction))) * max_safe_ang

            def _handle_xyz(theta: float) -> tuple[float, float, float]:
                return (
                    float(hx),
                    float(hy - lever_r * math.cos(theta)),
                    min(z_max - 0.02, float(hz + lever_r * math.sin(theta) + 0.026)),
                )

        if lmeta.get('legacy_tall_front'):
            j_open = max(1e-6, float(dev.lid_open_angle_rad))
            cur_frac = max(0.0, min(1.0, self.get_device_lid_angle(device_id) / j_open))
            theta_0 = float(lmeta['joint_range'][0]) + cur_frac * (float(lmeta['joint_range'][1]) - float(lmeta['joint_range'][0]))
        else:
            theta_0 = self.get_device_lid_angle(device_id)
        p0 = _handle_xyz(theta_0)

        # 1. Step mobile base cleanly in front of door/lid handle
        self._approach_base_for_target(rid, p0, aname)
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok_r, msg_r = emb.can_reach(base_xy, p0)
        if not ok_r:
            return {'ok': False, 'error': msg_r}

        # 2. Approach and pinch the real handle (front-approach for front doors & already-open top hoods, overhead for closed top lids!)
        self._set_gripper(rid, aname, closed=False)
        lid_col_gid = self._lid_col_gid_map.get(device_id, -1) if hasattr(self, '_lid_col_gid_map') else -1
        is_closing_top_hood = (
            dkind in ('hinge', 'legacy_hinge')
            and lmeta.get('front_entry_y') is None
            and theta_0 > 0.25
            and r['mount_mode'] != 'rear_pedestal'
        )
        if lmeta.get('front_entry_y') is not None:
            p0_pre = (p0[0], min(p0[1] - 0.08, float(lmeta['front_entry_y'])), p0[2])
            self._drive_arm_to_xyz(aname, p0_pre, 0.22, robot_id=rid, collision_free=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, p0, 0.18, tight_hand_margin=True, orient_mode='position', ignore_hand_obs_gid=lid_col_gid)
        elif is_closing_top_hood or (dkind == 'legacy_hinge' and r['mount_mode'] != 'rear_pedestal'):
            # Reach forward & slightly above from the front aisle to open/close top hoods & legacy lids cleanly!
            p0_pre = (p0[0], p0[1] - 0.12, min(z_max, p0[2] + 0.04))
            om_lid = 'top_down' if (dkind == 'legacy_hinge' and theta_0 <= 0.15) else 'position'
            self._drive_arm_to_xyz(aname, p0_pre, 0.22, robot_id=rid, collision_free=True, tight_hand_margin=True, orient_mode=om_lid)
            self._drive_arm_segment(rid, aname, p0, 0.18, tight_hand_margin=True, orient_mode=om_lid, ignore_hand_obs_gid=lid_col_gid)
        elif dkind == 'slide' and r['mount_mode'] != 'rear_pedestal':
            p0_pre = (p0[0], p0[1] - 0.06, min(z_max, p0[2] + 0.06))
            self._drive_arm_to_xyz(aname, p0_pre, 0.22, robot_id=rid, collision_free=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, p0, 0.18, tight_hand_margin=True, orient_mode='position', ignore_hand_obs_gid=lid_col_gid)
        elif r['mount_mode'] == 'rear_pedestal' and dkind == 'hinge' and theta_0 > 0.25:
            # Rear-pedestal fixed arm closing an already-open rear-hinged hood: approach from rear-top (+Y) cleanly!
            p0_pre = (p0[0], p0[1] + 0.08, min(z_max, p0[2] + 0.05))
            self._drive_arm_to_xyz(aname, p0_pre, 0.22, robot_id=rid, collision_free=True, tight_hand_margin=True, orient_mode='position')
            self._drive_arm_segment(rid, aname, p0, 0.18, tight_hand_margin=True, orient_mode='position', ignore_hand_obs_gid=lid_col_gid)
        else:
            p0_pre = (p0[0], p0[1], min(z_max, p0[2] + 0.11))
            self._drive_arm_to_xyz(aname, p0_pre, 0.22, robot_id=rid, collision_free=True)
            self._drive_arm_segment(rid, aname, p0, 0.16, tight_hand_margin=True, ignore_hand_obs_gid=lid_col_gid)

        info = r['arms'][aname]
        lid_gap = float(np.linalg.norm(self.d.site_xpos[info['site_id']] - np.asarray(p0, dtype=float)))
        self._max_lid_contact_gap_m = max(self._max_lid_contact_gap_m, lid_gap)
        self._set_gripper(rid, aname, closed=True)
        for _ in range(10):
            self._sim_step()

        # 3. Coupled synchronized sweep: hand holds lid handle while pulling/closing along hinge arc!
        aid = self._lid_act_map[device_id]
        qa = info['qpos_adrs']
        n_arc = 22
        if lmeta.get('legacy_tall_front'):
            # Legacy tall cabinet lid joint is a hinge actuator on [0, open_angle_rad]; drive actuator proportionally
            j_open = float(dev.lid_open_angle_rad)
            theta_act_0 = self.get_device_lid_angle(device_id)
            theta_act_1 = max(0.0, min(1.0, float(open_fraction))) * j_open
            for k in range(1, n_arc + 1):
                u = k / n_arc
                th = theta_0 + u * (theta_1 - theta_0)
                self.d.ctrl[aid] = theta_act_0 + u * (theta_act_1 - theta_act_0)
                pk = _handle_xyz(th)
                q_des = self._solve_arm_ik(aname, np.asarray(pk, dtype=float), robot_id=rid, max_iter=24)
                q_cmd = self._project_q_collision_free(rid, aname, q_des, margin_m=0.022, hand_margin_m=0.004, max_iters=6)
                for j_aid, val in zip(info['act_ids'], q_cmd):
                    self.d.ctrl[j_aid] = float(val)
                for _ in range(3):
                    self._sim_step()
        else:
            # The hand TRACKS the door's actual angle (small lead only) instead of racing ahead of a slow
            # position-servoed door, so it never drives its fingers into the door's solid collision envelope.
            direction = 1.0 if theta_1 >= theta_0 else -1.0
            lead = 0.05 * max(1.0, abs(theta_1 - theta_0) / 1.2) if dkind != 'slide' else 0.012
            th_total = abs(theta_1 - theta_0)
            n_total = n_arc + 40
            for k in range(1, n_total + 1):
                u = min(1.0, k / n_arc)
                th_cmd = theta_0 + u * (theta_1 - theta_0)
                self.d.ctrl[aid] = th_cmd
                th_act = self.get_device_lid_angle(device_id)
                th_hand = th_act + direction * lead
                if direction > 0:
                    th_hand = min(th_cmd, max(theta_0, th_hand))
                else:
                    th_hand = max(th_cmd, min(theta_0, th_hand))
                pk = _handle_xyz(th_hand)
                q_des = self._solve_arm_ik(aname, np.asarray(pk, dtype=float), robot_id=rid, max_iter=24)
                q_cmd = self._project_q_collision_free(rid, aname, q_des, margin_m=0.022, hand_margin_m=0.004, max_iters=6)
                for j_aid, val in zip(info['act_ids'], q_cmd):
                    self.d.ctrl[j_aid] = float(val)
                for _ in range(3):
                    self._sim_step()
                if k >= n_arc and abs(self.get_device_lid_angle(device_id) - theta_1) <= max(0.02, 0.03 * th_total):
                    break

        # 4. Release lid handle, pull clear of door rail, and retract the door-opening arm cleanly!
        self._set_gripper(rid, aname, closed=False)
        for _ in range(8):
            self._sim_step()
        p1 = _handle_xyz(theta_1)
        if lmeta.get('front_entry_y') is not None:
            self._drive_arm_segment(
                rid, aname,
                (p1[0], min(p1[1] - 0.08, float(lmeta['front_entry_y'])), p1[2]),
                0.14, tight_hand_margin=True,
            )
            self._retract_arms_for_transit(rid, only_free=True, only_arms=[aname])
        else:
            self._drive_arm_segment(rid, aname, (p1[0], p1[1], min(z_max, p1[2] + 0.10)), 0.14, tight_hand_margin=True)
            if dkind == 'slide' and r['mount_mode'] != 'rear_pedestal':
                self._retract_arms_for_transit(rid, only_free=True, only_arms=[aname])
        return {
            'ok': True,
            'lid_angle_rad': self.get_device_lid_angle(device_id),
            'lid_contact_gap_m': round(lid_gap, 4),
            'robot_id': rid,
        }

    def step_physics(self, duration_s: float) -> None:
        n_steps = max(1, min(100, int(round(duration_s / self.m.opt.timestep))))
        for _ in range(n_steps):
            self._sim_step()

    def get_sim_time_s(self) -> float:
        return float(self.d.time)

    def get_robot_state(self, *, robot_id: str | None = None) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        primary_arm = 'right' if 'right' in r['arms'] else next(iter(r['arms']))
        ee_pos = self.d.site_xpos[r['arms'][primary_arm]['site_id']].tolist()
        arm_qpos = {
            aname: [float(self.d.qpos[qa]) for qa in info['qpos_adrs']]
            for aname, info in r['arms'].items()
        }
        all_robots_summary = {
            k: {
                'embodiment_id': rv['embodiment'].spec.embodiment_id,
                'role': rv['role'],
                'mount_mode': rv['mount_mode'],
                'base_xy': self.d.mocap_pos[rv['mocap_id']][:2].tolist(),
                'held_object_ids': [o for o in rv['held_by_arm'].values() if o is not None],
                'nav_distance_m': round(float(rv['nav_distance_m']), 3),
            }
            for k, rv in self._robots.items()
        }
        return {
            'robot_id': rid,
            'base_xy': self.d.mocap_pos[r['mocap_id']][:2].tolist(),
            'base_yaw_rad': float(r['spawn_yaw_rad']),
            'ee_xyz': ee_pos,
            'arm_joint_positions': arm_qpos,
            'held_object_ids': self.held_object_ids,
            'held_by_arm': dict(r['held_by_arm']),
            'embodiment_id': r['embodiment'].spec.embodiment_id,
            'robots': all_robots_summary,
            'robot_env_collision_count': len(self._collision_events),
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
        n_col = len(self._collision_events)
        passed = (
            len(mismatches) == 0
            and abs(float(self.m.opt.timestep) - self.scene_ir.physics_timestep_s) < 1e-9
            and n_col == 0
            and self._max_grasp_contact_gap_m <= 0.035
            and self._max_place_error_m <= 0.065
            and self._max_lid_contact_gap_m <= 0.045
            and self._object_teleport_count == 0
        )
        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version=f'mujoco-{mujoco.__version__}',
            timestep_s=float(self.m.opt.timestep),
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            verification_tier='dynamics',
            dynamic_contact_verified=passed,
            friction_mismatches=mismatches,
            collision_threshold_m=float(self._collision_threshold_m),
            robot_env_collision_count=n_col,
            max_robot_penetration_m=round(float(self._max_penetration_m), 4),
            raw_max_robot_penetration_m=round(float(self._raw_max_penetration_m), 4),
            collision_events=list(self._collision_events),
            max_grasp_contact_gap_m=round(float(self._max_grasp_contact_gap_m), 4),
            max_place_error_m=round(float(self._max_place_error_m), 4),
            max_lid_contact_gap_m=round(float(self._max_lid_contact_gap_m), 4),
            object_teleport_count=int(self._object_teleport_count),
            teleport_events=list(self._teleport_events),
            passed=passed,
            notes=(
                f'Hard physical fidelity gate (col_thr={self._collision_threshold_m:.3f}m, '
                f'raw_max_pen={self._raw_max_penetration_m:.4f}m): cols={n_col}, '
                f'max_grasp_gap={self._max_grasp_contact_gap_m:.4f}m, '
                f'max_place_err={self._max_place_error_m:.4f}m, max_lid_gap={self._max_lid_contact_gap_m:.4f}m, '
                f'teleports={self._object_teleport_count}'
            ),
        )

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
