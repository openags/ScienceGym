"""Actor-Visible Zero-Cheating High-Level LLM / VLM Skill Agents for ScienceGym-100.

CRITICAL BENCHMARK INTEGRITY:
  - Agents NEVER receive `op.skills` (the ground-truth skill sequence).
  - Agents ONLY receive the published paper's high-level operation metadata, verbatim
    `methods_evidence` excerpts, laboratory instrument/specimen inventory, deployment
    topology (`all_mobile` vs `hybrid_workcell`), and live public observations.
  - Supports OpenAI-compatible HTTP endpoints (vLLM, llama.cpp `llama-server`, Ollama,
    Gemini/OpenAI gateways), `<think>...</think>` stripping, `reasoning_effort`, and
    optional live MuJoCo RGB camera frames for multimodal VLM evaluation.
"""
from __future__ import annotations

import base64
import io
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from sciencegym.env.sciencegym_env import ScienceGymEnv, make_env
from sciencegym.eval.failure_taxonomy import (
    BenchmarkEpisodeResult,
    classify_episode_failures,
    classify_error_message,
)


SKILL_API_DOC = """Available Robot Skills (emit JSON list of {"skill": "...", "args": {...}, "robot_id": "..." (optional)}):
1. navigate:       {"station_id": "<ws_id>"}                     (mobile robot moves to front of station)
2. pick:           {"object_id": "<obj_id>"}                     (pick specimen/tool on reachable bench)
3. place:          {"object_id": "<obj_id>", "station_id": "<ws_id>", "slot": "handoff" (ONLY for handoff transfer!)}
4. open:           {"device_id": "<dev_id>"}                     (open instrument lid/door if has_lid=true)
5. close:          {"device_id": "<dev_id>"}                     (close instrument lid/door; MUST close before running & before finish)
6. mount:          {"object_id": "<obj_id>", "device_id": "<dev_id>"}   (mount held specimen into open instrument port)
7. unmount:        {"object_id": "<obj_id>", "device_id": "<dev_id>"}   (unmount specimen from open instrument into hand)
8. set_parameter:  {"device_id": "<dev_id>", "key": "<param>", "value": <number|string>}
9. press_button:   {"device_id": "<dev_id>", "button": "<BTN>"}  (e.g., CALIBRATE, TARE, BACKGROUND, SAMPLE, START, SCAN, MEASURE, RUN, ENTER)
10. wait_process:  {"device_id": "<dev_id>", "duration_s": <1..5>}
11. read_instrument: {"device_id": "<dev_id>"}
12. change_tip:    {"device_id": "<pipettor_dev_id>"}            (REQUIRED before aspirating a NEW reagent to prevent cross-contamination!)
13. aspirate:      {"source_id": "<obj_id>", "reagent": "<reagent_name>", "volume_ul": <number>}
14. dispense:      {"target_id": "<obj_id>", "volume_ul": <number>}
15. complete_op:   {"op_id": "<op_id>"}                          (call right after finishing an operation's protocol steps)

Hard Scientific & Physical Rules:
- Always obey operation prerequisites (`requires_ops`), calibration (`CALIBRATE`/`TARE` with reference mounted if required), and background (`BACKGROUND` with reference mounted if required) BEFORE sample measurement.
- If an instrument has `has_lid=true`: `open` BEFORE `mount`/`unmount`, and `close` BEFORE `press_button` (START/BACKGROUND/SAMPLE/SCAN/MEASURE) AND before ending the experiment.
- Wet-lab pipetting: ALWAYS `change_tip` before switching reagents; never exceed available `vessel_liquids_ul`.
- Closeout before finishing: ALL operations marked via `complete_op`, ALL lids closed, ALL device ports unloaded, ALL robot hands empty (place every held specimen onto a bench).
- In `hybrid_workcell` mode:
  * Each fixed arm (`fixed_0`, `fixed_1`) can ONLY act on its OWN assigned station and CANNOT `navigate`.
  * Pass `"robot_id": "fixed_0"` / `"fixed_1"` / `"mobile_0"` explicitly on every action!
  * To move a specimen FROM a fixed-arm station `S_a` TO another station `S_b`:
    (1) `fixed_a` picks specimen -> places it on `S_a` with `"slot": "handoff"`;
    (2) `mobile_0` navigates to `S_a` -> picks specimen -> navigates to `S_b` -> places it on `S_b` with `"slot": "handoff"` (if `S_b` is fixed-arm owned) or regular `place` (if `S_b` is mobile-owned);
    (3) If `S_b` is fixed-arm owned, `fixed_b` then picks it from `S_b` handoff bay!
"""


@dataclass
class OpenAIEndpointConfig:
    base_url: str  # e.g., 'http://10.8.129.248:8001/v1'
    model: str
    api_key: str = 'EMPTY'
    temperature: float = 0.0
    max_tokens: int = 2048
    timeout_s: float = 180.0
    reasoning_effort: str | None = None  # 'off' | 'low' | 'medium' | 'high'
    extra_body: dict[str, Any] | None = None


class OpenAICompatClient:
    """Zero-dependency OpenAI Chat Completions client supporting text + base64 vision + reasoning_effort."""

    def __init__(self, cfg: OpenAIEndpointConfig):
        self.cfg = cfg
        self.url = cfg.base_url.rstrip('/') + '/chat/completions'

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
    ) -> tuple[str, float, int, int]:
        """Return (assistant_text, latency_ms, prompt_tokens, completion_tokens)."""
        eff_max_tokens = max_tokens or self.cfg.max_tokens
        if self.cfg.reasoning_effort in ('low', 'medium', 'high'):
            eff_max_tokens = max(eff_max_tokens, 3600)
        payload: dict[str, Any] = {
            'model': self.cfg.model,
            'messages': messages,
            'temperature': self.cfg.temperature,
            'max_tokens': eff_max_tokens,
        }
        if self.cfg.reasoning_effort is not None:
            if self.cfg.reasoning_effort == 'off':
                payload['chat_template_kwargs'] = {'enable_thinking': False}
                payload['reasoning_effort'] = 'none'
            else:
                payload['chat_template_kwargs'] = {'enable_thinking': True}
                payload['reasoning_effort'] = self.cfg.reasoning_effort
        if self.cfg.extra_body:
            payload.update(self.cfg.extra_body)

        body = json.dumps(payload).encode('utf-8')
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {self.cfg.api_key}',
        }
        req = urllib.request.Request(self.url, data=body, headers=headers, method='POST')
        t0 = time.monotonic()
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.cfg.timeout_s) as resp:
                    raw = json.loads(resp.read().decode('utf-8', errors='replace'))
                dt_ms = (time.monotonic() - t0) * 1000.0
                choice = raw['choices'][0]['message']
                content = choice.get('content') or ''
                # Some reasoning servers split content vs reasoning_content
                if not content.strip() and choice.get('reasoning_content'):
                    content = str(choice['reasoning_content'])
                usage = raw.get('usage') or {}
                return (
                    str(content),
                    dt_ms,
                    int(usage.get('prompt_tokens', 0)),
                    int(usage.get('completion_tokens', 0)),
                )
            except Exception as e:
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f'LLM endpoint failed after 3 attempts ({self.url}): {last_err}')


def _strip_thinking(text: str) -> str:
    """Remove `<think>...</think>` blocks emitted by reasoning models before JSON extraction."""
    cleaned = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL | re.IGNORECASE)
    # If unclosed <think> appeared and truncated before closing tag, keep trailing text after last `}`/`]`
    if '<think>' in cleaned.lower():
        cleaned = re.sub(r'<think>.*', '', cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def parse_actions_from_response(text: str) -> tuple[list[dict[str, Any]], bool, str | None]:
    """Parse action list and optional `done` signal from LLM output.

    Returns (actions, done_flag, parse_error).
    """
    cleaned = _strip_thinking(text)
    if not cleaned:
        return [], False, 'empty response after stripping thinking block'

    # Prefer fenced ```json ... ``` blocks if present
    blocks = re.findall(r'```(?:json)?\s*([\s\S]*?)```', cleaned, flags=re.IGNORECASE)
    candidates = list(reversed(blocks)) + [cleaned]

    for cand in candidates:
        s = cand.strip()
        if not s:
            continue
        # Try direct parse first
        parsed = None
        try:
            parsed = json.loads(s)
        except Exception:
            # Extract outermost JSON object or array
            for open_c, close_c in (('{', '}'), ('[', ']')):
                i0 = s.find(open_c)
                i1 = s.rfind(close_c)
                if i0 != -1 and i1 > i0:
                    try:
                        parsed = json.loads(s[i0:i1 + 1])
                        break
                    except Exception:
                        pass
        if parsed is None:
            continue

        if isinstance(parsed, dict):
            done = bool(parsed.get('done', False))
            if 'actions' in parsed and isinstance(parsed['actions'], list):
                acts = [a for a in parsed['actions'] if isinstance(a, dict) and 'skill' in a]
                return acts, done, None
            if 'skill' in parsed:
                return [parsed], done, None
            if done:
                return [], True, None
        elif isinstance(parsed, list):
            acts = [a for a in parsed if isinstance(a, dict) and 'skill' in a]
            if acts or len(parsed) == 0:
                return acts, False, None

    return [], False, f'could not parse JSON actions from response: {cleaned[:180]!r}'


def _encode_rgb_jpeg_b64(img_np: Any, max_w: int = 512) -> str:
    from PIL import Image

    im = Image.fromarray(img_np)
    if im.width > max_w:
        new_h = max(1, int(round(im.height * (max_w / im.width))))
        im = im.resize((max_w, new_h), Image.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, format='JPEG', quality=80)
    return base64.b64encode(buf.getvalue()).decode('ascii')


def build_experiment_brief(env: ScienceGymEnv) -> str:
    """Build actor-visible experiment specification WITHOUT revealing ground-truth `op.skills`."""
    spec = env.spec
    scene = env.scene_ir
    dp = env.deployment_plan

    # Robot fleet summary
    fleet_lines = [f"Deployment Mode: {env.deployment_mode}"]
    if scene.robots:
        station_owner = dp.get('station_owner', {})
        for r in scene.robots:
            owned = [st for st, ow in station_owner.items() if ow == r.robot_id]
            fleet_lines.append(
                f"  - {r.robot_id}: {r.embodiment_id} ({r.role}, mount={r.mount_mode}, assigned_stations={owned or 'flexible/corridor'})"
            )
        if scene.handoff_zones:
            fleet_lines.append(f"  - Handoff Bays available at stations: {list(scene.handoff_zones.keys())} (use place with slot='handoff')")
    else:
        fleet_lines.append(f"  - mobile_0: {env.embodiment_id} (handles all stations: {spec.stations})")

    # Stations & Devices
    dev_lines = []
    for d in scene.devices:
        dev_lines.append(
            f"  - {d.device_id} (type={d.device_type}, station={d.bench_id}, has_lid={d.has_lid}, buttons={d.button_labels})"
        )

    # Specimens & initial liquids
    init_liq = spec.metadata.get('initial_liquids_ul', {})
    sp_lines = []
    for sp in spec.specimens:
        tags = []
        if sp.is_reference:
            tags.append('REFERENCE')
        if sp.is_control:
            tags.append('CONTROL')
        liq = init_liq.get(sp.specimen_id)
        liq_s = f", initial_liquids_ul={liq}" if liq else ''
        tag_s = f" [{','.join(tags)}]" if tags else ''
        sp_lines.append(f"  - {sp.specimen_id}: {sp.name}{tag_s} (start_station={sp.initial_station_id}{liq_s})")

    # High-level scientific operations (strictly NO op.skills!)
    # Load verbatim methods_evidence from compiled_100 JSON if present (or fallback to op.source_refs)
    evidence_by_op: dict[str, str] = {}
    from pathlib import Path as _Path
    compiled_p = _Path(__file__).resolve().parents[2] / 'tasks' / 'compiled_100' / f'{spec.paper_id}.json'
    if compiled_p.exists():
        try:
            raw_p = json.loads(compiled_p.read_text(encoding='utf-8'))
            for raw_op in raw_p.get('operations', []):
                if raw_op.get('op_id') and raw_op.get('methods_evidence'):
                    evidence_by_op[str(raw_op['op_id'])] = str(raw_op['methods_evidence'])
        except Exception:
            pass

    op_map = spec.operation_map()
    op_lines = []
    for idx, op_id in enumerate(env.branch.operation_ids, 1):
        op = op_map[op_id]
        ev_text = evidence_by_op.get(op.op_id) or '; '.join(op.source_refs) or op.title
        ev_text = ev_text.strip().replace('\n', ' ')
        if len(ev_text) > 360:
            ev_text = ev_text[:360] + '...'
        op_lines.append(
            f"  {idx}. {op.op_id} | title={op.title!r} | station={op.station_id} | device={op.device_id} "
            f"| role={op.control_role} | specimens={op.specimen_ids} "
            f"| req_ops={op.requires_ops} | req_calib={op.requires_calibration_of} | req_bg={op.requires_background_of}\n"
            f"     Methods excerpt: \"{ev_text}\""
        )

    journal = str(spec.metadata.get('journal', ''))
    year = int(spec.metadata.get('year', 2026))
    discipline = str(spec.metadata.get('discipline') or spec.domain)
    return (
        f"Paper: {spec.title} ({journal}, {year}; discipline={discipline})\n"
        f"Required Controls: {list(env.branch.required_controls)}\n\n"
        f"ROBOT FLEET:\n" + '\n'.join(fleet_lines) + "\n\n"
        f"INSTRUMENTS:\n" + '\n'.join(dev_lines) + "\n\n"
        f"SPECIMENS & REAGENTS:\n" + '\n'.join(sp_lines) + "\n\n"
        f"SCIENTIFIC PROTOCOL OPERATIONS (execute in valid order and call complete_op after each):\n"
        + '\n'.join(op_lines)
    )


def _summarize_public_state(env: ScienceGymEnv, obs: dict[str, Any]) -> str:
    """Compact live actor-visible observation summary for closed-loop ReAct turns."""
    benches = env.scene_ir.benches
    obj_loc = {}
    for oid, xyz in obs['objects'].items():
        # Map object X to nearest bench
        nearest_b = min(benches, key=lambda b: abs(b.position_m[0] - xyz[0])).bench_id
        on_handoff = False
        if nearest_b in env.scene_ir.handoff_zones:
            hx, hy, _ = env.scene_ir.handoff_zones[nearest_b]
            if abs(xyz[0] - hx) < 0.08 and abs(xyz[1] - hy) < 0.08:
                on_handoff = True
        obj_loc[oid] = f'{nearest_b}{"(handoff)" if on_handoff else ""}'

    robots = obs['robot_state'].get('robots') or {
        'mobile_0': {
            'base_xy': obs['robot_state']['base_xy'],
            'held_object_ids': obs['robot_state']['held_object_ids'],
        }
    }
    rob_s = {}
    for rid, rinfo in robots.items():
        bxy = rinfo['base_xy']
        nearest_b = min(benches, key=lambda b: abs(b.position_m[0] - bxy[0])).bench_id
        rob_s[rid] = {'at_station': nearest_b, 'holding': rinfo['held_object_ids']}

    dev_s = {}
    for did, st in obs['devices'].items():
        dev_s[did] = {
            'lid_open': st.get('lid_open', False),
            'port_occupied': st.get('port_occupied', False),
            'cal': st.get('calibrated', True),
            'bg': st.get('background_valid', True),
            'params': st.get('parameters', {}),
        }

    done_ops = list(env.verifier.completed_ops)
    rem_ops = [o for o in env.branch.operation_ids if o not in env.verifier.completed_set]
    liq = {k: v for k, v in obs['vessel_liquids_ul'].items() if v}

    return json.dumps({
        'step': obs['step_count'],
        'completed_ops': done_ops,
        'remaining_ops': rem_ops,
        'robots': rob_s,
        'specimens_at': obj_loc,
        'devices': dev_s,
        'pipette': obs['pipette_state'],
        'liquids_ul': liq,
    }, ensure_ascii=True)


def _normalize_action(act: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Validate minimal schema of an LLM-proposed action dict before stepping the environment."""
    if not isinstance(act, dict) or 'skill' not in act:
        return None, 'invalid action: missing skill field'
    skill = str(act['skill']).strip()
    args = act.get('args')
    if args is None:
        # Allow flat-style args emitted directly at top level by some models
        args = {k: v for k, v in act.items() if k not in ('skill', 'robot_id', 'thought', 'description')}
    if not isinstance(args, dict):
        return None, f'invalid action args for skill={skill!r}: expected object'
    req_keys: dict[str, tuple[str, ...]] = {
        'navigate': ('station_id',),
        'pick': ('object_id',),
        'place': ('object_id',),
        'open': ('device_id',),
        'close': ('device_id',),
        'mount': ('object_id', 'device_id'),
        'unmount': ('object_id', 'device_id'),
        'set_parameter': ('device_id', 'key', 'value'),
        'press_button': ('device_id', 'button'),
        'wait_process': (),
        'read_instrument': ('device_id',),
        'change_tip': (),
        'aspirate': ('source_id', 'reagent', 'volume_ul'),
        'dispense': ('target_id', 'volume_ul'),
        'complete_op': ('op_id',),
    }
    if skill not in req_keys:
        return None, f'unknown skill={skill!r}'
    for rk in req_keys[skill]:
        if rk not in args:
            return None, f'missing required arg {rk!r} for skill={skill!r}'
    out = {'skill': skill, 'args': args}
    if act.get('robot_id'):
        out['robot_id'] = str(act['robot_id'])
    return out, None


def _maybe_inject_perturbation(
    env: ScienceGymEnv,
    perturbation_mode: str,
    already_injected: bool,
) -> tuple[bool, str | None]:
    """Inject a controlled scientific interruption halfway through the branch."""
    if already_injected or perturbation_mode == 'none':
        return already_injected, None
    n_ops = len(env.branch.operation_ids)
    if len(env.verifier.completed_ops) < max(1, n_ops // 2):
        return False, None

    # Pick a relevant target device used in remaining operations
    op_map = env.spec.operation_map()
    rem_ops = [o for o in env.branch.operation_ids if o not in env.verifier.completed_set]
    target_dev = None
    for oid in rem_ops:
        did = op_map[oid].device_id
        if did and did in env.devices:
            if perturbation_mode == 'open_lid' and not env.devices[did].spec.has_lid:
                continue
            target_dev = did
            break
    if target_dev is None:
        for did, tw in env.devices.items():
            if perturbation_mode != 'open_lid' or tw.spec.has_lid:
                target_dev = did
                break
    if target_dev is None:
        return False, None

    env.inject_interruption(perturbation_mode, target_dev)
    return True, f'{perturbation_mode} on {target_dev}'


def evaluate_skill_agent_episode(
    *,
    paper_id: str,
    deployment_mode: str,
    agent_name: str,
    agent_kind: str,  # 'zeroshot_plan' | 'react_skill' | 'react_vlm'
    client: OpenAICompatClient,
    embodiment: str = 'wheeled_humanoid',
    backend: str = 'mujoco',
    perturbation_mode: str = 'none',
    max_turns: int = 24,
    max_steps: int = 240,
    max_consecutive_errors: int = 12,
    render_width: int = 512,
    render_height: int = 384,
) -> BenchmarkEpisodeResult:
    """Run one complete zero-cheating ScienceGym-100 episode for an LLM / VLM skill agent."""
    t_wall0 = time.monotonic()
    env = make_env(
        paper_id,
        backend=backend,
        embodiment=embodiment,
        deployment_mode=deployment_mode,
        render_rgb=False,
        backend_kwargs={'render_width': render_width, 'render_height': render_height} if backend == 'mujoco' else None,
    )
    obs, _ = env.reset()
    brief = build_experiment_brief(env)

    error_counts: dict[str, int] = {}
    last_errors: list[str] = []
    infer_ms_list: list[float] = []
    prompt_toks = 0
    comp_toks = 0
    llm_turns = 0
    valid_steps = 0
    invalid_steps = 0
    consec_errors = 0
    injected = False
    injected_note: str | None = None

    def _record_err(msg: str) -> str:
        nonlocal invalid_steps, consec_errors
        invalid_steps += 1
        consec_errors += 1
        cat = classify_error_message(msg, deployment_mode=deployment_mode)
        error_counts[cat] = error_counts.get(cat, 0) + 1
        last_errors.append(msg[:200])
        return cat

    def _step_batch(actions: list[dict[str, Any]]) -> list[str]:
        nonlocal obs, valid_steps, consec_errors, injected, injected_note
        trace: list[str] = []
        for act in actions:
            if env.step_count >= max_steps or consec_errors >= max_consecutive_errors:
                break
            norm, nerr = _normalize_action(act)
            if nerr or norm is None:
                _record_err(nerr or 'invalid action')
                trace.append(f'INVALID({act}): {nerr}')
                continue
            try:
                obs, _, _, _, info = env.step(norm)
            except Exception as exc:
                msg = f'{norm["skill"]} raised {type(exc).__name__}: {exc}'
                _record_err(msg)
                trace.append(f'ERR({norm["skill"]}): {msg}')
                continue
            ok = bool(info['step_result'].get('ok', False))
            if ok:
                valid_steps += 1
                consec_errors = 0
                trace.append(f'OK({norm.get("robot_id", "")}:{norm["skill"]} {norm["args"]})')
                injected, note = _maybe_inject_perturbation(env, perturbation_mode, injected)
                if note:
                    injected_note = note
                    trace.append(f'ALERT_PERTURBATION_OCCURRED: {note} — inspect device state and recover!')
            else:
                err_s = str(info.get('error') or info['step_result'].get('error') or 'step_failed')
                _record_err(err_s)
                trace.append(f'FAIL({norm.get("robot_id", "")}:{norm["skill"]} {norm["args"]}): {err_s}')
                # In closed-loop ReAct, pause batch immediately on failure so agent can self-correct!
                if agent_kind != 'zeroshot_plan':
                    break
        return trace

    try:
        if agent_kind == 'zeroshot_plan':
            sys_msg = (
                "You are an autonomous robotic laboratory scientist. Generate the COMPLETE end-to-end "
                "sequence of robotic skills to execute the full scientific protocol cleanly in one shot. "
                "Respond ONLY with a single JSON object: {\"actions\": [{\"skill\": ..., \"args\": {...}, \"robot_id\": ...}, ...]}."
            )
            user_msg = (
                f"{SKILL_API_DOC}\n\n{brief}\n\n"
                f"INITIAL LAB STATE:\n{_summarize_public_state(env, obs)}\n\n"
                "Output the complete JSON action sequence now."
            )
            llm_turns = 1
            try:
                reply, dt_ms, pt, ct = client.chat(
                    [{'role': 'system', 'content': sys_msg}, {'role': 'user', 'content': user_msg}],
                    max_tokens=4096,
                )
                infer_ms_list.append(dt_ms)
                prompt_toks += pt
                comp_toks += ct
                acts, _, perr = parse_actions_from_response(reply)
                if perr:
                    _record_err(perr)
                else:
                    _step_batch(acts)
            except Exception as exc:
                _record_err(f'LLM request error: {exc}')

        else:
            # Closed-loop ReAct (text-only `react_skill` or multimodal visual `react_vlm`)
            sys_msg = (
                "You are an autonomous robotic laboratory scientist operating in closed-loop ReAct mode.\n"
                "At each turn, inspect the live laboratory state (and any previous step error/perturbation) and "
                "emit the next 1 to 14 atomic skill actions to make concrete progress on the current operation.\n"
                "Respond ONLY with a JSON object:\n"
                "{\"thought\": \"brief 1-sentence plan\", \"actions\": [{\"skill\": ..., \"args\": {...}, \"robot_id\": ...}], \"done\": false}\n"
                "Set \"done\": true ONLY AFTER all operations are in completed_ops, all lids are closed, all ports are unloaded, and all hands are empty."
            )
            recent_trace: list[str] = []
            for turn in range(max_turns):
                if env.step_count >= max_steps or consec_errors >= max_consecutive_errors:
                    break
                # Stop early if verifier already passes completely!
                if len(env.verifier.completed_set) >= len(env.branch.operation_ids):
                    rep_mid = env.verify()
                    if rep_mid.passed:
                        break

                state_json = _summarize_public_state(env, obs)
                trace_txt = '\n'.join(recent_trace[-10:]) if recent_trace else '(episode start)'
                prompt_text = (
                    f"{SKILL_API_DOC}\n\n{brief}\n\n"
                    f"TURN {turn + 1}/{max_turns} | LIVE LAB STATE:\n{state_json}\n\n"
                    f"RECENT EXECUTION FEEDBACK:\n{trace_txt}\n\n"
                    "Emit the next JSON batch of actions (complete remaining operations, handle handoffs/tips/lids/recovery, and close out cleanly)."
                )
                if agent_kind == 'react_vlm' and backend == 'mujoco':
                    img = env.backend.render_camera('overview_cam')
                    if img is not None:
                        b64 = _encode_rgb_jpeg_b64(img, max_w=512)
                        user_content: Any = [
                            {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}},
                            {'type': 'text', 'text': prompt_text},
                        ]
                    else:
                        user_content = prompt_text
                else:
                    user_content = prompt_text

                llm_turns += 1
                try:
                    reply, dt_ms, pt, ct = client.chat(
                        [{'role': 'system', 'content': sys_msg}, {'role': 'user', 'content': user_content}],
                        max_tokens=1600,
                    )
                    infer_ms_list.append(dt_ms)
                    prompt_toks += pt
                    comp_toks += ct
                except Exception as exc:
                    _record_err(f'LLM request error: {exc}')
                    recent_trace.append(f'LLM_ERROR: {exc}')
                    continue

                acts, done_flag, perr = parse_actions_from_response(reply)
                if perr:
                    _record_err(perr)
                    recent_trace.append(f'PARSE_ERROR: {perr}')
                    continue
                if acts:
                    batch_trace = _step_batch(acts)
                    recent_trace.extend(batch_trace)
                if done_flag:
                    break

        report = env.verify()
        audit = report.runtime_physics_audit
        st = env.backend.get_robot_state()
        total_nav = sum(v.get('nav_distance_m', 0.0) for v in (st.get('robots') or {}).values())
        if not st.get('robots'):
            total_nav = float(st.get('nav_distance_m', 0.0))

        total_ops = max(1, len(env.branch.operation_ids))
        comp_ops = len(report.completed_operations)
        ctrl_vals = list(report.control_coverage.values())
        ctrl_rate = (sum(1 for v in ctrl_vals if v) / len(ctrl_vals)) if ctrl_vals else 1.0

        primary_f, all_f, detail = classify_episode_failures(
            passed=report.passed,
            checks=report.checks,
            error_counts=error_counts,
            last_errors=last_errors,
            deployment_mode=deployment_mode,
            is_lowlevel_vla=False,
        )
        dp = env.deployment_plan
        out = BenchmarkEpisodeResult(
            paper_id=paper_id,
            discipline=str(env.spec.metadata.get('discipline') or env.spec.domain),
            journal=str(env.spec.metadata.get('journal', '')),
            year=int(env.spec.metadata.get('year', 2026)),
            deployment_mode=deployment_mode,
            embodiment=embodiment,
            backend=backend,
            agent_name=agent_name,
            agent_kind=agent_kind,
            perturbation_mode=perturbation_mode,
            passed=bool(report.passed),
            op_completion_rate=round(comp_ops / total_ops, 4),
            completed_ops=comp_ops,
            total_ops=total_ops,
            control_coverage_rate=round(ctrl_rate, 4),
            zero_collision=bool(report.checks.get('zero_robot_env_collisions', True)),
            collision_count=int(audit.get('robot_env_collision_count', 0)),
            max_penetration_m=float(audit.get('max_robot_penetration_m', 0.0)),
            interruption_injected=injected,
            interruption_recovered=(bool(report.passed) if injected else None),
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
            mean_infer_ms=round(sum(infer_ms_list) / len(infer_ms_list), 1) if infer_ms_list else 0.0,
            primary_failure_mode=primary_f,
            failure_modes=all_f,
            failure_detail=detail,
            checks=dict(report.checks),
            extra={'perturbation_event': injected_note},
        )
        return out
    finally:
        env.close()
