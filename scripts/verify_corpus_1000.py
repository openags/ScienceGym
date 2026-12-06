#!/usr/bin/env python3
"""Parallel full-scale verification of all 1,000 ScienceGym papers on MuJoCo & Isaac Sim OpenUSD.

Also renders a 10-discipline x 4-embodiment HD (480x360) visual showcase gallery featuring all
upgraded 33 modular laboratory instruments, 14 labware shapes, and 4 articulated robot morphologies.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym import compile_paper, list_available_papers, list_papers_by_discipline, make_env
from sciencegym.backends.isaacsim_backend import build_heterogeneous_parallel_usda
from sciencegym.embodiments import create_embodiment
from sciencegym.env.oracle_solver import run_oracle


def _verify_one(args: tuple[str, str, str]) -> dict[str, Any]:
    paper_id, backend, embodiment = args
    env = make_env(paper_id, backend=backend, embodiment=embodiment, bench_layout='standard')
    try:
        res, _ = run_oracle(env)
        audit = res.report.get('runtime_physics_audit', {})
        return {
            'paper_id': paper_id,
            'domain': env.spec.domain,
            'doi': env.spec.doi,
            'passed': bool(res.passed),
            'audit_passed': bool(audit.get('passed', False)),
            'branches': len(env.spec.branches),
            'ops': len(env.spec.operations),
            'devices': len(env.spec.device_types),
            'steps': res.steps_executed,
            'sim_time_s': round(res.sim_time_s, 2),
            'failure_reason': res.failure_reason,
        }
    finally:
        env.close()


def render_10_discipline_showcase(output_dir: Path) -> list[dict[str, Any]]:
    import imageio.v2 as imageio

    media_dir = output_dir / 'showcase_10_disciplines'
    media_dir.mkdir(parents=True, exist_ok=True)
    by_disc = list_papers_by_discipline()
    # Select 10 showcase papers covering all 10 OA disciplines across all 4 robot morphologies
    target_discs = [
        'materials_energy',
        'chemistry_catalysis',
        'photonics_optics',
        'biology_assays',
        'microscopy_metrology',
        'mechanical_metamaterials',
        'electronics_devices',
        'soft_matter_microfluidics',
        'acoustics_thermal_cryo',
        'analytical_environmental',
    ]
    emb_cycle = ['fixed_arm', 'mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid']
    gallery: list[dict[str, Any]] = []

    for idx, disc in enumerate(target_discs):
        cands = [p for p in by_disc.get(disc, []) if p.startswith('oa_')]
        if not cands:
            cands = by_disc.get(disc, [])
        if not cands:
            continue
        pid = cands[0]
        emb = emb_cycle[idx % len(emb_cycle)]
        layout = 'compact' if emb == 'fixed_arm' else 'standard'
        env = make_env(pid, backend='mujoco', embodiment=emb, bench_layout=layout,
                       backend_kwargs={'render_width': 480, 'render_height': 360})
        res, frames = run_oracle(env, record_frames=True, frame_camera='overview_cam')
        if frames:
            step = max(1, len(frames) // 28)
            sampled = frames[::step]
            if frames[-1] is not sampled[-1]:
                sampled.append(frames[-1])
            gif_p = media_dir / f'{idx + 1:02d}_{disc}_{emb}.gif'
            png_p = media_dir / f'{idx + 1:02d}_{disc}_{emb}.png'
            imageio.mimsave(gif_p, sampled, fps=6)
            imageio.imwrite(png_p, sampled[len(sampled) // 2])
        gallery.append({
            'index': idx + 1,
            'discipline': disc,
            'paper_id': pid,
            'doi': env.spec.doi,
            'title': env.spec.title,
            'embodiment': emb,
            'bench_layout': layout,
            'passed': res.passed,
            'devices': sorted(env.spec.device_types.values()),
            'gif': f'{idx + 1:02d}_{disc}_{emb}.gif',
            'png': f'{idx + 1:02d}_{disc}_{emb}.png',
        })
        env.close()
        print(f'  [SHOWCASE {idx + 1:02d}/10] {disc:25s} | {emb:18s} | {pid} | pass={res.passed}', flush=True)
    return gallery


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend', choices=['mujoco', 'isaacsim', 'kinematic'], required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--workers', type=int, default=min(12, os.cpu_count() or 4))
    p.add_argument('--render-showcase', action='store_true')
    p.add_argument('--export-parallel-usd', action='store_true')
    args = p.parse_args()

    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    papers = list_available_papers()
    # Rotate across all 3 mobile/humanoid morphologies across the 1,000 papers for true heterogeneous stress testing!
    embs = ['mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid']
    jobs = [(pid, args.backend, embs[i % len(embs)]) for i, pid in enumerate(papers)]

    t0 = time.monotonic()
    rows: list[dict[str, Any]] = []
    if args.workers <= 1:
        for job in jobs:
            rows.append(_verify_one(job))
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as ex:
            for row in ex.map(_verify_one, jobs, chunksize=10):
                rows.append(row)
    wall = time.monotonic() - t0

    passed = sum(1 for r in rows if r['passed'])
    audited = sum(1 for r in rows if r['audit_passed'])
    total_branches = sum(r['branches'] for r in rows)
    total_ops = sum(r['ops'] for r in rows)
    failed_rows = [r for r in rows if not r['passed'] or not r['audit_passed']]

    summary: dict[str, Any] = {
        'backend': args.backend,
        'total_papers': len(rows),
        'passed_papers': passed,
        'audit_passed_papers': audited,
        'total_branches': total_branches,
        'total_operations': total_ops,
        'workers': args.workers,
        'wall_seconds': round(wall, 2),
        'throughput_papers_per_sec': round(len(rows) / max(0.01, wall), 2),
        'failures': failed_rows[:20],
    }

    if args.export_parallel_usd:
        # Export a 100-paper heterogeneous parallel OpenUSD stage (10 disciplines x 10 papers x 4 morphologies)
        by_disc = list_papers_by_discipline()
        emb_4 = ['fixed_arm', 'mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid']
        pairs = []
        for d_idx, (_, pids) in enumerate(sorted(by_disc.items())):
            for p_idx, pid in enumerate(pids[:10]):
                emb_id = emb_4[(d_idx + p_idx) % 4]
                _, sc = compile_paper(pid, bench_layout='compact' if emb_id == 'fixed_arm' else 'standard')
                pairs.append((sc, create_embodiment(emb_id)))
                if len(pairs) >= 100:
                    break
            if len(pairs) >= 100:
                break
        usd_text = build_heterogeneous_parallel_usda(pairs)
        usd_path = out / 'heterogeneous_parallel_100papers.usda'
        usd_path.write_text(usd_text, encoding='utf-8')
        summary['parallel_usd_envs'] = len(pairs)
        summary['parallel_usd_file'] = usd_path.name

    if args.render_showcase and args.backend == 'mujoco':
        summary['showcase_gallery'] = render_10_discipline_showcase(out)

    (out / f'verify_1000_{args.backend}.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(
        f'CORPUS_1000 ({args.backend}): pass={passed}/{len(rows)} audit={audited}/{len(rows)} '
        f'branches={total_branches} ops={total_ops} wall={wall:.2f}s ({summary["throughput_papers_per_sec"]} papers/s)',
        flush=True,
    )
    if failed_rows:
        print('FAILURES:', json.dumps(failed_rows[:5], indent=2), flush=True)
        sys.exit(1)


if __name__ == '__main__':
    main()
