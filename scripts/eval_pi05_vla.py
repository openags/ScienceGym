#!/usr/bin/env python3
"""Evaluate Physical Intelligence pi0.5 (via live openpi WebSocket server) on ScienceGym.

Runs closed-loop visual-motor evaluation across 8 representative laboratory manipulation
tasks spanning 5 papers and all 4 heterogeneous robot morphologies in real MuJoCo 3.16,
comparing:
  1. Pure zero-shot pi0.5 (fixed_arm compact tabletop vs multi-bench mobile/wheeled/legged)
  2. Hierarchical pi0.5 (station navigation + stage-grounded language prompt -> pi0.5 control)

Outputs complete quantitative metrics JSON + side-by-side (exterior | wrist) rollout GIFs.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import time
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym import make_env
from sciencegym.env.vla_wrapper import ScienceGymVLAWrapper, VLATaskSpec
from sciencegym.protocol.openpi_client import OpenPIClient

VLA_BENCHMARK_TASKS: list[VLATaskSpec] = [
    VLATaskSpec(
        task_id='T01_cooling_ftir_open_lid',
        paper_id='cooling',
        branch_id='OPT_HEMISPHERICAL',
        prompt='open the FTIR spectrometer cover lid',
        task_kind='open_lid',
        target_device_id='ftir',
        station_id='ws_optical',
        max_steps=45,
    ),
    VLATaskSpec(
        task_id='T02_cooling_ftir_mount_ref',
        paper_id='cooling',
        branch_id='OPT_HEMISPHERICAL',
        prompt='pick up the gold reference standard and place it onto the FTIR spectrometer',
        task_kind='pick_and_place',
        target_object_id='gold_ref',
        target_device_id='ftir',
        station_id='ws_optical',
        max_steps=55,
    ),
    VLATaskSpec(
        task_id='T03_cooling_ftir_press_bg',
        paper_id='cooling',
        branch_id='OPT_HEMISPHERICAL',
        prompt='press the BACKGROUND button on the FTIR spectrometer console',
        task_kind='press_button',
        target_device_id='ftir',
        target_button='BACKGROUND',
        station_id='ws_optical',
        max_steps=45,
    ),
    VLATaskSpec(
        task_id='T04_microplate_mount_doser',
        paper_id='microplate_workflow',
        branch_id='PLATE_P01_CYCLE',
        prompt='pick up assay microplate P01 and place it onto the pipetting station',
        task_kind='pick_and_place',
        target_object_id='plate_p01',
        target_device_id='doser',
        station_id='ws_prep',
        max_steps=55,
    ),
    VLATaskSpec(
        task_id='T05_microplate_open_incubator',
        paper_id='microplate_workflow',
        branch_id='PLATE_P01_CYCLE',
        prompt='open the incubator door for microplate culture',
        task_kind='open_lid',
        target_device_id='incubator_1',
        station_id='ws_culture',
        max_steps=45,
    ),
    VLATaskSpec(
        task_id='T06_wetting_stage_sample',
        paper_id='wetting',
        branch_id='MAIN_PROTOCOL',
        prompt='pick up the wetting specimen and place it on the laboratory station',
        task_kind='pick_and_place',
        target_object_id=None,  # resolved dynamically to paper's primary specimen
        target_device_id=None,  # resolved dynamically to paper's first instrument
        station_id='ws_prep',
        max_steps=55,
    ),
    VLATaskSpec(
        task_id='T07_origami_mount_tester',
        paper_id='lockable_origami',
        branch_id='MAIN_PROTOCOL',
        prompt='pick up the origami specimen and place it on the mechanical testing frame',
        task_kind='pick_and_place',
        target_object_id=None,
        target_device_id=None,
        station_id='ws_prep',
        max_steps=55,
    ),
    VLATaskSpec(
        task_id='T08_cooling_long_horizon_ftir',
        paper_id='cooling',
        branch_id='OPT_HEMISPHERICAL',
        prompt='open the FTIR cover, mount gold reference, close cover, run background, then measure white witness sample',
        task_kind='long_horizon_ftir',
        target_object_id='gold_ref',
        target_device_id='ftir',
        station_id='ws_optical',
        max_steps=60,
    ),
]


def run_episode(
    client: OpenPIClient,
    task: VLATaskSpec,
    *,
    embodiment: str,
    bench_layout: str,
    mode: str,
    policy_name: str,
    replan_steps: int = 5,
    record_gif_path: Path | None = None,
) -> dict:
    env = make_env(
        task.paper_id,
        branch_id=task.branch_id,
        backend='mujoco',
        embodiment=embodiment,
        bench_layout=bench_layout,
        render_rgb=False,
        backend_kwargs={'render_width': 256, 'render_height': 256},
    )
    # Resolve dynamic specimen/device IDs if omitted
    resolved_task = VLATaskSpec(**task.__dict__)
    if resolved_task.target_object_id is None:
        resolved_task.target_object_id = env.spec.specimens[0].specimen_id
    if resolved_task.target_device_id is None:
        non_prep = [d for d in env.spec.device_types if d != 'prep_bench']
        resolved_task.target_device_id = non_prep[0] if non_prep else next(iter(env.spec.device_types))

    wrapper = ScienceGymVLAWrapper(
        env,
        resolved_task,
        pre_navigate_to_station=(mode == 'hierarchical_vla'),
    )
    obs = wrapper.reset()
    action_queue: collections.deque = collections.deque()
    infer_ms: list[float] = []
    frames: list[np.ndarray] = []
    if record_gif_path is not None:
        frames.append(wrapper.render_composite_frame())

    done = False
    while not done:
        if not action_queue:
            t0 = time.monotonic()
            resp = client.infer(obs)
            infer_ms.append((time.monotonic() - t0) * 1000.0)
            chunk = np.asarray(resp['actions'], dtype=float)
            for row in chunk[:replan_steps]:
                action_queue.append(row)
        act = action_queue.popleft()
        obs, done, _ = wrapper.step_vla(act)
        if record_gif_path is not None and (wrapper.step_idx % 2 == 0 or done):
            frames.append(wrapper.render_composite_frame())

    metrics = wrapper.summarize(policy_name=policy_name, mode=mode, infer_ms_list=infer_ms).to_dict()
    if record_gif_path is not None and frames:
        import imageio.v2 as imageio

        record_gif_path.parent.mkdir(parents=True, exist_ok=True)
        imageio.mimsave(record_gif_path, frames, fps=6)
        imageio.imwrite(record_gif_path.with_suffix('.png'), frames[len(frames) // 2])
        metrics['gif'] = record_gif_path.name
        metrics['keyframe'] = record_gif_path.with_suffix('.png').name

    env.close()
    return metrics


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=8000)
    p.add_argument('--policy-name', default='pi05_libero')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--replan-steps', type=int, default=5)
    args = p.parse_args()

    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    client = OpenPIClient(host=args.host, port=args.port)
    print(f'[CONNECTED] {args.policy_name} at ws://{args.host}:{args.port} meta={client.server_metadata}', flush=True)

    # Suite A: All 8 tasks on fixed_arm (compact tabletop — closest to pi05_libero training domain)
    # Suite B: Cross-embodiment transfer on T01 + T02 + T04 across mobile_manipulator, wheeled_humanoid, legged_humanoid
    #          in BOTH zeroshot_vla (no nav) AND hierarchical_vla (station nav + pi0.5)!
    schedule: list[tuple[VLATaskSpec, str, str, str, bool]] = []
    for t in VLA_BENCHMARK_TASKS:
        schedule.append((t, 'fixed_arm', 'compact', 'zeroshot_vla', t.task_id in {'T01_cooling_ftir_open_lid', 'T02_cooling_ftir_mount_ref', 'T04_microplate_mount_doser'}))

    xfer_tasks = [VLA_BENCHMARK_TASKS[0], VLA_BENCHMARK_TASKS[1], VLA_BENCHMARK_TASKS[3]]
    for emb in ('mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid'):
        for mode in ('zeroshot_vla', 'hierarchical_vla'):
            for t in xfer_tasks:
                rec = (mode == 'hierarchical_vla' and t.task_id == 'T02_cooling_ftir_mount_ref')
                schedule.append((t, emb, 'standard', mode, rec))

    rows = []
    t_all = time.monotonic()
    try:
        for t, emb, layout, mode, rec in schedule:
            gif_p = (out / 'media' / f'{t.task_id}_{emb}_{mode}.gif') if rec else None
            m = run_episode(
                client, t,
                embodiment=emb, bench_layout=layout, mode=mode,
                policy_name=args.policy_name, replan_steps=args.replan_steps,
                record_gif_path=gif_p,
            )
            rows.append(m)
            print(
                f"[{'PASS' if m['success'] else 'FAIL'}] {m['task_id']:30s} | {emb:18s} | {mode:16s} | "
                f"min_d={m['min_dist_to_target_m']:.3f}m grasp={int(m['grasp_acquired'])} "
                f"lid={int(m['lid_actuated'])} btn={int(m['button_pressed'])} "
                f"infer={m['mean_infer_ms']:.1f}ms",
                flush=True,
            )
    finally:
        client.close()

    # Aggregate summary by embodiment & mode
    by_group: dict[str, list[dict]] = {}
    for r in rows:
        key = f"{r['embodiment']}|{r['bench_layout']}|{r['mode']}"
        by_group.setdefault(key, []).append(r)

    group_stats = {}
    for k, grp in sorted(by_group.items()):
        group_stats[k] = {
            'episodes': len(grp),
            'success_count': sum(1 for x in grp if x['success']),
            'success_rate': round(sum(1 for x in grp if x['success']) / len(grp), 4),
            'grasp_count': sum(1 for x in grp if x['grasp_acquired']),
            'lid_count': sum(1 for x in grp if x['lid_actuated']),
            'button_count': sum(1 for x in grp if x['button_pressed']),
            'mean_min_dist_m': round(float(np.mean([x['min_dist_to_target_m'] for x in grp])), 4),
            'mean_infer_ms': round(float(np.mean([x['mean_infer_ms'] for x in grp])), 2),
        }

    report = {
        'policy_name': args.policy_name,
        'server_metadata': client.server_metadata,
        'total_episodes': len(rows),
        'total_successes': sum(1 for r in rows if r['success']),
        'overall_success_rate': round(sum(1 for r in rows if r['success']) / max(1, len(rows)), 4),
        'all_physics_audits_passed': all(r['physics_audit_passed'] for r in rows),
        'wall_seconds': round(time.monotonic() - t_all, 2),
        'group_summary': group_stats,
        'episodes': rows,
    }
    (out / f'vla_eval_{args.policy_name}.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('\nGROUP SUMMARY:', json.dumps(group_stats, indent=2), flush=True)


if __name__ == '__main__':
    main()
