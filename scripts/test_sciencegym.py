#!/usr/bin/env python3
"""Comprehensive regression suite for the unified ScienceGym package."""
from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym import (
    build_unified_asset_manifest,
    compile_paper,
    list_available_papers,
    list_backends,
    list_device_types,
    list_embodiments,
    list_labware_types,
    make_env,
)
from sciencegym.backends.isaacsim_backend import build_heterogeneous_parallel_usda
from sciencegym.backends.mujoco_backend import compile_scene_to_mjcf
from sciencegym.embodiments import create_embodiment
from sciencegym.env.oracle_solver import run_oracle
from sciencegym.protocol.xpolicylab_adapter import BasePolicyAdapter, PolicyClient, PolicyServer


def test_all_curated_and_flagship_papers() -> None:
    flagships = list_available_papers(tier='flagship')
    assert len(flagships) == 3, f'Expected 3 flagship gold papers, got {flagships}'
    papers = list_available_papers()
    assert len(papers) == 48, f'Expected 48 curated papers (3 flagship + 45 gold families), got {len(papers)}'
    total_branches = 0
    for pid in papers:
        env = make_env(pid, backend='kinematic', embodiment='wheeled_humanoid', bench_layout='standard')
        res, _ = run_oracle(env)
        assert res.passed, f'Paper {pid} failed oracle verification: {res.failure_reason}'
        assert res.report['runtime_physics_audit']['passed']
        total_branches += len(env.spec.branches)
        env.close()

    # Verify wet-lab volumetric composition & cross-contamination guard on Flagship #2!
    env_bio = make_env('flagship_microplate_ligand_assay', backend='kinematic', embodiment='wheeled_humanoid')
    res_bio, _ = run_oracle(env_bio)
    assert res_bio.passed
    assert env_bio.vessel_liquids['assay_plate_p01'] == {'pbs_buffer': 100.0, 'fluorescent_ligand': 50.0}
    assert env_bio.vessel_liquids['blank_ctrl_plate'] == {'pbs_buffer': 100.0}
    # Confirm cross-contamination guard actively blocks dirty-tip aspiration!
    env_bio.reset()
    env_bio.step({'skill': 'change_tip', 'args': {'device_id': 'pipetting_deck'}})
    env_bio.step({'skill': 'aspirate', 'args': {'source_id': 'buffer_vial', 'volume_ul': 50.0, 'reagent': 'pbs_buffer'}})
    _, _, _, _, bad = env_bio.step({'skill': 'aspirate', 'args': {'source_id': 'ligand_vial', 'volume_ul': 50.0, 'reagent': 'fluorescent_ligand'}})
    assert not bad['step_result']['ok'] and 'Cross-contamination' in bad['step_result']['error']
    env_bio.close()
    print(f'[PASS] All {len(papers)}/48 curated papers (incl. 3 flagship gold + wet-lab contamination guard, {total_branches} branches) passed')


def test_unified_asset_library() -> None:
    assert len(list_device_types()) == 33
    assert len(list_labware_types()) == 14
    manifest = build_unified_asset_manifest()
    c = manifest['counts']
    assert c['curated_3d_packages'] >= 20 and c['modular_instruments'] == 33 and c['labware_and_tools'] == 14 and c['robot_embodiments'] == 5
    print(f'[PASS] Unified 3D asset catalog verified: {c}')


def test_cooling_all_11_branches() -> None:
    spec, _ = compile_paper('cooling')
    branch_ids = [b.branch_id for b in spec.branches]
    assert 'FULL_PAPER_ALL_11_BRANCHES' in branch_ids and len(branch_ids) == 12
    for bid in branch_ids:
        env = make_env('cooling', branch_id=bid, backend='kinematic', embodiment='legged_humanoid')
        res, _ = run_oracle(env)
        assert res.passed, f'cooling/{bid} failed: {res.failure_reason}'
        env.close()
    print(f'[PASS] cooling: all 11 individual branches + FULL_PAPER_ALL_11_BRANCHES solved on legged_humanoid')


def test_heterogeneous_embodiment_boundaries() -> None:
    # 1. Fixed-base arm SUCCEEDS on compact single-bench tabletop layout
    env_ok = make_env('microplate_workflow', backend='kinematic', embodiment='fixed_arm', bench_layout='compact')
    res_ok, _ = run_oracle(env_ok)
    assert res_ok.passed, f'fixed_arm compact failed: {res_ok.failure_reason}'
    env_ok.close()

    # 2. Fixed-base arm HONESTLY FAILS on multi-bench standard layout (cannot navigate across stations)
    env_fail = make_env('microplate_workflow', backend='kinematic', embodiment='fixed_arm', bench_layout='standard')
    res_fail, _ = run_oracle(env_fail)
    assert not res_fail.passed and 'fixed-base' in (res_fail.failure_reason or '')
    env_fail.close()

    # 3. Mobile manipulator, wheeled humanoid, legged humanoid, and rail arm ALL PASS standard multi-bench
    times = {}
    for emb in ('fixed_arm_rail', 'mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid'):
        env = make_env('microplate_workflow', backend='kinematic', embodiment=emb, bench_layout='standard')
        res, _ = run_oracle(env)
        assert res.passed, f'{emb} standard failed: {res.failure_reason}'
        times[emb] = round(res.sim_time_s, 2)
        env.close()
    # Physical speed realism: wheeled humanoid finishes faster than bipedal legged humanoid
    assert times['wheeled_humanoid'] < times['legged_humanoid'], times
    print(f'[PASS] Heterogeneous embodiment matrix verified: {times}')


def test_interruption_recovery_and_dual_backend_exports() -> None:
    # Controlled calibration interruption mid-experiment -> oracle detects via public obs and recovers!
    env = make_env('microplate_workflow', backend='kinematic', embodiment='wheeled_humanoid')
    res, _ = run_oracle(env, inject_mid_interruption=('calibration_expiry', 'microscope_1'))
    assert res.passed, f'Interruption recovery failed: {res.failure_reason}'
    assert len(env.interruption_log) == 1
    env.close()

    # Dual MJCF + OpenUSD compilation + heterogeneous parallel USD stage + anti-Issue-#83 check
    pairs = []
    with tempfile.TemporaryDirectory() as tmp:
        for pid, emb_id in [('cooling', 'legged_humanoid'), ('wetting', 'mobile_manipulator'), ('lockable_origami', 'fixed_arm')]:
            spec, scene = compile_paper(pid, bench_layout='compact' if emb_id == 'fixed_arm' else 'standard')
            assert len(spec.branches) >= 2, f'{pid} should expose authentic multi-branch specs'
            emb = create_embodiment(emb_id)
            mjcf, rmeta = compile_scene_to_mjcf(scene, emb)
            first_joint = rmeta['arms']['right']['joints'][0]
            assert '<mujoco ' in mjcf and '<equality>' in mjcf and 'friction=' in mjcf and first_joint in mjcf
            assert len(rmeta['arms']) == emb.spec.num_arms
            usd_path = Path(tmp) / f'{pid}.usda'
            env_i = make_env(pid, backend='isaacsim', embodiment=emb_id,
                             bench_layout='compact' if emb_id == 'fixed_arm' else 'standard',
                             backend_kwargs={'usd_export_path': usd_path})
            res_i, _ = run_oracle(env_i)
            assert res_i.passed, f'isaacsim/{pid} failed: {res_i.failure_reason}'
            assert usd_path.exists() and 'PhysicsMaterialAPI' in usd_path.read_text(encoding='utf-8')
            env_i.close()
            pairs.append((scene, emb))
    parallel_usda = build_heterogeneous_parallel_usda(pairs)
    assert 'num_heterogeneous_envs = 3' in parallel_usda
    print('[PASS] Interruption recovery + MJCF/OpenUSD dual export + heterogeneous parallel USD verified')


def test_xpolicylab_websocket_roundtrip() -> None:
    class _ScriptedAdapter(BasePolicyAdapter):
        policy_name = 'test_oracle_policy'
        action_mode = 'skill'

        def __init__(self, actions):
            self._actions = list(actions)
            self._idx = 0

        def reset(self) -> None:
            self._idx = 0

        def update_obs(self, obs) -> None:
            assert 'robot_state' in obs and 'devices' in obs

        def get_action(self):
            act = self._actions[self._idx]
            self._idx += 1
            return act

    async def _run():
        env = make_env('microplate_workflow', backend='kinematic', embodiment='wheeled_humanoid', render_rgb=True)
        # Flatten oracle skill actions for the branch
        op_map = env.spec.operation_map()
        script = []
        for op_id in env.branch.operation_ids:
            for sk in op_map[op_id].skills:
                script.append({'skill': sk.skill, 'args': dict(sk.args)})
            script.append({'skill': 'complete_op', 'args': {'op_id': op_id}})

        server = PolicyServer(_ScriptedAdapter(script), host='127.0.0.1', port=0, use_msgpack=True)
        port = await server.start()
        client = PolicyClient(f'ws://127.0.0.1:{port}', use_msgpack=True)
        try:
            hello = await client.connect()
            assert hello['type'] == 'HELLO_ACK' and hello['policy_name'] == 'test_oracle_policy'
            await client.prepare_case({'paper_id': 'microplate_workflow'})
            await client.reset()
            obs, _ = env.reset()
            for _ in range(len(script)):
                act = await client.infer(obs)
                obs, _, _, _, info = env.step(act)
                assert info['step_result']['ok'], info
            rep = env.verify()
            assert rep.passed, rep
            await client.trial_end(rep.to_dict())
        finally:
            await client.close()
            await server.stop()
            env.close()

    asyncio.run(_run())
    print('[PASS] XPolicyLab-compatible WebSocket + MessagePack Client/Server roundtrip verified')


def test_dual_mode_deployment() -> None:
    """Verify both `all_mobile` and `hybrid_workcell` multi-robot modes across flagships + OpenUSD."""
    with tempfile.TemporaryDirectory() as tmp:
        for pid in list_available_papers(tier='flagship'):
            for mode in ('all_mobile', 'hybrid_workcell'):
                usd_p = Path(tmp) / f'{pid}_{mode}.usda'
                env = make_env(
                    pid,
                    backend='isaacsim',
                    embodiment='wheeled_humanoid',
                    deployment_mode=mode,
                    backend_kwargs={'usd_export_path': usd_p},
                )
                res, _ = run_oracle(env)
                assert res.passed, f'{pid}/{mode} failed: {res.failure_reason}'
                mjcf, rmeta = compile_scene_to_mjcf(env.scene_ir, env.embodiment)
                assert len(rmeta['robots']) == env.deployment_plan['robot_count']
                if mode == 'hybrid_workcell':
                    assert env.deployment_plan['fixed_arm_count'] >= 1
                    assert env.deployment_plan['handoff_count'] >= 1
                    assert 'HandoffBay_' in usd_p.read_text(encoding='utf-8')
                    assert 'handoff_pad_' in mjcf
                env.close()
    print('[PASS] Dual-mode deployment (all_mobile vs hybrid_workcell + Handoff Bays + MJCF/OpenUSD) verified')


if __name__ == '__main__':
    assert set(list_backends()) == {'isaacsim', 'kinematic', 'mujoco'}
    assert {'fixed_arm', 'mobile_manipulator', 'wheeled_humanoid', 'legged_humanoid'}.issubset(set(list_embodiments()))
    test_unified_asset_library()
    test_all_curated_and_flagship_papers()
    test_cooling_all_11_branches()
    test_heterogeneous_embodiment_boundaries()
    test_dual_mode_deployment()
    test_interruption_recovery_and_dual_backend_exports()
    test_xpolicylab_websocket_roundtrip()
    print('\nALL SCIENCEGYM UNIFIED ARCHITECTURE TESTS PASSED (7/7)')
