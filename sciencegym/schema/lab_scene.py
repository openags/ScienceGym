"""Backend-agnostic laboratory scene Intermediate Representation (LabSceneIR).

A single LabSceneIR compiles identically to MuJoCo MJCF and Isaac Sim OpenUSD,
guaranteeing parity across both simulation backends and explicit runtime physics
material parameters for anti-silent-drift auditing.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class BenchIR:
    bench_id: str
    position_m: tuple[float, float, float]
    size_m: tuple[float, float, float]  # full width (x), depth (y), height (z)
    color_rgba: tuple[float, float, float, float] = (0.76, 0.78, 0.80, 1.0)
    friction: float = 0.75


@dataclass
class DeviceIR:
    device_id: str
    device_type: str
    bench_id: str
    position_m: tuple[float, float, float]  # center on bench top
    size_m: tuple[float, float, float]
    color_rgba: tuple[float, float, float, float]
    has_lid: bool = True
    lid_open_angle_rad: float = 1.25
    port_local_offset_m: tuple[float, float, float] | None = (0.0, 0.0, 0.06)
    button_labels: list[str] = field(default_factory=list)
    friction: float = 0.80
    real_dimensions_m: tuple[float, float, float] | None = None
    scale_factors_xyz: tuple[float, float, float] = (1.0, 1.0, 1.0)
    door_actuation_mode: str = 'assisted_handle_tracking'


@dataclass
class DynamicObjectIR:
    object_id: str
    name: str
    kind: str  # 'specimen' | 'tool'
    position_m: tuple[float, float, float]
    size_m: tuple[float, float, float]
    mass_kg: float
    color_rgba: tuple[float, float, float, float]
    friction: float = 0.85
    labware_variant: str | None = None


@dataclass
class CameraIR:
    camera_id: str
    position_m: tuple[float, float, float]
    lookat_m: tuple[float, float, float]
    width: int = 320
    height: int = 240
    fov_deg: float = 55.0


@dataclass
class RobotPlacementIR:
    """Explicit placement and role of one robot instance inside a LabSceneIR."""
    robot_id: str
    embodiment_id: str
    role: str = 'mobile_generalist'  # 'mobile_generalist' | 'fixed_workcell' | 'flexible_courier'
    spawn_xy: tuple[float, float] = (0.0, -0.20)
    spawn_yaw_rad: float = 1.5707963267948966  # +pi/2 faces +Y (front aisle -> bench); -pi/2 faces -Y (rear workcell -> bench)
    assigned_stations: list[str] = field(default_factory=list)
    mount_mode: str = 'floor'  # 'floor' | 'rear_pedestal'


@dataclass
class LabSceneIR:
    """Complete backend-agnostic laboratory scene compiled to MJCF and USD."""
    scene_id: str
    room_size_m: tuple[float, float, float] = (6.0, 5.0, 3.0)
    physics_timestep_s: float = 0.004  # 250 Hz pragmatic lab fidelity
    floor_friction: float = 0.90
    robot_spawn_xy: tuple[float, float] = (0.0, -0.75)
    robot_spawn_yaw_rad: float = 1.5707963267948966  # facing +Y toward primary bench
    benches: list[BenchIR] = field(default_factory=list)
    devices: list[DeviceIR] = field(default_factory=list)
    objects: list[DynamicObjectIR] = field(default_factory=list)
    cameras: list[CameraIR] = field(default_factory=list)
    expected_friction_by_entity: dict[str, float] = field(default_factory=dict)
    deployment_mode: str = 'single_robot'  # 'single_robot' | 'all_mobile' | 'hybrid_workcell'
    robots: list[RobotPlacementIR] = field(default_factory=list)
    handoff_zones: dict[str, tuple[float, float, float]] = field(default_factory=dict)

    def robot_map(self) -> dict[str, RobotPlacementIR]:
        return {r.robot_id: r for r in self.robots}

    def bench_map(self) -> dict[str, BenchIR]:
        return {b.bench_id: b for b in self.benches}

    def device_map(self) -> dict[str, DeviceIR]:
        return {d.device_id: d for d in self.devices}

    def object_map(self) -> dict[str, DynamicObjectIR]:
        return {o.object_id: o for o in self.objects}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
