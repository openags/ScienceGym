"""Independent ground-truth experimental verifier for ScienceGym (v2 evidence-enforced)."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from sciencegym.backends.base import RuntimePhysicsAudit
from sciencegym.devices.base import DeviceTwin
from sciencegym.schema.task_spec import BranchSpec, OperationSpec, PaperTaskSpec

_CAL_BUTTONS = {'CAL', 'CALIBRATE', 'TARE', 'ZERO', 'ALIGN'}
_BG_BUTTONS = {'BACKGROUND', 'REF', 'BASELINE'}
_RUN_BUTTONS = {'SAMPLE', 'START', 'RUN', 'ACQUIRE', 'CAPTURE', 'ENTER', 'OK / ENTER', 'SCAN', 'MEASURE'}


def _button_group(label: str) -> str:
    norm = str(label).strip().upper()
    if norm in _CAL_BUTTONS:
        return 'cal'
    if norm in _BG_BUTTONS:
        return 'bg'
    if norm in _RUN_BUTTONS:
        return 'run'
    return f'other:{norm}'


@dataclass
class VerificationReport:
    paper_id: str
    branch_id: str
    backend: str
    embodiment: str
    passed: bool
    checks: dict[str, bool]
    completed_operations: list[str]
    missing_operations: list[str]
    dependency_violations: list[str]
    device_faults: list[str]
    control_coverage: dict[str, bool]
    runtime_physics_audit: dict[str, Any]
    sim_time_s: float
    total_steps: int
    lineage_events: int
    verification_tier: str = 'unknown'
    dynamic_contact_verified: bool = False
    scientific_target_results: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ExperimentVerifier:
    """Evaluates experimental validity strictly from ground-truth simulator & device state.

    Every `complete_op` declaration must be backed by order-invariant physical execution
    evidence in `lineage_log` (specimen mounts, instrument actuation, process timing,
    parameter setup, readouts, and wet-lab liquid transfers) with anti-double-counting
    event consumption so empty or reused declarations can never pass.
    """

    def __init__(self, spec: PaperTaskSpec, branch: BranchSpec):
        self.spec = spec
        self.branch = branch
        self.op_map = spec.operation_map()
        self._op_requirements: dict[str, dict[str, Any]] = {
            op_id: self._derive_op_evidence_requirements(op)
            for op_id, op in self.op_map.items()
        }
        self.completed_ops: list[str] = []
        self.completed_set: set[str] = set()
        self.dependency_violations: list[str] = []
        self.evidence_rejections: list[str] = []
        self.lineage_log: list[dict[str, Any]] = []
        self.observed_readings: list[dict[str, Any]] = []
        self.controls_satisfied: set[str] = set()
        self._consumed_event_indices: set[int] = set()
        self.op_evidence_bindings: dict[str, list[int]] = {}

    def reset(self) -> None:
        self.completed_ops = []
        self.completed_set = set()
        self.dependency_violations = []
        self.evidence_rejections = []
        self.lineage_log = []
        self.observed_readings = []
        self.controls_satisfied = set()
        self._consumed_event_indices = set()
        self.op_evidence_bindings = {}

    def record_lineage(self, event: dict[str, Any]) -> None:
        self.lineage_log.append(dict(event))

    def record_reading(
        self,
        *,
        device_id: str,
        specimen_id: str | None,
        reading: dict[str, Any],
        calibrated: bool,
        background_valid: bool,
        time_s: float,
    ) -> None:
        self.observed_readings.append({
            'observed_s': float(time_s),
            'time_s': reading.get('time_s', float(time_s)),
            'device_id': str(device_id),
            'specimen_id': reading.get('specimen_id', specimen_id),
            'calibrated': bool(calibrated),
            'background_valid': bool(background_valid),
            'reading': dict(reading),
        })

    def evaluate_scientific_targets(self) -> tuple[bool, list[dict[str, Any]]]:
        """Independently verify paper-bound scientific measurement outcomes from recorded readings."""
        targets = list(getattr(self.spec.contract, 'scientific_targets', None) or [])
        if not targets:
            return True, []
        results: list[dict[str, Any]] = []
        all_ok = True
        for tgt in targets:
            tid = str(tgt.get('target_id') or f"{tgt.get('device_id')}:{tgt.get('metric')}")
            req_dev = tgt.get('device_id')
            req_spec = tgt.get('specimen_id')
            metric = str(tgt['metric'])
            expected = tgt.get('expected')
            tol = tgt.get('tolerance')
            min_v = tgt.get('min')
            max_v = tgt.get('max')
            req_cal = bool(tgt.get('require_calibrated', True))
            req_bg = bool(tgt.get('require_background_valid', True))

            matched_val: float | None = None
            passed = False
            reason = 'no_matching_calibrated_reading'
            for rec in reversed(self.observed_readings):
                if req_dev and rec['device_id'] != req_dev:
                    continue
                if req_spec and rec['specimen_id'] != req_spec:
                    continue
                if req_cal and not rec['calibrated']:
                    reason = 'uncalibrated_reading'
                    continue
                if req_bg and not rec['background_valid']:
                    reason = 'invalid_background_reading'
                    continue
                rd = rec['reading']
                if metric not in rd or rd[metric] is None:
                    reason = f'metric_missing:{metric}'
                    continue
                try:
                    val = float(rd[metric])
                except (TypeError, ValueError, OverflowError):
                    reason = f'invalid_metric:{metric}'
                    continue
                if not math.isfinite(val):
                    reason = f'nonfinite_metric:{metric}'
                    continue
                matched_val = val
                if expected is not None and tol is not None:
                    passed = abs(val - float(expected)) <= float(tol)
                    reason = 'ok' if passed else f'out_of_tolerance: got {val}, expected {expected} +/- {tol}'
                elif min_v is not None or max_v is not None:
                    ok_lo = True if min_v is None else val >= float(min_v)
                    ok_hi = True if max_v is None else val <= float(max_v)
                    passed = ok_lo and ok_hi
                    reason = 'ok' if passed else f'out_of_range: got {val}, expected [{min_v}, {max_v}]'
                else:
                    passed = True
                    reason = 'ok'
                if passed:
                    break
            if not passed:
                all_ok = False
            results.append({
                'target_id': tid,
                'device_id': req_dev,
                'specimen_id': req_spec,
                'metric': metric,
                'expected': expected,
                'tolerance': tol,
                'min': min_v,
                'max': max_v,
                'observed': matched_val,
                'passed': passed,
                'reason': reason,
            })
        return all_ok, results

    @staticmethod
    def _derive_op_evidence_requirements(op: OperationSpec) -> dict[str, Any]:
        """Derive order-invariant physical evidence obligations for an operation."""
        # Each press starts a distinct device transaction. A later mount
        # changes specimen identity, but keeps the current device settings.
        uses = []
        active = {}
        settings = {}
        pending = {}
        mounted = {}
        picks = set()
        mounted_pairs = set()
        dispense_targets = set()
        requires_aspirate = False

        for st in op.skills:
            sk, args = st.skill, st.args or {}
            did = args.get('device_id')
            if sk == 'pick' and args.get('object_id'):
                picks.add(args['object_id'])
            elif sk == 'aspirate':
                requires_aspirate = True
            elif sk == 'dispense' and args.get('target_id'):
                dispense_targets.add(args['target_id'])
            elif did and sk in ('mount', 'unmount'):
                mounted[did] = args.get('object_id') if sk == 'mount' else None
                if mounted[did]:
                    mounted_pairs.add((did, mounted[did]))
                active.pop(did, None)
            elif did and sk == 'set_parameter':
                settings.setdefault(did, {})[args.get('key')] = args.get('value')
                pending[did] = dict(settings[did])
                active.pop(did, None)
            elif did and sk in ('press_button', 'read_instrument', 'wait_process'):
                if sk == 'wait_process' and float(args.get('duration_s', 0)) <= 0:
                    continue
                if sk == 'press_button' or did not in active:
                    group = _button_group(args['button']) if sk == 'press_button' else None
                    active[did] = dict(device=did, group=group, specimen=mounted.get(did),
                                       parameters=dict(settings.get(did, {})), waits=[], reads=0)
                    uses.append(active[did])
                    pending.pop(did, None)
                if sk == 'read_instrument':
                    active[did]['reads'] += 1
                if sk == 'wait_process':
                    active[did]['waits'].append(float(args['duration_s']))

        return dict(mounted_pairs=sorted(mounted_pairs), uses=uses, pending=pending,
                    picks=sorted(picks), dispense_targets=sorted(dispense_targets),
                    requires_aspirate=requires_aspirate, device_id=op.device_id,
                    specimen_ids=list(op.specimen_ids))

    def _valid_readout(self, idx, candidates, trigger):
        ev = self.lineage_log[idx]
        if trigger and _button_group(trigger.get('button', '')) in ('cal', 'bg'):
            expected = 'calibration' if _button_group(trigger['button']) == 'cal' else 'background'
            # Only an observed status receipt for this press can satisfy a
            # status read. This branch contributes no scientific measurement.
            return (ev.get('receipt_valid') is True
                    and ev.get('receipt_kind') == trigger.get('receipt_kind') == expected
                    and trigger.get('receipt_time_s') is not None
                    and ev.get('receipt_time_s') == trigger['receipt_time_s'])
        if ev.get('has_reading') is not True or 'time_s' not in ev:
            return False
        device = ev['device_id']
        occupant = ev.get('mounted_specimen_id')
        for prior in reversed(self.lineage_log[:idx]):
            if prior.get('device_id') == device and prior.get('action') in ('mount', 'unmount'):
                current = prior.get('object_id') if prior['action'] == 'mount' else None
                if occupant != current:
                    return False
                break
        for rec in self.observed_readings:
            if rec['device_id'] != device or rec['observed_s'] != ev['time_s'] or not rec['reading']:
                continue
            sid = rec['specimen_id']
            if candidates and sid not in candidates:
                continue
            # A later export can read A while the port already holds B.
            # Bind a new acquisition to its trigger, a cached one to its receipt.
            if trigger and trigger.get('mounted_specimen_id') != sid:
                continue
            if rec['reading'].get('device_id', device) != device:
                continue
            # Native DeviceTwin rounds the acquisition timestamp to milliseconds.
            receipt = trigger or ev
            if receipt.get('receipt_time_s') is not None:
                if rec['time_s'] != round(receipt['receipt_time_s'], 3):
                    continue
            return True
        return False

    def _verify_operation_evidence(self, op_id: str) -> tuple[bool, list[str], list[int]]:
        """Bind fresh events after required predecessors. Independent operations may interleave."""
        req = self._op_requirements[op_id]
        missing: list[str] = []
        matched_all: list[int] = []
        start = 1 + max((i for dep in self.op_map[op_id].requires_ops
                         for i in self.op_evidence_bindings.get(dep, [])), default=-1)

        def find(predicate):
            indices = range(start, len(self.lineage_log))
            for i in indices:
                if i in self._consumed_event_indices or i in matched_all:
                    continue
                if predicate(self.lineage_log[i]):
                    return i
            return None

        for oid in req['picks']:
            idx = find(lambda ev: ev.get('action') == 'pick' and ev.get('object_id') == oid)
            if idx is None:
                missing.append(f'pick({oid})')
            else:
                matched_all.append(idx)

        # 1. Required physical specimen mounts on target instrument
        for did, oid in req['mounted_pairs']:
            idx = find(
                lambda ev, d=did, o=oid: ev.get('action') == 'mount'
                and ev.get('device_id') == d
                and ev.get('object_id') == o
            )
            if idx is None:
                missing.append(f'mount({oid} -> {did})')
            else:
                matched_all.append(idx)

        # Bind setup to the actual use. Keys can be reordered independently
        # and one setting persists across several samples until overwritten.
        def configured(device, parameters, end):
            matched = []
            for key, expected in parameters.items():
                i = next((i for i in range(end - 1, start - 1, -1)
                          if log[i].get('device_id') == device
                          and log[i].get('action') == 'set_parameter'
                          and log[i].get('key') == key), None)
                value = log[i].get('value') if i is not None else None
                if (i in self._consumed_event_indices or not key or value is None
                        or value != expected or isinstance(value, bool) != isinstance(expected, bool)
                        or (isinstance(value, float) and not math.isfinite(value))):
                    return None
                matched.append(i)
            return matched

        log = self.lineage_log
        for did, params in req['pending'].items():
            setup = configured(did, params, len(log))
            if setup is None:
                missing.append(f'set_parameter({did}, {list(params)})')
            else:
                matched_all.extend(setup)

        for use in req['uses']:
            did, group, sid = use['device'], use['group'], use['specimen']
            candidates = {sid} if sid else set(req['specimen_ids'])
            indices = [i for i in range(start, len(log)) if log[i].get('device_id') == did]
            first_action = 'press_button' if group else ('wait_process' if use['waits'] else 'read_instrument')
            for i in indices:
                ev = log[i]
                if ev.get('action') != first_action or i in self._consumed_event_indices or i in matched_all:
                    continue
                if sid:
                    mount = next((log[j] for j in reversed(indices) if j < i
                                  and log[j].get('action') in ('mount', 'unmount')), None)
                    if not mount or mount['action'] != 'mount' or mount.get('object_id') != sid:
                        continue
                if group and (_button_group(ev.get('button', '')) != group
                              or (sid and ev.get('mounted_specimen_id') != sid)):
                    continue
                setup = configured(did, use['parameters'], i)
                if setup is None:
                    continue
                trial = [i] if group else []
                waits = iter(use['waits'])
                duration = next(waits, None)
                reads = use['reads']
                for j in indices:
                    if j < i + int(bool(group)):
                        continue
                    if not group and j > i and not trial:
                        break  # The first event must itself qualify at the checked settings.
                    action = log[j].get('action')
                    if action in ('mount', 'unmount', 'press_button'):
                        break
                    if j in matched_all or j in self._consumed_event_indices:
                        continue
                    if duration is not None:
                        value = log[j].get('duration_s')
                        if (action == 'wait_process' and type(value) in (float, int)
                                and math.isfinite(value) and value >= duration):
                            trial.append(j)
                            duration = next(waits, None)
                    elif (reads and action == 'read_instrument'
                          and self._valid_readout(j, candidates, ev if group else None)):
                        trial.append(j)
                        reads -= 1
                    if duration is None and not reads:
                        break
                if duration is None and not reads:
                    matched_all.extend(setup + trial)
                    break
            else:
                missing.append(f'{did} {group or first_action} for {sid or req["specimen_ids"]}: '
                               'missing setup, action, dwell or associated record')

        # 6. Required wet-lab liquid transfers (aspirate + dispense into target vessel)
        if req['requires_aspirate']:
            idx = find(lambda ev: ev.get('action') == 'aspirate' and float(ev.get('volume_ul', 0.0)) > 0.0)
            if idx is None:
                missing.append('aspirate(reagent)')
            else:
                matched_all.append(idx)
        for tid in req['dispense_targets']:
            idx = find(
                lambda ev, t=tid: ev.get('action') == 'dispense'
                and ev.get('target_id') == t
                and float(ev.get('volume_ul', 0.0)) > 0.0
            )
            if idx is None:
                missing.append(f'dispense(-> {tid})')
            else:
                matched_all.append(idx)

        # Fallback for hand-built specs with empty op.skills: still require >=1 real physical event
        if not (
            req['picks']
            or req['mounted_pairs']
            or req['uses']
            or req['pending']
            or req['dispense_targets']
            or req['requires_aspirate']
        ):
            target_dev = req['device_id']
            target_specs = set(req['specimen_ids'])
            idx = find(
                lambda ev: ev.get('action') in {'pick', 'place', 'mount', 'unmount', 'press_button', 'wait_process', 'set_parameter', 'read_instrument', 'aspirate', 'dispense', 'open', 'close'}
                and (
                    (target_dev and ev.get('device_id') == target_dev)
                    or (target_specs and (ev.get('object_id') in target_specs or ev.get('target_id') in target_specs or ev.get('source_id') in target_specs))
                    or (not target_dev and not target_specs)
                )
            )
            if idx is None:
                missing.append('substantive_physical_action')
            else:
                matched_all.append(idx)

        if missing:
            return False, missing, []

        return True, [], sorted(set(matched_all))

    def mark_operation_complete(
        self,
        op_id: str,
        devices: dict[str, DeviceTwin],
    ) -> dict[str, Any]:
        if op_id not in self.op_map:
            return {'ok': False, 'error': f'Unknown operation {op_id!r}'}
        if op_id in self.completed_set:
            return {'ok': True, 'completed_op': op_id, 'already_completed': True}
        op = self.op_map[op_id]
        missing_deps = [dep for dep in op.requires_ops if dep not in self.completed_set and dep in self.branch.operation_ids]
        if missing_deps:
            msg = f'{op_id} missing prerequisite ops: {missing_deps}'
            self.dependency_violations.append(msg)
            return {'ok': False, 'error': msg}
        for dev_id in op.requires_calibration_of:
            if dev_id not in devices or not devices[dev_id].state.calibrated:
                msg = f'{op_id} executed without valid calibration on {dev_id}'
                self.dependency_violations.append(msg)
                return {'ok': False, 'error': msg}
        for dev_id in op.requires_background_of:
            if dev_id not in devices or not devices[dev_id].state.background_valid:
                msg = f'{op_id} executed without valid background on {dev_id}'
                self.dependency_violations.append(msg)
                return {'ok': False, 'error': msg}

        ev_ok, missing_ev, fresh_indices = self._verify_operation_evidence(op_id)
        if not ev_ok:
            msg = f'{op_id} missing physical execution evidence: {", ".join(missing_ev)}'
            self.evidence_rejections.append(msg)
            return {'ok': False, 'error': msg}

        self._consumed_event_indices.update(fresh_indices)
        self.op_evidence_bindings[op_id] = fresh_indices
        self.completed_ops.append(op_id)
        self.completed_set.add(op_id)
        if op.control_role:
            self.controls_satisfied.add(op.control_role)
        return {'ok': True, 'completed_op': op_id, 'evidence_events': len(fresh_indices)}

    def evaluate(
        self,
        *,
        backend_name: str,
        embodiment_id: str,
        devices: dict[str, DeviceTwin],
        held_object_ids: list[str],
        physics_audit: RuntimePhysicsAudit,
        sim_time_s: float,
        total_steps: int,
        require_dynamic_contact: bool = False,
    ) -> VerificationReport:
        req_ops = list(self.branch.operation_ids)
        missing_ops = [op_id for op_id in req_ops if op_id not in self.completed_set]

        all_faults: list[str] = []
        lids_closed = True
        ports_clear = True
        for dev_id, twin in devices.items():
            for f in twin.state.faults:
                all_faults.append(f'{dev_id}:{f}')
            if twin.spec.has_lid and twin.state.lid_open:
                lids_closed = False
            if twin.state.mounted_specimen_id is not None:
                ports_clear = False

        req_controls = list(self.branch.required_controls)
        ctrl_cov = {c: (c in self.controls_satisfied) for c in req_controls}
        controls_ok = all(ctrl_cov.values())

        ops_evidenced = (
            all(op_id in self.op_evidence_bindings and len(self.op_evidence_bindings[op_id]) > 0 for op_id in self.completed_ops)
            and (len(req_ops) == 0 or len(self.lineage_log) > 0)
        )

        tier = str(getattr(physics_audit, 'verification_tier', 'unknown'))
        is_dynamics = tier == 'dynamics'

        checks: dict[str, bool] = {
            'all_branch_operations_completed': len(missing_ops) == 0,
            'operations_physically_evidenced': ops_evidenced,
            'dependencies_respected': len(self.dependency_violations) == 0,
            'controls_satisfied': controls_ok,
            'zero_unrecovered_device_faults': len(
                [f for f in all_faults if 'calibration_invalidated:' not in f]
            ) == 0,
            'closeout_lids_closed': (not self.spec.contract.require_closeout_lids_closed) or lids_closed,
            'closeout_ports_unloaded': ports_clear,
            'closeout_hands_empty': (not self.spec.contract.require_tools_returned) or (len(held_object_ids) == 0),
        }

        dyn_verified = False
        if is_dynamics or require_dynamic_contact:
            col_cnt = getattr(physics_audit, 'robot_env_collision_count', None)
            grasp_gap = getattr(physics_audit, 'max_grasp_contact_gap_m', None)
            tp_cnt = getattr(physics_audit, 'object_teleport_count', None)
            place_err = getattr(physics_audit, 'max_place_error_m', None)
            lid_gap = getattr(physics_audit, 'max_lid_contact_gap_m', None)
            # Unmeasured (None) metrics MUST fail dynamic contact certification!
            checks['zero_robot_env_collisions'] = (col_cnt is not None) and (int(col_cnt) == 0)
            checks['zero_telekinetic_grasps'] = (grasp_gap is not None) and (float(grasp_gap) <= 0.035)
            checks['zero_object_teleports'] = (tp_cnt is not None) and (int(tp_cnt) == 0)
            checks['runtime_physics_audit_passed'] = (
                is_dynamics
                and bool(physics_audit.passed)
                and (place_err is not None)
                and (lid_gap is not None)
            )
            dyn_verified = (
                checks['zero_robot_env_collisions']
                and checks['zero_telekinetic_grasps']
                and checks['zero_object_teleports']
                and checks['runtime_physics_audit_passed']
            )
        else:
            # Non-dynamics tier (e.g., openusd-pxr / openusd-usda-export / kinematic):
            # Explicitly certify scene/material binding ONLY without fabricating zero contact gaps.
            checks['scene_material_audit_passed'] = bool(physics_audit.passed)
            dyn_verified = False

        sci_ok, sci_results = self.evaluate_scientific_targets()
        if getattr(self.spec.contract, 'scientific_targets', None):
            checks['scientific_targets_verified'] = sci_ok

        notes: list[str] = []
        if not is_dynamics:
            notes.append(f'verification_tier={tier}: dynamic contact/collision/teleport metrics are unmeasured (None), not certified as zero.')
        if not sci_ok:
            failed_t = [r['target_id'] for r in sci_results if not r['passed']]
            notes.append(f'scientific_targets_failed: {failed_t}')

        return VerificationReport(
            paper_id=self.spec.paper_id,
            branch_id=self.branch.branch_id,
            backend=backend_name,
            embodiment=embodiment_id,
            passed=all(checks.values()),
            checks=checks,
            completed_operations=list(self.completed_ops),
            missing_operations=missing_ops,
            dependency_violations=list(self.dependency_violations),
            device_faults=all_faults,
            control_coverage=ctrl_cov,
            runtime_physics_audit=physics_audit.to_dict(),
            sim_time_s=float(sim_time_s),
            total_steps=int(total_steps),
            lineage_events=len(self.lineage_log),
            verification_tier=tier,
            dynamic_contact_verified=dyn_verified,
            scientific_target_results=sci_results,
            notes=notes,
        )
