"""Catalog of heterogeneous robot embodiments supported across all ScienceGym tasks."""
from __future__ import annotations

from sciencegym.embodiments.base import BaseEmbodiment, EmbodimentSpec

EMBODIMENT_CATALOG: dict[str, EmbodimentSpec] = {
    'fixed_arm': EmbodimentSpec(
        embodiment_id='fixed_arm',
        display_name='Fixed-Base Articulated Arm (Franka Panda / Piper Class)',
        morphology='fixed_arm',
        can_navigate=False,
        navigation_speed_mps=0.0,
        manip_speed_mps=0.60,
        reach_radius_m=0.95,
        work_height_min_m=0.65,
        work_height_max_m=1.45,
        num_arms=1,
        max_payload_kg=3.0,
        base_radius_m=0.14,
        torso_height_m=0.90,
        primary_rgba=(0.88, 0.89, 0.92, 1.0),
        accent_rgba=(0.18, 0.45, 0.78, 1.0),
    ),
    'fixed_arm_rail': EmbodimentSpec(
        embodiment_id='fixed_arm_rail',
        display_name='Linear-Rail Mounted Arm (Multi-Bench Gantry Class)',
        morphology='fixed_arm',
        can_navigate=False,
        navigation_speed_mps=0.90,
        manip_speed_mps=0.60,
        reach_radius_m=0.95,
        work_height_min_m=0.65,
        work_height_max_m=1.45,
        num_arms=1,
        max_payload_kg=4.0,
        base_radius_m=0.16,
        rail_span_x_m=6.0,
        torso_height_m=0.92,
        primary_rgba=(0.78, 0.82, 0.88, 1.0),
        accent_rgba=(0.16, 0.58, 0.54, 1.0),
    ),
    'mobile_manipulator': EmbodimentSpec(
        embodiment_id='mobile_manipulator',
        display_name='Mobile Manipulator (Omnidirectional Base + Arm)',
        morphology='mobile_manipulator',
        can_navigate=True,
        navigation_speed_mps=0.80,
        manip_speed_mps=0.52,
        reach_radius_m=0.92,
        work_height_min_m=0.55,
        work_height_max_m=1.40,
        num_arms=1,
        max_payload_kg=5.0,
        base_radius_m=0.28,
        torso_height_m=0.95,
        primary_rgba=(0.24, 0.48, 0.68, 1.0),
        accent_rgba=(0.90, 0.56, 0.18, 1.0),
    ),
    'wheeled_humanoid': EmbodimentSpec(
        embodiment_id='wheeled_humanoid',
        display_name='Wheeled Dual-Arm Humanoid (Galaxea / Wheeled G1 Class)',
        morphology='wheeled_humanoid',
        can_navigate=True,
        navigation_speed_mps=1.00,
        manip_speed_mps=0.58,
        reach_radius_m=0.96,
        work_height_min_m=0.50,
        work_height_max_m=1.65,
        num_arms=2,
        max_payload_kg=8.0,
        base_radius_m=0.28,
        torso_height_m=1.22,
        primary_rgba=(0.20, 0.54, 0.46, 1.0),
        accent_rgba=(0.92, 0.72, 0.22, 1.0),
    ),
    'legged_humanoid': EmbodimentSpec(
        embodiment_id='legged_humanoid',
        display_name='Legged Bipedal Humanoid (Unitree G1 29DoF + Dual Dex3-1)',
        morphology='legged_humanoid',
        can_navigate=True,
        navigation_speed_mps=0.45,
        manip_speed_mps=0.48,
        reach_radius_m=0.90,
        work_height_min_m=0.55,
        work_height_max_m=1.55,
        num_arms=2,
        max_payload_kg=4.0,
        base_radius_m=0.22,
        torso_height_m=1.20,
        primary_rgba=(0.18, 0.22, 0.28, 1.0),
        accent_rgba=(0.86, 0.26, 0.24, 1.0),
    ),
}


def list_embodiments() -> list[str]:
    return sorted(EMBODIMENT_CATALOG)


def get_embodiment_spec(embodiment_id: str) -> EmbodimentSpec:
    if embodiment_id not in EMBODIMENT_CATALOG:
        raise KeyError(f'Unknown embodiment={embodiment_id!r}. Valid: {list_embodiments()}')
    return EMBODIMENT_CATALOG[embodiment_id]


def create_embodiment(embodiment_id: str) -> BaseEmbodiment:
    return BaseEmbodiment(get_embodiment_spec(embodiment_id))
