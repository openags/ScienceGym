"""MuJoCo 3.x physics backend compiling LabSceneIR + BaseEmbodiment directly to MJCF.

Uses pragmatic experiment-focused fidelity:
  - Standard timestep dt = 4 ms (250 Hz), ~320x faster than 12.5 us micro-contact tuning
  - Assisted grasp attachment via MuJoCo runtime-toggled <equality><weld> constraints
  - Articulated instrument lid hinge joints + dynamic free-body specimens & tools
  - Multi-camera RGB rendering via mujoco.Renderer
  - Live runtime physics audit querying m.geom_friction & m.opt.timestep directly
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from sciencegym.backends.base import RuntimePhysicsAudit, SimBackend
from sciencegym.embodiments.base import BaseEmbodiment
from sciencegym.schema.lab_scene import LabSceneIR


def compile_scene_to_mjcf(scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> str:
    """Compile a backend-agnostic LabSceneIR + BaseEmbodiment into a complete MuJoCo MJCF string."""
    sx, sy = scene_ir.robot_spawn_xy
    dt = scene_ir.physics_timestep_s
    lines = [
        f'<mujoco model="{scene_ir.scene_id}_{embodiment.spec.embodiment_id}">',
        f'  <option timestep="{dt:.6f}" gravity="0 0 -9.81" integrator="implicitfast"/>',
        '  <visual><global offwidth="640" offheight="480"/></visual>',
        '  <asset>',
        '    <texture name="grid_tex" type="2d" builtin="checker" width="256" height="256" rgb1="0.88 0.90 0.92" rgb2="0.80 0.83 0.86"/>',
        '    <material name="floor_mat" texture="grid_tex" texrepeat="8 8" reflectance="0.08"/>',
        '  </asset>',
        '  <worldbody>',
        '    <light pos="0 -1.5 3.2" dir="0 0.4 -1" diffuse="0.9 0.9 0.9" specular="0.2 0.2 0.2"/>',
        '    <light pos="2.0 1.0 2.8" dir="-0.4 -0.2 -1" diffuse="0.5 0.5 0.5"/>',
        f'    <geom name="floor" type="plane" size="{scene_ir.room_size_m[0]:.2f} {scene_ir.room_size_m[1]:.2f} 0.1" '
        f'material="floor_mat" friction="{scene_ir.floor_friction:.4f} 0.005 0.0001"/>',
    ]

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

    # Benches
    for b in scene_ir.benches:
        bx, by, bz = b.position_m
        hx, hy, hz = b.size_m[0] * 0.5, b.size_m[1] * 0.5, b.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in b.color_rgba)
        lines.append(
            f'    <geom name="{b.bench_id}" type="box" pos="{bx:.4f} {by:.4f} {bz:.4f}" '
            f'size="{hx:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" friction="{b.friction:.4f} 0.005 0.0001"/>'
        )

    # Devices + articulated hinge lids
    actuators: list[str] = []
    for dev in scene_ir.devices:
        dx, dy, dz = dev.position_m
        hx, hy, hz = dev.size_m[0] * 0.5, dev.size_m[1] * 0.5, dev.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in dev.color_rgba)
        lines.append(f'    <body name="dev_{dev.device_id}" pos="{dx:.4f} {dy:.4f} {dz:.4f}">')
        lines.append(
            f'      <geom name="{dev.device_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
            f'rgba="{rgba}" friction="{dev.friction:.4f} 0.005 0.0001"/>'
        )
        # Visual port marker on top of device
        px, py, pz = dev.port_local_offset_m
        lines.append(
            f'      <geom name="{dev.device_id}_port" type="cylinder" pos="{px:.4f} {py:.4f} {hz + 0.002:.4f}" '
            f'size="{min(hx, hy) * 0.35:.4f} 0.003" rgba="0.16 0.18 0.22 1" contype="0" conaffinity="0"/>'
        )
        if dev.has_lid:
            jname = f'lid_{dev.device_id}'
            lines.append(f'      <body name="lid_body_{dev.device_id}" pos="0 {hy:.4f} {hz + 0.008:.4f}">')
            lines.append(
                f'        <joint name="{jname}" type="hinge" axis="-1 0 0" range="0 {dev.lid_open_angle_rad:.3f}" damping="0.8"/>'
            )
            lines.append(
                f'        <geom name="lid_geom_{dev.device_id}" type="box" pos="0 {-hy:.4f} 0.006" '
                f'size="{hx * 0.96:.4f} {hy * 0.96:.4f} 0.008" rgba="0.22 0.26 0.32 0.85" mass="0.15" contype="0" conaffinity="0"/>'
            )
            lines.append('      </body>')
            actuators.append(f'    <position name="act_{jname}" joint="{jname}" kp="25" ctrlrange="0 {dev.lid_open_angle_rad:.3f}"/>')
        lines.append('    </body>')

    # Robot chassis mocap body (distinct silhouette per morphology) + mocap gripper EE
    lines.append(f'    <body name="robot_base" mocap="true" pos="{sx:.4f} {sy:.4f} 0.0">')
    for g in embodiment.mjcf_chassis_geoms():
        lines.append(f'      {g}')
    lines.append('      <camera name="robot_head_cam" pos="0 0.14 1.32" xyaxes="1 0 0 0 -0.45 0.89" fovy="58"/>')
    lines.append('    </body>')

    lines.append(f'    <body name="robot_ee" mocap="true" pos="{sx:.4f} {sy + 0.25:.4f} 1.05">')
    lines.append('      <geom name="ee_palm" type="box" size="0.032 0.028 0.014" rgba="0.15 0.18 0.22 1" contype="0" conaffinity="0"/>')
    lines.append('      <geom name="ee_finger_l" type="box" pos="-0.025 0 -0.028" size="0.007 0.012 0.022" rgba="0.88 0.52 0.16 1" contype="0" conaffinity="0"/>')
    lines.append('      <geom name="ee_finger_r" type="box" pos="0.025 0 -0.028" size="0.007 0.012 0.022" rgba="0.88 0.52 0.16 1" contype="0" conaffinity="0"/>')
    lines.append('    </body>')

    # Dynamic free-body specimens & tools + disabled assisted-grasp welds
    equalities: list[str] = []
    for obj in scene_ir.objects:
        ox, oy, oz = obj.position_m
        hx, hy, hz = obj.size_m[0] * 0.5, obj.size_m[1] * 0.5, obj.size_m[2] * 0.5
        rgba = ' '.join(f'{c:.3f}' for c in obj.color_rgba)
        lines.append(f'    <body name="obj_{obj.object_id}" pos="{ox:.4f} {oy:.4f} {oz:.4f}">')
        lines.append(f'      <freejoint name="fj_{obj.object_id}"/>')
        lines.append(
            f'      <geom name="{obj.object_id}" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" '
            f'mass="{obj.mass_kg:.4f}" rgba="{rgba}" friction="{obj.friction:.4f} 0.005 0.0001"/>'
        )
        lines.append('    </body>')
        equalities.append(
            f'    <weld name="grasp_{obj.object_id}" body1="robot_ee" body2="obj_{obj.object_id}" '
            f'active="false" relpose="0 0 -0.045 1 0 0 0" solref="0.01 1" solimp="0.95 0.99 0.001"/>'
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
    return '\n'.join(lines) + '\n'


class MuJoCoBackend(SimBackend):
    name = 'mujoco'

    def __init__(self, *, render_width: int = 320, render_height: int = 240, **_kwargs):
        self.render_width = render_width
        self.render_height = render_height
        self.scene_ir: LabSceneIR | None = None
        self.embodiment: BaseEmbodiment | None = None
        self.mjcf_xml: str = ''
        self.m: Any = None
        self.d: Any = None
        self._renderer: Any = None
        self.held_object_ids: list[str] = []
        self._base_mocap_id: int = -1
        self._ee_mocap_id: int = -1
        self._lid_act_map: dict[str, int] = {}
        self._lid_jnt_map: dict[str, int] = {}
        self._grasp_eq_map: dict[str, int] = {}
        self._obj_body_map: dict[str, int] = {}

    def load_scene(self, scene_ir: LabSceneIR, embodiment: BaseEmbodiment) -> None:
        import mujoco

        self.scene_ir = scene_ir
        self.embodiment = embodiment
        self.embodiment.bind_spawn(scene_ir.robot_spawn_xy)
        self.mjcf_xml = compile_scene_to_mjcf(scene_ir, embodiment)
        self.m = mujoco.MjModel.from_xml_string(self.mjcf_xml)
        self.d = mujoco.MjData(self.m)
        self._base_mocap_id = int(self.m.body('robot_base').mocapid[0])
        self._ee_mocap_id = int(self.m.body('robot_ee').mocapid[0])
        self._lid_act_map = {}
        self._lid_jnt_map = {}
        for dev in scene_ir.devices:
            if dev.has_lid:
                self._lid_act_map[dev.device_id] = int(self.m.actuator(f'act_lid_{dev.device_id}').id)
                self._lid_jnt_map[dev.device_id] = int(self.m.joint(f'lid_{dev.device_id}').id)
        self._grasp_eq_map = {
            o.object_id: int(self.m.equality(f'grasp_{o.object_id}').id) for o in scene_ir.objects
        }
        self._obj_body_map = {
            o.object_id: int(self.m.body(f'obj_{o.object_id}').id) for o in scene_ir.objects
        }
        self.reset()

    def reset(self) -> None:
        import mujoco

        assert self.scene_ir is not None and self.m is not None
        mujoco.mj_resetData(self.m, self.d)
        self.held_object_ids = []
        self.d.eq_active[:] = 0
        sx, sy = self.scene_ir.robot_spawn_xy
        self.d.mocap_pos[self._base_mocap_id] = [sx, sy, 0.0]
        self.d.mocap_pos[self._ee_mocap_id] = [sx, sy + 0.25, 1.05]
        mujoco.mj_forward(self.m, self.d)
        # Brief settle so dynamic objects rest cleanly on benches
        for _ in range(15):
            mujoco.mj_step(self.m, self.d)

    def _smooth_move_mocap(self, mocap_id: int, target_pos: np.ndarray, duration_s: float) -> None:
        import mujoco

        start = self.d.mocap_pos[mocap_id].copy()
        n_steps = max(4, int(round(duration_s / self.m.opt.timestep)))
        # Cap step count per smooth move so fast batch experiments stay snappy while truly stepping physics
        n_steps = min(n_steps, 120)
        for i in range(1, n_steps + 1):
            u = i / n_steps
            self.d.mocap_pos[mocap_id] = start + u * (target_pos - start)
            mujoco.mj_step(self.m, self.d)

    def move_base(self, target_xy: tuple[float, float], target_yaw: float | None = None) -> dict[str, Any]:
        import mujoco

        assert self.embodiment is not None
        ok, msg = self.embodiment.can_move_base_to(target_xy)
        if not ok:
            return {'ok': False, 'error': msg}
        cur_base = self.d.mocap_pos[self._base_mocap_id].copy()
        cur_ee = self.d.mocap_pos[self._ee_mocap_id].copy()
        dst_base = np.array([target_xy[0], target_xy[1], 0.0], dtype=float)
        delta = dst_base - cur_base
        dst_ee = cur_ee + delta
        dur = self.embodiment.navigation_duration_s((float(cur_base[0]), float(cur_base[1])), target_xy)
        n_steps = max(4, min(140, int(round(dur / self.m.opt.timestep))))
        for i in range(1, n_steps + 1):
            u = i / n_steps
            self.d.mocap_pos[self._base_mocap_id] = cur_base + u * delta
            self.d.mocap_pos[self._ee_mocap_id] = cur_ee + u * delta
            mujoco.mj_step(self.m, self.d)
        return {'ok': True, 'duration_s': dur, 'base_xy': self.d.mocap_pos[self._base_mocap_id][:2].tolist()}

    def move_ee(self, target_xyz: tuple[float, float, float]) -> dict[str, Any]:
        assert self.embodiment is not None
        base_xy = (float(self.d.mocap_pos[self._base_mocap_id][0]), float(self.d.mocap_pos[self._base_mocap_id][1]))
        ok, msg = self.embodiment.can_reach(base_xy, target_xyz)
        if not ok:
            return {'ok': False, 'error': msg}
        dst = np.array(target_xyz, dtype=float)
        dist = float(np.linalg.norm(dst - self.d.mocap_pos[self._ee_mocap_id]))
        dur = dist / max(0.2, self.embodiment.spec.manip_speed_mps)
        self._smooth_move_mocap(self._ee_mocap_id, dst, max(0.08, dur))
        return {'ok': True, 'duration_s': dur, 'ee_xyz': self.d.mocap_pos[self._ee_mocap_id].tolist()}

    def attach_object(self, object_id: str) -> dict[str, Any]:
        import mujoco

        assert self.scene_ir is not None and self.embodiment is not None
        if object_id not in self._obj_body_map:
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
        pos = self.d.xpos[self._obj_body_map[object_id]].copy()
        res = self.move_ee((float(pos[0]), float(pos[1]), float(pos[2]) + 0.045))
        if not res['ok']:
            return res
        eq_id = self._grasp_eq_map[object_id]
        self.d.eq_active[eq_id] = 1
        if object_id not in self.held_object_ids:
            self.held_object_ids.append(object_id)
        for _ in range(10):
            mujoco.mj_step(self.m, self.d)
        # Lift slightly clear of surface
        self._smooth_move_mocap(
            self._ee_mocap_id,
            self.d.mocap_pos[self._ee_mocap_id] + np.array([0.0, 0.0, 0.14]),
            0.15,
        )
        return {'ok': True, 'held': list(self.held_object_ids)}

    def detach_object(self, object_id: str, place_xyz: tuple[float, float, float]) -> dict[str, Any]:
        import mujoco

        if object_id not in self.held_object_ids:
            return {'ok': False, 'error': f'Object {object_id!r} is not currently held'}
        # Approach above placement spot within embodiment vertical envelope, then lower cleanly
        clearance = min(0.10, max(0.05, self.embodiment.spec.work_height_max_m - float(place_xyz[2]) - 0.005))
        res_hi = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + clearance))
        if not res_hi['ok']:
            return res_hi
        res_lo = self.move_ee((float(place_xyz[0]), float(place_xyz[1]), float(place_xyz[2]) + 0.045))
        if not res_lo['ok']:
            return res_lo
        eq_id = self._grasp_eq_map[object_id]
        self.d.eq_active[eq_id] = 0
        self.held_object_ids.remove(object_id)
        for _ in range(25):
            mujoco.mj_step(self.m, self.d)
        # Retract gripper upward within vertical workspace
        retract_z = min(self.embodiment.spec.work_height_max_m - 0.01, float(self.d.mocap_pos[self._ee_mocap_id][2]) + 0.10)
        retract_pos = self.d.mocap_pos[self._ee_mocap_id].copy()
        retract_pos[2] = retract_z
        self._smooth_move_mocap(self._ee_mocap_id, retract_pos, 0.12)
        return {'ok': True, 'placed_xyz': list(self.get_object_position(object_id))}

    def set_device_lid(self, device_id: str, open_fraction: float) -> dict[str, Any]:
        import mujoco

        assert self.scene_ir is not None
        dev = self.scene_ir.device_map()[device_id]
        target = (dev.position_m[0], dev.position_m[1] - dev.size_m[1] * 0.35, dev.position_m[2] + dev.size_m[2] * 0.55)
        res = self.move_ee(target)
        if not res['ok']:
            return res
        if device_id in self._lid_act_map:
            aid = self._lid_act_map[device_id]
            frac = max(0.0, min(1.0, float(open_fraction)))
            self.d.ctrl[aid] = frac * dev.lid_open_angle_rad
            for _ in range(45):
                mujoco.mj_step(self.m, self.d)
        return {'ok': True, 'lid_angle_rad': self.get_device_lid_angle(device_id)}

    def step_physics(self, duration_s: float) -> None:
        import mujoco

        n_steps = max(1, min(150, int(round(duration_s / self.m.opt.timestep))))
        for _ in range(n_steps):
            mujoco.mj_step(self.m, self.d)

    def get_sim_time_s(self) -> float:
        return float(self.d.time)

    def get_robot_state(self) -> dict[str, Any]:
        return {
            'base_xy': self.d.mocap_pos[self._base_mocap_id][:2].tolist(),
            'base_yaw_rad': float(self.scene_ir.robot_spawn_yaw_rad) if self.scene_ir else 0.0,
            'ee_xyz': self.d.mocap_pos[self._ee_mocap_id].tolist(),
            'held_object_ids': list(self.held_object_ids),
            'embodiment_id': self.embodiment.spec.embodiment_id if self.embodiment else '',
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
        return RuntimePhysicsAudit(
            backend_name=self.name,
            engine_version=f'mujoco-{mujoco.__version__}',
            timestep_s=float(self.m.opt.timestep),
            checked_entities=len(self.scene_ir.expected_friction_by_entity),
            friction_mismatches=mismatches,
            passed=(len(mismatches) == 0 and abs(float(self.m.opt.timestep) - self.scene_ir.physics_timestep_s) < 1e-9),
            notes='Direct runtime audit of MjModel.geom_friction and MjModel.opt.timestep',
        )

    def close(self) -> None:
        if self._renderer is not None:
            self._renderer.close()
            self._renderer = None
