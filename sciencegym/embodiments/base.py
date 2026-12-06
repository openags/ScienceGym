"""Heterogeneous robot embodiment contract for ScienceGym."""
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
        """Compute collision-free working stand XY in front of target bench."""
        tx, ty = float(target_xyz[0]), float(target_xyz[1])
        stand_y = min(ty - 0.56, -0.08)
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

    def mjcf_chassis_geoms(self) -> list[str]:
        """Visual geometry XML snippets representing this morphology inside MuJoCo."""
        r, g, b, a = self.spec.primary_rgba
        ar, ag, ab, aa = self.spec.accent_rgba
        c1 = f'{r:.2f} {g:.2f} {b:.2f} {a:.2f}'
        c2 = f'{ar:.2f} {ag:.2f} {ab:.2f} {aa:.2f}'
        m = self.spec.morphology
        if m == 'fixed_arm':
            return [
                f'<geom name="robot_pedestal" type="cylinder" pos="0 0 0.42" size="0.12 0.42" rgba="0.30 0.32 0.36 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_shoulder" type="box" pos="0 0 0.90" size="0.09 0.09 0.08" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'<geom name="robot_arm_link" type="capsule" fromto="0 0 0.94 0 0.22 1.12" size="0.045" rgba="{c2}" contype="0" conaffinity="0"/>',
            ]
        if m == 'mobile_manipulator':
            return [
                f'<geom name="robot_mobile_base" type="box" pos="0 0 0.16" size="0.24 0.28 0.14" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'<geom name="robot_wheel_fl" type="cylinder" pos="-0.22 0.18 0.06" quat="0.7071 0 0.7071 0" size="0.06 0.03" rgba="0.15 0.15 0.17 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_wheel_fr" type="cylinder" pos="0.22 0.18 0.06" quat="0.7071 0 0.7071 0" size="0.06 0.03" rgba="0.15 0.15 0.17 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_wheel_rl" type="cylinder" pos="-0.22 -0.18 0.06" quat="0.7071 0 0.7071 0" size="0.06 0.03" rgba="0.15 0.15 0.17 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_wheel_rr" type="cylinder" pos="0.22 -0.18 0.06" quat="0.7071 0 0.7071 0" size="0.06 0.03" rgba="0.15 0.15 0.17 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_column" type="cylinder" pos="0 0 0.56" size="0.08 0.28" rgba="0.32 0.34 0.38 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_arm_link" type="capsule" fromto="0 0 0.84 0 0.20 1.04" size="0.045" rgba="{c2}" contype="0" conaffinity="0"/>',
            ]
        if m == 'wheeled_humanoid':
            return [
                f'<geom name="robot_wheel_pod" type="cylinder" pos="0 0 0.12" size="0.26 0.10" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_lift_col" type="cylinder" pos="0 0 0.52" size="0.09 0.32" rgba="0.45 0.48 0.52 1" contype="0" conaffinity="0"/>',
                f'<geom name="robot_torso" type="box" pos="0 0 1.02" size="0.16 0.11 0.22" rgba="{c1}" contype="0" conaffinity="0"/>',
                f'<geom name="robot_head" type="sphere" pos="0 0.02 1.36" size="0.09" rgba="{c2}" contype="0" conaffinity="0"/>',
                f'<geom name="robot_arm_l" type="capsule" fromto="-0.20 0 1.14 -0.22 0.18 0.96" size="0.04" rgba="{c2}" contype="0" conaffinity="0"/>',
                f'<geom name="robot_arm_r" type="capsule" fromto="0.20 0 1.14 0.22 0.18 0.96" size="0.04" rgba="{c2}" contype="0" conaffinity="0"/>',
            ]
        # legged_humanoid (Unitree G1 silhouette)
        return [
            f'<geom name="robot_foot_l" type="box" pos="-0.10 0 0.025" size="0.05 0.11 0.025" rgba="0.18 0.18 0.20 1" contype="0" conaffinity="0"/>',
            f'<geom name="robot_foot_r" type="box" pos="0.10 0 0.025" size="0.05 0.11 0.025" rgba="0.18 0.18 0.20 1" contype="0" conaffinity="0"/>',
            f'<geom name="robot_leg_l" type="capsule" fromto="-0.10 0 0.06 -0.10 0 0.72" size="0.048" rgba="0.28 0.30 0.34 1" contype="0" conaffinity="0"/>',
            f'<geom name="robot_leg_r" type="capsule" fromto="0.10 0 0.06 0.10 0 0.72" size="0.048" rgba="0.28 0.30 0.34 1" contype="0" conaffinity="0"/>',
            f'<geom name="robot_pelvis" type="box" pos="0 0 0.76" size="0.13 0.09 0.06" rgba="{c1}" contype="0" conaffinity="0"/>',
            f'<geom name="robot_torso" type="box" pos="0 0 1.02" size="0.15 0.10 0.20" rgba="{c1}" contype="0" conaffinity="0"/>',
            f'<geom name="robot_head" type="sphere" pos="0 0.02 1.32" size="0.085" rgba="{c2}" contype="0" conaffinity="0"/>',
            f'<geom name="robot_arm_l" type="capsule" fromto="-0.19 0 1.12 -0.20 0.18 0.94" size="0.038" rgba="{c2}" contype="0" conaffinity="0"/>',
            f'<geom name="robot_arm_r" type="capsule" fromto="0.19 0 1.12 0.20 0.18 0.94" size="0.038" rgba="{c2}" contype="0" conaffinity="0"/>',
        ]
