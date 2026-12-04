#!/usr/bin/env python3
"""Build Paper 1 Study #1 (Source-to-Task Reconstruction Audit) blind packets & 44-family structural audit.

Implements the pre-registered source-to-task audit protocol specified in Section 7.9 and
Appendix C of the ScienceGym manuscript:
  1. Deterministic factual structural audit across all 44 frozen explorer families
     (distinguishing populated fields from missing files and explicit absence notices).
  2. Pre-registered stratified selection of 8 non-pilot papers spanning all 4 readiness
     tiers and 8 distinct scientific domains, with cryptographic SHA-256 pinning of
     source artifacts before any human review occurs.
  3. Reproducible generation of matched candidate reconstructions per sampled paper:
       - direct_procedural: naive linear method-verb extraction baseline omitting
         unreported physical handling/support/transfer, calibration/control guards,
         closeout returns, and explicit unknown-parameter blockers.
       - sciencegym_full: full ScienceGym structured operation, obligation, control,
         conflict, and unknown-parameter reconstruction.
  4. Randomized blind reviewer packets (Variant X vs. Variant Y) with sealed blinding
     key and structured CSV scoring templates for two independent reviewers plus
     adjudication and effort logging.

This script NEVER fabricates human reviewer ratings. Scoring is performed strictly from
human-completed CSVs via scripts/score_source_audit.py.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / 'viewer' / 'task_explorer_v1' / 'manifest.json'
VIEWER_DATA_DIR = REPO_ROOT / 'viewer' / 'task_explorer_v1' / 'data'
TASKS_DIR = REPO_ROOT / 'tasks'

# Transparent domain classification of all 44 frozen explorer families
DOMAIN_MAP: dict[str, str] = {
    'acoustic': 'acoustics',
    'horn_acoustics': 'acoustics',
    'wavefront': 'acoustics',
    'bianisotropic': 'acoustics',
    'edge': 'acoustics',
    'atmospheric_optics': 'optics_photonics',
    'laser_control': 'optics_photonics',
    'midinfrared': 'optics_photonics',
    'scattering': 'optics_photonics',
    'hydrogel_optical': 'optics_photonics',
    'sucrose_metrology': 'optics_photonics',
    'microsphere': 'microscopy_metrology',
    'afm_metrology': 'microscopy_metrology',
    'microscopy': 'microscopy_metrology',
    'dispim': 'microscopy_metrology',
    'lockable_origami': 'mechanical_metamaterials',
    'origami_memory': 'mechanical_metamaterials',
    'ring_origami': 'mechanical_metamaterials',
    'conformal': 'mechanical_metamaterials',
    'arcmorph': 'mechanical_metamaterials',
    'gear': 'mechanical_metamaterials',
    'mechanical_logic': 'mechanical_metamaterials',
    'mechanical_backprop': 'mechanical_metamaterials',
    'beaded': 'mechanical_metamaterials',
    'chiral': 'mechanical_metamaterials',
    'prismatic': 'mechanical_metamaterials',
    'woven': 'mechanical_metamaterials',
    'cold_shape': 'mechanical_metamaterials',
    'actuator_metrology': 'mechanical_metamaterials',
    'transistor': 'electronics_quantum',
    'varactor': 'electronics_quantum',
    'qha': 'electronics_quantum',
    'cooling': 'thermal_energy',
    'solar_water': 'thermal_energy',
    'thermalmeta': 'thermal_energy',
    'thermoelectric': 'thermal_energy',
    'perovskite': 'thermal_energy',
    'wetting': 'soft_matter_fluids',
    'frictional': 'soft_matter_fluids',
    'granular_assembly': 'soft_matter_fluids',
    'thermal_jamming': 'soft_matter_fluids',
    'emvp': 'materials_manufacturing',
    'fibre': 'materials_manufacturing',
    'martian_geophysics': 'geophysics_planetary',
}

ABSENCE_PATTERNS = (
    'no per-operation',
    'no pre-state field supplied',
    'no post-state field supplied',
    'no source field supplied',
    'not supplied',
    'explicit absence notice',
    'inspect the exact source contract',
)

CATEGORY_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ('closeout_cleanup', (
        'closeout', 'close_out', 'cleanup', 'clean_up', 'clean_station', 'clean_parts',
        'teardown', 'unload', 'undock', 'park', 'return', 'restore', 'shutdown',
        'shut_down', 'safe_off', 'disassembl', 'store_sample', 'quarantine', 'archive',
        'post_run', 'vent', 'purge', 'rinse', 'hold_', 'decommission',
    )),
    ('calibration_reference', (
        'calibrat', 'baseline', 'background', 'reference', 'zero_', 'zeroing', 'align',
        'stabiliz', 'dark_', 'white standard', 'offset', 'tare', 'normalize', 'check_cal',
        'interlock', 'qualif',
    )),
    ('control_comparison', (
        'control', 'blank', 'sham', 'ambient', 'negative', 'positive', 'benchmark',
        'uncoated', 'bare', 'dummy', 'compare', 'placebo', 'replicate',
    )),
    ('handling_support_transfer', (
        'transfer', 'mount', 'dismount', 'load', 'place', 'pick', 'move', 'carry',
        'transport', 'staging', 'clamp', 'seat', 'fixture', 'holder', 'insert', 'remove',
        'flip', 'invert', 'position', 'handle', 'receive', 'intake', 'pack', 'orient',
        'dock', 'carrier', 'stock',
    )),
    ('measurement_acquisition', (
        'measur', 'acquir', 'record', 'scan', 'image', 'imag', 'spectr', 'log',
        'characteriz', 'test', 'probe', 'readout', 'collect', 'capture', 'observ',
        'sweep', 'interrogat', 'detect', 'microscop', 'ftir', 'uv-vis', 'afm',
        'hysteresis', 'stability_series', 'localization', 'tomograph', 'interferom',
        'diffract', 'reflect', 'transmiss',
    )),
    ('fabrication_prep', (
        'fabricat', 'synth', 'coat', 'deposit', 'etch', 'print', 'cut', 'cure',
        'anneal', 'mix', 'prepar', 'assembl', 'fold', 'machin', 'pattern', 'spin',
        'grow', 'cast', 'mold', 'solder', 'weld', 'bond', 'mill', 'polish', 'dry',
        'lithograph', 'photopattern', 'metal', 'lift_off', 'lift-off', 'wire_bond',
        'die_attach', 'nanotube', 'evaporat', 'sputter', 'extrud',
    )),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def resolve_shared(value: Any, shared: list[Any]) -> Any:
    if isinstance(value, dict) and set(value.keys()) == {'$shared'} and isinstance(value['$shared'], int):
        idx = value['$shared']
        if 0 <= idx < len(shared):
            return resolve_shared(shared[idx], shared)
    if isinstance(value, list):
        return [resolve_shared(v, shared) for v in value]
    if isinstance(value, dict):
        return {k: resolve_shared(v, shared) for k, v in value.items()}
    return value


def is_absence_notice(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        s = value.strip().lower()
        if not s:
            return True
        return any(pat in s for pat in ABSENCE_PATTERNS)
    if isinstance(value, (list, dict)):
        if len(value) == 0:
            return True
        if isinstance(value, list) and all(is_absence_notice(x) for x in value):
            return True
    return False


def extract_list_items(obj: Any, candidate_keys: tuple[str, ...]) -> list[Any]:
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        collected: list[Any] = []
        for k in candidate_keys:
            v = obj.get(k)
            if isinstance(v, list):
                collected.extend(v)
            elif isinstance(v, dict):
                collected.extend({'id': key, 'value': val} for key, val in v.items())
        return collected
    return []


def classify_operation(op: dict[str, Any]) -> str:
    primary_blob = f"{op.get('id', '')} {op.get('title', '')}".lower()
    for cat, keywords in CATEGORY_KEYWORDS:
        if any(kw in primary_blob for kw in keywords):
            return cat
    action_parts: list[str] = []
    actions = op.get('actions')
    if isinstance(actions, list):
        action_parts.extend(str(a) for a in actions[:4] if not is_absence_notice(a))
    elif isinstance(actions, str) and not is_absence_notice(actions):
        action_parts.append(actions)
    stage = op.get('stage')
    if isinstance(stage, str) and not is_absence_notice(stage):
        action_parts.append(stage)
    fallback_blob = ' '.join(action_parts).lower()
    for cat, keywords in CATEGORY_KEYWORDS:
        if any(kw in fallback_blob for kw in keywords):
            return cat
    return 'records_planning_other'


def stringify_compact(value: Any, max_len: int = 180) -> str:
    if is_absence_notice(value):
        return '(absent)'
    if isinstance(value, str):
        s = ' '.join(value.split())
    elif isinstance(value, list):
        items = [stringify_compact(v, max_len=90) for v in value[:4] if not is_absence_notice(v)]
        suffix = f' (+{len(value) - 4} more)' if len(value) > 4 else ''
        s = '; '.join(items) + suffix
    elif isinstance(value, dict):
        parts = []
        for k in ('id', 'name', 'parameter', 'parameter_id', 'gate_id', 'conflict_id', 'title', 'summary', 'description', 'issue', 'reason'):
            if k in value and not is_absence_notice(value[k]):
                parts.append(f'{k}={stringify_compact(value[k], 70)}')
        if not parts:
            parts = [f'{k}={stringify_compact(v, 50)}' for k, v in list(value.items())[:3]]
        s = ', '.join(parts)
    else:
        s = str(value)
    return s if len(s) <= max_len else s[: max_len - 3] + '...'


def audit_single_family(fid: str, scope: str) -> dict[str, Any]:
    vpath = VIEWER_DATA_DIR / f'{fid}.json'
    vobj = json.loads(vpath.read_text(encoding='utf-8'))
    shared = vobj.get('shared', [])
    sf = vobj.get('source_folder', '')
    m = re.search(r'tasks/([^/]+)', sf)
    folder = m.group(1) if m else ''
    tdir = TASKS_DIR / folder if folder else None
    assert tdir is not None and tdir.exists(), f'Missing task dir for {fid}: {sf}'

    has_uk = (tdir / 'unknown_parameters.json').exists()
    has_cf = (tdir / 'source_conflicts.json').exists()
    has_cp = (tdir / 'control_packages.json').exists()
    has_sa = (tdir / 'source_access_audit.json').exists()
    has_ev = (tdir / 'evaluator_reference.json').exists()
    has_pr = (tdir / 'provenance.json').exists()
    has_ln = (tdir / 'lineage_contract.json').exists()
    has_st = (tdir / 'station_contracts.json').exists()
    has_tests = (tdir / 'tests').exists() and any((tdir / 'tests').glob('*.py'))

    if scope == 'bounded_subset':
        tier = 'tier2_bounded_subset'
    elif has_uk and has_cf and has_cp and has_sa and has_tests:
        tier = 'tier1_full_contract'
    elif has_cf and has_tests:
        tier = 'tier3_mid_contract'
    else:
        tier = 'tier4_early_draft'

    # Read raw structured counts
    unknown_items: list[Any] = []
    if has_uk:
        uk_obj = json.loads((tdir / 'unknown_parameters.json').read_text(encoding='utf-8'))
        unknown_items = extract_list_items(
            uk_obj,
            (
                'parameters', 'unknowns', 'gates', 'unknown_parameters',
                'required_input_gates', 'required_before_physical_execution',
                'required_before_numerical_reproduction', 'issues', 'items',
            ),
        )
    elif (tdir / 'operations.json').exists():
        op_raw = json.loads((tdir / 'operations.json').read_text(encoding='utf-8'))
        unknown_items = extract_list_items(op_raw, ('global_unknowns', 'unknown_parameters', 'unknowns'))

    conflict_items: list[Any] = []
    if has_cf:
        cf_obj = json.loads((tdir / 'source_conflicts.json').read_text(encoding='utf-8'))
        conflict_items = extract_list_items(
            cf_obj,
            ('conflicts', 'source_conflicts', 'records', 'conflicts_and_extraction_hazards', 'issues', 'items'),
        )
    elif (tdir / 'branches.json').exists():
        br_raw = json.loads((tdir / 'branches.json').read_text(encoding='utf-8'))
        conflict_items = extract_list_items(br_raw, ('source_issues', 'conflicts'))

    control_items: list[Any] = []
    if has_cp:
        cp_obj = json.loads((tdir / 'control_packages.json').read_text(encoding='utf-8'))
        control_items = extract_list_items(cp_obj, ('packages', 'controls', 'control_packages', 'cards', 'items'))

    # Resolve normalized operations while strictly rejecting absence notices
    ops_resolved = []
    cat_counts: Counter[str] = Counter()
    populated_counts: Counter[str] = Counter()
    for raw_op in vobj.get('operations', []):
        op = resolve_shared(raw_op, shared)
        cat = classify_operation(op)
        cat_counts[cat] += 1
        for field in ('sources', 'pre', 'post', 'acceptance', 'recovery', 'unknowns', 'actions', 'objects', 'stage'):
            if not is_absence_notice(op.get(field)):
                populated_counts[field] += 1
        ops_resolved.append({
            'id': str(op.get('id', '')),
            'title': str(op.get('title', '')),
            'stage': '' if is_absence_notice(op.get('stage')) else stringify_compact(op.get('stage'), 80),
            'category': cat,
            'has_sources': not is_absence_notice(op.get('sources')),
            'sources': [] if is_absence_notice(op.get('sources')) else (
                op['sources'] if isinstance(op['sources'], list) else [str(op['sources'])]
            ),
            'actions': [] if is_absence_notice(op.get('actions')) else (
                [stringify_compact(a, 140) for a in op['actions']] if isinstance(op['actions'], list) else [stringify_compact(op['actions'], 140)]
            ),
            'objects': '' if is_absence_notice(op.get('objects')) else stringify_compact(op.get('objects'), 120),
            'pre': '' if is_absence_notice(op.get('pre')) else stringify_compact(op.get('pre'), 120),
            'post': '' if is_absence_notice(op.get('post')) else stringify_compact(op.get('post'), 120),
            'acceptance': '' if is_absence_notice(op.get('acceptance')) else stringify_compact(op.get('acceptance'), 120),
            'recovery': '' if is_absence_notice(op.get('recovery')) else stringify_compact(op.get('recovery'), 120),
            'unknowns': [] if is_absence_notice(op.get('unknowns')) else (
                op['unknowns'] if isinstance(op['unknowns'], list) else [str(op['unknowns'])]
            ),
            'provenance': '' if is_absence_notice(op.get('provenance')) else stringify_compact(op.get('provenance'), 120),
        })

    # Hash core task files for cryptographic pre-registration
    pinned_files = {}
    for fn in (
        'operations.json', 'branches.json', 'unknown_parameters.json', 'source_conflicts.json',
        'control_packages.json', 'source_access_audit.json', 'provenance.json',
        'evaluator_reference.json', 'lineage_contract.json', 'coverage_matrix.json',
    ):
        fp = tdir / fn
        if fp.exists():
            pinned_files[f'tasks/{folder}/{fn}'] = sha256_file(fp)
    pinned_files[f'viewer/task_explorer_v1/data/{fid}.json'] = sha256_file(vpath)

    return {
        'id': fid,
        'title': vobj.get('title', ''),
        'doi': vobj.get('doi', ''),
        'scope': scope,
        'domain': DOMAIN_MAP[fid],
        'readiness_tier': tier,
        'task_folder': folder,
        'operation_count': len(ops_resolved),
        'route_count': len(vobj.get('routes', [])),
        'artifacts': {
            'unknown_parameters_file': has_uk,
            'source_conflicts_file': has_cf,
            'control_packages_file': has_cp,
            'source_access_audit_file': has_sa,
            'evaluator_reference_file': has_ev,
            'provenance_file': has_pr,
            'lineage_contract_file': has_ln,
            'station_contracts_file': has_st,
            'contract_tests': has_tests,
        },
        'declared_unknown_parameters_count': len(unknown_items),
        'declared_source_conflicts_count': len(conflict_items),
        'declared_control_packages_count': len(control_items),
        'populated_operation_fields': dict(populated_counts),
        'operation_category_counts': dict(cat_counts),
        'pinned_file_sha256': pinned_files,
        '_ops': ops_resolved,
        '_unknowns': [stringify_compact(u, 160) for u in unknown_items],
        '_conflicts': [stringify_compact(c, 160) for c in conflict_items],
        '_controls': [stringify_compact(c, 160) for c in control_items],
        '_status': vobj.get('status', ''),
    }


def select_stratified_sample(
    families: list[dict[str, Any]],
    *,
    seed: int = 20261204,
    exclude_ids: tuple[str, ...] = ('cooling',),
) -> list[dict[str, Any]]:
    """Pre-registered deterministic selection of 8 non-pilot papers across all 4 tiers and 8 distinct domains.

    Tier quotas:
      - tier1_full_contract:   4 papers
      - tier2_bounded_subset:  1 paper
      - tier3_mid_contract:    2 papers
      - tier4_early_draft:     1 paper
    Constrained to 8 mutually distinct scientific domains and preferring moderate-size
    operation graphs (12..150 ops) where practical so independent human audit of 8 full
    papers fits within a realistic 1-2 hour/reviewer protocol.
    """
    quotas = [
        ('tier2_bounded_subset', 1),
        ('tier4_early_draft', 1),
        ('tier3_mid_contract', 2),
        ('tier1_full_contract', 4),
    ]
    pool = [f for f in families if f['id'] not in set(exclude_ids)]

    def rank_key(f: dict[str, Any]) -> tuple[int, str]:
        # Prefer manageable 12..150 op families first for feasible manual double-scoring,
        # then break ties deterministically via SHA-256(seed:id)
        size_bucket = 0 if 12 <= f['operation_count'] <= 150 else 1
        h = hashlib.sha256(f'{seed}:{f["id"]}'.encode('utf-8')).hexdigest()
        return (size_bucket, h)

    selected: list[dict[str, Any]] = []
    used_domains: set[str] = set()
    for tier, need in quotas:
        cands = sorted([f for f in pool if f['readiness_tier'] == tier], key=rank_key)
        picked = 0
        for cand in cands:
            if cand['domain'] not in used_domains:
                selected.append(cand)
                used_domains.add(cand['domain'])
                picked += 1
                if picked == need:
                    break
        assert picked == need, f'Could not satisfy quota {need} for tier {tier}'

    assert len(selected) == 8
    assert len({f['domain'] for f in selected}) == 8
    return sorted(selected, key=lambda x: (x['readiness_tier'], x['id']))


def build_direct_procedural_baseline(fam: dict[str, Any]) -> dict[str, Any]:
    """Deterministic Direct Procedural Extraction Baseline.

    Simulates a conventional linear paper-to-steps extractor that keeps only explicitly
    cited core fabrication and measurement verbs from the Methods narrative, while
    omitting implicit physical handling/support/transfer staging, calibration/control
    invalidation guards, recovery paths, closeout returns, conflicts, and explicit
    unknown-parameter gates.
    """
    core_cats = {'fabrication_prep', 'measurement_acquisition'}
    steps = []
    for op in fam['_ops']:
        if op['category'] in core_cats and (op['has_sources'] or fam['readiness_tier'] == 'tier4_early_draft'):
            steps.append({
                'step_id': f'STEP_{len(steps) + 1:02d}',
                'label': op['title'] or op['id'],
                'summary': op['actions'][0] if op['actions'] else op['title'],
                'objects': op['objects'] or '(unlisted)',
                'source_refs': op['sources'],
            })
    # Fallback if a family lacks per-op sources on core steps
    if not steps:
        for op in fam['_ops']:
            if op['category'] in core_cats:
                steps.append({
                    'step_id': f'STEP_{len(steps) + 1:02d}',
                    'label': op['title'] or op['id'],
                    'summary': op['actions'][0] if op['actions'] else op['title'],
                    'objects': op['objects'] or '(unlisted)',
                    'source_refs': op['sources'],
                })
    return {
        'variant_kind': 'direct_procedural',
        'step_count': len(steps),
        'steps': steps,
        'explicit_unknown_parameters': [],
        'explicit_control_packages': [],
        'explicit_source_conflicts': [],
        'explicit_closeout_or_recovery_guards': 0,
    }


def build_sciencegym_full_variant(fam: dict[str, Any]) -> dict[str, Any]:
    """Full ScienceGym structured reconstruction view for blind comparison."""
    steps = []
    n_guards = 0
    for op in fam['_ops']:
        if op['category'] in {'closeout_cleanup', 'calibration_reference', 'control_comparison', 'handling_support_transfer'}:
            n_guards += 1
        steps.append({
            'step_id': op['id'],
            'label': op['title'] or op['id'],
            'category': op['category'],
            'stage': op['stage'],
            'summary': op['actions'][0] if op['actions'] else op['title'],
            'objects': op['objects'],
            'pre': op['pre'],
            'post': op['post'],
            'acceptance': op['acceptance'],
            'recovery': op['recovery'],
            'unknowns': op['unknowns'],
            'source_refs': op['sources'],
        })
    return {
        'variant_kind': 'sciencegym_full',
        'step_count': len(steps),
        'steps': steps,
        'explicit_unknown_parameters': fam['_unknowns'],
        'explicit_control_packages': fam['_controls'],
        'explicit_source_conflicts': fam['_conflicts'],
        'explicit_closeout_or_recovery_guards': n_guards,
    }


def render_variant_markdown(label: str, variant: dict[str, Any]) -> str:
    lines = [
        f'## Variant {label}',
        '',
        f'- Listed procedure steps / operations: **{variant["step_count"]}**',
        f'- Explicitly enumerated unknown-parameter gates: **{len(variant["explicit_unknown_parameters"])}**',
        f'- Explicitly enumerated control packages: **{len(variant["explicit_control_packages"])}**',
        f'- Explicitly documented source conflicts: **{len(variant["explicit_source_conflicts"])}**',
        '',
        '### Procedure Entries',
        '',
    ]
    for idx, st in enumerate(variant['steps'], start=1):
        refs = ', '.join(str(r) for r in st.get('source_refs', [])[:4]) or 'none listed'
        lines.append(f'{idx}. **`{st["step_id"]}` — {st["label"]}**')
        lines.append(f'   - Action: {st["summary"]}')
        if st.get('objects') and st['objects'] != '(unlisted)':
            lines.append(f'   - Objects: {st["objects"]}')
        if st.get('pre'):
            lines.append(f'   - Preconditions: {st["pre"]}')
        if st.get('post'):
            lines.append(f'   - Postconditions: {st["post"]}')
        if st.get('acceptance'):
            lines.append(f'   - Acceptance: {st["acceptance"]}')
        if st.get('recovery'):
            lines.append(f'   - Recovery: {st["recovery"]}')
        if st.get('unknowns'):
            lines.append(f'   - Linked unknowns: {", ".join(str(u) for u in st["unknowns"][:6])}')
        lines.append(f'   - Source pointers: {refs}')
    lines.append('')
    lines.append('### Declared Unknown Parameters')
    if variant['explicit_unknown_parameters']:
        for u in variant['explicit_unknown_parameters']:
            lines.append(f'- {u}')
    else:
        lines.append('- *(None explicitly preserved in this reconstruction.)*')
    lines.append('')
    lines.append('### Declared Control Packages')
    if variant['explicit_control_packages']:
        for c in variant['explicit_control_packages']:
            lines.append(f'- {c}')
    else:
        lines.append('- *(None explicitly structured in this reconstruction.)*')
    lines.append('')
    lines.append('### Documented Source Conflicts / Gaps')
    if variant['explicit_source_conflicts']:
        for c in variant['explicit_source_conflicts']:
            lines.append(f'- {c}')
    else:
        lines.append('- *(None explicitly documented in this reconstruction.)*')
    lines.append('')
    return '\n'.join(lines)


def write_protocol_readme(out_dir: Path, selected: list[dict[str, Any]]) -> None:
    lines = [
        '# ScienceGym Paper 1 Study #1: Source-to-Task Reconstruction Audit Protocol',
        '',
        'This packet implements the pre-registered source-to-task audit specified in Section 7.9',
        'and Appendix C of the ScienceGym manuscript.',
        '',
        '## 1. Pre-Registered Stratified Sample ($N = 8$ Non-Pilot Papers)',
        '',
        'Selected deterministically (seed `20261204`, excluding the deeply inspected `cooling` pilot)',
        'across all **4 readiness tiers** and **8 distinct physical domains** BEFORE any human review:',
        '',
        '| # | Family ID | Readiness Tier | Domain | Ops | DOI |',
        '|---|---|---|---|---:|---|',
    ]
    for i, f in enumerate(selected, start=1):
        lines.append(
            f'| {i} | `{f["id"]}` | `{f["readiness_tier"]}` | `{f["domain"]}` | {f["operation_count"]} | `{f["doi"]}` |'
        )
    lines.extend([
        '',
        '## 2. Independent Dual-Reviewer Procedure',
        '',
        '1. **Do NOT open `blinding_key.json`** until both Reviewer A and Reviewer B finish scoring.',
        '2. For each of the 8 papers, open `blind_packets/<paper_id>_packet.md` alongside the accessible',
        '   published paper + Supplementary Information identified by its DOI.',
        '3. Each reviewer independently fills out their own copy of `scoring_sheets/reviewer_A_template.csv`',
        '   (or `reviewer_B_template.csv`) AND logs wall-clock minutes per paper in `effort_log_template.csv`.',
        '4. **Scoring definitions** (paper-level obligation checklist rows):',
        '   - `source_support`:',
        '     - `explicit_reported`: directly stated in paper Main Text / Methods / SI.',
        '     - `physically_implied`: necessary physical work (transfer, fixture support, calibration/blank,',
        '       safe closeout) entailed by the apparatus/protocol even if omitted from prose.',
        '     - `unsupported_addition`: invented parameter, claim, or step contradicted by or unsupported by source.',
        '   - `covered_by_variant`: `yes`, `partial`, or `no` (whether Variant X / Variant Y captures this obligation).',
        '   - `unknown_handling` (only for `obligation_category == unknown_parameter`, else `n/a`):',
        '     - `preserved`: explicitly flagged as unknown/unreported without inventing a number.',
        '     - `hallucinated`: silently filled in with an unreported value.',
        '     - `omitted`: missing entirely from the reconstruction.',
        '5. After both reviewers finish independently, resolve disagreements into `adjudicated.csv`',
        '   (preserving the original unedited `reviewer_A.csv` and `reviewer_B.csv` so pre-adjudication',
        '   Cohen\'s $\\kappa$ and Krippendorff\'s $\\alpha$ remain exact!).',
        '6. Run:',
        '   ```bash',
        '   python scripts/score_source_audit.py --audit-dir <this_dir>',
        '   ```',
        '   to compute paper-level aggregated metrics, inter-rater agreement, exact paired sign-flip',
        '   permutation p-values, bootstrap 95% CIs, and publication-ready LaTeX `tables/source_audit.tex`.',
        '',
    ])
    (out_dir / 'README_AUDIT_PROTOCOL.md').write_text('\n'.join(lines), encoding='utf-8')


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True, help='Output directory for audit packet & structural summary')
    p.add_argument('--seed', type=int, default=20261204, help='Deterministic pre-registration seed')
    p.add_argument('--include-cooling', action='store_true', help='Allow cooling pilot into candidate pool')
    args = p.parse_args()

    out_dir = args.output.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'blind_packets').mkdir(exist_ok=True)
    (out_dir / 'scoring_sheets').mkdir(exist_ok=True)

    manifest = json.loads(MANIFEST_PATH.read_text(encoding='utf-8'))
    manifest_sha = sha256_file(MANIFEST_PATH)

    # 1. Audit all 44 families factually
    families = []
    for entry in manifest['families']:
        fid = entry['id']
        scope = manifest['family_scopes'][fid]
        families.append(audit_single_family(fid, scope))

    assert len(families) == 44
    total_ops = sum(f['operation_count'] for f in families)
    assert total_ops == 3262, f'Expected 3262 ops, got {total_ops}'

    tier_counts = Counter(f['readiness_tier'] for f in families)
    domain_counts = Counter(f['domain'] for f in families)
    artifact_counts = {
        k: sum(1 for f in families if f['artifacts'][k])
        for k in families[0]['artifacts']
    }
    op_cat_totals: Counter[str] = Counter()
    op_field_totals: Counter[str] = Counter()
    for f in families:
        op_cat_totals.update(f['operation_category_counts'])
        op_field_totals.update(f['populated_operation_fields'])

    structural_summary = {
        'manifest_sha256': manifest_sha,
        'family_count': len(families),
        'total_operations': total_ops,
        'total_routes': sum(f['route_count'] for f in families),
        'readiness_tier_counts': dict(sorted(tier_counts.items())),
        'domain_counts': dict(sorted(domain_counts.items())),
        'artifact_presence_counts': artifact_counts,
        'total_declared_unknown_parameters': sum(f['declared_unknown_parameters_count'] for f in families),
        'total_declared_source_conflicts': sum(f['declared_source_conflicts_count'] for f in families),
        'total_declared_control_packages': sum(f['declared_control_packages_count'] for f in families),
        'populated_operation_fields_excluding_absence_notices': dict(sorted(op_field_totals.items())),
        'operation_category_totals': dict(sorted(op_cat_totals.items())),
        'families': [
            {k: v for k, v in f.items() if not k.startswith('_')}
            for f in families
        ],
    }
    (out_dir / 'collection_structural_audit.json').write_text(
        json.dumps(structural_summary, indent=2) + '\n', encoding='utf-8'
    )

    # 2. Pre-registered stratified 8-paper selection
    exclude = () if args.include_cooling else ('cooling',)
    selected = select_stratified_sample(families, seed=args.seed, exclude_ids=exclude)

    pre_reg = {
        'seed': args.seed,
        'excluded_pilot_ids': list(exclude),
        'manifest_sha256': manifest_sha,
        'selected_count': len(selected),
        'tier_distribution': dict(sorted(Counter(f['readiness_tier'] for f in selected).items())),
        'domain_distribution': dict(sorted(Counter(f['domain'] for f in selected).items())),
        'selected_papers': [
            {
                'id': f['id'],
                'title': f['title'],
                'doi': f['doi'],
                'scope': f['scope'],
                'domain': f['domain'],
                'readiness_tier': f['readiness_tier'],
                'task_folder': f['task_folder'],
                'operation_count': f['operation_count'],
                'declared_unknown_parameters_count': f['declared_unknown_parameters_count'],
                'declared_source_conflicts_count': f['declared_source_conflicts_count'],
                'declared_control_packages_count': f['declared_control_packages_count'],
                'pinned_file_sha256': f['pinned_file_sha256'],
            }
            for f in selected
        ],
    }
    (out_dir / 'pre_registered_sample.json').write_text(
        json.dumps(pre_reg, indent=2) + '\n', encoding='utf-8'
    )

    # 3. Generate blinded Variant X / Variant Y packets + sealed blinding key + CSV templates
    rng = random.Random(args.seed + 991)
    blinding_key: dict[str, dict[str, str]] = {}
    template_rows: list[dict[str, str]] = []
    baseline_comparison_stats: list[dict[str, Any]] = []

    obligation_slots = [
        ('OBL_01_CORE_FAB', 'fabrication', 'Core sample/device preparation or fabrication obligations reported in Methods'),
        ('OBL_02_HANDLING', 'handling_support_transfer', 'Physical transfer, mounting, clamping, orientation, or support-fixture obligations'),
        ('OBL_03_CALIBRATION', 'calibration_reference', 'Instrument calibration, zeroing, reference/baseline, or alignment obligations'),
        ('OBL_04_CONTROLS', 'control_comparison', 'Experimental controls, blanks, bare/uncoated comparisons, or repeat obligations'),
        ('OBL_05_MEASURE', 'measurement_acquisition', 'Primary scientific measurement and data-logging obligations'),
        ('OBL_06_CLOSEOUT', 'closeout_cleanup', 'Post-run unloading, cleanup, reset, shutdown, or sample-retention closeout'),
        ('OBL_07_UNKNOWN_1', 'unknown_parameter', 'Key unreported physical/geometric/protocol parameter #1 from paper/SI'),
        ('OBL_08_UNKNOWN_2', 'unknown_parameter', 'Key unreported physical/geometric/protocol parameter #2 from paper/SI'),
        ('OBL_09_ADDITION_CHK', 'addition_audit', 'Audit check: any unsupported parameter, step, or claim added beyond source'),
    ]

    for fam in selected:
        base_var = build_direct_procedural_baseline(fam)
        full_var = build_sciencegym_full_variant(fam)
        if rng.random() < 0.5:
            var_x, var_y = base_var, full_var
            mapping = {'X': 'direct_procedural', 'Y': 'sciencegym_full'}
        else:
            var_x, var_y = full_var, base_var
            mapping = {'X': 'sciencegym_full', 'Y': 'direct_procedural'}
        blinding_key[fam['id']] = mapping

        baseline_comparison_stats.append({
            'paper_id': fam['id'],
            'readiness_tier': fam['readiness_tier'],
            'domain': fam['domain'],
            'direct_procedural_steps': base_var['step_count'],
            'sciencegym_full_steps': full_var['step_count'],
            'sciencegym_explicit_unknowns': len(full_var['explicit_unknown_parameters']),
            'sciencegym_explicit_controls': len(full_var['explicit_control_packages']),
            'sciencegym_explicit_conflicts': len(full_var['explicit_source_conflicts']),
            'sciencegym_implicit_guard_ops': full_var['explicit_closeout_or_recovery_guards'],
        })

        packet_md = '\n'.join([
            f'# Blind Audit Packet: `{fam["id"]}`',
            '',
            f'- **Paper Title**: {fam["title"]}',
            f'- **DOI**: `{fam["doi"]}`',
            f'- **Readiness Tier**: `{fam["readiness_tier"]}` | **Domain**: `{fam["domain"]}` | **Scope**: `{fam["scope"]}`',
            f'- **Status Note**: {fam["_status"]}',
            '',
            '> **Blinding Notice**: Variant X and Variant Y are randomly ordered candidate reconstructions',
            '> derived from the same source paper record. Score both variants independently against the',
            '> published paper and Supplementary Information using your scoring CSV.',
            '',
            '---',
            '',
            render_variant_markdown('X', var_x),
            '---',
            '',
            render_variant_markdown('Y', var_y),
        ])
        (out_dir / 'blind_packets' / f'{fam["id"]}_packet.md').write_text(packet_md, encoding='utf-8')

        for variant_label in ('X', 'Y'):
            for obl_id, obl_cat, obl_prompt in obligation_slots:
                template_rows.append({
                    'paper_id': fam['id'],
                    'variant': variant_label,
                    'obligation_id': obl_id,
                    'obligation_category': obl_cat,
                    'prompt_description': obl_prompt,
                    'source_support': '',
                    'covered_by_variant': '',
                    'unknown_handling': 'n/a' if obl_cat != 'unknown_parameter' else '',
                    'unsupported_items_count': '0',
                    'total_evaluated_items': '',
                    'evidence_note': '',
                })

    (out_dir / 'blinding_key.json').write_text(
        json.dumps({'seed': args.seed, 'note': 'SEALED — do not inspect before independent scoring finishes.', 'mapping': blinding_key}, indent=2) + '\n',
        encoding='utf-8',
    )
    (out_dir / 'baseline_structural_delta.json').write_text(
        json.dumps(baseline_comparison_stats, indent=2) + '\n', encoding='utf-8'
    )

    fieldnames = list(template_rows[0].keys())
    for csv_name in ('reviewer_A_template.csv', 'reviewer_B_template.csv', 'adjudication_template.csv'):
        with (out_dir / 'scoring_sheets' / csv_name).open('w', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(template_rows)

    with (out_dir / 'scoring_sheets' / 'effort_log_template.csv').open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=['paper_id', 'reviewer_A_minutes', 'reviewer_B_minutes', 'adjudication_minutes', 'notes'])
        w.writeheader()
        for fam in selected:
            w.writerow({'paper_id': fam['id'], 'reviewer_A_minutes': '', 'reviewer_B_minutes': '', 'adjudication_minutes': '', 'notes': ''})

    write_protocol_readme(out_dir, selected)

    print(json.dumps({
        'status': 'ok',
        'output_dir': str(out_dir),
        'families_audited': len(families),
        'total_operations': total_ops,
        'tier_counts': dict(sorted(tier_counts.items())),
        'selected_8_papers': [f['id'] for f in selected],
        'selected_domains': [f['domain'] for f in selected],
        'selected_tiers': [f['readiness_tier'] for f in selected],
    }, indent=2))


if __name__ == '__main__':
    main()
