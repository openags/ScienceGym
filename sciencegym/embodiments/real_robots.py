"""Real CAD Robot Morphology Loader (MuJoCo Menagerie -> ScienceGym Unified MJCF).

Composes official high-detail CAD STL/OBJ robot models for ALL 4 heterogeneous morphologies:
  - fixed_arm / fixed_arm_rail : Franka Emika Panda 7-DoF + Franka Hand
  - mobile_manipulator         : Omnidirectional Mobile Base + UR5e 6-DoF + Robotiq 2F-85
  - wheeled_humanoid           : Wheeled Mobile Pedestal + Unitree G1 Dual-Arm Upper Body + Dual Dex3-1
  - legged_humanoid            : Full-Body Unitree G1 29-DoF Bipedal Humanoid + Dual Dex3-1

Supports:
  - Single-robot legacy naming (`robot_id=None` -> `robot_base`, `arm_r_ee_site`, `robot_head_cam`)
  - Multi-robot hybrid workcells (`robot_id='fixed_0'`, `'mobile_0'`, etc.) with shared deduplicated
    Menagerie meshes, arbitrary `spawn_yaw_rad` orientation (e.g., rear-mounted workcell arms facing -Y),
    and invisible non-self-colliding collision proxy capsules (`contype="2" conaffinity="4"`) for real
    robot-vs-environment zero-clipping collision verification.
"""
from __future__ import annotations

import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def find_menagerie_root() -> Path | None:
    """Locate the local MuJoCo Menagerie CAD robot asset pack if installed."""
    candidates: list[Path] = []
    env_p = os.environ.get('SCIENCEGYM_ROBOT_ASSETS')
    if env_p:
        candidates.append(Path(env_p))
    candidates.extend([
        Path('/home/amax/data/media/xyl_ps/scigym/robot_models_menagerie'),
        Path(r'F:\ScienceGym_hub\robot_models_menagerie'),
        Path(__file__).resolve().parents[2] / 'assets' / 'robot_models_menagerie',
    ])
    for c in candidates:
        if (c / 'franka_emika_panda' / 'panda.xml').exists() and (c / 'unitree_g1' / 'g1_with_hands.xml').exists():
            return c
    return None


def _yaw_quat_attr(spawn_yaw_rad: float) -> str:
    """Quaternion rotating native +Y-facing robot root to arbitrary world yaw."""
    delta = float(spawn_yaw_rad) - (math.pi * 0.5)
    if abs(delta) < 1e-6:
        return ''
    qw = math.cos(delta * 0.5)
    qz = math.sin(delta * 0.5)
    return f' quat="{qw:.6f} 0 0 {qz:.6f}"'


def _strip_collisions_and_rewrite(
    el: ET.Element,
    *,
    body_prefix: str,
    mesh_name_map: dict[str, str],
    mat_name_map: dict[str, str],
    default_mat: str | None = None,
    joint_defaults: dict[str, dict[str, str]] | None = None,
    keep_joints: set[str] | None = None,
) -> list[dict[str, str]]:
    """In-place clean Menagerie body subtree: remove raw collision meshes/freejoints, prefix names, stabilize joints."""
    collected_joints: list[dict[str, str]] = []
    to_remove: list[ET.Element] = []

    for child in list(el):
        tag = child.tag
        if tag == 'freejoint':
            to_remove.append(child)
            continue
        if tag == 'geom':
            cls = (child.attrib.get('class') or '').lower()
            grp = child.attrib.get('group', '')
            if 'collision' in cls or 'foot' in cls or 'pad_box' in cls or grp == '3':
                to_remove.append(child)
                continue
            child.attrib.pop('class', None)
            child.attrib['contype'] = '0'
            child.attrib['conaffinity'] = '0'
            child.attrib.pop('group', None)
            if 'name' in child.attrib:
                child.attrib['name'] = f'{body_prefix}_{child.attrib["name"]}'
            if 'mesh' in child.attrib:
                child.attrib['type'] = 'mesh'
                orig_m = child.attrib['mesh']
                if orig_m in mesh_name_map:
                    child.attrib['mesh'] = mesh_name_map[orig_m]
            if 'material' in child.attrib:
                orig_mat = child.attrib['material']
                if orig_mat in mat_name_map:
                    child.attrib['material'] = mat_name_map[orig_mat]
            elif default_mat:
                child.attrib['material'] = default_mat
        elif tag == 'joint':
            jname = child.attrib.get('name', '')
            if keep_joints is not None and jname not in keep_joints:
                to_remove.append(child)
                continue
            cls = child.attrib.pop('class', '')
            if joint_defaults and cls in joint_defaults:
                for k, v in joint_defaults[cls].items():
                    child.attrib.setdefault(k, v)
            if joint_defaults and '_base' in joint_defaults:
                for k, v in joint_defaults['_base'].items():
                    child.attrib.setdefault(k, v)
            child.attrib['armature'] = '0.12'
            child.attrib['damping'] = '1.2'
            child.attrib.pop('frictionloss', None)
            new_jname = f'{body_prefix}_{jname}'
            child.attrib['name'] = new_jname
            collected_joints.append({
                'orig': jname,
                'name': new_jname,
                'range': child.attrib.get('range', '-2.8 2.8'),
                'type': child.attrib.get('type', 'hinge'),
            })
        elif tag == 'site':
            child.attrib.pop('class', None)
            child.attrib.pop('group', None)
            child.attrib['rgba'] = '0 0 0 0'
            if 'name' in child.attrib:
                child.attrib['name'] = f'{body_prefix}_{child.attrib["name"]}'
        elif tag == 'body':
            child.attrib.pop('childclass', None)
            if 'name' in child.attrib:
                child.attrib['name'] = f'{body_prefix}_{child.attrib["name"]}'
            collected_joints.extend(_strip_collisions_and_rewrite(
                child,
                body_prefix=body_prefix,
                mesh_name_map=mesh_name_map,
                mat_name_map=mat_name_map,
                default_mat=default_mat,
                joint_defaults=joint_defaults,
                keep_joints=keep_joints,
            ))
    for r in to_remove:
        el.remove(r)
    return collected_joints


def _extract_assets_from_mjcf(
    xml_path: Path,
    *,
    asset_prefix: str,
    mesh_scale: str | None = None,
) -> tuple[ET.Element, list[str], dict[str, str], dict[str, str]]:
    """Parse Menagerie XML and build shared `<mesh>` and `<material>` asset lines with absolute paths."""
    root = ET.parse(xml_path).getroot()
    assets_dir = xml_path.parent / 'assets'
    asset_lines: list[str] = []
    mesh_map: dict[str, str] = {}
    mat_map: dict[str, str] = {}

    asset_el = root.find('asset')
    if asset_el is not None:
        for child in asset_el:
            if child.tag == 'material':
                orig = child.attrib['name']
                new_m = f'{asset_prefix}_mat_{orig}'
                mat_map[orig] = new_m
                rgba = child.attrib.get('rgba', '0.8 0.8 0.8 1')
                spec = child.attrib.get('specular', '0.5')
                shin = child.attrib.get('shininess', '0.35')
                asset_lines.append(
                    f'    <material name="{new_m}" rgba="{rgba}" specular="{spec}" shininess="{shin}"/>'
                )
            elif child.tag == 'mesh':
                fname = child.attrib['file']
                orig = child.attrib.get('name') or Path(fname).stem
                if orig.endswith('_c') or 'collision' in fname.lower():
                    continue
                new_mesh = f'{asset_prefix}_mesh_{orig}'
                mesh_map[orig] = new_mesh
                abs_path = (assets_dir / fname).resolve().as_posix()
                sc = f' scale="{mesh_scale}"' if mesh_scale else ''
                asset_lines.append(f'    <mesh name="{new_mesh}" file="{abs_path}"{sc}/>')
    return root, asset_lines, mesh_map, mat_map


def _build_franka_panda(
    menagerie: Path,
    spawn_xy: tuple[float, float],
    *,
    rail_span_x_m: float = 0.0,
    robot_id: str | None = None,
    spawn_yaw_rad: float = math.pi * 0.5,
    primary: bool = True,
) -> dict[str, Any]:
    sx, sy = spawn_xy
    inst = '' if robot_id is None else f'{robot_id}_'
    bp = f'{inst}panda'
    base_name = 'robot_base' if robot_id is None else f'robot_base_{robot_id}'
    cam_p = '' if primary else inst

    xml_path = menagerie / 'franka_emika_panda' / 'panda.xml'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(xml_path, asset_prefix='panda')

    link0 = root.find('.//worldbody/body[@name="link0"]')
    assert link0 is not None
    link0.attrib.pop('childclass', None)
    link0.attrib['name'] = f'{bp}_link0'
    link0.attrib['pos'] = '0 0 0.78'
    link0.attrib['quat'] = '0.7071068 0 0 0.7071068'

    j_defs = {
        '_base': {'axis': '0 0 1', 'range': '-2.8973 2.8973'},
        'finger': {'type': 'slide', 'axis': '0 1 0', 'range': '0 0.04'},
    }
    joints = _strip_collisions_and_rewrite(
        link0, body_prefix=bp, mesh_name_map=mesh_map, mat_name_map=mat_map, joint_defaults=j_defs,
    )

    col_geoms: list[str] = []
    # Invisible non-self-colliding collision proxy capsules (contype=2, conaffinity=4 -> hits benches/devices only!)
    link4 = link0.find(f'.//body[@name="{bp}_link4"]')
    if link4 is not None:
        g_elbow = f'{bp}_col_elbow'
        g_fore = f'{bp}_col_forearm'
        ET.SubElement(link4, 'geom', {'name': g_elbow, 'type': 'sphere', 'pos': '0 0 0', 'size': '0.036', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
        ET.SubElement(link4, 'geom', {'name': g_fore, 'type': 'capsule', 'fromto': '0 0.05 0 -0.07 0.34 0', 'size': '0.032', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
        col_geoms.extend([g_elbow, g_fore])

    hand = link0.find(f'.//body[@name="{bp}_hand"]')
    assert hand is not None
    g_hand = f'{bp}_col_hand'
    ET.SubElement(hand, 'geom', {'name': g_hand, 'type': 'sphere', 'pos': '0 0 0.025', 'size': '0.028', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
    col_geoms.append(g_hand)

    ee_site_name = f'{inst}arm_r_ee_site'
    ET.SubElement(hand, 'site', {'name': ee_site_name, 'pos': '0 0 0.103', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(hand, 'camera', {'name': f'{cam_p}arm_r_wrist_cam', 'pos': '0.055 0 0.035', 'xyaxes': '0 1 0 -0.92 0 -0.39', 'fovy': '62'})

    rail_xml: list[str] = []
    if rail_span_x_m > 0.0:
        half = rail_span_x_m * 0.5
        rail_xml = [
            f'    <geom name="{inst}linear_gantry_rail" type="box" pos="0 {sy:.4f} 0.04" '
            f'size="{half:.3f} 0.08 0.04" rgba="0.28 0.32 0.36 1" contype="0" conaffinity="0"/>',
        ]

    g_ped = f'{bp}_col_pedestal'
    col_geoms.append(g_ped)
    qattr = _yaw_quat_attr(spawn_yaw_rad)
    body_lines = [
        f'    <body name="{base_name}" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0"{qattr}>',
        f'      <geom name="{bp}_ped_plate" type="cylinder" pos="0 0 0.025" size="0.14 0.025" rgba="0.18 0.21 0.25 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_ped_col" type="cylinder" pos="0 0 0.40" size="0.095 0.375" rgba="0.26 0.30 0.35 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_ped_cap" type="cylinder" pos="0 0 0.775" size="0.115 0.015" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{g_ped}" type="cylinder" pos="0 0 0.40" size="0.085 0.34" rgba="0 0 0 0" contype="2" conaffinity="4"/>',
        '      ' + ET.tostring(link0, encoding='unicode'),
        f'      <camera name="{cam_p}robot_head_cam" pos="0 -0.10 1.44" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        f'      <camera name="{cam_p}robot_ext_cam" pos="0.52 -0.72 1.48" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.76" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ]

    ik_joints = [f'{bp}_joint{i}' for i in range(1, 8)]
    grip_joints = [f'{bp}_finger_joint1', f'{bp}_finger_joint2']
    act_lines: list[str] = []
    for j in joints:
        if j['name'] in ik_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="800" kv="52" ctrlrange="{j["range"]}" forcerange="-180 180"/>'
            )
        elif j['name'] in grip_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="60" kv="8" ctrlrange="0 0.04" forcerange="-20 20"/>'
            )

    return {
        'base_body': base_name,
        'spawn_yaw_rad': float(spawn_yaw_rad),
        'asset_xml': asset_lines,
        'rail_xml': rail_xml,
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'col_geoms': col_geoms,
        'arms': {
            'right': {
                'ee_body': f'{bp}_hand',
                'ee_site': ee_site_name,
                'joints': ik_joints,
                'grip': grip_joints,
                'neutral_q': [0.0, -0.58, 0.0, -1.82, 0.0, 1.62, 0.785],
                'grip_open': 0.036,
                'grip_closed': 0.004,
                'weld_relpose': '0 0 0.118 1 0 0 0',
                'grasp_mode': ('z+', 0.103),
            },
        },
        'gait_joints': [],
        'cad_model': 'franka_emika_panda',
    }


def _build_ur5e_mobile(
    menagerie: Path,
    spawn_xy: tuple[float, float],
    *,
    robot_id: str | None = None,
    spawn_yaw_rad: float = math.pi * 0.5,
    primary: bool = True,
) -> dict[str, Any]:
    sx, sy = spawn_xy
    inst = '' if robot_id is None else f'{robot_id}_'
    bp = f'{inst}ur5e'
    base_name = 'robot_base' if robot_id is None else f'robot_base_{robot_id}'
    cam_p = '' if primary else inst

    ur_xml = menagerie / 'universal_robots_ur5e' / 'ur5e.xml'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(ur_xml, asset_prefix='ur5e')

    rq_xml = menagerie / 'robotiq_2f85' / '2f85.xml'
    _, rq_assets, rq_mesh_map, rq_mat_map = _extract_assets_from_mjcf(rq_xml, asset_prefix='rq', mesh_scale='0.001 0.001 0.001')
    asset_lines.extend(rq_assets)

    base = root.find('.//worldbody/body[@name="base"]')
    assert base is not None
    base.attrib.pop('childclass', None)
    base.attrib['name'] = f'{bp}_base'
    base.attrib['pos'] = '0 0.02 0.66'
    base.attrib['quat'] = '0.7071068 0 0 0.7071068'

    j_defs = {
        '_base': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
        'size3': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
        'size3_limited': {'axis': '0 1 0', 'range': '-3.1415 3.1415'},
        'size1': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
    }
    joints = _strip_collisions_and_rewrite(
        base, body_prefix=bp, mesh_name_map=mesh_map, mat_name_map=mat_map, joint_defaults=j_defs,
    )

    col_geoms: list[str] = []
    forearm = base.find(f'.//body[@name="{bp}_forearm_link"]')
    if forearm is not None:
        g_fore = f'{bp}_col_forearm'
        ET.SubElement(forearm, 'geom', {'name': g_fore, 'type': 'capsule', 'fromto': '0 0 0.04 0 0 0.35', 'size': '0.032', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
        col_geoms.append(g_fore)

    w3 = base.find(f'.//body[@name="{bp}_wrist_3_link"]')
    assert w3 is not None
    ee_body_name = f'{bp}_ee'
    grip_root = ET.SubElement(w3, 'body', {'name': ee_body_name, 'pos': '0 0.10 0', 'quat': '0.7071068 -0.7071068 0 0'})
    ET.SubElement(grip_root, 'inertial', {'mass': '0.5', 'pos': '0 0 0.05', 'diaginertia': '0.001 0.001 0.001'})
    ET.SubElement(grip_root, 'geom', {'type': 'mesh', 'mesh': rq_mesh_map['base_mount'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(grip_root, 'geom', {'type': 'mesh', 'pos': '0 0 0.010', 'mesh': rq_mesh_map['base'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})
    g_ee = f'{bp}_col_hand'
    ET.SubElement(grip_root, 'geom', {'name': g_ee, 'type': 'sphere', 'pos': '0 0 0.035', 'size': '0.028', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
    col_geoms.append(g_ee)

    fl = ET.SubElement(grip_root, 'body', {'name': f'{inst}rq_jaw_l', 'pos': '0 -0.034 0.072'})
    ET.SubElement(fl, 'inertial', {'mass': '0.05', 'pos': '0 0 0.03', 'diaginertia': '0.0001 0.0001 0.0001'})
    ET.SubElement(fl, 'joint', {'name': f'{inst}rq_grip_l', 'type': 'slide', 'axis': '0 1 0', 'range': '-0.005 0.032', 'damping': '2.0', 'armature': '0.05'})
    ET.SubElement(fl, 'geom', {'type': 'mesh', 'pos': '0 0 0', 'mesh': rq_mesh_map['driver'], 'material': rq_mat_map['gray'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(fl, 'geom', {'type': 'mesh', 'pos': '0 -0.006 0.040', 'mesh': rq_mesh_map['pad'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})

    fr = ET.SubElement(grip_root, 'body', {'name': f'{inst}rq_jaw_r', 'pos': '0 0.034 0.072', 'quat': '0 0 0 1'})
    ET.SubElement(fr, 'inertial', {'mass': '0.05', 'pos': '0 0 0.03', 'diaginertia': '0.0001 0.0001 0.0001'})
    ET.SubElement(fr, 'joint', {'name': f'{inst}rq_grip_r', 'type': 'slide', 'axis': '0 1 0', 'range': '-0.005 0.032', 'damping': '2.0', 'armature': '0.05'})
    ET.SubElement(fr, 'geom', {'type': 'mesh', 'pos': '0 0 0', 'mesh': rq_mesh_map['driver'], 'material': rq_mat_map['gray'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(fr, 'geom', {'type': 'mesh', 'pos': '0 -0.006 0.040', 'mesh': rq_mesh_map['pad'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})

    ee_site_name = f'{inst}arm_r_ee_site'
    ET.SubElement(grip_root, 'site', {'name': ee_site_name, 'pos': '0 0 0.135', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(grip_root, 'camera', {'name': f'{cam_p}arm_r_wrist_cam', 'pos': '0.055 0 0.04', 'xyaxes': '0 1 0 -0.92 0 -0.39', 'fovy': '62'})

    g_ch = f'{bp}_col_chassis'
    col_geoms.append(g_ch)
    qattr = _yaw_quat_attr(spawn_yaw_rad)
    body_lines = [
        f'    <body name="{base_name}" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0"{qattr}>',
        f'      <geom name="{bp}_mob_bumper" type="box" pos="0 0 0.09" size="0.26 0.30 0.035" rgba="0.12 0.14 0.17 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_chassis" type="box" pos="0 0 0.23" size="0.24 0.27 0.11" rgba="0.20 0.36 0.48 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_deck" type="box" pos="0 0 0.35" size="0.23 0.26 0.015" rgba="0.78 0.81 0.84 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_led" type="box" pos="0 0.272 0.26" size="0.17 0.006 0.012" rgba="0.18 0.82 0.68 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_pedestal" type="cylinder" pos="0 0.02 0.51" size="0.10 0.15" rgba="0.24 0.27 0.32 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_lidar" type="cylinder" pos="0 0.21 0.39" size="0.042 0.032" rgba="0.10 0.12 0.15 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_w_fl" type="cylinder" pos="-0.23 0.18 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_w_fr" type="cylinder" pos="0.23 0.18 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_w_rl" type="cylinder" pos="-0.23 -0.18 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{bp}_mob_w_rr" type="cylinder" pos="0.23 -0.18 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        f'      <geom name="{g_ch}" type="box" pos="0 0 0.24" size="0.22 0.26 0.14" rgba="0 0 0 0" contype="2" conaffinity="4"/>',
        '      ' + ET.tostring(base, encoding='unicode'),
        f'      <camera name="{cam_p}robot_head_cam" pos="0 0.06 1.38" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        f'      <camera name="{cam_p}robot_ext_cam" pos="0.52 -0.72 1.52" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.78" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ]

    ik_joints = [
        f'{bp}_shoulder_pan_joint', f'{bp}_shoulder_lift_joint', f'{bp}_elbow_joint',
        f'{bp}_wrist_1_joint', f'{bp}_wrist_2_joint', f'{bp}_wrist_3_joint',
    ]
    grip_joints = [f'{inst}rq_grip_l', f'{inst}rq_grip_r']
    act_lines: list[str] = []
    for j in joints:
        if j['name'] in ik_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="320" kv="34" ctrlrange="{j["range"]}" forcerange="-100 100"/>'
            )
    for gj in grip_joints:
        act_lines.append(f'    <position name="act_{gj}" joint="{gj}" kp="45" kv="6" ctrlrange="-0.005 0.032" forcerange="-15 15"/>')

    return {
        'base_body': base_name,
        'spawn_yaw_rad': float(spawn_yaw_rad),
        'asset_xml': asset_lines,
        'rail_xml': [],
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'col_geoms': col_geoms,
        'arms': {
            'right': {
                'ee_body': ee_body_name,
                'ee_site': ee_site_name,
                'joints': ik_joints,
                'grip': grip_joints,
                'neutral_q': [0.0, -2.05, 1.85, -1.35, -1.57, 0.0],
                'grip_open': 0.0,
                'grip_closed': 0.026,
                'weld_relpose': '0 0 0.150 1 0 0 0',
                'grasp_mode': ('z+', 0.135),
            },
        },
        'gait_joints': [],
        'cad_model': 'universal_robots_ur5e_robotiq_2f85',
    }


def _build_unitree_g1(
    menagerie: Path,
    spawn_xy: tuple[float, float],
    *,
    wheeled: bool,
    robot_id: str | None = None,
    spawn_yaw_rad: float = math.pi * 0.5,
    primary: bool = True,
) -> dict[str, Any]:
    sx, sy = spawn_xy
    inst = '' if robot_id is None else f'{robot_id}_'
    asset_p = 'wg1' if wheeled else 'g1'
    bp = f'{inst}{asset_p}'
    base_name = 'robot_base' if robot_id is None else f'robot_base_{robot_id}'
    cam_p = '' if primary else inst

    g1_xml = menagerie / 'unitree_g1' / 'g1_with_hands.xml'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(g1_xml, asset_prefix=asset_p)
    if wheeled:
        asset_lines.append(f'    <material name="{asset_p}_mat_accent" rgba="0.16 0.48 0.44 1" specular="0.45" shininess="0.35"/>')

    if wheeled:
        mount_el = root.find('.//worldbody/body[@name="pelvis"]/body[@name="waist_yaw_link"]')
        assert mount_el is not None
        mount_el.attrib['name'] = f'{bp}_waist_yaw_link'
        mount_el.attrib['pos'] = '0 0 0.78'
        mount_el.attrib['quat'] = '0.7071068 0 0 0.7071068'
    else:
        mount_el = root.find('.//worldbody/body[@name="pelvis"]')
        assert mount_el is not None
        mount_el.attrib.pop('childclass', None)
        mount_el.attrib['name'] = f'{bp}_pelvis'
        mount_el.attrib['pos'] = '0 0 0.793'
        mount_el.attrib['quat'] = '0.7071068 0 0 0.7071068'

    joints = _strip_collisions_and_rewrite(
        mount_el,
        body_prefix=bp,
        mesh_name_map=mesh_map,
        mat_name_map=mat_map,
        default_mat=mat_map['metal'],
    )

    col_geoms: list[str] = []
    for side in ('right', 'left'):
        elb = mount_el.find(f'.//body[@name="{bp}_{side}_elbow_link"]')
        if elb is not None:
            ge = f'{bp}_col_{side}_forearm'
            ET.SubElement(elb, 'geom', {'name': ge, 'type': 'capsule', 'fromto': '0.01 0 0 0.11 0 -0.01', 'size': '0.028', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
            col_geoms.append(ge)

    rw = mount_el.find(f'.//body[@name="{bp}_right_wrist_yaw_link"]')
    lw = mount_el.find(f'.//body[@name="{bp}_left_wrist_yaw_link"]')
    assert rw is not None and lw is not None
    g_rw = f'{bp}_col_r_hand'
    g_lw = f'{bp}_col_l_hand'
    ET.SubElement(rw, 'geom', {'name': g_rw, 'type': 'sphere', 'pos': '0.035 0 0', 'size': '0.024', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
    ET.SubElement(lw, 'geom', {'name': g_lw, 'type': 'sphere', 'pos': '0.035 0 0', 'size': '0.024', 'rgba': '0 0 0 0', 'contype': '2', 'conaffinity': '4'})
    col_geoms.extend([g_rw, g_lw])

    r_site = f'{inst}arm_r_ee_site'
    l_site = f'{inst}arm_l_ee_site'
    ET.SubElement(rw, 'site', {'name': r_site, 'pos': '0.12 -0.015 0.0', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(rw, 'camera', {'name': f'{cam_p}arm_r_wrist_cam', 'pos': '0.05 0.03 0.05', 'xyaxes': '0 -1 0 -0.45 0 0.89', 'fovy': '62'})
    ET.SubElement(lw, 'site', {'name': l_site, 'pos': '0.12 0.015 0.0', 'size': '0.008', 'rgba': '0.2 0.6 0.9 0.0'})
    ET.SubElement(lw, 'camera', {'name': f'{cam_p}arm_l_wrist_cam', 'pos': '0.05 -0.03 0.05', 'xyaxes': '0 -1 0 -0.45 0 0.89', 'fovy': '62'})

    qattr = _yaw_quat_attr(spawn_yaw_rad)
    body_lines = [f'    <body name="{base_name}" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0"{qattr}>']
    if wheeled:
        g_base = f'{bp}_col_wheel_base'
        col_geoms.append(g_base)
        body_lines.extend([
            f'      <geom name="{bp}_wheel_base" type="cylinder" pos="0 0 0.11" size="0.26 0.095" rgba="0.16 0.19 0.23 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{bp}_led_ring" type="cylinder" pos="0 0 0.21" size="0.245 0.014" rgba="0.14 0.76 0.66 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{bp}_lift_col" type="cylinder" pos="0 0 0.49" size="0.088 0.28" rgba="0.28 0.34 0.38 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{bp}_collar" type="cylinder" pos="0 0 0.77" size="0.115 0.025" rgba="0.16 0.48 0.44 1" contype="0" conaffinity="0"/>',
            f'      <geom name="{g_base}" type="cylinder" pos="0 0 0.35" size="0.22 0.22" rgba="0 0 0 0" contype="2" conaffinity="4"/>',
        ])
    else:
        g_torso = f'{bp}_col_torso'
        col_geoms.append(g_torso)
        body_lines.append(
            f'      <geom name="{g_torso}" type="box" pos="0 0 1.04" size="0.12 0.07 0.16" rgba="0 0 0 0" contype="2" conaffinity="4"/>'
        )
    body_lines.append('      ' + ET.tostring(mount_el, encoding='unicode'))
    body_lines.extend([
        f'      <camera name="{cam_p}robot_head_cam" pos="0 0.13 1.40" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        f'      <camera name="{cam_p}robot_ext_cam" pos="0.56 -0.76 1.56" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.80" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ])

    r_arm_j = [
        f'{bp}_right_shoulder_pitch_joint', f'{bp}_right_shoulder_roll_joint',
        f'{bp}_right_shoulder_yaw_joint', f'{bp}_right_elbow_joint',
        f'{bp}_right_wrist_roll_joint', f'{bp}_right_wrist_pitch_joint',
        f'{bp}_right_wrist_yaw_joint',
    ]
    l_arm_j = [
        f'{bp}_left_shoulder_pitch_joint', f'{bp}_left_shoulder_roll_joint',
        f'{bp}_left_shoulder_yaw_joint', f'{bp}_left_elbow_joint',
        f'{bp}_left_wrist_roll_joint', f'{bp}_left_wrist_pitch_joint',
        f'{bp}_left_wrist_yaw_joint',
    ]
    r_grip_j = [f'{bp}_right_hand_index_0_joint', f'{bp}_right_hand_middle_0_joint']
    l_grip_j = [f'{bp}_left_hand_index_0_joint', f'{bp}_left_hand_middle_0_joint']
    gait_j = [] if wheeled else [
        f'{bp}_left_hip_pitch_joint', f'{bp}_left_knee_joint',
        f'{bp}_right_hip_pitch_joint', f'{bp}_right_knee_joint',
    ]

    act_lines: list[str] = []
    for j in joints:
        is_hand = '_hand_' in j['name']
        kp = '28' if is_hand else '260'
        kv = '4' if is_hand else '26'
        fr = '-5 5' if is_hand else '-80 80'
        act_lines.append(
            f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="{kp}" kv="{kv}" ctrlrange="{j["range"]}" forcerange="{fr}"/>'
        )

    return {
        'base_body': base_name,
        'spawn_yaw_rad': float(spawn_yaw_rad),
        'asset_xml': asset_lines,
        'rail_xml': [],
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'col_geoms': col_geoms,
        'arms': {
            'right': {
                'ee_body': f'{bp}_right_wrist_yaw_link',
                'ee_site': r_site,
                'joints': r_arm_j,
                'grip': r_grip_j,
                'neutral_q': [-0.55, -0.22, 0.0, -0.25, 0.0, 0.0, 0.0],
                'grip_open': 0.05,
                'grip_closed': 0.95,
                'weld_relpose': '0.135 -0.015 -0.015 1 0 0 0',
                'grasp_mode': ('x+z-', 0.12, -0.015),
            },
            'left': {
                'ee_body': f'{bp}_left_wrist_yaw_link',
                'ee_site': l_site,
                'joints': l_arm_j,
                'grip': l_grip_j,
                'neutral_q': [-0.55, 0.22, 0.0, -0.25, 0.0, 0.0, 0.0],
                'grip_open': -0.05,
                'grip_closed': -0.95,
                'weld_relpose': '0.135 0.015 -0.015 1 0 0 0',
                'grasp_mode': ('x+z-', 0.12, 0.015),
            },
        },
        'gait_joints': gait_j,
        'cad_model': 'unitree_g1_wheeled_dex3' if wheeled else 'unitree_g1_29dof_dex3',
    }


def build_real_cad_robot_mjcf(
    morphology: str,
    spawn_xy: tuple[float, float],
    *,
    rail_span_x_m: float = 0.0,
    robot_id: str | None = None,
    spawn_yaw_rad: float = math.pi * 0.5,
    primary: bool = True,
) -> dict[str, Any] | None:
    """Build real Menagerie CAD robot XML metadata if meshes are present; else return None for fallback."""
    menagerie = find_menagerie_root()
    if menagerie is None:
        return None
    if morphology == 'fixed_arm':
        return _build_franka_panda(
            menagerie, spawn_xy, rail_span_x_m=rail_span_x_m,
            robot_id=robot_id, spawn_yaw_rad=spawn_yaw_rad, primary=primary,
        )
    if morphology == 'mobile_manipulator':
        return _build_ur5e_mobile(
            menagerie, spawn_xy, robot_id=robot_id, spawn_yaw_rad=spawn_yaw_rad, primary=primary,
        )
    if morphology == 'wheeled_humanoid':
        return _build_unitree_g1(
            menagerie, spawn_xy, wheeled=True, robot_id=robot_id, spawn_yaw_rad=spawn_yaw_rad, primary=primary,
        )
    if morphology == 'legged_humanoid':
        return _build_unitree_g1(
            menagerie, spawn_xy, wheeled=False, robot_id=robot_id, spawn_yaw_rad=spawn_yaw_rad, primary=primary,
        )
    return None
