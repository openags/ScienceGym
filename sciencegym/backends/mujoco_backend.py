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
from sciencegym.assets.labware_catalog import classify_labware_shape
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


def _object_visual_parts_xml(obj: DynamicObjectIR) -> list[str]:
    """Generate recognizable 3D labware / specimen / tool visual parts around collision proxy."""
    shape = classify_labware_shape(obj.object_id, obj.name, obj.kind)
    hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
    lines: list[str] = []
    if shape == 'microplate_96':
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
    elif dt in {'pcr_thermocycler', 'centrifuge', 'spin_coater'}:
        lines.extend([
            f'      <geom name="{dev.device_id}_lcd" type="box" pos="0 {-hy - 0.008:.4f} {-hz * 0.08:.4f}" '
            f'size="{hx * 0.62:.4f} 0.008 {hz * 0.38:.4f}" rgba="0.12 0.30 0.48 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{dev.device_id}_btn" type="box" pos="{hx * 0.42:.4f} {-hy - 0.013:.4f} {-hz * 0.10:.4f}" '
            f'size="0.018 0.005 0.014" rgba="0.22 0.78 0.42 1" contype="0" conaffinity="0"/>',
        ])
    else:
        lines.append(
            f'      <geom name="{dev.device_id}_bezel" type="box" pos="0 {-hy - 0.007:.4f} 0" '
            f'size="{hx * 0.76:.4f} 0.007 {hz * 0.50:.4f}" rgba="0.18 0.22 0.27 1" contype="0" conaffinity="0"/>'
        )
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


def compile_scene_to_mjcf(scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> tuple[str, dict[str, Any]]:
    """Compile LabSceneIR + single or multi-robot deployment into MuJoCo MJCF with collision bitmasks."""
    dt = scene_ir.physics_timestep_s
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
    lines.extend(_dedupe_asset_lines(all_asset_lines))

    # Register real extracted Blender CAD meshes & PBR materials for devices present in scene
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

    # Devices + CAD meshes + articulated hinge lids (contype=4, conaffinity=3)
    actuators: list[str] = list(all_act_lines)
    for dev in scene_ir.devices:
        dx, dy, dz = dev.position_m
        hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in dev.color_rgba)
        obstacle_geoms.append(dev.device_id)
        lines.append(f'    <body name="dev_{dev.device_id}" pos="{dx:.4f} {dy:.4f} {dz:.4f}">')
        if dev.device_id in cad_device_entries:
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="0 0 0 0" friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
            )
            for mname, matname in cad_device_entries[dev.device_id]:
                lines.append(
                    f'      <geom type="mesh" mesh="{mname}" material="{matname}" contype="0" conaffinity="0"/>'
                )
        else:
            lines.append(
                f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
                f'rgba="{rgba}" friction="{dev.friction:.4f} 0.005 0.0001" contype="4" conaffinity="3"/>'
            )
            lines.extend(_device_visual_parts_xml(dev))
        if dev.has_lid:
            jname = f'lid_{dev.device_id}'
            is_open_cad_lid = (
                dev.device_id in cad_device_entries
                and dev.device_type in {
                    'fume_hood_reactor', 'plate_reader', 'analytical_balance',
                    'sputter_evaporator', 'vacuum_oven', 'cryostat_stage',
                    'raman_spectrometer', 'afm_microscope', 'electron_microscope',
                }
            )
            lid_z = hz + 0.008 if dev.device_id not in cad_device_entries else (hz * 0.45)
            lid_hx = hx * 0.96 if dev.device_id not in cad_device_entries else (hx * 0.44)
            lid_hy = hy * 0.96 if dev.device_id not in cad_device_entries else (hy * 0.42)
            lid_rgba = '0 0 0 0' if is_open_cad_lid else '0.18 0.28 0.36 0.65'
            lines.append(f'      <body name="lid_body_{dev.device_id}" pos="0 {lid_hy:.4f} {lid_z:.4f}">')
            lines.append(
                f'        <joint name="{jname}" type="hinge" axis="-1 0 0" range="0 {dev.lid_open_angle_rad:.3f}" damping="1.5" armature="0.08"/>'
            )
            lines.append(
                f'        <geom name="lid_geom_{dev.device_id}" type="box" pos="0 {-lid_hy:.4f} 0.006" '
                f'size="{lid_hx:.4f} {lid_hy:.4f} 0.006" rgba="{lid_rgba}" mass="0.12" contype="0" conaffinity="0"/>'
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
        rgba = ' '.join(f'{c:.3f}' for c in obj.color_rgba)
        lines.append(f'    <body name="obj_{obj.object_id}" pos="{ox:.4f} {oy:.4f} {oz:.4f}">')
        lines.append(f'      <freejoint name="fj_{obj.object_id}"/>')
        lines.append(
            f'      <geom name="{obj.object_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
            f'mass="{obj.mass_kg:.4f}" rgba="{rgba}" friction="{obj.friction:.4f} 0.005 0.0001" contype="1" conaffinity="5"/>'
        )
        lines.extend(_object_visual_parts_xml(obj))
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
        self._collision_threshold_m: float = 0.015  # flag genuine >1.5 cm solid clipping, ignore benign surface graze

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
            for gname in rmeta.get('col_geoms', []):
                gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, gname)
                if gid >= 0:
                    r_col_ids.add(int(gid))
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
                'grasp_eq_map': grasp_eq,
                'nav_distance_m': 0.0,
                'col_geom_ids': r_col_ids,
            }

        self._lid_act_map = {}
        self._lid_jnt_map = {}
        for dev in scene_ir.devices:
            if dev.has_lid:
                self._lid_act_map[dev.device_id] = int(self.m.actuator(f'act_lid_{dev.device_id}').id)
                self._lid_jnt_map[dev.device_id] = int(self.m.joint(f'lid_{dev.device_id}').id)

        self._obj_body_map = {o.object_id: int(self.m.body(f'obj_{o.object_id}').id) for o in scene_ir.objects}

        self._robot_col_geom_ids = set()
        self._obstacle_geom_ids = set()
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
                self._geom_names_by_id[int(gid)] = gname

        self.reset()

    def _sim_step(self, *, check_collisions: bool = True) -> None:
        import mujoco

        mujoco.mj_step(self.m, self.d)
        if not check_collisions or not self._robot_col_geom_ids:
            return
        for idx in range(int(self.d.ncon)):
            c = self.d.contact[idx]
            g1, g2 = int(c.geom1), int(c.geom2)
            pen = -float(c.dist)
            if pen <= self._collision_threshold_m:
                continue
            hit = (
                (g1 in self._robot_col_geom_ids and g2 in self._obstacle_geom_ids)
                or (g2 in self._robot_col_geom_ids and g1 in self._obstacle_geom_ids)
            )
            if hit:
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
        margin_m: float = 0.026,
        max_iters: int = 8,
    ) -> np.ndarray:
        """C1-smooth signed-distance CBF joint filter via MuJoCo geom_margin (zero step discontinuity)."""
        import mujoco

        r = self._robots[rid]
        r_cols = r.get('col_geom_ids') or self._robot_col_geom_ids
        if not r_cols or not self._obstacle_geom_ids:
            return q_cmd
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
            self.m.geom_margin[gid] = margin_m
        try:
            for _ in range(max_iters):
                self._d_ik.qpos[qa] = q
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                mujoco.mj_collision(self.m, self._d_ik)
                dq = np.zeros(len(da), dtype=float)
                worst_v = 0.0
                for i in range(int(self._d_ik.ncon)):
                    con = self._d_ik.contact[i]
                    violation = margin_m - float(con.dist)
                    if violation <= 0.001:
                        continue
                    g1, g2 = int(con.geom1), int(con.geom2)
                    if g1 in r_cols and g2 in self._obstacle_geom_ids:
                        rg = g1
                        n_out = -np.asarray(con.frame[:3], dtype=float)
                    elif g2 in r_cols and g1 in self._obstacle_geom_ids:
                        rg = g2
                        n_out = np.asarray(con.frame[:3], dtype=float)
                    else:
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
                q = np.clip(q + np.clip(dq, -0.22, 0.22), low, high)
        finally:
            for gid in r_cols:
                self.m.geom_margin[gid] = 0.0
        return q

    def _ik_path_max_violation(self, rid: str, qa: list[int], q_start: np.ndarray, q_goal: np.ndarray, margin_m: float = 0.022) -> float:
        """Check worst signed-distance margin violation along q_start -> q_goal on _d_ik."""
        import mujoco

        r_cols = self._robots[rid].get('col_geom_ids') or self._robot_col_geom_ids
        if not r_cols or not self._obstacle_geom_ids:
            return 0.0
        self._d_ik.qpos[:] = self.d.qpos
        self._d_ik.mocap_pos[:] = self.d.mocap_pos
        self._d_ik.mocap_quat[:] = self.d.mocap_quat
        worst = 0.0
        for gid in r_cols:
            self.m.geom_margin[gid] = margin_m
        try:
            for u in (0.05, 0.15, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95, 1.0):
                self._d_ik.qpos[qa] = q_start + u * (q_goal - q_start)
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                mujoco.mj_collision(self.m, self._d_ik)
                for i in range(int(self._d_ik.ncon)):
                    con = self._d_ik.contact[i]
                    v = margin_m - float(con.dist)
                    if v <= worst:
                        continue
                    g1, g2 = int(con.geom1), int(con.geom2)
                    if (g1 in r_cols and g2 in self._obstacle_geom_ids) or (
                        g2 in r_cols and g1 in self._obstacle_geom_ids
                    ):
                        worst = v
        finally:
            for gid in r_cols:
                self.m.geom_margin[gid] = 0.0
        return worst

    def _retract_arms_for_transit(self, rid: str) -> None:
        """Smoothly tuck arm(s) to high neutral posture with C1-smooth SDF CBF projection & bounded tracking lag."""
        r = self._robots[rid]
        starts: dict[str, np.ndarray] = {}
        goals: dict[str, np.ndarray] = {}
        need_filter: dict[str, bool] = {}
        max_dq = 0.0
        for aname, info in r['arms'].items():
            starts[aname] = np.array([self.d.qpos[q] for q in info['qpos_adrs']], dtype=float)
            n_q = info['neutral_q']
            goals[aname] = np.array([float(n_q[i]) if i < len(n_q) else 0.0 for i in range(len(info['act_ids']))], dtype=float)
            max_dq = max(max_dq, float(np.max(np.abs(goals[aname] - starts[aname]))))
            need_filter[aname] = self._ik_path_max_violation(rid, info['qpos_adrs'], starts[aname], goals[aname], margin_m=0.048) > 0.002
        if all(float(np.linalg.norm(goals[a] - starts[a])) < 0.08 for a in r['arms']):
            return
        any_filt = any(need_filter.values())
        n_steps = max(24, int(math.ceil(max_dq / 0.05)))
        n_steps = min(90, n_steps)
        prev_cmds: dict[str, np.ndarray] = {a: starts[a].copy() for a in r['arms']}
        for i in range(1, n_steps + 1):
            u = i / n_steps
            for aname, info in r['arms'].items():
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
                    for a in r['arms']
                )
                if lag <= 0.10:
                    break
                self._sim_step()
        for _ in range(10):
            self._sim_step()

    def reset(self) -> None:
        import mujoco

        assert self.scene_ir is not None and self.m is not None
        mujoco.mj_resetData(self.m, self.d)
        self.d.eq_active[:] = 0
        self._collision_events = []
        self._max_penetration_m = 0.0
        for obj in self.scene_ir.objects:
            gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, obj.object_id)
            if gid >= 0:
                self.m.geom_contype[gid] = 1
                self.m.geom_conaffinity[gid] = 5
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
            self._sim_step(check_collisions=False)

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
            g1, g2 = int(con.geom1), int(con.geom2)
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
        max_iter: int = 64,
        seed_q: np.ndarray | None = None,
    ) -> np.ndarray:
        """Collision-aware damped-least-squares Jacobian IK with path-checked 7-DoF elbow-swivel search."""
        import mujoco

        rid = self._resolve_rid(robot_id)
        info = self._robots[rid]['arms'][arm_name]
        qa = info['qpos_adrs']
        da = info['dof_adrs']
        q_start = np.array([self.d.ctrl[aid] for aid in info['act_ids']], dtype=float)
        low = info['ranges'][:, 0] + 0.02
        high = info['ranges'][:, 1] - 0.02
        base_nq = np.array([float(info['neutral_q'][i]) if i < len(info['neutral_q']) else 0.0 for i in range(len(qa))], dtype=float)
        jacp = np.zeros((3, self.m.nv))
        eye3 = np.eye(3)
        eye_n = np.eye(len(qa))

        def _run_dls(start_q: np.ndarray | None, n_q: np.ndarray, null_w: float) -> tuple[np.ndarray, float]:
            self._d_ik.qpos[:] = self.d.qpos
            self._d_ik.mocap_pos[:] = self.d.mocap_pos
            self._d_ik.mocap_quat[:] = self.d.mocap_quat
            if start_q is not None:
                self._d_ik.qpos[qa] = np.clip(start_q, low, high)
            err_norm = 1.0
            for _ in range(max_iter):
                mujoco.mj_fwdPosition(self.m, self._d_ik)
                cur = self._d_ik.site_xpos[info['site_id']]
                err = target_xyz - cur
                err_norm = float(np.linalg.norm(err))
                if err_norm < 0.004:
                    break
                mujoco.mj_jacSite(self.m, self._d_ik, jacp, None, info['site_id'])
                J = jacp[:, da]
                lam = 0.045
                J_pinv = J.T @ np.linalg.solve(J @ J.T + (lam ** 2) * eye3, eye3)
                dq_task = J_pinv @ err
                q_cur = self._d_ik.qpos[qa]
                dq_null = null_w * ((eye_n - J_pinv @ J) @ (n_q - q_cur))
                dq = np.clip(dq_task + dq_null, -0.32, 0.32)
                self._d_ik.qpos[qa] = np.clip(q_cur + dq, low, high)
            return self._d_ik.qpos[qa].copy(), err_norm

        best_q, best_err = _run_dls(seed_q, base_nq, 0.08)
        if not self._robot_col_geom_ids or not self._obstacle_geom_ids or len(qa) < 6:
            return best_q
        best_pen = self._ik_path_max_penetration(qa, q_start, best_q)
        if best_pen <= 0.0125:
            return best_q

        # Path or endpoint graze > 13.5 mm detected -> search smooth 7-DoF elbow-swivel / high-elbow branches
        cand_nulls: list[np.ndarray] = []
        if len(qa) >= 7:
            for sw in (-0.45, 0.45, -0.85, 0.85, 0.0):
                nq = base_nq.copy()
                nq[1] = max(low[1], base_nq[1] - 0.35)
                nq[2] = sw
                cand_nulls.append(nq)
        else:
            nq = base_nq.copy()
            nq[1] = max(low[1], base_nq[1] - 0.35)
            cand_nulls.append(nq)

        for nq in cand_nulls:
            cq, cerr = _run_dls(q_start, nq, 0.25)
            cpen = self._ik_path_max_penetration(qa, q_start, cq)
            if cerr < max(0.025, best_err + 0.015) and cpen < best_pen - 0.002:
                best_q, best_err, best_pen = cq, cerr, cpen
                if best_pen <= 0.010:
                    return best_q
        return best_q

    def _segment_clearance_z(self, rid: str, p0: np.ndarray, p1: np.ndarray) -> float:
        """Compute safe overhead transit Z clearing all benches and devices along the XY path."""
        assert self.scene_ir is not None
        emb = self._robots[rid]['embodiment']
        z_max = emb.spec.work_height_max_m - 0.025
        # Always stay cleanly above tabletops + tall 9.5 cm flasks/vials during horizontal sweeps
        top_obs = 0.94
        x0, y0 = float(p0[0]), float(p0[1])
        x1, y1 = float(p1[0]), float(p1[1])
        seg_xmin, seg_xmax = min(x0, x1) - 0.12, max(x0, x1) + 0.12
        seg_ymin, seg_ymax = min(y0, y1) - 0.12, max(y0, y1) + 0.12
        for dev in self.scene_ir.devices:
            dx, dy, dz = dev.position_m
            hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
            if (dx + hx >= seg_xmin and dx - hx <= seg_xmax) and (dy + hy >= seg_ymin and dy - hy <= seg_ymax):
                top_obs = max(top_obs, dz + hz)
        return float(min(z_max, max(float(p0[2]), float(p1[2]), top_obs + 0.21)))

    def _drive_arm_segment(
        self,
        rid: str,
        arm_name: str,
        target_xyz: tuple[float, float, float],
        duration_s: float,
    ) -> None:
        info = self._robots[rid]['arms'][arm_name]
        qa = info['qpos_adrs']
        q_start = np.array([self.d.qpos[q] for q in qa], dtype=float)
        q_goal = self._solve_arm_ik(arm_name, np.asarray(target_xyz, dtype=float), robot_id=rid)
        need_filter = self._ik_path_max_violation(rid, qa, q_start, q_goal, margin_m=0.038) > 0.002
        if need_filter:
            q_goal = self._project_q_collision_free(rid, arm_name, q_goal, margin_m=0.044, max_iters=12)
        max_dq = float(np.max(np.abs(q_goal - q_start)))
        n_steps = min(90, max(14, int(round(duration_s / self.m.opt.timestep)), int(math.ceil(max_dq / 0.055))))
        q_prev = q_start.copy()
        for i in range(1, n_steps + 1):
            u = i / n_steps
            q_target = q_start + u * (q_goal - q_start)
            if need_filter:
                q_raw = q_prev + np.clip(q_target - q_prev, -0.06, 0.06)
                q_cmd = self._project_q_collision_free(rid, arm_name, q_raw, margin_m=0.044, max_iters=12)
            else:
                q_cmd = q_target
            q_prev = q_cmd
            for aid, val in zip(info['act_ids'], q_cmd):
                self.d.ctrl[aid] = float(val)
            self._sim_step()
            for _ in range(6):
                lag = float(np.max(np.abs(q_prev - np.array([self.d.qpos[q] for q in qa]))))
                if lag <= 0.10:
                    break
                self._sim_step()
        for _ in range(14):
            self._sim_step()

    def _drive_arm_to_xyz(
        self,
        arm_name: str,
        target_xyz: tuple[float, float, float],
        duration_s: float,
        *,
        robot_id: str | None = None,
        collision_free: bool = True,
    ) -> None:
        rid = self._resolve_rid(robot_id)
        info = self._robots[rid]['arms'][arm_name]
        cur_ee = self.d.site_xpos[info['site_id']].copy()
        dst = np.asarray(target_xyz, dtype=float)
        horiz = float(np.linalg.norm(dst[:2] - cur_ee[:2]))

        if not collision_free or horiz < 0.085:
            self._drive_arm_segment(rid, arm_name, target_xyz, duration_s)
            return

        z_safe = self._segment_clearance_z(rid, cur_ee, dst)
        waypoints: list[tuple[float, float, float]] = []
        if float(cur_ee[2]) < z_safe - 0.03:
            waypoints.append((float(cur_ee[0]), float(cur_ee[1]), z_safe))
        if horiz > 0.34:
            mx = 0.5 * (float(cur_ee[0]) + float(dst[0]))
            my = 0.5 * (float(cur_ee[1]) + float(dst[1]))
            waypoints.append((mx, my, z_safe))
        if float(dst[2]) < z_safe - 0.03:
            waypoints.append((float(dst[0]), float(dst[1]), z_safe))
        waypoints.append((float(dst[0]), float(dst[1]), float(dst[2])))

        seg_dur = max(0.08, duration_s / max(1, len(waypoints)))
        for wp in waypoints:
            self._drive_arm_segment(rid, arm_name, wp, seg_dur)

    def _choose_arm_for_attach(self, rid: str) -> str | None:
        held = self._robots[rid]['held_by_arm']
        for preferred in ('right', 'left'):
            if preferred in held and held[preferred] is None:
                return preferred
        return None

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
        cur_base = self.d.mocap_pos[r['mocap_id']].copy()
        dst_base = np.array([target_xy[0], target_xy[1], 0.0], dtype=float)
        delta = dst_base - cur_base
        dist = float(np.linalg.norm(delta[:2]))
        dur = emb.navigation_duration_s((float(cur_base[0]), float(cur_base[1])), target_xy)
        gait_ids = r['gait_act_ids']
        holding_any = any(v is not None for v in r['held_by_arm'].values())
        lateral_transit = dist > 0.22 and abs(float(delta[0])) > 0.20 and emb.spec.can_navigate
        if lateral_transit:
            if not holding_any:
                self._retract_arms_for_transit(rid)
            y_corridor = min(float(cur_base[1]), float(dst_base[1])) - 0.22
            nav_waypoints = [
                np.array([float(cur_base[0]), y_corridor, 0.0], dtype=float),
                np.array([float(dst_base[0]), y_corridor, 0.0], dtype=float),
                dst_base,
            ]
        else:
            if dist > 0.08:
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
                self._retract_arms_for_transit(rid)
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
    ) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        base_xy = (float(self.d.mocap_pos[r['mocap_id']][0]), float(self.d.mocap_pos[r['mocap_id']][1]))
        ok, msg = emb.can_reach(base_xy, target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        aname = arm_name or ('right' if 'right' in r['arms'] else next(iter(r['arms'])))
        cur_ee = self.d.site_xpos[r['arms'][aname]['site_id']].copy()
        dist = float(np.linalg.norm(np.asarray(target_xyz, dtype=float) - cur_ee))
        dur = max(0.08, dist / max(0.25, emb.spec.manip_speed_mps))
        self._drive_arm_to_xyz(aname, target_xyz, dur, robot_id=rid, collision_free=True)
        return {'ok': True, 'duration_s': dur, 'robot_id': rid, 'ee_xyz': self.d.site_xpos[r['arms'][aname]['site_id']].tolist()}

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

    def attach_object(self, object_id: str, *, robot_id: str | None = None) -> dict[str, Any]:
        import mujoco

        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        if object_id not in self._obj_body_map:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if self._arm_holding(rid, object_id) is not None:
            return {'ok': True, 'held': self.held_object_ids, 'robot_id': rid}
        aname = self._choose_arm_for_attach(rid)
        if aname is None:
            return {
                'ok': False,
                'error': f'{emb.spec.embodiment_id!r} ({rid}) has {emb.spec.num_arms} arm(s) '
                         f'and is already holding {list(r["held_by_arm"].values())}',
            }
        obj_spec = self.scene_ir.object_map()[object_id]
        ok_m, msg_m = emb.can_lift(obj_spec.mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.d.xpos[self._obj_body_map[object_id]].copy()
        self._set_gripper(rid, aname, closed=False)
        grasp_z = min(emb.spec.work_height_max_m - 0.02, float(pos[2]) + obj_spec.size_m[2] * 0.5 + 0.025)
        res = self.move_ee((float(pos[0]), float(pos[1]), grasp_z), arm_name=aname, robot_id=rid)
        if not res['ok']:
            return res
        self._set_gripper(rid, aname, closed=True)
        fj = self.m.joint(f'fj_{object_id}')
        qa = int(fj.qposadr[0])
        va = int(fj.dofadr[0])
        # Compute zero-impulse relative grasp pose in ee_body frame so tilted wrists NEVER snap
        # the grasped vessel sideways into neighboring vials/flasks!
        obj_p = self.d.xpos[self._obj_body_map[object_id]].copy()
        obj_p[2] = float(obj_p[2]) + 0.004
        self.d.qpos[qa:qa + 3] = obj_p
        self.d.qpos[qa + 3:qa + 7] = [1.0, 0.0, 0.0, 0.0]
        self.d.qvel[va:va + 6] = 0.0
        # Restore full rigid-body object-object + bench + floor physics immediately upon release
        obj_gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, object_id)
        if obj_gid >= 0:
            self.m.geom_contype[obj_gid] = 1
            self.m.geom_conaffinity[obj_gid] = 5
        mujoco.mj_forward(self.m, self.d)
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
        # Held vessel adopts gripper collision group (still respects benches/devices, never bowls over resting neighbors)
        obj_gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, object_id)
        if obj_gid >= 0:
            self.m.geom_contype[obj_gid] = 2
            self.m.geom_conaffinity[obj_gid] = 4
        mujoco.mj_forward(self.m, self.d)
        r['held_by_arm'][aname] = object_id
        for _ in range(10):
            self._sim_step()
        lift_z = min(emb.spec.work_height_max_m - 0.025, max(float(pos[2]) + 0.22, 1.14))
        self._drive_arm_to_xyz(aname, (float(pos[0]), float(pos[1]), lift_z), 0.16, robot_id=rid, collision_free=False)
        return {'ok': True, 'held': self.held_object_ids, 'arm': aname, 'robot_id': rid}

    def detach_object(
        self,
        object_id: str,
        place_xyz: tuple[float, float, float],
        *,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        import mujoco

        rid = self._resolve_rid(robot_id)
        # If robot_id wasn't specified, locate whichever robot is actually holding the object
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
        obj_spec = self.scene_ir.object_map()[object_id] if self.scene_ir else None
        half_z = (obj_spec.size_m[2] * 0.5) if obj_spec else 0.015
        z_max = emb.spec.work_height_max_m - 0.02
        z_hi = min(z_max, max(float(place_xyz[2]) + half_z + 0.15, 0.98))
        z_lo = min(z_max, float(place_xyz[2]) + half_z + 0.095)
        res_hi = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), z_hi), arm_name=aname, robot_id=rid)
        if not res_hi['ok']:
            return res_hi
        self._drive_arm_to_xyz(aname, (float(place_xyz[0]), float(place_xyz[1]), z_lo), 0.12, robot_id=rid, collision_free=False)
        eq_id = r['grasp_eq_map'][(aname, object_id)]
        self.d.eq_active[eq_id] = 0
        r['held_by_arm'][aname] = None
        self._set_gripper(rid, aname, closed=False)
        fj = self.m.joint(f'fj_{object_id}')
        qa = int(fj.qposadr[0])
        va = int(fj.dofadr[0])
        self.d.qpos[qa:qa + 3] = [float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + 0.004]
        self.d.qpos[qa + 3:qa + 7] = [1.0, 0.0, 0.0, 0.0]
        self.d.qvel[va:va + 6] = 0.0
        # Restore full rigid-body object-object + bench + floor physics immediately upon release
        obj_gid = mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_GEOM, object_id)
        if obj_gid >= 0:
            self.m.geom_contype[obj_gid] = 1
            self.m.geom_conaffinity[obj_gid] = 5
        mujoco.mj_forward(self.m, self.d)
        for _ in range(18):
            self._sim_step()
        retract_z = min(z_max, max(float(place_xyz[2]) + half_z + 0.15, 1.38))
        self._drive_arm_to_xyz(aname, (float(place_xyz[0]), float(place_xyz[1]), retract_z), 0.14, robot_id=rid, collision_free=False)
        # In multi-robot hybrid workcells, smoothly clear the arm back to high neutral posture
        # so handoff bays stay completely uncluttered for the partner robot without grazing tall devices!
        if len(self._robots) > 1:
            self._retract_arms_for_transit(rid)
        return {'ok': True, 'placed_xyz': list(self.get_object_position(object_id)), 'arm': aname, 'robot_id': rid}

    def set_device_lid(
        self,
        device_id: str,
        open_fraction: float,
        *,
        robot_id: str | None = None,
    ) -> dict[str, Any]:
        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        dev = self.scene_ir.device_map()[device_id]
        # Approach lid handle cleanly from ABOVE/OUTSIDE the housing on the robot's own side (zero clipping!)
        if r['mount_mode'] == 'rear_pedestal':
            ty = dev.position_m[1] + dev.size_m[1] * 0.50 + 0.06
            tz = min(emb.spec.work_height_max_m - 0.02, dev.position_m[2] + dev.size_m[2] * 0.5 + 0.105)
        else:
            ty = dev.position_m[1] - dev.size_m[1] * 0.42
            tz = min(emb.spec.work_height_max_m - 0.025, dev.position_m[2] + dev.size_m[2] * 0.5 + 0.085)
        aname = self._choose_arm_for_attach(rid) or 'right'
        res = self.move_ee((dev.position_m[0], ty, tz), arm_name=aname, robot_id=rid)
        if not res['ok']:
            return res
        if device_id in self._lid_act_map:
            aid = self._lid_act_map[device_id]
            frac = max(0.0, min(1.0, float(open_fraction)))
            self.d.ctrl[aid] = frac * dev.lid_open_angle_rad
            for _ in range(36):
                self._sim_step()
        return {'ok': True, 'lid_angle_rad': self.get_device_lid_angle(device_id), 'robot_id': rid}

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
        )
        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version=f'mujoco-{mujoco.__version__}',
            timestep_s=float(self.m.opt.timestep),
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            friction_mismatches=mismatches,
            robot_env_collision_count=n_col,
            max_robot_penetration_m=round(float(self._max_penetration_m), 4),
            collision_events=list(self._collision_events),
            passed=passed,
            notes=(
                'Direct runtime audit of MjModel.geom_friction, articulated joints, MjModel.opt.timestep, '
                f'and zero-clipping robot-vs-env collision gate ({n_col} events, max_pen={self._max_penetration_m:.4f} m)'
            ),
        )

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
