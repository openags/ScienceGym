#!/usr/bin/env python3
"""Deterministic regression tests for Experiment A (eval_semantic_contracts.py)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_semantic_contracts as esc


class SemanticContractEvalTests(unittest.TestCase):
    def test_corpus_balance_and_determinism(self) -> None:
        cases = esc.build_corpus()
        self.assertEqual(len(cases), 120)
        self.assertEqual(sum(1 for c in cases if c.ground_truth_valid), 40)
        self.assertEqual(sum(1 for c in cases if not c.ground_truth_valid), 80)
        self.assertEqual(len({c.case_id for c in cases}), 120)

    def test_benchmark_reproducible_metrics(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rep = esc.run_benchmark(Path(td), make_figure=False)
            ev = rep['evaluators']
            # Final-state baselines have high FAR and 0% FRR
            self.assertGreater(ev['FinalStateOnly']['far'], 0.80)
            self.assertEqual(ev['FinalStateOnly']['frr'], 0.0)
            self.assertGreater(ev['FinalStateChecklist']['far'], 0.65)
            self.assertEqual(ev['FinalStateChecklist']['frr'], 0.0)
            # Rigid reference order achieves 0% FAR only via high FRR (>80%)
            self.assertEqual(ev['RigidReferenceOrder']['far'], 0.0)
            self.assertGreater(ev['RigidReferenceOrder']['frr'], 0.80)
            # Shipped v3 contract has 0% FRR and exposes the 3 exact per-session/witness-coating loopholes
            self.assertEqual(ev['ScienceGymShipped']['frr'], 0.0)
            self.assertEqual(ev['ScienceGymShipped']['fp'], 3)
            self.assertEqual(
                {m['case_id'] for m in ev['ScienceGymShipped']['misclassified']},
                {'F-A04', 'F-A23', 'F-A24'},
            )
            # Hardened contract closes all 3 loopholes with 0% FAR and 0% FRR
            self.assertEqual(ev['ScienceGymHardened']['fp'], 0)
            self.assertEqual(ev['ScienceGymHardened']['fn'], 0)


if __name__ == '__main__':
    unittest.main()
