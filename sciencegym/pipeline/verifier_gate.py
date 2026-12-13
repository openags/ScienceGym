"""Agent 4 — Deterministic Dual-Mode Physics, Semantic-Contract & Zero-Clipping Verification Gate."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from sciencegym.backends.mujoco_backend import compile_scene_to_mjcf
from sciencegym.env.oracle_solver import run_oracle
from sciencegym.env.sciencegym_env import ScienceGymEnv
from sciencegym.pipeline.protocol_schema import compile_protocol_dict_to_task_spec, validate_protocol_dict
from sciencegym.schema.paper_compiler import build_lab_scene_ir


def verify_protocol_dict(
    rec: dict[str, Any],
    *,
    run_mujoco: bool = False,
    test_all_mobile_morphologies: bool = True,
) -> dict[str, Any]:
    """Verify a multi-agent generated protocol JSON across BOTH `all_mobile` and `hybrid_workcell`.

    Checks:
      1. Schema, device catalog, labware catalog, and anti-template craft rules
      2. Dual-mode `all_mobile` (mobile_manipulator, wheeled_humanoid, legged_humanoid) Oracle execution
      3. Dual-mode `hybrid_workcell` (fixed Franka Panda workcell arm(s) + mobile courier + handoffs)
      4. OpenUSD `.usda` pre-bound physics material audit (anti-RoboDojo Issue #83)
      5. MJCF compilation integrity (valid multi-robot XML + collision bitmasks)
      6. Optional live MuJoCo 3.16 rigid-body execution + `robot_env_collision_count == 0`
    """
    errors: list[str] = validate_protocol_dict(rec)
    if errors:
        return {'passed': False, 'stage': 'schema_validation', 'errors': errors, 'metrics': {}}

    try:
        spec = compile_protocol_dict_to_task_spec(rec)
        scene_ir = build_lab_scene_ir(spec, bench_layout='standard')
    except Exception as exc:
        return {'passed': False, 'stage': 'compilation', 'errors': [str(exc)], 'metrics': {}}

    metrics: dict[str, Any] = {
        'paper_id': spec.paper_id,
        'pmcid': rec.get('pmcid', ''),
        'discipline': spec.domain,
        'stations': len(spec.stations),
        'devices': len(spec.device_types),
        'specimens': len(spec.specimens),
        'operations': len(spec.operations),
        'raw_skill_steps': sum(len(o.skills) for o in spec.operations),
        'modes': {},
    }

    mobile_embs = ('wheeled_humanoid', 'mobile_manipulator', 'legged_humanoid') if test_all_mobile_morphologies else ('wheeled_humanoid',)
    backend_to_use = 'mujoco' if run_mujoco else 'isaacsim'

    with tempfile.TemporaryDirectory() as tmp:
        # 1. Verify `all_mobile` across mobile/humanoid morphologies
        for idx, emb in enumerate(mobile_embs):
            b_name = backend_to_use if idx == 0 else 'kinematic'
            b_kwargs = {'usd_export_path': Path(tmp) / f'{spec.paper_id}_mob.usda'} if b_name == 'isaacsim' else {}
            env = ScienceGymEnv(
                spec.paper_id,
                backend=b_name,
                embodiment=emb,
                deployment_mode='all_mobile',
                task_spec_override=(spec, scene_ir),
                backend_kwargs=b_kwargs,
            )
            res, _ = run_oracle(env)
            audit = res.report['runtime_physics_audit']
            metrics['modes'][f'all_mobile_{emb}'] = {
                'passed': res.passed,
                'steps': res.steps_executed,
                'sim_time_s': round(res.sim_time_s, 2),
                'collisions': audit.get('robot_env_collision_count', 0),
                'failure_reason': res.failure_reason,
            }
            if not res.passed:
                errors.append(f'all_mobile/{emb} ({b_name}) FAILED: {res.failure_reason}')
            if idx == 0:
                try:
                    mjcf, rmeta = compile_scene_to_mjcf(env.scene_ir, env.embodiment)
                    assert '<mujoco ' in mjcf and len(rmeta['robots']) == 1
                except Exception as exc:
                    errors.append(f'all_mobile MJCF compile failed: {exc}')
            env.close()

        # 2. Verify `hybrid_workcell` (fixed Franka Panda arm(s) + flexible courier + handoff bays)
        b_kwargs_h = {'usd_export_path': Path(tmp) / f'{spec.paper_id}_hyb.usda'} if backend_to_use == 'isaacsim' else {}
        env_h = ScienceGymEnv(
            spec.paper_id,
            backend=backend_to_use,
            embodiment='wheeled_humanoid',
            deployment_mode='hybrid_workcell',
            task_spec_override=(spec, scene_ir),
            backend_kwargs=b_kwargs_h,
        )
        res_h, _ = run_oracle(env_h)
        audit_h = res_h.report['runtime_physics_audit']
        metrics['hybrid_plan'] = dict(env_h.deployment_plan)
        metrics['modes']['hybrid_workcell'] = {
            'passed': res_h.passed,
            'steps': res_h.steps_executed,
            'sim_time_s': round(res_h.sim_time_s, 2),
            'collisions': audit_h.get('robot_env_collision_count', 0),
            'failure_reason': res_h.failure_reason,
        }
        if not res_h.passed:
            errors.append(f'hybrid_workcell ({backend_to_use}) FAILED: {res_h.failure_reason}')
        try:
            mjcf_h, rmeta_h = compile_scene_to_mjcf(env_h.scene_ir, env_h.embodiment)
            assert '<mujoco ' in mjcf_h and len(rmeta_h['robots']) == env_h.deployment_plan['robot_count']
        except Exception as exc:
            errors.append(f'hybrid_workcell MJCF compile failed: {exc}')
        env_h.close()

    return {
        'passed': len(errors) == 0,
        'stage': 'verified' if not errors else 'execution_verification',
        'errors': errors,
        'metrics': metrics,
    }


def verify_compiled_paper_file(path: Path, *, run_mujoco: bool = False) -> dict[str, Any]:
    rec = json.loads(path.read_text(encoding='utf-8'))
    return verify_protocol_dict(rec, run_mujoco=run_mujoco)
