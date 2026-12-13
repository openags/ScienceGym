"""Independent ground-truth experimental verifier for ScienceGym."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from sciencegym.backends.base import RuntimePhysicsAudit
from sciencegym.devices.base import DeviceTwin
from sciencegym.schema.task_spec import BranchSpec, PaperTaskSpec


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
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ExperimentVerifier:
    """Evaluates experimental validity strictly from ground-truth simulator & device state."""

    def __init__(self, spec: PaperTaskSpec, branch: BranchSpec):
        self.spec = spec
        self.branch = branch
        self.op_map = spec.operation_map()
        self.completed_ops: list[str] = []
        self.completed_set: set[str] = set()
        self.dependency_violations: list[str] = []
        self.lineage_log: list[dict[str, Any]] = []
        self.controls_satisfied: set[str] = set()

    def reset(self) -> None:
        self.completed_ops = []
        self.completed_set = set()
        self.dependency_violations = []
        self.lineage_log = []
        self.controls_satisfied = set()

    def record_lineage(self, event: dict[str, Any]) -> None:
        self.lineage_log.append(dict(event))

    def mark_operation_complete(
        self,
        op_id: str,
        devices: dict[str, DeviceTwin],
    ) -> dict[str, Any]:
        if op_id not in self.op_map:
            return {'ok': False, 'error': f'Unknown operation {op_id!r}'}
        op = self.op_map[op_id]
        missing_deps = [dep for dep in op.requires_ops if dep not in self.completed_set and dep in self.branch.operation_ids]
        if missing_deps:
            msg = f'{op_id} missing prerequisite ops: {missing_deps}'
            self.dependency_violations.append(msg)
            return {'ok': False, 'error': msg}
        for dev_id in op.requires_calibration_of:
            if dev_id in devices and not devices[dev_id].state.calibrated:
                msg = f'{op_id} executed without valid calibration on {dev_id}'
                self.dependency_violations.append(msg)
                return {'ok': False, 'error': msg}
        for dev_id in op.requires_background_of:
            if dev_id in devices and not devices[dev_id].state.background_valid:
                msg = f'{op_id} executed without valid background on {dev_id}'
                self.dependency_violations.append(msg)
                return {'ok': False, 'error': msg}

        if op_id not in self.completed_set:
            self.completed_ops.append(op_id)
            self.completed_set.add(op_id)
        if op.control_role:
            self.controls_satisfied.add(op.control_role)
        return {'ok': True, 'completed_op': op_id}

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

        checks = {
            'all_branch_operations_completed': len(missing_ops) == 0,
            'dependencies_respected': len(self.dependency_violations) == 0,
            'controls_satisfied': controls_ok,
            'zero_unrecovered_device_faults': len(
                [f for f in all_faults if 'calibration_invalidated:' not in f]
            ) == 0,
            'closeout_lids_closed': (not self.spec.contract.require_closeout_lids_closed) or lids_closed,
            'closeout_ports_unloaded': ports_clear,
            'closeout_hands_empty': (not self.spec.contract.require_tools_returned) or (len(held_object_ids) == 0),
            'zero_robot_env_collisions': int(getattr(physics_audit, 'robot_env_collision_count', 0)) == 0,
            'runtime_physics_audit_passed': bool(physics_audit.passed),
        }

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
        )
