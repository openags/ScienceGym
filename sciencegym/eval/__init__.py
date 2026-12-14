"""Unified ScienceGym-100 Benchmark Evaluation Suite.

Supports standardized zero-cheating evaluation of:
  - Oracle upper bound (skill-level ground truth)
  - High-level LLM & Multimodal VLM Skill Agents (Open-Loop Zero-Shot, Closed-Loop ReAct, Visual ReAct)
  - Continuous 7-DoF Visual-Motor VLAs (pi0.5 via OpenPI, OpenVLA-7B)
  - Hierarchical VLM Planner + VLA Low-Level Executor
across both `all_mobile` and `hybrid_workcell` deployment modes, controlled mid-run
scientific perturbations, and automated 6-class failure taxonomy attribution.
"""
from sciencegym.eval.failure_taxonomy import (
    FAILURE_CLASSES,
    BenchmarkEpisodeResult,
    classify_episode_failures,
)
from sciencegym.eval.task_splits import (
    get_benchmark_split,
    list_compiled_100_papers,
)

__all__ = [
    'FAILURE_CLASSES',
    'BenchmarkEpisodeResult',
    'classify_episode_failures',
    'get_benchmark_split',
    'list_compiled_100_papers',
]
