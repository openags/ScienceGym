"""Dependency-free kinematic backend for fast CI and multi-robot/100+ paper batch compiler verification."""
from __future__ import annotations

from typing import Any

import numpy as np

from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.embodiments.catalog import create_embodiment
from sciencegym.schema.lab_scene import LabSceneIR


class KinematicBackend(SimBackend):
    name = 'kinematic'

    def __init__(self, **_kwargs):
        self.scene_ir: LabSceneIR | None = None
        self.embodiment: BaseEmbodiment | None = None
        self.sim_time_s: float = 0.0
        self._primary_robot_id: str = 'robot_0'
        self._robots: dict[str, dict[str, Any]] = {}
        self.object_positions: dict[str, np.ndarray] = {}
        self.lid_angles: dict[str, float] = {}
        self.active_friction: dict[str, float] = {}

    def _resolve_rid(self, robot_id: str | None) -> str:
        if robot_id is not None and robot_id in self._robots:
            return robot_id
        return self._primary_robot_id

    @property
    def held_object_ids(self) -> list[str]:
        out: list[str] = []
        for r in self._robots.values():
            out.extend(r['held_object_ids'])
        return out

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.reset()

    def reset(self) -> None:
        assert self.scene_ir is not None and self.embodiment is not None
        self.sim_time_s = 0.0
        self._robots = {}
        if self.scene_ir.robots:
            prim_idx = next((i for i, rp in enumerate(self.scene_ir.robots) if rp.role != 'fixed_workcell'), 0)
            self._primary_robot_id = self.scene_ir.robots[prim_idx].robot_id
            for rp in self.scene_ir.robots:
                remb = create_embodiment(rp.embodiment_id)
                remb.bind_spawn(rp.spawn_xy)
                bxy = np.array(rp.spawn_xy, dtype=float)
                self._robots[rp.robot_id] = {
                    'embodiment': remb,
                    'role': rp.role,
                    'mount_mode': rp.mount_mode,
                    'base_xy': bxy,
                    'base_yaw': float(rp.spawn_yaw_rad),
                    'ee_xyz': np.array([bxy[0], bxy[1] + (0.25 if rp.mount_mode != 'rear_pedestal' else -0.25), 1.05], dtype=float),
                    'held_object_ids': [],
                    'nav_distance_m': 0.0,
                }
        else:
            self._primary_robot_id = 'robot_0'
            bxy = np.array(self.scene_ir.robot_spawn_xy, dtype=float)
            self._robots['robot_0'] = {
                'embodiment': self.embodiment,
                'role': 'mobile_generalist' if self.embodiment.spec.can_navigate else 'fixed_workcell',
                'mount_mode': 'floor',
                'base_xy': bxy,
                'base_yaw': float(self.scene_ir.robot_spawn_yaw_rad),
                'ee_xyz': np.array([bxy[0], bxy[1] + 0.25, 1.05], dtype=float),
                'held_object_ids': [],
                'nav_distance_m': 0.0,
            }
        self.object_positions = {
            o.object_id: np.array(o.position_m, dtype=float) for o in self.scene_ir.objects
        }
        self.lid_angles = {d.device_id: 0.0 for d in self.scene_ir.devices}
        self.active_friction = dict(self.scene_ir.expected_friction_by_entity)

    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None, *, robot_id: str | None = None) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        ok, msg = emb.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xy, dtype=float)
        dur = emb.navigation_duration_s((float(r['base_xy'][0]), float(r['base_xy'][1])), target_xy)
        delta = dst - r['base_xy']
        r['nav_distance_m'] += float(np.linalg.norm(delta))
        r['base_xy'] = dst
        r['ee_xyz'][:2] += delta
        for oid in r['held_object_ids']:
            self.object_positions[oid][:2] += delta
        if target_yaw is not None:
            r['base_yaw'] = float(target_yaw)
        self.sim_time_s += dur
        return {'ok': True, 'duration_s': dur, 'robot_id': rid, 'base_xy': r['base_xy'].tolist()}

    def move_ee(self, target_xyz: tuple[float, float, float], *, robot_id: str | None = None) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        ok, msg = emb.can_reach((float(r['base_xy'][0]), float(r['base_xy'][1])), target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xyz, dtype=float)
        dist = float(np.linalg.norm(dst - r['ee_xyz']))
        dur = dist / max(0.2, emb.spec.manip_speed_mps)
        r['ee_xyz'] = dst
        for idx, oid in enumerate(r['held_object_ids']):
            self.object_positions[oid] = dst + np.array([0.05 * idx, 0.0, -0.04])
        self.sim_time_s += dur
        return {'ok': True, 'duration_s': dur, 'robot_id': rid, 'ee_xyz': r['ee_xyz'].tolist()}

    def attach_object(self, object_id: str, *, robot_id: str | None = None) -> dict[str, Any]:
        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        emb: BaseEmbodiment = r['embodiment']
        if object_id not in self.object_positions:
            return {'ok': False, 'error': f'Unknown object_id={object_id!r}'}
        if len(r['held_object_ids']) >= emb.spec.num_arms and object_id not in r['held_object_ids']:
            return {
                'ok': False,
                'error': f'{emb.spec.embodiment_id!r} ({rid}) has {emb.spec.num_arms} arm(s) '
                         f'and is already holding {r["held_object_ids"]}',
            }
        obj_spec = self.scene_ir.object_map()[object_id]
        ok_m, msg_m = emb.can_lift(obj_spec.mass_kg)
        if not ok_m:
            return {'ok': False, 'error': msg_m}
        pos = self.object_positions[object_id]
        res = self.move_ee((float(pos[0]), float(pos[1]), float(pos[2]) + 0.04), robot_id=rid)
        if not res['ok']:
            return res
        if object_id not in r['held_object_ids']:
            r['held_object_ids'].append(object_id)
        self.object_positions[object_id] = r['ee_xyz'] + np.array([0.0, 0.0, -0.04])
        self.sim_time_s += 0.25
        return {'ok': True, 'held': self.held_object_ids, 'robot_id': rid}

    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float], *, robot_id: str | None = None) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        if object_id not in self._robots[rid]['held_object_ids'] and robot_id is None:
            for cand_rid, cr in self._robots.items():
                if object_id in cr['held_object_ids']:
                    rid = cand_rid
                    break
        r = self._robots[rid]
        if object_id not in r['held_object_ids']:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held by {rid!r}'}
        res = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + 0.04), robot_id=rid)
        if not res['ok']:
            return res
        r['held_object_ids'].remove(object_id)
        self.object_positions[object_id] = np.array(place_xyz, dtype=float)
        self.sim_time_s += 0.25
        return {'ok': True, 'placed_xyz': list(place_xyz), 'robot_id': rid}

    def set_device_lid(self, device_id: str, open_fraction: float, *, robot_id: str | None = None) -> dict[str, Any]:
        assert self.scene_ir is not None
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        dev = self.scene_ir.device_map()[device_id]
        side_sign = 1.0 if r['mount_mode'] == 'rear_pedestal' else -1.0
        target = (dev.position_m[0], dev.position_m[1] + side_sign * dev.size_m[1] * 0.42, dev.position_m[2] + dev.size_m[2] * 0.5)
        res = self.move_ee(target, robot_id=rid)
        if not res['ok']:
            return res
        frac = max(0.0, min(1.0, float(open_fraction)))
        self.lid_angles[device_id] = frac * dev.lid_open_angle_rad
        self.sim_time_s += 0.4
        return {'ok': True, 'lid_angle_rad': self.lid_angles[device_id], 'robot_id': rid}

    def step_physics(self, duration_s: float) -> None:
        self.sim_time_s += max(0.0, float(duration_s))

    def get_sim_time_s(self) -> float:
        return self.sim_time_s

    def get_robot_state(self, *, robot_id: str | None = None) -> dict[str, Any]:
        rid = self._resolve_rid(robot_id)
        r = self._robots[rid]
        return {
            'robot_id': rid,
            'base_xy': r['base_xy'].tolist(),
            'base_yaw_rad': r['base_yaw'],
            'ee_xyz': r['ee_xyz'].tolist(),
            'held_object_ids': self.held_object_ids,
            'embodiment_id': r['embodiment'].spec.embodiment_id,
            'robots': {
                k: {
                    'embodiment_id': rv['embodiment'].spec.embodiment_id,
                    'role': rv['role'],
                    'mount_mode': rv['mount_mode'],
                    'base_xy': rv['base_xy'].tolist(),
                    'held_object_ids': list(rv['held_object_ids']),
                    'nav_distance_m': round(float(rv['nav_distance_m']), 3),
                }
                for k, rv in self._robots.items()
            },
        }

    def get_object_position(self, object_id: str) -> tuple[float, float, float]:
        p = self.object_positions[object_id]
        return (float(p[0]), float(p[1]), float(p[2]))

    def get_device_lid_angle(self, device_id: str) -> float:
        return float(self.lid_angles.get(device_id, 0.0))

    def render_camera(self, camera_id: str) -> np.ndarray | None:
        return np.full((120, 160, 3), 236, dtype=np.uint8)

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
