"""Unified ScienceGym environment spanning all papers, backends, and heterogeneous embodiments."""
from __future__ import annotations

from typing import Any

import numpy as np

from sciencegym.backends import create_backend
from sciencegym.backends.base import SimBackend
from sciencegym.devices.catalog import create_device_twin
from sciencegym.devices.base import DeviceTwin
from sciencegym.embodiments.catalog import create_embodiment
from sciencegym.env.verifier import ExperimentVerifier, VerificationReport
from sciencegym.schema.deployment_allocator import allocate_deployment
from sciencegym.schema.lab_scene import LabSceneIR
from sciencegym.schema.paper_compiler import compile_paper
from sciencegym.schema.task_spec import BranchSpec, PaperTaskSpec


class ScienceGymEnv:
    """Gym-style unified laboratory environment supporting Skill and Low-Level VLA modes."""

    def __init__(
        self,
        paper_id: str,
        *,
        backend: str = 'kinematic',
        embodiment: str = 'wheeled_humanoid',
        deployment_mode: str = 'single_robot',
        branch_id: str | None = None,
        bench_layout: str = 'standard',
        action_mode: str = 'skill',
        render_rgb: bool = False,
        max_ops: int = 8,
        backend_kwargs: dict[str, Any] | None = None,
        task_spec_override: tuple[PaperTaskSpec, LabSceneIR] | None = None,
    ):
        self.paper_id = paper_id
        self.backend_name = backend
        self.embodiment_id = embodiment
        self.deployment_mode = deployment_mode
        self.bench_layout = bench_layout
        self.action_mode = action_mode
        self.render_rgb = render_rgb

        self.spec: PaperTaskSpec
        self.scene_ir: LabSceneIR
        if task_spec_override is not None:
            self.spec, self.scene_ir = task_spec_override
        else:
            self.spec, self.scene_ir = compile_paper(paper_id, bench_layout=bench_layout, max_ops=max_ops)

        self.deployment_plan: dict[str, Any] = {}
        if deployment_mode in {'all_mobile', 'hybrid_workcell'}:
            self.spec, self.scene_ir, self.deployment_plan = allocate_deployment(
                self.spec,
                self.scene_ir,
                deployment_mode=deployment_mode,
                mobile_embodiment=embodiment,
                branch_id=branch_id,
            )

        self.branch: BranchSpec = self.spec.get_branch(branch_id)
        self.embodiment = create_embodiment(embodiment)
        self.backend: SimBackend = create_backend(backend, **(backend_kwargs or {}))
        self.devices: dict[str, DeviceTwin] = {
            dev_id: create_device_twin(dev_id, dev_type)
            for dev_id, dev_type in self.spec.device_types.items()
        }
        self.specimen_map = {s.specimen_id: s for s in self.spec.specimens}
        self.verifier = ExperimentVerifier(self.spec, self.branch)
        self.step_count: int = 0
        self.last_error: str | None = None
        self.interruption_log: list[dict[str, Any]] = []
        self.vessel_liquids: dict[str, dict[str, float]] = {}
        self.pipette_state: dict[str, Any] = {'tip_clean': False, 'tip_reagent': None, 'held_reagent': None, 'held_volume_ul': 0.0}
        self._loaded: bool = False

    def reset(self) -> tuple[dict[str, Any], dict[str, Any]]:
        if not self._loaded:
            self.backend.load_scene(self.scene_ir, self.embodiment)
            self._loaded = True
        else:
            self.backend.reset()
        for twin in self.devices.values():
            twin.reset()
        self.verifier.reset()
        self.step_count = 0
        self.last_error = None
        self.interruption_log = []
        init_liq = self.spec.metadata.get('initial_liquids_ul', {})
        self.vessel_liquids = {k: {rk: float(rv) for rk, rv in v.items()} for k, v in init_liq.items()}
        self.pipette_state = {'tip_clean': False, 'tip_reagent': None, 'held_reagent': None, 'held_volume_ul': 0.0}
        audit = self.backend.audit_runtime_physics()
        obs = self.get_public_observation()
        info = {
            'paper_id': self.paper_id,
            'branch_id': self.branch.branch_id,
            'backend': self.backend_name,
            'embodiment': self.embodiment_id,
            'deployment_mode': self.deployment_mode,
            'deployment_plan': dict(self.deployment_plan),
            'bench_layout': self.bench_layout,
            'runtime_physics_audit': audit.to_dict(),
        }
        return obs, info

    def _station_stand_xy(self, station_id: str, *, robot_id: str | None = None) -> tuple[float, float]:
        bmap = self.scene_ir.bench_map()
        if station_id in bmap:
            b = bmap[station_id]
            return self.embodiment.desired_base_xy_for_target(
                tuple(self.backend.get_robot_state(robot_id=robot_id)['base_xy']),
                b.position_m,
            )
        return self.scene_ir.robot_spawn_xy

    def _station_place_xyz(self, station_id: str, object_id: str, *, slot: str | None = None) -> tuple[float, float, float]:
        obj = self.scene_ir.object_map()[object_id]
        if slot == 'handoff' and station_id in self.scene_ir.handoff_zones:
            hx, hy, hz = self.scene_ir.handoff_zones[station_id]
            return (float(hx), float(hy), float(hz + obj.size_m[2] * 0.5 + 0.004))
        bmap = self.scene_ir.bench_map()
        b = bmap.get(station_id, self.scene_ir.benches[0])
        pz = float(b.position_m[2] + b.size_m[2] * 0.5 + obj.size_m[2] * 0.5 + 0.002)

        # Build deterministic candidate staging slots (original 8 slots FIRST for zero regression,
        # followed by dense front-strip overflow slots so crowded benches never overlap!)
        candidates: list[tuple[float, float]] = []
        if abs(obj.position_m[0] - b.position_m[0]) <= b.size_m[0] * 0.48:
            candidates.append((float(obj.position_m[0]), float(obj.position_m[1])))
        all_ids = [o.object_id for o in self.scene_ir.objects]
        base_slot = all_ids.index(object_id) if object_id in all_ids else 0
        for off in range(8):
            s_idx = (base_slot + off) % 8
            px = b.position_m[0] - 0.36 + 0.14 * (s_idx % 4)
            px = max(b.position_m[0] - b.size_m[0] * 0.40, min(b.position_m[0] + b.size_m[0] * 0.40, px))
            py = b.position_m[1] - 0.27 - 0.04 * (s_idx // 4)
            py = max(b.position_m[1] - b.size_m[1] * 0.38, min(b.position_m[1] - 0.24, py))
            candidates.append((float(px), float(py)))
        # Dense overflow grid strictly on safe front strip y = by - 0.27 (only used if all 8 above are occupied)
        x_lo = b.position_m[0] - 0.42
        x_hi = b.position_m[0] + 0.16
        for i in range(int((x_hi - x_lo) / 0.045) + 1):
            candidates.append((float(x_lo + 0.045 * i), float(b.position_m[1] - 0.27)))
        for ox in (b.position_m[0] + 0.36, b.position_m[0] + 0.42):
            candidates.append((float(ox), float(b.position_m[1] - 0.27)))

        # Pick first candidate slot whose footprint clears every resting object by >= 3.0 cm;
        # if crowded, pick the slot maximizing worst-case edge-to-edge clearance (never overlap!).
        other_objs = [
            (self.backend.get_object_position(o.object_id)[:2], o.size_m)
            for o in self.scene_ir.objects
            if o.object_id != object_id
        ]
        best_cand = candidates[0]
        best_clear = -1e9
        for cx, cy in candidates:
            if not other_objs:
                return (cx, cy, pz)
            min_clear = min(
                max(
                    abs(cx - ox) - (obj.size_m[0] + osz[0]) * 0.5,
                    abs(cy - oy) - (obj.size_m[1] + osz[1]) * 0.5,
                )
                for (ox, oy), osz in other_objs
            )
            if min_clear >= 0.030:
                return (cx, cy, pz)
            if min_clear > best_clear:
                best_clear = min_clear
                best_cand = (cx, cy)
        return (best_cand[0], best_cand[1], pz)

    def _device_port_xyz(self, device_id: str, object_id: str) -> tuple[float, float, float]:
        dev = self.scene_ir.device_map()[device_id]
        obj = self.scene_ir.object_map()[object_id]
        return (
            dev.position_m[0] + dev.port_local_offset_m[0],
            dev.position_m[1] + dev.port_local_offset_m[1],
            dev.position_m[2] + dev.size_m[2] * 0.5 + obj.size_m[2] * 0.5 + 0.003,
        )

    def inject_interruption(self, kind: str, target_id: str) -> dict[str, Any]:
        """Inject controlled mid-experiment perturbation (Proposal Slide 3 recovery test)."""
        evt = {'time_s': self.backend.get_sim_time_s(), 'kind': kind, 'target_id': target_id}
        if kind == 'calibration_expiry' and target_id in self.devices:
            self.devices[target_id].invalidate_calibration('controlled_interruption')
        elif kind == 'open_lid' and target_id in self.devices:
            self.devices[target_id].open_lid()
            self.backend.set_device_lid(target_id, 1.0)
        else:
            evt['note'] = 'unknown_target_or_kind'
        self.interruption_log.append(evt)
        return evt

    def _is_rear_robot(self, robot_id: str | None) -> bool:
        if robot_id is None:
            return False
        rmap = self.scene_ir.robot_map()
        return robot_id in rmap and rmap[robot_id].mount_mode == 'rear_pedestal'

    def _robot_max_z(self, robot_id: str | None) -> float:
        if robot_id is not None:
            rmap = self.scene_ir.robot_map()
            if robot_id in rmap and rmap[robot_id].embodiment_id == 'fixed_arm':
                return 1.43
        return self.embodiment.spec.work_height_max_m - 0.02

    def _execute_skill(self, skill: str, args: dict[str, Any], *, robot_id: str | None = None) -> dict[str, Any]:
        sim_t = self.backend.get_sim_time_s()
        rid = robot_id or args.get('robot_id')
        if skill == 'navigate':
            st = args['station_id']
            xy = self._station_stand_xy(st, robot_id=rid)
            return self.backend.move_base(xy, robot_id=rid)

        if skill == 'pick':
            oid = args['object_id']
            res = self.backend.attach_object(oid, robot_id=rid)
            if res['ok']:
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'pick', 'object_id': oid, 'robot_id': res.get('robot_id')})
            return res

        if skill == 'place':
            oid = args['object_id']
            st = args.get('station_id', self.spec.stations[0])
            xyz = self._station_place_xyz(st, oid, slot=args.get('slot'))
            res = self.backend.detach_object(oid, xyz, robot_id=rid)
            if res['ok']:
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'place', 'object_id': oid, 'station_id': st, 'slot': args.get('slot'), 'robot_id': res.get('robot_id')})
            return res

        if skill == 'open':
            did = args['device_id']
            res_p = self.backend.set_device_lid(did, 1.0, robot_id=rid)
            if not res_p['ok']:
                return res_p
            return self.devices[did].open_lid()

        if skill == 'close':
            did = args['device_id']
            res_p = self.backend.set_device_lid(did, 0.0, robot_id=rid)
            if not res_p['ok']:
                return res_p
            return self.devices[did].close_lid()

        if skill == 'mount':
            oid = args['object_id']
            did = args['device_id']
            res_d = self.devices[did].mount_specimen(oid)
            if not res_d['ok']:
                return res_d
            xyz = self._device_port_xyz(did, oid)
            res_p = self.backend.detach_object(oid, xyz, robot_id=rid)
            if not res_p['ok']:
                self.devices[did].state.mounted_specimen_id = None
                return res_p
            self.verifier.record_lineage({'time_s': sim_t, 'action': 'mount', 'object_id': oid, 'device_id': did, 'robot_id': res_p.get('robot_id')})
            return {'ok': True, 'mounted': oid, 'device_id': did, 'robot_id': res_p.get('robot_id')}

        if skill == 'unmount':
            oid = args['object_id']
            did = args['device_id']
            res_d = self.devices[did].unmount_specimen(oid)
            if not res_d['ok']:
                return res_d
            res_p = self.backend.attach_object(oid, robot_id=rid)
            if not res_p['ok']:
                self.devices[did].state.mounted_specimen_id = oid
                return res_p
            self.verifier.record_lineage({'time_s': sim_t, 'action': 'unmount', 'object_id': oid, 'device_id': did, 'robot_id': res_p.get('robot_id')})
            return {'ok': True, 'unmounted': oid, 'device_id': did, 'robot_id': res_p.get('robot_id')}

        if skill == 'press_button':
            did = args['device_id']
            btn = args['button']
            dev = self.scene_ir.device_map()[did]
            # Approach console cleanly OUTSIDE the instrument bezel from the robot's own side (zero clipping!)
            if self._is_rear_robot(rid):
                btn_xyz = (
                    dev.position_m[0],
                    dev.position_m[1] + dev.size_m[1] * 0.50 + 0.09,
                    min(self._robot_max_z(rid), dev.position_m[2] + dev.size_m[2] * 0.50 + 0.08),
                )
            else:
                btn_xyz = (
                    dev.position_m[0],
                    dev.position_m[1] - dev.size_m[1] * 0.50 - 0.06,
                    min(self._robot_max_z(rid), dev.position_m[2] + 0.04),
                )
            res_p = self.backend.move_ee(btn_xyz, robot_id=rid)
            if not res_p['ok']:
                return res_p
            mounted = self.devices[did].state.mounted_specimen_id
            is_ref = bool(mounted and mounted in self.specimen_map and self.specimen_map[mounted].is_reference)
            res_d = self.devices[did].press_button(btn, sim_time_s=self.backend.get_sim_time_s(), specimen_is_reference=is_ref)
            if res_d['ok']:
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'press_button', 'device_id': did, 'button': btn, 'robot_id': res_p.get('robot_id')})
            return res_d

        if skill == 'set_parameter':
            did = args['device_id']
            return self.devices[did].set_parameter(args['key'], args['value'])

        if skill == 'wait_process':
            dur = float(args.get('duration_s', 1.0))
            self.backend.step_physics(dur)
            return {'ok': True, 'waited_s': dur}

        if skill == 'read_instrument':
            did = args['device_id']
            return {'ok': True, 'reading': self.devices[did].state.last_reading}

        if skill == 'change_tip':
            did = args.get('device_id')
            if did and did in self.scene_ir.device_map():
                dev = self.scene_ir.device_map()[did]
                tip_xyz = (dev.position_m[0] - dev.size_m[0] * 0.25, dev.position_m[1] - 0.05, min(self._robot_max_z(rid), dev.position_m[2] + dev.size_m[2] * 0.5 + 0.07))
                res_p = self.backend.move_ee(tip_xyz, robot_id=rid)
                if not res_p['ok']:
                    return res_p
            self.pipette_state = {'tip_clean': True, 'tip_reagent': None, 'held_reagent': None, 'held_volume_ul': 0.0}
            self.verifier.record_lineage({'time_s': sim_t, 'action': 'change_tip', 'robot_id': rid})
            return {'ok': True, 'pipette_state': dict(self.pipette_state)}

        if skill == 'aspirate':
            src_id = args['source_id']
            vol = float(args['volume_ul'])
            reagent = str(args['reagent'])
            if not self.pipette_state['tip_clean'] and self.pipette_state['tip_reagent'] != reagent:
                return {'ok': False, 'error': f'Cross-contamination guard: tip contaminated with {self.pipette_state["tip_reagent"]!r}, call change_tip before aspirating {reagent!r}'}
            avail = self.vessel_liquids.get(src_id, {}).get(reagent, 0.0)
            if avail + 1e-6 < vol:
                return {'ok': False, 'error': f'Insufficient {reagent!r} in {src_id!r}: requested {vol} uL, available {avail} uL'}
            pos = self.backend.get_object_position(src_id)
            obj_h = self.scene_ir.object_map()[src_id].size_m[2] * 0.5
            hover_z = min(self._robot_max_z(rid), max(float(pos[2]) + obj_h + 0.14, 0.98))
            dip_z = min(self._robot_max_z(rid), float(pos[2]) + obj_h + 0.068)
            for z in (hover_z, dip_z, hover_z):
                res_p = self.backend.move_ee((float(pos[0]), float(pos[1]), z), robot_id=rid)
                if not res_p['ok']:
                    return res_p
            self.vessel_liquids.setdefault(src_id, {})[reagent] = round(avail - vol, 3)
            self.pipette_state['tip_clean'] = False
            self.pipette_state['tip_reagent'] = reagent
            self.pipette_state['held_reagent'] = reagent
            self.pipette_state['held_volume_ul'] = round(self.pipette_state['held_volume_ul'] + vol, 3)
            self.verifier.record_lineage({'time_s': sim_t, 'action': 'aspirate', 'source_id': src_id, 'reagent': reagent, 'volume_ul': vol, 'robot_id': rid})
            return {'ok': True, 'pipette_state': dict(self.pipette_state)}

        if skill == 'dispense':
            dst_id = args['target_id']
            vol = float(args['volume_ul'])
            held_v = float(self.pipette_state['held_volume_ul'])
            reagent = self.pipette_state['held_reagent']
            if reagent is None or held_v + 1e-6 < vol:
                return {'ok': False, 'error': f'Cannot dispense {vol} uL: pipette holds {held_v} uL of {reagent!r}'}
            pos = self.backend.get_object_position(dst_id)
            obj_h = self.scene_ir.object_map()[dst_id].size_m[2] * 0.5
            hover_z = min(self._robot_max_z(rid), max(float(pos[2]) + obj_h + 0.14, 0.98))
            dip_z = min(self._robot_max_z(rid), float(pos[2]) + obj_h + 0.068)
            for z in (hover_z, dip_z, hover_z):
                res_p = self.backend.move_ee((float(pos[0]), float(pos[1]), z), robot_id=rid)
                if not res_p['ok']:
                    return res_p
            self.pipette_state['held_volume_ul'] = round(max(0.0, held_v - vol), 3)
            if self.pipette_state['held_volume_ul'] <= 1e-6:
                self.pipette_state['held_reagent'] = None
            cur_dst = self.vessel_liquids.setdefault(dst_id, {}).get(reagent, 0.0)
            self.vessel_liquids[dst_id][reagent] = round(cur_dst + vol, 3)
            self.verifier.record_lineage({'time_s': sim_t, 'action': 'dispense', 'target_id': dst_id, 'reagent': reagent, 'volume_ul': vol, 'robot_id': rid})
            return {'ok': True, 'target_liquids_ul': dict(self.vessel_liquids[dst_id])}

        if skill == 'complete_op':
            return self.verifier.mark_operation_complete(args['op_id'], self.devices)

        return {'ok': False, 'error': f'Unknown skill={skill!r}'}

    def _execute_low_level(self, vec: np.ndarray) -> dict[str, Any]:
        """Execute an 8-D continuous low-level VLA action [dx, dy, dz, dyaw, ee_dx, ee_dy, ee_dz, grip]."""
        arr = np.asarray(vec, dtype=float).reshape(-1)
        if arr.size < 8:
            return {'ok': False, 'error': f'Low-level action requires >= 8 dims, got {arr.size}'}
        st = self.backend.get_robot_state()
        bx, by = st['base_xy']
        ex, ey, ez = st['ee_xyz']
        if abs(arr[0]) > 1e-4 or abs(arr[1]) > 1e-4:
            res_b = self.backend.move_base((bx + float(arr[0]), by + float(arr[1])), st['base_yaw_rad'] + float(arr[3]))
            if not res_b['ok']:
                return res_b
        if abs(arr[4]) > 1e-4 or abs(arr[5]) > 1e-4 or abs(arr[6]) > 1e-4:
            res_e = self.backend.move_ee((ex + float(arr[4]), ey + float(arr[5]), ez + float(arr[6])))
            if not res_e['ok']:
                return res_e
        self.backend.step_physics(0.05)
        return {'ok': True, 'mode': 'low_level'}

    def step(self, action: dict[str, Any] | np.ndarray | list[float]) -> tuple[dict[str, Any], float, bool, bool, dict[str, Any]]:
        self.step_count += 1
        if isinstance(action, dict):
            res = self._execute_skill(action['skill'], action.get('args', {}), robot_id=action.get('robot_id'))
        else:
            res = self._execute_low_level(np.asarray(action, dtype=float))

        ok = bool(res.get('ok', False))
        self.last_error = None if ok else str(res.get('error', 'step_failed'))
        reward = 1.0 if (ok and isinstance(action, dict) and action.get('skill') == 'complete_op') else (0.0 if ok else -0.5)
        truncated = self.step_count >= self.spec.contract.max_steps
        obs = self.get_public_observation()
        info = {'step_result': res, 'sim_time_s': self.backend.get_sim_time_s(), 'error': self.last_error}
        return obs, reward, False, truncated, info

    def get_public_observation(self) -> dict[str, Any]:
        """Strict actor-visible observation packet (XPolicyLab-aligned schema)."""
        robot_state = self.backend.get_robot_state()
        visible_objects = {
            o.object_id: list(self.backend.get_object_position(o.object_id))
            for o in self.scene_ir.objects
        }
        visible_devices = {did: twin.public_observation() for did, twin in self.devices.items()}
        cameras: dict[str, Any] = {}
        if self.render_rgb:
            for cam in self.scene_ir.cameras:
                img = self.backend.render_camera(cam.camera_id)
                if img is not None:
                    cameras[cam.camera_id] = img
        return {
            'instruction': f'{self.spec.title} — Branch: {self.branch.title}',
            'paper_id': self.paper_id,
            'branch_id': self.branch.branch_id,
            'sim_time_s': self.backend.get_sim_time_s(),
            'step_count': self.step_count,
            'robot_state': robot_state,
            'objects': visible_objects,
            'devices': visible_devices,
            'vessel_liquids_ul': {k: dict(v) for k, v in self.vessel_liquids.items()},
            'pipette_state': dict(self.pipette_state),
            'cameras': cameras,
        }

    def verify(self) -> VerificationReport:
        audit = self.backend.audit_runtime_physics()
        return self.verifier.evaluate(
            backend_name=self.backend_name,
            embodiment_id=self.embodiment_id,
            devices=self.devices,
            held_object_ids=self.backend.get_robot_state()['held_object_ids'],
            physics_audit=audit,
            sim_time_s=self.backend.get_sim_time_s(),
            total_steps=self.step_count,
        )

    def close(self) -> None:
        self.backend.close()


def make_env(
    paper_id: str,
    *,
    backend: str = 'kinematic',
    embodiment: str = 'wheeled_humanoid',
    deployment_mode: str = 'single_robot',
    branch_id: str | None = None,
    bench_layout: str = 'standard',
    action_mode: str = 'skill',
    render_rgb: bool = False,
    max_ops: int = 8,
    backend_kwargs: dict[str, Any] | None = None,
    task_spec_override: tuple[PaperTaskSpec, LabSceneIR] | None = None,
) -> ScienceGymEnv:
    return ScienceGymEnv(
        paper_id=paper_id,
        backend=backend,
        embodiment=embodiment,
        deployment_mode=deployment_mode,
        branch_id=branch_id,
        bench_layout=bench_layout,
        action_mode=action_mode,
        render_rgb=render_rgb,
        max_ops=max_ops,
        backend_kwargs=backend_kwargs,
        task_spec_override=task_spec_override,
    )
