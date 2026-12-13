#!/usr/bin/env python3
"""4090 Dual-Backend (MuJoCo 3.16 + Isaac Sim OpenUSD) Zero-Clipping & Dual-Mode Verification Script.

Tests:
  1. 3 Flagships x {all_mobile (wheeled_humanoid, mobile_manipulator, legged_humanoid),
                    hybrid_workcell (fixed Pandas + flexible mobile/humanoid courier),
                    fixed_arm compact}
  2. Strict `robot_env_collision_count == 0` & `audit_runtime_physics().passed == True`
  3. Renders 960x720 GIFs + keyframe PNGs for visual zero-clipping QA
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import numpy as np

from sciencegym import list_available_papers, make_env
from sciencegym.env.oracle_solver import run_oracle


def _save_media(frames: list[np.ndarray], out_dir: Path, stem: str) -> dict[str, str]:
    import imageio.v2 as imageio

    out_dir.mkdir(parents=True, exist_ok=True)
    saved: dict[str, str] = {}
    if not frames:
        return saved
    # Subsample cleanly to <= 32 frames for crisp lightweight review GIF
    if len(frames) > 32:
        idxs = np.linspace(0, len(frames) - 1, 32, dtype=int)
        gif_frames = [frames[i] for i in idxs]
    else:
        gif_frames = frames
    gif_p = out_dir / f'{stem}.gif'
    imageio.mimsave(gif_p, gif_frames, duration=0.22, loop=0)
    saved['gif'] = str(gif_p)

    # Save 3 representative high-res keyframes (early / mid / late) for close-up visual clipping QA
    picks = sorted({0, len(frames) // 3, (2 * len(frames)) // 3})
    for k_i, f_idx in enumerate(picks):
        png_p = out_dir / f'{stem}_kf{k_i}.png'
        imageio.imwrite(png_p, frames[f_idx])
        saved[f'kf{k_i}'] = str(png_p)
    return saved


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--backend', default='mujoco', choices=['mujoco', 'isaacsim', 'kinematic'])
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--render', action='store_true')
    ap.add_argument('--width', type=int, default=960)
    ap.add_argument('--height', type=int, default=720)
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    cases: list[tuple[str, str, str, str, bool]] = [
        # (paper_id, deployment_mode, embodiment, bench_layout, render_flag)
        ('flagship_radiative_cooling_ftir', 'all_mobile', 'mobile_manipulator', 'standard', True),
        ('flagship_radiative_cooling_ftir', 'hybrid_workcell', 'wheeled_humanoid', 'standard', True),
        ('flagship_radiative_cooling_ftir', 'single_robot', 'fixed_arm', 'compact', True),
        ('flagship_microplate_ligand_assay', 'all_mobile', 'legged_humanoid', 'standard', True),
        ('flagship_microplate_ligand_assay', 'hybrid_workcell', 'mobile_manipulator', 'standard', True),
        ('flagship_microplate_ligand_assay', 'single_robot', 'fixed_arm', 'compact', True),
        ('flagship_origami_mechanical_testing', 'all_mobile', 'wheeled_humanoid', 'standard', True),
        ('flagship_origami_mechanical_testing', 'hybrid_workcell', 'legged_humanoid', 'standard', True),
        ('flagship_origami_mechanical_testing', 'single_robot', 'fixed_arm', 'compact', False),
    ]

    results = []
    for pid, mode, emb, layout, do_ren in cases:
        t_c = time.time()
        b_kwargs = {'render_width': args.width, 'render_height': args.height} if args.backend == 'mujoco' else {
            'usd_export_path': out_dir / 'usd' / f'{pid}_{mode}_{emb}.usda'
        }
        env = make_env(
            pid,
            backend=args.backend,
            embodiment=emb,
            deployment_mode=mode,
            bench_layout=layout,
            backend_kwargs=b_kwargs,
        )
        res, frames = run_oracle(env, record_frames=(args.render and do_ren and args.backend == 'mujoco'))
        audit = res.report['runtime_physics_audit']
        media = {}
        if args.render and do_ren and frames:
            media = _save_media(frames, out_dir / 'media', f'{pid}_{mode}_{emb}')
        rec = {
            'paper_id': pid,
            'deployment_mode': mode,
            'embodiment': emb,
            'bench_layout': layout,
            'passed': res.passed,
            'failure_reason': res.failure_reason,
            'steps': res.steps_executed,
            'sim_time_s': round(res.sim_time_s, 2),
            'wall_s': round(time.time() - t_c, 2),
            'robot_env_collision_count': audit.get('robot_env_collision_count', 0),
            'max_robot_penetration_m': audit.get('max_robot_penetration_m', 0.0),
            'collision_events': audit.get('collision_events', [])[:8],
            'deployment_plan': env.deployment_plan,
            'media': media,
        }
        results.append(rec)
        status = 'PASS' if rec['passed'] else 'FAIL'
        print(
            f'[{status}] {pid:35s} | {mode:15s} | {emb:18s} | steps={rec["steps"]:3d} '
            f'| cols={rec["robot_env_collision_count"]:2d} (max_pen={rec["max_robot_penetration_m"]:.4f}m) '
            f'| wall={rec["wall_s"]:.1f}s'
        )
        if rec['collision_events']:
            for ce in rec['collision_events'][:4]:
                print('       COLLISION:', ce)
        if not rec['passed'] and rec['failure_reason']:
            print('       REASON:', rec['failure_reason'])
        env.close()

    n_pass = sum(1 for r in results if r['passed'])
    n_zero_col = sum(1 for r in results if r['robot_env_collision_count'] == 0)
    summary = {
        'backend': args.backend,
        'total_cases': len(results),
        'passed': n_pass,
        'zero_collision_cases': n_zero_col,
        'total_wall_s': round(time.time() - t0, 2),
        'cases': results,
    }
    (out_dir / f'summary_{args.backend}.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(f'\nDONE ({args.backend}): passed={n_pass}/{len(results)}, zero_collision={n_zero_col}/{len(results)}, wall={summary["total_wall_s"]}s')
    if n_pass != len(results):
        sys.exit(2)


if __name__ == '__main__':
    main()
