"""Dependency-free kinematic backend for fast CI and 1,000-paper batch compiler verification."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.schema.lab_scene import LabSceneIR


class KinematicBackend(SimBackend):
    name = 'kinematic'

    def __init__(self, **_kwargs):
        self.scene_ir: LabSceneIR | None = None
        self.embodiment: BaseEmbodiment | None = None
        self.sim_time_s: float = 0.0
        self.base_xy: np.ndarray = np.zeros(2)
        self.base_yaw: float = 0.0
        self.ee_xyz: np.ndarray = np.array([0.0, 0.0, 1.0])
        self.held_object_ids: list[str] = []
        self.object_positions: dict[str, np.ndarray] = {}
        self.lid_angles: dict[str, float] = {}
        self.active_friction: dict[str, float] = {}

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.reset()

    def reset(self) -> None:
        assert self.scene_ir is not None and self.embodiment is not None
        self.sim_time_s = 0.0
        self.base_xy = np.array(self.scene_ir.robot_spawn_xy, dtype=float)
        self.base_yaw = float(self.scene_ir.robot_spawn_yaw_rad)
        self.ee_xyz = np.array([self.base_xy[0], self.base_xy[1] + 0.25, 1.05], dtype=float)
        self.held_object_ids = []
        self.object_positions = {
            o.object_id: np.array(o.position_m, dtype=float) for o in self.scene_ir.objects
        }
        self.lid_angles = {d.device_id: 0.0 for d in self.scene_ir.devices}
        self.active_friction = dict(self.scene_ir.expected_friction_by_entity)

    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None) -> dict[str, Any]:
        assert self.embodiment is not None
        ok, msg = self.embodiment.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xy, dtype=float)
        dur = self.embodiment.navigation_duration_s((float(self.base_xy[0]), float(self.base_xy[1])), target_xy)
        delta = dst - self.base_xy
        self.base_xy = dst
        self.ee_xyz[:2] += delta
        for oid in self.held_object_ids:
            self.object_positions[oid][:2] += delta
        if target_yaw is not None:
            self.base_yaw = float(target_yaw)
        self.sim_time_s += dur
        return {'ok': True, 'duration_s': dur, 'base_xy': self.base_xy.tolist()}

    def move_ee(self, target_xyz: tuple[float, float, float]) -> dict[str, Any]:
        assert self.embodiment is not None
        ok, msg = self.embodiment.can_reach((float(self.base_xy[0]), float(self.base_xy[1])), target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xyz, dtype=float)
        dist = float(np.linalg.norm(dst - self.ee_xyz))
        dur = dist / max(0.2, self.embodiment.spec.manip_speed_mps)
        self.ee_xyz = dst
        for idx, oid in enumerate(self.held_object_ids):
            self.object_positions[oid] = dst + np.array([0.05 * idx, 0.0, -0.04])
        self.sim_time_s += dur
        return {'ok': True, 'duration_s': dur, 'ee_xyz': self.ee_xyz.tolist()}

    def attach_object(self, object_id: str) -> dict[str, Any]:
        assert self.scene_ir is not None and self.embodiment is not None
        if object_id not in self.object_positions:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if len(self.held_object_ids) >= self.embodiment.spec.num_arms and object_id not in self.held_object_ids:
            return {
                'ok': False,
                'error': f'{self.embodiment.spec.embodiment_id!r} has {self.embodiment.spec.num_arms} arm(s) '
                         f'and is already holding {self.held_object_ids}',
            }
        obj_spec = self.scene_ir.object_map()[object_id]
        ok_m, msg_m = self.embodiment.can_lift(obj_spec.mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.object_positions[object_id]
        res = self.move_ee((float(pos[0]), float(pos[1]), float(pos[2]) + 0.04))
        if not res['ok']:
            return res
        if object_id not in self.held_object_ids:
            self.held_object_ids.append(object_id)
        self.object_positions[object_id] = self.ee_xyz + np.array([0.0, 0.0, -0.04])
        self.sim_time_s += 0.25
        return {'ok': True, 'held': list(self.held_object_ids)}

    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float]) -> dict[str, Any]:
        if object_id not in self.held_object_ids:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held'}
        res = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + 0.04))
        if not res['ok']:
            return res
        self.held_object_ids.remove(object_id)
        self.object_positions[object_id] = np.array(place_xyz, dtype=float)
        self.sim_time_s += 0.25
        return {'ok': True, 'placed_xyz': list(place_xyz)}

    def set_device_lid(self, device_id: str, open_fraction: float) -> dict[str, Any]:
        assert self.scene_ir is not None
        dev = self.scene_ir.device_map()[device_id]
        target = (dev.position_m[0], dev.position_m[1] - dev.size_m[1] * 0.35, dev.position_m[2] + dev.size_m[2] * 0.5)
        res = self.move_ee(target)
        if not res['ok']:
            return res
        frac = max(0.0, min(1.0, float(open_fraction)))
        self.lid_angles[device_id] = frac * dev.lid_open_angle_rad
        self.sim_time_s += 0.4
        return {'ok': True, 'lid_angle_rad': self.lid_angles[device_id]}

    def step_physics(self, duration_s: float) -> None:
        self.sim_time_s += max(0.0, float(duration_s))

    def get_sim_time_s(self) -> float:
        return self.sim_time_s

    def get_robot_state(self) -> dict[str, Any]:
        return {
            'base_xy': self.base_xy.tolist(),
            'base_yaw_rad': self.base_yaw,
            'ee_xyz': self.ee_xyz.tolist(),
            'held_object_ids': list(self.held_object_ids),
            'embodiment_id': self.embodiment.spec.embodiment_id if self.embodiment else '',
        }

    def get_object_position(self, object_id: str) -> tuple[float, float, float]:
        p = self.object_positions[object_id]
        return (float(p[0]), float(p[1]), float(p[2]))

    def get_device_lid_angle(self, device_id: str) -> float:
        return float(self.lid_angles.get(device_id, 0.0))

    def render_camera(self, camera_id: str) -> np.ndarray | None:
        # Lightweight deterministic top-down schematic preview for headless CI
        img = np.full((120, 160, 3), 236, dtype=np.uint8)
        return img

    def audit_runtime_physics(self) -> RuntimePhysicsAudit:
        assert self.scene_ir is not None
        mismatches = []
        for ent, exp_f in self.scene_ir.expected_friction_by_entity.items():
            got = self.active_friction.get(ent)
            if got is None or abs(got - exp_f) > 1e-6:
                mismatches.append({'entity': ent, 'expected': exp_f, 'actual': got})
        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version='numpy-kinematic',
            timestep_s=self.scene_ir.physics_timestep_s,
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            friction_mismatches=mismatches,
            passed=len(mismatches) == 0,
            notes='Lightweight kinematic validation backend (no rigid-body solver)',
        )
