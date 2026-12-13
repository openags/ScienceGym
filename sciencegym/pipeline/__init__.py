"""ScienceGym Multi-Agent Paper-to-Robot-Experiment Conversion Pipeline.

Provides:
  - `pmc_fetcher`: Full-text NCBI PMC JATS XML Methods fetcher & local cache
  - `protocol_schema`: Strict JSON schema + compiler from multi-agent JSON -> `PaperTaskSpec`
  - `verifier_gate`: Deterministic dual-mode (`all_mobile` + `hybrid_workcell`) physics,
    semantic-contract, wet-lab conservation, and OpenUSD/MuJoCo verification gate with
    structured self-repair diagnostics
"""
from sciencegym.pipeline.pmc_fetcher import fetch_pmc_methods, load_candidate_pool, select_diverse_candidates
from sciencegym.pipeline.protocol_schema import (
    AGENT_PROTOCOL_JSON_SCHEMA,
    compile_protocol_dict_to_task_spec,
    validate_protocol_dict,
)
from sciencegym.pipeline.verifier_gate import verify_compiled_paper_file, verify_protocol_dict

__all__ = [
    'fetch_pmc_methods',
    'load_candidate_pool',
    'select_diverse_candidates',
    'AGENT_PROTOCOL_JSON_SCHEMA',
    'validate_protocol_dict',
    'compile_protocol_dict_to_task_spec',
    'verify_protocol_dict',
    'verify_compiled_paper_file',
]
