#!/usr/bin/env python3
"""Run cross-paper, cross-embodiment, dual-backend (MuJoCo + Isaac Sim) verification matrix."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym import compile_paper, list_available_papers, make_env
from sciencegym.backends.isaacsim_backend import build_heterogeneous_parallel_usda
from sciencegym.embodiments import create_embodiment
from sciencegym.env.oracle_solver import run_oracle

SHOWCASE_PAPERS = [
    ('cooling', 'FULL_PAPER_ALL_11_BRANCHES'),
    ('microplate_workflow', 'PLATE_P01_CYCLE'),
    ('wetting', 'MAIN_PROTOCOL'),
    ('lockable_origami', 'MAIN_PROTOCOL'),
    ('solar_water', 'MAIN_PROTOCOL'),
]

EMBODIMENTS = [
    ('fixed_arm', 'compact'),
    ('fixed_arm', 'standard'),
    ('mobile_manipulator', 'standard'),
    ('wheeled_humanoid', 'standard'),
    ('legged_humanoid', 'standard'),
]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['kinematic', 'mujoco', 'isaacsim'], default='mujoco')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--render-videos', action='store_true')
    p.add_argument('--all-papers', action='store_true', help='Verify all 45 compiled papers on wheeled_humanoid')
    args = p.parse_args()

    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if args.render_videos:
        (out / 'media').mkdir(exist_ok=True)

    if args.all_papers:
        started = time.monotonic()
        papers = list_available_papers()
        rows = []
        usd_pairs = []
        total_branches = 0
        for pid in papers:
            t0 = time.monotonic()
            env = make_env(pid, backend=args.backend, embodiment='wheeled_humanoid', bench_layout='standard')
            res, _ = run_oracle(env)
            n_br = len(env.spec.branches)
            total_branches += n_br
            row = {
                'paper_id': pid,
                'branch_id': env.branch.branch_id,
                'compiled_branches': n_br,
                'primary_specimen': env.spec.specimens[0].specimen_id,
                'passed': res.passed,
                'failure_reason': res.failure_reason,
                'ops_completed': len(res.report['completed_operations']),
                'steps': res.steps_executed,
                'sim_time_s': round(res.sim_time_s, 2),
                'wall_s': round(time.monotonic() - t0, 3),
                'physics_audit_passed': res.report['runtime_physics_audit']['passed'],
                'engine_version': res.report['runtime_physics_audit']['engine_version'],
            }
            rows.append(row)
            if args.backend == 'isaacsim':
                usd_pairs.append((env.scene_ir, create_embodiment('wheeled_humanoid')))
            env.close()
        if usd_pairs:
            (out / f'heterogeneous_parallel_{len(usd_pairs)}papers.usda').write_text(
                build_heterogeneous_parallel_usda(usd_pairs), encoding='utf-8'
            )
        summary = {
            'mode': 'all_papers',
            'backend': args.backend,
            'total_papers': len(rows),
            'pass_count': sum(1 for r in rows if r['passed']),
            'audit_pass_count': sum(1 for r in rows if r['physics_audit_passed']),
            'total_compiled_branches': total_branches,
            'total_wall_s': round(time.monotonic() - started, 2),
            'failures': [r for r in rows if not r['passed']],
            'results': rows,
        }
        (out / f'all_45_papers_{args.backend}.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
        print(
            f'ALL_PAPERS ({args.backend}): pass={summary["pass_count"]}/{summary["total_papers"]}, '
            f'audit={summary["audit_pass_count"]}/{summary["total_papers"]}, '
            f'branches={total_branches}, wall={summary["total_wall_s"]}s',
            flush=True,
        )
        raise SystemExit(0 if summary['pass_count'] == summary['total_papers'] else 1)

    results = []
    started = time.monotonic()
    usd_pairs = []

    for paper_id, branch_id in SHOWCASE_PAPERS:
        for emb_id, layout in EMBODIMENTS:
            t0 = time.monotonic()
            capture = bool(
                args.render_videos
                and args.backend == 'mujoco'
                and paper_id in {'cooling', 'microplate_workflow'}
                and not (emb_id == 'fixed_arm' and layout == 'standard')
            )
            env = make_env(
                paper_id,
                branch_id=branch_id,
                backend=args.backend,
                embodiment=emb_id,
                bench_layout=layout,
                render_rgb=False,
            )
            res, frames = run_oracle(env, record_frames=capture)
            wall_s = time.monotonic() - t0
            row = {
                'paper_id': paper_id,
                'branch_id': branch_id,
                'backend': args.backend,
                'embodiment': emb_id,
                'bench_layout': layout,
                'passed': res.passed,
                'failure_reason': res.failure_reason,
                'steps': res.steps_executed,
                'sim_time_s': round(res.sim_time_s, 2),
                'wall_s': round(wall_s, 3),
                'physics_audit_passed': res.report['runtime_physics_audit']['passed'],
                'engine_version': res.report['runtime_physics_audit']['engine_version'],
                'ops_completed': len(res.report['completed_operations']),
                'frames_captured': len(frames),
            }
            if capture and frames:
                import imageio.v2 as imageio

                gif_path = out / 'media' / f'{paper_id}_{emb_id}_{layout}.gif'
                imageio.mimsave(gif_path, frames, fps=6)
                png_path = out / 'media' / f'{paper_id}_{emb_id}_{layout}_mid.png'
                imageio.imwrite(png_path, frames[len(frames) // 2])
                row['gif'] = str(gif_path.name)
                row['keyframe'] = str(png_path.name)
            env.close()
            results.append(row)
            status = 'PASS' if row['passed'] else 'FAIL(expected)' if (emb_id == 'fixed_arm' and layout == 'standard') else 'FAIL'
            print(
                f'[{status:14s}] {paper_id:20s} | {emb_id:18s} ({layout:8s}) | '
                f'ops={row["ops_completed"]:2d} steps={row["steps"]:3d} sim={row["sim_time_s"]:6.1f}s '
                f'wall={row["wall_s"]:5.2f}s audit={row["physics_audit_passed"]}',
                flush=True,
            )
        if args.backend == 'isaacsim':
            spec, scene = compile_paper(paper_id, bench_layout='standard')
            usd_pairs.append((scene, create_embodiment('wheeled_humanoid')))

    if usd_pairs:
        (out / 'heterogeneous_parallel_5papers.usda').write_text(
            build_heterogeneous_parallel_usda(usd_pairs), encoding='utf-8'
        )

    def _is_expected_morphology_reject(r: dict) -> bool:
        if r['embodiment'] == 'fixed_arm' and r['bench_layout'] == 'standard':
            return True
        if r['paper_id'] == 'cooling' and r['embodiment'] in {'fixed_arm', 'mobile_manipulator'} and '1 arm(s)' in str(r['failure_reason'] or ''):
            return True
        return False

    summary = {
        'backend': args.backend,
        'total_cases': len(results),
        'total_wall_s': round(time.monotonic() - started, 2),
        'pass_count': sum(1 for r in results if r['passed']),
        'expected_fixed_arm_multi_bench_rejects': sum(
            1 for r in results if (not r['passed']) and r['embodiment'] == 'fixed_arm' and r['bench_layout'] == 'standard'
        ),
        'expected_single_arm_bimanual_rejects': sum(
            1 for r in results if (not r['passed']) and r['paper_id'] == 'cooling' and r['embodiment'] in {'fixed_arm', 'mobile_manipulator'} and '1 arm(s)' in str(r['failure_reason'] or '')
        ),
        'unexpected_failures': [
            r for r in results if (not r['passed']) and not _is_expected_morphology_reject(r)
        ],
        'results': results,
    }
    (out / f'benchmark_matrix_{args.backend}.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(f'\nSUMMARY ({args.backend}): pass={summary["pass_count"]}/{summary["total_cases"]}, '
          f'mobility_rejects={summary["expected_fixed_arm_multi_bench_rejects"]}, '
          f'bimanual_rejects={summary["expected_single_arm_bimanual_rejects"]}, '
          f'unexpected_failures={len(summary["unexpected_failures"])}, wall={summary["total_wall_s"]}s')
    raise SystemExit(0 if not summary['unexpected_failures'] else 1)


if __name__ == '__main__':
    main()
