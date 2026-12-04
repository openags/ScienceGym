#!/usr/bin/env python3
"""Score completed dual-reviewer Study #1 source-to-task audit CSVs.

Unblinds Reviewer A, Reviewer B, and adjudicated CSVs via blinding_key.json and computes:
  - Pre-adjudication inter-rater agreement (raw percent agreement, unweighted Cohen's kappa,
    and nominal Krippendorff's alpha) across all scored items.
  - Paper-level aggregated metrics (N independent paper units; never counting substeps as
    independent samples):
      * Unsupported addition rate
      * Missed physical obligation rate (overall and on non-core handling/calibration/control/closeout)
      * Correctly preserved unknowns rate
  - Paired comparison (sciencegym_full vs. direct_procedural): paired mean difference,
    10,000-resample bootstrap 95% CI, and exact paired sign-flip permutation p-value.
  - Observed annotation effort (minutes/paper).
  - Publication-ready LaTeX table (tables/source_audit.tex).
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import math
import random
from collections import Counter
from pathlib import Path
from typing import Any

VALID_SUPPORT = {'explicit_reported', 'physically_implied', 'unsupported_addition'}
VALID_COVERED = {'yes', 'partial', 'no'}
VALID_UNKNOWN = {'preserved', 'hallucinated', 'omitted', 'n/a'}

OBLIGATION_CATS = {
    'fabrication', 'handling_support_transfer', 'calibration_reference',
    'control_comparison', 'measurement_acquisition', 'closeout_cleanup',
}
IMPLICIT_GUARD_CATS = {
    'handling_support_transfer', 'calibration_reference',
    'control_comparison', 'closeout_cleanup',
}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open('r', newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def cohens_kappa(a: list[str], b: list[str]) -> tuple[float, float]:
    assert len(a) == len(b) and len(a) > 0
    n = len(a)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca = Counter(a)
    cb = Counter(b)
    labels = set(ca) | set(cb)
    pe = sum((ca[l] / n) * (cb[l] / n) for l in labels)
    if abs(1.0 - pe) < 1e-12:
        return po, (1.0 if po == 1.0 else 0.0)
    return po, (po - pe) / (1.0 - pe)


def krippendorff_alpha_nominal(a: list[str], b: list[str]) -> float:
    """Exact nominal Krippendorff's alpha for two fully-paired coders."""
    assert len(a) == len(b) and len(a) > 0
    n = len(a)
    disagreements = sum(1 for x, y in zip(a, b) if x != y)
    do = disagreements / n
    pooled = Counter(a) + Counter(b)
    total = 2 * n
    # Expected disagreement without replacement across 2n codings
    sum_n_c_sq = sum(c * (c - 1) for c in pooled.values())
    de = 1.0 - (sum_n_c_sq / (total * (total - 1)))
    if abs(de) < 1e-12:
        return 1.0 if do == 0.0 else 0.0
    return 1.0 - (do / de)


def bootstrap_ci(values: list[float], *, seed: int = 20261204, n_boot: int = 10000) -> tuple[float, float]:
    assert values
    rng = random.Random(seed)
    n = len(values)
    means = []
    for _ in range(n_boot):
        s = sum(values[rng.randrange(n)] for _ in range(n)) / n
        means.append(s)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[min(n_boot - 1, int(0.975 * n_boot))]
    return lo, hi


def exact_sign_flip_pvalue(diffs: list[float]) -> float:
    """Two-sided exact paired sign-flip permutation p-value (exact for N <= 16)."""
    n = len(diffs)
    assert 0 < n <= 16
    obs = abs(sum(diffs) / n)
    if obs == 0.0:
        return 1.0
    extreme = 0
    total = 1 << n
    for signs in itertools.product((-1.0, 1.0), repeat=n):
        val = abs(sum(s * d for s, d in zip(signs, diffs)) / n)
        if val >= obs - 1e-12:
            extreme += 1
    return extreme / total


def validate_rows(rows: list[dict[str, str]], label: str) -> None:
    for i, row in enumerate(rows, start=2):
        sup = row['source_support'].strip()
        cov = row['covered_by_variant'].strip()
        unk = row['unknown_handling'].strip()
        if sup not in VALID_SUPPORT:
            raise ValueError(f'{label} line {i}: invalid source_support={sup!r}')
        if cov not in VALID_COVERED:
            raise ValueError(f'{label} line {i}: invalid covered_by_variant={cov!r}')
        if unk not in VALID_UNKNOWN:
            raise ValueError(f'{label} line {i}: invalid unknown_handling={unk!r}')
        if row['obligation_category'] == 'unknown_parameter' and unk == 'n/a':
            raise ValueError(f'{label} line {i}: unknown_parameter row requires preserved/hallucinated/omitted')


def aggregate_paper_metrics(
    adjudicated_rows: list[dict[str, str]],
    mapping: dict[str, dict[str, str]],
) -> dict[str, dict[str, dict[str, float]]]:
    """Compute paper-level aggregated metrics per variant (never pooling substeps as independent N)."""
    grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in adjudicated_rows:
        pid = row['paper_id'].strip()
        vname = mapping[pid][row['variant'].strip()]
        grouped.setdefault((pid, vname), []).append(row)

    out: dict[str, dict[str, dict[str, float]]] = {}
    for (pid, vname), rows in sorted(grouped.items()):
        obl_rows = [r for r in rows if r['obligation_category'] in OBLIGATION_CATS]
        imp_rows = [r for r in rows if r['obligation_category'] in IMPLICIT_GUARD_CATS]
        unk_rows = [r for r in rows if r['obligation_category'] == 'unknown_parameter']
        add_rows = [r for r in rows if r['obligation_category'] == 'addition_audit']

        # Missed obligation: 'no' = 1.0 missed, 'partial' = 0.5 missed, 'yes' = 0.0 missed
        def miss_score(r: dict[str, str]) -> float:
            c = r['covered_by_variant'].strip()
            return 1.0 if c == 'no' else (0.5 if c == 'partial' else 0.0)

        missed_all = sum(miss_score(r) for r in obl_rows) / len(obl_rows) if obl_rows else 0.0
        missed_strict_no = sum(1 for r in obl_rows if r['covered_by_variant'].strip() == 'no') / len(obl_rows) if obl_rows else 0.0
        missed_imp = sum(miss_score(r) for r in imp_rows) / len(imp_rows) if imp_rows else 0.0
        preserved_unk = (
            sum(1 for r in unk_rows if r['unknown_handling'].strip() == 'preserved') / len(unk_rows)
            if unk_rows else 0.0
        )
        hallucinated_unk = (
            sum(1 for r in unk_rows if r['unknown_handling'].strip() == 'hallucinated') / len(unk_rows)
            if unk_rows else 0.0
        )

        unsup_num = sum(int(r['unsupported_items_count'] or '0') for r in add_rows)
        unsup_den = sum(int(r['total_evaluated_items'] or '0') for r in add_rows)
        if unsup_den > 0:
            unsup_rate = unsup_num / unsup_den
        else:
            unsup_rate = sum(1 for r in rows if r['source_support'].strip() == 'unsupported_addition') / len(rows)

        out.setdefault(vname, {})[pid] = {
            'missed_obligation_rate': missed_all,
            'missed_obligation_strict_no_rate': missed_strict_no,
            'missed_implicit_guard_rate': missed_imp,
            'preserved_unknown_rate': preserved_unk,
            'hallucinated_unknown_rate': hallucinated_unk,
            'unsupported_addition_rate': unsup_rate,
        }
    return out


def summarize_variant(per_paper: dict[str, dict[str, float]], metric: str) -> dict[str, Any]:
    vals = [per_paper[pid][metric] for pid in sorted(per_paper)]
    mean = sum(vals) / len(vals)
    var = sum((v - mean) ** 2 for v in vals) / max(1, len(vals) - 1)
    sd = math.sqrt(var)
    lo, hi = bootstrap_ci(vals)
    return {
        'n_papers': len(vals),
        'mean': mean,
        'sd': sd,
        'bootstrap_ci95': [lo, hi],
        'per_paper': {pid: per_paper[pid][metric] for pid in sorted(per_paper)},
    }


def render_latex_table(results: dict[str, Any]) -> str:
    def fmt_pct(stat: dict[str, Any]) -> str:
        m = stat['mean'] * 100.0
        lo, hi = stat['bootstrap_ci95'][0] * 100.0, stat['bootstrap_ci95'][1] * 100.0
        return f'{m:.1f}\\% [{lo:.1f}, {hi:.1f}]'

    lines = [
        '% Auto-generated by scripts/score_source_audit.py',
        '\\begin{tabular}{@{}lcccc@{}}',
        '\\toprule',
        'Metric (paper-level mean, 95\\% CI) & Direct Procedural & ScienceGym Full & Paired $\\Delta$ & Exact $p$ \\\\',
        '\\midrule',
    ]
    rows_spec = [
        ('Missed obligations (all)', 'missed_obligation_rate'),
        ('Missed implicit physical/control guards', 'missed_implicit_guard_rate'),
        ('Correctly preserved unknowns', 'preserved_unknown_rate'),
        ('Unsupported additions', 'unsupported_addition_rate'),
    ]
    for label, key in rows_spec:
        b = results['variants']['direct_procedural'][key]
        s = results['variants']['sciencegym_full'][key]
        d = results['paired_differences'][key]
        delta = d['mean_diff_sciencegym_minus_baseline'] * 100.0
        pval = d['exact_sign_flip_p']
        lines.append(
            f'{label} & {fmt_pct(b)} & {fmt_pct(s)} & {delta:+.1f} pp & {pval:.4f} \\\\'
        )
    lines.extend([
        '\\bottomrule',
        '\\end{tabular}',
        '',
    ])
    return '\n'.join(lines)


def score_audit_directory(
    audit_dir: Path,
    *,
    reviewer_a_csv: Path | None = None,
    reviewer_b_csv: Path | None = None,
    adjudicated_csv: Path | None = None,
    effort_csv: Path | None = None,
) -> dict[str, Any]:
    key_doc = json.loads((audit_dir / 'blinding_key.json').read_text(encoding='utf-8'))
    mapping = key_doc['mapping']

    ra_path = reviewer_a_csv or (audit_dir / 'scoring_sheets' / 'reviewer_A.csv')
    rb_path = reviewer_b_csv or (audit_dir / 'scoring_sheets' / 'reviewer_B.csv')
    adj_path = adjudicated_csv or (audit_dir / 'scoring_sheets' / 'adjudicated.csv')
    eff_path = effort_csv or (audit_dir / 'scoring_sheets' / 'effort_log.csv')

    ra = load_csv(ra_path)
    rb = load_csv(rb_path)
    adj = load_csv(adj_path)
    validate_rows(ra, 'reviewer_A')
    validate_rows(rb, 'reviewer_B')
    validate_rows(adj, 'adjudicated')
    assert len(ra) == len(rb) == len(adj), 'CSV row counts must match exactly'

    # Verify exact key alignment before computing agreement
    for i, (r1, r2, r3) in enumerate(zip(ra, rb, adj)):
        k1 = (r1['paper_id'], r1['variant'], r1['obligation_id'])
        k2 = (r2['paper_id'], r2['variant'], r2['obligation_id'])
        k3 = (r3['paper_id'], r3['variant'], r3['obligation_id'])
        assert k1 == k2 == k3, f'Row mismatch at {i}: {k1} vs {k2} vs {k3}'

    agreement = {}
    for field in ('source_support', 'covered_by_variant', 'unknown_handling'):
        if field == 'unknown_handling':
            pairs = [(r1[field].strip(), r2[field].strip()) for r1, r2 in zip(ra, rb) if r1['obligation_category'] == 'unknown_parameter']
        else:
            pairs = [(r1[field].strip(), r2[field].strip()) for r1, r2 in zip(ra, rb)]
        a_vals = [x for x, _ in pairs]
        b_vals = [y for _, y in pairs]
        po, kappa = cohens_kappa(a_vals, b_vals)
        alpha = krippendorff_alpha_nominal(a_vals, b_vals)
        agreement[field] = {
            'n_items': len(pairs),
            'raw_agreement': po,
            'cohens_kappa': kappa,
            'krippendorff_alpha': alpha,
        }

    per_variant = aggregate_paper_metrics(adj, mapping)
    metrics = [
        'missed_obligation_rate',
        'missed_obligation_strict_no_rate',
        'missed_implicit_guard_rate',
        'preserved_unknown_rate',
        'hallucinated_unknown_rate',
        'unsupported_addition_rate',
    ]
    variant_summaries = {
        vname: {m: summarize_variant(per_variant[vname], m) for m in metrics}
        for vname in ('direct_procedural', 'sciencegym_full')
    }

    paper_ids = sorted(per_variant['sciencegym_full'])
    paired = {}
    for m in metrics:
        diffs = [
            per_variant['sciencegym_full'][pid][m] - per_variant['direct_procedural'][pid][m]
            for pid in paper_ids
        ]
        mean_d = sum(diffs) / len(diffs)
        lo, hi = bootstrap_ci(diffs)
        pval = exact_sign_flip_pvalue(diffs)
        paired[m] = {
            'n_papers': len(paper_ids),
            'mean_diff_sciencegym_minus_baseline': mean_d,
            'bootstrap_ci95': [lo, hi],
            'exact_sign_flip_p': pval,
            'per_paper_diff': {pid: d for pid, d in zip(paper_ids, diffs)},
        }

    effort_summary = None
    if eff_path.exists():
        eff_rows = load_csv(eff_path)
        ra_m = [float(r['reviewer_A_minutes']) for r in eff_rows if r['reviewer_A_minutes'].strip()]
        rb_m = [float(r['reviewer_B_minutes']) for r in eff_rows if r['reviewer_B_minutes'].strip()]
        ad_m = [float(r['adjudication_minutes']) for r in eff_rows if r['adjudication_minutes'].strip()]
        effort_summary = {
            'papers_logged': len(ra_m),
            'reviewer_A_mean_min': sum(ra_m) / len(ra_m) if ra_m else None,
            'reviewer_B_mean_min': sum(rb_m) / len(rb_m) if rb_m else None,
            'adjudication_mean_min': sum(ad_m) / len(ad_m) if ad_m else None,
            'total_reviewer_hours': (sum(ra_m) + sum(rb_m) + sum(ad_m)) / 60.0 if (ra_m or rb_m or ad_m) else None,
        }

    return {
        'n_papers': len(paper_ids),
        'paper_ids': paper_ids,
        'inter_rater_agreement_pre_adjudication': agreement,
        'variants': variant_summaries,
        'paired_differences': paired,
        'annotation_effort': effort_summary,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--audit-dir', type=Path, required=True)
    p.add_argument('--reviewer-a', type=Path, default=None)
    p.add_argument('--reviewer-b', type=Path, default=None)
    p.add_argument('--adjudicated', type=Path, default=None)
    p.add_argument('--effort', type=Path, default=None)
    p.add_argument('--latex-out', type=Path, default=None)
    args = p.parse_args()

    audit_dir = args.audit_dir.resolve()
    res = score_audit_directory(
        audit_dir,
        reviewer_a_csv=args.reviewer_a,
        reviewer_b_csv=args.reviewer_b,
        adjudicated_csv=args.adjudicated,
        effort_csv=args.effort,
    )
    (audit_dir / 'source_audit_results.json').write_text(json.dumps(res, indent=2) + '\n', encoding='utf-8')
    tex = render_latex_table(res)
    tex_path = args.latex_out or (audit_dir / 'source_audit.tex')
    tex_path.write_text(tex, encoding='utf-8')
    print(json.dumps(res, indent=2))


if __name__ == '__main__':
    main()
