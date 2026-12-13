"""Strict Multi-Agent Protocol JSON Schema & Compiler -> Executable `PaperTaskSpec`.

Enforces high-craft scientific fidelity (anti-template quality gates):
  - Grounded paper-specific specimens/reagents/tools (zero generic placeholders)
  - Valid bindings into ScienceGym's 33 modular instruments & 14 labware classes
  - Valid universal robot skills (including wet-lab `change_tip`, `aspirate`, `dispense`)
  - Explicit scientific preconditions (calibration/background/controls) & Methods quotes
  - Multi-stage long-horizon structure (>= 4 operations, >= 2 stations, >= 2 distinct instruments)
"""
from __future__ import annotations

import re
from typing import Any

from sciencegym.assets.labware_catalog import LABWARE_CATALOG
from sciencegym.devices.catalog import DEVICE_CATALOG
from sciencegym.schema.task_spec import (
    BranchSpec,
    ContractSpec,
    OperationSpec,
    PaperTaskSpec,
    SkillStep,
    SpecimenSpec,
    ToolSpec,
)

VALID_SKILLS = {
    'navigate', 'pick', 'place', 'open', 'close', 'mount', 'unmount',
    'press_button', 'set_parameter', 'wait_process', 'read_instrument',
    'change_tip', 'aspirate', 'dispense',
}

# Strict JSON Schema passed directly to Antigravity `agent(..., schema=AGENT_PROTOCOL_JSON_SCHEMA)`!
AGENT_PROTOCOL_JSON_SCHEMA: dict[str, Any] = {
    'type': 'object',
    'required': [
        'paper_id', 'pmcid', 'doi', 'title', 'discipline', 'journal', 'year',
        'stations', 'devices', 'specimens', 'tools', 'operations',
        'required_controls', 'initial_liquids_ul', 'declared_unknowns',
    ],
    'properties': {
        'paper_id': {'type': 'string', 'description': 'Snake-case unique paper id starting with p_ (e.g., p_pmc11530694_tin_perovskite)'},
        'pmcid': {'type': 'string'},
        'doi': {'type': 'string'},
        'title': {'type': 'string'},
        'discipline': {'type': 'string'},
        'journal': {'type': 'string'},
        'year': {'type': 'integer'},
        'stations': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 4,
            'items': {'type': 'string'},
            'description': '2-4 distinct laboratory workstations (e.g., ["ws_prep", "ws_synthesis", "ws_characterization"])',
        },
        'devices': {
            'type': 'array',
            'minItems': 2,
            'maxItems': 6,
            'items': {
                'type': 'object',
                'required': ['device_id', 'device_type', 'station_id'],
                'properties': {
                    'device_id': {'type': 'string'},
                    'device_type': {'type': 'string', 'enum': sorted(DEVICE_CATALOG.keys())},
                    'station_id': {'type': 'string'},
                },
            },
        },
        'specimens': {
            'type': 'array',
            'minItems': 3,
            'maxItems': 6,
            'items': {
                'type': 'object',
                'required': ['specimen_id', 'name', 'kind', 'initial_station_id', 'mass_kg', 'is_reference', 'is_control'],
                'properties': {
                    'specimen_id': {'type': 'string'},
                    'name': {'type': 'string'},
                    'kind': {'type': 'string', 'enum': sorted(LABWARE_CATALOG.keys())},
                    'initial_station_id': {'type': 'string'},
                    'initial_device_id': {'type': 'string'},
                    'mass_kg': {'type': 'number'},
                    'is_reference': {'type': 'boolean'},
                    'is_control': {'type': 'boolean'},
                },
            },
        },
        'tools': {
            'type': 'array',
            'maxItems': 3,
            'items': {
                'type': 'object',
                'required': ['tool_id', 'name', 'kind', 'home_station_id'],
                'properties': {
                    'tool_id': {'type': 'string'},
                    'name': {'type': 'string'},
                    'kind': {'type': 'string'},
                    'home_station_id': {'type': 'string'},
                },
            },
        },
        'operations': {
            'type': 'array',
            'minItems': 4,
            'maxItems': 8,
            'items': {
                'type': 'object',
                'required': [
                    'op_id', 'title', 'category', 'station_id', 'device_id',
                    'specimen_ids', 'requires_ops', 'requires_calibration_of',
                    'requires_background_of', 'control_role', 'methods_evidence', 'skills',
                ],
                'properties': {
                    'op_id': {'type': 'string'},
                    'title': {'type': 'string'},
                    'category': {'type': 'string'},
                    'station_id': {'type': 'string'},
                    'device_id': {'type': 'string'},
                    'specimen_ids': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_ops': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_calibration_of': {'type': 'array', 'items': {'type': 'string'}},
                    'requires_background_of': {'type': 'array', 'items': {'type': 'string'}},
                    'control_role': {'type': ['string', 'null']},
                    'methods_evidence': {'type': 'string', 'description': 'Direct verbatim or paraphrased parameter/procedure excerpt from the paper Methods'},
                    'skills': {
                        'type': 'array',
                        'minItems': 2,
                        'items': {
                            'type': 'object',
                            'required': ['skill', 'args'],
                            'properties': {
                                'skill': {'type': 'string', 'enum': sorted(VALID_SKILLS)},
                                'args': {'type': 'object'},
                                'description': {'type': 'string'},
                            },
                        },
                    },
                },
            },
        },
        'required_controls': {'type': 'array', 'items': {'type': 'string'}},
        'initial_liquids_ul': {
            'type': 'object',
            'description': 'Map of vessel specimen_id -> {reagent_name: volume_ul} if using aspirate/dispense; {} otherwise',
        },
        'declared_unknowns': {'type': 'array', 'items': {'type': 'string'}},
    },
}

_KIND_COLORS: dict[str, tuple[float, float, float, float]] = {
    'gold_reference': (0.88, 0.72, 0.22, 1.0),
    'microplate_96': (0.90, 0.94, 0.98, 0.92),
    'conical_vial': (0.76, 0.88, 0.96, 0.88),
    'beaker': (0.72, 0.86, 0.95, 0.78),
    'flask': (0.78, 0.90, 0.96, 0.82),
    'petri_dish': (0.92, 0.82, 0.86, 0.88),
    'wafer_disc': (0.28, 0.38, 0.56, 1.0),
    'coupon_plate': (0.88, 0.90, 0.93, 1.0),
    'cuvettes': (0.78, 0.90, 0.96, 0.82),
    'specimen_slide': (0.84, 0.90, 0.94, 0.85),
}


def validate_protocol_dict(rec: dict[str, Any]) -> list[str]:
    """Run strict schema, scientific-craft, and device-compatibility validation before simulation."""
    errs: list[str] = []
    for k in ('paper_id', 'pmcid', 'title', 'stations', 'devices', 'specimens', 'operations'):
        if k not in rec:
            errs.append(f'Missing required top-level key: {k!r}')
    if errs:
        return errs

    stations = list(rec['stations'])
    station_set = set(stations)
    if len(stations) < 2 or len(stations) > 4:
        errs.append(f'Expected 2..4 workstations, got {len(stations)}: {stations}')
    if len(station_set) != len(stations):
        errs.append(f'Duplicate station IDs in {stations}')

    dev_map: dict[str, dict[str, Any]] = {}
    per_station_dev_count: dict[str, int] = {st: 0 for st in stations}
    for d in rec['devices']:
        did = d.get('device_id', '')
        dt = d.get('device_type', '')
        st = d.get('station_id', '')
        if not did or did in dev_map:
            errs.append(f'Invalid or duplicate device_id={did!r}')
        if dt not in DEVICE_CATALOG:
            errs.append(f'Unknown device_type={dt!r} for {did!r}. Valid catalog has {len(DEVICE_CATALOG)} devices.')
        if st not in station_set:
            errs.append(f'Device {did!r} assigned to unknown station_id={st!r}')
        else:
            per_station_dev_count[st] = per_station_dev_count.get(st, 0) + 1
            if per_station_dev_count[st] > 2:
                errs.append(f'Station {st!r} has >2 devices ({per_station_dev_count[st]}); keep <= 2 devices per bench for zero-clipping spacing!')
        dev_map[did] = d

    distinct_dev_types = {d['device_type'] for d in rec['devices'] if d.get('device_type') in DEVICE_CATALOG}
    if len(distinct_dev_types) < 2:
        errs.append(f'Need >= 2 distinct scientific instrument types, got {distinct_dev_types}')

    spec_ids: set[str] = set()
    has_ref_or_ctrl = False
    for s in rec['specimens']:
        sid = s.get('specimen_id', '')
        if not sid or sid in spec_ids:
            errs.append(f'Invalid or duplicate specimen_id={sid!r}')
        spec_ids.add(sid)
        if s.get('initial_station_id') not in station_set:
            errs.append(f'Specimen {sid!r} initial_station_id={s.get("initial_station_id")!r} not in stations')
        if s.get('kind') not in LABWARE_CATALOG:
            errs.append(f'Specimen {sid!r} unknown kind={s.get("kind")!r}; valid={sorted(LABWARE_CATALOG.keys())}')
        if s.get('is_reference') or s.get('is_control'):
            has_ref_or_ctrl = True
    if len(spec_ids) < 3:
        errs.append(f'Need >= 3 paper-specific specimens/reagents, got {len(spec_ids)}')
    if not has_ref_or_ctrl:
        errs.append('At least one specimen must have is_reference=True or is_control=True (scientific control requirement)')

    tool_ids: set[str] = set()
    for t in rec.get('tools', []):
        tid = t.get('tool_id', '')
        if not tid or tid in tool_ids or tid in spec_ids:
            errs.append(f'Invalid or colliding tool_id={tid!r}')
        tool_ids.add(tid)
        if t.get('home_station_id') not in station_set:
            errs.append(f'Tool {tid!r} home_station_id={t.get("home_station_id")!r} not in stations')

    all_obj_ids = spec_ids | tool_ids
    ops = rec['operations']
    if len(ops) < 4:
        errs.append(f'Need >= 4 long-horizon experimental operations, got {len(ops)}')

    seen_ops: set[str] = set()
    param_count = 0
    uses_liquid = False
    for op in ops:
        oid = op.get('op_id', '')
        if not oid or oid in seen_ops:
            errs.append(f'Invalid or duplicate op_id={oid!r}')
        seen_ops.add(oid)
        if op.get('station_id') not in station_set:
            errs.append(f'Op {oid!r} station_id={op.get("station_id")!r} not in stations')
        if op.get('device_id') and op['device_id'] not in dev_map:
            errs.append(f'Op {oid!r} device_id={op.get("device_id")!r} not in devices')
        if not str(op.get('methods_evidence', '')).strip():
            errs.append(f'Op {oid!r} missing methods_evidence quote from paper')
        for sk in op.get('skills', []):
            sn = sk.get('skill', '')
            sa = sk.get('args', {}) or {}
            if sn not in VALID_SKILLS:
                errs.append(f'Op {oid!r}: invalid skill {sn!r}')
                continue
            if sn == 'set_parameter':
                param_count += 1
            if sn in {'aspirate', 'dispense'}:
                uses_liquid = True
            if sn in {'pick', 'place', 'mount', 'unmount'} and sa.get('object_id') not in all_obj_ids:
                errs.append(f'Op {oid!r}/{sn}: unknown object_id={sa.get("object_id")!r}')
            if sn in {'open', 'close', 'mount', 'unmount', 'press_button', 'set_parameter', 'read_instrument'}:
                did = sa.get('device_id')
                if did not in dev_map:
                    errs.append(f'Op {oid!r}/{sn}: unknown device_id={did!r}')
                elif sn == 'press_button':
                    dt = dev_map[did]['device_type']
                    if dt in DEVICE_CATALOG:
                        valid_btns = set(DEVICE_CATALOG[dt].default_buttons)
                        btn = sa.get('button')
                        if btn not in valid_btns:
                            errs.append(f'Op {oid!r}/press_button: button {btn!r} invalid for {did} ({dt}); valid={sorted(valid_btns)}')
            if sn == 'navigate' and sa.get('station_id') not in station_set:
                errs.append(f'Op {oid!r}/navigate: unknown station_id={sa.get("station_id")!r}')
            if sn == 'place' and sa.get('station_id') not in station_set:
                errs.append(f'Op {oid!r}/place: unknown station_id={sa.get("station_id")!r}')
            if sn == 'aspirate' and sa.get('source_id') not in spec_ids:
                errs.append(f'Op {oid!r}/aspirate: unknown source_id={sa.get("source_id")!r}')
            if sn == 'dispense' and sa.get('target_id') not in spec_ids:
                errs.append(f'Op {oid!r}/dispense: unknown target_id={sa.get("target_id")!r}')

    if param_count < 1:
        errs.append('Protocol must include >= 1 quantitative `set_parameter` step grounded in the paper Methods')
    if uses_liquid and not rec.get('initial_liquids_ul'):
        errs.append('Protocol uses aspirate/dispense but `initial_liquids_ul` is empty')

    return errs


def compile_protocol_dict_to_task_spec(rec: dict[str, Any]) -> PaperTaskSpec:
    """Compile a validated multi-agent protocol dict into a formal executable `PaperTaskSpec`."""
    errs = validate_protocol_dict(rec)
    if errs:
        raise ValueError('Protocol validation failed:\n  - ' + '\n  - '.join(errs))

    stations = list(rec['stations'])
    device_types = {d['device_id']: d['device_type'] for d in rec['devices']}
    device_stations = {d['device_id']: d['station_id'] for d in rec['devices']}

    specimens: list[SpecimenSpec] = []
    for idx, s in enumerate(rec['specimens']):
        lw = LABWARE_CATALOG[s['kind']]
        if s.get('is_reference'):
            col = (0.88, 0.72, 0.22, 1.0)
        elif s.get('is_control'):
            col = (0.28, 0.44, 0.62, 1.0)
        else:
            col = _KIND_COLORS.get(s['kind'], (0.86 - 0.08 * (idx % 3), 0.88, 0.92, 1.0))
        mass = max(0.01, min(1.5, float(s.get('mass_kg', lw.default_mass_kg))))
        specimens.append(SpecimenSpec(
            specimen_id=s['specimen_id'],
            name=s['name'],
            kind=s['kind'],
            initial_station_id=s['initial_station_id'],
            initial_device_id=s.get('initial_device_id') or None,
            mass_kg=mass,
            size_m=lw.default_size_m,
            color_rgba=col,
            is_reference=bool(s.get('is_reference', False)),
            is_control=bool(s.get('is_control', False)),
        ))

    tools: list[ToolSpec] = []
    for t in rec.get('tools', []):
        lw = LABWARE_CATALOG.get(t.get('kind', 'tweezers'), LABWARE_CATALOG['tweezers'])
        tools.append(ToolSpec(
            tool_id=t['tool_id'],
            name=t['name'],
            kind=t.get('kind', 'tweezers'),
            home_station_id=t['home_station_id'],
            mass_kg=lw.default_mass_kg,
            size_m=lw.default_size_m,
        ))

    operations: list[OperationSpec] = []
    n_ops = len(rec['operations'])
    for i, op in enumerate(rec['operations']):
        skills = [
            SkillStep(
                skill=sk['skill'],
                args=dict(sk.get('args', {})),
                description=str(sk.get('description', '')),
            )
            for sk in op['skills']
        ]
        operations.append(OperationSpec(
            op_id=op['op_id'],
            title=op['title'],
            category=op.get('category', 'characterization'),
            station_id=op['station_id'],
            device_id=op.get('device_id') or None,
            specimen_ids=list(op.get('specimen_ids', [])),
            requires_ops=list(op.get('requires_ops', [])),
            requires_calibration_of=list(op.get('requires_calibration_of', [])),
            requires_background_of=list(op.get('requires_background_of', [])),
            control_role=op.get('control_role') or None,
            skills=skills,
            source_refs=[str(op.get('methods_evidence', ''))],
            is_closeout=(i == n_ops - 1),
        ))

    all_op_ids = [o.op_id for o in operations]
    req_ctrls = [c for c in rec.get('required_controls', []) if c]
    # Also include a clean mid-protocol sub-branch for curriculum evaluation
    mid_k = max(2, len(all_op_ids) // 2)
    branches = [
        BranchSpec('FULL_PAPER_PROTOCOL', f'Complete {len(all_op_ids)}-Stage Experimental Protocol', all_op_ids, req_ctrls),
        BranchSpec('STAGE_PREFIX_SUBSET', f'First {mid_k} Experimental Stages (Curriculum Subset)', all_op_ids[:mid_k], []),
    ]

    pid = re.sub(r'[^a-zA-Z0-9_]+', '_', str(rec['paper_id'])).strip('_').lower()
    return PaperTaskSpec(
        paper_id=pid,
        title=str(rec['title']),
        doi=str(rec.get('doi', '')),
        domain=str(rec.get('discipline', 'general')),
        scope='multi_agent_compiled',
        source_folder=f'tasks/compiled_100/{pid}.json',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=branches,
        contract=ContractSpec(
            required_operation_ids=all_op_ids,
            required_controls=req_ctrls,
            max_steps=max(400, sum(len(o.skills) for o in operations) * 3 + 80),
        ),
        declared_unknowns=list(rec.get('declared_unknowns', [])),
        metadata={
            'tier': 'compiled_100',
            'pmcid': rec.get('pmcid', ''),
            'journal': rec.get('journal', ''),
            'year': int(rec.get('year', 0)),
            'initial_liquids_ul': dict(rec.get('initial_liquids_ul', {})),
            'provenance': dict(rec.get('provenance', {})),
        },
    )
