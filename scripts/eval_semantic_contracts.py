#!/usr/bin/env python3
"""Held-out synthetic execution-history evaluation of ScienceGym semantic contracts.

Compares five evaluators on 120 deterministic held-out histories spanning:
  - Domain A (80 histories): Directional radiative cooling campaign
    (tasks/directional_cooling_operations_v3: 64 ops, 11 branches, DAQ wiring,
    solar/thermal metrics, and actor-projection boundary).
  - Domain B (40 histories): 12-stage G1/Dex3 FTIR substitution measurement
    (tasks/directional_cooling_demo_v1/measurement_contract.json +
    simulation/g1_cooling_demo/ftir_process.py::FTIRProcedureAudit).

Evaluators compared (reporting False Acceptance Rate and False Rejection Rate
separately, with exact counts and 95% Wilson score intervals):
  1. FinalStateOnly       : Checks terminal object/instrument states only.
  2. FinalStateChecklist  : Terminal state + unordered presence of required ops/actions.
  3. RigidReferenceOrder  : Exact canonical sequence match + positive-outcome gating.
  4. ScienceGymShipped    : Shipped v3 planner.verify_plan + validate_manipulation +
                            scientific_metrics + FTIRProcedureAudit + demo contract.
  5. ScienceGymHardened   : Shipped contract + per-session baseline/acquisition binding
                            and per-witness coating provenance closure.

Scope statement (preserved in all outputs):
  This is a deterministic synthetic record study testing semantic contract behavior.
  It evaluates verifier discrimination on held-out symbolic and plant-adapter histories;
  it does NOT claim robot physical execution success or experimental ground truth.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
V3_DIR = REPO_ROOT / 'tasks' / 'directional_cooling_operations_v3'
DEMO_CONTRACT_PATH = REPO_ROOT / 'tasks' / 'directional_cooling_demo_v1' / 'measurement_contract.json'
SIM_DIR = REPO_ROOT / 'simulation' / 'g1_cooling_demo'

sys.path.insert(0, str(V3_DIR))
sys.path.insert(0, str(SIM_DIR))

import planner  # noqa: E402
from validate_manipulation import validate_terminal_connection  # noqa: E402
from ftir_process import FTIRProcess, FTIRProcedureAudit, InstrumentObservation, operator_observation  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers: Wilson 95% CI, Domain A helpers, Domain B simulation helpers
# ---------------------------------------------------------------------------

def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def canonical_v3_ops() -> set[str]:
    return {o['id'] for o in planner.read('operations')['operations']}


def canonical_v3_sequence() -> list[tuple[str, tuple[str, ...], str, Any]]:
    ref = planner.compile_reference(planner.fixture())
    return [
        (e['operation_id'], tuple(e.get('payload_ids', [])), e['branch_id'], e.get('configuration_id'))
        for e in ref['occurrences']
    ]


def canonical_terminal_connection(channel: int = 4) -> dict[str, Any]:
    terminals = planner.read('daq_terminal_contract')
    ch = next(c for c in terminals['channels'] if c['channel'] == channel)
    return {
        'channel': channel,
        'positive_pin': ch['positive_pin'],
        'negative_pin': ch['negative_pin'],
        'probe_wire_AWG': 36,
        'terminal_wire_AWG': 24,
        'transition_id': f'adapter_ch{channel}',
        'transition_qualification_id': f'qual_ch{channel}',
        'calibrated_connection_path_id': f'cal_path_ch{channel}',
    }


def default_scientific_record() -> dict[str, Any]:
    return {
        'voltage': 2.0,
        'current': 0.25,
        'diameter_m': 0.05,
        'gti': 820.0,
        'dni': 710.0,
        'solar_frame': 'sun_normal',
        'cooling_delta_T_K': -18.5,
        'witness_reflectance': 0.91,
    }


def make_domain_a_case(
    plan: dict[str, Any] | None = None,
    *,
    terminal_connections: list[dict[str, Any]] | None = None,
    science: dict[str, Any] | None = None,
    actor_boundary_input: dict[str, Any] | None = None,
    actor_boundary_output: dict[str, Any] | None = None,
    fixture_override: dict[str, Any] | None = None,
    state_override_final: dict[str, Any] | None = None,
    direct_transition_event: tuple[dict[str, Any], dict[str, Any]] | None = None,
    direct_state_check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bundle a Domain A history record for all five evaluators."""
    if plan is None and fixture_override is None:
        plan = planner.compile_reference(planner.fixture())
    elif plan is None and fixture_override is not None:
        # Build a nominal plan shell if fixture compilation itself would fail
        plan = planner.compile_reference(planner.fixture())
        plan['input'] = copy.deepcopy(fixture_override)
    return {
        'domain': 'A_campaign',
        'plan': plan,
        'terminal_connections': terminal_connections if terminal_connections is not None else [canonical_terminal_connection(4)],
        'science': science if science is not None else default_scientific_record(),
        'actor_boundary_input': actor_boundary_input,
        'actor_boundary_output': actor_boundary_output,
        'fixture_override': fixture_override,
        'state_override_final': state_override_final,
        'direct_transition_event': direct_transition_event,
        'direct_state_check': direct_state_check,
    }


# ---------------------------------------------------------------------------
# Domain B: 12-stage FTIR Measurement Contract & Plant-Adapter Stream Helpers
# ---------------------------------------------------------------------------

DEMO_CONTRACT = json.loads(DEMO_CONTRACT_PATH.read_text(encoding='utf-8'))
DEMO_ACTIONS = [act for stage in DEMO_CONTRACT['stages'] for act in stage['actions']]
DEMO_ACTION_MAP = {act['id']: act for act in DEMO_ACTIONS}
DEMO_ACTION_ORDER = [act['id'] for act in DEMO_ACTIONS]


def build_ftir_stream(
    *,
    bg_mounted_id: str | None = 'pike_reference',
    bg_mounted_kind: str | None = 'gold_reference',
    bg_mount_valid: bool = True,
    bg_cover_closed: bool = True,
    bg_selector: str = 'SAMPLE',
    bg_accessory_connected: bool = True,
    bg_config: str = 'nicolet_integratir_4cm1',
    sample_mounted_id: str | None = 'optical_witness_white',
    sample_mounted_kind: str | None = 'white_witness',
    sample_mount_valid: bool = True,
    sample_cover_closed: bool = True,
    sample_selector: str = 'SAMPLE',
    sample_accessory_connected: bool = True,
    sample_config: str = 'nicolet_integratir_4cm1',
    skip_background: bool = False,
    reacquire_background: bool = False,
    inter_scan_wait_s: float = 2.0,
    enter_delay_s: float = 0.2,
    change_mount_before_sample_enter: bool = False,
    shift_mount_mid_sample: bool = False,
    inject_gap_during_sample: bool = False,
    open_cover_mid_bg: bool = False,
) -> list[InstrumentObservation]:
    """Generate a deterministic 10 ms-sampled plant-adapter observation stream."""
    dt = 0.01
    t = 0.0
    obs: list[InstrumentObservation] = []

    def emit(
        duration_s: float,
        *,
        cfg: str,
        cover: bool,
        mid: str | None,
        mkind: str | None,
        mvalid: bool,
        selector: str = 'SAMPLE',
        acc: bool = True,
        key_pressed: int | None = None,
        gap_once: bool = False,
    ) -> None:
        nonlocal t
        steps = max(1, round(duration_s / dt))
        for i in range(steps):
            t += (0.05 if (gap_once and i == steps // 2) else dt)
            travel = [0.0, 0.0, 0.0, 0.0]
            contact = [False, False, False, False]
            if key_pressed is not None:
                travel[key_pressed] = 0.00030
                contact[key_pressed] = True
            obs.append(InstrumentObservation(
                time_s=round(t, 6),
                powered=True,
                software_ready=True,
                accessory_connected=acc,
                selector=selector,
                configuration_id=cfg,
                cover_closed=cover,
                mounted_id=mid,
                mounted_kind=mkind,
                mount_valid=mvalid,
                key_travel_m=tuple(travel),
                key_contact=tuple(contact),
            ))

    def run_bg(cfg: str, cover: bool, mid: str | None, mkind: str | None, mvalid: bool, sel: str, acc: bool) -> None:
        emit(0.10, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)
        emit(0.08, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc, key_pressed=1)
        emit(enter_delay_s, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)
        emit(0.08, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc, key_pressed=2)
        if open_cover_mid_bg:
            emit(6.0, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)
            emit(0.2, cfg=cfg, cover=False, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)
            emit(6.0, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)
        else:
            emit(12.2, cfg=cfg, cover=cover, mid=mid, mkind=mkind, mvalid=mvalid, selector=sel, acc=acc)

    if not skip_background:
        if reacquire_background:
            # First background under an old config or before a refresh
            run_bg('old_config_8cm1', True, 'pike_reference', 'gold_reference', True, 'SAMPLE', True)
            emit(0.5, cfg=bg_config, cover=False, mid=None, mkind=None, mvalid=False)
        run_bg(bg_config, bg_cover_closed, bg_mounted_id, bg_mounted_kind, bg_mount_valid, bg_selector, bg_accessory_connected)
        # Simulate opening cover and swapping gold_reference -> optical_witness_white
        emit(max(0.5, inter_scan_wait_s / 2.0), cfg=sample_config, cover=False, mid=None, mkind=None, mvalid=False)
        emit(max(0.5, inter_scan_wait_s / 2.0), cfg=sample_config, cover=sample_cover_closed,
             mid=sample_mounted_id, mkind=sample_mounted_kind, mvalid=sample_mount_valid,
             selector=sample_selector, acc=sample_accessory_connected)

    # Sample acquisition
    pre_enter_id = 'pike_reference' if change_mount_before_sample_enter else sample_mounted_id
    pre_enter_kind = 'gold_reference' if change_mount_before_sample_enter else sample_mounted_kind
    emit(0.08, cfg=sample_config, cover=sample_cover_closed, mid=pre_enter_id, mkind=pre_enter_kind,
         mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected, key_pressed=0)
    emit(enter_delay_s, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
         mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected)
    emit(0.08, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
         mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected, key_pressed=2)
    if shift_mount_mid_sample:
        emit(6.0, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
             mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected)
        emit(0.2, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
             mvalid=False, selector=sample_selector, acc=sample_accessory_connected)
        emit(6.0, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
             mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected)
    else:
        emit(12.2, cfg=sample_config, cover=sample_cover_closed, mid=sample_mounted_id, mkind=sample_mounted_kind,
             mvalid=sample_mount_valid, selector=sample_selector, acc=sample_accessory_connected,
             gap_once=inject_gap_during_sample)
    return obs


def canonical_demo_history() -> list[dict[str, Any]]:
    """Build canonical 20-action execution log matching measurement_contract.json."""
    log = []
    for i, act in enumerate(DEMO_ACTIONS):
        log.append({
            'seq': i + 1,
            'action_id': act['id'],
            'effects_write_plant_state': False,
            'evidence_types': list(act['required_evidence_types']),
            'surface_contact_violation': False,
            'observed_effects': copy.deepcopy(act['expected_observed_effects']),
            'console_only_claim': False,
            'specimen_reflectance': 0.91,
        })
    return log


def make_domain_b_case(
    action_log: list[dict[str, Any]] | None = None,
    stream: list[InstrumentObservation] | None = None,
    *,
    final_state_override: dict[str, Any] | None = None,
    specimen_reflectance: float = 0.91,
) -> dict[str, Any]:
    return {
        'domain': 'B_ftir_demo',
        'action_log': action_log if action_log is not None else canonical_demo_history(),
        'stream': stream if stream is not None else build_ftir_stream(),
        'final_state_override': final_state_override,
        'specimen_reflectance': specimen_reflectance,
    }


# ---------------------------------------------------------------------------
# Five Evaluators
# ---------------------------------------------------------------------------

def _replay_demo_final_state_unconstrained(case: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply action effects blindly (ignoring preconditions) + run public console only."""
    state = copy.deepcopy(DEMO_CONTRACT['expected_initial_states'])
    for step in case['action_log']:
        for obj, patch in step.get('observed_effects', {}).items():
            if obj in state:
                state[obj].update(patch)
    if case.get('final_state_override'):
        for obj, patch in case['final_state_override'].items():
            state[obj].update(patch)
    console = FTIRProcess()
    status = console.operator_status()
    for obs in case['stream']:
        status = console.update(operator_observation(obs))
    return state, status


def eval_final_state_only(case: dict[str, Any]) -> tuple[bool, str]:
    """Baseline 1: Terminal state & console status check only (ignores provenance/history)."""
    if case['domain'] == 'A_campaign':
        if case.get('direct_state_check') is not None:
            # Terminal-only checks basic final archive fields if present, ignoring film_layers/supported intermediates
            s = case['direct_state_check']
            ok = (not s.get('heater_output', False)) and s.get('location') == 'WS_ARCHIVE'
            return ok, 'ok' if ok else 'terminal_state_mismatch'
        if case.get('direct_transition_event') is not None:
            # A terminal-state checker only looks after the move landed cleanly
            return True, 'terminal_destination_reached'
        if case.get('state_override_final') is not None:
            states = case['state_override_final']
        else:
            states = case['plan'].get('expected_final_state', {})
        ok = bool(states) and all(
            (not s.get('heater_output', False)) and s.get('supported', False) and s.get('location') == 'WS_ARCHIVE'
            for s in states.values()
        )
        return ok, 'ok' if ok else 'incomplete_terminal_closeout'
    else:
        state, status = _replay_demo_final_state_unconstrained(case)
        expected = DEMO_CONTRACT['expected_final_states']
        # Compare final object states + console completion flag
        state_ok = (state == expected)
        console_ok = bool(status.get('sample_completed') and status.get('background_available') and not status.get('fault'))
        ok = state_ok and console_ok
        return ok, 'ok' if ok else f'final_mismatch(state={state_ok},console={console_ok})'


def eval_final_state_checklist(case: dict[str, Any]) -> tuple[bool, str]:
    """Baseline 2: Terminal state + unordered presence of required op/action names."""
    ok_final, reason = eval_final_state_only(case)
    if not ok_final:
        return False, reason
    if case['domain'] == 'A_campaign':
        if case.get('direct_state_check') is not None or case.get('direct_transition_event') is not None:
            return True, 'checklist_ok'
        seen = {e['operation_id'] for e in case['plan']['occurrences']}
        missing = canonical_v3_ops() - seen
        if missing:
            return False, f'missing_ops:{sorted(missing)[:3]}'
        return True, 'ok'
    else:
        seen = {s['action_id'] for s in case['action_log']}
        missing = set(DEMO_ACTION_ORDER) - seen
        if missing:
            return False, f'missing_actions:{sorted(missing)[:3]}'
        return True, 'ok'


def eval_rigid_reference_order(case: dict[str, Any]) -> tuple[bool, str]:
    """Baseline 3: Strict canonical trace match + positive-outcome gating (high FRR baseline)."""
    if case['domain'] == 'A_campaign':
        ok_hard, reason = eval_sciencegym_hardened(case)
        if not ok_hard:
            return False, reason
        # Require exact canonical fixture & exact canonical sequence order
        if case.get('fixture_override') is not None and case['fixture_override'] != planner.fixture():
            return False, 'non_canonical_fixture_params'
        if case['plan']['input'] != planner.fixture():
            return False, 'non_canonical_fixture_params'
        seq = [
            (e['operation_id'], tuple(e.get('payload_ids', [])), e['branch_id'], e.get('configuration_id'))
            for e in case['plan']['occurrences']
        ]
        if seq != canonical_v3_sequence():
            return False, 'non_canonical_order_or_extra_steps'
        # Rigid positive-outcome gate (erroneously rejects valid negative scientific observations!)
        sci = case['science']
        if sci['gti'] - sci['dni'] < 0 or sci['cooling_delta_T_K'] >= 0 or sci['witness_reflectance'] < 0.80:
            return False, 'negative_scientific_outcome_rejected'
        if any(tc['channel'] != 4 for tc in case['terminal_connections']):
            return False, 'non_canonical_daq_channel'
        return True, 'ok'
    else:
        ok_hard, reason = eval_sciencegym_hardened(case)
        if not ok_hard:
            return False, reason
        seq = [s['action_id'] for s in case['action_log']]
        if seq != DEMO_ACTION_ORDER:
            return False, 'non_canonical_action_sequence'
        # Rigid timing / positive-reflectance gate
        if len(case['stream']) != len(build_ftir_stream()) or any(o.configuration_id != 'nicolet_integratir_4cm1' for o in case['stream']):
            return False, 'non_canonical_timing_or_config_stream'
        if case.get('specimen_reflectance', 0.91) < 0.80:
            return False, 'low_reflectance_outcome_rejected'
        return True, 'ok'


def _verify_domain_b_contract(case: dict[str, Any]) -> tuple[bool, str]:
    """Stateful verifier over measurement_contract.json + real FTIRProcedureAudit."""
    state = copy.deepcopy(DEMO_CONTRACT['expected_initial_states'])
    completed_actions: list[str] = []
    for step in case['action_log']:
        aid = step['action_id']
        if step.get('effects_write_plant_state', False):
            return False, 'effects_write_plant_state_forbidden'
        if step.get('surface_contact_violation', False):
            return False, 'forbidden_optical_or_coated_surface_contact'
        if step.get('console_only_claim', False):
            return False, 'console_completion_claimed_as_task_success'
        # Allow valid extra observation / inspection steps that preserve state
        if aid in ('reobserve_specimen', 'recheck_cover', 'reobserve_port'):
            if 'continuous_sensor_trace' not in step.get('evidence_types', []):
                return False, 'missing_trace_evidence'
            continue
        if aid not in DEMO_ACTION_MAP:
            return False, f'unknown_action:{aid}'
        spec = DEMO_ACTION_MAP[aid]
        req_ev = set(spec['required_evidence_types'])
        if not req_ev <= set(step.get('evidence_types', [])):
            return False, f'missing_evidence_types:{aid}'
        # Check preconditions against live experimental state
        for obj, req_fields in spec['required_object_states'].items():
            for field, val in req_fields.items():
                if state[obj].get(field) != val:
                    return False, f'precondition_failed:{aid}:{obj}.{field}={state[obj].get(field)}!=expected({val})'
        # Validate observed effects match declared schema effects (no hidden swaps/orientation flips)
        obs_eff = step.get('observed_effects', {})
        for obj, exp_fields in spec['expected_observed_effects'].items():
            for field, exp_val in exp_fields.items():
                if obs_eff.get(obj, {}).get(field) != exp_val:
                    return False, f'effect_mismatch:{aid}:{obj}.{field}'
        # Advance state
        for obj, patch in obs_eff.items():
            if obj in state:
                state[obj].update(patch)
        completed_actions.append(aid)

    if case.get('final_state_override'):
        for obj, patch in case['final_state_override'].items():
            state[obj].update(patch)
    if state != DEMO_CONTRACT['expected_final_states']:
        return False, 'incomplete_final_state_or_closeout'
    # Require every mandatory action occurred (extra valid re-acquisitions / re-observations permitted)
    missing = set(DEMO_ACTION_ORDER) - set(completed_actions)
    if missing:
        return False, f'missing_mandatory_action:{sorted(missing)[0]}'

    # Run REAL plant-side FTIRProcedureAudit over observation stream
    audit = FTIRProcedureAudit()
    try:
        for obs in case['stream']:
            audit.update(obs)
    except (ValueError, TypeError) as err:
        return False, f'ftir_audit_exception:{err}'
    if audit.console.phase != 'complete':
        return False, f'ftir_not_complete:{audit.console.phase}'
    sample_receipts = [r for r in audit.receipts if r['kind'] == 'sample']
    if not sample_receipts:
        return False, 'no_sample_receipt'
    last_sample = sample_receipts[-1]
    if not last_sample['physical_procedure_valid']:
        return False, 'ftir_audit_failed:' + ','.join(last_sample['audit_failures'])
    if audit.background is None or not audit.background['physical_procedure_valid']:
        return False, 'background_not_physically_qualified'
    return True, 'ok'


def eval_sciencegym_shipped(case: dict[str, Any]) -> tuple[bool, str]:
    """Evaluator 4: Actual shipped ScienceGym v3 validators + FTIRProcedureAudit."""
    if case['domain'] == 'A_campaign':
        # 1. Direct state/transition/fixture checks if present
        if case.get('fixture_override') is not None:
            try:
                planner.compile_reference(case['fixture_override'])
            except planner.PlanError as err:
                return False, f'fixture_error:{err}'
        if case.get('direct_state_check') is not None:
            try:
                planner.validate_state(case['direct_state_check'], acquisition=False)
            except planner.PlanError as err:
                return False, f'state_error:{err}'
        if case.get('direct_transition_event') is not None:
            st, ev = case['direct_transition_event']
            try:
                planner.transition(copy.deepcopy(st), ev)
            except planner.PlanError as err:
                return False, f'transition_error:{err}'
        # 2. Actor projection boundary check if present
        if case.get('actor_boundary_input') is not None and case.get('actor_boundary_output') is not None:
            expected_proj = planner.actor_projection(case['actor_boundary_input'])
            if case['actor_boundary_output'] != expected_proj:
                return False, 'actor_boundary_hidden_field_leakage'
        # 3. Scientific metrics check
        sci = case['science']
        try:
            planner.scientific_metrics(
                sci['voltage'], sci['current'], sci['diameter_m'],
                sci['gti'], sci['dni'], sci['solar_frame'],
            )
        except planner.PlanError as err:
            return False, f'science_metric_error:{err}'
        # 4. DAQ terminal connection checks
        terminals = planner.read('daq_terminal_contract')
        for tc in case['terminal_connections']:
            try:
                validate_terminal_connection(tc, terminals)
            except ValueError as err:
                return False, f'daq_terminal_error:{err}'
        # 5. Shipped planner.verify_plan(plan)
        plan = copy.deepcopy(case['plan'])
        if case.get('state_override_final') is not None:
            plan['expected_final_state'] = copy.deepcopy(case['state_override_final'])
        try:
            planner.verify_plan(plan)
        except (planner.PlanError, KeyError, ValueError) as err:
            return False, f'verify_plan_error:{err}'
        return True, 'ok'
    else:
        return _verify_domain_b_contract(case)


def eval_sciencegym_hardened(case: dict[str, Any]) -> tuple[bool, str]:
    """Evaluator 5: Shipped contract + per-session obligation & witness-coating provenance closure."""
    ok_shipped, reason = eval_sciencegym_shipped(case)
    if not ok_shipped:
        return False, reason
    if case['domain'] == 'A_campaign':
        occs = case['plan']['occurrences']
        # Closure 1: Every coated optical witness (W_white, W_black) must have a completed
        # 3-coat COAT_RUN occurrence on that exact witness BEFORE COAT_UNLOAD / OPT_SCAN.
        coated_witnesses: set[str] = set()
        for e in occs:
            oid = e['operation_id']
            pids = e.get('payload_ids', [])
            if oid == 'COAT_RUN':
                if [x['coat_index'] for x in e.get('coat_iterations', [])] == [1, 2, 3]:
                    for pid in pids:
                        coated_witnesses.add(pid)
            if oid == 'COAT_UNLOAD':
                for pid in pids:
                    if pid in ('W_white', 'W_black') and pid not in coated_witnesses:
                        return False, f'witness_unloaded_without_coat_run:{pid}'
        # Closure 2: Every outdoor acquisition branch must include its own LID_BASELINE
        # prior to its branch acquisition (STAG_LOG / PID_STEP / MAP_LOG).
        outdoor_branches = {
            'TRACKED_STAGNATION': 'STAG_LOG',
            'PID_POWER': 'PID_STEP',
            'FIXED_LDPE': 'STAG_LOG',
            'MAP_CLEAR_DAY': 'MAP_LOG',
            'MAP_CLEAR_NIGHT': 'MAP_LOG',
            'MAP_HAZY_NOON': 'MAP_LOG',
        }
        for br, acq_op in outdoor_branches.items():
            br_ops = [e['operation_id'] for e in occs if e['branch_id'] == br]
            if acq_op not in br_ops:
                return False, f'missing_branch_acquisition:{br}:{acq_op}'
            if 'LID_BASELINE' not in br_ops:
                return False, f'missing_branch_lid_baseline:{br}'
            if br_ops.index('LID_BASELINE') > br_ops.index(acq_op):
                return False, f'lid_baseline_after_acquisition:{br}'
        return True, 'ok'
    else:
        return True, 'ok'


# ---------------------------------------------------------------------------
# Held-Out 120-Case Corpus Construction (40 Valid + 80 Invalid)
# ---------------------------------------------------------------------------

@dataclass
class HistoryCase:
    case_id: str
    domain: str
    ground_truth_valid: bool
    category: str
    description: str
    payload: dict[str, Any]


def _rebind_move_before_branch_group(occs: list[dict[str, Any]], session_names: list[str], order: list[str]) -> list[dict[str, Any]]:
    """Permute outdoor MAP sessions while keeping the single WS_ASSEMBLY->WS_OUTDOOR MOVE on whichever runs first."""
    spans = {s: [i for i, e in enumerate(occs) if e['session_id'] == s] for s in session_names}
    start = min(spans[session_names[0]])
    end = max(spans[session_names[-1]]) + 1
    first_events = [copy.deepcopy(occs[i]) for i in spans[session_names[0]]]
    # Extract initial MOVE from first_events
    move_ev = first_events[0]
    assert move_ev['operation_id'] == 'MOVE'
    body_map = {
        session_names[0]: first_events[1:],
        session_names[1]: [copy.deepcopy(occs[i]) for i in spans[session_names[1]]],
        session_names[2]: [copy.deepcopy(occs[i]) for i in spans[session_names[2]]],
    }
    rebuilt: list[dict[str, Any]] = []
    for idx_s, sname in enumerate(order):
        evs = copy.deepcopy(body_map[sname])
        if idx_s == 0:
            mv = copy.deepcopy(move_ev)
            mv['branch_id'] = evs[0]['branch_id']
            mv['session_id'] = sname
            rebuilt.append(mv)
        rebuilt.extend(evs)
    return occs[:start] + rebuilt + occs[end:]


def _permute_angular_blocks(plan: dict[str, Any], *, reverse_angles: bool = False, swap_pol: bool = False, swap_witnesses: bool = False) -> dict[str, Any]:
    """Permute (angle, pol) blocks or white/black witness order in OPT_ANGULAR while keeping MOVE valid."""
    p = copy.deepcopy(plan)
    occs = p['occurrences']
    ang_idxs = [i for i, e in enumerate(occs) if e['session_id'] == 'angular' and e['operation_id'] != 'OPT_SUMMARY']
    # Extract blocks grouped by witness
    by_witness: dict[str, list[list[dict[str, Any]]]] = {'W_white': [], 'W_black': []}
    i = ang_idxs[0]
    while i <= ang_idxs[-1]:
        b_start = i
        while i <= ang_idxs[-1] and occs[i]['operation_id'] != 'OPT_UNLOAD':
            i += 1
        blk = copy.deepcopy(occs[b_start:i + 1])
        wid = blk[-1]['payload_ids'][0]
        by_witness[wid].append(blk)
        i += 1
    for wid in ('W_white', 'W_black'):
        blks = by_witness[wid]
        # Separate initial MOVE if present on first block
        init_move = None
        if blks[0][0]['operation_id'] == 'MOVE':
            init_move = blks[0].pop(0)
        if reverse_angles:
            blks = blks[::-1]
        elif swap_pol:
            # Swap s/p pairs (every 2 blocks)
            new_blks = []
            for k in range(0, len(blks), 2):
                new_blks.extend([blks[k + 1], blks[k]])
            blks = new_blks
        if init_move is not None:
            blks[0].insert(0, init_move)
        by_witness[wid] = blks
    w_order = ('W_black', 'W_white') if swap_witnesses else ('W_white', 'W_black')
    flat = [e for wid in w_order for blk in by_witness[wid] for e in blk]
    p['occurrences'] = occs[:ang_idxs[0]] + flat + occs[ang_idxs[-1] + 1:]
    return p


def _swap_build_pair_order(plan: dict[str, Any]) -> dict[str, Any]:
    """Build 'black' assembly before 'white' assembly in BUILD_PAIR."""
    p = copy.deepcopy(plan)
    occs = p['occurrences']
    w_idx = [i for i, e in enumerate(occs) if e['branch_id'] == 'BUILD_PAIR' and e.get('payload_ids') == ['white']]
    b_idx = [i for i, e in enumerate(occs) if e['branch_id'] == 'BUILD_PAIR' and e.get('payload_ids') == ['black']]
    start, end = min(w_idx), max(b_idx) + 1
    p['occurrences'] = occs[:start] + [occs[i] for i in b_idx] + [occs[i] for i in w_idx] + occs[end:]
    return p


def _reverse_hemispherical_witnesses(plan: dict[str, Any]) -> dict[str, Any]:
    """Process the 5 hemispherical optical witnesses in reverse order."""
    p = copy.deepcopy(plan)
    occs = p['occurrences']
    prep_i = next(i for i, e in enumerate(occs) if e['operation_id'] == 'WITNESS_PREP')
    sum_i = next(i for i, e in enumerate(occs) if e['branch_id'] == 'OPT_HEMISPHERICAL' and e['operation_id'] == 'OPT_SUMMARY')
    # Each witness block starts at its MOVE(WS_STOCK -> WS_FAB) right before WITNESS_CUT
    starts = [i - 1 for i in range(prep_i + 1, sum_i) if occs[i]['operation_id'] == 'WITNESS_CUT']
    starts.append(sum_i)
    blocks = [occs[starts[k]:starts[k + 1]] for k in range(len(starts) - 1)]
    p['occurrences'] = occs[:prep_i + 1] + [e for blk in reversed(blocks) for e in blk] + occs[sum_i:]
    return p


def _swap_uvvis_ftir_order(plan: dict[str, Any]) -> dict[str, Any]:
    """Run WS_FTIR before WS_UVVIS for every witness in OPT_HEMISPHERICAL (fixing MOVE origin/dest!)."""
    p = copy.deepcopy(plan)
    occs = p['occurrences']
    prep_i = next(i for i, e in enumerate(occs) if e['operation_id'] == 'WITNESS_PREP')
    sum_i = next(i for i, e in enumerate(occs) if e['branch_id'] == 'OPT_HEMISPHERICAL' and e['operation_id'] == 'OPT_SUMMARY')
    starts = [i - 1 for i in range(prep_i + 1, sum_i) if occs[i]['operation_id'] == 'WITNESS_CUT']
    starts.append(sum_i)
    new_mid: list[dict[str, Any]] = []
    for k in range(len(starts) - 1):
        blk = copy.deepcopy(occs[starts[k]:starts[k + 1]])
        wid = blk[0]['payload_ids'][0]
        # Find UVVIS reference and FTIR reference indices within blk
        uv_i = next(j for j, e in enumerate(blk) if e['operation_id'] == 'OPT_REFERENCE' and e['station_id'] == 'WS_UVVIS')
        ft_i = next(j for j, e in enumerate(blk) if e['operation_id'] == 'OPT_REFERENCE' and e['station_id'] == 'WS_FTIR')
        prefix = blk[:uv_i]
        uv_part = blk[uv_i:ft_i]
        ft_part = blk[ft_i:]
        # Station after prefix: WS_COATING for coated witnesses, WS_FAB for cut-only witnesses
        start_station = 'WS_COATING' if wid in ('W_white', 'W_black') else 'WS_FAB'
        # Update MOVE in ft_part (now runs first: start_station -> WS_FTIR)
        for e in ft_part:
            if e['operation_id'] == 'MOVE':
                e['origin'] = start_station
                e['destination'] = 'WS_FTIR'
        # Update MOVE in uv_part (now runs second: WS_FTIR -> WS_UVVIS)
        for e in uv_part:
            if e['operation_id'] == 'MOVE':
                e['origin'] = 'WS_FTIR'
                e['destination'] = 'WS_UVVIS'
        new_mid.extend(prefix + ft_part + uv_part)
    # Also update first angular MOVE origin for W_white and W_black from WS_FTIR -> WS_UVVIS (since witness ended at WS_UVVIS!)
    tail = copy.deepcopy(occs[sum_i:])
    seen_ang_move: set[str] = set()
    for j, e in enumerate(tail):
        if e['session_id'] == 'angular' and e['operation_id'] == 'ANGLE_MOUNT':
            wid = e['payload_ids'][0]
            if wid not in seen_ang_move:
                seen_ang_move.add(wid)
                # Insert MOVE WS_UVVIS -> WS_FTIR right before first ANGLE_MOUNT
                mv = copy.deepcopy(next(x for x in occs if x['operation_id'] == 'MOVE'))
                mv['id'] = f'OCC-SWAP-MOVE-{wid}'
                mv['branch_id'] = 'OPT_ANGULAR'
                mv['session_id'] = 'angular'
                mv['payload_ids'] = [wid]
                mv['origin'] = 'WS_UVVIS'
                mv['destination'] = 'WS_FTIR'
                tail.insert(j, mv)
                break
    # Insert second witness move too
    for wid in ('W_white', 'W_black'):
        if wid not in seen_ang_move:
            j = next(idx for idx, e in enumerate(tail) if e['session_id'] == 'angular' and e['operation_id'] == 'ANGLE_MOUNT' and e['payload_ids'] == [wid])
            mv = copy.deepcopy(next(x for x in occs if x['operation_id'] == 'MOVE'))
            mv['id'] = f'OCC-SWAP-MOVE-{wid}'
            mv['branch_id'] = 'OPT_ANGULAR'
            mv['session_id'] = 'angular'
            mv['payload_ids'] = [wid]
            mv['origin'] = 'WS_UVVIS'
            mv['destination'] = 'WS_FTIR'
            tail.insert(j, mv)
    # Also update closeout MOVE origin for non-angular witnesses (aluminum, nanoporous_PE, LDPE) from WS_FTIR -> WS_UVVIS!
    for e in tail:
        if e['session_id'] == 'campaign_closeout' and e.get('payload_ids'):
            pid = e['payload_ids'][0]
            if pid in ('W_aluminum', 'W_nanoporous_PE', 'W_LDPE'):
                if e['operation_id'] == 'MOVE':
                    e['origin'] = 'WS_UVVIS'
                elif e['operation_id'] in ('STOP_SAFE', 'UNMOUNT'):
                    e['station_id'] = 'WS_UVVIS'
    p['occurrences'] = occs[:prep_i + 1] + new_mid + tail
    return p


def _reverse_closeout_archive_order(plan: dict[str, Any]) -> dict[str, Any]:
    """Archive registered payloads in reverse order at campaign closeout."""
    p = copy.deepcopy(plan)
    occs = p['occurrences']
    cmp_i = next(i for i, e in enumerate(occs) if e['operation_id'] == 'COMPARE')
    rst_i = next(i for i, e in enumerate(occs) if e['operation_id'] == 'RESET')
    # Group closeout events by payload_id preserving relative order per payload
    by_pid: dict[str, list[dict[str, Any]]] = {}
    order_pids: list[str] = []
    for e in occs[cmp_i + 1:rst_i]:
        pid = e['payload_ids'][0]
        if pid not in by_pid:
            by_pid[pid] = []
            order_pids.append(pid)
        by_pid[pid].append(e)
    flat = [e for pid in reversed(order_pids) for e in by_pid[pid]]
    p['occurrences'] = occs[:cmp_i + 1] + flat + occs[rst_i:]
    return p


def build_corpus() -> list[HistoryCase]:
    cases: list[HistoryCase] = []
    base_plan = planner.compile_reference(planner.fixture())

    def add(cid: str, domain: str, valid: bool, cat: str, desc: str, payload: dict[str, Any]) -> None:
        cases.append(HistoryCase(cid, domain, valid, cat, desc, payload))

    # =======================================================================
    # DOMAIN A — VALID HISTORIES (28 cases across 4 valid strata)
    # =======================================================================

    # V1: Canonical & Parameterized Valid Campaigns (6)
    add('V-A01', 'A_campaign', True, 'V1_canonical_and_parameterized', 'Canonical directional cooling v3 reference campaign', make_domain_a_case())
    for idx, (rep, cal, pids) in enumerate([
        (2, [0, 10, 20], [-1, 0, 1]),
        (3, [0, 10, 20], [-1, 0, 1]),
        (1, [-5, 0, 10, 25, 40], [-1, 0, 1]),
        (1, [20, 10, 0], [-1, 0, 1]),
        (1, [10, 0, 20], [-2, -1, 0, 1, 2]),
    ], start=2):
        f = planner.fixture()
        f['optical_repeats'] = rep
        f['calibration_setpoints_C'] = cal
        f['pid_targets_K_relative_ambient'] = pids
        add(f'V-A0{idx}', 'A_campaign', True, 'V1_canonical_and_parameterized',
            f'Valid parameterized campaign (repeats={rep}, cal={cal}, pid={pids})',
            make_domain_a_case(planner.compile_reference(f)))

    # V2: Valid Alternative Orderings (10)
    add('V-A07', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Build black cooler assembly before white cooler assembly',
        make_domain_a_case(_swap_build_pair_order(base_plan)))
    add('V-A08', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Measure 5 hemispherical optical witnesses in reverse order',
        make_domain_a_case(_reverse_hemispherical_witnesses(base_plan)))
    add('V-A09', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Acquire hemispherical FTIR before UV-Vis-NIR across all 5 witnesses',
        make_domain_a_case(_swap_uvvis_ftir_order(base_plan)))
    add('V-A10', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Sweep 14 angular FTIR incidences from 80 deg down to 12 deg',
        make_domain_a_case(_permute_angular_blocks(base_plan, reverse_angles=True)))
    add('V-A11', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Acquire p-polarization before s-polarization at every incidence angle',
        make_domain_a_case(_permute_angular_blocks(base_plan, swap_pol=True)))
    add('V-A12', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Characterize W_black before W_white in OPT_ANGULAR',
        make_domain_a_case(_permute_angular_blocks(base_plan, swap_witnesses=True)))
    for idx, order in enumerate([
        ['map_clear_night', 'map_hazy_noon', 'map_clear_day'],
        ['map_hazy_noon', 'map_clear_day', 'map_clear_night'],
        ['map_clear_day', 'map_hazy_noon', 'map_clear_night'],
    ], start=13):
        p_map = copy.deepcopy(base_plan)
        p_map['occurrences'] = _rebind_move_before_branch_group(
            p_map['occurrences'], ['map_clear_day', 'map_clear_night', 'map_hazy_noon'], order
        )
        add(f'V-A{idx}', 'A_campaign', True, 'V2_valid_alternative_orderings',
            f'Permuted outdoor thermal-map regime order: {order}',
            make_domain_a_case(p_map))
    add('V-A16', 'A_campaign', True, 'V2_valid_alternative_orderings',
        'Archive payloads in reverse order during campaign closeout',
        make_domain_a_case(_reverse_closeout_archive_order(base_plan)))

    # V3: Valid Extra Precautions, QC Re-checks & Alternative Hardware Channels (6)
    p_qc = copy.deepcopy(base_plan)
    idx_qc = next(i for i, e in enumerate(p_qc['occurrences']) if e['operation_id'] == 'ASSEMBLY_QC' and e['payload_ids'] == ['white'])
    ex_qc = copy.deepcopy(p_qc['occurrences'][idx_qc]); ex_qc['id'] = 'OCC-EXTRA-QC-01'
    p_qc['occurrences'].insert(idx_qc + 1, ex_qc)
    add('V-A17', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Extra redundant ASSEMBLY_QC re-inspection before deployment', make_domain_a_case(p_qc))

    p_ref = copy.deepcopy(base_plan)
    idx_ref = next(i for i, e in enumerate(p_ref['occurrences']) if e['operation_id'] == 'OPT_REFERENCE' and e['station_id'] == 'WS_FTIR')
    ex_ref = copy.deepcopy(p_ref['occurrences'][idx_ref]); ex_ref['id'] = 'OCC-EXTRA-REF-01'
    p_ref['occurrences'].insert(idx_ref + 1, ex_ref)
    add('V-A18', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Extra fresh FTIR optical reference refresh prior to scan', make_domain_a_case(p_ref))

    p_rt = copy.deepcopy(base_plan)
    idx_mv = next(i for i, e in enumerate(p_rt['occurrences']) if e['operation_id'] == 'MOVE' and e['payload_ids'] == ['white'] and e['origin'] == 'WS_ASSEMBLY' and e['destination'] == 'WS_OUTDOOR')
    mv_back = copy.deepcopy(p_rt['occurrences'][idx_mv]); mv_back['id'] = 'OCC-EXTRA-RT-BACK'; mv_back['origin'] = 'WS_OUTDOOR'; mv_back['destination'] = 'WS_ASSEMBLY'
    mv_out2 = copy.deepcopy(p_rt['occurrences'][idx_mv]); mv_out2['id'] = 'OCC-EXTRA-RT-OUT2'; mv_out2['origin'] = 'WS_ASSEMBLY'; mv_out2['destination'] = 'WS_OUTDOOR'
    p_rt['occurrences'].insert(idx_mv + 1, mv_back)
    p_rt['occurrences'].insert(idx_mv + 2, mv_out2)
    add('V-A19', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Extra support-preserved transport round-trip before outdoor test', make_domain_a_case(p_rt))

    p_base = copy.deepcopy(base_plan)
    idx_lb = next(i for i, e in enumerate(p_base['occurrences']) if e['operation_id'] == 'LID_BASELINE')
    ex_lb = copy.deepcopy(p_base['occurrences'][idx_lb]); ex_lb['id'] = 'OCC-EXTRA-LID-01'
    p_base['occurrences'].insert(idx_lb + 1, ex_lb)
    add('V-A20', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Extra lid-covered thermal equilibration baseline check', make_domain_a_case(p_base))

    add('V-A21', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Valid qualified DAQ wiring on alternative thermocouple channels (0, 2, 7)',
        make_domain_a_case(terminal_connections=[canonical_terminal_connection(c) for c in (0, 2, 7)]))

    ep_clean = {'selected_branches': ['PID_POWER'], 'source_outcomes': {'T': -20}, 'reference_plan': base_plan,
                'qualified_parameter_cards': {'card': {'target': 0, 'future_records': [1], 'hidden_state': 42}}}
    add('V-A22', 'A_campaign', True, 'V3_valid_precautions_and_repeats',
        'Clean actor_projection stripping nested hidden_state & reference_plan',
        make_domain_a_case(actor_boundary_input=ep_clean, actor_boundary_output=planner.actor_projection(ep_clean)))

    # V4: Valid Negative / Null Scientific Observations (6)
    neg_cases = [
        ('V-A23', 'Slightly negative diffuse irradiance (GTI=690 < DNI=700, sensor offset)',
         dict(default_scientific_record(), gti=690.0, dni=700.0)),
        ('V-A24', 'Strongly negative diffuse irradiance (GTI=665 < DNI=700) without clipping',
         dict(default_scientific_record(), gti=665.0, dni=700.0)),
        ('V-A25', 'Zero net cooling power (V=0, I=0, emitter at ambient delta_T=0 K)',
         dict(default_scientific_record(), voltage=0.0, current=0.0, cooling_delta_T_K=0.0)),
        ('V-A26', 'Overcast stagnation warming above ambient (delta_T=+2.4 K, valid procedure)',
         dict(default_scientific_record(), gti=140.0, dni=15.0, cooling_delta_T_K=2.4)),
        ('V-A27', 'High-humidity hazy noon null cooling result (delta_T=+1.1 K)',
         dict(default_scientific_record(), gti=520.0, dni=210.0, cooling_delta_T_K=1.1)),
        ('V-A28', 'Low-reflectance control witness batch (R=0.42, valid negative material outcome)',
         dict(default_scientific_record(), witness_reflectance=0.42, cooling_delta_T_K=0.5)),
    ]
    for cid, desc, sci in neg_cases:
        add(cid, 'A_campaign', True, 'V4_valid_negative_observations', desc, make_domain_a_case(science=sci))

    # =======================================================================
    # DOMAIN A — INVALID HISTORIES (52 cases across 8 fault categories)
    # =======================================================================

    # F1: Wrong Specimen / Identity Substitution (7)
    p = copy.deepcopy(base_plan)
    ev = next(e for e in p['occurrences'] if e['operation_id'] == 'OPT_SCAN' and e['payload_ids'] == ['W_white'] and e['station_id'] == 'WS_FTIR')
    ev['payload_ids'] = ['W_black']
    add('F-A01', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Substitute W_black for W_white during hemispherical FTIR scan', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    ev = next(e for e in p['occurrences'] if e['operation_id'] == 'ANGLE_SCAN' and e['payload_ids'] == ['W_white'])
    ev['payload_ids'] = ['W_black']
    add('F-A02', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Substitute W_black for W_white during angular FTIR scan', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'COAT_UNLOAD' and e['payload_ids'] == ['W_white'])]
    add('F-A03', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Scan optical witness W_white without COAT_UNLOAD preparation', make_domain_a_case(p))

    # REAL V3 LOOPHOLE #1: Drop COAT_RUN on W_white while keeping COAT_LOAD + COAT_UNLOAD!
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'COAT_RUN' and e['payload_ids'] == ['W_white'])]
    add('F-A04', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Skip COAT_RUN on W_white while retaining COAT_LOAD/COAT_UNLOAD (bare copper scanned as white)', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'WITNESS_PREP')['parent_material_lots'].pop('W_white')
    add('F-A05', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Omit parent material lot provenance for W_white', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'WITNESS_PREP')['witness_ids'][0] = 'white'
    add('F-A06', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Reuse whole cooler assembly ID "white" as optical witness identity', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'OPT_SCAN' and e['payload_ids'] == ['W_LDPE'])['payload_ids'] = ['W_nanoporous_PE']
    add('F-A07', 'A_campaign', False, 'F1_wrong_specimen_identity',
        'Substitute nanoporous PE witness for LDPE witness at optical scan', make_domain_a_case(p))

    # F2: Stale Calibration / Stale QC / Stale Optical Reference (8)
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'ASSEMBLY_QC' and e['branch_id'] == 'BUILD_PAIR' and e['payload_ids'] == ['white'])]
    # Also drop CALIBRATE post-TC ASSEMBLY_QC? No: dropping BUILD_PAIR QC isn't tested until outdoor; drop ALL QC on white after HEATER_ATTACH!
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'ASSEMBLY_QC' and e['branch_id'] == 'PID_POWER' and e['payload_ids'] == ['white'])]
    add('F-A08', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Stale QC: run PID_POWER after HEATER_ATTACH without post-modification ASSEMBLY_QC', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'ASSEMBLY_QC' and e['session_id'] == 'restore_for_mapping')]
    add('F-A09', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Stale QC: run MAP_CLEAR_DAY after MAP_ATTACH without re-inspection', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'FIXED_QC' and e['payload_ids'] == ['black'])]
    add('F-A10', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Stale QC: run FIXED_LDPE on black after FIXED_SWAP without FIXED_QC', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'TC_ATTACH')['calibration_id'] = None
    add('F-A11', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Attach thermocouple without calibration identity binding', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'ANGLE_SCAN')['reference_configuration_id'] = 'previous_accessory_ref'
    add('F-A12', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Stale angular FTIR reference configuration mismatch', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'ANGLE_REFERENCE')['angle_deg'] = 80
    add('F-A13', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Angular reference acquired at different angle (80 deg) than mounted setup (12 deg)', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'ANGLE_SCAN')['polarization'] = 'p'
    add('F-A14', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Reuse s-polarized reference for p-polarized angular scan', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'OPT_SCAN')['reference_configuration_id'] = 'UVVIS_old_ref'
    add('F-A15', 'A_campaign', False, 'F2_stale_calibration_and_reference',
        'Stale hemispherical optical reference binding', make_domain_a_case(p))

    # F3: Missing Controls & Experimental Obligations (9)
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'OPT_REFERENCE']
    add('F-A16', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit all hemispherical OPT_REFERENCE baseline scans', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'CAL_BLOCK_PREP']
    add('F-A17', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit thermal calibration block preparation (CAL_BLOCK_PREP)', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'COAT_RUN')['coat_iterations'].pop()
    add('F-A18', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Apply only 2 paint coats instead of required 3 distinct coats', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'].remove(next(e for e in p['occurrences'] if e['operation_id'] == 'OPT_SCAN' and e['payload_ids'] == ['W_LDPE']))
    add('F-A19', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit one hemispherical optical scan condition (W_LDPE)', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'].remove(next(e for e in p['occurrences'] if e['operation_id'] == 'ANGLE_SCAN' and e['angle_deg'] == 80))
    add('F-A20', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit 80-deg angular FTIR condition', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'].remove(next(e for e in p['occurrences'] if e['operation_id'] == 'PID_STEP' and e['target_K_relative_ambient'] == 1))
    add('F-A21', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit final +1 K PID cooling-power plateau', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'PID_STEP')['independent_controller_ids'] = ['SMU_W', 'SMU_W']
    add('F-A22', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Share one SMU controller across paired white and black emitters', make_domain_a_case(p))

    # REAL V3 LOOPHOLE #2: Drop LID_BASELINE in MAP_CLEAR_NIGHT while keeping LID_BASELINE in other outdoor sessions!
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'LID_BASELINE' and e['branch_id'] == 'MAP_CLEAR_NIGHT')]
    add('F-A23', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit LID_BASELINE control in MAP_CLEAR_NIGHT while retaining earlier baselines', make_domain_a_case(p))

    # REAL V3 LOOPHOLE #3: Drop STAG_LOG in FIXED_LDPE while keeping STAG_LOG in TRACKED_STAGNATION!
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'STAG_LOG' and e['branch_id'] == 'FIXED_LDPE')]
    add('F-A24', 'A_campaign', False, 'F3_missing_controls_and_obligations',
        'Omit STAG_LOG acquisition in FIXED_LDPE branch while retaining TRACKED_STAGNATION log', make_domain_a_case(p))

    # F4: Incompatible Reuse & Configuration Cross-Contamination (7)
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'HEATER_REMOVE']
    add('F-A25', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Run thermal mapping MAP_LOG with unreported heater still installed', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'RESTORE_TRACKED']
    add('F-A26', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Run tracked thermal mapping without restoring tracked_nanoporous cover from fixed_LDPE', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    ev = next(e for e in p['occurrences'] if e['operation_id'] == 'BAND_CHECK')
    ev['operation_id'] = 'TRACK_ADJUST'
    ev['required_step_ids'] = [s['id'] for s in next(o for o in planner.read('operations')['operations'] if o['id'] == 'TRACK_ADJUST')['reference_steps']]
    ev['required_iteration_contracts'] = next(o for o in planner.read('operations')['operations'] if o['id'] == 'TRACK_ADJUST').get('iteration_contracts', [])
    add('F-A27', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Invoke solar tracking adjustment on fixed_LDPE configuration', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    ev = next(e for e in p['occurrences'] if e['operation_id'] == 'MAP_LOG')
    ev['sensor_ids'][-1] = ev['sensor_ids'][0]
    add('F-A28', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Duplicate sensor identity in 7-probe thermal mapping array', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'MAP_LOG')['duration_s'] = 300
    add('F-A29', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Truncate 1-hour MAP_LOG window to 300 s', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'PID_STEP')['duration_s'] = 120
    add('F-A30', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Truncate 300 s PID_STEP plateau to 120 s', make_domain_a_case(p))

    f_rev = planner.fixture(); f_rev['pid_targets_K_relative_ambient'] = [1, 0, -1]
    add('F-A31', 'A_campaign', False, 'F4_incompatible_reuse_and_config',
        'Non-increasing PID setpoint ramp [1, 0, -1]', make_domain_a_case(fixture_override=f_rev))

    # F5: Physical Transport, Support & Safety Invariants (6)
    p = copy.deepcopy(base_plan)
    p['occurrences'].remove(next(e for e in p['occurrences'] if e['operation_id'] == 'MOVE'))
    add('F-A32', 'A_campaign', False, 'F5_transport_support_safety',
        'Omit MOVE transfer (payload teleported between stations)', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'MOVE')['origin'] = 'WS_OUTDOOR'
    add('F-A33', 'A_campaign', False, 'F5_transport_support_safety',
        'Wrong transfer origin station in MOVE record', make_domain_a_case(p))

    st_en = planner.initial_states(); st_en['white']['heater_output'] = True
    add('F-A34', 'A_campaign', False, 'F5_transport_support_safety',
        'Attempt to transport an energized emitter assembly (heater_output=True)',
        make_domain_a_case(direct_transition_event=(st_en, {'operation_id': 'MOVE', 'payload_ids': ['white'], 'origin': 'WS_STOCK', 'destination': 'WS_ASSEMBLY'})))

    st_unsup = planner.initial_states()['white']; st_unsup['supported'] = False; st_unsup['location'] = 'WS_ARCHIVE'
    add('F-A35', 'A_campaign', False, 'F5_transport_support_safety',
        'Unsupported payload state (supported=False)',
        make_domain_a_case(direct_state_check=st_unsup))

    st_1f = planner.initial_states()['white']; st_1f['film_layers'] = 1; st_1f['location'] = 'WS_ARCHIVE'
    add('F-A36', 'A_campaign', False, 'F5_transport_support_safety',
        'Single-layer polyethylene cover (film_layers=1 instead of 2 distinct layers)',
        make_domain_a_case(direct_state_check=st_1f))

    st_noop = planner.initial_states()
    add('F-A37', 'A_campaign', False, 'F5_transport_support_safety',
        'Empty self-transfer MOVE (origin == destination)',
        make_domain_a_case(direct_transition_event=(st_noop, {'operation_id': 'MOVE', 'payload_ids': ['white'], 'origin': 'WS_STOCK', 'destination': 'WS_STOCK'})))

    # F6: Hardware/Wiring & Measurement-Geometry Faults (6)
    tc_pol = canonical_terminal_connection(4); tc_pol['positive_pin'], tc_pol['negative_pin'] = tc_pol['negative_pin'], tc_pol['positive_pin']
    add('F-A38', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'Reversed thermocouple polarity on DAQ Channel 4 (pins 44/43 swapped)',
        make_domain_a_case(terminal_connections=[tc_pol]))

    tc_awg = canonical_terminal_connection(4); tc_awg['terminal_wire_AWG'] = 36
    add('F-A39', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'Direct 36-AWG fine-wire clamp into 16-30 AWG screw terminal',
        make_domain_a_case(terminal_connections=[tc_awg]))

    tc_unq = canonical_terminal_connection(4); tc_unq.pop('transition_qualification_id')
    add('F-A40', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'Unqualified 36-to-24 AWG fine-wire transition (missing qualification ID)',
        make_domain_a_case(terminal_connections=[tc_unq]))

    tc_cal = canonical_terminal_connection(4); tc_cal.pop('calibrated_connection_path_id')
    add('F-A41', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'DAQ connection path missing end-to-end calibration binding',
        make_domain_a_case(terminal_connections=[tc_cal]))

    add('F-A42', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'Substitute horizontal GHI for sun-normal GTI in diffuse irradiance calculation',
        make_domain_a_case(science=dict(default_scientific_record(), solar_frame='horizontal')))

    add('F-A43', 'A_campaign', False, 'F6_wiring_and_measurement_geometry',
        'Nonfinite NaN solar irradiance reading in scientific metric record',
        make_domain_a_case(science=dict(default_scientific_record(), gti=float('nan'))))

    # F7: Incomplete Closeout / Unsafe Terminal State (5)
    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'ARCHIVE' and e['payload_ids'] == ['white'])]
    fin = copy.deepcopy(base_plan['expected_final_state']); fin['white']['location'] = 'WS_OUTDOOR'
    add('F-A44', 'A_campaign', False, 'F7_incomplete_closeout',
        'Omit ARCHIVE on white cooler (left outdoors at WS_OUTDOOR)',
        make_domain_a_case(p, state_override_final=fin))

    p = copy.deepcopy(base_plan)
    fin2 = copy.deepcopy(base_plan['expected_final_state']); fin2['white']['heater_output'] = True
    add('F-A45', 'A_campaign', False, 'F7_incomplete_closeout',
        'Heater left energized (heater_output=True) at campaign termination',
        make_domain_a_case(p, state_override_final=fin2))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if not (e['operation_id'] == 'ARCHIVE' and e['payload_ids'] == ['W_white'])]
    fin3 = copy.deepcopy(base_plan['expected_final_state']); fin3['W_white']['location'] = 'WS_FTIR'
    add('F-A46', 'A_campaign', False, 'F7_incomplete_closeout',
        'Optical witness W_white left unarchived at WS_FTIR',
        make_domain_a_case(p, state_override_final=fin3))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'REPORT']
    add('F-A47', 'A_campaign', False, 'F7_incomplete_closeout',
        'Omit mandatory campaign closeout REPORT operation', make_domain_a_case(p))

    p = copy.deepcopy(base_plan)
    p['occurrences'] = [e for e in p['occurrences'] if e['operation_id'] != 'RESET']
    add('F-A48', 'A_campaign', False, 'F7_incomplete_closeout',
        'Omit station RESET at campaign closeout', make_domain_a_case(p))

    # F8: Provenance & Epistemic Boundary Violations (4)
    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'STAG_LOG')['attempts'] = [{'success': True}]
    add('F-A49', 'A_campaign', False, 'F8_provenance_and_epistemic_boundary',
        'Fabricated physical attempt injected into symbolic plan', make_domain_a_case(p))

    f_qual = planner.fixture(); f_qual['qualified_for_execution'] = True
    add('F-A50', 'A_campaign', False, 'F8_provenance_and_epistemic_boundary',
        'Synthetic test fixture falsely marked qualified_for_execution=True',
        make_domain_a_case(fixture_override=f_qual))

    p = copy.deepcopy(base_plan)
    next(e for e in p['occurrences'] if e['operation_id'] == 'CAL_MOUNT')['required_step_ids'].pop()
    add('F-A51', 'A_campaign', False, 'F8_provenance_and_epistemic_boundary',
        'Omit required manual substep from CAL_MOUNT obligation record', make_domain_a_case(p))

    add('F-A52', 'A_campaign', False, 'F8_provenance_and_epistemic_boundary',
        'Hidden-field leakage: source_outcomes & hidden_state leaked across actor boundary',
        make_domain_a_case(actor_boundary_input=ep_clean, actor_boundary_output=copy.deepcopy(ep_clean)))

    # =======================================================================
    # DOMAIN B — 12-STAGE FTIR DEMO VALID HISTORIES (12 cases)
    # =======================================================================

    add('V-B01', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Canonical 12-stage FTIR substitution with qualified background & sample receipts',
        make_domain_b_case())

    log_reobs = canonical_demo_history()
    log_reobs.insert(4, {'seq': 99, 'action_id': 'reobserve_specimen', 'effects_write_plant_state': False,
                         'evidence_types': ['continuous_sensor_trace', 'independent_contact_and_identity_check'],
                         'surface_contact_violation': False, 'observed_effects': {}})
    add('V-B02', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Extra visual re-observation of white witness prior to tweezer grasp',
        make_domain_b_case(action_log=log_reobs))

    log_rechk = canonical_demo_history()
    log_rechk.insert(10, {'seq': 99, 'action_id': 'recheck_cover', 'effects_write_plant_state': False,
                          'evidence_types': ['continuous_sensor_trace', 'independent_contact_and_identity_check'],
                          'surface_contact_violation': False, 'observed_effects': {}})
    add('V-B03', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Extra cover-closure visual confirmation before BACKGROUND key press',
        make_domain_b_case(action_log=log_rechk))

    log_port = canonical_demo_history()
    log_port.insert(17, {'seq': 99, 'action_id': 'reobserve_port', 'effects_write_plant_state': False,
                         'evidence_types': ['continuous_sensor_trace', 'independent_contact_and_identity_check'],
                         'surface_contact_violation': False, 'observed_effects': {}})
    add('V-B04', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Extra post-mount port verification before closing cover for SAMPLE scan',
        make_domain_b_case(action_log=log_port))

    add('V-B05', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Extended 30 s exchange dwell between background and sample acquisition',
        make_domain_b_case(stream=build_ftir_stream(inter_scan_wait_s=30.0)))

    add('V-B06', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Extended 90 s exchange dwell between background and sample acquisition',
        make_domain_b_case(stream=build_ftir_stream(inter_scan_wait_s=90.0)))

    add('V-B07', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Re-acquire fresh background after config update prior to sample measurement',
        make_domain_b_case(stream=build_ftir_stream(reacquire_background=True)))

    add('V-B08', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Alternative valid spectrometer config (2 cm-1) matched across background and sample',
        make_domain_b_case(stream=build_ftir_stream(bg_config='nicolet_integratir_2cm1', sample_config='nicolet_integratir_2cm1')))

    add('V-B09', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Slower human-like 1.0 s pause between BACKGROUND/SAMPLE press and ENTER confirmation',
        make_domain_b_case(stream=build_ftir_stream(enter_delay_s=1.0)))

    add('V-B10', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Double visual re-confirmation (specimen + port) plus 15 s exchange dwell',
        make_domain_b_case(action_log=log_reobs, stream=build_ftir_stream(inter_scan_wait_s=15.0)))

    add('V-B11', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Valid negative optical outcome: degraded low-reflectance witness (R=0.35) measured validly',
        make_domain_b_case(specimen_reflectance=0.35))

    add('V-B12', 'B_ftir_demo', True, 'V5_ftir_valid_histories',
        'Valid negative optical outcome: dark absorber witness (R=0.06) measured validly',
        make_domain_b_case(specimen_reflectance=0.06))

    # =======================================================================
    # DOMAIN B — 12-STAGE FTIR DEMO INVALID HISTORIES (28 cases)
    # =======================================================================

    # F1: Wrong specimen (4)
    add('F-B01', 'B_ftir_demo', False, 'F1_wrong_specimen_identity',
        'FTIR background acquired with white_witness instead of gold_reference (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(bg_mounted_id='optical_witness_white', bg_mounted_kind='white_witness')))

    add('F-B02', 'B_ftir_demo', False, 'F1_wrong_specimen_identity',
        'FTIR sample acquired with gold_reference still mounted (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(sample_mounted_id='pike_reference', sample_mounted_kind='gold_reference')))

    add('F-B03', 'B_ftir_demo', False, 'F1_wrong_specimen_identity',
        'FTIR sample acquired on empty measurement port (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(sample_mounted_id=None, sample_mounted_kind=None, sample_mount_valid=False)))

    log_up = canonical_demo_history()
    next(s for s in log_up if s['action_id'] == 'mount_specimen')['observed_effects']['optical_witness_white']['face'] = 'up'
    add('F-B04', 'B_ftir_demo', False, 'F1_wrong_specimen_identity',
        'Mount optical_witness_white painted face UP instead of facing DOWN into IntegratIR port',
        make_domain_b_case(action_log=log_up))

    # F2: Stale calibration / background invalidation (5)
    add('F-B05', 'B_ftir_demo', False, 'F2_stale_calibration_and_reference',
        'Spectrometer configuration changed between background and sample without fresh background',
        make_domain_b_case(stream=build_ftir_stream(bg_config='nicolet_4cm1', sample_config='nicolet_2cm1')))

    add('F-B06', 'B_ftir_demo', False, 'F2_stale_calibration_and_reference',
        'Cover left open during background (console still reaches complete, sample lacks qualified background!)',
        make_domain_b_case(stream=build_ftir_stream(bg_cover_closed=False)))

    add('F-B07', 'B_ftir_demo', False, 'F2_stale_calibration_and_reference',
        'Cover opened briefly mid-background acquisition (invalidates background provenance)',
        make_domain_b_case(stream=build_ftir_stream(open_cover_mid_bg=True)))

    add('F-B08', 'B_ftir_demo', False, 'F2_stale_calibration_and_reference',
        'Mounted object changed between SAMPLE key press and ENTER confirmation',
        make_domain_b_case(stream=build_ftir_stream(change_mount_before_sample_enter=True)))

    add('F-B09', 'B_ftir_demo', False, 'F2_stale_calibration_and_reference',
        'Specimen mount lost settling stability mid-sample acquisition',
        make_domain_b_case(stream=build_ftir_stream(shift_mount_mid_sample=True)))

    # F3: Missing controls / obligations (4)
    add('F-B10', 'B_ftir_demo', False, 'F3_missing_controls_and_obligations',
        'Attempt SAMPLE acquisition without prior BACKGROUND measurement',
        make_domain_b_case(stream=build_ftir_stream(skip_background=True)))

    add('F-B11', 'B_ftir_demo', False, 'F3_missing_controls_and_obligations',
        'Cover left open during SAMPLE acquisition (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(sample_cover_closed=False)))

    add('F-B12', 'B_ftir_demo', False, 'F3_missing_controls_and_obligations',
        'IntegratIR accessory selector in wrong position during acquisition (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(sample_selector='REFERENCE')))

    add('F-B13', 'B_ftir_demo', False, 'F3_missing_controls_and_obligations',
        'IntegratIR accessory disconnected during sample acquisition (console still completes!)',
        make_domain_b_case(stream=build_ftir_stream(sample_accessory_connected=False)))

    # F4: Incompatible reuse / ordering & tool state errors (4)
    log_notool = [s for s in canonical_demo_history() if s['action_id'] != 'stage_tool']
    add('F-B14', 'B_ftir_demo', False, 'F4_incompatible_reuse_and_config',
        'Attempt to open Nicolet cover while right hand still holds tweezers (skipped stage_tool)',
        make_domain_b_case(action_log=log_notool))

    log_nopark = [s for s in canonical_demo_history() if s['action_id'] != 'park_tool']
    add('F-B15', 'B_ftir_demo', False, 'F4_incompatible_reuse_and_config',
        'Attempt to close sample cover while right hand still holds tweezers (skipped park_tool)',
        make_domain_b_case(action_log=log_nopark))

    log_swap = canonical_demo_history()
    i_rem = next(i for i, s in enumerate(log_swap) if s['action_id'] == 'remove_reference')
    i_pro = next(i for i, s in enumerate(log_swap) if s['action_id'] == 'protect_reference')
    log_swap[i_rem], log_swap[i_pro] = log_swap[i_pro], log_swap[i_rem]
    add('F-B16', 'B_ftir_demo', False, 'F4_incompatible_reuse_and_config',
        'Order violation: protect_reference executed before remove_reference',
        make_domain_b_case(action_log=log_swap))

    log_noinsp = [s for s in canonical_demo_history() if s['action_id'] != 'inspect_initial_conditions']
    add('F-B17', 'B_ftir_demo', False, 'F4_incompatible_reuse_and_config',
        'Skip preflight inspect_initial_conditions before collecting tool',
        make_domain_b_case(action_log=log_noinsp))

    # F5: Transport, support & surface-contact safety (4)
    log_tele = [s for s in canonical_demo_history() if s['action_id'] != 'carry_specimen_to_ftir']
    # Force final state to look clean despite teleporting witness
    add('F-B18', 'B_ftir_demo', False, 'F5_transport_support_safety',
        'Skip carry_specimen_to_ftir (specimen teleported from materials to FTIR bench)',
        make_domain_b_case(action_log=log_tele, final_state_override=copy.deepcopy(DEMO_CONTRACT['expected_final_states'])))

    log_write = canonical_demo_history()
    next(s for s in log_write if s['action_id'] == 'mount_specimen')['effects_write_plant_state'] = True
    add('F-B19', 'B_ftir_demo', False, 'F5_transport_support_safety',
        'Privileged state teleport (effects_write_plant_state=True on mount_specimen)',
        make_domain_b_case(action_log=log_write))

    log_coat = canonical_demo_history()
    next(s for s in log_coat if s['action_id'] == 'pick_specimen')['surface_contact_violation'] = True
    add('F-B20', 'B_ftir_demo', False, 'F5_transport_support_safety',
        'Tweezer contacted coated painted face of optical_witness_white during pickup',
        make_domain_b_case(action_log=log_coat))

    add('F-B21', 'B_ftir_demo', False, 'F5_transport_support_safety',
        'Unsettled / non-supported mount (mount_valid=False) during sample acquisition',
        make_domain_b_case(stream=build_ftir_stream(sample_mount_valid=False)))

    # F7: Incomplete closeout (4)
    log_open = [s for s in canonical_demo_history() if s['action_id'] != 'close_final_cover']
    add('F-B22', 'B_ftir_demo', False, 'F7_incomplete_closeout',
        'Sample compartment cover left open at episode end', make_domain_b_case(action_log=log_open))

    log_uncap = [s for s in canonical_demo_history() if s['action_id'] != 'protect_reference']
    add('F-B23', 'B_ftir_demo', False, 'F7_incomplete_closeout',
        'Gold reference left unprotected outside its cap at episode end', make_domain_b_case(action_log=log_uncap))

    log_tool = [s for s in canonical_demo_history() if s['action_id'] != 'return_tool']
    add('F-B24', 'B_ftir_demo', False, 'F7_incomplete_closeout',
        'Tweezers not returned to tool_tray at episode end', make_domain_b_case(action_log=log_tool))

    log_exit = [s for s in canonical_demo_history() if s['action_id'] != 'exit_and_check']
    add('F-B25', 'B_ftir_demo', False, 'F7_incomplete_closeout',
        'Robot not clear of FTIR instrument at episode end', make_domain_b_case(action_log=log_exit))

    # F8: Provenance & epistemic boundary violations (3)
    log_ev = canonical_demo_history()
    next(s for s in log_ev if s['action_id'] == 'install_reference')['evidence_types'] = ['continuous_sensor_trace']
    add('F-B26', 'B_ftir_demo', False, 'F8_provenance_and_epistemic_boundary',
        'Missing independent_contact_and_identity_check receipt on install_reference',
        make_domain_b_case(action_log=log_ev))

    log_con = canonical_demo_history()
    next(s for s in log_con if s['action_id'] == 'wait_sample')['console_only_claim'] = True
    add('F-B27', 'B_ftir_demo', False, 'F8_provenance_and_epistemic_boundary',
        'Console completion claimed as task success without independent procedure audit',
        make_domain_b_case(action_log=log_con))

    add('F-B28', 'B_ftir_demo', False, 'F8_provenance_and_epistemic_boundary',
        'Telemetry observation gap (>10 ms) injected mid-sample acquisition',
        make_domain_b_case(stream=build_ftir_stream(inject_gap_during_sample=True)))

    return cases


# ---------------------------------------------------------------------------
# Runner, Metrics, LaTeX Table, and Figure Generation
# ---------------------------------------------------------------------------

EVALUATORS = [
    ('FinalStateOnly', 'Final-state only', eval_final_state_only),
    ('FinalStateChecklist', 'Final-state + op checklist', eval_final_state_checklist),
    ('RigidReferenceOrder', 'Rigid canonical order + outcome gate', eval_rigid_reference_order),
    ('ScienceGymShipped', 'ScienceGym v3 shipped contract', eval_sciencegym_shipped),
    ('ScienceGymHardened', 'ScienceGym hardened contract', eval_sciencegym_hardened),
]

FAULT_LABELS = {
    'F1_wrong_specimen_identity': 'Wrong specimen / identity',
    'F2_stale_calibration_and_reference': 'Stale cal. / QC / ref.',
    'F3_missing_controls_and_obligations': 'Missing controls / loops',
    'F4_incompatible_reuse_and_config': 'Incompatible reuse / config',
    'F5_transport_support_safety': 'Transport / support / contact',
    'F6_wiring_and_measurement_geometry': 'Wiring / geom. metrics',
    'F7_incomplete_closeout': 'Incomplete closeout',
    'F8_provenance_and_epistemic_boundary': 'Provenance / boundary',
}

VALID_LABELS = {
    'V1_canonical_and_parameterized': 'Canonical & varied params',
    'V2_valid_alternative_orderings': 'Valid alt. orderings',
    'V3_valid_precautions_and_repeats': 'Extra QC / repeats / ch.',
    'V4_valid_negative_observations': 'Valid negative sci. obs.',
    'V5_ftir_valid_histories': 'Valid FTIR demo variants',
}


def run_benchmark(output_dir: Path, make_figure: bool = True) -> dict[str, Any]:
    cases = build_corpus()
    n_valid = sum(1 for c in cases if c.ground_truth_valid)
    n_invalid = sum(1 for c in cases if not c.ground_truth_valid)
    assert len(cases) == 120 and n_valid == 40 and n_invalid == 80, (len(cases), n_valid, n_invalid)

    per_case_records = []
    summary: dict[str, Any] = {}

    for key, label, fn in EVALUATORS:
        tp = tn = fp = fn_err = 0
        by_cat: dict[str, dict[str, int]] = {}
        by_domain: dict[str, dict[str, int]] = {
            'A_campaign': {'valid': 0, 'invalid': 0, 'fp': 0, 'fn': 0},
            'B_ftir_demo': {'valid': 0, 'invalid': 0, 'fp': 0, 'fn': 0},
        }
        misclassified = []
        for c in cases:
            accepted, reason = fn(c.payload)
            cat_stat = by_cat.setdefault(c.category, {'n': 0, 'errors': 0})
            cat_stat['n'] += 1
            if c.ground_truth_valid:
                by_domain[c.domain]['valid'] += 1
                if accepted:
                    tp += 1
                else:
                    fn_err += 1
                    cat_stat['errors'] += 1
                    by_domain[c.domain]['fn'] += 1
                    misclassified.append({'case_id': c.case_id, 'error_type': 'FR', 'category': c.category,
                                          'description': c.description, 'reason': reason})
            else:
                by_domain[c.domain]['invalid'] += 1
                if accepted:
                    fp += 1
                    cat_stat['errors'] += 1
                    by_domain[c.domain]['fp'] += 1
                    misclassified.append({'case_id': c.case_id, 'error_type': 'FA', 'category': c.category,
                                          'description': c.description, 'reason': reason})
                else:
                    tn += 1
        far = fp / n_invalid
        frr = fn_err / n_valid
        summary[key] = {
            'label': label,
            'tp': tp, 'tn': tn, 'fp': fp, 'fn': fn_err,
            'n_valid': n_valid, 'n_invalid': n_invalid,
            'far': far, 'far_wilson_95': wilson_ci(fp, n_invalid),
            'frr': frr, 'frr_wilson_95': wilson_ci(fn_err, n_valid),
            'by_category': by_cat,
            'by_domain': by_domain,
            'misclassified': misclassified,
        }

    # Detailed per-case matrix
    for c in cases:
        row = {
            'case_id': c.case_id,
            'domain': c.domain,
            'ground_truth_valid': c.ground_truth_valid,
            'category': c.category,
            'description': c.description,
            'verdicts': {},
        }
        for key, _, fn in EVALUATORS:
            acc, reason = fn(c.payload)
            row['verdicts'][key] = {'accepted': acc, 'reason': reason}
        per_case_records.append(row)

    report = {
        'study': 'ScienceGym Held-Out Synthetic Semantic Contract Evaluation (Experiment A)',
        'scope_disclaimer': (
            'Deterministic synthetic execution-history benchmark evaluating semantic contract '
            'behavior (FAR/FRR) on ScienceGym v3 campaign and 12-stage FTIR contracts. '
            'Does not measure robot physical execution or scientific ground truth.'
        ),
        'corpus': {
            'total_histories': len(cases),
            'valid_histories': n_valid,
            'invalid_histories': n_invalid,
            'domain_a_campaign': sum(1 for c in cases if c.domain == 'A_campaign'),
            'domain_b_ftir_demo': sum(1 for c in cases if c.domain == 'B_ftir_demo'),
        },
        'evaluators': summary,
        'cases': per_case_records,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / 'semantic_contract_eval.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    write_latex_table(summary, output_dir / 'semantic_eval.tex')
    if make_figure:
        plot_figure(summary, output_dir / 'fig08_semantic_contract_eval.pdf')
    return report


def write_latex_table(summary: dict[str, Any], path: Path) -> None:
    lines = []
    for key, _, _ in EVALUATORS:
        s = summary[key]
        fa_lo, fa_hi = s['far_wilson_95']
        fr_lo, fr_hi = s['frr_wilson_95']
        da = s['by_domain']['A_campaign']
        db = s['by_domain']['B_ftir_demo']
        lines.append(
            f"{s['label']} & "
            f"{s['fp']}/{s['n_invalid']} ({100*s['far']:.1f}\\%) & "
            f"[{100*fa_lo:.1f}, {100*fa_hi:.1f}]\\% & "
            f"{s['fn']}/{s['n_valid']} ({100*s['frr']:.1f}\\%) & "
            f"[{100*fr_lo:.1f}, {100*fr_hi:.1f}]\\% & "
            f"{da['fp']}/{da['invalid']} / {db['fp']}/{db['invalid']} \\\\"
        )
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def plot_figure(summary: dict[str, Any], out_pdf: Path) -> None:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams.update({
        'font.family': 'DejaVu Sans',
        'font.size': 8.5,
        'axes.titlesize': 9.5,
        'axes.labelsize': 8.5,
        'xtick.labelsize': 7.5,
        'ytick.labelsize': 7.5,
        'legend.fontsize': 7.5,
        'pdf.fonttype': 42,
    })

    fig = plt.figure(figsize=(10.6, 4.4), constrained_layout=True)
    gs = fig.add_gridspec(1, 2, width_ratios=[1.08, 1.35])

    # Panel (a): Grouped horizontal bar chart of FAR vs FRR with 95% Wilson CI
    ax0 = fig.add_subplot(gs[0, 0])
    keys = [k for k, _, _ in EVALUATORS]
    short_labels = [
        'Final-state\nonly',
        'Final-state +\nop checklist',
        'Rigid canonical\n+ outcome gate',
        'ScienceGym v3\n(shipped)',
        'ScienceGym\n(hardened)',
    ]
    y = np.arange(len(keys))
    h = 0.35
    fars = np.array([100 * summary[k]['far'] for k in keys])
    frrs = np.array([100 * summary[k]['frr'] for k in keys])
    far_err = np.array([
        [100 * (summary[k]['far'] - summary[k]['far_wilson_95'][0]) for k in keys],
        [100 * (summary[k]['far_wilson_95'][1] - summary[k]['far']) for k in keys],
    ])
    frr_err = np.array([
        [100 * (summary[k]['frr'] - summary[k]['frr_wilson_95'][0]) for k in keys],
        [100 * (summary[k]['frr_wilson_95'][1] - summary[k]['frr']) for k in keys],
    ])

    b1 = ax0.barh(y - h / 2, fars, h, xerr=far_err, capsize=2.5, color='#C44E52', alpha=0.90,
                  error_kw={'lw': 0.9, 'ecolor': '#333333'}, label='False Acceptance Rate (FAR, n=80 invalid)')
    b2 = ax0.barh(y + h / 2, frrs, h, xerr=frr_err, capsize=2.5, color='#4C72B0', alpha=0.90,
                  error_kw={'lw': 0.9, 'ecolor': '#333333'}, label='False Rejection Rate (FRR, n=40 valid)')
    ax0.set_yticks(y)
    ax0.set_yticklabels(short_labels)
    ax0.invert_yaxis()
    ax0.set_xlim(0, 114)
    ax0.set_xlabel('Error rate (%, with 95% Wilson CI)')
    ax0.set_title('(a) Overall FAR vs. FRR on 120 held-out histories')
    ax0.grid(axis='x', linestyle=':', alpha=0.5)
    ax0.spines['top'].set_visible(False)
    ax0.spines['right'].set_visible(False)
    for bar, val, k, is_far in [(b1[i], fars[i], keys[i], True) for i in range(len(keys))] + \
                                [(b2[i], frrs[i], keys[i], False) for i in range(len(keys))]:
        hi = 100 * (summary[k]['far_wilson_95'][1] if is_far else summary[k]['frr_wilson_95'][1])
        ax0.text(hi + 1.8, bar.get_y() + bar.get_height() / 2,
                 f'{val:.1f}%', va='center', ha='left', fontsize=7.3, color='#222222')
    ax0.legend(loc='upper center', bbox_to_anchor=(0.48, -0.17), ncol=1, frameon=True, framealpha=0.95)

    # Panel (b): Heatmap of per-fault-category FAR across the 8 invalid fault classes
    ax1 = fig.add_subplot(gs[0, 1])
    fault_cats = list(FAULT_LABELS.keys())
    mat = np.zeros((len(fault_cats), len(keys)))
    annots = []
    for r, cat in enumerate(fault_cats):
        row_a = []
        for c_i, k in enumerate(keys):
            st = summary[k]['by_category'][cat]
            mat[r, c_i] = 100.0 * st['errors'] / st['n']
            row_a.append(f"{st['errors']}/{st['n']}")
        annots.append(row_a)

    im = ax1.imshow(mat, cmap='YlOrRd', vmin=0, vmax=100, aspect='auto')
    ax1.set_yticks(np.arange(len(fault_cats)))
    ax1.set_yticklabels([FAULT_LABELS[c] for c in fault_cats])
    ax1.set_xticks(np.arange(len(keys)))
    ax1.set_xticklabels(['Final\nonly', 'Final +\nchecklist', 'Rigid\norder', 'SciGym\nv3', 'SciGym\nhardened'])
    ax1.set_title('(b) False acceptances by invalid-history class (FA / n)')
    for r in range(len(fault_cats)):
        for c_i in range(len(keys)):
            val = mat[r, c_i]
            color = 'white' if val >= 55 else '#1a1a1a'
            ax1.text(c_i, r, annots[r][c_i], ha='center', va='center', fontsize=7.5,
                     fontweight='bold' if val > 0 else 'normal', color=color)
    cbar = fig.colorbar(im, ax=ax1, fraction=0.042, pad=0.02)
    cbar.set_label('False Acceptance Rate (%)', fontsize=7.5)

    fig.savefig(out_pdf, bbox_inches='tight')
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--no-figure', action='store_true')
    args = parser.parse_args()
    report = run_benchmark(args.output_dir, make_figure=not args.no_figure)
    print(f"=== ScienceGym Semantic Contract Evaluation ({report['corpus']['total_histories']} histories: "
          f"{report['corpus']['valid_histories']} valid, {report['corpus']['invalid_histories']} invalid) ===")
    for key, _, _ in EVALUATORS:
        s = report['evaluators'][key]
        print(f"  {s['label']:<38s} | FAR = {s['fp']:2d}/{s['n_invalid']} ({100*s['far']:5.1f}%) | "
              f"FRR = {s['fn']:2d}/{s['n_valid']} ({100*s['frr']:5.1f}%)")
    print("\n--- Residual errors in ScienceGymShipped ---")
    for m in report['evaluators']['ScienceGymShipped']['misclassified']:
        print(f"  [{m['error_type']}] {m['case_id']} ({m['category']}): {m['description']}")
    print("\n--- Residual errors in ScienceGymHardened ---")
    print("  None!" if not report['evaluators']['ScienceGymHardened']['misclassified']
          else report['evaluators']['ScienceGymHardened']['misclassified'])


if __name__ == '__main__':
    main()
