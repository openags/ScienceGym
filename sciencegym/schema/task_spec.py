"""Unified executable task specification schema for ScienceGym."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class SkillStep:
    """Single universal robot skill step bound to concrete laboratory entities."""
    skill: str
    args: dict[str, Any] = field(default_factory=dict)
    description: str = ''
    robot_id: str | None = None


@dataclass
class OperationSpec:
    """One paper-level hands-on experimental operation with explicit preconditions and skills."""
    op_id: str
    title: str
    category: str
    station_id: str
    device_id: str | None = None
    specimen_ids: list[str] = field(default_factory=list)
    tool_ids: list[str] = field(default_factory=list)
    requires_ops: list[str] = field(default_factory=list)
    requires_calibration_of: list[str] = field(default_factory=list)
    requires_background_of: list[str] = field(default_factory=list)
    control_role: str | None = None  # e.g., 'blank', 'reference', 'uncoated', 'negative_control'
    skills: list[SkillStep] = field(default_factory=list)
    source_refs: list[str] = field(default_factory=list)
    unknown_ids: list[str] = field(default_factory=list)
    is_closeout: bool = False
    estimated_duration_s: float = 5.0


@dataclass
class BranchSpec:
    """Named executable experimental branch / protocol route within a paper."""
    branch_id: str
    title: str
    operation_ids: list[str]
    required_controls: list[str] = field(default_factory=list)
    description: str = ''


@dataclass
class SpecimenSpec:
    """Tracked physical specimen, coupon, plate, or reagent container."""
    specimen_id: str
    name: str
    kind: str  # 'coupon', 'microplate', 'vial', 'wafer', 'sample', 'reference'
    initial_station_id: str
    initial_device_id: str | None = None
    mass_kg: float = 0.05
    size_m: tuple[float, float, float] = (0.06, 0.06, 0.02)
    color_rgba: tuple[float, float, float, float] = (0.85, 0.85, 0.88, 1.0)
    fragile: bool = False
    is_reference: bool = False
    is_control: bool = False


@dataclass
class ToolSpec:
    """Handheld laboratory tool (tweezers, vacuum pen, pipette, carrier tray, etc.)."""
    tool_id: str
    name: str
    kind: str
    home_station_id: str
    mass_kg: float = 0.08
    size_m: tuple[float, float, float] = (0.03, 0.14, 0.02)
    color_rgba: tuple[float, float, float, float] = (0.35, 0.38, 0.42, 1.0)


@dataclass
class ContractSpec:
    """Independent acceptance contract evaluated strictly from runtime ground truth."""
    required_operation_ids: list[str]
    required_controls: list[str] = field(default_factory=list)
    require_lineage_continuity: bool = True
    require_calibration_valid: bool = True
    require_closeout_lids_closed: bool = True
    require_tools_returned: bool = True
    allow_alternative_orderings: bool = True
    max_steps: int = 400


@dataclass
class PaperTaskSpec:
    """Complete executable paper-level task family specification."""
    paper_id: str
    title: str
    doi: str
    domain: str
    scope: str  # 'paper_level' | 'bounded_subset' | 'workflow_benchmark'
    source_folder: str
    stations: list[str]
    device_types: dict[str, str]  # device_id -> device_type in devices.catalog
    device_stations: dict[str, str]  # device_id -> station_id
    specimens: list[SpecimenSpec]
    tools: list[ToolSpec]
    operations: list[OperationSpec]
    branches: list[BranchSpec]
    contract: ContractSpec
    declared_unknowns: list[str] = field(default_factory=list)
    declared_conflicts_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def get_branch(self, branch_id: str | None = None) -> BranchSpec:
        if branch_id is None:
            return self.branches[0]
        for b in self.branches:
            if b.branch_id == branch_id:
                return b
        raise KeyError(f'Unknown branch_id={branch_id!r} for paper={self.paper_id!r}')

    def operation_map(self) -> dict[str, OperationSpec]:
        return {op.op_id: op for op in self.operations}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'PaperTaskSpec':
        return cls(
            paper_id=data['paper_id'],
            title=data['title'],
            doi=data.get('doi', ''),
            domain=data.get('domain', 'general'),
            scope=data.get('scope', 'paper_level'),
            source_folder=data.get('source_folder', ''),
            stations=list(data['stations']),
            device_types=dict(data['device_types']),
            device_stations=dict(data['device_stations']),
            specimens=[SpecimenSpec(**s) for s in data['specimens']],
            tools=[ToolSpec(**t) for t in data['tools']],
            operations=[
                OperationSpec(
                    **{k: v for k, v in op.items() if k != 'skills'},
                    skills=[SkillStep(**sk) for sk in op.get('skills', [])],
                )
                for op in data['operations']
            ],
            branches=[BranchSpec(**b) for b in data['branches']],
            contract=ContractSpec(**data['contract']),
            declared_unknowns=list(data.get('declared_unknowns', [])),
            declared_conflicts_count=int(data.get('declared_conflicts_count', 0)),
            metadata=dict(data.get('metadata', {})),
        )
