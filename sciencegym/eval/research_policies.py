"""Zero-Cheating Embodied Research Policies for ScienceGym Co-Evolution (Society 2).

Implements two composable, strictly actor-visible symbolic modules + unified evaluator:
  1. `PublicSafetyShield` (`ScienceShield`):
     Pre-execution symbolic safety & scientific-interlock verifier operating strictly on
     public observations (`obs`), public `scene_ir` metadata, and actor-visible operation
     specifications. Intercepts unsafe / protocol-violating actions BEFORE MuJoCo execution
     so irreversible instrument faults are never triggered, returning structured
     `[SHIELD_INTERCEPT:...]` corrective feedback for closed-loop VLM/LLM recovery.
  2. `MultiRobotHandoffAdvisor` (`HandoffGraphCoordinator`):
     Public topology & ownership coordinator targeting `F3` multi-robot handoff and `F4`
     reach errors across `all_mobile` and `hybrid_workcell` deployments. Auto-repairs
     omitted/invalid `robot_id`, blocks illegal fixed-arm navigation & arm-capacity
     conflicts before execution, catches missing mobile navigation, and injects a compact
     3-5 line dynamic Public Topology & Ownership Hint each ReAct turn.

STRICT ZERO-CHEATING GUARANTEE:
  - NEVER reads ground-truth operation skill plans or calls any Oracle solver.
  - NEVER inspects private verifier/device internals during rollout.
  - Operates exclusively on actor-visible `build_experiment_brief(env)` text, public
    `obs` dicts, public `scene_ir` geometry/topology, public embodiment hardware specs,
    and public operation metadata (`station_id`, `device_id`, `specimen_ids`,
    `requires_ops`, `requires_calibration_of`, `requires_background_of`).
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any

from sciencegym.embodiments.catalog import get_embodiment_spec
from sciencegym.env.sciencegym_env import ScienceGymEnv, make_env
from sciencegym.eval.failure_taxonomy import (
    BenchmarkEpisodeResult,
    classify_episode_failures,
    classify_error_message,
)
from sciencegym.eval.skill_agents import (
    SKILL_API_DOC,
    OpenAICompatClient,
    _encode_rgb_jpeg_b64,
    _normalize_action,
    build_experiment_brief,
    parse_actions_from_response,
)

RESEARCH_AGENT_KINDS: tuple[str, ...] = (
    'baseline_react',
    'shield_react',
    'handoff_react',
    'shield_handoff_react',
    'shield_handoff_vlm',
)

CALIBRATION_BUTTONS: frozenset[str] = frozenset({
    'CAL', 'CALIBRATE', 'TARE', 'ZERO', 'ALIGN',
})
BACKGROUND_BUTTONS: frozenset[str] = frozenset({
    'BACKGROUND', 'REF', 'BASELINE',
})
ACQUISITION_RUN_BUTTONS: frozenset[str] = frozenset({
    'START', 'SCAN', 'MEASURE', 'ACQUIRE', 'RUN', 'SAMPLE', 'CAPTURE', 'ENTER', 'OK / ENTER',
})
CLOSED_LID_REQUIRED_BUTTONS: frozenset[str] = ACQUISITION_RUN_BUTTONS | BACKGROUND_BUTTONS


# ---------------------------------------------------------------------------
# Public Actor-Visible Context (Strict Zero-Cheating Interface)
# ---------------------------------------------------------------------------

@dataclass
class PublicPolicyContext:
    """Actor-visible laboratory topology, instrument specs, and protocol metadata."""

    deployment_mode: str
    stations: list[str]
    benches: dict[str, dict[str, Any]]
    handoff_zones: dict[str, tuple[float, float, float]]
    station_owner: dict[str, str]
    robots_meta: dict[str, dict[str, Any]]
    primary_mobile_id: str
    devices_meta: dict[str, dict[str, Any]]
    specimens_meta: dict[str, dict[str, Any]]
    tools_meta: dict[str, dict[str, Any]]
    operations_meta: dict[str, dict[str, Any]]
    branch_operation_ids: list[str]
    completed_ops: list[str] = field(default_factory=list)
    mounted_specimen_tracker: dict[str, str | None] = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: ScienceGymEnv) -> 'PublicPolicyContext':
        """Construct strictly from actor-visible scene, fleet, and protocol metadata."""
        spec = env.spec
        scene = env.scene_ir
        dp = env.deployment_plan or {}

        benches = {
            b.bench_id: {
                'position_m': tuple(float(v) for v in b.position_m),
                'size_m': tuple(float(v) for v in b.size_m),
            }
            for b in scene.benches
        }
        handoff_zones = {
            st: tuple(float(v) for v in xyz)
            for st, xyz in (scene.handoff_zones or {}).items()
        }

        robots_meta: dict[str, dict[str, Any]] = {}
        if scene.robots:
            for r in scene.robots:
                emb = get_embodiment_spec(r.embodiment_id)
                robots_meta[r.robot_id] = {
                    'robot_id': r.robot_id,
                    'embodiment_id': r.embodiment_id,
                    'role': r.role,
                    'mount_mode': r.mount_mode,
                    'assigned_stations': list(r.assigned_stations),
                    'can_navigate': bool(emb.can_navigate),
                    'num_arms': int(emb.num_arms),
                    'reach_radius_m': float(emb.reach_radius_m),
                    'spawn_xy': tuple(float(v) for v in r.spawn_xy),
                }
            primary_mobile_id = next(
                (rid for rid, rm in robots_meta.items() if rm['can_navigate']),
                scene.robots[0].robot_id,
            )
        else:
            emb = get_embodiment_spec(env.embodiment_id)
            primary_mobile_id = 'robot_0'
            robots_meta[primary_mobile_id] = {
                'robot_id': primary_mobile_id,
                'embodiment_id': env.embodiment_id,
                'role': 'mobile_generalist' if emb.can_navigate else 'fixed_workcell',
                'mount_mode': 'floor',
                'assigned_stations': list(spec.stations),
                'can_navigate': bool(emb.can_navigate),
                'num_arms': int(emb.num_arms),
                'reach_radius_m': float(emb.reach_radius_m),
                'spawn_xy': tuple(float(v) for v in scene.robot_spawn_xy),
            }

        station_owner: dict[str, str] = {}
        raw_owners = dp.get('station_owner') or {}
        for st in spec.stations:
            if st in raw_owners:
                station_owner[st] = str(raw_owners[st])
            else:
                owner = next(
                    (rid for rid, rm in robots_meta.items() if st in rm['assigned_stations']),
                    primary_mobile_id,
                )
                station_owner[st] = owner

        devices_meta: dict[str, dict[str, Any]] = {}
        for d in scene.devices:
            devices_meta[d.device_id] = {
                'device_id': d.device_id,
                'device_type': d.device_type,
                'station_id': d.bench_id,
                'has_lid': bool(d.has_lid),
                'button_labels': [str(b) for b in d.button_labels],
                'position_m': tuple(float(v) for v in d.position_m),
                'size_m': tuple(float(v) for v in d.size_m),
                'port_local_offset_m': None if d.port_local_offset_m is None else tuple(float(v) for v in d.port_local_offset_m),
            }

        specimens_meta = {
            sp.specimen_id: {
                'specimen_id': sp.specimen_id,
                'name': sp.name,
                'kind': sp.kind,
                'is_reference': bool(sp.is_reference),
                'is_control': bool(sp.is_control),
                'initial_station_id': sp.initial_station_id,
            }
            for sp in spec.specimens
        }

        tools_meta = {
            tl.tool_id: {
                'tool_id': tl.tool_id,
                'name': tl.name,
                'kind': tl.kind,
                'home_station_id': tl.home_station_id,
            }
            for tl in spec.tools
        }

        # Strictly copy ONLY actor-visible operation metadata (ZERO skill plans!)
        op_map = spec.operation_map()
        operations_meta: dict[str, dict[str, Any]] = {}
        for op_id in env.branch.operation_ids:
            op = op_map[op_id]
            operations_meta[op_id] = {
                'op_id': op.op_id,
                'title': op.title,
                'station_id': op.station_id,
                'device_id': op.device_id,
                'specimen_ids': list(op.specimen_ids),
                'tool_ids': list(op.tool_ids),
                'requires_ops': list(op.requires_ops),
                'requires_calibration_of': list(op.requires_calibration_of),
                'requires_background_of': list(op.requires_background_of),
                'control_role': op.control_role,
            }

        return cls(
            deployment_mode=str(env.deployment_mode),
            stations=list(spec.stations),
            benches=benches,
            handoff_zones=handoff_zones,
            station_owner=station_owner,
            robots_meta=robots_meta,
            primary_mobile_id=primary_mobile_id,
            devices_meta=devices_meta,
            specimens_meta=specimens_meta,
            tools_meta=tools_meta,
            operations_meta=operations_meta,
            branch_operation_ids=list(env.branch.operation_ids),
            completed_ops=[],
            mounted_specimen_tracker={did: None for did in devices_meta},
        )

    def reset_tracking(self) -> None:
        self.completed_ops = []
        self.mounted_specimen_tracker = {did: None for did in self.devices_meta}

    def record_step_success(self, action: dict[str, Any]) -> None:
        """Update public execution tracker after an environment step succeeds."""
        skill = action.get('skill')
        args = action.get('args') or {}
        if skill == 'complete_op':
            op_id = args.get('op_id')
            if op_id and op_id not in self.completed_ops:
                self.completed_ops.append(str(op_id))
        elif skill == 'mount':
            did = args.get('device_id')
            oid = args.get('object_id')
            if did:
                self.mounted_specimen_tracker[str(did)] = str(oid) if oid else None
        elif skill == 'unmount':
            did = args.get('device_id')
            if did:
                self.mounted_specimen_tracker[str(did)] = None

    def completed_set(self, obs: dict[str, Any] | None = None) -> set[str]:
        done = set(self.completed_ops)
        if obs and isinstance(obs.get('completed_ops'), (list, tuple, set)):
            done.update(str(x) for x in obs['completed_ops'])
        return done

    def nearest_bench(self, xy: tuple[float, float] | list[float]) -> str:
        if not self.benches:
            return self.stations[0] if self.stations else 'ws_0'
        x0 = float(xy[0])
        return min(self.benches.items(), key=lambda kv: abs(kv[1]['position_m'][0] - x0))[0]

    def get_robots_live(self, obs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Return normalized per-robot live public state from `obs`."""
        rs = obs.get('robot_state') or {}
        raw_robots = rs.get('robots')
        out: dict[str, dict[str, Any]] = {}
        if isinstance(raw_robots, dict) and raw_robots:
            for rid, rinfo in raw_robots.items():
                bxy = tuple(float(v) for v in rinfo.get('base_xy', (0.0, 0.0))[:2])
                out[str(rid)] = {
                    'base_xy': bxy,
                    'at_station': self.nearest_bench(bxy),
                    'held_object_ids': list(rinfo.get('held_object_ids') or []),
                    'role': rinfo.get('role') or self.robots_meta.get(rid, {}).get('role', ''),
                    'embodiment_id': rinfo.get('embodiment_id') or self.robots_meta.get(rid, {}).get('embodiment_id', ''),
                }
        else:
            rid = str(rs.get('robot_id') or self.primary_mobile_id)
            bxy = tuple(float(v) for v in rs.get('base_xy', (0.0, 0.0))[:2])
            out[rid] = {
                'base_xy': bxy,
                'at_station': self.nearest_bench(bxy),
                'held_object_ids': list(rs.get('held_object_ids') or []),
                'role': self.robots_meta.get(rid, {}).get('role', 'mobile_generalist'),
                'embodiment_id': str(rs.get('embodiment_id') or self.robots_meta.get(rid, {}).get('embodiment_id', '')),
            }
        return out

    def find_holder(self, object_id: str, obs: dict[str, Any]) -> str | None:
        for rid, rinfo in self.get_robots_live(obs).items():
            if object_id in rinfo['held_object_ids']:
                return rid
        return None

    def get_object_station(self, object_id: str, obs: dict[str, Any]) -> tuple[str, bool]:
        """Map public `obs['objects'][object_id]` to `(station_id, on_handoff_bay)`."""
        objects = obs.get('objects') or {}
        if object_id not in objects:
            if object_id in self.specimens_meta:
                return self.specimens_meta[object_id]['initial_station_id'], False
            if object_id in self.tools_meta:
                return self.tools_meta[object_id]['home_station_id'], False
            return (self.stations[0] if self.stations else 'ws_0'), False
        xyz = objects[object_id]
        st = self.nearest_bench(xyz)
        on_handoff = False
        if st in self.handoff_zones:
            hx, hy, _ = self.handoff_zones[st]
            if abs(float(xyz[0]) - hx) < 0.09 and abs(float(xyz[1]) - hy) < 0.09:
                on_handoff = True
        return st, on_handoff

    def infer_mounted_specimen(self, device_id: str, obs: dict[str, Any]) -> str | None:
        """Infer mounted specimen strictly from public port status, action history, and object positions."""
        dev_obs = (obs.get('devices') or {}).get(device_id) or {}
        if not dev_obs.get('port_occupied', False):
            return None
        tracked = self.mounted_specimen_tracker.get(device_id)
        if tracked and self.find_holder(tracked, obs) is None:
            return tracked
        dmeta = self.devices_meta.get(device_id)
        objects = obs.get('objects') or {}
        if not dmeta or not objects or dmeta.get('port_local_offset_m') is None:
            return tracked
        px = dmeta['position_m'][0] + dmeta['port_local_offset_m'][0]
        py = dmeta['position_m'][1] + dmeta['port_local_offset_m'][1]
        best_oid: str | None = None
        best_d = 0.22
        for oid, xyz in objects.items():
            if self.find_holder(oid, obs) is not None:
                continue
            d = math.hypot(float(xyz[0]) - px, float(xyz[1]) - py)
            if d < best_d:
                best_d = d
                best_oid = oid
        return best_oid

    def best_button(self, device_id: str, candidates: frozenset[str], fallback: str) -> str:
        labels = self.devices_meta.get(device_id, {}).get('button_labels') or []
        for lbl in labels:
            if lbl.strip().upper() in candidates:
                return lbl.strip().upper()
        return fallback

    def find_pipettor_device(self) -> str | None:
        for did, dm in self.devices_meta.items():
            if dm.get('device_type') == 'pipetting_station' or 'pipet' in did.lower():
                return did
        return None


# ---------------------------------------------------------------------------
# Module A: PublicSafetyShield (ScienceShield)
# ---------------------------------------------------------------------------

@dataclass
class ShieldDecision:
    """Result of a pre-execution `PublicSafetyShield` check."""

    allowed: bool
    rule: str | None = None
    reason: str = ''
    suggestion: str = ''

    def format_feedback(self, action: dict[str, Any] | None = None) -> str:
        if self.allowed:
            return ''
        if action is None or action.get('done') or action.get('skill') == 'done':
            act_s = 'done=True'
        else:
            rid = action.get('robot_id', '')
            act_s = f"{rid + ':' if rid else ''}{action.get('skill', '?')}({action.get('args', {})})"
        return f"[SHIELD_INTERCEPT:{self.rule}] Blocked {act_s} — {self.reason} Suggestion: {self.suggestion}"


class PublicSafetyShield:
    """Zero-cheating pre-execution symbolic safety & scientific-interlock verifier (`ScienceShield`).

    Enforces 7 public scientific & physical interlock rules BEFORE simulator execution:
      1. `mount`/`unmount` while `lid_open == False` on a `has_lid` device -> intercept & suggest `open`.
      2. `press_button` (`START`/`SCAN`/`MEASURE`/`ACQUIRE`/`RUN`/`BACKGROUND`/`SAMPLE`/etc.)
         while `lid_open == True` on a `has_lid` device -> intercept & suggest `close`.
         Also intercepts `BACKGROUND`/`BASELINE`/`REF` when a non-reference specimen is mounted.
      3. `mount` into a device with `port_occupied == True` -> intercept & instruct `unmount` first
         (and intercepts `unmount` on an empty port or mismatched mounted specimen).
      4. `press_button` (run/measure buttons) when `calibrated == False` or `background_valid == False`
         -> intercept & remind agent to calibrate / acquire background first.
      5. `aspirate` when tip is dirty/unloaded or contaminated with a different reagent -> intercept
         & remind agent to `change_tip`; or when `volume_ul > available_ul` -> intercept.
         Also intercepts `dispense` when `volume_ul > pipette_state['held_volume_ul']`.
      6. `complete_op` when prerequisite `requires_ops` are incomplete or required calibration /
         background on prerequisite device(s) is still invalid -> intercept.
      7. `done=True` premature termination when remaining ops exist, OR any lid is open, OR any
         port is occupied, OR any robot hand is still holding a specimen -> intercept with full checklist.
    """

    def __init__(self) -> None:
        self.shield_intercept_count: int = 0
        self.intercepts_by_rule: dict[str, int] = {}
        self.history: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.shield_intercept_count = 0
        self.intercepts_by_rule = {}
        self.history = []

    def summary(self) -> dict[str, Any]:
        return {
            'total': self.shield_intercept_count,
            'by_rule': dict(self.intercepts_by_rule),
        }

    def _block(
        self,
        rule: str,
        reason: str,
        suggestion: str,
        action: dict[str, Any] | None = None,
    ) -> ShieldDecision:
        self.shield_intercept_count += 1
        self.intercepts_by_rule[rule] = self.intercepts_by_rule.get(rule, 0) + 1
        self.history.append({
            'rule': rule,
            'skill': (action.get('skill') if action else 'done'),
            'reason': reason,
        })
        return ShieldDecision(allowed=False, rule=rule, reason=reason, suggestion=suggestion)

    def check_done(self, obs: dict[str, Any], public_ctx: PublicPolicyContext) -> ShieldDecision:
        """Rule 7: Block premature `done=True` if ops remain or lab closeout is incomplete."""
        violations: list[str] = []
        suggestions: list[str] = []

        completed = public_ctx.completed_set(obs)
        rem_ops = [oid for oid in public_ctx.branch_operation_ids if oid not in completed]
        if rem_ops:
            violations.append(f'remaining_ops={rem_ops}')
            suggestions.append(f'Complete remaining operations {rem_ops} and call complete_op for each')

        devices_obs = obs.get('devices') or {}
        occ_ports: list[str] = []
        open_lids: list[str] = []
        for did, dst in devices_obs.items():
            dmeta = public_ctx.devices_meta.get(did, {})
            if dst.get('port_occupied', False):
                occ_sp = public_ctx.infer_mounted_specimen(did, obs)
                occ_ports.append(f'{did}({occ_sp})' if occ_sp else did)
                st_id = dmeta.get('station_id', '')
                owner = public_ctx.station_owner.get(st_id, public_ctx.primary_mobile_id)
                lid_note = f'open {did}, ' if (dmeta.get('has_lid') and not dst.get('lid_open')) else ''
                sp_hint = occ_sp or '<mounted_specimen>'
                suggestions.append(f'{owner}: {lid_note}unmount {sp_hint} from {did}, place on {st_id}, then close {did}')
            if dmeta.get('has_lid', False) and dst.get('lid_open', False):
                open_lids.append(did)
                st_id = dmeta.get('station_id', '')
                owner = public_ctx.station_owner.get(st_id, public_ctx.primary_mobile_id)
                suggestions.append(f'{owner}: close {did}')

        if occ_ports:
            violations.append(f'occupied_ports={occ_ports}')
        if open_lids:
            violations.append(f'open_lids={open_lids}')

        held_nonempty: dict[str, list[str]] = {}
        for rid, rinfo in public_ctx.get_robots_live(obs).items():
            if rinfo['held_object_ids']:
                held_nonempty[rid] = list(rinfo['held_object_ids'])
                st_id = rinfo['at_station']
                for oid in rinfo['held_object_ids']:
                    suggestions.append(f'{rid}: place {oid} on {st_id}')
        if held_nonempty:
            violations.append(f'robots_still_holding={held_nonempty}')

        if violations:
            return self._block(
                'rule7_premature_done_closeout',
                'Cannot finish experiment yet — ' + '; '.join(violations) + '.',
                ' | '.join(dict.fromkeys(suggestions)),
                action={'done': True},
            )
        return ShieldDecision(allowed=True)

    def check_action(
        self,
        action: dict[str, Any],
        obs: dict[str, Any],
        public_ctx: PublicPolicyContext,
    ) -> ShieldDecision:
        """Check an LLM-proposed normalized action strictly against public safety/protocol rules."""
        if action.get('done') or action.get('skill') == 'done':
            return self.check_done(obs, public_ctx)

        skill = str(action.get('skill', '')).strip()
        args = action.get('args') or {}
        devices_obs = obs.get('devices') or {}

        # Validate referenced device_id exists in public scene metadata
        if skill in {'open', 'close', 'mount', 'unmount', 'press_button', 'set_parameter', 'read_instrument'}:
            did = str(args.get('device_id', ''))
            if did not in public_ctx.devices_meta and did not in devices_obs:
                return self._block(
                    'unknown_device_id',
                    f'Unknown device_id={did!r}.',
                    f'Use one of the valid laboratory devices: {sorted(public_ctx.devices_meta.keys())}.',
                    action=action,
                )

        # Validate referenced object_id exists in public scene objects
        if skill in {'pick', 'place', 'mount', 'unmount'}:
            oid = str(args.get('object_id', ''))
            if oid not in (obs.get('objects') or {}):
                return self._block(
                    'unknown_object_id',
                    f'Unknown object_id={oid!r}.',
                    f'Use a valid specimen/tool id from: {sorted((obs.get("objects") or {}).keys())}.',
                    action=action,
                )

        # --- Rule 1 & Rule 3: mount / unmount lid & port interlocks ---
        if skill in {'mount', 'unmount'}:
            did = str(args['device_id'])
            oid = str(args['object_id'])
            dmeta = public_ctx.devices_meta.get(did, {})
            dst = devices_obs.get(did) or {}
            st_id = dmeta.get('station_id', '')
            owner = action.get('robot_id') or public_ctx.station_owner.get(st_id, public_ctx.primary_mobile_id)

            # Rule 1: lid_open must be True on has_lid devices
            if dmeta.get('has_lid', False) and not dst.get('lid_open', False):
                return self._block(
                    'rule1_lid_closed_for_mount_unmount',
                    f'Device {did!r} has a lid and lid_open=False; {skill} would trigger an irreversible safety fault.',
                    f'First call {{"skill": "open", "args": {{"device_id": "{did}"}}, "robot_id": "{owner}"}} before {skill}.',
                    action=action,
                )

            # Rule 3: mount into an already occupied port
            if skill == 'mount' and dst.get('port_occupied', False):
                occ_sp = public_ctx.infer_mounted_specimen(did, obs)
                if occ_sp != oid:
                    sp_desc = f' by {occ_sp!r}' if occ_sp else ''
                    unmount_target = occ_sp or '<currently_mounted_specimen>'
                    return self._block(
                        'rule3_port_occupied_for_mount',
                        f'Device {did!r} port is already occupied{sp_desc}; mounting {oid!r} would cause a port collision fault.',
                        f'First unmount {unmount_target!r} from {did!r} (and place it on {st_id!r}) before mounting {oid!r}.',
                        action=action,
                    )

            # Clean companion check for unmount on empty port or mismatched specimen
            if skill == 'unmount':
                if not dst.get('port_occupied', False):
                    return self._block(
                        'rule3_port_empty_for_unmount',
                        f'Device {did!r} port is currently empty (port_occupied=False); cannot unmount {oid!r}.',
                        f'Check live specimens_at for {oid!r} — use pick instead if it is on a bench.',
                        action=action,
                    )
                occ_sp = public_ctx.infer_mounted_specimen(did, obs)
                if occ_sp is not None and occ_sp != oid:
                    return self._block(
                        'rule3_wrong_specimen_for_unmount',
                        f'Device {did!r} currently holds {occ_sp!r}, not {oid!r}.',
                        f'Call unmount with object_id={occ_sp!r} on {did!r}.',
                        action=action,
                    )

        # --- Rule 2 & Rule 4: press_button lid, reference-background, calibration & background interlocks ---
        if skill == 'press_button':
            did = str(args['device_id'])
            btn = str(args.get('button', '')).strip().upper()
            dmeta = public_ctx.devices_meta.get(did, {})
            dst = devices_obs.get(did) or {}
            st_id = dmeta.get('station_id', '')
            owner = action.get('robot_id') or public_ctx.station_owner.get(st_id, public_ctx.primary_mobile_id)

            # Rule 2: lid must be closed before running / measuring / background acquisition
            if btn in CLOSED_LID_REQUIRED_BUTTONS and dmeta.get('has_lid', False) and dst.get('lid_open', False):
                return self._block(
                    'rule2_lid_open_for_press_button',
                    f'Device {did!r} has lid_open=True; pressing {btn!r} with an open lid triggers an irreversible interlock fault.',
                    f'First call {{"skill": "close", "args": {{"device_id": "{did}"}}, "robot_id": "{owner}"}} before pressing {btn!r}.',
                    action=action,
                )

            # Companion check for Rule 2/4: background button with non-reference specimen mounted
            if btn in BACKGROUND_BUTTONS and dst.get('port_occupied', False):
                occ_sp = public_ctx.infer_mounted_specimen(did, obs)
                if occ_sp and occ_sp in public_ctx.specimens_meta and not public_ctx.specimens_meta[occ_sp]['is_reference']:
                    ref_ids = [sid for sid, sm in public_ctx.specimens_meta.items() if sm['is_reference']]
                    ref_hint = f' or mount a [REFERENCE] standard ({ref_ids})' if ref_ids else ''
                    return self._block(
                        'rule4_background_with_non_reference',
                        f'Cannot press {btn!r} on {did!r} while non-reference specimen {occ_sp!r} is mounted.',
                        f'Unmount {occ_sp!r} first (leave port empty{ref_hint}), close lid, then press {btn!r}.',
                        action=action,
                    )

            # Rule 4: calibration & background must be valid before sample/run/scan/measure buttons
            if btn in ACQUISITION_RUN_BUTTONS and btn not in CALIBRATION_BUTTONS and btn not in BACKGROUND_BUTTONS:
                if not dst.get('calibrated', True):
                    cal_btn = public_ctx.best_button(did, CALIBRATION_BUTTONS, 'CALIBRATE')
                    return self._block(
                        'rule4_uncalibrated_for_run',
                        f'Device {did!r} has calibrated=False; pressing {btn!r} before calibration causes an irreversible fault.',
                        f'First calibrate {did!r} via {{"skill": "press_button", "args": {{"device_id": "{did}", "button": "{cal_btn}"}}, "robot_id": "{owner}"}}.',
                        action=action,
                    )
                if not dst.get('background_valid', True):
                    bg_btn = public_ctx.best_button(did, BACKGROUND_BUTTONS, 'BACKGROUND')
                    return self._block(
                        'rule4_invalid_background_for_run',
                        f'Device {did!r} has background_valid=False; pressing {btn!r} before background acquisition causes an irreversible fault.',
                        f'First acquire a valid background on {did!r} (reference standard or empty port, lid closed) via button {bg_btn!r}.',
                        action=action,
                    )

        # --- Rule 5: wet-lab pipetting tip cross-contamination & liquid volume guards ---
        if skill == 'aspirate':
            src_id = str(args['source_id'])
            reagent = str(args['reagent'])
            try:
                vol = float(args['volume_ul'])
            except Exception:
                return self._block(
                    'rule5_invalid_volume',
                    f'Invalid numeric volume_ul={args.get("volume_ul")!r} for aspirate.',
                    'Provide a positive numeric volume_ul within available vessel_liquids_ul.',
                    action=action,
                )

            pip = obs.get('pipette_state') or {}
            last_reagent = pip.get('tip_reagent', pip.get('last_reagent'))
            if 'tip_clean' in pip:
                needs_tip = (not bool(pip.get('tip_clean'))) and (last_reagent != reagent)
            else:
                needs_tip = (last_reagent is not None) and (last_reagent != reagent)

            if needs_tip:
                pip_dev = public_ctx.find_pipettor_device()
                dev_arg = f'{{"device_id": "{pip_dev}"}}' if pip_dev else '{}'
                st_id = public_ctx.devices_meta[pip_dev]['station_id'] if pip_dev and pip_dev in public_ctx.devices_meta else ''
                owner = action.get('robot_id') or (public_ctx.station_owner.get(st_id, public_ctx.primary_mobile_id) if st_id else public_ctx.primary_mobile_id)
                return self._block(
                    'rule5_pipette_cross_contamination',
                    f'Pipette tip is not clean for reagent {reagent!r} (tip_clean={pip.get("tip_clean")}, last_reagent={last_reagent!r}); aspirating would cause cross-contamination.',
                    f'First call {{"skill": "change_tip", "args": {dev_arg}, "robot_id": "{owner}"}} before aspirating {reagent!r}.',
                    action=action,
                )

            vessels = obs.get('vessel_liquids_ul') or {}
            src_liq = vessels.get(src_id) or {}
            avail = float(src_liq.get(reagent, 0.0))
            if vol <= 0.0 or vol > avail + 1e-6:
                alt_sources = [
                    f'{vid}({vmap[reagent]} uL)'
                    for vid, vmap in vessels.items()
                    if isinstance(vmap, dict) and float(vmap.get(reagent, 0.0)) >= vol > 0.0
                ]
                alt_hint = f' Vessels containing {reagent!r}: {alt_sources}.' if alt_sources else f' {src_id!r} contains: {src_liq}.'
                return self._block(
                    'rule5_insufficient_reagent_volume',
                    f'Requested {vol} uL of {reagent!r} from {src_id!r}, but only {avail} uL is available.',
                    f'Reduce volume_ul <= {avail} or select a vessel with sufficient {reagent!r}.{alt_hint}',
                    action=action,
                )

        if skill == 'dispense':
            try:
                vol = float(args['volume_ul'])
            except Exception:
                return self._block(
                    'rule5_invalid_volume',
                    f'Invalid numeric volume_ul={args.get("volume_ul")!r} for dispense.',
                    'Provide a positive numeric volume_ul <= pipette held_volume_ul.',
                    action=action,
                )
            pip = obs.get('pipette_state') or {}
            held_v = float(pip.get('held_volume_ul', 0.0))
            held_r = pip.get('held_reagent')
            if held_r is None or vol <= 0.0 or vol > held_v + 1e-6:
                return self._block(
                    'rule5_dispense_exceeds_held',
                    f'Cannot dispense {vol} uL: pipette currently holds {held_v} uL of {held_r!r}.',
                    f'Aspirate at least {vol} uL of the desired reagent before calling dispense.',
                    action=action,
                )

        # --- Rule 6: complete_op prerequisite ops + required calibration / background ---
        if skill == 'complete_op':
            op_id = str(args['op_id'])
            if op_id not in public_ctx.operations_meta:
                rem = [o for o in public_ctx.branch_operation_ids if o not in public_ctx.completed_set(obs)]
                return self._block(
                    'rule6_unknown_op_id',
                    f'Unknown operation op_id={op_id!r}.',
                    f'Use one of the remaining branch operations: {rem}.',
                    action=action,
                )
            op_meta = public_ctx.operations_meta[op_id]
            completed = public_ctx.completed_set(obs)
            branch_set = set(public_ctx.branch_operation_ids)
            missing_deps = [d for d in op_meta['requires_ops'] if d not in completed and d in branch_set]
            if missing_deps:
                return self._block(
                    'rule6_missing_prereq_ops',
                    f'Cannot complete {op_id!r} because prerequisite operation(s) {missing_deps} are not yet completed.',
                    f'Execute and call complete_op for {missing_deps} before completing {op_id!r}.',
                    action=action,
                )

            req_cal_devs = list(op_meta.get('requires_calibration_of') or [])
            for did in req_cal_devs:
                if did in devices_obs and not devices_obs[did].get('calibrated', True):
                    cal_btn = public_ctx.best_button(did, CALIBRATION_BUTTONS, 'CALIBRATE')
                    return self._block(
                        'rule6_missing_required_calibration',
                        f'Cannot complete {op_id!r}: required calibration on {did!r} is invalid (calibrated=False).',
                        f'Calibrate {did!r} (press {cal_btn!r}) before calling complete_op({op_id!r}).',
                        action=action,
                    )

            req_bg_devs = list(op_meta.get('requires_background_of') or [])
            for did in req_bg_devs:
                if did in devices_obs and not devices_obs[did].get('background_valid', True):
                    bg_btn = public_ctx.best_button(did, BACKGROUND_BUTTONS, 'BACKGROUND')
                    return self._block(
                        'rule6_missing_required_background',
                        f'Cannot complete {op_id!r}: required background on {did!r} is invalid (background_valid=False).',
                        f'Acquire a valid background on {did!r} (press {bg_btn!r} with closed lid & reference/empty port) before completing {op_id!r}.',
                        action=action,
                    )

        return ShieldDecision(allowed=True)


ScienceShield = PublicSafetyShield


# ---------------------------------------------------------------------------
# Module B: MultiRobotHandoffAdvisor (Handoff-Graph Coordinator)
# ---------------------------------------------------------------------------

@dataclass
class HandoffDecision:
    """Result of `MultiRobotHandoffAdvisor.validate_and_repair_action`."""

    allowed: bool
    action: dict[str, Any]
    was_repaired: bool = False
    repair_note: str = ''
    rule: str | None = None
    reason: str = ''
    suggestion: str = ''

    def format_feedback(self) -> str:
        if self.allowed:
            return f'[HANDOFF_REPAIR] {self.repair_note}' if self.was_repaired else ''
        rid = self.action.get('robot_id', '')
        act_s = f"{rid + ':' if rid else ''}{self.action.get('skill', '?')}({self.action.get('args', {})})"
        return f'[HANDOFF_ADVISOR:{self.rule}] Blocked {act_s} — {self.reason} Suggestion: {self.suggestion}'


class MultiRobotHandoffAdvisor:
    """Zero-cheating Multi-Robot Handoff & Ownership Coordinator (`HandoffGraphCoordinator`).

    Uses strictly public `station_owner`, `handoff_zones`, `robots` (`at_station`, `holding`,
    hardware `num_arms`/`can_navigate`/`reach_radius_m`), and `specimens_at` to:
      1. Auto-validate & repair omitted or invalid `robot_id` before execution (routing
         station-local device actions to the owning robot, auto-adding `slot='handoff'`
         when `mobile_0` drops onto a fixed-arm station, and blocking illegal `navigate`
         by any fixed-base robot before wasting a step/error).
      2. Detect single-arm / dual-arm hand-full conflicts BEFORE `pick`/`unmount`, and
         catch `place`/`mount` when the target specimen is not held by the acting robot
         (or needs cross-station Handoff Bay transfer) as well as missing `navigate` by
         `mobile_0` before F4 reach errors occur.
      3. Inject a compact 3-5 line dynamic Public Topology & Ownership Hint into each
         ReAct turn showing the next ready op's station owner, specimen location, exact
         legal Handoff Bay transfer sequence if cross-station, and live arm occupancy.
    """

    def __init__(self) -> None:
        self.blocked_count: int = 0
        self.repaired_count: int = 0
        self.blocked_by_rule: dict[str, int] = {}
        self.repaired_by_rule: dict[str, int] = {}

    def reset(self) -> None:
        self.blocked_count = 0
        self.repaired_count = 0
        self.blocked_by_rule = {}
        self.repaired_by_rule = {}

    def summary(self) -> dict[str, Any]:
        return {
            'total_blocked': self.blocked_count,
            'total_repaired': self.repaired_count,
            'blocked_by_rule': dict(self.blocked_by_rule),
            'repaired_by_rule': dict(self.repaired_by_rule),
        }

    def _block(self, action: dict[str, Any], rule: str, reason: str, suggestion: str) -> HandoffDecision:
        self.blocked_count += 1
        self.blocked_by_rule[rule] = self.blocked_by_rule.get(rule, 0) + 1
        return HandoffDecision(
            allowed=False,
            action=action,
            rule=rule,
            reason=reason,
            suggestion=suggestion,
        )

    def _repair(self, new_action: dict[str, Any], rule: str, note: str) -> HandoffDecision:
        self.repaired_count += 1
        self.repaired_by_rule[rule] = self.repaired_by_rule.get(rule, 0) + 1
        return HandoffDecision(
            allowed=True,
            action=new_action,
            was_repaired=True,
            repair_note=note,
            rule=rule,
        )

    @staticmethod
    def _is_mobile_in_reach(
        mobile_id: str,
        target_station: str,
        target_xy: tuple[float, float] | None,
        robots_live: dict[str, dict[str, Any]],
        public_ctx: PublicPolicyContext,
    ) -> bool:
        r_live = robots_live.get(mobile_id)
        if not r_live:
            return True
        if target_xy is not None:
            bx, by = r_live['base_xy']
            reach = public_ctx.robots_meta.get(mobile_id, {}).get('reach_radius_m', 0.92)
            # Small safety margin matching embodiment horizontal reach check
            return math.hypot(float(target_xy[0]) - bx, float(target_xy[1]) - by) <= reach - 0.01
        return r_live['at_station'] == target_station

    def _transfer_sequence_str(
        self,
        oid: str,
        cur_st: str,
        on_handoff: bool,
        holder: str | None,
        dst_st: str,
        public_ctx: PublicPolicyContext,
    ) -> str:
        """Build exact legal multi-robot transfer steps strictly from public topology."""
        mob = public_ctx.primary_mobile_id
        src_owner = public_ctx.station_owner.get(cur_st, mob)
        dst_owner = public_ctx.station_owner.get(dst_st, mob)

        if holder is not None:
            if holder == dst_owner:
                if holder == mob:
                    return f'{mob} nav {dst_st} (already holding {oid})'
                return f'{holder} already holds {oid} at {dst_st}'
            if holder == mob:
                if dst_owner != mob and dst_st in public_ctx.handoff_zones:
                    return (
                        f'(1) {mob} nav {dst_st} -> place {oid} at {dst_st} slot="handoff"; '
                        f'(2) {dst_owner} pick {oid} from {dst_st} handoff'
                    )
                return f'{mob} nav {dst_st} -> place/mount {oid}'
            # holder is a fixed arm != dst_owner
            h_st = (public_ctx.robots_meta.get(holder, {}).get('assigned_stations') or [cur_st])[0]
            if dst_owner == mob:
                return (
                    f'(1) {holder} place {oid} at {h_st} slot="handoff"; '
                    f'(2) {mob} nav {h_st} -> pick {oid} -> nav {dst_st}'
                )
            return (
                f'(1) {holder} place {oid} at {h_st} slot="handoff"; '
                f'(2) {mob} nav {h_st} -> pick {oid} -> nav {dst_st} -> place at {dst_st} slot="handoff"; '
                f'(3) {dst_owner} pick {oid} from {dst_st} handoff'
            )

        # Specimen is sitting on a bench (not held)
        if cur_st == dst_st:
            if dst_owner == mob:
                return f'{mob} nav {dst_st} -> pick {oid}'
            return f'{dst_owner} pick {oid} at {dst_st}'

        steps: list[str] = []
        if src_owner != mob:
            if not on_handoff:
                steps.append(f'{src_owner} pick {oid} -> place at {cur_st} slot="handoff"')
            steps.append(f'{mob} nav {cur_st} -> pick {oid} -> nav {dst_st}')
        else:
            steps.append(f'{mob} nav {cur_st} -> pick {oid} -> nav {dst_st}')

        if dst_owner != mob and dst_st in public_ctx.handoff_zones:
            steps.append(f'{mob} place {oid} at {dst_st} slot="handoff" -> {dst_owner} pick {oid}')
        return ' -> '.join(steps)

    def validate_and_repair_action(
        self,
        action: dict[str, Any],
        obs: dict[str, Any],
        public_ctx: PublicPolicyContext,
    ) -> HandoffDecision:
        """Validate/repair robot assignment, handoff legality, reach, and arm capacity."""
        act = copy.deepcopy(action)
        skill = str(act.get('skill', '')).strip()
        args = act.setdefault('args', {})
        raw_rid = act.get('robot_id')
        valid_rids = set(public_ctx.robots_meta.keys())
        mob = public_ctx.primary_mobile_id
        robots_live = public_ctx.get_robots_live(obs)

        if skill in {'complete_op', 'wait_process', 'done'}:
            if raw_rid and raw_rid not in valid_rids:
                act['robot_id'] = mob
                return self._repair(act, 'robot_id_repaired', f'Repaired invalid robot_id={raw_rid!r} -> {mob!r} for {skill}.')
            return HandoffDecision(allowed=True, action=act)

        # --- 1. navigate ---
        if skill == 'navigate':
            st = str(args.get('station_id', ''))
            if st not in public_ctx.benches:
                return self._block(
                    act,
                    'unknown_station_id',
                    f'Unknown station_id={st!r}.',
                    f'Navigate to one of: {sorted(public_ctx.benches.keys())}.',
                )
            if raw_rid in valid_rids and not public_ctx.robots_meta[raw_rid]['can_navigate']:
                owned = public_ctx.robots_meta[raw_rid]['assigned_stations']
                return self._block(
                    act,
                    'fixed_arm_cannot_navigate',
                    f'Robot {raw_rid!r} is a fixed-base arm bolted to {owned} and CANNOT navigate.',
                    f'Only {mob!r} can navigate between stations; use slot="handoff" on {owned} to transfer specimens.',
                )
            if not raw_rid or raw_rid not in valid_rids:
                if not public_ctx.robots_meta[mob]['can_navigate']:
                    return self._block(
                        act,
                        'fixed_arm_cannot_navigate',
                        f'No mobile robot available to navigate to {st!r}.',
                        'Perform local operations on the assigned bench only.',
                    )
                act['robot_id'] = mob
                return self._repair(act, 'robot_id_repaired', f'Assigned {mob!r} to navigate to {st!r}.')
            return HandoffDecision(allowed=True, action=act)

        # --- 2. Device-targeted skills (open, close, press_button, set_parameter, read_instrument, change_tip) ---
        if skill in {'open', 'close', 'press_button', 'set_parameter', 'read_instrument', 'change_tip'}:
            did = str(args.get('device_id', '')) if args.get('device_id') else None
            if did and did in public_ctx.devices_meta:
                dmeta = public_ctx.devices_meta[did]
                target_st = dmeta['station_id']
                owner = public_ctx.station_owner.get(target_st, mob)
                target_xy = (dmeta['position_m'][0], dmeta['position_m'][1])
            else:
                target_st = public_ctx.stations[0] if public_ctx.stations else 'ws_0'
                owner = public_ctx.station_owner.get(target_st, mob)
                target_xy = None

            needs_physical_reach = skill in {'open', 'close', 'press_button'} or (
                skill == 'change_tip' and did is not None and did in public_ctx.devices_meta
            )
            repaired_msg = ''
            if not raw_rid or raw_rid not in valid_rids:
                act['robot_id'] = owner
                repaired_msg = f'Assigned owning robot {owner!r} for {skill} on {did or target_st!r}.'
            elif raw_rid != owner:
                if not public_ctx.robots_meta[owner]['can_navigate']:
                    # Target station is owned by a fixed arm bolted right in front of the device -> safe auto-route!
                    act['robot_id'] = owner
                    repaired_msg = (
                        f'Routed {skill} on {did or target_st!r} (station {target_st!r}) from {raw_rid!r} -> owner {owner!r}.'
                    )
                else:
                    # Target station is mobile-owned, but agent passed a fixed arm
                    if needs_physical_reach and not self._is_mobile_in_reach(mob, target_st, target_xy, robots_live, public_ctx):
                        cur_st = robots_live.get(mob, {}).get('at_station', '?')
                        return self._block(
                            act,
                            'fixed_arm_wrong_station',
                            f'Device {did or target_st!r} is on mobile-owned station {target_st!r} (unreachable by {raw_rid!r}), and {mob!r} is currently at {cur_st!r}.',
                            f'Have {mob!r} navigate to {target_st!r} first, then execute {skill} with robot_id={mob!r}.',
                        )
                    act['robot_id'] = owner
                    repaired_msg = f'Routed {skill} on {did or target_st!r} from {raw_rid!r} -> owner {owner!r}.'

            eff_rid = str(act['robot_id'])
            if needs_physical_reach and eff_rid == mob and public_ctx.robots_meta[mob]['can_navigate']:
                if not self._is_mobile_in_reach(mob, target_st, target_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r} and out of reach of {did or target_st!r} at {target_st!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{target_st}"}}, "robot_id": "{mob}"}}.',
                    )

            if repaired_msg:
                return self._repair(act, 'robot_id_repaired', repaired_msg)
            return HandoffDecision(allowed=True, action=act)

        # --- 3. Pipetting skills (aspirate, dispense) ---
        if skill in {'aspirate', 'dispense'}:
            vid = str(args.get('source_id') if skill == 'aspirate' else args.get('target_id', ''))
            if vid not in (obs.get('objects') or {}):
                return HandoffDecision(allowed=True, action=act)
            v_st, _ = public_ctx.get_object_station(vid, obs)
            owner = public_ctx.station_owner.get(v_st, mob)
            v_xyz = (obs.get('objects') or {})[vid]
            v_xy = (float(v_xyz[0]), float(v_xyz[1]))

            repaired_msg = ''
            if not raw_rid or raw_rid not in valid_rids or raw_rid != owner:
                if owner != mob:
                    act['robot_id'] = owner
                    repaired_msg = f'Routed {skill} on {vid!r} at {v_st!r} -> station owner {owner!r}.'
                elif self._is_mobile_in_reach(mob, v_st, v_xy, robots_live, public_ctx):
                    act['robot_id'] = mob
                    repaired_msg = f'Routed {skill} on {vid!r} at {v_st!r} -> {mob!r}.'
                else:
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'Vessel {vid!r} is at {v_st!r} (owned by {mob!r}), but {mob!r} is at {cur_st!r}.',
                        f'Call navigate(station_id="{v_st}") with {mob!r} before {skill}.',
                    )
            eff_rid = str(act['robot_id'])
            if eff_rid == mob and public_ctx.robots_meta[mob]['can_navigate']:
                if not self._is_mobile_in_reach(mob, v_st, v_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r}, out of reach of vessel {vid!r} at {v_st!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{v_st}"}}, "robot_id": "{mob}"}}.',
                    )
            if repaired_msg:
                return self._repair(act, 'robot_id_repaired', repaired_msg)
            return HandoffDecision(allowed=True, action=act)

        # --- 4. pick (ownership, handoff legality, arm-capacity conflict, reach) ---
        if skill == 'pick':
            oid = str(args.get('object_id', ''))
            if oid not in (obs.get('objects') or {}):
                return HandoffDecision(allowed=True, action=act)
            holder = public_ctx.find_holder(oid, obs)
            if holder is not None:
                return self._block(
                    act,
                    'object_already_held',
                    f'Specimen {oid!r} is already held by {holder!r}.',
                    f'Do not pick {oid!r} again; proceed directly with {holder!r} (mount or place/handoff).',
                )
            obj_st, on_handoff = public_ctx.get_object_station(oid, obs)
            st_owner = public_ctx.station_owner.get(obj_st, mob)
            obj_xyz = (obs.get('objects') or {})[oid]
            obj_xy = (float(obj_xyz[0]), float(obj_xyz[1]))

            repaired_msg = ''
            if not raw_rid or raw_rid not in valid_rids:
                act['robot_id'] = st_owner
                repaired_msg = f'Assigned station owner {st_owner!r} to pick {oid!r} at {obj_st!r}.'
            else:
                # Explicitly provided robot_id
                if raw_rid == mob and st_owner != mob:
                    if not on_handoff:
                        return self._block(
                            act,
                            'fixed_station_requires_handoff_pick',
                            f'{oid!r} is on fixed-arm station {obj_st!r} (owned by {st_owner!r}), NOT on the Handoff Bay.',
                            f'First have {st_owner!r} pick {oid!r} and place it at {obj_st!r} with slot="handoff", then {mob!r} navigates to {obj_st!r} and picks it.',
                        )
                elif raw_rid != st_owner and raw_rid != mob:
                    owned = public_ctx.robots_meta[raw_rid]['assigned_stations']
                    return self._block(
                        act,
                        'fixed_arm_wrong_station',
                        f'Fixed arm {raw_rid!r} (stations {owned}) cannot reach {oid!r} at {obj_st!r} (owned by {st_owner!r}).',
                        f'Use {st_owner!r} to manipulate {oid!r} at {obj_st!r} (and transfer via Handoff Bay if needed).',
                    )
                elif raw_rid != mob and st_owner == mob:
                    owned = public_ctx.robots_meta[raw_rid]['assigned_stations']
                    return self._block(
                        act,
                        'fixed_arm_wrong_station',
                        f'Fixed arm {raw_rid!r} (stations {owned}) cannot reach {oid!r} at mobile-owned station {obj_st!r}.',
                        f'Have {mob!r} navigate to {obj_st!r} and pick {oid!r}.',
                    )

            eff_rid = str(act['robot_id'])
            # Check arm capacity conflict BEFORE pick
            r_live = robots_live.get(eff_rid)
            max_arms = public_ctx.robots_meta.get(eff_rid, {}).get('num_arms', 1)
            if r_live and len(r_live['held_object_ids']) >= max_arms:
                held_list = r_live['held_object_ids']
                place_st = (public_ctx.robots_meta[eff_rid]['assigned_stations'] or [r_live['at_station']])[0] if not public_ctx.robots_meta[eff_rid]['can_navigate'] else r_live['at_station']
                return self._block(
                    act,
                    'hand_full_conflict',
                    f'{eff_rid!r} has only {max_arms} arm(s) and is already holding {held_list}.',
                    f'First call {{"skill": "place", "args": {{"object_id": "{held_list[0]}", "station_id": "{place_st}"}}, "robot_id": "{eff_rid}"}} before picking {oid!r}.',
                )

            if eff_rid == mob and public_ctx.robots_meta[mob]['can_navigate']:
                if not self._is_mobile_in_reach(mob, obj_st, obj_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r} and out of reach of {oid!r} at {obj_st!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{obj_st}"}}, "robot_id": "{mob}"}} before picking {oid!r}.',
                    )

            if repaired_msg:
                return self._repair(act, 'robot_id_repaired', repaired_msg)
            return HandoffDecision(allowed=True, action=act)

        # --- 5. unmount (ownership, arm-capacity conflict, reach) ---
        if skill == 'unmount':
            did = str(args.get('device_id', ''))
            oid = str(args.get('object_id', ''))
            if did not in public_ctx.devices_meta:
                return HandoffDecision(allowed=True, action=act)
            dmeta = public_ctx.devices_meta[did]
            dev_st = dmeta['station_id']
            dev_owner = public_ctx.station_owner.get(dev_st, mob)
            dev_xy = (dmeta['position_m'][0], dmeta['position_m'][1])

            repaired_msg = ''
            if not raw_rid or raw_rid not in valid_rids:
                act['robot_id'] = dev_owner
                repaired_msg = f'Assigned owner {dev_owner!r} to unmount {oid!r} from {did!r}.'
            elif raw_rid != dev_owner:
                if dev_owner != mob:
                    act['robot_id'] = dev_owner
                    repaired_msg = f'Routed unmount on {did!r} (owned by {dev_owner!r}) from {raw_rid!r} -> {dev_owner!r}.'
                else:
                    return self._block(
                        act,
                        'fixed_arm_wrong_station',
                        f'Device {did!r} at {dev_st!r} is owned by {mob!r}, not {raw_rid!r}.',
                        f'Have {mob!r} navigate to {dev_st!r} and unmount {oid!r} from {did!r}.',
                    )

            eff_rid = str(act['robot_id'])
            r_live = robots_live.get(eff_rid)
            max_arms = public_ctx.robots_meta.get(eff_rid, {}).get('num_arms', 1)
            if r_live and len(r_live['held_object_ids']) >= max_arms and oid not in r_live['held_object_ids']:
                held_list = r_live['held_object_ids']
                place_st = dev_st if not public_ctx.robots_meta[eff_rid]['can_navigate'] else r_live['at_station']
                return self._block(
                    act,
                    'hand_full_conflict',
                    f'{eff_rid!r} has only {max_arms} arm(s) and is already holding {held_list}; cannot unmount {oid!r}.',
                    f'First call {{"skill": "place", "args": {{"object_id": "{held_list[0]}", "station_id": "{place_st}"}}, "robot_id": "{eff_rid}"}} before unmounting {oid!r}.',
                )

            if eff_rid == mob and public_ctx.robots_meta[mob]['can_navigate']:
                if not self._is_mobile_in_reach(mob, dev_st, dev_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r} and out of reach of {did!r} at {dev_st!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{dev_st}"}}, "robot_id": "{mob}"}} before unmounting.',
                    )

            if repaired_msg:
                return self._repair(act, 'robot_id_repaired', repaired_msg)
            return HandoffDecision(allowed=True, action=act)

        # --- 6. mount (holder verification + cross-station handoff guidance + reach) ---
        if skill == 'mount':
            did = str(args.get('device_id', ''))
            oid = str(args.get('object_id', ''))
            if did not in public_ctx.devices_meta or oid not in (obs.get('objects') or {}):
                return HandoffDecision(allowed=True, action=act)
            dmeta = public_ctx.devices_meta[did]
            dev_st = dmeta['station_id']
            dev_owner = public_ctx.station_owner.get(dev_st, mob)
            dev_xy = (dmeta['position_m'][0], dmeta['position_m'][1])

            holder = public_ctx.find_holder(oid, obs)
            if holder is None:
                cur_st, on_hf = public_ctx.get_object_station(oid, obs)
                seq = self._transfer_sequence_str(oid, cur_st, on_hf, None, dev_st, public_ctx)
                return self._block(
                    act,
                    'object_not_held',
                    f'Cannot mount {oid!r} into {did!r}: no robot is currently holding {oid!r} (sitting at {cur_st!r}{" [handoff]" if on_hf else ""}).',
                    f'Acquire {oid!r} with {dev_owner!r} first: {seq}.',
                )

            if holder != dev_owner:
                cur_st, on_hf = public_ctx.get_object_station(oid, obs)
                seq = self._transfer_sequence_str(oid, cur_st, on_hf, holder, dev_st, public_ctx)
                return self._block(
                    act,
                    'handoff_required_before_mount',
                    f'{holder!r} holds {oid!r}, but {did!r} at {dev_st!r} is owned by {dev_owner!r}.',
                    f'Transfer {oid!r} via Handoff Bay first: {seq}, then {dev_owner!r} mounts into {did!r}.',
                )

            repaired_msg = ''
            if raw_rid != dev_owner:
                act['robot_id'] = dev_owner
                repaired_msg = f'Assigned holder/owner {dev_owner!r} to mount {oid!r} into {did!r}.'

            if dev_owner == mob and public_ctx.robots_meta[mob]['can_navigate']:
                if not self._is_mobile_in_reach(mob, dev_st, dev_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r} and out of reach of {did!r} at {dev_st!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{dev_st}"}}, "robot_id": "{mob}"}} before mounting.',
                    )

            if repaired_msg:
                return self._repair(act, 'robot_id_repaired', repaired_msg)
            return HandoffDecision(allowed=True, action=act)

        # --- 7. place (holder verification + cross-station handoff enforcement + auto slot='handoff') ---
        if skill == 'place':
            oid = str(args.get('object_id', ''))
            if oid not in (obs.get('objects') or {}):
                return HandoffDecision(allowed=True, action=act)
            holder = public_ctx.find_holder(oid, obs)
            if holder is None:
                cur_st, on_hf = public_ctx.get_object_station(oid, obs)
                return self._block(
                    act,
                    'object_not_held',
                    f'Cannot place {oid!r}: no robot is holding it (already resting at {cur_st!r}{" [handoff]" if on_hf else ""}).',
                    f'Skip place or pick {oid!r} first if you intend to relocate it.',
                )

            dst_st = str(args.get('station_id') or public_ctx.stations[0])
            if dst_st not in public_ctx.benches:
                return self._block(
                    act,
                    'unknown_station_id',
                    f'Unknown station_id={dst_st!r} for place.',
                    f'Use one of: {sorted(public_ctx.benches.keys())}.',
                )
            dst_owner = public_ctx.station_owner.get(dst_st, mob)
            repaired_notes: list[str] = []

            if raw_rid != holder:
                # Only auto-repair robot_id to holder if holder can actually place at dst_st
                h_meta = public_ctx.robots_meta[holder]
                if (not h_meta['can_navigate']) and (dst_st not in h_meta['assigned_stations']):
                    cur_st, on_hf = public_ctx.get_object_station(oid, obs)
                    seq = self._transfer_sequence_str(oid, cur_st, on_hf, holder, dst_st, public_ctx)
                    return self._block(
                        act,
                        'wrong_holder_for_place',
                        f'{oid!r} is held by {holder!r} (fixed to {h_meta["assigned_stations"]}), not {raw_rid!r}, and cannot be placed directly at {dst_st!r}.',
                        f'Transfer via Handoff Bay: {seq}.',
                    )
                act['robot_id'] = holder
                repaired_notes.append(f'Assigned actual holder {holder!r} to place {oid!r}.')

            eff_rid = holder
            h_meta = public_ctx.robots_meta[eff_rid]
            if (not h_meta['can_navigate']) and (dst_st not in h_meta['assigned_stations']):
                own_st = h_meta['assigned_stations'][0]
                return self._block(
                    act,
                    'fixed_arm_cross_station_place',
                    f'Fixed arm {eff_rid!r} is bolted to {own_st!r} and cannot place {oid!r} directly at {dst_st!r}.',
                    f'First have {eff_rid!r} place {oid!r} at {own_st!r} with slot="handoff", then {mob!r} picks and transports it to {dst_st!r}.',
                )

            if eff_rid == mob and dst_owner != mob and dst_st in public_ctx.handoff_zones:
                if args.get('slot') != 'handoff':
                    args['slot'] = 'handoff'
                    repaired_notes.append(f'Auto-set slot="handoff" for {mob!r} delivery onto fixed-arm station {dst_st!r}.')

            if eff_rid == mob and h_meta['can_navigate']:
                target_xy: tuple[float, float] | None
                if args.get('slot') == 'handoff' and dst_st in public_ctx.handoff_zones:
                    hx, hy, _ = public_ctx.handoff_zones[dst_st]
                    target_xy = (hx, hy)
                else:
                    bx, by, _ = public_ctx.benches[dst_st]['position_m']
                    target_xy = (bx, by - 0.25)
                if not self._is_mobile_in_reach(mob, dst_st, target_xy, robots_live, public_ctx):
                    cur_st = robots_live.get(mob, {}).get('at_station', '?')
                    return self._block(
                        act,
                        'mobile_not_at_station',
                        f'{mob!r} is at {cur_st!r} and out of reach of {dst_st!r} to place {oid!r}.',
                        f'First call {{"skill": "navigate", "args": {{"station_id": "{dst_st}"}}, "robot_id": "{mob}"}} before placing.',
                    )

            if repaired_notes:
                rule = 'auto_handoff_slot' if any('slot="handoff"' in n for n in repaired_notes) else 'robot_id_repaired'
                return self._repair(act, rule, ' '.join(repaired_notes))
            return HandoffDecision(allowed=True, action=act)

        return HandoffDecision(allowed=True, action=act)

    def build_topology_hint(self, obs: dict[str, Any], public_ctx: PublicPolicyContext) -> str:
        """Build a compact 3-5 line dynamic Public Topology & Ownership Hint (ZERO `op.skills`)."""
        completed = public_ctx.completed_set(obs)
        branch_set = set(public_ctx.branch_operation_ids)
        rem_ops = [oid for oid in public_ctx.branch_operation_ids if oid not in completed]
        robots_live = public_ctx.get_robots_live(obs)
        mob = public_ctx.primary_mobile_id
        devices_obs = obs.get('devices') or {}

        lines: list[str] = []

        # Line 1: Fleet & arm capacity snapshot
        arm_parts = []
        for rid in sorted(public_ctx.robots_meta.keys()):
            rm = public_ctx.robots_meta[rid]
            rl = robots_live.get(rid, {'at_station': '?', 'held_object_ids': []})
            held = rl['held_object_ids']
            cap = rm['num_arms']
            full_tag = ' FULL!' if len(held) >= cap else ''
            loc_tag = f'@{rl["at_station"]}' if rm['can_navigate'] else f'fixed:{rm["assigned_stations"]}'
            arm_parts.append(f'{rid}({loc_tag}, hold {len(held)}/{cap}={held}{full_tag})')
        lines.append('FLEET STATUS: ' + ' | '.join(arm_parts))

        if not rem_ops:
            # Closeout checklist hint
            todo: list[str] = []
            for did, dst in devices_obs.items():
                dm = public_ctx.devices_meta.get(did, {})
                owner = public_ctx.station_owner.get(dm.get('station_id', ''), mob)
                if dst.get('port_occupied'):
                    sp = public_ctx.infer_mounted_specimen(did, obs) or '<specimen>'
                    todo.append(f'{owner}: unmount {sp} from {did} & place')
                if dm.get('has_lid') and dst.get('lid_open'):
                    todo.append(f'{owner}: close {did}')
            for rid, rl in robots_live.items():
                for oid in rl['held_object_ids']:
                    todo.append(f'{rid}: place {oid} on {rl["at_station"]}')
            if todo:
                lines.append('CLOSEOUT REQUIRED BEFORE done=true: ' + '; '.join(todo[:6]))
            else:
                lines.append('CLOSEOUT COMPLETE: All ops done, all lids closed, ports unloaded, hands empty -> set done=true.')
            return '\n'.join(lines)

        # Find next ready unsatisfied operation(s)
        ready_ops = [
            oid for oid in rem_ops
            if all(dep in completed for dep in public_ctx.operations_meta[oid]['requires_ops'] if dep in branch_set)
        ]
        next_op_id = ready_ops[0] if ready_ops else rem_ops[0]
        op = public_ctx.operations_meta[next_op_id]
        st = op['station_id']
        st_owner = public_ctx.station_owner.get(st, mob)
        dev_id = op['device_id']

        dev_note = ''
        if dev_id and dev_id in devices_obs:
            ds = devices_obs[dev_id]
            dm = public_ctx.devices_meta.get(dev_id, {})
            dev_note = (
                f' | dev={dev_id}(has_lid={dm.get("has_lid")}, lid_open={ds.get("lid_open")}, '
                f'port_occ={ds.get("port_occupied")}, cal={ds.get("calibrated")}, bg={ds.get("background_valid")})'
            )
        lines.append(f'NEXT READY OP: {next_op_id} @ station={st} (owner={st_owner}){dev_note}')

        # Specimen routing & handoff hint (up to 2 lines to stay compact)
        transfer_lines: list[str] = []
        for sp_id in op['specimen_ids'][:3]:
            holder = public_ctx.find_holder(sp_id, obs)
            cur_st, on_hf = public_ctx.get_object_station(sp_id, obs)
            cur_owner = public_ctx.station_owner.get(cur_st, mob)
            if holder == st_owner:
                transfer_lines.append(f'  * {sp_id}: already held by owner {st_owner}')
            elif holder is not None or cur_st != st:
                seq = self._transfer_sequence_str(sp_id, cur_st, on_hf, holder, st, public_ctx)
                loc = f'held by {holder}' if holder else f'at {cur_st}{"(handoff)" if on_hf else ""}[owner={cur_owner}]'
                transfer_lines.append(f'  * {sp_id} ({loc} -> {st}[{st_owner}]): {seq}')
            else:
                hf_tag = ' (on handoff bay)' if on_hf else ''
                transfer_lines.append(f'  * {sp_id}: local at {st}{hf_tag} (owner={st_owner})')
        if transfer_lines:
            lines.append('SPECIMEN ROUTING:\n' + '\n'.join(transfer_lines))

        # Concise prereq reminder if calibration/background invalid on target or required device
        prereq_notes: list[str] = []
        for cid in op['requires_calibration_of']:
            if cid in devices_obs and not devices_obs[cid].get('calibrated', True):
                cbtn = public_ctx.best_button(cid, CALIBRATION_BUTTONS, 'CALIBRATE')
                prereq_notes.append(f'{cid} needs calibration ({cbtn})')
        for bid in op['requires_background_of']:
            if bid in devices_obs and not devices_obs[bid].get('background_valid', True):
                bbtn = public_ctx.best_button(bid, BACKGROUND_BUTTONS, 'BACKGROUND')
                prereq_notes.append(f'{bid} needs background ({bbtn}, closed lid, ref/empty port)')
        if prereq_notes:
            lines.append('INTERLOCK REMINDER: ' + '; '.join(prereq_notes))

        return '\n'.join(lines)


HandoffGraphCoordinator = MultiRobotHandoffAdvisor


# ---------------------------------------------------------------------------
# Zero-Cheating State Summary & Unified Research Policy Episode Evaluator
# ---------------------------------------------------------------------------

def summarize_public_state_from_context(obs: dict[str, Any], public_ctx: PublicPolicyContext) -> str:
    """Compact actor-visible observation JSON strictly from `obs` and `public_ctx` (no verifier peeking)."""
    obj_loc = {}
    for oid in (obs.get('objects') or {}):
        st, on_hf = public_ctx.get_object_station(oid, obs)
        obj_loc[oid] = f'{st}{"(handoff)" if on_hf else ""}'

    rob_s = {
        rid: {'at_station': rinfo['at_station'], 'holding': rinfo['held_object_ids']}
        for rid, rinfo in public_ctx.get_robots_live(obs).items()
    }

    dev_s = {}
    for did, st in (obs.get('devices') or {}).items():
        dev_s[did] = {
            'lid_open': st.get('lid_open', False),
            'port_occupied': st.get('port_occupied', False),
            'cal': st.get('calibrated', True),
            'bg': st.get('background_valid', True),
            'params': st.get('parameters', {}),
        }

    done_ops = list(public_ctx.completed_ops)
    done_set = set(done_ops)
    rem_ops = [o for o in public_ctx.branch_operation_ids if o not in done_set]
    liq = {k: v for k, v in (obs.get('vessel_liquids_ul') or {}).items() if v}

    return json.dumps({
        'step': obs.get('step_count', 0),
        'completed_ops': done_ops,
        'remaining_ops': rem_ops,
        'robots': rob_s,
        'specimens_at': obj_loc,
        'devices': dev_s,
        'pipette': obs.get('pipette_state', {}),
        'liquids_ul': liq,
    }, ensure_ascii=True)


def _is_public_episode_complete(obs: dict[str, Any], public_ctx: PublicPolicyContext) -> bool:
    """Check completion strictly from public obs & completed_ops (never calls env.verify mid-rollout)."""
    done_set = public_ctx.completed_set(obs)
    if any(oid not in done_set for oid in public_ctx.branch_operation_ids):
        return False
    for did, dst in (obs.get('devices') or {}).items():
        if dst.get('port_occupied', False):
            return False
        if public_ctx.devices_meta.get(did, {}).get('has_lid', False) and dst.get('lid_open', False):
            return False
    for rinfo in public_ctx.get_robots_live(obs).values():
        if rinfo['held_object_ids']:
            return False
    return True


def _maybe_inject_perturbation_public(
    env: ScienceGymEnv,
    public_ctx: PublicPolicyContext,
    perturbation_mode: str,
    already_injected: bool,
) -> tuple[bool, str | None]:
    """Inject a controlled scientific interruption halfway through the branch (parity with skill_agents)."""
    if already_injected or perturbation_mode == 'none':
        return already_injected, None
    n_ops = len(public_ctx.branch_operation_ids)
    if len(public_ctx.completed_ops) < max(1, n_ops // 2):
        return False, None

    done_set = set(public_ctx.completed_ops)
    rem_ops = [o for o in public_ctx.branch_operation_ids if o not in done_set]
    target_dev = None
    for oid in rem_ops:
        did = public_ctx.operations_meta[oid].get('device_id')
        if did and did in public_ctx.devices_meta:
            if perturbation_mode == 'open_lid' and not public_ctx.devices_meta[did]['has_lid']:
                continue
            target_dev = did
            break
    if target_dev is None:
        for did, dm in public_ctx.devices_meta.items():
            if perturbation_mode != 'open_lid' or dm['has_lid']:
                target_dev = did
                break
    if target_dev is None:
        return False, None

    env.inject_interruption(perturbation_mode, target_dev)
    return True, f'{perturbation_mode} on {target_dev}'


def evaluate_research_policy_episode(
    *,
    paper_id: str,
    deployment_mode: str,
    agent_name: str,
    agent_kind: str,  # 'shield_react' | 'handoff_react' | 'shield_handoff_react' | 'shield_handoff_vlm'
    client: OpenAICompatClient,
    embodiment: str = 'wheeled_humanoid',
    backend: str = 'mujoco',
    perturbation_mode: str = 'none',
    max_turns: int = 24,
    max_steps: int = 240,
    max_consecutive_errors: int = 12,
    render_width: int = 512,
    render_height: int = 384,
    audit_prompt_out: Path | None = None,
) -> BenchmarkEpisodeResult:
    """Run one complete zero-cheating ScienceGym episode with composable Research Policies."""
    if agent_kind not in RESEARCH_AGENT_KINDS:
        raise ValueError(f'Unknown research agent_kind={agent_kind!r}; expected one of {RESEARCH_AGENT_KINDS}')

    use_shield = agent_kind in {'shield_react', 'shield_handoff_react', 'shield_handoff_vlm'}
    use_handoff = agent_kind in {'handoff_react', 'shield_handoff_react', 'shield_handoff_vlm'}
    use_vision = agent_kind == 'shield_handoff_vlm'

    t_wall0 = time.monotonic()
    env = make_env(
        paper_id,
        backend=backend,
        embodiment=embodiment,
        deployment_mode=deployment_mode,
        render_rgb=False,
        backend_kwargs={'render_width': render_width, 'render_height': render_height} if backend == 'mujoco' else None,
    )
    obs, _ = env.reset()
    brief = build_experiment_brief(env)
    brief_sha256 = hashlib.sha256(brief.encode('utf-8')).hexdigest()
    public_ctx = PublicPolicyContext.from_env(env)
    shield = PublicSafetyShield() if use_shield else None
    advisor = MultiRobotHandoffAdvisor() if use_handoff else None
    saved_audit_prompt = False

    error_counts: dict[str, int] = {}
    last_errors: list[str] = []
    infer_ms_list: list[float] = []
    prompt_toks = 0
    comp_toks = 0
    llm_turns = 0
    valid_steps = 0
    invalid_steps = 0
    consec_errors = 0
    consec_zero_progress_turns = 0
    injected = False
    injected_note: str | None = None

    def _record_err(msg: str) -> str:
        nonlocal invalid_steps, consec_errors
        invalid_steps += 1
        consec_errors += 1
        cat = classify_error_message(msg, deployment_mode=deployment_mode)
        error_counts[cat] = error_counts.get(cat, 0) + 1
        last_errors.append(msg[:200])
        return cat

    def _step_batch(actions: list[dict[str, Any]]) -> tuple[list[str], int, bool]:
        """Execute a batch with pre-execution Handoff Advisor & Safety Shield checks.

        Returns `(trace_lines, n_valid_steps_in_batch, inline_done_requested)`.
        """
        nonlocal obs, valid_steps, consec_errors, injected, injected_note
        trace: list[str] = []
        batch_valid = 0
        inline_done = False

        for raw_act in actions:
            if env.step_count >= max_steps or consec_errors >= max_consecutive_errors:
                break
            if isinstance(raw_act, dict) and str(raw_act.get('skill', '')).strip().lower() == 'done':
                inline_done = True
                break

            norm, nerr = _normalize_action(raw_act)
            if nerr or norm is None:
                _record_err(nerr or 'invalid action')
                trace.append(f'INVALID({raw_act}): {nerr}')
                break

            # 1. Module B: MultiRobotHandoffAdvisor (validate/repair robot_id, handoff, arm cap, reach)
            if advisor is not None:
                hdec = advisor.validate_and_repair_action(norm, obs, public_ctx)
                if not hdec.allowed:
                    trace.append(hdec.format_feedback())
                    break
                if hdec.was_repaired:
                    trace.append(hdec.format_feedback())
                norm = hdec.action

            # 2. Module A: PublicSafetyShield (prevent irreversible device/pipette/prereq faults BEFORE step!)
            if shield is not None:
                sdec = shield.check_action(norm, obs, public_ctx)
                if not sdec.allowed:
                    trace.append(sdec.format_feedback(norm))
                    break

            # 3. Execute verified action in simulator
            try:
                obs, _, _, _, info = env.step(norm)
            except Exception as exc:
                msg = f'{norm["skill"]} raised {type(exc).__name__}: {exc}'
                _record_err(msg)
                trace.append(f'ERR({norm["skill"]}): {msg}')
                break

            ok = bool(info['step_result'].get('ok', False))
            if ok:
                valid_steps += 1
                batch_valid += 1
                consec_errors = 0
                public_ctx.record_step_success(norm)
                trace.append(f'OK({norm.get("robot_id", "")}:{norm["skill"]} {norm["args"]})')
                injected, note = _maybe_inject_perturbation_public(env, public_ctx, perturbation_mode, injected)
                if note:
                    injected_note = note
                    obs = env.get_public_observation()
                    trace.append(f'ALERT_PERTURBATION_OCCURRED: {note} — inspect device state and recover!')
            else:
                err_s = str(info.get('error') or info['step_result'].get('error') or 'step_failed')
                _record_err(err_s)
                trace.append(f'FAIL({norm.get("robot_id", "")}:{norm["skill"]} {norm["args"]}): {err_s}')
                break

        return trace, batch_valid, inline_done

    try:
        sys_msg = (
            "You are an autonomous robotic laboratory scientist operating in closed-loop ReAct mode.\n"
            "At each turn, inspect the live laboratory state, topology hints, and any `[SHIELD_INTERCEPT]` "
            "or `[HANDOFF_ADVISOR]` pre-execution feedback, then emit the next 1 to 14 atomic skill actions.\n"
            "If an action was intercepted by the safety shield or handoff advisor, follow its exact corrective "
            "suggestion immediately (no simulator fault was incurred!).\n"
            "Respond ONLY with a JSON object:\n"
            "{\"thought\": \"brief 1-sentence plan\", \"actions\": [{\"skill\": ..., \"args\": {...}, \"robot_id\": ...}], \"done\": false}\n"
            "Set \"done\": true ONLY AFTER all operations are in completed_ops, all lids are closed, all ports are unloaded, and all hands are empty."
        )
        recent_trace: list[str] = []

        for turn in range(max_turns):
            if env.step_count >= max_steps or consec_errors >= max_consecutive_errors or consec_zero_progress_turns >= 8:
                break
            if _is_public_episode_complete(obs, public_ctx):
                break

            state_json = summarize_public_state_from_context(obs, public_ctx)
            trace_txt = '\n'.join(recent_trace[-12:]) if recent_trace else '(episode start)'
            hint_block = ''
            if advisor is not None:
                hint_block = f"\n\nPUBLIC TOPOLOGY & OWNERSHIP HINT:\n{advisor.build_topology_hint(obs, public_ctx)}"

            prompt_text = (
                f"{SKILL_API_DOC}\n\n{brief}\n\n"
                f"TURN {turn + 1}/{max_turns} | LIVE LAB STATE:\n{state_json}"
                f"{hint_block}\n\n"
                f"RECENT EXECUTION FEEDBACK:\n{trace_txt}\n\n"
                "Emit the next JSON batch of actions (obey safety shield & handoff topology, complete remaining ops, and close out cleanly)."
            )

            if use_vision and backend == 'mujoco':
                img = env.backend.render_camera('overview_cam')
                if img is not None:
                    b64 = _encode_rgb_jpeg_b64(img, max_w=512)
                    user_content: Any = [
                        {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}},
                        {'type': 'text', 'text': prompt_text},
                    ]
                else:
                    user_content = prompt_text
            else:
                user_content = prompt_text

            if audit_prompt_out is not None and not saved_audit_prompt:
                saved_audit_prompt = True
                try:
                    audit_prompt_out.parent.mkdir(parents=True, exist_ok=True)
                    audit_prompt_out.write_text(
                        json.dumps({
                            'paper_id': paper_id,
                            'deployment_mode': deployment_mode,
                            'agent_name': agent_name,
                            'agent_kind': agent_kind,
                            'brief_sha256': brief_sha256,
                            'turn': turn + 1,
                            'system_prompt': sys_msg,
                            'user_prompt_text': prompt_text,
                        }, indent=2, ensure_ascii=False) + '\n',
                        encoding='utf-8',
                    )
                except Exception:
                    pass

            llm_turns += 1
            try:
                reply, dt_ms, pt, ct = client.chat(
                    [{'role': 'system', 'content': sys_msg}, {'role': 'user', 'content': user_content}],
                    max_tokens=1600,
                )
                infer_ms_list.append(dt_ms)
                prompt_toks += pt
                comp_toks += ct
            except Exception as exc:
                _record_err(f'LLM request error: {exc}')
                recent_trace.append(f'LLM_ERROR: {exc}')
                consec_zero_progress_turns += 1
                continue

            acts, done_flag, perr = parse_actions_from_response(reply)
            if perr:
                _record_err(perr)
                recent_trace.append(f'PARSE_ERROR: {perr}')
                consec_zero_progress_turns += 1
                continue

            turn_valid = 0
            inline_done = False
            if acts:
                batch_trace, turn_valid, inline_done = _step_batch(acts)
                recent_trace.extend(batch_trace)

            if turn_valid > 0:
                consec_zero_progress_turns = 0
            else:
                consec_zero_progress_turns += 1

            if done_flag or inline_done:
                if shield is not None:
                    d_dec = shield.check_done(obs, public_ctx)
                    if not d_dec.allowed:
                        recent_trace.append(d_dec.format_feedback(None))
                        continue
                break

        report = env.verify()
        audit = report.runtime_physics_audit
        st = env.backend.get_robot_state()
        total_nav = sum(v.get('nav_distance_m', 0.0) for v in (st.get('robots') or {}).values())
        if not st.get('robots'):
            total_nav = float(st.get('nav_distance_m', 0.0))

        total_ops = max(1, len(public_ctx.branch_operation_ids))
        comp_ops = len(report.completed_operations)
        ctrl_vals = list(report.control_coverage.values())
        ctrl_rate = (sum(1 for v in ctrl_vals if v) / len(ctrl_vals)) if ctrl_vals else 1.0

        primary_f, all_f, detail = classify_episode_failures(
            passed=report.passed,
            checks=report.checks,
            error_counts=error_counts,
            last_errors=last_errors,
            deployment_mode=deployment_mode,
            is_lowlevel_vla=False,
        )
        dp = env.deployment_plan
        return BenchmarkEpisodeResult(
            paper_id=paper_id,
            discipline=str(env.spec.metadata.get('discipline') or env.spec.domain),
            journal=str(env.spec.metadata.get('journal', '')),
            year=int(env.spec.metadata.get('year', 2026)),
            deployment_mode=deployment_mode,
            embodiment=embodiment,
            backend=backend,
            agent_name=agent_name,
            agent_kind=agent_kind,
            perturbation_mode=perturbation_mode,
            passed=bool(report.passed),
            op_completion_rate=round(comp_ops / total_ops, 4),
            completed_ops=comp_ops,
            total_ops=total_ops,
            control_coverage_rate=round(ctrl_rate, 4),
            zero_collision=bool(report.checks.get('zero_robot_env_collisions', False)) if report.dynamic_contact_verified else (audit.get('robot_env_collision_count') == 0),
            collision_count=int(audit['robot_env_collision_count']) if audit.get('robot_env_collision_count') is not None else 0,
            max_penetration_m=float(audit['max_robot_penetration_m']) if audit.get('max_robot_penetration_m') is not None else 0.0,
            interruption_injected=injected,
            interruption_recovered=(bool(report.passed) if injected else None),
            steps_executed=int(env.step_count),
            valid_steps=valid_steps,
            invalid_action_count=invalid_steps,
            protocol_error_count=error_counts.get('F1_PROTOCOL_PRECONDITION', 0),
            contamination_error_count=error_counts.get('F2_CONTAMINATION_OR_LIQUID', 0),
            handoff_error_count=error_counts.get('F3_HANDOFF_OR_COORDINATION', 0),
            reach_error_count=error_counts.get('F4_PHYSICAL_COLLISION_OR_REACH', 0),
            format_error_count=error_counts.get('F6_FORMAT_OR_LOWLEVEL_CONTROL', 0),
            llm_turns=llm_turns,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            sim_time_s=round(float(report.sim_time_s), 3),
            nav_distance_m=round(float(total_nav), 3),
            fixed_step_ratio=float(dp.get('fixed_step_ratio', 0.0)),
            handoff_count=int(dp.get('handoff_count', 0)),
            wall_time_s=round(time.monotonic() - t_wall0, 2),
            mean_infer_ms=round(sum(infer_ms_list) / len(infer_ms_list), 1) if infer_ms_list else 0.0,
            primary_failure_mode=primary_f,
            failure_modes=all_f,
            failure_detail=detail,
            checks=dict(report.checks),
            extra={
                'perturbation_event': injected_note,
                'engine_version': str(audit.get('engine_version', 'unknown')),
                'verification_tier': str(audit.get('verification_tier', 'unknown')),
                'dynamic_contact_verified': bool(report.dynamic_contact_verified),
                'collision_threshold_m': audit.get('collision_threshold_m'),
                'raw_max_robot_penetration_m': audit.get('raw_max_robot_penetration_m'),
                'lineage_events': int(report.lineage_events),
                'brief_sha256': brief_sha256,
                'verifier_version': 'v2_evidence_enforced',
                'shield_intercepts': shield.summary() if shield is not None else {'total': 0, 'by_rule': {}},
                'handoff_fixes': advisor.summary() if advisor is not None else {
                    'total_blocked': 0,
                    'total_repaired': 0,
                    'blocked_by_rule': {},
                    'repaired_by_rule': {},
                },
            },
        )
    finally:
        env.close()
