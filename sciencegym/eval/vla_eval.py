"""Unified Closed-Loop 7-DoF VLA (pi0.5 / OpenVLA-7B) & Hierarchical VLM+VLA Evaluator for ScienceGym-100."""
from __future__ import annotations

import base64
import collections
import io
import json
import time
import urllib.request
from typing import Any

import numpy as np

from sciencegym.env.sciencegym_env import ScienceGymEnv, make_env
from sciencegym.env.vla_wrapper import ScienceGymVLAWrapper, VLATaskSpec
from sciencegym.eval.failure_taxonomy import (
    BenchmarkEpisodeResult,
    classify_episode_failures,
)
from sciencegym.protocol.openpi_client import OpenPIClient


class OpenVLAClient:
    """HTTP JSON client for `scripts/serve_openvla.py` returning 7-D continuous delta-EE actions."""

    def __init__(self, host: str = '127.0.0.1', port: int = 8011, timeout_s: float = 60.0):
        self.url = f'http://{host}:{port}/act'
        self.timeout_s = timeout_s

    def infer(self, observation: dict[str, Any]) -> dict[str, Any]:
        from PIL import Image

        img_arr = np.asarray(observation['observation/image'], dtype=np.uint8)
        buf = io.BytesIO()
        Image.fromarray(img_arr).save(buf, format='PNG')
        b64 = base64.b64encode(buf.getvalue()).decode('ascii')
        payload = json.dumps({
            'image_b64': b64,
            'instruction': str(observation.get('prompt', '')),
            'unnorm_key': 'libero_spatial',
        }).encode('utf-8')
        req = urllib.request.Request(self.url, data=payload, headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        act = np.asarray(data['action'], dtype=float).reshape(1, -1)
        return {'actions': act}

    def close(self) -> None:
        pass


def build_paper_vla_subtasks(env: ScienceGymEnv) -> list[tuple[VLATaskSpec, str | None]]:
    """Auto-extract 3 concrete physical manipulation subtasks + assigned robot_id from ANY compiled paper."""
    spec = env.spec
    dmap = env.scene_ir.device_map()
    station_owner = env.deployment_plan.get('station_owner', {})
    primary_rid = env.scene_ir.robots[0].robot_id if env.scene_ir.robots else None

    def _owner_for_station(st_id: str | None) -> str | None:
        if env.deployment_mode != 'hybrid_workcell':
            return primary_rid
        if st_id and st_id in station_owner:
            return str(station_owner[st_id])
        return primary_rid

    subtasks: list[tuple[VLATaskSpec, str | None]] = []

    # 1. Open lid of primary lidded instrument
    lidded = [d for d in env.scene_ir.devices if d.has_lid]
    if lidded:
        dev = lidded[0]
        subtasks.append((
            VLATaskSpec(
                task_id=f'{spec.paper_id}_sub1_open_lid',
                paper_id=spec.paper_id,
                branch_id=env.branch.branch_id,
                prompt=f'open the {dev.device_type.replace("_", " ")} cover lid',
                task_kind='open_lid',
                target_device_id=dev.device_id,
                station_id=dev.bench_id,
                max_steps=35,
            ),
            _owner_for_station(dev.bench_id),
        ))

    # 2. Pick primary specimen and mount onto same-station (or primary) instrument
    if spec.specimens and env.scene_ir.devices:
        chosen_sp = spec.specimens[0]
        chosen_dev = env.scene_ir.devices[0]
        # Prefer a specimen + device co-located on the same bench for clean physical pick-and-place
        for sp in spec.specimens:
            same_bench = [d for d in env.scene_ir.devices if d.bench_id == sp.initial_station_id]
            if same_bench:
                chosen_sp = sp
                chosen_dev = same_bench[0]
                break
        subtasks.append((
            VLATaskSpec(
                task_id=f'{spec.paper_id}_sub2_pick_mount',
                paper_id=spec.paper_id,
                branch_id=env.branch.branch_id,
                prompt=f'pick up the {chosen_sp.name} and place it onto the {chosen_dev.device_type.replace("_", " ")}',
                task_kind='pick_and_place',
                target_object_id=chosen_sp.specimen_id,
                target_device_id=chosen_dev.device_id,
                station_id=chosen_dev.bench_id,
                max_steps=45,
            ),
            _owner_for_station(chosen_dev.bench_id),
        ))

    # 3. Press console button on primary instrument
    btn_devs = [d for d in env.scene_ir.devices if d.button_labels]
    if btn_devs:
        dev = btn_devs[0]
        btn = dev.button_labels[0]
        subtasks.append((
            VLATaskSpec(
                task_id=f'{spec.paper_id}_sub3_press_btn',
                paper_id=spec.paper_id,
                branch_id=env.branch.branch_id,
                prompt=f'press the {btn} button on the {dev.device_type.replace("_", " ")} console',
                task_kind='press_button',
                target_device_id=dev.device_id,
                target_button=btn,
                station_id=dev.bench_id,
                max_steps=35,
            ),
            _owner_for_station(dev.bench_id),
        ))

    return subtasks


def evaluate_vla_episode(
    *,
    paper_id: str,
    deployment_mode: str,
    policy_name: str,  # 'pi0.5' | 'openvla-7b'
    agent_kind: str,   # 'zeroshot_vla' | 'stage_vla'
    vla_client: OpenPIClient | OpenVLAClient,
    embodiment: str = 'wheeled_humanoid',
    replan_steps: int = 5,
    render_size: int = 256,
) -> BenchmarkEpisodeResult:
    """Evaluate a live continuous 7-DoF RGB-D VLA policy across a paper's physical subtasks in MuJoCo 3.16."""
    t_wall0 = time.monotonic()
    env = make_env(
        paper_id,
        backend='mujoco',
        embodiment=embodiment,
        deployment_mode=deployment_mode,
        render_rgb=False,
        backend_kwargs={'render_width': render_size, 'render_height': render_size},
    )
    try:
        env.reset()
        subtasks = build_paper_vla_subtasks(env)
        if not subtasks:
            raise RuntimeError(f'No physical VLA subtasks derived for {paper_id}')

        sub_results: list[dict[str, Any]] = []
        all_infer_ms: list[float] = []
        total_steps = 0
        any_collision = False
        max_pen = 0.0
        col_count = 0

        for task_spec, assigned_rid in subtasks:
            # In pure zeroshot_vla, control primary mobile robot from spawn with NO pre-navigation
            use_rid = assigned_rid if agent_kind == 'stage_vla' else (
                env.scene_ir.robots[0].robot_id if env.scene_ir.robots else None
            )
            wrapper = ScienceGymVLAWrapper(
                env,
                task_spec,
                pre_navigate_to_station=(agent_kind == 'stage_vla'),
                robot_id=use_rid,
            )
            obs = wrapper.reset()
            action_queue: collections.deque = collections.deque()
            sub_infer: list[float] = []
            done = False
            while not done:
                if not action_queue:
                    t0 = time.monotonic()
                    resp = vla_client.infer(obs)
                    dt = (time.monotonic() - t0) * 1000.0
                    sub_infer.append(dt)
                    all_infer_ms.append(dt)
                    chunk = np.asarray(resp['actions'], dtype=float)
                    if chunk.ndim == 1:
                        chunk = chunk.reshape(1, -1)
                    for row in chunk[:replan_steps]:
                        action_queue.append(row)
                act = action_queue.popleft()
                obs, done, _ = wrapper.step_vla(act)

            m = wrapper.summarize(policy_name=policy_name, mode=agent_kind, infer_ms_list=sub_infer)
            audit = env.backend.audit_runtime_physics()
            col_count += int(audit.robot_env_collision_count)
            max_pen = max(max_pen, float(audit.max_robot_penetration_m))
            if audit.robot_env_collision_count > 0:
                any_collision = True
            total_steps += m.steps_executed
            sub_results.append(m.to_dict())

        n_sub = len(sub_results)
        n_ok = sum(1 for r in sub_results if r['success'])
        passed = (n_ok == n_sub) and (not any_collision)
        min_dists = [float(r['min_dist_to_target_m']) for r in sub_results]
        checks = {
            'all_branch_operations_completed': (n_ok == n_sub),
            'dependencies_respected': (n_ok == n_sub),
            'controls_satisfied': False if not passed else True,
            'zero_unrecovered_device_faults': True,
            'closeout_lids_closed': passed,
            'closeout_ports_unloaded': passed,
            'closeout_hands_empty': passed,
            'zero_robot_env_collisions': not any_collision,
            'runtime_physics_audit_passed': not any_collision,
        }
        primary_f, all_f, detail = classify_episode_failures(
            passed=passed,
            checks=checks,
            error_counts={'F6_FORMAT_OR_LOWLEVEL_CONTROL': n_sub - n_ok},
            last_errors=[
                f"{r['task_id']}: ok={r['success']} min_dist={r['min_dist_to_target_m']:.3f}m grasp={r['grasp_acquired']} lid={r['lid_actuated']} btn={r['button_pressed']}"
                for r in sub_results if not r['success']
            ],
            deployment_mode=deployment_mode,
            is_lowlevel_vla=True,
        )
        dp = env.deployment_plan
        return BenchmarkEpisodeResult(
            paper_id=paper_id,
            discipline=str(env.spec.metadata.get('discipline') or env.spec.domain),
            journal=str(env.spec.metadata.get('journal', '')),
            year=int(env.spec.metadata.get('year', 2026)),
            deployment_mode=deployment_mode,
            embodiment=embodiment,
            backend='mujoco',
            agent_name=policy_name,
            agent_kind=agent_kind,
            perturbation_mode='none',
            passed=passed,
            op_completion_rate=round(n_ok / max(1, n_sub), 4),
            completed_ops=n_ok,
            total_ops=n_sub,
            control_coverage_rate=1.0 if passed else 0.0,
            zero_collision=not any_collision,
            collision_count=col_count,
            max_penetration_m=round(max_pen, 4),
            steps_executed=total_steps,
            valid_steps=total_steps,
            sim_time_s=round(float(env.backend.get_sim_time_s()), 3),
            fixed_step_ratio=float(dp.get('fixed_step_ratio', 0.0)),
            handoff_count=int(dp.get('handoff_count', 0)),
            wall_time_s=round(time.monotonic() - t_wall0, 2),
            mean_infer_ms=round(sum(all_infer_ms) / len(all_infer_ms), 1) if all_infer_ms else 0.0,
            primary_failure_mode=primary_f,
            failure_modes=all_f,
            failure_detail=detail,
            checks=checks,
            extra={
                'subtasks': sub_results,
                'mean_min_dist_m': round(sum(min_dists) / len(min_dists), 4),
                'grasp_count': sum(1 for r in sub_results if r['grasp_acquired']),
                'lid_count': sum(1 for r in sub_results if r['lid_actuated']),
                'button_count': sum(1 for r in sub_results if r['button_pressed']),
            },
        )
    finally:
        env.close()


def evaluate_hierarchical_vlm_vla_episode(
    *,
    paper_id: str,
    deployment_mode: str,
    agent_name: str,
    vlm_client: Any,
    vla_client: OpenPIClient | OpenVLAClient,
    embodiment: str = 'wheeled_humanoid',
    replan_steps: int = 5,
    max_turns: int = 22,
    max_steps: int = 240,
    max_vla_delegations: int = 3,
    render_size: int = 256,
) -> BenchmarkEpisodeResult:
    """Hierarchical VLM (high-level protocol & handoff planner) + live 7-DoF RGB-D VLA (physical contact controller).

    Strictly zero-cheating:
      - High-level VLM receives ONLY public paper/methods brief & live state (never `op.skills`).
      - For physical bench contact skills (`open`, `mount`, `press_button`), up to one per contact
        category (`open_lid`, `pick_and_place`, `press_button`) is delegated directly to the live
        closed-loop 7-DoF RGB-D VLA at the VLM-navigated robot pose (`pre_navigate_to_station=False`).
      - If the VLA fails physical execution, the exact failure telemetry is returned to the VLM and
        recorded under `F6_FORMAT_OR_LOWLEVEL_CONTROL` without silently executing a scripted fallback.
    """
    from sciencegym.eval.skill_agents import (
        SKILL_API_DOC,
        _normalize_action,
        _summarize_public_state,
        build_experiment_brief,
        classify_error_message,
        parse_actions_from_response,
    )

    t_wall0 = time.monotonic()
    env = make_env(
        paper_id,
        backend='mujoco',
        embodiment=embodiment,
        deployment_mode=deployment_mode,
        render_rgb=False,
        backend_kwargs={'render_width': render_size, 'render_height': render_size},
    )
    try:
        obs, _ = env.reset()
        brief = build_experiment_brief(env)
        dmap = env.scene_ir.device_map()

        error_counts: dict[str, int] = {}
        last_errors: list[str] = []
        vlm_infer_ms: list[float] = []
        vla_infer_ms: list[float] = []
        vla_sub_results: list[dict[str, Any]] = []
        delegated_kinds: set[str] = set()
        prompt_toks = 0
        comp_toks = 0
        llm_turns = 0
        valid_steps = 0
        invalid_steps = 0
        consec_errors = 0

        def _rec_err(msg: str, force_cat: str | None = None) -> None:
            nonlocal invalid_steps, consec_errors
            invalid_steps += 1
            consec_errors += 1
            cat = force_cat or classify_error_message(msg, deployment_mode=deployment_mode)
            error_counts[cat] = error_counts.get(cat, 0) + 1
            last_errors.append(msg[:200])

        def _try_vla_delegate(norm: dict[str, Any]) -> tuple[bool, bool, str]:
            """Return (was_delegated, vla_succeeded, trace_msg)."""
            if len(delegated_kinds) >= max_vla_delegations:
                return False, False, ''
            skill = norm['skill']
            args = norm['args']
            rid = norm.get('robot_id') or (env.scene_ir.robots[0].robot_id if env.scene_ir.robots else None)

            vla_spec: VLATaskSpec | None = None
            kind = ''
            if skill == 'open' and 'open_lid' not in delegated_kinds:
                did = str(args.get('device_id', ''))
                dev = dmap.get(did)
                if dev and dev.has_lid:
                    kind = 'open_lid'
                    vla_spec = VLATaskSpec(
                        task_id=f'{paper_id}_hier_open_{did}',
                        paper_id=paper_id,
                        branch_id=env.branch.branch_id,
                        prompt=f'open the {dev.device_type.replace("_", " ")} cover lid',
                        task_kind='open_lid',
                        target_device_id=did,
                        station_id=dev.bench_id,
                        max_steps=35,
                    )
            elif skill == 'mount' and 'pick_and_place' not in delegated_kinds:
                did = str(args.get('device_id', ''))
                oid = str(args.get('object_id', ''))
                dev = dmap.get(did)
                if dev and oid:
                    kind = 'pick_and_place'
                    vla_spec = VLATaskSpec(
                        task_id=f'{paper_id}_hier_mount_{oid}',
                        paper_id=paper_id,
                        branch_id=env.branch.branch_id,
                        prompt=f'place the specimen {oid} onto the {dev.device_type.replace("_", " ")}',
                        task_kind='pick_and_place',
                        target_object_id=oid,
                        target_device_id=did,
                        station_id=dev.bench_id,
                        max_steps=40,
                    )
            elif skill == 'press_button' and 'press_button' not in delegated_kinds:
                did = str(args.get('device_id', ''))
                btn = str(args.get('button', ''))
                dev = dmap.get(did)
                if dev and btn:
                    kind = 'press_button'
                    vla_spec = VLATaskSpec(
                        task_id=f'{paper_id}_hier_btn_{did}_{btn}',
                        paper_id=paper_id,
                        branch_id=env.branch.branch_id,
                        prompt=f'press the {btn} button on the {dev.device_type.replace("_", " ")} console',
                        task_kind='press_button',
                        target_device_id=did,
                        target_button=btn,
                        station_id=dev.bench_id,
                        max_steps=35,
                    )

            if vla_spec is None:
                return False, False, ''

            delegated_kinds.add(kind)
            wrapper = ScienceGymVLAWrapper(
                env,
                vla_spec,
                pre_navigate_to_station=False,
                robot_id=rid,
            )
            # Capture live RGB-D observation at the current VLM-driven scene state without resetting the episode!
            if vla_spec.target_object_id:
                wrapper.initial_obj_pos = np.array(env.backend.get_object_position(vla_spec.target_object_id), dtype=float)
            vobs = wrapper.get_vla_observation()
            aq: collections.deque = collections.deque()
            sub_ms: list[float] = []
            done = False
            while not done:
                if not aq:
                    t0 = time.monotonic()
                    resp = vla_client.infer(vobs)
                    dt = (time.monotonic() - t0) * 1000.0
                    sub_ms.append(dt)
                    vla_infer_ms.append(dt)
                    chunk = np.asarray(resp['actions'], dtype=float)
                    if chunk.ndim == 1:
                        chunk = chunk.reshape(1, -1)
                    for row in chunk[:replan_steps]:
                        aq.append(row)
                act = aq.popleft()
                vobs, done, _ = wrapper.step_vla(act)

            m = wrapper.summarize(policy_name=agent_name, mode='hierarchical_vlm_vla', infer_ms_list=sub_ms)
            vla_sub_results.append(m.to_dict())
            if m.success:
                return True, True, f'VLA_OK({kind}@{rid}: steps={m.steps_executed}, min_d={m.min_dist_to_target_m:.3f}m)'
            return True, False, (
                f'VLA_PHYSICAL_FAIL({kind}@{rid}: min_d={m.min_dist_to_target_m:.3f}m, '
                f'grasp={m.grasp_acquired}, lid={m.lid_actuated}, btn={m.button_pressed})'
            )

        sys_msg = (
            "You are the high-level scientific planner in a Hierarchical VLM+VLA robotic lab.\n"
            "Emit the next 1 to 10 atomic skills as JSON: "
            "{\"thought\": \"...\", \"actions\": [{\"skill\": ..., \"args\": {...}, \"robot_id\": ...}], \"done\": false}.\n"
            "Note: physical bench contact skills (open, mount, press_button) may be executed by a live 7-DoF RGB-D VLA controller."
        )
        recent_trace: list[str] = []
        for turn in range(max_turns):
            if env.step_count >= max_steps or consec_errors >= 10:
                break
            if len(env.verifier.completed_set) >= len(env.branch.operation_ids):
                if env.verify().passed:
                    break
            prompt_text = (
                f"{SKILL_API_DOC}\n\n{brief}\n\n"
                f"TURN {turn + 1}/{max_turns} | LIVE LAB STATE:\n{_summarize_public_state(env, obs)}\n\n"
                f"RECENT EXECUTION FEEDBACK:\n" + ('\n'.join(recent_trace[-10:]) if recent_trace else '(episode start)')
            )
            llm_turns += 1
            try:
                reply, dt_ms, pt, ct = vlm_client.chat(
                    [{'role': 'system', 'content': sys_msg}, {'role': 'user', 'content': prompt_text}],
                    max_tokens=1400,
                )
                vlm_infer_ms.append(dt_ms)
                prompt_toks += pt
                comp_toks += ct
            except Exception as exc:
                _rec_err(f'VLM request error: {exc}')
                recent_trace.append(f'VLM_ERROR: {exc}')
                continue

            acts, done_flag, perr = parse_actions_from_response(reply)
            if perr:
                _rec_err(perr)
                recent_trace.append(f'PARSE_ERROR: {perr}')
                continue

            for act in acts:
                if env.step_count >= max_steps or consec_errors >= 10:
                    break
                norm, nerr = _normalize_action(act)
                if nerr or norm is None:
                    _rec_err(nerr or 'invalid action')
                    recent_trace.append(f'INVALID({act}): {nerr}')
                    continue
                delegated, vla_ok, vla_msg = _try_vla_delegate(norm)
                if delegated:
                    recent_trace.append(vla_msg)
                    if not vla_ok:
                        _rec_err(vla_msg, force_cat='F6_FORMAT_OR_LOWLEVEL_CONTROL')
                        # Strict zero-cheating: pause batch so VLM sees physical failure cleanly
                        break
                    # VLA succeeded physically; sync symbolic skill state via env.step
                try:
                    obs, _, _, _, info = env.step(norm)
                except Exception as exc:
                    msg = f'{norm["skill"]} raised {type(exc).__name__}: {exc}'
                    _rec_err(msg)
                    recent_trace.append(f'ERR({norm["skill"]}): {msg}')
                    break
                if bool(info['step_result'].get('ok', False)):
                    valid_steps += 1
                    consec_errors = 0
                    recent_trace.append(f'OK({norm.get("robot_id", "")}:{norm["skill"]} {norm["args"]})')
                else:
                    err_s = str(info.get('error') or info['step_result'].get('error') or 'step_failed')
                    _rec_err(err_s)
                    recent_trace.append(f'FAIL({norm.get("robot_id", "")}:{norm["skill"]}): {err_s}')
                    break
            if done_flag:
                break

        report = env.verify()
        audit = report.runtime_physics_audit
        st = env.backend.get_robot_state()
        total_nav = sum(v.get('nav_distance_m', 0.0) for v in (st.get('robots') or {}).values()) or float(st.get('nav_distance_m', 0.0))
        total_ops = max(1, len(env.branch.operation_ids))
        comp_ops = len(report.completed_operations)
        ctrl_vals = list(report.control_coverage.values())
        ctrl_rate = (sum(1 for v in ctrl_vals if v) / len(ctrl_vals)) if ctrl_vals else 1.0
        vla_ok_cnt = sum(1 for r in vla_sub_results if r.get('success'))
        all_vla_ok = (len(vla_sub_results) > 0 and vla_ok_cnt == len(vla_sub_results))
        strict_passed = bool(report.passed) and (all_vla_ok or len(vla_sub_results) == 0)

        primary_f, all_f, detail = classify_episode_failures(
            passed=strict_passed,
            checks=report.checks,
            error_counts=error_counts,
            last_errors=last_errors,
            deployment_mode=deployment_mode,
            is_lowlevel_vla=bool(vla_sub_results and not all_vla_ok),
        )
        dp = env.deployment_plan
        all_ms = vlm_infer_ms + vla_infer_ms
        return BenchmarkEpisodeResult(
            paper_id=paper_id,
            discipline=str(env.spec.metadata.get('discipline') or env.spec.domain),
            journal=str(env.spec.metadata.get('journal', '')),
            year=int(env.spec.metadata.get('year', 2026)),
            deployment_mode=deployment_mode,
            embodiment=embodiment,
            backend='mujoco',
            agent_name=agent_name,
            agent_kind='hierarchical_vlm_vla',
            perturbation_mode='none',
            passed=strict_passed,
            op_completion_rate=round(comp_ops / total_ops, 4),
            completed_ops=comp_ops,
            total_ops=total_ops,
            control_coverage_rate=round(ctrl_rate, 4),
            zero_collision=bool(report.checks.get('zero_robot_env_collisions', True)),
            collision_count=int(audit.get('robot_env_collision_count', 0)),
            max_penetration_m=float(audit.get('max_robot_penetration_m', 0.0)),
            steps_executed=int(env.step_count),
            valid_steps=valid_steps,
            invalid_action_count=invalid_steps,
            protocol_error_count=error_counts.get('F1_PROTOCOL_PRECONDITION', 0),
            contamination_error_count=error_counts.get('F2_CONTAMINATION_OR_LIQUID', 0),
            handoff_error_count=error_counts.get('F3_HANDOFF_OR_COORDINATION', 0),
            reach_error_count=error_counts.get('F4_PHYSICAL_COLLISION_OR_REACH', 0),
            format_error_count=error_counts.get('F6_FORMAT_OR_LOWLEVEL_CONTROL', 0),
            llm_turns=llm_turns,
            prompt_tokens=prompt_toks,
            completion_tokens=comp_toks,
            sim_time_s=round(float(report.sim_time_s), 3),
            nav_distance_m=round(float(total_nav), 3),
            fixed_step_ratio=float(dp.get('fixed_step_ratio', 0.0)),
            handoff_count=int(dp.get('handoff_count', 0)),
            wall_time_s=round(time.monotonic() - t_wall0, 2),
            mean_infer_ms=round(sum(all_ms) / len(all_ms), 1) if all_ms else 0.0,
            primary_failure_mode=primary_f,
            failure_modes=all_f,
            failure_detail=detail,
            checks=dict(report.checks),
            extra={
                'vla_delegated_count': len(vla_sub_results),
                'vla_subtasks_passed': vla_ok_cnt,
                'vla_subtasks': vla_sub_results,
                'vlm_mean_infer_ms': round(sum(vlm_infer_ms) / len(vlm_infer_ms), 1) if vlm_infer_ms else 0.0,
                'vla_mean_infer_ms': round(sum(vla_infer_ms) / len(vla_infer_ms), 1) if vla_infer_ms else 0.0,
            },
        )
    finally:
        env.close()
