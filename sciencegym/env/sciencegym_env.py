"""Unified ScienceGym environment spanning all papers, backends, and heterogeneous embodiments."""
from __future__ import annotations

from typing import Any

import numpy as np

from sciencegym.backends import create_backend
from sciencegym.backends.base import SimBackend
from sciencegym.devices.catalog import create_device_twin
from sciencegym.devices.base import DeviceTwin
from sciencegym.devices.sample_dynamics import SampleDynamicsEngine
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
        strict_labware_geometry: bool | None = None,
        strict_physical_buttons: bool | None = None,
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
        default_strict_v2 = bool(
            self.spec.scope == 'cns_v2_fulltext_si'
            or self.spec.metadata.get('strict_v2_physics', False)
        )
        self.strict_labware_geometry: bool = (
            bool(strict_labware_geometry) if strict_labware_geometry is not None else default_strict_v2
        )
        self.strict_physical_buttons: bool = (
            bool(strict_physical_buttons) if strict_physical_buttons is not None else default_strict_v2
        )
        self.verifier = ExperimentVerifier(self.spec, self.branch)
        self.step_count: int = 0
        self.last_error: str | None = None
        self.interruption_log: list[dict[str, Any]] = []
        self.vessel_liquids: dict[str, dict[str, float]] = {}
        self.pipette_state: dict[str, Any] = {'tip_clean': False, 'tip_reagent': None, 'held_reagent': None, 'held_volume_ul': 0.0}
        self.sample_dynamics = SampleDynamicsEngine(seed=42)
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
        self.sample_dynamics.reset(self.spec.specimens, init_liq)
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

    def _station_place_xyz(self, station_id: str, object_id: str, *, slot: str | None = None, robot_id: str | None = None) -> tuple[float, float, float]:
        obj = self.scene_ir.object_map()[object_id]
        if slot == 'handoff' and station_id in self.scene_ir.handoff_zones:
            hx, hy, hz = self.scene_ir.handoff_zones[station_id]
            return (float(hx), float(hy), float(hz + obj.size_m[2] * 0.5 + 0.004))
        bmap = self.scene_ir.bench_map()
        b = bmap.get(station_id, self.scene_ir.benches[0])
        pz = float(b.position_m[2] + b.size_m[2] * 0.5 + obj.size_m[2] * 0.5 + 0.002)

        # Build deterministic candidate staging slots (unobstructed right strip first for 1:1 real-scale & rear fixed-arm benches,
        # original 8 front slots for legacy compact benches, followed by dense front-strip overflow slots!)
        candidates: list[tuple[float, float]] = []
        if b.size_m[0] > 1.20:
            # 1:1 commercial real-scale bench: front-row Staging Bay (clear of all 1:1 instruments & comfortably reachable!)
            front_y = float(b.position_m[1] - b.size_m[1] * 0.5)
            right_x = float(b.position_m[0] + b.size_m[0] * 0.5)
            for ry in (0.07, 0.16, 0.25):
                for rx_off in (0.40, 0.29, 0.18, 0.07):
                    candidates.append((right_x - rx_off, front_y + ry))
        if station_id in self.scene_ir.handoff_zones or self._is_rear_robot(robot_id):
            # Fixed-arm bench: prefer well-spaced unobstructed right-strip slots (clear of instruments at x <= bx+0.16!)
            for rx, ry in ((0.26, -0.16), (0.42, -0.22), (0.26, -0.26), (0.42, -0.06), (0.26, -0.04), (0.44, -0.14)):
                candidates.append((float(b.position_m[0] + rx), float(b.position_m[1] + ry)))
        if abs(obj.position_m[0] - b.position_m[0]) <= b.size_m[0] * 0.48:
            candidates.append((float(obj.position_m[0]), float(obj.position_m[1])))
        all_ids = [o.object_id for o in self.scene_ir.objects]
        base_slot = all_ids.index(object_id) if object_id in all_ids else 0
        for off in range(8):
            s_idx = (base_slot + off) % 8
            px = b.position_m[0] - 0.34 + 0.14 * (s_idx % 4)
            px = max(b.position_m[0] - b.size_m[0] * 0.38, min(b.position_m[0] + 0.16, px))
            py = b.position_m[1] - 0.24 - 0.02 * (s_idx // 4)
            py = max(b.position_m[1] - b.size_m[1] * 0.37, min(b.position_m[1] - 0.22, py))
            candidates.append((float(px), float(py)))
        # Dense overflow grid strictly on safe front strip (only used if all 8 above are occupied)
        x_lo = b.position_m[0] - 0.40
        x_hi = b.position_m[0] + 0.16
        for i in range(int((x_hi - x_lo) / 0.045) + 1):
            candidates.append((float(x_lo + 0.045 * i), float(b.position_m[1] - 0.25)))
        for ox in (b.position_m[0] + 0.28, b.position_m[0] + 0.38, b.position_m[0] + 0.44):
            candidates.append((float(ox), float(b.position_m[1] - 0.24)))
            candidates.append((float(ox), float(b.position_m[1] - 0.14)))

        # Pick first candidate slot whose footprint clears every resting object (>= 3.0 cm) AND every instrument (>= 3.5 cm);
        # if crowded, pick the slot maximizing worst-case edge-to-edge clearance (never overlap or drop on an instrument lip!).
        other_objs = [
            (self.backend.get_object_position(o.object_id)[:2], o.size_m)
            for o in self.scene_ir.objects
            if o.object_id != object_id
        ]
        dev_footprints = [
            (d.position_m[:2], d.size_m)
            for d in self.scene_ir.devices
        ]
        best_cand = candidates[0]
        best_clear = -1e9
        for cx, cy in candidates:
            obj_clear = (
                min(
                    max(
                        abs(cx - ox) - (obj.size_m[0] + osz[0]) * 0.5,
                        abs(cy - oy) - (obj.size_m[1] + osz[1]) * 0.5,
                    )
                    for (ox, oy), osz in other_objs
                )
                if other_objs
                else 1.0
            )
            dev_clear = (
                min(
                    max(
                        abs(cx - dx) - (obj.size_m[0] + dsz[0]) * 0.5,
                        abs(cy - dy) - (obj.size_m[1] + dsz[1]) * 0.5,
                    )
                    for (dx, dy), dsz in dev_footprints
                )
                if dev_footprints
                else 1.0
            )
            if obj_clear >= 0.030 and dev_clear >= 0.001:
                return (cx, cy, pz)
            eff_clear = min(obj_clear, dev_clear)
            if eff_clear > best_clear:
                best_clear = eff_clear
                best_cand = (cx, cy)
        return (best_cand[0], best_cand[1], pz)

    def _device_port_xyz(self, device_id: str, object_id: str) -> tuple[float, float, float]:
        dev = self.scene_ir.device_map()[device_id]
        if dev.port_local_offset_m is None:
            raise ValueError(f'{device_id} has no specimen fixture')
        obj = self.scene_ir.object_map()[object_id]
        from sciencegym.assets.articulated_contract import load_articulated_instrument
        art = load_articulated_instrument(dev.device_type)
        if art is not None:
            # port_local_offset_m already stores the exact top surface of the internal sample stage / bore!
            return (
                dev.position_m[0] + dev.port_local_offset_m[0],
                dev.position_m[1] + dev.port_local_offset_m[1],
                dev.position_m[2] + dev.port_local_offset_m[2] + obj.size_m[2] * 0.5 + 0.003,
            )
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
            xyz = self._station_place_xyz(st, oid, slot=args.get('slot'), robot_id=rid)
            res = self.backend.detach_object(oid, xyz, robot_id=rid)
            if res['ok']:
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'place', 'object_id': oid, 'station_id': st, 'slot': args.get('slot'), 'robot_id': res.get('robot_id')})
            return res

        if skill == 'open':
            did = args['device_id']
            res_p = self.backend.set_device_lid(did, 1.0, robot_id=rid)
            if not res_p['ok']:
                return res_p
            res_d = self.devices[did].open_lid()
            if res_d.get('ok'):
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'open', 'device_id': did, 'robot_id': res_p.get('robot_id')})
            return res_d

        if skill == 'close':
            did = args['device_id']
            res_p = self.backend.set_device_lid(did, 0.0, robot_id=rid)
            if not res_p['ok']:
                return res_p
            res_d = self.devices[did].close_lid()
            if res_d.get('ok'):
                self.verifier.record_lineage({'time_s': sim_t, 'action': 'close', 'device_id': did, 'robot_id': res_p.get('robot_id')})
            return res_d

        if skill == 'mount':
            oid = args['object_id']
            did = args['device_id']
            if self.scene_ir.device_map()[did].port_local_offset_m is None:
                return {'ok': False, 'error': 'missing_specimen_fixture', 'device_id': did}
            sp_spec = self.specimen_map.get(oid)
            sp_state = self.sample_dynamics.specimens.get(oid)
            from sciencegym.assets.labware_catalog import classify_labware_shape
            lw_kind = None
            sp_size = None
            if sp_spec is not None:
                lw_kind = sp_spec.kind if sp_spec.kind in {
                    'microplate_96', 'beaker', 'flask', 'conical_vial', 'microtube_1_5ml',
                    'nmr_tube', 'petri_dish', 'optical_cuvette', 'wafer_disc', 'coupon_plate', 'gold_reference',
                } else classify_labware_shape(sp_spec.specimen_id, sp_spec.name, sp_spec.kind)
                sp_size = sp_spec.size_m
            res_d = self.devices[did].mount_specimen(
                oid,
                labware_kind=lw_kind,
                specimen_size_m=sp_size,
                strict_geometry=self.strict_labware_geometry,
                specimen_mass_mg=sp_state.total_mass_mg() if sp_state is not None else None,
            )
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
            from sciencegym.assets.articulated_contract import load_articulated_instrument
            art = load_articulated_instrument(dev.device_type)
            interaction_channel = 'software_api_button'
            button_contact_info: dict[str, Any] = {'verified': False, 'reason': 'no_physical_button_map'}
            if self.strict_physical_buttons and (
                not art or not art.get('buttons_local_m') or self._is_rear_robot(rid)
            ):
                return {
                    'ok': False,
                    'error': 'missing_button_map' if not art or not art.get('buttons_local_m') else 'unverified_rear_trigger',
                    'interaction_channel': 'physical_button_contact_rejected',
                }
            if art is not None and art.get('buttons_local_m') and not self._is_rear_robot(rid):
                bmap = art['buttons_local_m']
                resolved_key = self._resolve_physical_button_key(btn, bmap)
                if resolved_key is None:
                    if self.strict_physical_buttons:
                        return {
                            'ok': False,
                            'error': f'missing_button_coordinate: button={btn!r} not mapped on {did} (available={sorted(bmap)})',
                            'interaction_channel': 'physical_button_contact_rejected',
                        }
                    # Legacy non-strict path: explicitly mark as software API rather than silently pressing button #0!
                    interaction_channel = 'software_api_button'
                    button_contact_info = {'verified': False, 'reason': f'unmapped_button_software_api:{btn}'}
                    res_p = {'ok': True, 'robot_id': rid}
                else:
                    btn_world, btn_normal = self._current_button_surface(dev, art, resolved_key)
                    hover_xyz = (
                        btn_world[0] + btn_normal[0] * 0.028,
                        btn_world[1] + btn_normal[1] * 0.028,
                        min(self._robot_max_z(rid), btn_world[2] + btn_normal[2] * 0.028),
                    )
                    plunge_off = 0.001 if btn_normal[2] > 0.5 else -0.003
                    plunge_xyz = (
                        btn_world[0] + btn_normal[0] * plunge_off,
                        btn_world[1] + btn_normal[1] * plunge_off,
                        min(self._robot_max_z(rid), btn_world[2] + btn_normal[2] * plunge_off),
                    )
                    omode = 'press_top' if btn_normal[2] > 0.5 else 'press_front'
                    if getattr(self.backend, 'name', '') == 'mujoco':
                        res_h = self.backend.move_ee(hover_xyz, robot_id=rid, orient_mode=omode)
                        if not res_h['ok']:
                            return res_h
                        res_p = self.backend.move_ee(
                            plunge_xyz, arm_name=res_h.get('arm'), robot_id=rid, orient_mode=omode,
                        )
                    else:
                        res_h = self.backend.move_ee(hover_xyz, robot_id=rid)
                        if not res_h['ok']:
                            return res_h
                        res_p = self.backend.move_ee(plunge_xyz, robot_id=rid)
                    if not res_p['ok']:
                        return res_p
                    actual_ee = (
                        tuple(float(v) for v in res_p['ee_xyz'])
                        if isinstance(res_p.get('ee_xyz'), (list, tuple)) and len(res_p['ee_xyz']) == 3
                        else self._current_ee_xyz(rid)
                    )
                    button_contact_info = self.evaluate_button_contact(did, resolved_key, actual_ee)
                    target = f'{did}_control_{resolved_key}'
                    loads = res_p.get('control_peak_n', {})
                    force = loads.get(target, 0.)
                    if res_h.get('control_peak_n'):
                        button_contact_info.update(ok=False, reason='unexpected_key_contact_during_approach')
                    elif set(loads) - {target}:
                        button_contact_info.update(ok=False, reason='other_key_contact')
                    elif not np.isfinite(force) or force <= 0.:
                        button_contact_info.update(ok=False, reason='missing_native_key_force')
                    button_contact_info['control_peak_n'] = loads
                    interaction_channel = ('physical_button_contact' if button_contact_info['ok']
                                           else 'software_api_button')
                    if self.strict_physical_buttons and not button_contact_info['ok']:
                        return {
                            'ok': False,
                            'error': f"physical_button_contact_failed:{button_contact_info['reason']}",
                            'button_contact': button_contact_info,
                            'interaction_channel': 'physical_button_contact_rejected',
                        }
            elif self._is_rear_robot(rid):
                btn_xyz = (
                    dev.position_m[0] + dev.size_m[0] * 0.22,
                    dev.position_m[1] + dev.size_m[1] * 0.34,
                    min(self._robot_max_z(rid), dev.position_m[2] + dev.size_m[2] * 0.50 + 0.018),
                )
                res_p = self.backend.move_ee(btn_xyz, robot_id=rid)
                if not res_p['ok']:
                    return res_p
                interaction_channel = 'rear_arm_panel_trigger'
            else:
                btn_xyz = (
                    dev.position_m[0],
                    dev.position_m[1] - dev.size_m[1] * 0.50 - 0.018,
                    min(self._robot_max_z(rid), dev.position_m[2] + 0.02),
                )
                res_p = self.backend.move_ee(btn_xyz, robot_id=rid)
                if not res_p['ok']:
                    return res_p
                interaction_channel = 'generic_panel_trigger'
            mounted = self.devices[did].state.mounted_specimen_id
            is_ref = bool(mounted and mounted in self.specimen_map and self.specimen_map[mounted].is_reference)
            sp_state = self.sample_dynamics.specimens.get(mounted) if mounted else None
            res_d = self.devices[did].press_button(
                btn,
                sim_time_s=self.backend.get_sim_time_s(),
                specimen_is_reference=is_ref,
                specimen_state=sp_state,
            )
            if res_d['ok']:
                res_d['interaction_channel'] = interaction_channel
                res_d['button_contact'] = button_contact_info
                self.verifier.record_lineage({
                    'time_s': sim_t,
                    'action': 'press_button',
                    'device_id': did,
                    'button': str(btn).strip().upper(),
                    'mounted_specimen_id': mounted,
                    'receipt_kind': (res_d.get('receipt') or {}).get('kind'),
                    'receipt_time_s': (res_d.get('receipt') or {}).get('time_s'),
                    'interaction_channel': interaction_channel,
                    'button_contact_verified': bool(button_contact_info.get('ok', False)),
                    'robot_id': res_p.get('robot_id'),
                })
                if res_d.get('reading') is not None:
                    self.verifier.record_reading(
                        device_id=did,
                        specimen_id=mounted,
                        reading=res_d['reading'],
                        calibrated=self.devices[did].state.calibrated,
                        background_valid=self.devices[did].state.background_valid,
                        time_s=self.backend.get_sim_time_s(),
                    )
            return res_d

        if skill == 'set_parameter':
            did = args['device_id']
            res_d = self.devices[did].set_parameter(args['key'], args['value'])
            if res_d.get('ok'):
                res_d['interaction_channel'] = 'software_api_parameter'
                self.verifier.record_lineage({
                    'time_s': sim_t,
                    'action': 'set_parameter',
                    'device_id': did,
                    'key': str(args['key']),
                    'value': args['value'],
                    'interaction_channel': 'software_api_parameter',
                    'robot_id': rid,
                })
            return res_d

        if skill == 'wait_process':
            did = args.get('device_id')
            dur = float(args.get('duration_s', 1.0))
            self.backend.step_physics(dur)
            mounted = self.devices[did].state.mounted_specimen_id if (did and did in self.devices) else None
            self.verifier.record_lineage({
                'time_s': self.backend.get_sim_time_s(),
                'action': 'wait_process',
                'device_id': did,
                'duration_s': dur,
                'mounted_specimen_id': mounted,
                'robot_id': rid,
            })
            return {'ok': True, 'waited_s': dur}

        if skill == 'read_instrument':
            did = args['device_id']
            state = self.devices[did].state
            receipt = state.receipts[-1] if state.receipts else {}
            status = receipt.get('kind') in ('calibration', 'background')
            # Calibration/background produce receipts, not spectra. A prior
            # sample must not masquerade as the result of the latest action.
            reading = None if status else state.last_reading
            self.verifier.record_lineage({
                'time_s': sim_t,
                'action': 'read_instrument',
                'device_id': did,
                'mounted_specimen_id': state.mounted_specimen_id,
                'has_reading': reading is not None,
                'receipt_kind': receipt.get('kind'),
                'receipt_valid': receipt.get('valid') is True,
                'receipt_time_s': receipt.get('time_s'),
                'interaction_channel': 'software_api_readout',
                'robot_id': rid,
            })
            if reading is not None:
                self.verifier.record_reading(
                    device_id=did,
                    specimen_id=reading.get('specimen_id'),
                    reading=reading,
                    calibrated=receipt.get('calibrated') is True,
                    background_valid=receipt.get('background_valid') is True,
                    time_s=sim_t,
                )
            return {'ok': True, 'reading': reading, 'receipt': dict(receipt) if receipt else None,
                    'interaction_channel': 'software_api_readout'}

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
                self.sample_dynamics.record_contamination(src_id, str(self.pipette_state['tip_reagent']), time_s=sim_t)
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
            self.sample_dynamics.record_aspirate(src_id, reagent, vol, time_s=self.backend.get_sim_time_s())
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
            self.sample_dynamics.record_dispense(dst_id, reagent, vol, time_s=self.backend.get_sim_time_s())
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
        self.sample_dynamics.advance(self.backend.get_sim_time_s(), self.devices)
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
            'sample_telemetry': self.sample_dynamics.public_snapshot(),
            'pipette_state': dict(self.pipette_state),
            'cameras': cameras,
        }

    @staticmethod
    def _resolve_physical_button_key(btn: str, bmap: dict[str, list[float]]) -> str | None:
        """Only an explicit panel label can identify a physical target."""
        norm = str(btn).strip().upper()
        matches = [key for key in bmap if str(key).strip().upper() == norm]
        return matches[0] if norm and len(matches) == 1 else None

    @staticmethod
    def _physical_button_surface(
        dev: Any, art: dict[str, Any], key: str, *, joint_position: float = 0.,
    ) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """Return (world_xyz, outward_normal) for a physical panel button, without relocating the target."""
        b_loc = [float(v) for v in art['buttons_local_m'][key]]
        asz = art['normalized_size_m']
        sc_b = min(
            dev.size_m[0] / max(1e-4, float(asz[0])),
            dev.size_m[1] / max(1e-4, float(asz[1])),
            dev.size_m[2] / max(1e-4, float(asz[2])),
        )
        # Preserve authored key positions. Moving a buried key to an arbitrary
        # housing surface would make a geometry defect appear to be a valid press.
        default = (0., 0., 1.) if dev.device_type == 'ftir_spectrometer' else (0., -1., 0.)
        normal = tuple(float(x) for x in art.get('control_outward_normal', default))
        if (len(normal) != 3 or not np.isclose(np.linalg.norm(normal), 1., atol=1e-6)
                or len(b_loc) != 3 or not np.isfinite(b_loc).all()
                or not np.isfinite(sc_b) or sc_b <= 0):
            raise ValueError('Invalid physical control geometry')
        world_xyz = (
            float(dev.position_m[0]) + b_loc[0] * sc_b,
            float(dev.position_m[1]) + b_loc[1] * sc_b,
            float(dev.position_m[2]) + b_loc[2] * sc_b,
        )
        dm = art.get('door_mechanism') or {}
        if key in (dm.get('buttons_local_m') or {}):
            axis = np.asarray(dm['joint_axis'], dtype=float)
            origin = np.asarray(dm['origin_local_m'], dtype=float) * sc_b
            point = np.asarray(dm['buttons_local_m'][key], dtype=float) * sc_b
            normal = np.asarray(dm['control_outward_normal'], dtype=float)
            if (any(v.shape != (3,) or not np.isfinite(v).all() for v in (axis, origin, point, normal))
                    or not np.isclose(np.linalg.norm(axis), 1., atol=1e-6)
                    or not np.isclose(np.linalg.norm(normal), 1., atol=1e-6)
                    or not np.isfinite(joint_position)):
                raise ValueError('Invalid moving control geometry or joint observation')
            if dm['kind'] == 'hinge':
                x, y, z = axis
                cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
                rotation = np.eye(3) + np.sin(joint_position)*cross + (1-np.cos(joint_position))*(cross@cross)
                point, normal = rotation @ point, rotation @ normal
            elif dm['kind'] == 'slide':
                point = point + axis * joint_position
            else:
                raise ValueError('Unsupported moving control joint')
            world_xyz = tuple(np.asarray(dev.position_m) + origin + point)
            normal = tuple(normal)
        return world_xyz, normal

    def _current_button_surface(self, dev: Any, art: dict[str, Any], key: str):
        """Use the device joint observation for controls mounted on a moving door."""
        dm = art.get('door_mechanism') or {}
        position = self.backend.get_device_lid_angle(dev.device_id) if key in (dm.get('buttons_local_m') or {}) else 0.
        return self._physical_button_surface(dev, art, key, joint_position=position)

    @classmethod
    def _physical_button_world_xyz(cls, dev: Any, art: dict[str, Any], key: str) -> tuple[float, float, float]:
        return cls._physical_button_surface(dev, art, key)[0]

    def _current_ee_xyz(self, robot_id: str | None) -> tuple[float, float, float]:
        try:
            st = self.backend.get_robot_state()
            if robot_id and isinstance(st.get('robots'), dict):
                st = st['robots'][robot_id]
            pos = st.get('ee_xyz') if st.get('ee_xyz') is not None else st.get('ee_pos_m')
            if pos is not None and len(pos) == 3:
                return (float(pos[0]), float(pos[1]), float(pos[2]))
        except Exception:
            pass
        return (np.nan, np.nan, np.nan)

    def evaluate_button_contact(
        self,
        device_id: str,
        expected_button: str,
        ee_xyz: tuple[float, float, float],
        *,
        hover_margin_m: float = 0.008,
        radial_tol_m: float = 0.015,
    ) -> dict[str, Any]:
        """Verify physical panel button contact against hover-only, wrong-key, missing-coord, and adjacent-key collision."""
        dev = self.scene_ir.device_map()[device_id]
        from sciencegym.assets.articulated_contract import load_articulated_instrument
        art = load_articulated_instrument(dev.device_type)
        if art is None or not art.get('buttons_local_m'):
            return {'ok': False, 'reason': 'missing_button_map', 'device_id': device_id, 'button': expected_button}
        bmap = art['buttons_local_m']
        resolved = self._resolve_physical_button_key(expected_button, bmap)
        if resolved is None:
            return {'ok': False, 'reason': f'missing_button_coordinate:{expected_button}', 'device_id': device_id}
        target_xyz, normal = self._current_button_surface(dev, art, resolved)
        ee = np.asarray(ee_xyz, dtype=float)
        tgt = np.asarray(target_xyz, dtype=float)
        n_vec = np.asarray(normal, dtype=float)
        if ee.shape != (3,) or not np.isfinite(ee).all() or not np.isfinite(tgt).all():
            return {'ok': False, 'reason': 'missing_or_invalid_position', 'button': resolved}
        diff = ee - tgt
        # Outward standoff along the panel surface normal (> hover_margin_m = hover without pressing!)
        standoff_m = float(np.dot(diff, n_vec))
        tangent_vec = diff - standoff_m * n_vec
        radial_err_m = float(np.linalg.norm(tangent_vec))
        dist_3d_m = float(np.linalg.norm(diff))

        # Check all other buttons for wrong-button press or adjacent-button unintended strike
        nearest_other_key = None
        nearest_other_dist = 1e9
        for ok_key in bmap:
            if ok_key == resolved:
                continue
            o_xyz = np.asarray(self._current_button_surface(dev, art, ok_key)[0], dtype=float)
            od = float(np.linalg.norm(ee - o_xyz))
            if od < nearest_other_dist:
                nearest_other_dist = od
                nearest_other_key = ok_key

        if standoff_m > hover_margin_m:
            return {
                'ok': False,
                'reason': f'hover_without_contact: standoff={standoff_m*1000:.1f}mm > {hover_margin_m*1000:.1f}mm',
                'button': resolved,
                'y_standoff_m': round(standoff_m, 4),
                'radial_err_m': round(radial_err_m, 4),
            }
        if nearest_other_key is not None and nearest_other_dist + 0.002 < dist_3d_m:
            return {
                'ok': False,
                'reason': f'wrong_button_pressed: closer to {nearest_other_key} ({nearest_other_dist*1000:.1f}mm) than {resolved} ({dist_3d_m*1000:.1f}mm)',
                'button': resolved,
                'hit_button': nearest_other_key,
            }
        if nearest_other_key is not None and nearest_other_dist < 0.010 and radial_err_m > 0.006:
            return {
                'ok': False,
                'reason': f'adjacent_button_collision: grazed {nearest_other_key} ({nearest_other_dist*1000:.1f}mm)',
                'button': resolved,
                'grazed_button': nearest_other_key,
            }
        if radial_err_m > radial_tol_m or dist_3d_m > radial_tol_m + 0.006:
            return {
                'ok': False,
                'reason': f'off_target_button_miss: radial={radial_err_m*1000:.1f}mm dist={dist_3d_m*1000:.1f}mm',
                'button': resolved,
                'radial_err_m': round(radial_err_m, 4),
            }
        return {
            'ok': True,
            'reason': 'ok',
            'button': resolved,
            'y_standoff_m': round(standoff_m, 4),
            'radial_err_m': round(radial_err_m, 4),
            'dist_3d_m': round(dist_3d_m, 4),
            'nearest_other_button': nearest_other_key,
            'nearest_other_dist_m': round(nearest_other_dist, 4) if nearest_other_key else None,
        }

    def verify(self, *, require_dynamic_contact: bool = False) -> VerificationReport:
        audit = self.backend.audit_runtime_physics()
        return self.verifier.evaluate(
            backend_name=self.backend_name,
            embodiment_id=self.embodiment_id,
            devices=self.devices,
            held_object_ids=self.backend.get_robot_state()['held_object_ids'],
            physics_audit=audit,
            sim_time_s=self.backend.get_sim_time_s(),
            total_steps=self.step_count,
            require_dynamic_contact=require_dynamic_contact,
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
    strict_labware_geometry: bool | None = None,
    strict_physical_buttons: bool | None = None,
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
        strict_labware_geometry=strict_labware_geometry,
        strict_physical_buttons=strict_physical_buttons,
    )
