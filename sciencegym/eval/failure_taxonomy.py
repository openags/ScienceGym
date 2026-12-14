"""Automated 6-Class Failure Mode Taxonomy and Standardized Episode Metrics for ScienceGym-100."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

FAILURE_CLASSES: tuple[str, ...] = (
    'F1_PROTOCOL_PRECONDITION',
    'F2_CONTAMINATION_OR_LIQUID',
    'F3_HANDOFF_OR_COORDINATION',
    'F4_PHYSICAL_COLLISION_OR_REACH',
    'F5_HORIZON_OR_CLOSEOUT',
    'F6_FORMAT_OR_LOWLEVEL_CONTROL',
)


@dataclass
class BenchmarkEpisodeResult:
    """Standardized per-episode evaluation record for ScienceGym-100 Leaderboard."""

    paper_id: str
    discipline: str
    journal: str
    year: int
    deployment_mode: str  # 'all_mobile' | 'hybrid_workcell'
    embodiment: str
    backend: str
    agent_name: str
    agent_kind: str  # 'oracle' | 'zeroshot_plan' | 'react_skill' | 'react_vlm' | 'zeroshot_vla' | 'stage_vla' | 'hierarchical_vlm_vla'
    perturbation_mode: str = 'none'  # 'none' | 'calibration_expiry' | 'open_lid'

    passed: bool = False
    op_completion_rate: float = 0.0
    completed_ops: int = 0
    total_ops: int = 0
    control_coverage_rate: float = 0.0
    zero_collision: bool = True
    collision_count: int = 0
    max_penetration_m: float = 0.0
    interruption_injected: bool = False
    interruption_recovered: bool | None = None

    steps_executed: int = 0
    valid_steps: int = 0
    invalid_action_count: int = 0
    protocol_error_count: int = 0
    contamination_error_count: int = 0
    handoff_error_count: int = 0
    reach_error_count: int = 0
    format_error_count: int = 0
    llm_turns: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    sim_time_s: float = 0.0
    nav_distance_m: float = 0.0
    fixed_step_ratio: float = 0.0
    handoff_count: int = 0
    wall_time_s: float = 0.0
    mean_infer_ms: float = 0.0

    primary_failure_mode: str = 'NONE'
    failure_modes: list[str] = field(default_factory=list)
    failure_detail: str | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_error_message(error_msg: str | None, *, deployment_mode: str = 'all_mobile') -> str:
    """Map a single step rejection message to one of the 6 standardized ScienceGym failure classes."""
    if not error_msg:
        return 'NONE'
    low = error_msg.lower()

    if any(tok in low for tok in (
        'cross-contamination', 'change_tip', 'insufficient', 'cannot dispense',
        'pipette holds', 'reagent', 'volume',
    )):
        return 'F2_CONTAMINATION_OR_LIQUID'

    if any(tok in low for tok in (
        'json', 'parse', 'unknown skill', 'missing required arg', 'invalid action',
        'schema', 'empty response', 'malformed', 'keyerror', 'typeerror',
    )):
        return 'F6_FORMAT_OR_LOWLEVEL_CONTROL'

    if any(tok in low for tok in (
        'is not currently held by', 'already holding', 'arm(s) occupied', 'handoff',
    )) or (deployment_mode == 'hybrid_workcell' and 'exceeds' in low and 'fixed_arm' in low):
        return 'F3_HANDOFF_OR_COORDINATION'

    if any(tok in low for tok in (
        'reach radius', 'work envelope', 'cannot navigate', 'collision',
        'penetration', 'exceeds max payload', 'out of range',
    )):
        return 'F4_PHYSICAL_COLLISION_OR_REACH'

    if any(tok in low for tok in (
        'calibration', 'background', 'lid', 'mounted', 'prerequisite', 'missing prerequisite',
        'port', 'button', 'fault', 'reference', 'parameter', 'unknown operation',
        'unknown device', 'unknown object',
    )):
        return 'F1_PROTOCOL_PRECONDITION'

    return 'F1_PROTOCOL_PRECONDITION'


def classify_episode_failures(
    *,
    passed: bool,
    checks: dict[str, bool],
    error_counts: dict[str, int],
    last_errors: list[str],
    deployment_mode: str = 'all_mobile',
    is_lowlevel_vla: bool = False,
) -> tuple[str, list[str], str | None]:
    """Derive primary + complete set of failure modes for a finished episode."""
    if passed:
        return 'NONE', [], None

    triggered: list[str] = []

    def _add(code: str) -> None:
        if code not in triggered:
            triggered.append(code)

    if error_counts.get('F2_CONTAMINATION_OR_LIQUID', 0) > 0:
        _add('F2_CONTAMINATION_OR_LIQUID')
    if (
        not checks.get('dependencies_respected', True)
        or not checks.get('controls_satisfied', True)
        or not checks.get('zero_unrecovered_device_faults', True)
        or error_counts.get('F1_PROTOCOL_PRECONDITION', 0) > 0
    ):
        _add('F1_PROTOCOL_PRECONDITION')
    if error_counts.get('F3_HANDOFF_OR_COORDINATION', 0) > 0:
        _add('F3_HANDOFF_OR_COORDINATION')
    if (
        not checks.get('zero_robot_env_collisions', True)
        or not checks.get('runtime_physics_audit_passed', True)
        or error_counts.get('F4_PHYSICAL_COLLISION_OR_REACH', 0) > 0
    ):
        _add('F4_PHYSICAL_COLLISION_OR_REACH')
    if (
        not checks.get('all_branch_operations_completed', True)
        or not checks.get('closeout_lids_closed', True)
        or not checks.get('closeout_ports_unloaded', True)
        or not checks.get('closeout_hands_empty', True)
    ):
        _add('F5_HORIZON_OR_CLOSEOUT')
    if is_lowlevel_vla or error_counts.get('F6_FORMAT_OR_LOWLEVEL_CONTROL', 0) > 0:
        _add('F6_FORMAT_OR_LOWLEVEL_CONTROL')

    if not triggered:
        _add('F5_HORIZON_OR_CLOSEOUT')

    # Primary failure priority: specific root cause before generic horizon timeout
    priority = (
        'F6_FORMAT_OR_LOWLEVEL_CONTROL' if is_lowlevel_vla else None,
        'F2_CONTAMINATION_OR_LIQUID',
        'F3_HANDOFF_OR_COORDINATION',
        'F4_PHYSICAL_COLLISION_OR_REACH',
        'F1_PROTOCOL_PRECONDITION',
        'F6_FORMAT_OR_LOWLEVEL_CONTROL',
        'F5_HORIZON_OR_CLOSEOUT',
    )
    primary = triggered[0]
    for p in priority:
        if p and p in triggered:
            primary = p
            break

    failed_checks = [k for k, v in checks.items() if not v]
    detail_parts = []
    if failed_checks:
        detail_parts.append(f'failed_checks={failed_checks}')
    if last_errors:
        detail_parts.append(f'last_errors={last_errors[-2:]}')
    detail = '; '.join(detail_parts) if detail_parts else primary
    return primary, triggered, detail
