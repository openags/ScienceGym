"""Closed-loop 7-DoF VLA wrapper over ScienceGymEnv (compatible with pi0.5 / openpi & XPolicyLab).

Bridges continuous visual-motor VLA policies predicting 7-D end-effector delta actions
[dx, dy, dz, drot_x, drot_y, drot_z, grip] directly onto ScienceGym's articulated MuJoCo
robots across all 4 heterogeneous morphologies (fixed_arm, mobile_manipulator,
wheeled_humanoid, legged_humanoid).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np
from PIL import Image

from sciencegym.env.sciencegym_env import ScienceGymEnv


def resize_with_pad_uint8(img: np.ndarray, height: int = 224, width: int = 224) -> np.ndarray:
    """Resize RGB image with aspect-preserving black padding to uint8 (H, W, 3) matching openpi."""
    arr = np.asarray(img)
    if arr.dtype != np.uint8:
        arr = np.clip(arr * 255.0 if arr.max() <= 1.0 else arr, 0, 255).astype(np.uint8)
    pil = Image.fromarray(arr)
    src_w, src_h = pil.size
    ratio = min(width / max(1, src_w), height / max(1, src_h))
    new_w = max(1, int(round(src_w * ratio)))
    new_h = max(1, int(round(src_h * ratio)))
    resized = pil.resize((new_w, new_h), Image.BILINEAR)
    canvas = Image.new('RGB', (width, height), (0, 0, 0))
    canvas.paste(resized, ((width - new_w) // 2, (height - new_h) // 2))
    return np.asarray(canvas, dtype=np.uint8)


@dataclass
class VLATaskSpec:
    """Single closed-loop visual-motor laboratory manipulation evaluation case."""
    task_id: str
    paper_id: str
    branch_id: str
    prompt: str
    task_kind: str  # 'pick_and_place' | 'open_lid' | 'press_button' | 'long_horizon_ftir'
    target_object_id: str | None = None
    target_device_id: str | None = None
    target_button: str | None = None
    station_id: str | None = None
    max_steps: int = 60


@dataclass
class VLAEpisodeMetrics:
    task_id: str
    paper_id: str
    embodiment: str
    bench_layout: str
    mode: str  # 'zeroshot_vla' | 'hierarchical_vla'
    policy_name: str
    prompt: str
    success: bool
    steps_executed: int
    grasp_acquired: bool
    lid_actuated: bool
    button_pressed: bool
    min_dist_to_target_m: float
    final_dist_to_target_m: float
    object_displacement_m: float
    mean_action_norm: float
    mean_infer_ms: float
    physics_audit_passed: bool
    notes: str = ''

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ScienceGymVLAWrapper:
    """Continuous 7-D delta-EE VLA control wrapper on top of articulated MuJoCo ScienceGymEnv."""

    def __init__(
        self,
        env: ScienceGymEnv,
        task: VLATaskSpec,
        *,
        image_size: int = 224,
        action_scale_m: float = 0.05,
        pre_navigate_to_station: bool = False,
        exterior_camera: str = 'robot_agentview_cam',
        wrist_camera: str = 'arm_r_wrist_cam',
        libero_frame_align: bool = True,
        robot_id: str | None = None,
    ):
        self.env = env
        self.task = task
        self.image_size = image_size
        self.action_scale_m = action_scale_m
        self.pre_navigate_to_station = pre_navigate_to_station
        self.robot_id = robot_id
        self.is_rear_robot = self.env._is_rear_robot(robot_id) if hasattr(self.env, '_is_rear_robot') else False
        # Resolve per-robot cameras cleanly in multi-robot hybrid_workcell scenes
        if robot_id and hasattr(self.env.backend, '_primary_robot_id') and robot_id != self.env.backend._primary_robot_id:
            self.exterior_camera = f'{robot_id}_{exterior_camera}' if not exterior_camera.startswith(f'{robot_id}_') else exterior_camera
            self.wrist_camera = f'{robot_id}_{wrist_camera}' if not wrist_camera.startswith(f'{robot_id}_') else wrist_camera
        else:
            self.exterior_camera = exterior_camera
            self.wrist_camera = wrist_camera
        self.libero_frame_align = libero_frame_align

        self.step_idx: int = 0
        self.grasp_acquired: bool = False
        self.lid_actuated: bool = False
        self.button_pressed: bool = False
        self.min_dist_to_target_m: float = float('inf')
        self.initial_obj_pos: np.ndarray | None = None
        self.last_grip_cmd: float = -1.0
        self.action_norms: list[float] = []
        self._last_ext_img: np.ndarray | None = None
        self._last_wrist_img: np.ndarray | None = None

    def _target_xyz(self) -> np.ndarray:
        if self.task.task_kind == 'pick_and_place':
            held = self.env.backend.get_robot_state()['held_object_ids']
            if self.task.target_object_id and self.task.target_object_id in held and self.task.target_device_id:
                return np.array(self.env._device_port_xyz(self.task.target_device_id, self.task.target_object_id), dtype=float)
            if self.task.target_object_id:
                return np.array(self.env.backend.get_object_position(self.task.target_object_id), dtype=float)
        if self.task.task_kind == 'open_lid' and self.task.target_device_id:
            dev = self.env.scene_ir.device_map()[self.task.target_device_id]
            sy = 0.35 if self.is_rear_robot else -0.35
            return np.array([dev.position_m[0], dev.position_m[1] + dev.size_m[1] * sy, dev.position_m[2] + dev.size_m[2] * 0.52])
        if self.task.task_kind == 'press_button' and self.task.target_device_id:
            dev = self.env.scene_ir.device_map()[self.task.target_device_id]
            sy = 0.45 if self.is_rear_robot else -0.45
            return np.array([dev.position_m[0], dev.position_m[1] + dev.size_m[1] * sy, dev.position_m[2] + 0.02])
        if self.task.target_device_id:
            return np.array(self.env.scene_ir.device_map()[self.task.target_device_id].position_m, dtype=float)
        return np.array([0.0, 0.5, 0.9], dtype=float)

    def reset(self) -> dict[str, Any]:
        self.env.reset()
        self.step_idx = 0
        self.grasp_acquired = False
        self.lid_actuated = False
        self.button_pressed = False
        self.min_dist_to_target_m = float('inf')
        self.last_grip_cmd = -1.0
        self.action_norms = []

        # In hierarchical VLA mode, mobile/wheeled/legged robots first navigate to the target station
        if self.pre_navigate_to_station and self.task.station_id and not self.is_rear_robot:
            if self.env.embodiment.spec.can_navigate or self.env.embodiment.spec.rail_span_x_m > 0.0:
                self.env.step({'skill': 'navigate', 'args': {'station_id': self.task.station_id}, 'robot_id': self.robot_id})
        # Position EE at clean LIBERO-like ready hover above active workbench center
        st0 = self.env.backend.get_robot_state(robot_id=self.robot_id)
        bxy = st0['base_xy']
        fwd = -0.42 if self.is_rear_robot else 0.44
        self.env.backend.move_ee((float(bxy[0]), float(bxy[1]) + fwd, 1.08 if self.is_rear_robot else 1.04), robot_id=self.robot_id)
        if self.task.target_object_id:
            self.initial_obj_pos = np.array(self.env.backend.get_object_position(self.task.target_object_id), dtype=float)
        else:
            self.initial_obj_pos = None
        return self.get_vla_observation()

    def get_vla_observation(self) -> dict[str, Any]:
        """Return exact openpi / pi05_libero observation dictionary."""
        st = self.env.backend.get_robot_state(robot_id=self.robot_id)
        base_xy = np.array(st['base_xy'], dtype=float)
        ee_xyz = np.array(st['ee_xyz'], dtype=float)
        grip_val = 0.005 if st['held_object_ids'] else 0.038
        fwd_sign = -1.0 if self.is_rear_robot else 1.0
        if self.libero_frame_align:
            # Exact alignment to LIBERO robosuite world frame (+X = forward toward bench, +Y = robot left, +Z = up)
            ee_lib = np.array([
                fwd_sign * (ee_xyz[1] - (base_xy[1] + fwd_sign * 0.50)),
                -fwd_sign * (ee_xyz[0] - base_xy[0]),
                ee_xyz[2],
            ], dtype=np.float32)
            # Nominal downward-facing gripper axis-angle matching pi05_libero norm_stats mean
            ori_lib = np.array([2.967, -0.211, -0.130], dtype=np.float32)
            state_vec = np.concatenate([ee_lib, ori_lib, np.array([grip_val, -grip_val], dtype=np.float32)])
        else:
            ee_rel = np.array([ee_xyz[0] - base_xy[0], ee_xyz[1] - base_xy[1], ee_xyz[2] - 0.78], dtype=np.float32)
            state_vec = np.concatenate([ee_rel, np.zeros(3, dtype=np.float32), np.array([grip_val, -grip_val], dtype=np.float32)])

        try:
            ext_raw = self.env.backend.render_camera(self.exterior_camera)
        except Exception:
            ext_raw = self.env.backend.render_camera('front_cam')
        if ext_raw is None:
            ext_raw = np.full((224, 224, 3), 220, dtype=np.uint8)
        try:
            wrist_raw = self.env.backend.render_camera(self.wrist_camera)
        except Exception:
            wrist_raw = None
        if wrist_raw is None:
            wrist_raw = ext_raw

        ext_img = resize_with_pad_uint8(ext_raw, self.image_size, self.image_size)
        wrist_img = resize_with_pad_uint8(wrist_raw, self.image_size, self.image_size)
        self._last_ext_img = ext_img
        self._last_wrist_img = wrist_img

        dist = float(np.linalg.norm(ee_xyz - self._target_xyz()))
        self.min_dist_to_target_m = min(self.min_dist_to_target_m, dist)

        return {
            'observation/image': ext_img,
            'observation/wrist_image': wrist_img,
            'observation/state': state_vec,
            'prompt': self.task.prompt,
        }

    def render_composite_frame(self) -> np.ndarray:
        """Side-by-side (exterior | wrist) 224x448 frame showing exact pi0.5 visual inputs."""
        if self._last_ext_img is None or self._last_wrist_img is None:
            self.get_vla_observation()
        return np.concatenate([self._last_ext_img, self._last_wrist_img], axis=1)

    def _check_success(self) -> bool:
        if self.task.task_kind == 'open_lid' and self.task.target_device_id:
            return self.env.devices[self.task.target_device_id].state.lid_open
        if self.task.task_kind == 'press_button' and self.task.target_device_id:
            return self.button_pressed
        if self.task.task_kind == 'pick_and_place' and self.task.target_object_id and self.task.target_device_id:
            dev_state = self.env.devices[self.task.target_device_id].state
            if dev_state.mounted_specimen_id == self.task.target_object_id:
                return True
            obj_p = np.array(self.env.backend.get_object_position(self.task.target_object_id), dtype=float)
            port_p = np.array(self.env._device_port_xyz(self.task.target_device_id, self.task.target_object_id), dtype=float)
            return float(np.linalg.norm(obj_p[:2] - port_p[:2])) < 0.09 and abs(obj_p[2] - port_p[2]) < 0.08
        if self.task.task_kind == 'long_horizon_ftir' and self.task.target_device_id:
            receipts = self.env.devices[self.task.target_device_id].state.receipts
            has_bg = any(r.get('kind') == 'background' for r in receipts)
            has_acq = any(r.get('kind') == 'acquisition' for r in receipts)
            return has_bg and has_acq
        return False

    def step_vla(self, action_7d: np.ndarray | list[float]) -> tuple[dict[str, Any], bool, dict[str, Any]]:
        """Apply one 7-D VLA action [dx, dy, dz, drot_x, drot_y, drot_z, grip] to the live MuJoCo arm."""
        self.step_idx += 1
        act = np.asarray(action_7d, dtype=float).reshape(-1)
        assert act.size >= 7, f'Expected >=7 action dims, got {act.size}'
        raw_delta = np.clip(act[:3], -1.0, 1.0) * self.action_scale_m
        fwd_sign = -1.0 if self.is_rear_robot else 1.0
        if self.libero_frame_align:
            delta_xyz = np.array([-fwd_sign * raw_delta[1], fwd_sign * raw_delta[0], raw_delta[2]], dtype=float)
        else:
            delta_xyz = raw_delta
        grip_cmd = float(act[6])
        self.action_norms.append(float(np.linalg.norm(act[:3])))

        st = self.env.backend.get_robot_state(robot_id=self.robot_id)
        ee_cur = np.array(st['ee_xyz'], dtype=float)
        base_xy = np.array(st['base_xy'], dtype=float)
        # Resolve active robot's embodiment bounds
        active_emb = self.env.embodiment
        if self.robot_id and hasattr(self.env.backend, '_robots') and self.robot_id in self.env.backend._robots:
            active_emb = self.env.backend._robots[self.robot_id]['embodiment']
        cand_xyz = ee_cur + delta_xyz
        cand_xyz[2] = float(np.clip(cand_xyz[2], active_emb.spec.work_height_min_m + 0.01, active_emb.spec.work_height_max_m - 0.01))
        horiz = math.hypot(cand_xyz[0] - base_xy[0], cand_xyz[1] - base_xy[1])
        max_r = active_emb.spec.reach_radius_m - 0.02
        if horiz > max_r and horiz > 1e-6:
            scale = max_r / horiz
            cand_xyz[0] = base_xy[0] + (cand_xyz[0] - base_xy[0]) * scale
            cand_xyz[1] = base_xy[1] + (cand_xyz[1] - base_xy[1]) * scale

        if hasattr(self.env.backend, '_set_gripper') and hasattr(self.env.backend, '_robots'):
            rid = self.env.backend._resolve_rid(self.robot_id)
            arms = self.env.backend._robots[rid]['arms']
            primary_arm = 'right' if 'right' in arms else next(iter(arms))
            self.env.backend._set_gripper(rid, primary_arm, closed=(grip_cmd > 0.15))
        if hasattr(self.env.backend, 'step_ee_delta'):
            self.env.backend.step_ee_delta((float(cand_xyz[0]), float(cand_xyz[1]), float(cand_xyz[2])), robot_id=self.robot_id)
        else:
            self.env.backend.move_ee((float(cand_xyz[0]), float(cand_xyz[1]), float(cand_xyz[2])), robot_id=self.robot_id)

        # Physical proximity-triggered interactions driven by the VLA's live EE + gripper command!
        st_after = self.env.backend.get_robot_state(robot_id=self.robot_id)
        ee_after = np.array(st_after['ee_xyz'], dtype=float)
        held = st_after['held_object_ids']

        # 1. Grasp acquisition when gripper commands close near a specimen
        if grip_cmd > 0.15 and self.task.target_object_id and self.task.target_object_id not in held:
            obj_p = np.array(self.env.backend.get_object_position(self.task.target_object_id), dtype=float)
            if float(np.linalg.norm(ee_after - obj_p)) < 0.12:
                res_g = self.env.backend.attach_object(self.task.target_object_id, robot_id=self.robot_id)
                if res_g.get('ok'):
                    self.grasp_acquired = True

        # 2. Release when gripper commands open while holding specimen
        elif grip_cmd < -0.15 and self.task.target_object_id and self.task.target_object_id in held:
            place_xyz = (float(ee_after[0]), float(ee_after[1]), max(0.79, float(ee_after[2]) - 0.03))
            self.env.backend.detach_object(self.task.target_object_id, place_xyz, robot_id=self.robot_id)
            if self.task.target_device_id:
                port_p = np.array(self.env._device_port_xyz(self.task.target_device_id, self.task.target_object_id), dtype=float)
                if float(np.linalg.norm(np.array(place_xyz[:2]) - port_p[:2])) < 0.10:
                    self.env.devices[self.task.target_device_id].open_lid()
                    self.env.devices[self.task.target_device_id].mount_specimen(self.task.target_object_id)

        # 3. Lid actuation when EE approaches instrument lid handle
        if self.task.target_device_id and self.env.devices[self.task.target_device_id].spec.has_lid:
            dev = self.env.scene_ir.device_map()[self.task.target_device_id]
            sy = 0.35 if self.is_rear_robot else -0.35
            handle = np.array([dev.position_m[0], dev.position_m[1] + dev.size_m[1] * sy, dev.position_m[2] + dev.size_m[2] * 0.52])
            if float(np.linalg.norm(ee_after - handle)) < 0.11 and not self.env.devices[self.task.target_device_id].state.lid_open:
                self.env.backend.set_device_lid(self.task.target_device_id, 1.0, robot_id=self.robot_id)
                self.env.devices[self.task.target_device_id].open_lid()
                self.lid_actuated = True

        # 4. Console button press when EE touches console keypad
        if self.task.target_device_id and self.task.target_button:
            dev = self.env.scene_ir.device_map()[self.task.target_device_id]
            sy = 0.45 if self.is_rear_robot else -0.45
            btn_pos = np.array([dev.position_m[0], dev.position_m[1] + dev.size_m[1] * sy, dev.position_m[2] + 0.02])
            if float(np.linalg.norm(ee_after - btn_pos)) < 0.10 and not self.button_pressed:
                res_b = self.env.devices[self.task.target_device_id].press_button(
                    self.task.target_button, sim_time_s=self.env.backend.get_sim_time_s(), specimen_is_reference=True
                )
                if res_b.get('ok'):
                    self.button_pressed = True

        self.last_grip_cmd = grip_cmd
        obs = self.get_vla_observation()
        success = self._check_success()
        done = bool(success or self.step_idx >= self.task.max_steps)
        return obs, done, {'success': success, 'step': self.step_idx}

    def summarize(self, *, policy_name: str, mode: str, infer_ms_list: list[float]) -> VLAEpisodeMetrics:
        st = self.env.backend.get_robot_state(robot_id=self.robot_id)
        ee_xyz = np.array(st['ee_xyz'], dtype=float)
        final_dist = float(np.linalg.norm(ee_xyz - self._target_xyz()))
        obj_disp = 0.0
        if self.task.target_object_id and self.initial_obj_pos is not None:
            cur_p = np.array(self.env.backend.get_object_position(self.task.target_object_id), dtype=float)
            obj_disp = float(np.linalg.norm(cur_p - self.initial_obj_pos))
        audit = self.env.backend.audit_runtime_physics()
        return VLAEpisodeMetrics(
            task_id=self.task.task_id,
            paper_id=self.task.paper_id,
            embodiment=self.env.embodiment_id,
            bench_layout=self.env.bench_layout,
            mode=mode,
            policy_name=policy_name,
            prompt=self.task.prompt,
            success=self._check_success(),
            steps_executed=self.step_idx,
            grasp_acquired=self.grasp_acquired,
            lid_actuated=self.lid_actuated,
            button_pressed=self.button_pressed,
            min_dist_to_target_m=round(self.min_dist_to_target_m, 4),
            final_dist_to_target_m=round(final_dist, 4),
            object_displacement_m=round(obj_disp, 4),
            mean_action_norm=round(float(np.mean(self.action_norms)) if self.action_norms else 0.0, 4),
            mean_infer_ms=round(float(np.mean(infer_ms_list)) if infer_ms_list else 0.0, 2),
            physics_audit_passed=bool(audit.passed),
        )
