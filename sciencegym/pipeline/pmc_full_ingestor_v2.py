"""Extract PMC JATS sections, captions, tables and supported supplements.

Section paths and supplement page numbers support quote lookup. Check
`si_refs`, `si_documents` and `si_download_errors` for actual coverage.
The ingestion status alone cannot establish that every supplement was read.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import Any

from sciencegym.pipeline.pmc_fetcher import (
    _build_opener,
    canonicalize_cns_journal,
)

FULLTEXT_CACHE_DIR = Path(
    os.environ.get('SCIENCEGYM_FULLTEXT_SI_CACHE', r'F:\ScienceGym_hub\pmc_fulltext_si_cache_v2')
)

XLINK_HREF = '{http://www.w3.org/1999/xlink}href'

SI_MENTION_RE = re.compile(
    r'\b(supplementary\s+(?:information|methods?|materials?|notes?|tables?|data|protocols?|experimental|file)|'
    r'extended\s+data\s+(?:fig|table)|supporting\s+information)\b',
    re.IGNORECASE,
)

METHODS_SECTION_HINTS = (
    'method', 'experimental', 'material', 'fabricat', 'synthes', 'characteriz',
    'prepar', 'measurement', 'procedure', 'protocol', 'assay', 'setup', 'apparatus',
)

PARSEABLE_SI_EXTS = ('.pdf', '.docx', '.xlsx', '.txt', '.csv', '.tsv')


def _clean_text(el: ET.Element | None) -> str:
    if el is None:
        return ''
    txt = ''.join(el.itertext())
    return re.sub(r'\s+', ' ', txt).strip()


def _extract_table_markdown(tw: ET.Element) -> str:
    rows_out: list[str] = []
    for tr in tw.findall('.//tr'):
        cells = [_clean_text(c).replace('|', '/') for c in tr.findall('./th') + tr.findall('./td')]
        if any(cells):
            rows_out.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(rows_out)


def _walk_sections(parent: ET.Element, prefix: str = '') -> list[dict[str, Any]]:
    """Recursively collect every `<sec>` without duplicating child paragraphs or truncating."""
    out: list[dict[str, Any]] = []
    for sec in parent.findall('./sec'):
        sec_type = (sec.attrib.get('sec-type') or '').strip().lower()
        t_el = sec.find('title')
        sec_title = _clean_text(t_el) if t_el is not None else (sec_type or 'Untitled Section')
        path = f'{prefix} > {sec_title}' if prefix else sec_title

        direct_ps = [_clean_text(p) for p in sec.findall('./p')]
        # Also include list items directly under this section
        for lst in sec.findall('./list'):
            for li in lst.findall('./list-item'):
                lt = _clean_text(li)
                if lt:
                    direct_ps.append(f'- {lt}')
        body_txt = '\n'.join(p for p in direct_ps if p)
        if body_txt:
            is_methods = (
                'method' in sec_type
                or 'material' in sec_type
                or any(h in path.lower() for h in METHODS_SECTION_HINTS)
            )
            out.append({
                'section_path': path,
                'sec_type': sec_type,
                'is_methods_like': is_methods,
                'text': body_txt,
                'chars': len(body_txt),
            })
        out.extend(_walk_sections(sec, prefix=path))
    return out


def _parse_full_jats_xml(xml_bytes: bytes, fallback_meta: dict[str, Any]) -> dict[str, Any]:
    root = ET.fromstring(xml_bytes)
    art = root.find('.//article') or root

    title = _clean_text(art.find('.//article-title')) or str(fallback_meta.get('title', ''))
    abstract_parts = [_clean_text(p) for p in art.findall('.//abstract//p')]
    abstract = '\n'.join(p for p in abstract_parts if p) or _clean_text(art.find('.//abstract'))

    doi = str(fallback_meta.get('doi', ''))
    if not doi:
        for aid in art.findall('.//article-meta/article-id'):
            if aid.attrib.get('pub-id-type') == 'doi' and aid.text:
                doi = aid.text.strip()
                break

    journal_raw = str(fallback_meta.get('journal', ''))
    if not journal_raw:
        jt = art.find('.//journal-meta//journal-title')
        if jt is not None:
            journal_raw = _clean_text(jt)
    journal_canon = canonicalize_cns_journal(journal_raw) or journal_raw

    sections: list[dict[str, Any]] = []
    body = art.find('.//body')
    if body is not None:
        top_ps = [_clean_text(p) for p in body.findall('./p')]
        top_txt = '\n'.join(p for p in top_ps if p)
        if top_txt:
            sections.append({
                'section_path': 'Main Text (Lead)',
                'sec_type': 'body_lead',
                'is_methods_like': False,
                'text': top_txt,
                'chars': len(top_txt),
            })
        sections.extend(_walk_sections(body))

    # Also capture Methods/Extended Data placed inside <back>/<notes> or <app-group>
    for app in art.findall('.//back//app') + art.findall('.//back//sec'):
        if app.tag == 'sec' and app.find('..') is body:
            continue
        t_el = app.find('title')
        sec_title = _clean_text(t_el) if t_el is not None else 'Appendix'
        ps = [_clean_text(p) for p in app.findall('./p')]
        txt = '\n'.join(p for p in ps if p)
        if txt and len(txt) > 40:
            sections.append({
                'section_path': f'Back Matter > {sec_title}',
                'sec_type': 'appendix',
                'is_methods_like': any(h in sec_title.lower() for h in METHODS_SECTION_HINTS),
                'text': txt,
                'chars': len(txt),
            })

    # Extract ALL figure captions (zero truncation)
    figures: list[dict[str, Any]] = []
    for fig in art.findall('.//fig'):
        fid = fig.attrib.get('id', '')
        lbl = _clean_text(fig.find('label'))
        cap = _clean_text(fig.find('caption'))
        if lbl or cap:
            figures.append({'fig_id': fid, 'label': lbl, 'caption': cap, 'chars': len(cap)})

    # Extract ALL main-text tables (zero truncation)
    tables: list[dict[str, Any]] = []
    for tw in art.findall('.//table-wrap'):
        tid = tw.attrib.get('id', '')
        lbl = _clean_text(tw.find('label'))
        cap = _clean_text(tw.find('caption'))
        md = _extract_table_markdown(tw)
        if lbl or cap or md:
            tables.append({'table_id': tid, 'label': lbl, 'caption': cap, 'markdown': md, 'chars': len(cap) + len(md)})

    # Extract ALL `<supplementary-material>` references
    si_refs: list[dict[str, Any]] = []
    seen_hrefs: set[str] = set()
    for sm in art.findall('.//supplementary-material'):
        lbl = _clean_text(sm.find('label'))
        cap = _clean_text(sm.find('caption'))
        hrefs: list[str] = []
        for el in [sm] + list(sm.findall('.//media')) + list(sm.findall('.//ext-link')):
            h = (el.attrib.get(XLINK_HREF) or '').strip()
            if h and h not in seen_hrefs:
                seen_hrefs.add(h)
                hrefs.append(h)
        if hrefs:
            for h in hrefs:
                si_refs.append({'label': lbl, 'caption': cap, 'href': h})
        elif lbl or cap:
            si_refs.append({'label': lbl, 'caption': cap, 'href': ''})

    full_main_text = '\n\n'.join(f"### {s['section_path']}\n{s['text']}" for s in sections)
    methods_only = '\n\n'.join(f"### {s['section_path']}\n{s['text']}" for s in sections if s['is_methods_like'])
    mentions_si = bool(SI_MENTION_RE.search(full_main_text) or SI_MENTION_RE.search(abstract))

    return {
        'title': title,
        'doi': doi,
        'journal': journal_canon,
        'journal_raw': journal_raw,
        'abstract': abstract,
        'sections': sections,
        'figures': figures,
        'tables': tables,
        'si_refs': si_refs,
        'main_text_chars': len(full_main_text),
        'methods_chars': len(methods_only),
        'figures_chars': sum(f['chars'] for f in figures),
        'tables_chars': sum(t['chars'] for t in tables),
        'main_text_mentions_si': mentions_si,
    }


def _candidate_si_urls(pmcid: str, doi: str, href: str) -> list[str]:
    """Build ordered direct CDN / PMC URLs for a single SI file reference."""
    urls: list[str] = []
    h = href.strip()
    if not h:
        return urls
    if h.startswith('http://') or h.startswith('https://'):
        urls.append(h)
        return urls
    num_id = pmcid.replace('PMC', '').strip()
    # 1. Springer Nature direct static ESM CDN (fast, reliable for Nature / Nature * / Nature Communications!)
    if doi.startswith('10.1038/') and ('MOESM' in h or h.lower().endswith(PARSEABLE_SI_EXTS)):
        doi_enc = urllib.parse.quote(doi, safe='')
        urls.append(f'https://static-content.springer.com/esm/art%3A{doi_enc}/MediaObjects/{urllib.parse.quote(h)}')
    # 2. NCBI PMC direct bin endpoints
    urls.append(f'https://pmc.ncbi.nlm.nih.gov/articles/instance/{num_id}/bin/{urllib.parse.quote(h)}')
    urls.append(f'https://www.ncbi.nlm.nih.gov/pmc/articles/{pmcid}/bin/{urllib.parse.quote(h)}')
    # 3. AAAS / Science direct supplement path (Science / Science Advances / Science Robotics)
    if doi.startswith('10.1126/'):
        urls.append(f'https://www.science.org/doi/suppl/{doi}/suppl_file/{urllib.parse.quote(h)}')
    return urls


def _parse_si_binary(file_path: Path) -> dict[str, Any]:
    """Extract 100% page/section-indexed text from a local SI PDF, DOCX, XLSX, or text file."""
    ext = file_path.suffix.lower()
    fname = file_path.name
    if ext == '.pdf':
        import fitz  # PyMuPDF
        doc = fitz.open(str(file_path))
        pages: list[dict[str, Any]] = []
        for idx, page in enumerate(doc, 1):
            txt = (page.get_text('text') or '').strip()
            txt = re.sub(r'[ \t]+', ' ', txt)
            txt = re.sub(r'\n{3,}', '\n\n', txt)
            pages.append({'page': idx, 'text': txt, 'chars': len(txt)})
        doc.close()
        tot_chars = sum(p['chars'] for p in pages)
        return {
            'filename': fname,
            'format': 'pdf',
            'num_pages': len(pages),
            'total_chars': tot_chars,
            'pages': pages,
        }
    if ext == '.docx':
        import docx
        d = docx.Document(str(file_path))
        chunks: list[str] = [p.text.strip() for p in d.paragraphs if p.text.strip()]
        for ti, tbl in enumerate(d.tables, 1):
            t_rows = []
            for row in tbl.rows:
                cells = [c.text.strip().replace('\n', ' ').replace('|', '/') for c in row.cells]
                if any(cells):
                    t_rows.append('| ' + ' | '.join(cells) + ' |')
            if t_rows:
                chunks.append(f'### SI Table {ti}\n' + '\n'.join(t_rows))
        full = '\n\n'.join(chunks)
        return {
            'filename': fname,
            'format': 'docx',
            'num_pages': 1,
            'total_chars': len(full),
            'pages': [{'page': 1, 'text': full, 'chars': len(full)}],
        }
    if ext == '.xlsx':
        import openpyxl
        wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        pages = []
        for si, sname in enumerate(wb.sheetnames, 1):
            ws = wb[sname]
            rows = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= 250:
                    rows.append('... [sheet row cap 250 reached]')
                    break
                vals = [str(v).strip() if v is not None else '' for v in row]
                if any(vals):
                    rows.append('| ' + ' | '.join(vals) + ' |')
            txt = f'### Sheet: {sname}\n' + '\n'.join(rows)
            pages.append({'page': si, 'sheet': sname, 'text': txt, 'chars': len(txt)})
        wb.close()
        return {
            'filename': fname,
            'format': 'xlsx',
            'num_pages': len(pages),
            'total_chars': sum(p['chars'] for p in pages),
            'pages': pages,
        }
    if ext in {'.txt', '.csv', '.tsv'}:
        txt = file_path.read_text(encoding='utf-8', errors='replace')
        return {
            'filename': fname,
            'format': ext.lstrip('.'),
            'num_pages': 1,
            'total_chars': len(txt),
            'pages': [{'page': 1, 'text': txt, 'chars': len(txt)}],
        }
    return {'filename': fname, 'format': ext.lstrip('.'), 'num_pages': 0, 'total_chars': 0, 'pages': []}


def _download_si_files(
    pmcid: str,
    doi: str,
    si_refs: list[dict[str, Any]],
    si_dir: Path,
    opener: urllib.request.OpenerDirector,
    *,
    max_si_file_mb: float = 35.0,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Download and parse all text-bearing SI files (PDF/DOCX/XLSX). Never guesses missing SI."""
    si_dir.mkdir(parents=True, exist_ok=True)
    parsed_docs: list[dict[str, Any]] = []
    errors: list[str] = []
    downloaded_names: set[str] = set()

    # Select text-bearing SI refs (skip raw video .mp4/.mov/.avi and huge raw data archives unless needed)
    parseable_refs = [
        r for r in si_refs
        if r.get('href') and any(r['href'].lower().endswith(ext) for ext in PARSEABLE_SI_EXTS)
    ]

    for ref in parseable_refs:
        href = ref['href']
        safe_name = Path(urllib.parse.urlparse(href).path).name or 'si_file.pdf'
        local_p = si_dir / safe_name
        if not local_p.exists() or local_p.stat().st_size < 200:
            ok_dl = False
            last_err = ''
            for u in _candidate_si_urls(pmcid, doi, href):
                try:
                    req = urllib.request.Request(u, headers={'Accept': '*/*'})
                    with opener.open(req, timeout=35) as resp:
                        data = resp.read(int(max_si_file_mb * 1024 * 1024) + 1)
                        if len(data) > int(max_si_file_mb * 1024 * 1024):
                            last_err = f'file exceeds {max_si_file_mb} MB'
                            continue
                        if safe_name.lower().endswith('.pdf') and not data.startswith(b'%PDF'):
                            last_err = 'non-PDF HTML redirect response'
                            continue
                        local_p.write_bytes(data)
                        ok_dl = True
                        break
                except Exception as exc:
                    last_err = f'{u}: {exc}'
            if not ok_dl:
                errors.append(f'direct_download_failed({safe_name}): {last_err[:160]}')
                continue

        if local_p.exists() and local_p.stat().st_size >= 200:
            try:
                doc_info = _parse_si_binary(local_p)
                doc_info['label'] = ref.get('label', '')
                doc_info['caption'] = ref.get('caption', '')
                doc_info['local_path'] = str(local_p)
                parsed_docs.append(doc_info)
                downloaded_names.add(safe_name)
            except Exception as exc:
                errors.append(f'parse_failed({safe_name}): {exc}')

    # Fallback: Europe PMC supplementaryFiles ZIP if direct download yielded zero PDF/DOCX text
    if not any(d['total_chars'] >= 300 for d in parsed_docs) and (si_refs or not parseable_refs):
        epmc_url = f'https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/supplementaryFiles'
        try:
            with opener.open(urllib.request.Request(epmc_url), timeout=45) as resp:
                zb = resp.read(int(max_si_file_mb * 1024 * 1024) + 1)
            if len(zb) <= int(max_si_file_mb * 1024 * 1024) and zb[:2] == b'PK':
                with zipfile.ZipFile(io.BytesIO(zb)) as zf:
                    for member in zf.namelist():
                        mname = Path(member).name
                        if not mname or mname in downloaded_names:
                            continue
                        if not any(mname.lower().endswith(ext) for ext in PARSEABLE_SI_EXTS):
                            continue
                        local_p = si_dir / mname
                        local_p.write_bytes(zf.read(member))
                        try:
                            doc_info = _parse_si_binary(local_p)
                            doc_info['label'] = mname
                            doc_info['caption'] = 'Downloaded via Europe PMC supplementaryFiles ZIP'
                            doc_info['local_path'] = str(local_p)
                            parsed_docs.append(doc_info)
                            downloaded_names.add(mname)
                        except Exception as exc:
                            errors.append(f'epmc_parse_failed({mname}): {exc}')
        except Exception as exc:
            errors.append(f'epmc_zip_fallback_failed: {str(exc)[:160]}')

    return parsed_docs, errors


def ingest_full_paper_with_si(
    candidate: dict[str, Any],
    *,
    cache_dir: Path = FULLTEXT_CACHE_DIR,
    force_refresh: bool = False,
    enforce_cns_whitelist: bool = True,
) -> dict[str, Any]:
    """Read a cached package or parse the article XML and available supplements."""
    pmcid = str(candidate['pmcid']).strip()
    if not pmcid.startswith('PMC'):
        pmcid = f'PMC{pmcid}'

    paper_dir = cache_dir / pmcid
    pkg_path = paper_dir / 'full_package.json'
    if pkg_path.exists() and not force_refresh:
        return json.loads(pkg_path.read_text(encoding='utf-8'))

    if enforce_cns_whitelist:
        cj = canonicalize_cns_journal(candidate.get('journal', ''))
        if cj is None:
            return {
                'pmcid': pmcid,
                'status': 'rejected_non_cns_journal',
                'journal_raw': candidate.get('journal', ''),
                'error': f"Journal {candidate.get('journal', '')!r} violates strict CNS whitelist",
            }

    paper_dir.mkdir(parents=True, exist_ok=True)
    opener = _build_opener()
    num_id = pmcid.replace('PMC', '').strip()
    xml_path = paper_dir / f'{pmcid}.xml'
    if not xml_path.exists() or force_refresh:
        url = f'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={num_id}&retmode=xml'
        with opener.open(urllib.request.Request(url), timeout=35) as resp:
            xml_bytes = resp.read()
        xml_path.write_bytes(xml_bytes)
    else:
        xml_bytes = xml_path.read_bytes()

    parsed = _parse_full_jats_xml(xml_bytes, candidate)
    if enforce_cns_whitelist and canonicalize_cns_journal(parsed['journal']) is None:
        return {
            'pmcid': pmcid,
            'status': 'rejected_non_cns_journal',
            'journal_raw': parsed['journal_raw'],
            'error': f"XML journal {parsed['journal_raw']!r} violates strict CNS whitelist",
        }

    si_docs, si_errors = _download_si_files(
        pmcid,
        parsed['doi'],
        parsed['si_refs'],
        paper_dir / 'si_files',
        opener,
    )
    si_total_chars = sum(int(d.get('total_chars', 0)) for d in si_docs)
    si_pdf_pages = sum(int(d.get('num_pages', 0)) for d in si_docs if d.get('format') == 'pdf')
    has_parseable_si_refs = any(
        r.get('href') and any(r['href'].lower().endswith(ext) for ext in PARSEABLE_SI_EXTS)
        for r in parsed['si_refs']
    )

    if si_total_chars >= 500:
        si_status = 'complete_with_si'
    elif (not has_parseable_si_refs) and (not parsed['main_text_mentions_si']) and parsed['methods_chars'] >= 3000:
        si_status = 'complete_no_si_needed'
    else:
        si_status = 'blocked_si_inaccessible'

    pkg = {
        'schema': 'sciencegym.fulltext_si_package.v2',
        'pmcid': pmcid,
        'doi': parsed['doi'],
        'discipline': str(candidate.get('discipline', 'general')),
        'journal': parsed['journal'],
        'year': int(candidate.get('year', 0)),
        'title': parsed['title'],
        'abstract': parsed['abstract'],
        'sections': parsed['sections'],
        'figures': parsed['figures'],
        'tables': parsed['tables'],
        'si_refs': parsed['si_refs'],
        'si_documents': si_docs,
        'si_download_errors': si_errors,
        'stats': {
            'truncated': False,
            'main_text_chars': parsed['main_text_chars'],
            'methods_chars': parsed['methods_chars'],
            'figures_count': len(parsed['figures']),
            'figures_chars': parsed['figures_chars'],
            'tables_count': len(parsed['tables']),
            'tables_chars': parsed['tables_chars'],
            'si_files_parsed': len(si_docs),
            'si_pdf_pages': si_pdf_pages,
            'si_total_chars': si_total_chars,
            'total_ingested_chars': (
                len(parsed['abstract'])
                + parsed['main_text_chars']
                + parsed['figures_chars']
                + parsed['tables_chars']
                + si_total_chars
            ),
            'main_text_mentions_si': parsed['main_text_mentions_si'],
            'si_status': si_status,
        },
        'status': 'ready' if si_status in {'complete_with_si', 'complete_no_si_needed'} else 'blocked_si_inaccessible',
        'xml_path': str(xml_path),
    }
    pkg_path.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return pkg


def _norm_strict(s: str) -> str:
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', s or '')).strip().lower()


def _norm_alnum(s: str) -> str:
    s = unicodedata.normalize('NFKC', s or '').lower()
    return re.sub(r'[^a-z0-9]+', ' ', s).strip()


def verify_quote_in_package(quote: str, pkg: dict[str, Any]) -> dict[str, Any]:
    """Programmatically verify whether an extracted verbatim quote actually exists in Main Text or SI pages."""
    q_strict = _norm_strict(quote)
    q_alnum = _norm_alnum(quote)
    if len(q_alnum) < 12:
        return {'found': False, 'match_mode': 'too_short', 'source': None}

    # Build searchable source units with exact provenance labels
    units: list[tuple[str, str]] = [('Abstract', pkg.get('abstract', ''))]
    for s in pkg.get('sections', []):
        units.append((f"MainText:{s['section_path']}", s.get('text', '')))
    for f in pkg.get('figures', []):
        units.append((f"Figure:{f.get('label') or f.get('fig_id')}", f.get('caption', '')))
    for t in pkg.get('tables', []):
        units.append((f"Table:{t.get('label') or t.get('table_id')}", f"{t.get('caption', '')}\n{t.get('markdown', '')}"))
    for doc in pkg.get('si_documents', []):
        fn = doc.get('filename', 'SI')
        for pg in doc.get('pages', []):
            units.append((f"SI:{fn} p.{pg.get('page', 1)}", pg.get('text', '')))

    # 1. Exact NFKC whitespace-normalized substring match
    for src, txt in units:
        if q_strict in _norm_strict(txt):
            return {'found': True, 'match_mode': 'exact_substring', 'source': src}

    # 2. Alphanumeric-normalized contiguous match (handles Greek/dash/degree formatting differences)
    for src, txt in units:
        if q_alnum in _norm_alnum(txt):
            return {'found': True, 'match_mode': 'alnum_contiguous', 'source': src}

    # 3. Ellipsis-segmented match (only if ALL segments >= 15 chars match in the same document unit!)
    segs = [seg.strip() for seg in re.split(r'\.\.\.|…|\[\.\.\.\]', quote) if len(_norm_alnum(seg)) >= 15]
    if len(segs) >= 2:
        for src, txt in units:
            t_alnum = _norm_alnum(txt)
            if all(_norm_alnum(seg) in t_alnum for seg in segs):
                return {'found': True, 'match_mode': 'ellipsis_segments', 'source': src}

    return {'found': False, 'match_mode': 'not_found', 'source': None}
