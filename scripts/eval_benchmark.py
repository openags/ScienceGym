#!/usr/bin/env python3
"""Unified ScienceGym-100 Benchmark Runner & Leaderboard Aggregator.

Examples:
  # 1. Oracle upper bound across all 102 papers x dual modes
  python scripts/eval_benchmark.py --agent oracle --split full_102 --output results/oracle.jsonl

  # 2. High-level LLM/VLM closed-loop ReAct evaluation against vLLM / llama-server
  python scripts/eval_benchmark.py --agent react_skill --model Qwen4-35B-A3B \
      --base-url http://10.8.129.248:8001/v1 --split full_102 --workers 4 \
      --output results/qwen4_react.jsonl

  # 3. Closed-loop RGB-D VLA (pi0.5 or OpenVLA-7B) across stratified 20 papers x dual modes
  python scripts/eval_benchmark.py --agent stage_vla --vla-type pi05 --vla-host 127.0.0.1 --vla-port 8000 \
      --split stratified_20 --output results/pi05_stage.jsonl

  # 4. Aggregate multiple JSONL files into paper-ready Markdown + JSON Leaderboard
  python scripts/eval_benchmark.py --aggregate results/*.jsonl --md-out results/LEADERBOARD.md
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym.env.oracle_solver import run_oracle
from sciencegym.env.sciencegym_env import make_env
from sciencegym.eval.failure_taxonomy import BenchmarkEpisodeResult, classify_episode_failures
from sciencegym.eval.leaderboard import aggregate_leaderboard, load_jsonl_results, render_leaderboard_markdown
from sciencegym.eval.skill_agents import OpenAICompatClient, OpenAIEndpointConfig, evaluate_skill_agent_episode
from sciencegym.eval.task_splits import get_benchmark_split
from sciencegym.eval.vla_eval import (
    OpenVLAClient,
    evaluate_hierarchical_vlm_vla_episode,
    evaluate_vla_episode,
)
from sciencegym.protocol.openpi_client import OpenPIClient


def _eval_oracle_one(
    paper_id: str,
    deployment_mode: str,
    embodiment: str,
    backend: str,
    perturbation_mode: str,
) -> BenchmarkEpisodeResult:
    t0 = time.monotonic()
    env = make_env(paper_id, backend=backend, embodiment=embodiment, deployment_mode=deployment_mode)
    try:
        inj = None
        if perturbation_mode != 'none':
            # Find suitable device for mid-run interruption
            for did, tw in env.devices.items():
                if perturbation_mode != 'open_lid' or tw.spec.has_lid:
                    inj = (perturbation_mode, did)
                    break
        res, _ = run_oracle(env, inject_mid_interruption=inj)
        rep = res.report
        audit = rep.get('runtime_physics_audit', {})
        st = env.backend.get_robot_state()
        total_nav = sum(v.get('nav_distance_m', 0.0) for v in (st.get('robots') or {}).values())
        if not st.get('robots'):
            total_nav = float(st.get('nav_distance_m', 0.0))
        tot_ops = max(1, len(env.branch.operation_ids))
        comp_ops = len(rep.get('completed_operations', []))
        ctrl_vals = list((rep.get('control_coverage') or {}).values())
        ctrl_rate = (sum(1 for v in ctrl_vals if v) / len(ctrl_vals)) if ctrl_vals else 1.0
        pf, af, det = classify_episode_failures(
            passed=res.passed,
            checks=rep.get('checks', {}),
            error_counts={},
            last_errors=[res.failure_reason] if res.failure_reason else [],
            deployment_mode=deployment_mode,
        )
        dp = env.deployment_plan
        return BenchmarkEpisodeResult(
            paper_id=paper_id,
            discipline=str(env.spec.metadata.get('discipline') or env.spec.domain),
            journal=str(env.spec.metadata.get('journal', '')),
            year=int(env.spec.metadata.get('year', 2026)),
            deployment_mode=deployment_mode,
            embodiment=embodiment,
            backend=backend,
            agent_name='Oracle',
            agent_kind='oracle',
            perturbation_mode=perturbation_mode,
            passed=bool(res.passed),
            op_completion_rate=round(comp_ops / tot_ops, 4),
            completed_ops=comp_ops,
            total_ops=tot_ops,
            control_coverage_rate=round(ctrl_rate, 4),
            zero_collision=bool(rep.get('checks', {}).get('zero_robot_env_collisions', True)),
            collision_count=int(audit.get('robot_env_collision_count', 0)),
            max_penetration_m=float(audit.get('max_robot_penetration_m', 0.0)),
            interruption_injected=bool(inj),
            interruption_recovered=(bool(res.passed) if inj else None),
            steps_executed=int(res.steps_executed),
            valid_steps=int(res.steps_executed),
            sim_time_s=round(float(res.sim_time_s), 3),
            nav_distance_m=round(float(total_nav), 3),
            fixed_step_ratio=float(dp.get('fixed_step_ratio', 0.0)),
            handoff_count=int(dp.get('handoff_count', 0)),
            wall_time_s=round(time.monotonic() - t0, 2),
            primary_failure_mode=pf,
            failure_modes=af,
            failure_detail=det,
            checks=dict(rep.get('checks', {})),
        )
    finally:
        env.close()


def main() -> None:
    ap = argparse.ArgumentParser(description='Unified ScienceGym-100 Benchmark Runner')
    ap.add_argument('--aggregate', nargs='+', help='Aggregate JSONL file(s)/globs into Leaderboard and exit')
    ap.add_argument('--md-out', type=Path, help='Write Markdown leaderboard here')
    ap.add_argument('--json-out', type=Path, help='Write aggregated JSON summary here')

    ap.add_argument(
        '--agent',
        choices=['oracle', 'zeroshot_plan', 'react_skill', 'react_vlm', 'zeroshot_vla', 'stage_vla', 'hierarchical_vlm_vla'],
        default='oracle',
    )
    ap.add_argument('--agent-name', default=None, help='Display name in leaderboard (defaults to --model or --vla-type)')
    ap.add_argument('--split', default='stratified_20', choices=['full_102', 'stratified_20', 'stratified_10', 'wetlab_20'])
    ap.add_argument('--modes', nargs='+', default=['all_mobile', 'hybrid_workcell'])
    ap.add_argument('--embodiment', default='wheeled_humanoid')
    ap.add_argument('--backend', default='mujoco', choices=['mujoco', 'kinematic'])
    ap.add_argument('--perturbation', default='none', choices=['none', 'calibration_expiry', 'open_lid'])
    ap.add_argument('--limit', type=int, default=0, help='Optional limit on number of papers (0 = all in split)')
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--output', type=Path, required=False, help='Resumable output JSONL path')

    # LLM / VLM endpoint options
    ap.add_argument('--base-url', default='http://127.0.0.1:8001/v1')
    ap.add_argument('--model', default='Qwen3.5-9B')
    ap.add_argument('--api-key', default='EMPTY')
    ap.add_argument('--reasoning-effort', default=None, choices=['off', 'low', 'medium', 'high'])
    ap.add_argument('--max-turns', type=int, default=22)
    ap.add_argument('--max-steps', type=int, default=240)
    ap.add_argument('--timeout-s', type=float, default=180.0)

    # VLA endpoint options
    ap.add_argument('--vla-type', choices=['pi05', 'openvla'], default='pi05')
    ap.add_argument('--vla-host', default='127.0.0.1')
    ap.add_argument('--vla-port', type=int, default=8000)
    ap.add_argument('--replan-steps', type=int, default=5)

    args = ap.parse_args()

    if args.aggregate:
        paths: list[Path] = []
        for pat in args.aggregate:
            matched = glob.glob(pat)
            paths.extend(Path(m) for m in (matched or [pat]))
        recs = load_jsonl_results(paths)
        agg = aggregate_leaderboard(recs)
        md = render_leaderboard_markdown(agg)
        print(md)
        if args.md_out:
            args.md_out.parent.mkdir(parents=True, exist_ok=True)
            args.md_out.write_text(md, encoding='utf-8')
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps(agg, indent=2), encoding='utf-8')
        return

    assert args.output is not None, '--output is required when running evaluations'
    args.output.parent.mkdir(parents=True, exist_ok=True)

    papers = get_benchmark_split(args.split)
    if args.limit > 0:
        papers = papers[:args.limit]

    agent_name = args.agent_name or (
        'Oracle' if args.agent == 'oracle' else (
            args.vla_type if args.agent in ('zeroshot_vla', 'stage_vla') else args.model
        )
    )

    # Resume support: skip already-recorded (paper_id, deployment_mode, agent_name, agent_kind, perturbation_mode)
    done_keys: set[tuple[str, str, str, str, str]] = set()
    if args.output.exists():
        for line in args.output.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            done_keys.add((r['paper_id'], r['deployment_mode'], r['agent_name'], r['agent_kind'], r.get('perturbation_mode', 'none')))

    jobs = [
        (p['paper_id'], mode)
        for p in papers
        for mode in args.modes
        if (p['paper_id'], mode, agent_name, args.agent, args.perturbation) not in done_keys
    ]
    print(f'[ScienceGym-100 Eval] agent={agent_name} ({args.agent}) split={args.split} pert={args.perturbation} '
          f'pending={len(jobs)} (skipped {len(papers)*len(args.modes) - len(jobs)} resumed)', flush=True)

    write_lock = threading.Lock()
    completed_cnt = 0
    passed_cnt = 0
    t_all = time.monotonic()

    def _run_job(job: tuple[str, str]) -> BenchmarkEpisodeResult:
        pid, mode = job
        if args.agent == 'oracle':
            return _eval_oracle_one(pid, mode, args.embodiment, args.backend, args.perturbation)
        if args.agent in ('zeroshot_plan', 'react_skill', 'react_vlm'):
            client = OpenAICompatClient(OpenAIEndpointConfig(
                base_url=args.base_url,
                model=args.model,
                api_key=args.api_key,
                reasoning_effort=args.reasoning_effort,
                timeout_s=args.timeout_s,
            ))
            return evaluate_skill_agent_episode(
                paper_id=pid,
                deployment_mode=mode,
                agent_name=agent_name,
                agent_kind=args.agent,
                client=client,
                embodiment=args.embodiment,
                backend=args.backend,
                perturbation_mode=args.perturbation,
                max_turns=args.max_turns,
                max_steps=args.max_steps,
            )
        # VLA / Hierarchical VLM+VLA path
        if args.vla_type == 'pi05':
            vc: Any = OpenPIClient(host=args.vla_host, port=args.vla_port)
        else:
            vc = OpenVLAClient(host=args.vla_host, port=args.vla_port)
        try:
            if args.agent == 'hierarchical_vlm_vla':
                vlm_cli = OpenAICompatClient(OpenAIEndpointConfig(
                    base_url=args.base_url,
                    model=args.model,
                    api_key=args.api_key,
                    reasoning_effort=args.reasoning_effort,
                    timeout_s=args.timeout_s,
                ))
                return evaluate_hierarchical_vlm_vla_episode(
                    paper_id=pid,
                    deployment_mode=mode,
                    agent_name=agent_name,
                    vlm_client=vlm_cli,
                    vla_client=vc,
                    embodiment=args.embodiment,
                    replan_steps=args.replan_steps,
                    max_turns=args.max_turns,
                    max_steps=args.max_steps,
                )
            return evaluate_vla_episode(
                paper_id=pid,
                deployment_mode=mode,
                policy_name=agent_name,
                agent_kind=args.agent,
                vla_client=vc,
                embodiment=args.embodiment,
                replan_steps=args.replan_steps,
            )
        finally:
            vc.close()

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(_run_job, j): j for j in jobs}
        for fut in as_completed(futs):
            pid, mode = futs[fut]
            try:
                res = fut.result()
            except Exception as exc:
                res = BenchmarkEpisodeResult(
                    paper_id=pid,
                    discipline='unknown',
                    journal='',
                    year=2026,
                    deployment_mode=mode,
                    embodiment=args.embodiment,
                    backend=args.backend,
                    agent_name=agent_name,
                    agent_kind=args.agent,
                    perturbation_mode=args.perturbation,
                    passed=False,
                    primary_failure_mode='F6_FORMAT_OR_LOWLEVEL_CONTROL',
                    failure_modes=['F6_FORMAT_OR_LOWLEVEL_CONTROL'],
                    failure_detail=f'RUNNER_EXCEPTION: {exc}',
                )
            with write_lock:
                with args.output.open('a', encoding='utf-8') as fh:
                    fh.write(json.dumps(res.to_dict(), ensure_ascii=True) + '\n')
                completed_cnt += 1
                if res.passed:
                    passed_cnt += 1
                print(
                    f'  [{completed_cnt:3d}/{len(jobs):3d}] {pid:38s} | {mode:15s} | '
                    f'pass={str(res.passed):5s} | op={res.completed_ops}/{res.total_ops} | '
                    f'steps={res.steps_executed:3d} | col={res.collision_count} | '
                    f'fail={res.primary_failure_mode} | {res.wall_time_s:.1f}s',
                    flush=True,
                )

    recs = load_jsonl_results([args.output])
    agg = aggregate_leaderboard(recs)
    print(f'\n[DONE] {completed_cnt} episodes finished in {time.monotonic() - t_all:.1f}s '
          f'(new_pass={passed_cnt}/{max(1, completed_cnt)}). Summary:')
    print(render_leaderboard_markdown(agg))
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(render_leaderboard_markdown(agg), encoding='utf-8')
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(agg, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
