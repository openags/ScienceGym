"""Deterministic benchmark splits across the 102 certified real published papers in ScienceGym-100."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILED_100_DIR = REPO_ROOT / 'tasks' / 'compiled_100'


def list_compiled_100_papers(compiled_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load metadata records for all certified papers under tasks/compiled_100/."""
    root = compiled_dir or COMPILED_100_DIR
    records: list[dict[str, Any]] = []
    for p in sorted(root.glob('p_*.json')):
        data = json.loads(p.read_text(encoding='utf-8'))
        prov = data.get('provenance', {})
        hp = prov.get('verification_metrics', {}).get('hybrid_plan', {})
        records.append({
            'paper_id': data['paper_id'],
            'pmcid': data.get('pmcid', ''),
            'title': data.get('title', ''),
            'discipline': data.get('discipline', 'unknown'),
            'journal': data.get('journal', ''),
            'year': int(data.get('year', 2026)),
            'stations': len(data.get('stations', [])),
            'devices': len(data.get('devices', [])),
            'specimens': len(data.get('specimens', [])),
            'operations': len(data.get('operations', [])),
            'raw_steps': sum(len(op.get('skills', [])) for op in data.get('operations', [])),
            'has_wet_lab': any(bool(v) for v in (data.get('initial_liquids_ul') or {}).values()),
            'handoff_count': int(hp.get('handoff_count', 0)),
            'fidelity_score': int(prov.get('critic_fidelity_score', 0)),
            'anti_template_score': int(prov.get('critic_anti_template_score', 0)),
            'path': str(p),
        })
    return records


def get_benchmark_split(split_name: str = 'full_102', compiled_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return deterministic benchmark paper subset.

    Splits:
      - `full_102`: All 102 certified real papers (x2 deployment modes = 204 episodes).
      - `stratified_20`: 2 highest-craft papers per discipline across all 10 disciplines (20 papers, x2 = 40 episodes),
                         balancing wet-lab, dry-lab, and multi-handoff protocols for VLA & perturbation sweeps.
      - `stratified_10`: 1 highest-craft paper per discipline across all 10 disciplines (10 papers, x2 = 20 episodes),
                         used for fast smoke tests and expensive reasoning-effort ablations.
      - `wetlab_20`: Up to 20 papers with active liquid-handling reagents (cross-contamination stress test).
    """
    all_rec = list_compiled_100_papers(compiled_dir)
    if split_name in ('full_102', 'full', 'all'):
        return all_rec

    by_disc: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in all_rec:
        by_disc[rec['discipline']].append(rec)

    # Sort each discipline deterministically: highest fidelity + anti_template + moderate handoffs first
    for disc in by_disc:
        by_disc[disc].sort(
            key=lambda r: (
                -r['fidelity_score'],
                -r['anti_template_score'],
                -(1 if r['handoff_count'] > 0 else 0),
                r['paper_id'],
            )
        )

    if split_name in ('stratified_20', 'perturbation_20', 'vla_20'):
        out: list[dict[str, Any]] = []
        for disc in sorted(by_disc.keys()):
            out.extend(by_disc[disc][:2])
        return out

    if split_name in ('stratified_10', 'smoke_10'):
        out = []
        for disc in sorted(by_disc.keys()):
            out.extend(by_disc[disc][:1])
        return out

    if split_name == 'wetlab_20':
        wet = [r for r in all_rec if r['has_wet_lab']]
        wet.sort(key=lambda r: (-r['fidelity_score'], -r['anti_template_score'], r['paper_id']))
        return wet[:20]

    raise ValueError(f'Unknown split_name={split_name!r}; expected full_102 | stratified_20 | stratified_10 | wetlab_20')
