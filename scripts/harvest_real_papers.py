#!/usr/bin/env python3
"""Harvest real Open-Access experimental papers from NCBI PMC across 10 scientific disciplines.

Builds the 1,000-paper ScienceGym corpus (`tasks/corpus_1000/`) combining:
  - 45 curated gold-standard papers (44 frozen explorer families + microplate_workflow)
  - 955 newly harvested real peer-reviewed Open-Access experimental papers with full JATS XML
    Methods grounding (DOIs, PMCIDs, instruments, parameters, specimens, verbatim evidence sentences).

Strictly rejects non-experimental, clinical survey, or insufficient-Methods papers.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym.schema.methods_parser import extract_methods_from_jats_article, parse_methods_to_paper_record

ES_URL = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi'
EF_URL = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi'

TOP_JOURNALS = (
    '("Nature Communications"[Journal] OR "Science Advances"[Journal] OR '
    '"Nature"[Journal] OR "Science"[Journal] OR '
    '"Nature Methods"[Journal] OR "Nature Protocols"[Journal] OR '
    '"Nature Materials"[Journal] OR "Nature Physics"[Journal] OR '
    '"Nature Chemistry"[Journal] OR "Nature Electronics"[Journal] OR '
    '"Nature Energy"[Journal] OR "Nature Nanotechnology"[Journal] OR '
    '"Nature Photonics"[Journal] OR "Nature Biomedical Engineering"[Journal] OR '
    '"Communications Chemistry"[Journal] OR "Communications Materials"[Journal] OR '
    '"Communications Physics"[Journal] OR "Communications Biology"[Journal] OR '
    '"Communications Engineering"[Journal] OR "PNAS"[Journal] OR '
    '"eLife"[Journal] OR "ACS Central Science"[Journal] OR '
    '"Chemical Science"[Journal] OR "Light, Science & Applications"[Journal])'
)

# 10 experimental laboratory disciplines with high-precision PMC search queries
DISCIPLINE_QUERIES: list[tuple[str, int, str]] = [
    (
        'materials_energy', 100,
        f'{TOP_JOURNALS} AND open access[filter] AND ("spin-coated" OR "perovskite solar" OR "x-ray diffraction" OR "annealed at") AND ("methods"[Section] OR "fabrication")',
    ),
    (
        'chemistry_catalysis', 100,
        f'{TOP_JOURNALS} AND open access[filter] AND ("potentiostat" OR "cyclic voltammetry" OR "hplc" OR "nmr" OR "fume hood") AND ("synthesized" OR "catalyst")',
    ),
    (
        'photonics_optics', 95,
        f'{TOP_JOURNALS} AND open access[filter] AND ("ftir" OR "uv-vis" OR "raman" OR "optical bench" OR "spectrophotometer") AND ("laser" OR "reflectance" OR "transmittance")',
    ),
    (
        'biology_assays', 100,
        f'{TOP_JOURNALS} AND open access[filter] AND ("microplate reader" OR "96-well" OR "thermocycler" OR "centrifuged") AND ("incubated at" OR "pipetted")',
    ),
    (
        'microscopy_metrology', 95,
        f'{TOP_JOURNALS} AND open access[filter] AND ("scanning electron microscopy" OR "atomic force microscopy" OR "confocal microscopy") AND ("substrate" OR "specimen")',
    ),
    (
        'mechanical_metamaterials', 95,
        f'{TOP_JOURNALS} AND open access[filter] AND ("instron" OR "tensile testing" OR "compression test" OR "universal testing machine" OR "3d printed") AND ("metamaterial" OR "origami" OR "actuator" OR "elastomer")',
    ),
    (
        'electronics_devices', 95,
        f'{TOP_JOURNALS} AND open access[filter] AND ("probe station" OR "keithley" OR "magnetron sputtering" OR "thermal evaporation") AND ("transistor" OR "wafer" OR "sensor")',
    ),
    (
        'soft_matter_microfluidics', 95,
        f'{TOP_JOURNALS} AND open access[filter] AND ("syringe pump" OR "microfluidic" OR "hydrogel" OR "contact angle") AND ("pdms" OR "droplet" OR "wetting")',
    ),
    (
        'acoustics_thermal_cryo', 90,
        f'{TOP_JOURNALS} AND open access[filter] AND ("cryostat" OR "tube furnace" OR "anechoic chamber" OR "radiative cooling" OR "thermoelectric") AND ("measured" OR "fabricated")',
    ),
    (
        'analytical_environmental', 90,
        f'{TOP_JOURNALS} AND open access[filter] AND ("gc-ms" OR "lc-ms" OR "icp-ms" OR "analytical balance" OR "spectrophotometer") AND ("water" OR "soil" OR "aerosol" OR "adsorption" OR "filtration")',
    ),
]


def _slug(s: str, max_len: int = 28) -> str:
    toks = re.findall(r'[a-z0-9]+', s.lower())
    out = '_'.join(toks[:5])
    return out[:max_len].strip('_') or 'paper'


def _req_with_retry(session: requests.Session, url: str, params: dict[str, Any], timeout: int = 30) -> requests.Response:
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = session.get(url, params=params, timeout=timeout)
            if r.status_code == 200:
                return r
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f'HTTP request failed after retries: {url} ({last_err})')


def harvest_discipline(
    session: requests.Session,
    discipline: str,
    target_count: int,
    query: str,
    seen_dois: set[str],
    seen_pmcids: set[str],
    *,
    batch_size: int = 35,
) -> list[dict[str, Any]]:
    # Request ~3x candidate IDs so strict experimental Methods filtering still hits target_count cleanly
    retmax = max(target_count * 3, 120)
    r = _req_with_retry(session, ES_URL, {
        'db': 'pmc', 'term': query, 'retmode': 'json', 'retmax': retmax, 'sort': 'relevance',
    })
    idlist = r.json().get('esearchresult', {}).get('idlist', [])
    candidates = [pid for pid in idlist if f'PMC{pid}' not in seen_pmcids]
    accepted: list[dict[str, Any]] = []
    idx_in_disc = 0

    for start in range(0, len(candidates), batch_size):
        if len(accepted) >= target_count:
            break
        batch = candidates[start:start + batch_size]
        time.sleep(0.38)  # Respect NCBI E-utilities 3 req/s rate limit cleanly
        try:
            rf = _req_with_retry(session, EF_URL, {'db': 'pmc', 'id': ','.join(batch), 'retmode': 'xml'}, timeout=45)
            root = ET.fromstring(rf.content)
        except Exception as e:
            print(f'  [WARN] {discipline} batch {start}: {e}', flush=True)
            continue

        for art in root.findall('.//article'):
            if len(accepted) >= target_count:
                break
            meta = extract_methods_from_jats_article(art)
            if meta is None:
                continue
            doi_key = meta['doi'].lower().strip()
            pmc_key = meta['pmcid'].upper().strip()
            if doi_key in seen_dois or (pmc_key and pmc_key in seen_pmcids):
                continue

            idx_in_disc += 1
            pid = f'oa_{discipline[:6]}_{idx_in_disc:03d}_{_slug(meta["title"], 20)}'
            rec = parse_methods_to_paper_record(meta, discipline=discipline, paper_id=pid)
            if rec is None:
                continue
            seen_dois.add(doi_key)
            if pmc_key:
                seen_pmcids.add(pmc_key)
            accepted.append(rec)

        print(f'  [{discipline:24s}] scanned={min(start + batch_size, len(candidates)):3d}/{len(candidates):3d} accepted={len(accepted):3d}/{target_count}', flush=True)

    return accepted


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir', type=Path, default=REPO_ROOT / 'tasks' / 'corpus_1000')
    p.add_argument('--proxy', default='http://127.0.0.1:12450')
    p.add_argument('--target-new', type=int, default=955, help='Number of newly harvested OA papers (955 + 45 curated = 1000)')
    p.add_argument('--scale', type=float, default=1.0, help='Optional scale factor for quick smoke test (e.g. 0.05)')
    args = p.parse_args()

    out = args.output_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update({'User-Agent': 'ScienceGymBenchmarkHarvester/1.0 (https://github.com/openags/ScienceGym)'})
    if args.proxy:
        session.proxies.update({'http': args.proxy, 'https': args.proxy})

    # Seed seen DOIs from existing curated manifest if present
    seen_dois: set[str] = set()
    seen_pmcids: set[str] = set()
    existing_manifest = REPO_ROOT / 'tasks' / 'manifest.json'
    curated_count = 45
    if existing_manifest.exists():
        m = json.loads(existing_manifest.read_text(encoding='utf-8'))
        curated_count = len(m.get('families', [])) + 1  # + microplate_workflow

    all_records: list[dict[str, Any]] = []
    shard_index: list[dict[str, Any]] = []
    t0 = time.monotonic()

    for s_idx, (disc, base_target, query) in enumerate(DISCIPLINE_QUERIES, start=1):
        tgt = max(1, int(round(base_target * args.scale)))
        shard_file = out / f'shard_{s_idx:02d}_{disc}.jsonl'
        # Resume-safe: reuse already harvested valid shard if it already meets target
        if shard_file.exists():
            prev = [json.loads(line) for line in shard_file.read_text(encoding='utf-8').splitlines() if line.strip()]
            if len(prev) >= tgt:
                prev = prev[:tgt]
                for rec in prev:
                    seen_dois.add(rec['doi'].lower().strip())
                    if rec.get('pmcid'):
                        seen_pmcids.add(rec['pmcid'].upper().strip())
                all_records.extend(prev)
                shard_index.append({'shard': shard_file.name, 'discipline': disc, 'count': len(prev)})
                print(f'[CACHED] {shard_file.name}: {len(prev)} papers', flush=True)
                continue

        print(f'\n[HARVEST {s_idx:02d}/10] {disc} (target={tgt})...', flush=True)
        recs = harvest_discipline(session, disc, tgt, query, seen_dois, seen_pmcids)
        with shard_file.open('w', encoding='utf-8') as f:
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        all_records.extend(recs)
        shard_index.append({'shard': shard_file.name, 'discipline': disc, 'count': len(recs)})
        print(f'[SAVED] {shard_file.name}: {len(recs)} papers ({shard_file.stat().st_size / 1024:.1f} KB)', flush=True)

    # Top up any minor shortfall from broad Nature Communications / Science Advances experimental pool so total == curated + target_new
    desired_oa = int(round(args.target_new * args.scale))
    if len(all_records) < desired_oa:
        need = desired_oa - len(all_records)
        print(f'\n[TOP-UP] Harvesting {need} additional cross-disciplinary experimental papers...', flush=True)
        extra_q = (
            '("Nature Communications"[Journal] OR "Science Advances"[Journal]) AND open access[filter] '
            'AND ("spectrometer" OR "microscope" OR "centrifuged" OR "annealed" OR "potentiostat" OR "tensile")'
        )
        extras = harvest_discipline(session, 'interdisciplinary_lab', need, extra_q, seen_dois, seen_pmcids)
        top_file = out / 'shard_11_interdisciplinary_lab.jsonl'
        with top_file.open('w', encoding='utf-8') as f:
            for rec in extras:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        all_records.extend(extras)
        shard_index.append({'shard': top_file.name, 'discipline': 'interdisciplinary_lab', 'count': len(extras)})

    # Compute rich corpus statistics
    journal_counts: dict[str, int] = {}
    disc_counts: dict[str, int] = {}
    device_counts: dict[str, int] = {}
    labware_counts: dict[str, int] = {}
    year_counts: dict[str, int] = {}
    total_ops = 0
    for rec in all_records:
        journal_counts[rec['journal']] = journal_counts.get(rec['journal'], 0) + 1
        disc_counts[rec['discipline']] = disc_counts.get(rec['discipline'], 0) + 1
        y = str(rec.get('year', 0))
        year_counts[y] = year_counts.get(y, 0) + 1
        total_ops += len(rec['operations'])
        for op in rec['operations']:
            dt = op['device_type']
            device_counts[dt] = device_counts.get(dt, 0) + 1
        for sp in rec['specimens']:
            lw = sp['labware_type']
            labware_counts[lw] = labware_counts.get(lw, 0) + 1

    manifest = {
        'schema': 'sciencegym.corpus_1000.v1',
        'curated_gold_papers': curated_count,
        'oa_compiled_papers': len(all_records),
        'total_papers': curated_count + len(all_records),
        'unique_dois': len({r['doi'].lower() for r in all_records}),
        'total_grounded_instrument_ops': total_ops,
        'harvest_wall_seconds': round(time.monotonic() - t0, 1),
        'shards': shard_index,
        'by_discipline': dict(sorted(disc_counts.items())),
        'by_journal': dict(sorted(journal_counts.items(), key=lambda kv: -kv[1])),
        'by_year': dict(sorted(year_counts.items())),
        'by_device_type': dict(sorted(device_counts.items(), key=lambda kv: -kv[1])),
        'by_labware_type': dict(sorted(labware_counts.items(), key=lambda kv: -kv[1])),
    }
    (out / 'corpus_manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('\n=== HARVEST COMPLETE ===')
    print(json.dumps({k: v for k, v in manifest.items() if k not in ('by_journal', 'by_year')}, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
