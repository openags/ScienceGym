"""Subprocess CLI bridge for ScienceGym's Multi-Agent Workflow (isolated from workflow interpreter site-packages)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sciencegym.assets.labware_catalog import LABWARE_CATALOG
from sciencegym.devices.catalog import DEVICE_CATALOG
from sciencegym.pipeline.pmc_fetcher import fetch_pmc_methods, select_diverse_candidates
from sciencegym.pipeline.protocol_schema import AGENT_PROTOCOL_JSON_SCHEMA
from sciencegym.pipeline.verifier_gate import verify_protocol_dict


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('catalog_guide')

    p_fetch = sub.add_parser('fetch_batch')
    p_fetch.add_argument('--batch-size', type=int, default=10)
    p_fetch.add_argument('--exclude-json', default='[]')

    p_ver = sub.add_parser('verify_json')
    p_ver.add_argument('--input-file', required=True)
    p_ver.add_argument('--run-mujoco', action='store_true')

    args = ap.parse_args()

    if args.cmd == 'catalog_guide':
        dev_lines = [
            f'- {dt}: {sp.display_name} | has_lid={sp.has_lid} | req_cal={sp.requires_calibration} '
            f'| req_bg={sp.requires_background_before_sample} | buttons={list(sp.default_buttons)}'
            for dt, sp in sorted(DEVICE_CATALOG.items())
        ]
        print(json.dumps({
            'device_guide': '\n'.join(dev_lines),
            'labware_guide': ', '.join(sorted(LABWARE_CATALOG.keys())),
            'protocol_schema': AGENT_PROTOCOL_JSON_SCHEMA,
        }, ensure_ascii=True))
        return

    if args.cmd == 'fetch_batch':
        excl = set(json.loads(args.exclude_json))
        cands = select_diverse_candidates(args.batch_size, exclude_pmcids=excl, prefer_recent=True)
        papers = fetch_pmc_methods(cands)
        print(json.dumps(papers, ensure_ascii=True))
        return

    if args.cmd == 'verify_json':
        rec = json.loads(Path(args.input_file).read_text(encoding='utf-8'))
        res = verify_protocol_dict(rec, run_mujoco=args.run_mujoco, test_all_mobile_morphologies=True)
        print(json.dumps(res, ensure_ascii=True))
        return


if __name__ == '__main__':
    main()
