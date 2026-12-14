"""Leaderboard Aggregation & Paper-Ready Markdown/JSON Reporting for ScienceGym-100."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from sciencegym.eval.failure_taxonomy import FAILURE_CLASSES


def load_jsonl_results(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for p in paths:
        if not p.exists():
            continue
        for line in p.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _mean(vals: list[float]) -> float:
    return float(statistics.mean(vals)) if vals else 0.0


def aggregate_leaderboard(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Group episode results by (agent_name, agent_kind, perturbation_mode, deployment_mode)."""
    by_model: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        key = (r['agent_name'], r['agent_kind'], r.get('perturbation_mode', 'none'))
        by_model[key].append(r)

    summary_rows: list[dict[str, Any]] = []
    for (agent_name, agent_kind, pert), items in sorted(by_model.items()):
        n = len(items)
        sr = 100.0 * sum(1 for x in items if x.get('passed')) / n
        all_ops_sr = 100.0 * sum(
            1 for x in items if int(x.get('total_ops', 0)) > 0 and int(x.get('completed_ops', 0)) >= int(x.get('total_ops', 0))
        ) / n
        op_prog = 100.0 * _mean([float(x.get('op_completion_rate', 0.0)) for x in items])
        ctrl_cov = 100.0 * _mean([float(x.get('control_coverage_rate', 0.0)) for x in items])
        zero_col = 100.0 * sum(1 for x in items if x.get('zero_collision', True)) / n

        mob = [x for x in items if x.get('deployment_mode') == 'all_mobile']
        hyb = [x for x in items if x.get('deployment_mode') == 'hybrid_workcell']
        sr_mob = (100.0 * sum(1 for x in mob if x.get('passed')) / len(mob)) if mob else None
        sr_hyb = (100.0 * sum(1 for x in hyb if x.get('passed')) / len(hyb)) if hyb else None
        prog_mob = (100.0 * _mean([float(x.get('op_completion_rate', 0.0)) for x in mob])) if mob else None
        prog_hyb = (100.0 * _mean([float(x.get('op_completion_rate', 0.0)) for x in hyb])) if hyb else None

        inj = [x for x in items if x.get('interruption_injected')]
        rec_rate = (100.0 * sum(1 for x in inj if x.get('interruption_recovered')) / len(inj)) if inj else None

        fail_dist = Counter(x.get('primary_failure_mode', 'NONE') for x in items if not x.get('passed'))
        summary_rows.append({
            'agent_name': agent_name,
            'agent_kind': agent_kind,
            'perturbation_mode': pert,
            'episodes': n,
            'success_rate_pct': round(sr, 2),
            'all_ops_complete_pct': round(all_ops_sr, 2),
            'op_completion_pct': round(op_prog, 2),
            'control_coverage_pct': round(ctrl_cov, 2),
            'zero_collision_pct': round(zero_col, 2),
            'all_mobile_sr_pct': round(sr_mob, 2) if sr_mob is not None else None,
            'hybrid_workcell_sr_pct': round(sr_hyb, 2) if sr_hyb is not None else None,
            'all_mobile_prog_pct': round(prog_mob, 2) if prog_mob is not None else None,
            'hybrid_workcell_prog_pct': round(prog_hyb, 2) if prog_hyb is not None else None,
            'interruption_recovery_pct': round(rec_rate, 2) if rec_rate is not None else None,
            'mean_steps': round(_mean([float(x.get('steps_executed', 0)) for x in items]), 1),
            'mean_nav_m': round(_mean([float(x.get('nav_distance_m', 0.0)) for x in items]), 2),
            'mean_infer_ms': round(_mean([float(x.get('mean_infer_ms', 0.0)) for x in items]), 1),
            'mean_protocol_errs': round(_mean([float(x.get('protocol_error_count', 0)) for x in items]), 2),
            'mean_contam_errs': round(_mean([float(x.get('contamination_error_count', 0)) for x in items]), 2),
            'mean_handoff_errs': round(_mean([float(x.get('handoff_error_count', 0)) for x in items]), 2),
            'primary_failure_counts': {fc: fail_dist.get(fc, 0) for fc in FAILURE_CLASSES},
        })

    # Per-discipline success rate matrix
    by_disc: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in records:
        if r.get('perturbation_mode', 'none') != 'none':
            continue
        label = f"{r['agent_name']} ({r['agent_kind']})"
        by_disc[r['discipline']][label].append(r)

    disc_table: dict[str, dict[str, dict[str, float]]] = {}
    for disc in sorted(by_disc.keys()):
        disc_table[disc] = {}
        for label, items in sorted(by_disc[disc].items()):
            disc_table[disc][label] = {
                'sr_pct': round(100.0 * sum(1 for x in items if x.get('passed')) / len(items), 1),
                'prog_pct': round(100.0 * _mean([float(x.get('op_completion_rate', 0.0)) for x in items]), 1),
                'n': len(items),
            }

    return {'leaderboard': summary_rows, 'per_discipline': disc_table}


def render_leaderboard_markdown(agg: dict[str, Any]) -> str:
    """Render paper-ready Markdown tables from aggregated ScienceGym-100 results."""
    lines = [
        '# ScienceGym-100 Benchmark Leaderboard',
        '',
        '## 1. Main Quantitative Results (`all_mobile` vs `hybrid_workcell`)',
        '',
        '| Model / Policy | Paradigm | Perturbation | Episodes | Safe SR (%) | All-Ops (%) | Op Prog (%) | `all_mobile` SR / Prog | `hybrid_workcell` SR / Prog | Zero-Col (%) | Mean Steps | Mean Infer (ms) |',
        '| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |',
    ]
    for r in agg['leaderboard']:
        mob_s = f"{r['all_mobile_sr_pct']:.1f}% / {r['all_mobile_prog_pct']:.1f}%" if r['all_mobile_sr_pct'] is not None else '—'
        hyb_s = f"{r['hybrid_workcell_sr_pct']:.1f}% / {r['hybrid_workcell_prog_pct']:.1f}%" if r['hybrid_workcell_sr_pct'] is not None else '—'
        lines.append(
            f"| {r['agent_name']} | `{r['agent_kind']}` | `{r['perturbation_mode']}` | {r['episodes']} "
            f"| **{r['success_rate_pct']:.1f}%** | {r.get('all_ops_complete_pct', 0.0):.1f}% | {r['op_completion_pct']:.1f}% | {mob_s} | {hyb_s} "
            f"| {r['zero_collision_pct']:.1f}% | {r['mean_steps']:.1f} | {r['mean_infer_ms']:.0f} |"
        )

    lines.extend([
        '',
        '## 2. 6-Class Primary Failure Mode Breakdown (Failed Episodes)',
        '',
        '| Model / Policy | Paradigm | Perturbation | F1 Protocol | F2 Contam/Liq | F3 Handoff | F4 Collision/Reach | F5 Horizon/Closeout | F6 Format/Low-Level |',
        '| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |',
    ])
    for r in agg['leaderboard']:
        fc = r['primary_failure_counts']
        lines.append(
            f"| {r['agent_name']} | `{r['agent_kind']}` | `{r['perturbation_mode']}` "
            f"| {fc['F1_PROTOCOL_PRECONDITION']} | {fc['F2_CONTAMINATION_OR_LIQUID']} "
            f"| {fc['F3_HANDOFF_OR_COORDINATION']} | {fc['F4_PHYSICAL_COLLISION_OR_REACH']} "
            f"| {fc['F5_HORIZON_OR_CLOSEOUT']} | {fc['F6_FORMAT_OR_LOWLEVEL_CONTROL']} |"
        )

    disc_table = agg.get('per_discipline') or {}
    if disc_table:
        all_labels = sorted({lbl for d in disc_table.values() for lbl in d.keys()})
        lines.extend([
            '',
            '## 3. Per-Discipline Operation Progress (%) Breakdown (`perturbation=none`)',
            '',
            '| Discipline | ' + ' | '.join(all_labels) + ' |',
            '| :--- | ' + ' | '.join([':---:'] * len(all_labels)) + ' |',
        ])
        for disc in sorted(disc_table.keys()):
            cells = []
            for lbl in all_labels:
                cell = disc_table[disc].get(lbl)
                cells.append(f"{cell['prog_pct']:.1f}% ({cell['sr_pct']:.0f}%)" if cell else '—')
            lines.append(f"| `{disc}` | " + ' | '.join(cells) + ' |')

    return '\n'.join(lines) + '\n'
