"""Full-Text NCBI PMC JATS XML Methods Fetcher & Local Cache for Paper-to-Robot Conversion."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_POOL_PATH = REPO_ROOT / 'tasks' / 'paper_candidates' / 'oa_candidate_pool.json'
DEFAULT_CACHE_DIR = Path(os.environ.get('SCIENCEGYM_PMC_CACHE', r'F:\ScienceGym_hub\pmc_methods_cache'))

METHODS_TITLE_HINTS = (
    'method', 'experimental', 'material', 'fabricat', 'synthes', 'characteriz',
    'prepar', 'measurement', 'procedure', 'protocol', 'assay', 'setup', 'apparatus',
    'device', 'sample', 'testing', 'spectroscop', 'microscop', 'optical', 'electrochem',
)


def _build_opener() -> urllib.request.OpenerDirector:
    proxy = os.environ.get('HTTPS_PROXY') or os.environ.get('HTTP_PROXY')
    if not proxy:
        # Auto-detect local Windows proxy if listening on 127.0.0.1:12450
        import socket
        try:
            with socket.create_connection(('127.0.0.1', 12450), timeout=0.35):
                proxy = 'http://127.0.0.1:12450'
        except OSError:
            proxy = None
    handlers: list[Any] = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({'http': proxy, 'https': proxy}))
    opener = urllib.request.build_opener(*handlers)
    opener.addheaders = [('User-Agent', 'ScienceGym-ResearchBot/1.0 (Academic Robotics Benchmark)')]
    return opener


def load_candidate_pool() -> list[dict[str, Any]]:
    data = json.loads(CANDIDATE_POOL_PATH.read_text(encoding='utf-8'))
    return list(data.get('candidates', []))


def select_diverse_candidates(
    n_total: int = 10,
    *,
    exclude_pmcids: set[str] | None = None,
    prefer_recent: bool = True,
) -> list[dict[str, Any]]:
    """Select a discipline-balanced batch of real peer-reviewed OA papers across all 10 disciplines."""
    exclude = exclude_pmcids or set()
    pool = [c for c in load_candidate_pool() if c.get('pmcid') and c['pmcid'] not in exclude]
    by_disc: dict[str, list[dict[str, Any]]] = {}
    for c in pool:
        by_disc.setdefault(c['discipline'], []).append(c)
    for disc in by_disc:
        if prefer_recent:
            by_disc[disc].sort(key=lambda x: (-int(x.get('year', 0)), x['pmcid']))
    discs = sorted(by_disc.keys())
    selected: list[dict[str, Any]] = []
    cursors = {d: 0 for d in discs}
    while len(selected) < n_total:
        progressed = False
        for d in discs:
            if len(selected) >= n_total:
                break
            idx = cursors[d]
            if idx < len(by_disc[d]):
                selected.append(by_disc[d][idx])
                cursors[d] += 1
                progressed = True
        if not progressed:
            break
    return selected


def _clean_text(el: ET.Element) -> str:
    txt = ''.join(el.itertext())
    return re.sub(r'\s+', ' ', txt).strip()


def _extract_methods_from_article(art: ET.Element) -> dict[str, Any]:
    title_el = art.find('.//article-title')
    title = _clean_text(title_el) if title_el is not None else ''
    abs_el = art.find('.//abstract')
    abstract = _clean_text(abs_el) if abs_el is not None else ''

    methods_chunks: list[str] = []
    body = art.find('.//body')
    if body is not None:
        # Walk top-level and nested sections to capture full Methods / Experimental subsections
        for sec in body.findall('.//sec'):
            sec_type = (sec.attrib.get('sec-type') or '').lower()
            t_el = sec.find('title')
            sec_title = _clean_text(t_el) if t_el is not None else ''
            st_low = sec_title.lower()
            if 'method' in sec_type or 'material' in sec_type or any(h in st_low for h in METHODS_TITLE_HINTS):
                # Avoid duplicating nested child sections already captured under parent
                direct_ps = [_clean_text(p) for p in sec.findall('p')]
                body_txt = '\n'.join(p for p in direct_ps if len(p) > 20)
                if body_txt:
                    header = f'### {sec_title}' if sec_title else '### Methods'
                    methods_chunks.append(f'{header}\n{body_txt}')

    # Fallback: if XML lacked explicit sec-type, scan paragraphs containing strong experimental action verbs
    if not methods_chunks and body is not None:
        all_ps = [_clean_text(p) for p in body.findall('.//p')]
        exp_ps = [
            p for p in all_ps
            if len(p) > 80 and any(k in p.lower() for k in ('incubat', 'spin-coat', 'anneal', 'spectromet', 'microscop', 'centrifug', 'pipett', 'substrat', 'molar', 'temperature', 'measured using'))
        ]
        if exp_ps:
            methods_chunks.append('### Experimental Excerpts\n' + '\n'.join(exp_ps[:18]))

    methods_text = '\n\n'.join(methods_chunks)
    # Trim cleanly to <= 14,000 chars while preserving complete paragraphs
    if len(methods_text) > 14000:
        methods_text = methods_text[:14000].rsplit('\n', 1)[0] + '\n...[truncated for length]'

    return {
        'title': title,
        'abstract': abstract[:2400],
        'methods_text': methods_text,
        'methods_chars': len(methods_text),
    }


def fetch_pmc_methods(
    candidates: list[dict[str, Any]],
    *,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    batch_size: int = 12,
    force_refresh: bool = False,
) -> list[dict[str, Any]]:
    """Fetch & cache full Methods sections for a list of candidate paper dicts from NCBI PMC."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}
    to_fetch: list[dict[str, Any]] = []

    for c in candidates:
        pmcid = str(c['pmcid']).strip()
        cp = cache_dir / f'{pmcid}.json'
        if cp.exists() and not force_refresh:
            results[pmcid] = json.loads(cp.read_text(encoding='utf-8'))
        else:
            to_fetch.append(c)

    if to_fetch:
        opener = _build_opener()
        for i in range(0, len(to_fetch), batch_size):
            chunk = to_fetch[i:i + batch_size]
            ids = ','.join(str(c['pmcid']).replace('PMC', '') for c in chunk)
            url = f'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pmc&id={ids}&retmode=xml'
            req = urllib.request.Request(url)
            with opener.open(req, timeout=30) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            arts_by_pmc: dict[str, ET.Element] = {}
            for art in root.findall('.//article'):
                for aid in art.findall('.//article-meta/article-id'):
                    if aid.attrib.get('pub-id-type') in {'pmc', 'pmcid'} and aid.text:
                        val = aid.text.strip()
                        key = val if val.startswith('PMC') else f'PMC{val}'
                        arts_by_pmc[key] = art
                        break
            for c in chunk:
                pmcid = str(c['pmcid']).strip()
                art = arts_by_pmc.get(pmcid)
                parsed = _extract_methods_from_article(art) if art is not None else {'title': c.get('title', ''), 'abstract': '', 'methods_text': '', 'methods_chars': 0}
                rec = {
                    'pmcid': pmcid,
                    'doi': c.get('doi', ''),
                    'discipline': c.get('discipline', 'general'),
                    'journal': c.get('journal', ''),
                    'year': c.get('year', 0),
                    'title': parsed['title'] or c.get('title', ''),
                    'abstract': parsed['abstract'],
                    'methods_text': parsed['methods_text'],
                    'methods_chars': parsed['methods_chars'],
                }
                (cache_dir / f'{pmcid}.json').write_text(json.dumps(rec, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
                results[pmcid] = rec
            if i + batch_size < len(to_fetch):
                time.sleep(0.4)

    return [results[str(c['pmcid']).strip()] for c in candidates if str(c['pmcid']).strip() in results]
