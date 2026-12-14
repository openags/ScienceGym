#!/usr/bin/env python3
"""Unit tests for the unified ScienceGym-100 evaluation framework (zero external dependencies)."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym.env.sciencegym_env import make_env
from sciencegym.eval.failure_taxonomy import FAILURE_CLASSES, classify_error_message
from sciencegym.eval.leaderboard import aggregate_leaderboard, load_jsonl_results, render_leaderboard_markdown
from sciencegym.eval.skill_agents import (
    OpenAICompatClient,
    OpenAIEndpointConfig,
    build_experiment_brief,
    evaluate_skill_agent_episode,
    parse_actions_from_response,
)
from sciencegym.eval.task_splits import get_benchmark_split


def test_splits_and_zero_cheating_brief() -> None:
    full = get_benchmark_split('full_102')
    s20 = get_benchmark_split('stratified_20')
    s10 = get_benchmark_split('stratified_10')
    assert len(full) >= 100, f'Expected >=100 certified papers, got {len(full)}'
    assert len(s20) == 20, f'Expected 20 stratified papers, got {len(s20)}'
    assert len(s10) == 10, f'Expected 10 stratified papers, got {len(s10)}'
    assert len({p['discipline'] for p in s20}) == 10

    # Verify actor-visible brief NEVER leaks ground-truth skill sequences
    pid = s10[0]['paper_id']
    env = make_env(pid, backend='kinematic', deployment_mode='hybrid_workcell')
    env.reset()
    brief = build_experiment_brief(env)
    assert 'hybrid_workcell' in brief
    assert 'Handoff Bays' in brief
    assert 'Methods excerpt' in brief
    assert '"skill"' not in brief
    env.close()
    print(f'[PASS] Splits verified (full={len(full)}, s20={len(s20)}, s10={len(s10)}) & zero-cheating brief confirmed')


def test_thinking_parser_and_taxonomy() -> None:
    raw = '<think>First open lid, then mount.</think>\n```json\n{"thought": "go", "actions": [{"skill": "navigate", "args": {"station_id": "ws_prep"}}], "done": false}\n```'
    acts, done, err = parse_actions_from_response(raw)
    assert err is None and not done and len(acts) == 1 and acts[0]['skill'] == 'navigate'

    assert classify_error_message('Cross-contamination guard: tip contaminated') == 'F2_CONTAMINATION_OR_LIQUID'
    assert classify_error_message("Target horizontal distance 1.1 m exceeds 'fixed_arm' reach radius", deployment_mode='hybrid_workcell') == 'F3_HANDOFF_OR_COORDINATION'
    assert classify_error_message("Target horizontal distance 1.1 m exceeds 'wheeled_humanoid' reach radius", deployment_mode='all_mobile') == 'F4_PHYSICAL_COLLISION_OR_REACH'
    assert classify_error_message('op_3 executed without valid calibration on dev_ftir') == 'F1_PROTOCOL_PRECONDITION'
    assert classify_error_message('could not parse JSON actions') == 'F6_FORMAT_OR_LOWLEVEL_CONTROL'
    assert len(FAILURE_CLASSES) == 6
    print('[PASS] Thinking-block parser & 6-class failure taxonomy verified')


def test_mock_openai_react_roundtrip_and_leaderboard() -> None:
    # Spin up local mock OpenAI-compatible server that replies with valid ReAct actions + done
    call_idx = {'n': 0}

    class MockHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *a):
            return

        def do_POST(self):
            ln = int(self.headers.get('Content-Length', 0))
            _ = self.rfile.read(ln)
            call_idx['n'] += 1
            if call_idx['n'] == 1:
                content = '<think>Check station.</think>{"thought": "start", "actions": [{"skill": "navigate", "args": {"station_id": "ws_prep"}}], "done": false}'
            else:
                content = '{"thought": "stop", "actions": [], "done": true}'
            resp = json.dumps({
                'choices': [{'message': {'content': content}}],
                'usage': {'prompt_tokens': 120, 'completion_tokens': 25},
            }).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(resp)

    srv = HTTPServer(('127.0.0.1', 0), MockHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        pid = get_benchmark_split('stratified_10')[0]['paper_id']
        client = OpenAICompatClient(OpenAIEndpointConfig(
            base_url=f'http://127.0.0.1:{port}/v1',
            model='mock-qwen4',
            reasoning_effort='low',
        ))
        res = evaluate_skill_agent_episode(
            paper_id=pid,
            deployment_mode='all_mobile',
            agent_name='Mock-Qwen4',
            agent_kind='react_skill',
            client=client,
            backend='kinematic',
            max_turns=3,
        )
        assert res.llm_turns == 2
        assert res.prompt_tokens == 240
        assert not res.passed
        assert res.primary_failure_mode in FAILURE_CLASSES

        with tempfile.TemporaryDirectory() as td:
            jl = Path(td) / 'mock.jsonl'
            jl.write_text(json.dumps(res.to_dict()) + '\n', encoding='utf-8')
            agg = aggregate_leaderboard(load_jsonl_results([jl]))
            md = render_leaderboard_markdown(agg)
            assert 'Mock-Qwen4' in md and 'F5 Horizon/Closeout' in md
        print('[PASS] Mock OpenAI ReAct roundtrip & Leaderboard aggregation verified')
    finally:
        srv.shutdown()


if __name__ == '__main__':
    test_splits_and_zero_cheating_brief()
    test_thinking_parser_and_taxonomy()
    test_mock_openai_react_roundtrip_and_leaderboard()
    print('\nALL SCIENCEGYM-100 EVAL FRAMEWORK TESTS PASSED (3/3)')
