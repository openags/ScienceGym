"""Real CAD Robot Morphology Loader (MuJoCo Menagerie -> ScienceGym Unified MJCF).

Composes official high-detail CAD STL/OBJ robot models for ALL 4 heterogeneous morphologies:
  - fixed_arm / fixed_arm_rail : Franka Emika Panda 7-DoF + Franka Hand
  - mobile_manipulator         : Omnidirectional Mobile Base + UR5e 6-DoF + Robotiq 2F-85
  - wheeled_humanoid           : Wheeled Mobile Pedestal + Unitree G1 Dual-Arm Upper Body + Dual Dex3-1
  - legged_humanoid            : Full-Body Unitree G1 29-DoF Bipedal Humanoid + Dual Dex3-1

Automatically discovers the external Menagerie mesh pack via `SCIENCEGYM_ROBOT_ASSETS` or standard
hub locations, and falls back cleanly to articulated kinematic models when external meshes are absent.
"""
from __future__ import annotations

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


def _strip_collisions_and_rewrite(
    el: ET.Element,
    *,
    prefix: str,
    mesh_name_map: dict[str, str],
    mat_name_map: dict[str, str],
    default_mat: str | None = None,
    joint_defaults: dict[str, dict[str, str]] | None = None,
    keep_joints: set[str] | None = None,
) -> list[dict[str, str]]:
    """In-place clean Menagerie body subtree: remove collision geoms/freejoints, prefix meshes/mats, stabilize joints."""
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
            # Ensure visual mesh only (zero robot self-collision instability)
            child.attrib.pop('class', None)
            child.attrib['contype'] = '0'
            child.attrib['conaffinity'] = '0'
            child.attrib.pop('group', None)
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
            # Apply explicit defaults from class when stripping class reference
            if joint_defaults and cls in joint_defaults:
                for k, v in joint_defaults[cls].items():
                    child.attrib.setdefault(k, v)
            if joint_defaults and '_base' in joint_defaults:
                for k, v in joint_defaults['_base'].items():
                    child.attrib.setdefault(k, v)
            child.attrib['armature'] = '0.12'
            child.attrib['damping'] = '1.2'
            child.attrib.pop('frictionloss', None)
            new_jname = f'{prefix}_{jname}'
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
                child.attrib['name'] = f'{prefix}_{child.attrib["name"]}'
        elif tag == 'body':
            child.attrib.pop('childclass', None)
            if 'name' in child.attrib:
                child.attrib['name'] = f'{prefix}_{child.attrib["name"]}'
            collected_joints.extend(_strip_collisions_and_rewrite(
                child,
                prefix=prefix,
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
    prefix: str,
    mesh_scale: str | None = None,
) -> tuple[ET.Element, list[str], dict[str, str], dict[str, str]]:
    """Parse Menagerie XML and build prefixed <mesh> and <material> asset lines with absolute paths."""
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
                new_m = f'{prefix}_mat_{orig}'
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
                new_mesh = f'{prefix}_mesh_{orig}'
                mesh_map[orig] = new_mesh
                abs_path = (assets_dir / fname).resolve().as_posix()
                sc = f' scale="{mesh_scale}"' if mesh_scale else ''
                asset_lines.append(f'    <mesh name="{new_mesh}" file="{abs_path}"{sc}/>')
    return root, asset_lines, mesh_map, mat_map


def _build_franka_panda(menagerie: Path, spawn_xy: tuple[float, float], *, rail_span_x_m: float = 0.0) -> dict[str, Any]:
    sx, sy = spawn_xy
    xml_path = menagerie / 'franka_emika_panda' / 'panda.xml'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(xml_path, prefix='panda')

    link0 = root.find('.//worldbody/body[@name="link0"]')
    assert link0 is not None
    link0.attrib.pop('childclass', None)
    link0.attrib['name'] = 'panda_link0'
    link0.attrib['pos'] = '0 0 0.78'
    # Rotate +90 deg around Z so Panda (+X forward) faces the laboratory bench (+Y)
    link0.attrib['quat'] = '0.7071068 0 0 0.7071068'

    j_defs = {
        '_base': {'axis': '0 0 1', 'range': '-2.8973 2.8973'},
        'finger': {'type': 'slide', 'axis': '0 1 0', 'range': '0 0.04'},
    }
    joints = _strip_collisions_and_rewrite(
        link0, prefix='panda', mesh_name_map=mesh_map, mat_name_map=mat_map, joint_defaults=j_defs,
    )

    # Add invisible EE site & clean wrist camera onto real Panda hand body
    hand = link0.find('.//body[@name="panda_hand"]')
    assert hand is not None
    ET.SubElement(hand, 'site', {'name': 'arm_r_ee_site', 'pos': '0 0 0.103', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(hand, 'camera', {'name': 'arm_r_wrist_cam', 'pos': '0.055 0 0.035', 'xyaxes': '0 1 0 -0.92 0 -0.39', 'fovy': '62'})

    rail_xml: list[str] = []
    if rail_span_x_m > 0.0:
        half = rail_span_x_m * 0.5
        rail_xml = [
            f'    <geom name="linear_gantry_rail" type="box" pos="0 {sy:.4f} 0.04" '
            f'size="{half:.3f} 0.08 0.04" rgba="0.28 0.32 0.36 1" contype="0" conaffinity="0"/>',
        ]

    body_lines = [
        f'    <body name="robot_base" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0">',
        '      <geom name="panda_ped_plate" type="cylinder" pos="0 0 0.025" size="0.18 0.025" rgba="0.18 0.21 0.25 1" contype="0" conaffinity="0"/>',
        '      <geom name="panda_ped_col" type="cylinder" pos="0 0 0.40" size="0.105 0.375" rgba="0.26 0.30 0.35 1" contype="0" conaffinity="0"/>',
        '      <geom name="panda_ped_cap" type="cylinder" pos="0 0 0.775" size="0.125 0.015" rgba="0.72 0.75 0.78 1" contype="0" conaffinity="0"/>',
        '      ' + ET.tostring(link0, encoding='unicode'),
        '      <camera name="robot_head_cam" pos="0 -0.10 1.44" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        '      <camera name="robot_ext_cam" pos="0.52 -0.72 1.48" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        '      <camera name="robot_agentview_cam" pos="0.0 1.05 1.76" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ]

    ik_joints = [f'panda_joint{i}' for i in range(1, 8)]
    grip_joints = ['panda_finger_joint1', 'panda_finger_joint2']
    act_lines: list[str] = []
    for j in joints:
        if j['name'] in ik_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="320" kv="32" ctrlrange="{j["range"]}" forcerange="-87 87"/>'
            )
        elif j['name'] in grip_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="60" kv="8" ctrlrange="0 0.04" forcerange="-20 20"/>'
            )

    return {
        'asset_xml': asset_lines,
        'rail_xml': rail_xml,
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'arms': {
            'right': {
                'ee_body': 'panda_hand',
                'ee_site': 'arm_r_ee_site',
                'joints': ik_joints,
                'grip': grip_joints,
                'neutral_q': [0.0, -0.25, 0.0, -2.05, 0.0, 1.85, 0.785],
                'grip_open': 0.036,
                'grip_closed': 0.004,
                'weld_relpose': '0 0 0.105 1 0 0 0',
            },
        },
        'gait_joints': [],
        'cad_model': 'franka_emika_panda',
    }


def _build_ur5e_mobile(menagerie: Path, spawn_xy: tuple[float, float]) -> dict[str, Any]:
    sx, sy = spawn_xy
    ur_xml = menagerie / 'universal_robots_ur5e' / 'ur5e.xml'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(ur_xml, prefix='ur5e')

    # Also load Robotiq 2F-85 visual meshes to dress the UR5e wrist authentically
    rq_xml = menagerie / 'robotiq_2f85' / '2f85.xml'
    _, rq_assets, rq_mesh_map, rq_mat_map = _extract_assets_from_mjcf(rq_xml, prefix='rq', mesh_scale='0.001 0.001 0.001')
    asset_lines.extend(rq_assets)

    base = root.find('.//worldbody/body[@name="base"]')
    assert base is not None
    base.attrib.pop('childclass', None)
    base.attrib['name'] = 'ur5e_base'
    base.attrib['pos'] = '0 0.02 0.66'
    base.attrib['quat'] = '0.7071068 0 0 0.7071068'

    j_defs = {
        '_base': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
        'size3': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
        'size3_limited': {'axis': '0 1 0', 'range': '-3.1415 3.1415'},
        'size1': {'axis': '0 1 0', 'range': '-6.28319 6.28319'},
    }
    joints = _strip_collisions_and_rewrite(
        base, prefix='ur5e', mesh_name_map=mesh_map, mat_name_map=mat_map, joint_defaults=j_defs,
    )

    # Mount real Robotiq 2F-85 sculpted base + sliding jaw visual pair cleanly on UR5e wrist_3_link
    w3 = base.find('.//body[@name="ur5e_wrist_3_link"]')
    assert w3 is not None
    grip_root = ET.SubElement(w3, 'body', {'name': 'ur5e_ee', 'pos': '0 0.10 0', 'quat': '0.7071068 -0.7071068 0 0'})
    ET.SubElement(grip_root, 'inertial', {'mass': '0.5', 'pos': '0 0 0.05', 'diaginertia': '0.001 0.001 0.001'})
    ET.SubElement(grip_root, 'geom', {'type': 'mesh', 'mesh': rq_mesh_map['base_mount'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(grip_root, 'geom', {'type': 'mesh', 'pos': '0 0 0.010', 'mesh': rq_mesh_map['base'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})
    # Left & right actuated Robotiq visual jaws
    fl = ET.SubElement(grip_root, 'body', {'name': 'rq_jaw_l', 'pos': '0 -0.034 0.072'})
    ET.SubElement(fl, 'inertial', {'mass': '0.05', 'pos': '0 0 0.03', 'diaginertia': '0.0001 0.0001 0.0001'})
    ET.SubElement(fl, 'joint', {'name': 'rq_grip_l', 'type': 'slide', 'axis': '0 1 0', 'range': '-0.005 0.032', 'damping': '2.0', 'armature': '0.05'})
    ET.SubElement(fl, 'geom', {'type': 'mesh', 'pos': '0 0 0', 'mesh': rq_mesh_map['driver'], 'material': rq_mat_map['gray'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(fl, 'geom', {'type': 'mesh', 'pos': '0 -0.006 0.040', 'mesh': rq_mesh_map['pad'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})

    fr = ET.SubElement(grip_root, 'body', {'name': 'rq_jaw_r', 'pos': '0 0.034 0.072', 'quat': '0 0 0 1'})
    ET.SubElement(fr, 'inertial', {'mass': '0.05', 'pos': '0 0 0.03', 'diaginertia': '0.0001 0.0001 0.0001'})
    ET.SubElement(fr, 'joint', {'name': 'rq_grip_r', 'type': 'slide', 'axis': '0 1 0', 'range': '-0.005 0.032', 'damping': '2.0', 'armature': '0.05'})
    ET.SubElement(fr, 'geom', {'type': 'mesh', 'pos': '0 0 0', 'mesh': rq_mesh_map['driver'], 'material': rq_mat_map['gray'], 'contype': '0', 'conaffinity': '0'})
    ET.SubElement(fr, 'geom', {'type': 'mesh', 'pos': '0 -0.006 0.040', 'mesh': rq_mesh_map['pad'], 'material': rq_mat_map['black'], 'contype': '0', 'conaffinity': '0'})

    ET.SubElement(grip_root, 'site', {'name': 'arm_r_ee_site', 'pos': '0 0 0.135', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(grip_root, 'camera', {'name': 'arm_r_wrist_cam', 'pos': '0.055 0 0.04', 'xyaxes': '0 1 0 -0.92 0 -0.39', 'fovy': '62'})

    body_lines = [
        f'    <body name="robot_base" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0">',
        # Sculpted Ridgeback/TidyBot-class omnidirectional mobile manipulator chassis
        '      <geom name="mob_bumper" type="box" pos="0 0 0.09" size="0.28 0.32 0.035" rgba="0.12 0.14 0.17 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_chassis" type="box" pos="0 0 0.23" size="0.25 0.29 0.11" rgba="0.20 0.36 0.48 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_deck" type="box" pos="0 0 0.35" size="0.24 0.28 0.015" rgba="0.78 0.81 0.84 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_led" type="box" pos="0 0.292 0.26" size="0.18 0.006 0.012" rgba="0.18 0.82 0.68 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_pedestal" type="cylinder" pos="0 0.02 0.51" size="0.10 0.15" rgba="0.24 0.27 0.32 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_lidar" type="cylinder" pos="0 0.23 0.39" size="0.042 0.032" rgba="0.10 0.12 0.15 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_w_fl" type="cylinder" pos="-0.24 0.19 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_w_fr" type="cylinder" pos="0.24 0.19 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_w_rl" type="cylinder" pos="-0.24 -0.19 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        '      <geom name="mob_w_rr" type="cylinder" pos="0.24 -0.19 0.075" quat="0.7071 0 0.7071 0" size="0.075 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
        '      ' + ET.tostring(base, encoding='unicode'),
        '      <camera name="robot_head_cam" pos="0 0.06 1.38" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        '      <camera name="robot_ext_cam" pos="0.52 -0.72 1.52" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        '      <camera name="robot_agentview_cam" pos="0.0 1.05 1.78" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ]

    ik_joints = [
        'ur5e_shoulder_pan_joint', 'ur5e_shoulder_lift_joint', 'ur5e_elbow_joint',
        'ur5e_wrist_1_joint', 'ur5e_wrist_2_joint', 'ur5e_wrist_3_joint',
    ]
    grip_joints = ['rq_grip_l', 'rq_grip_r']
    act_lines: list[str] = []
    for j in joints:
        if j['name'] in ik_joints:
            act_lines.append(
                f'    <position name="act_{j["name"]}" joint="{j["name"]}" kp="320" kv="34" ctrlrange="{j["range"]}" forcerange="-100 100"/>'
            )
    for gj in grip_joints:
        act_lines.append(f'    <position name="act_{gj}" joint="{gj}" kp="45" kv="6" ctrlrange="-0.005 0.032" forcerange="-15 15"/>')

    return {
        'asset_xml': asset_lines,
        'rail_xml': [],
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'arms': {
            'right': {
                'ee_body': 'ur5e_ee',
                'ee_site': 'arm_r_ee_site',
                'joints': ik_joints,
                'grip': grip_joints,
                'neutral_q': [0.0, -1.35, 1.55, -1.75, -1.57, 0.0],
                'grip_open': 0.0,
                'grip_closed': 0.026,
                'weld_relpose': '0 0 0.135 1 0 0 0',
            },
        },
        'gait_joints': [],
        'cad_model': 'universal_robots_ur5e_robotiq_2f85',
    }


def _build_unitree_g1(menagerie: Path, spawn_xy: tuple[float, float], *, wheeled: bool) -> dict[str, Any]:
    sx, sy = spawn_xy
    g1_xml = menagerie / 'unitree_g1' / 'g1_with_hands.xml'
    prefix = 'wg1' if wheeled else 'g1'
    root, asset_lines, mesh_map, mat_map = _extract_assets_from_mjcf(g1_xml, prefix=prefix)
    # Give wheeled humanoid a distinct satin-teal industrial finish vs legged G1 metallic slate
    if wheeled:
        asset_lines.append(f'    <material name="{prefix}_mat_accent" rgba="0.16 0.48 0.44 1" specular="0.45" shininess="0.35"/>')

    if wheeled:
        # Extract Unitree G1 upper body (waist -> torso -> head + BOTH 7-DoF arms + Dual Dex3-1 hands)
        mount_el = root.find('.//worldbody/body[@name="pelvis"]/body[@name="waist_yaw_link"]')
        assert mount_el is not None
        mount_el.attrib['name'] = f'{prefix}_waist_yaw_link'
        mount_el.attrib['pos'] = '0 0 0.78'
        mount_el.attrib['quat'] = '0.7071068 0 0 0.7071068'
    else:
        mount_el = root.find('.//worldbody/body[@name="pelvis"]')
        assert mount_el is not None
        mount_el.attrib.pop('childclass', None)
        mount_el.attrib['name'] = f'{prefix}_pelvis'
        mount_el.attrib['pos'] = '0 0 0.793'
        mount_el.attrib['quat'] = '0.7071068 0 0 0.7071068'

    joints = _strip_collisions_and_rewrite(
        mount_el,
        prefix=prefix,
        mesh_name_map=mesh_map,
        mat_name_map=mat_map,
        default_mat=mat_map['metal'],
    )

    # Add invisible EE sites + wrist cams onto BOTH real Dex3-1 palms (right_wrist_yaw_link & left_wrist_yaw_link)
    rw = mount_el.find(f'.//body[@name="{prefix}_right_wrist_yaw_link"]')
    lw = mount_el.find(f'.//body[@name="{prefix}_left_wrist_yaw_link"]')
    assert rw is not None and lw is not None
    ET.SubElement(rw, 'site', {'name': 'arm_r_ee_site', 'pos': '0.12 -0.015 0.0', 'size': '0.008', 'rgba': '0.9 0.2 0.2 0.0'})
    ET.SubElement(rw, 'camera', {'name': 'arm_r_wrist_cam', 'pos': '0.05 0.03 0.05', 'xyaxes': '0 -1 0 -0.45 0 0.89', 'fovy': '62'})
    ET.SubElement(lw, 'site', {'name': 'arm_l_ee_site', 'pos': '0.12 0.015 0.0', 'size': '0.008', 'rgba': '0.2 0.6 0.9 0.0'})
    ET.SubElement(lw, 'camera', {'name': 'arm_l_wrist_cam', 'pos': '0.05 -0.03 0.05', 'xyaxes': '0 -1 0 -0.45 0 0.89', 'fovy': '62'})

    body_lines = [f'    <body name="robot_base" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0">']
    if wheeled:
        body_lines.extend([
            # Sleek Galaxea/Wheeled-G1 omnidirectional pedestal
            '      <geom name="wg1_wheel_base" type="cylinder" pos="0 0 0.11" size="0.28 0.095" rgba="0.16 0.19 0.23 1" contype="0" conaffinity="0"/>',
            '      <geom name="wg1_led_ring" type="cylinder" pos="0 0 0.21" size="0.265 0.014" rgba="0.14 0.76 0.66 1" contype="0" conaffinity="0"/>',
            '      <geom name="wg1_lift_col" type="cylinder" pos="0 0 0.49" size="0.088 0.28" rgba="0.28 0.34 0.38 1" contype="0" conaffinity="0"/>',
            '      <geom name="wg1_collar" type="cylinder" pos="0 0 0.77" size="0.115 0.025" rgba="0.16 0.48 0.44 1" contype="0" conaffinity="0"/>',
        ])
    body_lines.append('      ' + ET.tostring(mount_el, encoding='unicode'))
    body_lines.extend([
        '      <camera name="robot_head_cam" pos="0 0.13 1.40" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>',
        '      <camera name="robot_ext_cam" pos="0.56 -0.76 1.56" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>',
        '      <camera name="robot_agentview_cam" pos="0.0 1.05 1.80" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>',
        '    </body>',
    ])

    r_arm_j = [
        f'{prefix}_right_shoulder_pitch_joint', f'{prefix}_right_shoulder_roll_joint',
        f'{prefix}_right_shoulder_yaw_joint', f'{prefix}_right_elbow_joint',
        f'{prefix}_right_wrist_roll_joint', f'{prefix}_right_wrist_pitch_joint',
        f'{prefix}_right_wrist_yaw_joint',
    ]
    l_arm_j = [
        f'{prefix}_left_shoulder_pitch_joint', f'{prefix}_left_shoulder_roll_joint',
        f'{prefix}_left_shoulder_yaw_joint', f'{prefix}_left_elbow_joint',
        f'{prefix}_left_wrist_roll_joint', f'{prefix}_left_wrist_pitch_joint',
        f'{prefix}_left_wrist_yaw_joint',
    ]
    r_grip_j = [f'{prefix}_right_hand_index_0_joint', f'{prefix}_right_hand_middle_0_joint']
    l_grip_j = [f'{prefix}_left_hand_index_0_joint', f'{prefix}_left_hand_middle_0_joint']
    gait_j = [] if wheeled else [
        f'{prefix}_left_hip_pitch_joint', f'{prefix}_left_knee_joint',
        f'{prefix}_right_hip_pitch_joint', f'{prefix}_right_knee_joint',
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
        'asset_xml': asset_lines,
        'rail_xml': [],
        'body_xml': body_lines,
        'actuator_xml': act_lines,
        'arms': {
            'right': {
                'ee_body': f'{prefix}_right_wrist_yaw_link',
                'ee_site': 'arm_r_ee_site',
                'joints': r_arm_j,
                'grip': r_grip_j,
                'neutral_q': [-0.35, -0.22, 0.0, 0.85, 0.0, 0.0, 0.0],
                'grip_open': 0.05,
                'grip_closed': 0.95,
                'weld_relpose': '0.12 -0.015 0 1 0 0 0',
            },
            'left': {
                'ee_body': f'{prefix}_left_wrist_yaw_link',
                'ee_site': 'arm_l_ee_site',
                'joints': l_arm_j,
                'grip': l_grip_j,
                'neutral_q': [-0.35, 0.22, 0.0, 0.85, 0.0, 0.0, 0.0],
                'grip_open': -0.05,
                'grip_closed': -0.95,
                'weld_relpose': '0.12 0.015 0 1 0 0 0',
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
) -> dict[str, Any] | None:
    """Build real Menagerie CAD robot XML metadata if meshes are present; else return None for fallback."""
    menagerie = find_menagerie_root()
    if menagerie is None:
        return None
    if morphology == 'fixed_arm':
        return _build_franka_panda(menagerie, spawn_xy, rail_span_x_m=rail_span_x_m)
    if morphology == 'mobile_manipulator':
        return _build_ur5e_mobile(menagerie, spawn_xy)
    if morphology == 'wheeled_humanoid':
        return _build_unitree_g1(menagerie, spawn_xy, wheeled=True)
    if morphology == 'legged_humanoid':
        return _build_unitree_g1(menagerie, spawn_xy, wheeled=False)
    return None
