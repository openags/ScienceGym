#!/usr/bin/env python3
"""Regression tests for Paper 1 Study #1 source-to-task audit toolkit."""
from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import score_source_audit as ssa  # noqa: E402


def test_agreement_identities() -> None:
    # Perfect agreement -> kappa = 1.0, alpha = 1.0
    a = ['yes', 'no', 'partial', 'yes', 'no', 'yes']
    po, k = ssa.cohens_kappa(a, a)
    al = ssa.krippendorff_alpha_nominal(a, a)
    assert po == 1.0 and abs(k - 1.0) < 1e-12 and abs(al - 1.0) < 1e-12

    # Chance-level independent distribution -> kappa = 0.0
    a2 = ['yes', 'yes', 'no', 'no']
    b2 = ['yes', 'no', 'yes', 'no']
    po2, k2 = ssa.cohens_kappa(a2, b2)
    assert abs(po2 - 0.5) < 1e-12 and abs(k2) < 1e-12

    # Exact sign-flip p-value for N=8 all positive diffs = 2 / 256 = 0.0078125
    p_all_pos = ssa.exact_sign_flip_pvalue([0.5] * 8)
    assert abs(p_all_pos - (2.0 / 256.0)) < 1e-12


def test_end_to_end_packet_and_synthetic_dry_run() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        out_dir = Path(tmp) / 'audit_pack'
        cmd = [sys.executable, str(SCRIPTS_DIR / 'build_source_audit_packet.py'), '--output', str(out_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
        summary = json.loads(proc.stdout)
        assert summary['families_audited'] == 44
        assert summary['total_operations'] == 3262
        assert len(summary['selected_8_papers']) == 8
        assert len(set(summary['selected_domains'])) == 8
        assert len(set(summary['selected_tiers'])) == 4
        assert 'cooling' not in summary['selected_8_papers']

        # Verify blinding hygiene: blind packets must not leak internal variant names
        for pid in summary['selected_8_papers']:
            txt = (out_dir / 'blind_packets' / f'{pid}_packet.md').read_text(encoding='utf-8')
            assert 'direct_procedural' not in txt
            assert 'sciencegym_full' not in txt
            assert '## Variant X' in txt and '## Variant Y' in txt

        # Verify absence notices were NOT miscounted as populated pre/post fields
        struct = json.loads((out_dir / 'collection_structural_audit.json').read_text(encoding='utf-8'))
        sw = next(f for f in struct['families'] if f['id'] == 'solar_water')
        assert sw['populated_operation_fields'].get('pre', 0) == 0
        assert sw['populated_operation_fields'].get('post', 0) == 0

        # Verify every sampled paper has a non-degenerate baseline comparison
        deltas = json.loads((out_dir / 'baseline_structural_delta.json').read_text(encoding='utf-8'))
        assert len(deltas) == 8
        for row in deltas:
            assert 0 < row['direct_procedural_steps'] < row['sciencegym_full_steps'], row

        # Synthetic unit-test-only dry run of score_source_audit.py
        key = json.loads((out_dir / 'blinding_key.json').read_text(encoding='utf-8'))['mapping']
        tpl_rows = ssa.load_csv(out_dir / 'scoring_sheets' / 'reviewer_A_template.csv')

        ra_rows, rb_rows, adj_rows = [], [], []
        for idx, row in enumerate(tpl_rows):
            vkind = key[row['paper_id']][row['variant']]
            cat = row['obligation_category']
            r_adj = dict(row)
            if cat == 'unknown_parameter':
                r_adj['source_support'] = 'explicit_reported'
                r_adj['covered_by_variant'] = 'yes' if vkind == 'sciencegym_full' else 'no'
                r_adj['unknown_handling'] = 'preserved' if vkind == 'sciencegym_full' else 'omitted'
            elif cat == 'addition_audit':
                r_adj['source_support'] = 'explicit_reported'
                r_adj['covered_by_variant'] = 'yes'
                r_adj['unknown_handling'] = 'n/a'
                r_adj['unsupported_items_count'] = '0' if vkind == 'sciencegym_full' else '1'
                r_adj['total_evaluated_items'] = '10'
            else:
                r_adj['source_support'] = 'physically_implied' if cat in ssa.IMPLICIT_GUARD_CATS else 'explicit_reported'
                r_adj['covered_by_variant'] = 'yes' if vkind == 'sciencegym_full' else ('no' if cat in ssa.IMPLICIT_GUARD_CATS else 'yes')
                r_adj['unknown_handling'] = 'n/a'

            r_a = dict(r_adj)
            r_b = dict(r_adj)
            # Introduce deterministic 1-in-12 disagreement to test non-trivial kappa/alpha
            if idx % 12 == 0 and cat in ssa.OBLIGATION_CATS:
                r_b['covered_by_variant'] = 'partial'
            ra_rows.append(r_a)
            rb_rows.append(r_b)
            adj_rows.append(r_adj)

        def write_rows(name: str, rows: list[dict[str, str]]) -> None:
            with (out_dir / 'scoring_sheets' / name).open('w', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows)

        write_rows('reviewer_A.csv', ra_rows)
        write_rows('reviewer_B.csv', rb_rows)
        write_rows('adjudicated.csv', adj_rows)

        eff_tpl = ssa.load_csv(out_dir / 'scoring_sheets' / 'effort_log_template.csv')
        for r in eff_tpl:
            r['reviewer_A_minutes'] = '25'
            r['reviewer_B_minutes'] = '28'
            r['adjudication_minutes'] = '10'
        write_rows('effort_log.csv', eff_tpl)

        res = ssa.score_audit_directory(out_dir)
        assert res['n_papers'] == 8
        assert 0.7 < res['inter_rater_agreement_pre_adjudication']['covered_by_variant']['cohens_kappa'] < 1.0
        assert res['variants']['sciencegym_full']['missed_obligation_rate']['mean'] == 0.0
        assert res['variants']['direct_procedural']['missed_implicit_guard_rate']['mean'] == 1.0
        assert res['paired_differences']['missed_implicit_guard_rate']['exact_sign_flip_p'] < 0.01
        tex = ssa.render_latex_table(res)
        assert '\\begin{tabular}' in tex and 'ScienceGym Full' in tex


if __name__ == '__main__':
    test_agreement_identities()
    test_end_to_end_packet_and_synthetic_dry_run()
    print('ALL SOURCE AUDIT TOOLKIT TESTS PASSED (2/2)')
