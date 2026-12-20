"""Subprocess CLI bridge for ScienceGym Paper-to-Robot v2 (Full-Text XML + SI PDF Zero-Truncation)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sciencegym.assets.articulated_contract import load_articulated_instrument
from sciencegym.assets.labware_catalog import LABWARE_CATALOG, LABWARE_VARIANTS, get_labware_spec
from sciencegym.devices.catalog import DEVICE_CATALOG
from sciencegym.pipeline.pmc_full_ingestor_v2 import (
    FULLTEXT_CACHE_DIR,
    ingest_full_paper_with_si,
    verify_quote_in_package,
)
from sciencegym.pipeline.protocol_schema import AGENT_PROTOCOL_JSON_SCHEMA
from sciencegym.pipeline.verifier_gate import verify_protocol_dict


def _is_raw_numeric_or_sequence_dump(text: str) -> bool:
    """Detect non-prose raw data pages (DFT XYZ coordinate dumps, giant nucleotide/numeric tables) while keeping ALL prose."""
    if len(text) < 400:
        return False
    # Count alphabetic English words >= 4 letters vs total tokens
    toks = text.split()
    if len(toks) < 60:
        return False
    num_or_code = sum(
        1 for t in toks
        if any(ch.isdigit() for ch in t) or len(t) > 28 or t.strip('.,;:|()[]').replace('-', '').replace('+', '').isdigit()
    )
    prose_words = sum(1 for t in toks if t.isalpha() and 3 <= len(t) <= 18)
    # Only skip if overwhelmingly numeric/sequence (>78%) AND almost no prose words (<12%)
    return (num_or_code / len(toks) > 0.78) and (prose_words / len(toks) < 0.12)


def _build_chunks_for_package(pkg: dict[str, Any], max_chunk_chars: int = 24000) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Split 100% of Main Text and ALL prose/experimental SI PDF/DOCX pages into lossless chunks."""
    chunks: list[dict[str, Any]] = []
    skipped_raw_data: list[str] = []

    # 1. Main Text chunks (never drop a single section, figure, or table!)
    cur_lines: list[str] = [f"# TITLE: {pkg['title']}", f"# ABSTRACT\n{pkg.get('abstract', '')}"]
    cur_len = sum(len(x) for x in cur_lines)
    cur_sources: list[str] = ['Abstract']

    def _flush(kind: str) -> None:
        nonlocal cur_lines, cur_len, cur_sources
        if cur_lines:
            chunks.append({
                'chunk_id': f'{kind}_{len(chunks)+1:02d}',
                'kind': kind,
                'sources': list(cur_sources),
                'text': '\n\n'.join(cur_lines),
                'chars': cur_len,
            })
            cur_lines = []
            cur_len = 0
            cur_sources = []

    for sec in pkg.get('sections', []):
        block = f"## [MainText:{sec['section_path']}]\n{sec['text']}"
        if cur_len + len(block) > max_chunk_chars and cur_lines:
            _flush('main_text')
        cur_lines.append(block)
        cur_len += len(block)
        cur_sources.append(f"MainText:{sec['section_path']}")

    for fig in pkg.get('figures', []):
        lbl = fig.get('label') or fig.get('fig_id') or 'Figure'
        block = f"## [Figure:{lbl}]\n{fig.get('caption', '')}"
        if cur_len + len(block) > max_chunk_chars and cur_lines:
            _flush('main_text')
        cur_lines.append(block)
        cur_len += len(block)
        cur_sources.append(f'Figure:{lbl}')

    for tbl in pkg.get('tables', []):
        lbl = tbl.get('label') or tbl.get('table_id') or 'Table'
        block = f"## [Table:{lbl}]\n{tbl.get('caption', '')}\n{tbl.get('markdown', '')}"
        if cur_len + len(block) > max_chunk_chars and cur_lines:
            _flush('main_text')
        cur_lines.append(block)
        cur_len += len(block)
        cur_sources.append(f'Table:{lbl}')

    _flush('main_text')

    # 2. Supplementary Information chunks (ALL PDF/DOCX experimental pages; skip pure Excel SourceData/numeric dumps)
    for doc in pkg.get('si_documents', []):
        fn = doc.get('filename', 'SI')
        fmt = doc.get('format', '')
        cap_low = str(doc.get('caption', '')).lower()
        if fmt == 'xlsx' and ('source data' in cap_low or 'source_data' in fn.lower() or 'dataset' in cap_low):
            skipped_raw_data.append(f'SI:{fn} (raw numeric source-data spreadsheet)')
            continue
        for pg in doc.get('pages', []):
            txt = (pg.get('text') or '').strip()
            if len(txt) < 30:
                continue
            pnum = pg.get('page', 1)
            if _is_raw_numeric_or_sequence_dump(txt):
                skipped_raw_data.append(f'SI:{fn} p.{pnum} (raw numeric/coordinate/sequence dump)')
                continue
            block = f"## [SI:{fn} p.{pnum}]\n{txt}"
            if cur_len + len(block) > max_chunk_chars and cur_lines:
                _flush('si_doc')
            cur_lines.append(block)
            cur_len += len(block)
            cur_sources.append(f'SI:{fn} p.{pnum}')
        _flush('si_doc')

    manifest = {
        'total_chunks': len(chunks),
        'main_text_chunks': sum(1 for c in chunks if c['kind'] == 'main_text'),
        'si_chunks': sum(1 for c in chunks if c['kind'] == 'si_doc'),
        'total_chunk_chars': sum(c['chars'] for c in chunks),
        'skipped_raw_data_pages': skipped_raw_data,
    }
    return chunks, manifest


def _audit_quotes(rec: dict[str, Any], pkg: dict[str, Any]) -> dict[str, Any]:
    """Programmatically verify every operation's methods_evidence and every scientific_target's source_quote."""
    op_checks: list[dict[str, Any]] = []
    for op in rec.get('operations', []):
        q = str(op.get('methods_evidence', '')).strip()
        chk = verify_quote_in_package(q, pkg)
        op_checks.append({
            'op_id': op.get('op_id'),
            'claimed_location': op.get('source_location', ''),
            'quote_preview': q[:120],
            'found': chk['found'],
            'match_mode': chk['match_mode'],
            'verified_source': chk['source'],
        })

    tgt_checks: list[dict[str, Any]] = []
    for tgt in rec.get('scientific_targets', []):
        q = str(tgt.get('source_quote', '')).strip()
        chk = verify_quote_in_package(q, pkg)
        tgt_checks.append({
            'target_id': tgt.get('target_id'),
            'claimed_location': tgt.get('source_location', ''),
            'quote_preview': q[:120],
            'found': chk['found'],
            'match_mode': chk['match_mode'],
            'verified_source': chk['source'],
        })

    all_c = op_checks + tgt_checks
    n_ok = sum(1 for x in all_c if x['found'])
    n_tot = len(all_c)
    rate = (n_ok / n_tot) if n_tot else 0.0
    return {
        'verified_count': n_ok,
        'total_quotes': n_tot,
        'verbatim_match_rate': round(rate, 4),
        'op_checks': op_checks,
        'target_checks': tgt_checks,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)

    sub.add_parser('catalog_guide_v2')

    p_ing = sub.add_parser('ingest_v2')
    p_ing.add_argument('--candidate-json', required=True)
    p_ing.add_argument('--chunk-chars', type=int, default=18000)

    p_ver = sub.add_parser('verify_v2')
    p_ver.add_argument('--input-file', required=True)
    p_ver.add_argument('--pkg-file', required=True)
    p_ver.add_argument('--run-mujoco', action='store_true')

    args = ap.parse_args()

    if args.cmd == 'catalog_guide_v2':
        dev_lines = []
        for dt, sp in sorted(DEVICE_CATALOG.items()):
            art = load_articulated_instrument(dt)
            art_tag = f"ARTICULATED({art['commercial_model']})" if art else 'generic_class'
            lid, buttons = sp.has_lid, list(sp.default_buttons)
            if art and art.get('operation_model'):
                import xml.etree.ElementTree as ET
                model = ET.parse(art['_operation_path'])
                joints = [j.get('name') for j in model.iter() if j.tag in ('joint', 'freejoint')]
                sites = [s.get('name') for s in model.iter('site')]
                art_tag += f" passive_joints={joints} interaction_sites={sites}"
                door = art.get('door_mechanism') or {}
                lid = bool(door or art['operation_model'].get('cover_joint'))
                buttons = list(dict.fromkeys([*(art.get('control_faces') or {}),
                                              *(door.get('control_faces') or {}),
                                              *art['operation_model'].get('controls', {})]))
            acc = f"accepted_labware={list(sp.accepted_labware_kinds)}" if sp.accepted_labware_kinds else 'accepted_labware=any_general'
            ap_str = f"aperture={sp.port_aperture_mm}mm" if sp.port_aperture_mm else ''
            dev_lines.append(
                f"- {dt}: {sp.display_name} [{art_tag}] | has_lid={lid} | req_cal={sp.requires_calibration} "
                f"| req_bg={sp.requires_background_before_sample} | buttons={buttons} | {acc} {ap_str}"
            )
        lw_lines = [
            f"- {k}: {sp.display_name} ({sp.default_size_m[0]*1000:.0f}x{sp.default_size_m[1]*1000:.0f}x{sp.default_size_m[2]*1000:.0f} mm)"
            for k, sp in sorted(LABWARE_CATALOG.items())
        ]
        lw_lines.append(
            'Manufacturer labware: set scientific_properties.labware_variant, keep the parent kind, '
            'and use the listed empty mass_kg. Build the matching instrument before simulation. '
            'These variants describe dry mechanical assemblies; they do not model liquid mass or flow.'
        )
        for variant, (parent, builder, *_rest) in sorted(LABWARE_VARIANTS.items()):
            sp = get_labware_spec(parent, variant)
            size_mm = 'x'.join(f'{v * 1000:g}' for v in sp.default_size_m)
            lw_lines.append(
                f'- {variant}: {sp.display_name} | kind={parent} | size={size_mm} mm '
                f'| mass_kg={sp.default_mass_kg:g} | builder=assets/{builder}/build_asset.py'
            )
        print(json.dumps({
            'device_guide': '\n'.join(dev_lines),
            'labware_guide': '\n'.join(lw_lines),
            'protocol_schema': AGENT_PROTOCOL_JSON_SCHEMA,
        }, ensure_ascii=True))
        return

    if args.cmd == 'ingest_v2':
        cand = json.loads(args.candidate_json)
        pkg = ingest_full_paper_with_si(cand, cache_dir=FULLTEXT_CACHE_DIR)
        pkg_path = FULLTEXT_CACHE_DIR / pkg['pmcid'] / 'full_package.json'
        if pkg.get('status') == 'ready':
            chunks, chunk_manifest = _build_chunks_for_package(pkg, max_chunk_chars=args.chunk_chars)
        else:
            chunks, chunk_manifest = [], {}
        print(json.dumps({
            'status': pkg.get('status'),
            'pmcid': pkg.get('pmcid'),
            'doi': pkg.get('doi', ''),
            'journal': pkg.get('journal', ''),
            'year': pkg.get('year', 0),
            'discipline': pkg.get('discipline', ''),
            'title': pkg.get('title', ''),
            'abstract': pkg.get('abstract', ''),
            'stats': pkg.get('stats', {}),
            'chunk_manifest': chunk_manifest,
            'si_files': [
                {'filename': d['filename'], 'format': d['format'], 'pages': d['num_pages'], 'chars': d['total_chars']}
                for d in pkg.get('si_documents', [])
            ],
            'pkg_file': str(pkg_path),
            'chunks': chunks,
        }, ensure_ascii=True))
        return

    if args.cmd == 'verify_v2':
        rec = json.loads(Path(args.input_file).read_text(encoding='utf-8'))
        rec['schema_version'] = 'cns_v2'
        pkg = json.loads(Path(args.pkg_file).read_text(encoding='utf-8'))
        ver = verify_protocol_dict(rec, run_mujoco=args.run_mujoco, test_all_mobile_morphologies=True)
        q_audit = _audit_quotes(rec, pkg)
        errors = list(ver.get('errors', []))

        # Hard v2 evidence gates: >= 1 scientific target AND >= 80% programmatic verbatim match!
        if not rec.get('scientific_targets'):
            errors.append('cns_v2 requires >= 1 paper-bound quantitative `scientific_targets` entry grounded in Main Text or SI')
        missing_q = [x for x in (q_audit['op_checks'] + q_audit['target_checks']) if not x['found']]
        if q_audit['verbatim_match_rate'] < 0.80:
            errors.append(
                f"Programmatic verbatim quote verification FAILED ({q_audit['verified_count']}/{q_audit['total_quotes']} = "
                f"{100*q_audit['verbatim_match_rate']:.1f}% < 80%): missing={[m.get('op_id') or m.get('target_id') for m in missing_q]}"
            )
        ver['errors'] = errors
        ver['passed'] = (len(errors) == 0)
        ver['quote_audit'] = q_audit
        print(json.dumps(ver, ensure_ascii=True))
        return


if __name__ == '__main__':
    main()
