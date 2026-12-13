"""Backend abstraction and runtime physics audit contract (anti-silent-config-drift)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.schema.lab_scene import LabSceneIR


@dataclass
class RuntimePhysicsAudit:
    """Live runtime verification queried directly from the active physics engine.

    Directly prevents silent material/friction fallback bugs (e.g., RoboDojo Issue #83)
    by asserting that active engine friction, timestep, and body parameters match LabSceneIR.
    """
    backend_name: str
    engine_version: str
    timestep_s: float
    checked_entities: int
    friction_mismatches: list[dict[str, Any]] = field(default_factory=list)
    robot_env_collision_count: int = 0
    max_robot_penetration_m: float = 0.0
    collision_events: list[dict[str, Any]] = field(default_factory=list)
    passed: bool = True
    notes: str = ''

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SimBackend(ABC):
    """Unified simulation interface implemented identically by MuJoCo, Isaac Sim, and Kinematic backends."""

    name: str = 'base'

    @abstractmethod
    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        ...

    @abstractmethod
    def reset(self) -> None:
        ...

    @abstractmethod
    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None, *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def move_ee(self, target_xyz: tuple[float, float, float], *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def attach_object(self, object_id: str, *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float], *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def set_device_lid(self, device_id: str, open_fraction: float, *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def step_physics(self, duration_s: float) -> None:
        ...

    @abstractmethod
    def get_sim_time_s(self) -> float:
        ...

    @abstractmethod
    def get_robot_state(self, *, robot_id: str | None = None) -> dict[str, Any]:
        ...

    @abstractmethod
    def get_object_position(self, object_id: str) -> tuple[float, float, float]:
        ...

    @abstractmethod
    def get_device_lid_angle(self, device_id: str) -> float:
        ...

    @abstractmethod
    def render_camera(self, camera_id: str) -> np.ndarray | None:
        ...

    @abstractmethod
    def audit_runtime_physics(self) -> RuntimePhysicsAudit:
        ...

    def close(self) -> None:
        pass
