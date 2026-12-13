"""Heterogeneous robot embodiment contract with real articulated multi-joint MJCF generators."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class EmbodimentSpec:
    """Physical capability specification of a robot morphology."""
    embodiment_id: str
    display_name: str
    morphology: str  # 'fixed_arm' | 'mobile_manipulator' | 'wheeled_humanoid' | 'legged_humanoid'
    can_navigate: bool
    navigation_speed_mps: float
    manip_speed_mps: float
    reach_radius_m: float
    work_height_min_m: float
    work_height_max_m: float
    num_arms: int
    max_payload_kg: float
    base_radius_m: float
    grasp_mode: str = 'assisted_attachment'  # 'assisted_attachment' | 'contact_friction'
    rail_span_x_m: float = 0.0  # > 0 for fixed_arm_rail linear gantry
    torso_height_m: float = 1.05
    primary_rgba: tuple[float, float, float, float] = (0.20, 0.42, 0.72, 1.0)
    accent_rgba: tuple[float, float, float, float] = (0.90, 0.60, 0.16, 1.0)
    action_dim_low_level: int = 8  # dx, dy, dz, dyaw, ee_dx, ee_dy, ee_dz, grip

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rgba_str(rgba: tuple[float, float, float, float]) -> str:
    return ' '.join(f'{c:.3f}' for c in rgba)


def _arm_chain_xml(
    prefix: str,
    shoulder_pos: tuple[float, float, float],
    upper_len: float,
    fore_len: float,
    wrist_len: float,
    primary_rgba: str,
    accent_rgba: str,
    *,
    three_finger: bool = False,
) -> tuple[list[str], list[str], list[str]]:
    """Build a real 6-DoF articulated manipulator arm + actuated gripper in MuJoCo XML.

    Returns (body_lines, actuator_lines, ik_joint_names).
    Zero-pose points forward (+Y) and slightly downward toward laboratory workbenches.
    """
    sx, sy, sz = shoulder_pos
    j1 = f'{prefix}_j1_pan'
    j2 = f'{prefix}_j2_lift'
    j3 = f'{prefix}_j3_elbow'
    j4 = f'{prefix}_j4_wrist_p'
    j5 = f'{prefix}_j5_wrist_r'
    g_l = f'{prefix}_grip_l'
    g_r = f'{prefix}_grip_r'
    ee_body = f'{prefix}_ee'
    ee_site = f'{prefix}_ee_site'

    body = [
        f'      <body name="{prefix}_shoulder" pos="{sx:.4f} {sy:.4f} {sz:.4f}">',
        f'        <joint name="{j1}" type="hinge" axis="0 0 1" range="-2.6 2.6" damping="1.0" armature="0.15"/>',
        f'        <geom name="{prefix}_sh_housing" type="cylinder" size="0.052 0.045" rgba="{primary_rgba}" mass="0.6" contype="0" conaffinity="0"/>',
        f'        <body name="{prefix}_upper_arm" pos="0 0 0.02">',
        f'          <joint name="{j2}" type="hinge" axis="1 0 0" range="-2.1 2.1" damping="1.0" armature="0.15"/>',
        f'          <geom name="{prefix}_upper_link" type="capsule" fromto="0 0 0 0 {upper_len:.4f} 0" size="0.036" rgba="{accent_rgba}" mass="0.8" contype="0" conaffinity="0"/>',
        f'          <geom name="{prefix}_elbow_cap" type="sphere" pos="0 {upper_len:.4f} 0" size="0.044" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
        f'          <body name="{prefix}_forearm" pos="0 {upper_len:.4f} 0">',
        f'            <joint name="{j3}" type="hinge" axis="1 0 0" range="-2.5 2.5" damping="0.8" armature="0.12"/>',
        f'            <geom name="{prefix}_fore_link" type="capsule" fromto="0 0 0 0 {fore_len:.4f} 0" size="0.030" rgba="{primary_rgba}" mass="0.6" contype="0" conaffinity="0"/>',
        f'            <body name="{prefix}_wrist" pos="0 {fore_len:.4f} 0">',
        f'              <joint name="{j4}" type="hinge" axis="1 0 0" range="-2.2 2.2" damping="0.6" armature="0.10"/>',
        f'              <geom name="{prefix}_wrist_hub" type="cylinder" quat="0.7071 0.7071 0 0" size="0.028 0.030" rgba="0.26 0.28 0.32 1" mass="0.25" contype="0" conaffinity="0"/>',
        f'              <body name="{ee_body}" pos="0 {wrist_len:.4f} 0">',
        f'                <joint name="{j5}" type="hinge" axis="0 1 0" range="-2.8 2.8" damping="0.5" armature="0.10"/>',
        f'                <geom name="{prefix}_palm" type="box" pos="0 0.012 0" size="0.034 0.022 0.016" rgba="0.18 0.20 0.24 1" mass="0.25" contype="0" conaffinity="0"/>',
        f'                <site name="{ee_site}" pos="0 0.045 -0.020" size="0.010" rgba="0.95 0.30 0.20 0.0"/>',
        f'                <camera name="{prefix}_wrist_cam" pos="0 -0.02 0.065" xyaxes="1 0 0 0 0.6402 0.7682" fovy="64"/>',
        f'                <body name="{prefix}_finger_l" pos="-0.026 0.032 -0.016">',
        f'                  <joint name="{g_l}" type="slide" axis="1 0 0" range="-0.022 0.018" damping="2.0" armature="0.08"/>',
        f'                  <geom name="{prefix}_fl_g" type="box" size="0.007 0.016 0.026" rgba="{accent_rgba}" mass="0.05" contype="0" conaffinity="0"/>',
        '                </body>',
        f'                <body name="{prefix}_finger_r" pos="0.026 0.032 -0.016">',
        f'                  <joint name="{g_r}" type="slide" axis="-1 0 0" range="-0.022 0.018" damping="2.0" armature="0.08"/>',
        f'                  <geom name="{prefix}_fr_g" type="box" size="0.007 0.016 0.026" rgba="{accent_rgba}" mass="0.05" contype="0" conaffinity="0"/>',
        '                </body>',
    ]
    if three_finger:
        body.extend([
            f'                <geom name="{prefix}_thumb_g" type="box" pos="0 0.044 -0.014" size="0.008 0.012 0.022" rgba="0.88 0.28 0.24 1" contype="0" conaffinity="0"/>',
        ])
    body.extend([
        '              </body>',
        '            </body>',
        '          </body>',
        '        </body>',
        '      </body>',
    ])

    acts = [
        f'    <position name="act_{j1}" joint="{j1}" kp="260" kv="26" ctrlrange="-2.6 2.6" forcerange="-65 65"/>',
        f'    <position name="act_{j2}" joint="{j2}" kp="300" kv="28" ctrlrange="-2.1 2.1" forcerange="-75 75"/>',
        f'    <position name="act_{j3}" joint="{j3}" kp="260" kv="26" ctrlrange="-2.5 2.5" forcerange="-65 65"/>',
        f'    <position name="act_{j4}" joint="{j4}" kp="200" kv="20" ctrlrange="-2.2 2.2" forcerange="-50 50"/>',
        f'    <position name="act_{j5}" joint="{j5}" kp="160" kv="16" ctrlrange="-2.8 2.8" forcerange="-40 40"/>',
        f'    <position name="act_{g_l}" joint="{g_l}" kp="35" kv="6" ctrlrange="-0.022 0.018" forcerange="-15 15"/>',
        f'    <position name="act_{g_r}" joint="{g_r}" kp="35" kv="6" ctrlrange="-0.022 0.018" forcerange="-15 15"/>',
    ]
    ik_joints = [j1, j2, j3, j4, j5]
    return body, acts, ik_joints


class BaseEmbodiment:
    """Runtime embodiment wrapper enforcing morphology-specific reach, mobility, and payload bounds."""

    def __init__(self, spec: EmbodimentSpec):
        self.spec = spec
        self.spawn_xy: tuple[float, float] = (0.0, 0.0)

    def bind_spawn(self, spawn_xy: tuple[float, float]) -> None:
        self.spawn_xy = (float(spawn_xy[0]), float(spawn_xy[1]))

    def can_move_base_to(self, target_xy: tuple[float, float]) -> tuple[bool, str]:
        dx = float(target_xy[0]) - self.spawn_xy[0]
        dy = float(target_xy[1]) - self.spawn_xy[1]
        if self.spec.can_navigate:
            return True, 'ok'
        if self.spec.rail_span_x_m > 0.0 and abs(float(target_xy[0])) <= self.spec.rail_span_x_m * 0.5 and abs(dy) <= 0.12:
            return True, 'linear_rail'
        dist = math.hypot(dx, dy)
        if dist <= 0.05:
            return True, 'stationary'
        return False, (
            f'Embodiment {self.spec.embodiment_id!r} ({self.spec.morphology}) is fixed-base '
            f'and cannot navigate {dist:.2f} m to {target_xy}'
        )

    def can_reach(self, base_xy: tuple[float, float], target_xyz: tuple[float, float, float]) -> tuple[bool, str]:
        horiz = math.hypot(float(target_xyz[0]) - float(base_xy[0]), float(target_xyz[1]) - float(base_xy[1]))
        z = float(target_xyz[2])
        if horiz > self.spec.reach_radius_m + 1e-6:
            return False, (
                f'Target horizontal distance {horiz:.3f} m exceeds {self.spec.embodiment_id!r} '
                f'reach radius {self.spec.reach_radius_m:.3f} m'
            )
        if not (self.spec.work_height_min_m <= z <= self.spec.work_height_max_m):
            return False, (
                f'Target height {z:.3f} m outside {self.spec.embodiment_id!r} '
                f'work envelope [{self.spec.work_height_min_m:.2f}, {self.spec.work_height_max_m:.2f}] m'
            )
        return True, 'ok'

    def can_lift(self, mass_kg: float) -> tuple[bool, str]:
        if mass_kg <= self.spec.max_payload_kg + 1e-9:
            return True, 'ok'
        return False, f'Mass {mass_kg:.2f} kg exceeds {self.spec.embodiment_id!r} payload limit {self.spec.max_payload_kg:.2f} kg'

    def desired_base_xy_for_target(
        self,
        current_base_xy: tuple[float, float],
        target_xyz: tuple[float, float, float],
    ) -> tuple[float, float]:
        """Compute collision-free working stand XY cleanly back from the target bench front."""
        tx, ty = float(target_xyz[0]), float(target_xyz[1])
        stand_y = min(ty - (0.37 + self.spec.base_radius_m + 0.11), -0.18)
        if self.spec.rail_span_x_m > 0.0 and not self.spec.can_navigate:
            clamped_x = max(-self.spec.rail_span_x_m * 0.5, min(self.spec.rail_span_x_m * 0.5, tx))
            return (clamped_x, self.spawn_xy[1])
        return (tx, stand_y)

    def navigation_duration_s(self, start_xy: tuple[float, float], end_xy: tuple[float, float]) -> float:
        dist = math.hypot(end_xy[0] - start_xy[0], end_xy[1] - start_xy[1])
        if dist < 1e-4:
            return 0.0
        speed = max(0.15, self.spec.navigation_speed_mps)
        return dist / speed

    def build_articulated_mjcf(
        self,
        spawn_xy: tuple[float, float],
        *,
        prefer_real_cad: bool = True,
        robot_id: str | None = None,
        spawn_yaw_rad: float = math.pi * 0.5,
        primary: bool = True,
    ) -> dict[str, Any]:
        """Generate a real articulated multi-joint robot body + actuators + IK metadata for MuJoCo.

        Uses official high-detail MuJoCo Menagerie CAD robot models (Franka Emika Panda,
        UR5e + Robotiq 2F-85, Unitree G1 + Dual Dex3-1) whenever installed, falling back cleanly
        to procedural articulated chains on minimal CI environments.
        """
        if prefer_real_cad:
            from sciencegym.embodiments.real_robots import build_real_cad_robot_mjcf

            cad = build_real_cad_robot_mjcf(
                self.spec.morphology,
                spawn_xy,
                rail_span_x_m=self.spec.rail_span_x_m,
                robot_id=robot_id,
                spawn_yaw_rad=spawn_yaw_rad,
                primary=primary,
            )
            if cad is not None:
                return cad
        sx, sy = spawn_xy
        inst = '' if robot_id is None else f'{robot_id}_'
        base_name = 'robot_base' if robot_id is None else f'robot_base_{robot_id}'
        cam_p = '' if primary else inst
        delta_yaw = float(spawn_yaw_rad) - (math.pi * 0.5)
        qattr = '' if abs(delta_yaw) < 1e-6 else f' quat="{math.cos(delta_yaw * 0.5):.6f} 0 0 {math.sin(delta_yaw * 0.5):.6f}"'
        c1 = _rgba_str(self.spec.primary_rgba)
        c2 = _rgba_str(self.spec.accent_rgba)
        m = self.spec.morphology
        body_lines: list[str] = []
        act_lines: list[str] = []
        arm_specs: dict[str, dict[str, Any]] = {}
        gait_joints: list[str] = []
        rail_xml: list[str] = []
        col_geoms: list[str] = []

        if self.spec.rail_span_x_m > 0.0 and not self.spec.can_navigate:
            half = self.spec.rail_span_x_m * 0.5
            rail_xml = [
                f'    <geom name="{inst}linear_gantry_rail" type="box" pos="0 {sy:.4f} 0.04" '
                f'size="{half:.3f} 0.08 0.04" rgba="0.34 0.37 0.42 1" contype="0" conaffinity="0"/>',
            ]

        body_lines.append(f'    <body name="{base_name}" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0"{qattr}>')

        if m == 'fixed_arm':
            body_lines.extend([
                f'      <geom name="{inst}robot_base_plate" type="cylinder" pos="0 0 0.03" size="0.14 0.03" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_pedestal" type="cylinder" pos="0 0 0.42" size="0.095 0.39" rgba="0.30 0.33 0.38 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_turret" type="cylinder" pos="0 0 0.84" size="0.095 0.045" rgba="{c1}" contype="0" conaffinity="0"/>',
            ])
            b_arm, a_arm, j_arm = _arm_chain_xml(f'{inst}arm_r', (0.0, 0.0, 0.90), 0.36, 0.34, 0.09, c1, c2)
            body_lines.extend(b_arm)
            act_lines.extend(a_arm)
            arm_specs['right'] = {'ee_body': f'{inst}arm_r_ee', 'ee_site': f'{inst}arm_r_ee_site', 'joints': j_arm, 'grip': [f'{inst}arm_r_grip_l', f'{inst}arm_r_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            body_lines.append(f'      <camera name="{cam_p}robot_head_cam" pos="0 -0.10 1.44" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_ext_cam" pos="0.52 -0.72 1.48" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.76" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>')

        elif m == 'mobile_manipulator':
            body_lines.extend([
                f'      <geom name="{inst}robot_chassis" type="box" pos="0 0 0.16" size="0.24 0.28 0.11" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_bumper" type="box" pos="0 0 0.08" size="0.26 0.30 0.03" rgba="0.16 0.18 0.20 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_wheel_fl" type="cylinder" pos="-0.23 0.18 0.065" quat="0.7071 0 0.7071 0" size="0.065 0.03" rgba="0.12 0.12 0.14 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_wheel_fr" type="cylinder" pos="0.23 0.18 0.065" quat="0.7071 0 0.7071 0" size="0.065 0.03" rgba="0.12 0.12 0.14 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_wheel_rl" type="cylinder" pos="-0.23 -0.18 0.065" quat="0.7071 0 0.7071 0" size="0.065 0.03" rgba="0.12 0.12 0.14 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_wheel_rr" type="cylinder" pos="0.23 -0.18 0.065" quat="0.7071 0 0.7071 0" size="0.065 0.03" rgba="0.12 0.12 0.14 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_column" type="cylinder" pos="0 -0.04 0.56" size="0.075 0.30" rgba="0.34 0.36 0.40 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_lidar" type="cylinder" pos="0 0.22 0.30" size="0.04 0.035" rgba="0.10 0.10 0.12 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_mast_head" type="box" pos="0 -0.06 1.24" size="0.07 0.06 0.045" rgba="0.20 0.22 0.26 1" contype="0" conaffinity="0"/>',
            ])
            b_arm, a_arm, j_arm = _arm_chain_xml(f'{inst}arm_r', (0.0, 0.02, 0.90), 0.36, 0.34, 0.09, c1, c2)
            body_lines.extend(b_arm)
            act_lines.extend(a_arm)
            arm_specs['right'] = {'ee_body': f'{inst}arm_r_ee', 'ee_site': f'{inst}arm_r_ee_site', 'joints': j_arm, 'grip': [f'{inst}arm_r_grip_l', f'{inst}arm_r_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            body_lines.append(f'      <camera name="{cam_p}robot_head_cam" pos="0 0.06 1.38" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_ext_cam" pos="0.52 -0.72 1.52" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.78" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>')

        elif m == 'wheeled_humanoid':
            body_lines.extend([
                f'      <geom name="{inst}robot_wheel_pod" type="cylinder" pos="0 0 0.11" size="0.27 0.09" rgba="0.20 0.22 0.26 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_ring_accent" type="cylinder" pos="0 0 0.205" size="0.25 0.012" rgba="0.18 0.72 0.62 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_lift_col" type="cylinder" pos="0 0 0.52" size="0.085 0.32" rgba="0.44 0.47 0.52 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_torso" type="box" pos="0 0 1.04" size="0.165 0.11 0.22" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_chest_panel" type="box" pos="0 0.112 1.06" size="0.10 0.008 0.11" rgba="0.14 0.18 0.22 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_neck" type="cylinder" pos="0 0 1.29" size="0.038 0.04" rgba="0.30 0.32 0.36 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_head" type="box" pos="0 0.01 1.39" size="0.085 0.09 0.075" rgba="{c2}" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_visor" type="box" pos="0 0.102 1.40" size="0.072 0.006 0.032" rgba="0.08 0.12 0.18 1" contype="0" conaffinity="0"/>',
            ])
            br, ar, jr = _arm_chain_xml(f'{inst}arm_r', (0.21, 0.02, 1.15), 0.34, 0.32, 0.09, c1, c2)
            bl, al, jl = _arm_chain_xml(f'{inst}arm_l', (-0.21, 0.02, 1.15), 0.34, 0.32, 0.09, c1, c2)
            body_lines.extend(br)
            body_lines.extend(bl)
            act_lines.extend(ar)
            act_lines.extend(al)
            arm_specs['right'] = {'ee_body': f'{inst}arm_r_ee', 'ee_site': f'{inst}arm_r_ee_site', 'joints': jr, 'grip': [f'{inst}arm_r_grip_l', f'{inst}arm_r_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            arm_specs['left'] = {'ee_body': f'{inst}arm_l_ee', 'ee_site': f'{inst}arm_l_ee_site', 'joints': jl, 'grip': [f'{inst}arm_l_grip_l', f'{inst}arm_l_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            body_lines.append(f'      <camera name="{cam_p}robot_head_cam" pos="0 0.14 1.42" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_ext_cam" pos="0.56 -0.76 1.58" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.82" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>')

        else:
            body_lines.extend([
                f'      <geom name="{inst}robot_pelvis" type="box" pos="0 0 0.78" size="0.13 0.09 0.065" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'      <body name="{inst}leg_l_thigh" pos="-0.10 0 0.74">',
                f'        <joint name="{inst}leg_l_hip" type="hinge" axis="1 0 0" range="-0.6 0.6" damping="5.0" armature="0.18"/>',
                f'        <geom name="{inst}g_l_thigh" type="capsule" fromto="0 0 0 0 0 -0.34" size="0.052" rgba="0.26 0.28 0.32 1" mass="1.0" contype="0" conaffinity="0"/>',
                f'        <body name="{inst}leg_l_shin" pos="0 0 -0.34">',
                f'          <joint name="{inst}leg_l_knee" type="hinge" axis="1 0 0" range="-0.1 0.9" damping="4.0" armature="0.15"/>',
                f'          <geom name="{inst}g_l_shin" type="capsule" fromto="0 0 0 0 0 -0.34" size="0.044" rgba="0.22 0.24 0.28 1" mass="0.8" contype="0" conaffinity="0"/>',
                f'          <geom name="{inst}g_l_foot" type="box" pos="0 0.03 -0.365" size="0.048 0.105 0.025" rgba="0.14 0.15 0.17 1" contype="0" conaffinity="0"/>',
                '        </body>',
                '      </body>',
                f'      <body name="{inst}leg_r_thigh" pos="0.10 0 0.74">',
                f'        <joint name="{inst}leg_r_hip" type="hinge" axis="1 0 0" range="-0.6 0.6" damping="5.0" armature="0.18"/>',
                f'        <geom name="{inst}g_r_thigh" type="capsule" fromto="0 0 0 0 0 -0.34" size="0.052" rgba="0.26 0.28 0.32 1" mass="1.0" contype="0" conaffinity="0"/>',
                f'        <body name="{inst}leg_r_shin" pos="0 0 -0.34">',
                f'          <joint name="{inst}leg_r_knee" type="hinge" axis="1 0 0" range="-0.1 0.9" damping="4.0" armature="0.15"/>',
                f'          <geom name="{inst}g_r_shin" type="capsule" fromto="0 0 0 0 0 -0.34" size="0.044" rgba="0.22 0.24 0.28 1" mass="0.8" contype="0" conaffinity="0"/>',
                f'          <geom name="{inst}g_r_foot" type="box" pos="0 0.03 -0.365" size="0.048 0.105 0.025" rgba="0.14 0.15 0.17 1" contype="0" conaffinity="0"/>',
                '        </body>',
                '      </body>',
                f'      <geom name="{inst}robot_torso" type="box" pos="0 0 1.03" size="0.15 0.10 0.19" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_chest_trim" type="box" pos="0 0.102 1.07" size="0.11 0.008 0.05" rgba="{c2}" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_neck" type="cylinder" pos="0 0 1.25" size="0.036 0.035" rgba="0.24 0.26 0.30 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_head" type="box" pos="0 0.01 1.35" size="0.08 0.085 0.075" rgba="0.16 0.18 0.22 1" contype="0" conaffinity="0"/>',
                f'      <geom name="{inst}robot_visor" type="box" pos="0 0.097 1.36" size="0.068 0.006 0.026" rgba="{c2}" contype="0" conaffinity="0"/>',
            ])
            act_lines.extend([
                f'    <position name="act_{inst}leg_l_hip" joint="{inst}leg_l_hip" kp="180" kv="20" ctrlrange="-0.6 0.6"/>',
                f'    <position name="act_{inst}leg_l_knee" joint="{inst}leg_l_knee" kp="180" kv="20" ctrlrange="-0.1 0.9"/>',
                f'    <position name="act_{inst}leg_r_hip" joint="{inst}leg_r_hip" kp="180" kv="20" ctrlrange="-0.6 0.6"/>',
                f'    <position name="act_{inst}leg_r_knee" joint="{inst}leg_r_knee" kp="180" kv="20" ctrlrange="-0.1 0.9"/>',
            ])
            gait_joints = [f'{inst}leg_l_hip', f'{inst}leg_l_knee', f'{inst}leg_r_hip', f'{inst}leg_r_knee']
            br, ar, jr = _arm_chain_xml(f'{inst}arm_r', (0.195, 0.02, 1.13), 0.33, 0.31, 0.09, c1, c2, three_finger=True)
            bl, al, jl = _arm_chain_xml(f'{inst}arm_l', (-0.195, 0.02, 1.13), 0.33, 0.31, 0.09, c1, c2, three_finger=True)
            body_lines.extend(br)
            body_lines.extend(bl)
            act_lines.extend(ar)
            act_lines.extend(al)
            arm_specs['right'] = {'ee_body': f'{inst}arm_r_ee', 'ee_site': f'{inst}arm_r_ee_site', 'joints': jr, 'grip': [f'{inst}arm_r_grip_l', f'{inst}arm_r_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            arm_specs['left'] = {'ee_body': f'{inst}arm_l_ee', 'ee_site': f'{inst}arm_l_ee_site', 'joints': jl, 'grip': [f'{inst}arm_l_grip_l', f'{inst}arm_l_grip_r'], 'grasp_mode': ('z-', 0.045, -0.020)}
            body_lines.append(f'      <camera name="{cam_p}robot_head_cam" pos="0 0.13 1.39" xyaxes="1 0 0 0 0.7259 0.6878" fovy="60"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_ext_cam" pos="0.56 -0.76 1.56" xyaxes="0.9240 0.3824 0.0 -0.1649 0.3985 0.9022" fovy="54"/>')
            body_lines.append(f'      <camera name="{cam_p}robot_agentview_cam" pos="0.0 1.05 1.80" xyaxes="-1 0 0 0 -0.7834 0.6216" fovy="54"/>')

        body_lines.append('    </body>')
        return {
            'base_body': base_name,
            'spawn_yaw_rad': float(spawn_yaw_rad),
            'rail_xml': rail_xml,
            'body_xml': body_lines,
            'actuator_xml': act_lines,
            'col_geoms': col_geoms,
            'arms': arm_specs,
            'gait_joints': gait_joints,
        }
