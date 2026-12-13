"""Antigravity Native Multi-Agent `Paper-to-Robot-Experiment` Workflow (`run_workflow` script).

Pure-stdlib workflow script (zero site-package dependency inside workflow runner) calling
`sciencegym/pipeline/cli_helper.py` asynchronously for PMC XML fetching and deterministic
dual-mode (`all_mobile` + `hybrid_workcell`) physics/contract/OpenUSD/MJCF verification,
while orchestrating all 5 specialized Antigravity agents in parallel with closed-loop repair:

  Phase 1: Batch-fetch & cache full Methods XML via NCBI E-utilities
  Phase 2: Parallel 5-Agent closed-loop conversion per paper:
             - Agent 1: Protocol Extractor (full Methods -> structured scientific extraction)
             - Agent 2+3: Stateful Lab Architect & Protocol Compiler (JSON -> PaperTaskSpec)
             - Agent 4: Deterministic Dual-Mode Physics, Semantic Contract & OpenUSD/MJCF Verifier
                        (automatic closed-loop self-repair up to `max_repair_rounds`)
             - Agent 5: Scientific Fidelity & Anti-Template Critic (audits compiled protocol vs paper Methods)
  Phase 3: Aggregate certified `tasks/compiled_100/index.json` + pass@1 / pass@k paper metrics
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(r'F:\ScienceGym')
CLI_HELPER = REPO_ROOT / 'sciencegym' / 'pipeline' / 'cli_helper.py'
OUT_DIR = REPO_ROOT / 'tasks' / 'compiled_100'
OUT_DIR.mkdir(parents=True, exist_ok=True)
EXT_CACHE_DIR = Path(r'F:\ScienceGym_hub\pmc_extractions_cache')
EXT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
SKIP_FILE = EXT_CACHE_DIR / 'skipped_pmcids.json'


async def _run_cli(*cli_args: str) -> dict | list:
    env = dict(os.environ)
    env['PYTHONPATH'] = str(REPO_ROOT)
    env['PYTHONUTF8'] = '1'
    proc = await asyncio.create_subprocess_exec(
        'python', str(CLI_HELPER), *cli_args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
    )
    out_b, err_b = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f'cli_helper {cli_args} failed (rc={proc.returncode}): {err_b.decode("utf-8", errors="replace")[:800]}')
    return json.loads(out_b.decode('utf-8'))


async def _verify_protocol_async(protocol: dict) -> dict:
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as tf:
        json.dump(protocol, tf, ensure_ascii=False)
        tmp_path = tf.name
    try:
        return await _run_cli('verify_json', '--input-file', tmp_path)
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


EXTRACTOR_SCHEMA = {
    'type': 'object',
    'required': ['is_experimental_paper', 'paper_summary', 'reagents_and_specimens', 'instruments_used', 'stages', 'controls', 'unknown_parameters'],
    'properties': {
        'is_experimental_paper': {'type': 'boolean'},
        'paper_summary': {'type': 'string'},
        'reagents_and_specimens': {'type': 'array', 'items': {'type': 'string'}},
        'instruments_used': {'type': 'array', 'items': {'type': 'string'}},
        'stages': {
            'type': 'array',
            'items': {
                'type': 'object',
                'required': ['stage_name', 'action_summary', 'quantitative_params', 'methods_quote'],
                'properties': {
                    'stage_name': {'type': 'string'},
                    'action_summary': {'type': 'string'},
                    'quantitative_params': {'type': 'string'},
                    'methods_quote': {'type': 'string'},
                },
            },
        },
        'controls': {'type': 'array', 'items': {'type': 'string'}},
        'unknown_parameters': {'type': 'array', 'items': {'type': 'string'}},
    },
}

def _compact_protocol_digest(protocol: dict) -> str:
    """Lossless compact summary of ALL stages, specimens, devices, parameters, and controls for Agent 5 Critic."""
    digest = {
        'paper_id': protocol.get('paper_id'),
        'title': protocol.get('title'),
        'stations': protocol.get('stations'),
        'devices': protocol.get('devices'),
        'specimens': [
            {k: s.get(k) for k in ('specimen_id', 'name', 'kind', 'initial_station_id', 'is_reference', 'is_control')}
            for s in protocol.get('specimens', [])
        ],
        'initial_liquids_ul': protocol.get('initial_liquids_ul'),
        'required_controls': protocol.get('required_controls'),
        'declared_unknowns': protocol.get('declared_unknowns'),
        'operations': [
            {
                'op_id': op.get('op_id'),
                'title': op.get('title'),
                'station_id': op.get('station_id'),
                'device_id': op.get('device_id'),
                'control_role': op.get('control_role'),
                'requires_ops': op.get('requires_ops'),
                'requires_calibration_of': op.get('requires_calibration_of'),
                'requires_background_of': op.get('requires_background_of'),
                'methods_evidence': op.get('methods_evidence'),
                'num_skills': len(op.get('skills', [])),
                'parameters': [
                    {sk['args'].get('key'): sk['args'].get('value')}
                    for sk in op.get('skills', []) if sk.get('skill') == 'set_parameter'
                ],
                'liquid_actions': [
                    {sk['skill']: sk['args']}
                    for sk in op.get('skills', []) if sk.get('skill') in {'change_tip', 'aspirate', 'dispense'}
                ],
                'buttons': [
                    sk['args'].get('button')
                    for sk in op.get('skills', []) if sk.get('skill') == 'press_button'
                ],
            }
            for op in protocol.get('operations', [])
        ],
    }
    return json.dumps(digest, indent=2, ensure_ascii=False)


CRITIC_SCHEMA = {
    'type': 'object',
    'required': ['approved', 'fidelity_score_1_to_5', 'anti_template_score_1_to_5', 'strengths', 'issues'],
    'properties': {
        'approved': {'type': 'boolean'},
        'fidelity_score_1_to_5': {'type': 'integer'},
        'anti_template_score_1_to_5': {'type': 'integer'},
        'strengths': {'type': 'array', 'items': {'type': 'string'}},
        'issues': {'type': 'array', 'items': {'type': 'string'}},
    },
}


async def convert_single_paper(
    paper: dict,
    *,
    device_guide: str,
    labware_guide: str,
    protocol_schema: dict,
    max_repair_rounds: int,
    model_tier: str,
) -> dict:
    pmcid = paper['pmcid']
    t0 = time.time()
    try:
        methods_text = paper.get('methods_text', '').strip()
        if len(methods_text) < 350:
            return {'pmcid': pmcid, 'status': 'skipped_no_methods', 'methods_chars': len(methods_text)}

        # --- AGENT 1: Protocol Extractor (cached locally once extracted!) ---
        ext_cache_p = EXT_CACHE_DIR / f'{pmcid}.json'
        if ext_cache_p.exists():
            extraction = json.loads(ext_cache_p.read_text(encoding='utf-8'))
        else:
            ext_prompt = (
                f"You are Agent 1 (Scientific Protocol Extractor) for ScienceGym, an academic robotics manipulation simulator.\n"
                f"Read this published paper's Abstract and Methods and extract the high-level robotic laboratory automation workflow "
                f"(manipulating inert substrates, buffer vials, microplates, optical standards, and tabletop lab instruments).\n\n"
                f"PAPER: {paper['title']} ({paper['journal']} {paper['year']}, DOI: {paper['doi']}, PMCID: {pmcid}, Discipline: {paper['discipline']})\n"
                f"ABSTRACT:\n{paper['abstract']}\n\n"
                f"METHODS:\n{methods_text[:11000]}\n\n"
                f"Extract concrete substrates/vessels/specimens, instruments, quantitative machine settings (temperatures, rpm, "
                f"wavelengths, voltages, volumes, durations), control/reference runs, and brief Methods excerpts. "
                f"For biological or chemical studies, abstract any hazardous agents into generic safe buffer/assay sample vials suitable for robotic simulation. "
                f"Set is_experimental_paper=false ONLY if the paper is purely computational/theoretical with zero physical lab work."
            )
            extraction = await agent(
                ext_prompt,
                schema=EXTRACTOR_SCHEMA,
                role=f'Extractor {pmcid}',
                model=model_tier,
            )
            ext_cache_p.write_text(json.dumps(extraction, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        if not extraction.get('is_experimental_paper', True):
            return {'pmcid': pmcid, 'status': 'skipped_theoretical', 'summary': extraction.get('paper_summary', '')}

        # --- AGENT 2+3: Stateful Lab Architect & Protocol Compiler ---
        arch_system = (
            "You are Agent 2+3 (Lab Architect & Executable Protocol Compiler) for ScienceGym, a benign MuJoCo/Isaac Sim "
            "robotic manipulation benchmark. Compile the paper's experimental automation sequence into a STRICT executable JSON protocol "
            "using safe simulated labware (generic buffer vials, microplates, coupons, wafers) and tabletop instruments.\n\n"
            "CRITICAL PHYSICAL & DEVICE CONTRACT RULES (follow 100% so verification passes on Round 1!):\n"
            "1. `paper_id`: snake_case starting with `p_` + lowercase pmcid + short 2-3 word slug (e.g. `p_pmc11530694_tin_perovskite`).\n"
            "2. `stations`: 3 distinct workstations (e.g., `ws_prep`, `ws_process`, `ws_measure`), MAX 2 devices per station!\n"
            "3. `devices`: 3 to 5 devices, EVERY `device_type` MUST come from this exact catalog:\n"
            f"{device_guide}\n\n"
            "4. `specimens`: 3 to 5 concrete paper-specific specimens/reagents/standards. `kind` MUST be one of:\n"
            f"   {labware_guide}\n"
            "   - At least one specimen MUST have `is_reference=true` (used for BACKGROUND/BASELINE/CAL if any device has req_bg=True!) OR `is_control=true`.\n"
            "   - Keep `mass_kg` realistic (0.02 - 0.5 kg).\n"
            "5. `operations`: 4 to 6 sequential, authentic long-horizon operations matching the paper's real stages.\n"
            "   - NEVER hold 2 objects at the same time (must work on BOTH 1-arm mobile_manipulator/Panda AND 2-arm humanoids!).\n"
            "   - ALWAYS `navigate` to a station before `pick`, `place`, `open`, `close`, `mount`, `unmount`, `press_button`, `change_tip`, `aspirate`, `dispense` at that station!\n"
            "   - If a device has `has_lid=True`: you MUST `open` before `mount`/`unmount`, `close` before `press_button` (START/SAMPLE/BACKGROUND/BASELINE/ACQUIRE), and leave ALL lids CLOSED at the end of the experiment!\n"
            "   - If a device has `req_cal=True`: press its calibration button (`CAL`/`ALIGN`/`TARE`/`ZERO` from its `buttons` list!) BEFORE running a sample measurement, and list it in `requires_calibration_of` on the measurement op.\n"
            "   - If a device has `req_bg=True`: first mount a specimen with `is_reference=true`, close lid, press `BACKGROUND` or `BASELINE` (check its exact `buttons` list!), wait, open, unmount, close, place reference back, and mark that op `control_role='reference'` (and list that device in `requires_background_of` on subsequent sample ops).\n"
            "   - After EVERY `mount` + process + `read_instrument`: ALWAYS `unmount` the specimen, `close` the lid if `has_lid=True`, and `place` the specimen back on its station so at experiment closeout ALL ports are unloaded, ALL lids are closed, and robot hands are EMPTY!\n"
            "   - For wet-lab liquid handling (`pipetting_station` / dosing / reagent mixing): use authentic `change_tip` -> `aspirate(source_id, volume_ul, reagent)` -> `dispense(target_id, volume_ul)` -> `change_tip` (ALWAYS `change_tip` before switching to a different reagent to pass the cross-contamination guard!) AND populate `initial_liquids_ul` with sufficient stock volumes (>= aspirated volume)!\n"
            "   - EXACT SKILL ARGUMENT KEYS:\n"
            "       * navigate: {\"station_id\": \"ws_...\"}\n"
            "       * pick: {\"object_id\": \"<specimen_id or tool_id>\"}\n"
            "       * place: {\"object_id\": \"<specimen_id or tool_id>\", \"station_id\": \"ws_...\"}\n"
            "       * open / close: {\"device_id\": \"<device_id>\"}\n"
            "       * mount / unmount: {\"object_id\": \"<specimen_id>\", \"device_id\": \"<device_id>\"}\n"
            "       * press_button: {\"device_id\": \"<device_id>\", \"button\": \"<EXACT button from catalog>\"}\n"
            "       * set_parameter: {\"device_id\": \"<device_id>\", \"key\": \"<param_name>\", \"value\": <number or string>}\n"
            "       * wait_process: {\"device_id\": \"<device_id>\", \"duration_s\": <1.0..3.0>}\n"
            "       * read_instrument: {\"device_id\": \"<device_id>\"}\n"
            "       * change_tip: {\"device_id\": \"<pipetting_station device_id>\"}\n"
            "       * aspirate: {\"source_id\": \"<vial specimen_id>\", \"volume_ul\": <float>, \"reagent\": \"<reagent_key matching initial_liquids_ul>\"}\n"
            "       * dispense: {\"target_id\": \"<target vessel specimen_id>\", \"volume_ul\": <float>}\n"
            "   - Include realistic `set_parameter(device_id, key, value)` steps with real quantitative numbers from the paper's Methods!\n"
            "   - Every op MUST cite a real `methods_evidence` quote from the paper.\n"
            "   - `required_controls` must contain ONLY control_role strings actually set on operations in `operations`.\n"
        )
        architect = agent(arch_system, role=f'Architect {pmcid}', model=model_tier)

        build_prompt = (
            f"Compile this paper into a complete executable ScienceGym JSON protocol:\n"
            f"Metadata: pmcid={pmcid}, doi={paper['doi']}, discipline={paper['discipline']}, "
            f"journal={paper['journal']}, year={paper['year']}, title={paper['title']}\n\n"
            f"Agent 1 Scientific Extraction:\n{json.dumps(extraction, indent=2, ensure_ascii=False)}\n\n"
            f"Build a rich, authentic 4-6 stage long-horizon protocol with concrete parameters, controls, and clean closeout."
        )
        protocol = await architect(build_prompt, protocol_schema)

        # --- AGENT 4: Deterministic Dual-Mode Verification + Closed-Loop Self-Repair ---
        round_1_passed = False
        repair_rounds = 0
        ver = await _verify_protocol_async(protocol)
        if ver['passed']:
            round_1_passed = True
        else:
            for r_idx in range(1, max_repair_rounds + 1):
                repair_rounds = r_idx
                repair_prompt = (
                    "Agent 4 (Dual-Mode Physics & Semantic Contract Verifier) REJECTED your protocol with these EXACT errors:\n"
                    + '\n'.join(f'  - {e}' for e in ver['errors'])
                    + "\n\nFix ALL of these issues cleanly while preserving scientific authenticity and all quantitative parameters from the paper, "
                    "and return the complete repaired JSON protocol."
                )
                protocol = await architect(repair_prompt, protocol_schema)
                ver = await _verify_protocol_async(protocol)
                if ver['passed']:
                    break

        if not ver['passed']:
            del architect
            return {
                'pmcid': pmcid,
                'status': 'failed_verification',
                'round_1_passed': False,
                'repair_rounds': repair_rounds,
                'errors': ver['errors'][:6],
                'wall_s': round(time.time() - t0, 1),
            }

        # --- AGENT 5: Scientific Fidelity & Anti-Template QA Critic (Lossless full-protocol digest!) ---
        critic_prompt = (
            f"You are Agent 5 (Scientific Fidelity & Anti-Template QA Critic) for ScienceGym.\n"
            f"Audit this COMPLETE, dual-mode physics-verified robotic experiment protocol digest against the original paper's Methods.\n"
            f"Note: ScienceGym abstracts a full paper into 4-6 robotic automation stages mapped onto its 33-device modular catalog "
            f"(so co-parameterizing an unlisted specialty tool onto the closest catalog instrument and noting it in `declared_unknowns` is valid and expected). "
            f"Focus strictly on: (a) faithful preservation of the paper's real experimental sequence & quantitative parameters, "
            f"(b) real paper-specific specimens/reagents/controls without invented contradictory values, and (c) non-template craftsmanship.\n"
            f"Score 1-5 on `fidelity_score_1_to_5` and `anti_template_score_1_to_5`; set `approved=true` when fidelity >= 4 and anti_template >= 4.\n\n"
            f"ORIGINAL PAPER: {paper['title']} ({paper['journal']} {paper['year']})\n"
            f"METHODS EXCERPT:\n{methods_text[:5500]}\n\n"
            f"COMPLETE VERIFIED PROTOCOL DIGEST:\n{_compact_protocol_digest(protocol)}"
        )
        critique = await agent(
            critic_prompt,
            schema=CRITIC_SCHEMA,
            role=f'Critic {pmcid}',
            model=model_tier,
        )
        initial_fidelity = int(critique.get('fidelity_score_1_to_5', 0))
        initial_anti_template = int(critique.get('anti_template_score_1_to_5', 0))

        critic_refined = False
        if not critique.get('approved', True) or initial_fidelity < 4:
            refine_prompt = (
                f"Agent 5 (Scientific QA Critic) scored your protocol fidelity={initial_fidelity}/5, "
                f"anti_template={initial_anti_template}/5 and flagged these scientific fidelity issues:\n"
                + '\n'.join(f'  - {iss}' for iss in critique.get('issues', []))
                + "\n\nUpgrade the protocol to fix ALL scientific fidelity issues while keeping 100% dual-mode physical verifiability."
            )
            refined_proto = await architect(refine_prompt, protocol_schema)
            ver2 = await _verify_protocol_async(refined_proto)
            # Give refined protocol 1 fast verification repair round if it had a minor skill/lid typo
            if not ver2['passed']:
                fix2_prompt = (
                    "Your scientifically refined protocol had these Agent 4 verification errors:\n"
                    + '\n'.join(f'  - {e}' for e in ver2['errors'])
                    + "\nFix these technical errors while keeping ALL your scientific fidelity improvements."
                )
                refined_proto = await architect(fix2_prompt, protocol_schema)
                ver2 = await _verify_protocol_async(refined_proto)
            if ver2['passed']:
                protocol = refined_proto
                ver = ver2
                critic_refined = True
                critique = await agent(
                    f"Re-audit the COMPLETE refined protocol digest for {paper['title']}:\n{_compact_protocol_digest(protocol)}",
                    schema=CRITIC_SCHEMA,
                    role=f'Re-Critic {pmcid}',
                    model=model_tier,
                )

        del architect

        pid = ver['metrics']['paper_id']
        protocol['paper_id'] = pid
        protocol['provenance'] = {
            'framework': 'ScienceGym-Antigravity-5Agent-v1',
            'model_tier': model_tier,
            'round_1_passed': round_1_passed,
            'repair_rounds': repair_rounds,
            'critic_refined': critic_refined,
            'initial_critic_fidelity': initial_fidelity,
            'initial_critic_anti_template': initial_anti_template,
            'critic_approved': bool(critique.get('approved', True)),
            'critic_fidelity_score': int(critique.get('fidelity_score_1_to_5', 0)),
            'critic_anti_template_score': int(critique.get('anti_template_score_1_to_5', 0)),
            'verification_metrics': ver['metrics'],
        }
        out_path = OUT_DIR / f'{pid}.json'
        out_path.write_text(json.dumps(protocol, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

        return {
            'pmcid': pmcid,
            'paper_id': pid,
            'discipline': paper['discipline'],
            'journal': paper['journal'],
            'year': paper['year'],
            'status': 'certified',
            'round_1_passed': round_1_passed,
            'repair_rounds': repair_rounds,
            'critic_approved': bool(critique.get('approved', True)),
            'fidelity_score': int(critique.get('fidelity_score_1_to_5', 0)),
            'anti_template_score': int(critique.get('anti_template_score_1_to_5', 0)),
            'operations': ver['metrics']['operations'],
            'raw_skill_steps': ver['metrics']['raw_skill_steps'],
            'hybrid_fixed_arms': ver['metrics']['hybrid_plan']['fixed_arm_count'],
            'hybrid_handoffs': ver['metrics']['hybrid_plan']['handoff_count'],
            'hybrid_fixed_ratio': ver['metrics']['hybrid_plan']['fixed_step_ratio'],
            'wall_s': round(time.time() - t0, 1),
        }
    except Exception as exc:
        return {'pmcid': pmcid, 'status': 'error', 'error': str(exc), 'wall_s': round(time.time() - t0, 1)}


# --- Main Workflow Entrypoint ---
batch_size = int(args.get('batch_size', 10))
max_repair_rounds = int(args.get('max_repair_rounds', 3))
model_tier = str(args.get('model_tier', 'flash'))
skip_existing = bool(args.get('skip_existing', True))

existing_pmcids: set[str] = set()
skipped_map: dict[str, str] = {}
if SKIP_FILE.exists():
    try:
        skipped_map = json.loads(SKIP_FILE.read_text(encoding='utf-8'))
    except Exception:
        skipped_map = {}
if skip_existing:
    existing_pmcids.update(skipped_map.keys())
    for p in OUT_DIR.glob('*.json'):
        if p.stem in {'index', 'conversion_metrics'}:
            continue
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
            if d.get('pmcid'):
                existing_pmcids.add(str(d['pmcid']))
        except Exception:
            pass

phase('Fetch Full PMC Methods & Catalog Schema')
cat = await _run_cli('catalog_guide')
papers = await _run_cli('fetch_batch', '--batch-size', str(batch_size), '--exclude-json', json.dumps(sorted(existing_pmcids)))
with_methods = []
for p in papers:
    if p.get('methods_chars', 0) >= 350:
        with_methods.append(p)
    else:
        skipped_map[str(p['pmcid'])] = 'no_methods'
log(f'Fetched full Methods text for {len(with_methods)}/{len(papers)} diverse OA papers (skipping {len(existing_pmcids)} certified/skipped).')

phase('5-Agent Closed-Loop Paper-to-Robot Synthesis')
results = await parallel(
    with_methods,
    lambda p: convert_single_paper(
        p,
        device_guide=cat['device_guide'],
        labware_guide=cat['labware_guide'],
        protocol_schema=cat['protocol_schema'],
        max_repair_rounds=max_repair_rounds,
        model_tier=model_tier,
    ),
)

# Record skipped / safety-filtered / theoretical / unverified PMCIDs so future batches move cleanly to fresh papers
for r in results:
    if r.get('status') in {'skipped_no_methods', 'skipped_theoretical', 'error', 'failed_verification'}:
        skipped_map[str(r['pmcid'])] = str(r.get('status'))
SKIP_FILE.write_text(json.dumps(skipped_map, indent=2) + '\n', encoding='utf-8')

phase('Aggregate Certified Benchmark Manifest & Metrics')
certified = [r for r in results if r.get('status') == 'certified']
r1_pass = sum(1 for r in certified if r.get('round_1_passed'))
log(f'Batch certified: {len(certified)}/{len(results)} (Pass@1={r1_pass}/{len(results)}, Closed-Loop Pass@3={len(certified)}/{len(results)})')

all_compiled = []
for p in sorted(OUT_DIR.glob('*.json')):
    if p.stem in {'index', 'conversion_metrics'}:
        continue
    d = json.loads(p.read_text(encoding='utf-8'))
    prov = d.get('provenance', {})
    vm = prov.get('verification_metrics', {})
    hp = vm.get('hybrid_plan', {})
    all_compiled.append({
        'paper_id': d['paper_id'],
        'pmcid': d.get('pmcid', ''),
        'doi': d.get('doi', ''),
        'discipline': d.get('discipline', ''),
        'journal': d.get('journal', ''),
        'year': d.get('year', 0),
        'title': d.get('title', ''),
        'operations': len(d.get('operations', [])),
        'round_1_passed': prov.get('round_1_passed', False),
        'repair_rounds': prov.get('repair_rounds', 0),
        'fidelity_score': prov.get('critic_fidelity_score', 0),
        'anti_template_score': prov.get('critic_anti_template_score', 0),
        'hybrid_fixed_arms': hp.get('fixed_arm_count', 0),
        'hybrid_handoffs': hp.get('handoff_count', 0),
        'hybrid_fixed_ratio': hp.get('fixed_step_ratio', 0.0),
    })

index_doc = {
    'schema': 'sciencegym.compiled_100_index.v1',
    'total_certified_papers': len(all_compiled),
    'pass_at_1_count': sum(1 for x in all_compiled if x['round_1_passed']),
    'mean_fidelity_score': round(sum(x['fidelity_score'] for x in all_compiled) / max(1, len(all_compiled)), 2),
    'mean_anti_template_score': round(sum(x['anti_template_score'] for x in all_compiled) / max(1, len(all_compiled)), 2),
    'papers': all_compiled,
}
(OUT_DIR / 'index.json').write_text(json.dumps(index_doc, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

print(json.dumps({
    'batch_results': results,
    'cumulative_certified': len(all_compiled),
    'pass_at_1_count': index_doc['pass_at_1_count'],
    'mean_fidelity': index_doc['mean_fidelity_score'],
    'mean_anti_template': index_doc['mean_anti_template_score'],
}, indent=2, ensure_ascii=False))
