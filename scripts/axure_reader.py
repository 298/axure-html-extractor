"""Continuous reading layer over existing 1.1.0 Axure evidence. Strictly read-only."""
import hashlib
import json
import posixpath
import shlex
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit

from axure_geometry import distance
from axure_view import asset_key, compact, export_root, file_status, position

MAX_SITEMAP_DEPTH = 64
DEFAULT_BUDGET = 6000
MAX_ITEMS_PER_BATCH = 80
FOLD_THRESHOLD = 1024
MAX_OTHER_ASSET_UIDS = 8


def _read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig', errors='strict'))


def _norm_url(raw):
    """Normalize a URL path for fallback matching only; never use as page primary key."""
    if not isinstance(raw, str):
        return ''
    cleaned = raw.strip().replace('\\', '/')
    path = urlsplit(cleaned).path
    try:
        path = unquote(path, errors='strict')
    except ValueError:
        path = unquote(path, errors='replace')
    path = path.replace('\\', '/')
    norm = posixpath.normpath(path) if path else ''
    if norm == '.':
        norm = ''
    return norm.lstrip('/')


def _fmt_num(val):
    if val is None:
        return None
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, float):
        return round(val, 2)
    return val


def _bbox_list(b):
    if not isinstance(b, dict):
        return None
    vals = [_fmt_num(b.get(k)) for k in ('x', 'y', 'w', 'h')]
    if all(v is None for v in vals):
        return None
    return vals


def _has_valid_size(b):
    return isinstance(b, dict) and all(b.get(k) is not None for k in ('x', 'y', 'w', 'h'))


def _center(b):
    return (b['x'] + (b.get('w') or 0.0) / 2.0, b['y'] + (b.get('h') or 0.0) / 2.0)


def _contains_point(b, px, py):
    return b['x'] <= px <= b['x'] + b['w'] and b['y'] <= py <= b['y'] + b['h']


def _inter_area(a, b):
    ix = max(0.0, min(a['x'] + a['w'], b['x'] + b['w']) - max(a['x'], b['x']))
    iy = max(0.0, min(a['y'] + a['h'], b['y'] + b['h']) - max(a['y'], b['y']))
    return ix * iy


def _union_bbox(boxes):
    valid = [b for b in boxes if _has_valid_size(b)]
    if not valid:
        return None
    x0 = min(b['x'] for b in valid)
    y0 = min(b['y'] for b in valid)
    x1 = max(b['x'] + b['w'] for b in valid)
    y1 = max(b['y'] + b['h'] for b in valid)
    return {'x': x0, 'y': y0, 'w': x1 - x0, 'h': y1 - y0}


def _inline_info(src):
    raw = src or ''
    head = raw.split(',', 1)[0]
    mime = 'application/octet-stream'
    if ':' in head:
        after = head.split(':', 1)[1].split(';', 1)[0].strip()
        if after:
            mime = after
    raw_bytes = raw.encode('utf-8', errors='replace')
    sha12 = hashlib.sha256(raw_bytes).hexdigest()[:12]
    return mime, len(raw_bytes), sha12


def _asset_identity(page_url, src):
    kind, key = asset_key(page_url, src)
    if kind == 'inline':
        mime, _, sha12 = _inline_info(src)
        return ('inline', f'data:{mime}#sha256={sha12}')
    return (kind, key)


def _load_manifest(out_dir):
    manifest_path = out_dir / 'manifest.json'
    if not manifest_path.is_file():
        raise ValueError(f'manifest_not_found: {manifest_path}')
    return _read_json(manifest_path)


def _build_url_resolver(all_known_urls):
    tier2 = defaultdict(list)
    tier3 = defaultdict(list)
    for url in sorted(all_known_urls):
        norm = _norm_url(url)
        if norm:
            tier2[norm].append(url)
            tier3[norm.casefold()].append(url)

    def resolve(raw_url):
        if raw_url in all_known_urls:
            return ('matched', raw_url, [])
        norm = _norm_url(raw_url)
        if norm:
            cands2 = tier2.get(norm, [])
            if len(cands2) == 1:
                return ('matched', cands2[0], [])
            if len(cands2) > 1:
                return ('ambiguous', None, sorted(cands2))
            cands3 = tier3.get(norm.casefold(), [])
            if len(cands3) == 1:
                return ('matched', cands3[0], [])
            if len(cands3) > 1:
                return ('ambiguous', None, sorted(cands3))
        return ('missing', None, [])

    return resolve


def build_scope_plan(out_dir, manifest, chapters=None, pages=None, include_history=False):
    """Resolve sitemap order, three-layer scope, filtering, and safe exact-URL dedup."""
    chapters = [c for c in (chapters or []) if c]
    pages = [p for p in (pages or []) if p]

    extracted_by_url = {
        p['url']: p for p in manifest.get('pages', [])
        if isinstance(p, dict) and isinstance(p.get('url'), str)
    }
    inventory_by_url = {
        p['url']: p for p in manifest.get('page_inventory', [])
        if isinstance(p, dict) and isinstance(p.get('url'), str)
    }
    all_known_urls = set(extracted_by_url) | set(inventory_by_url)
    export_total = manifest.get('discovered_page_count')
    if export_total is None:
        export_total = len(all_known_urls)

    resolve_url = _build_url_resolver(all_known_urls)
    sitemap = manifest.get('sitemap')
    root_nodes = sitemap.get('rootNodes') if isinstance(sitemap, dict) else None
    usable_sitemap = isinstance(root_nodes, list) and any(isinstance(n, dict) for n in root_nodes)

    entries = []
    if usable_sitemap:
        order_basis = 'sitemap_author_order'

        def walk(nodes, parents=(), ancestors=frozenset(), depth=0):
            if depth > MAX_SITEMAP_DEPTH or not isinstance(nodes, list):
                return 0
            emitted = 0
            for node in nodes:
                if not isinstance(node, dict) or id(node) in ancestors:
                    continue
                raw_name = str(node.get('pageName') or node.get('name') or '')
                raw_url = node.get('url')
                children = node.get('children') if isinstance(node.get('children'), list) else []
                label = raw_name or (str(raw_url) if raw_url else '(unnamed)')
                path_parts = parents + (label,)
                sitemap_path = '/'.join(path_parts)
                next_anc = ancestors | {id(node)}
                if isinstance(raw_url, str) and raw_url.strip():
                    status, exact_url, cands = resolve_url(raw_url)
                    if status == 'matched':
                        kind = 'readable' if exact_url in extracted_by_url else 'unextracted_in_export'
                        meta = extracted_by_url.get(exact_url) or inventory_by_url.get(exact_url) or {}
                        disp_name = str(meta.get('name') or raw_name or exact_url)
                    elif status == 'ambiguous':
                        kind = 'ambiguous_url_match'
                        disp_name = raw_name or raw_url
                    else:
                        kind = 'missing_in_export'
                        disp_name = raw_name or raw_url
                    entries.append({
                        'entry_type': 'page',
                        'has_children': bool(children),
                        'kind': kind,
                        'raw_url': raw_url,
                        'exact_url': exact_url,
                        'candidates': cands,
                        'name': disp_name,
                        'sitemap_name': raw_name,
                        'path_parts': path_parts,
                        'sitemap_path': sitemap_path,
                        'outside_sitemap': False,
                        'meta': extracted_by_url.get(exact_url) if exact_url else None,
                        'inv': inventory_by_url.get(exact_url) if exact_url else None,
                    })
                    emitted += 1
                    emitted += walk(children, path_parts, next_anc, depth + 1)
                else:
                    child_count = walk(children, path_parts, next_anc, depth + 1)
                    if child_count == 0:
                        entries.append({
                            'entry_type': 'folder',
                            'kind': 'folder_empty',
                            'raw_url': None,
                            'exact_url': None,
                            'candidates': [],
                            'name': label,
                            'sitemap_name': raw_name,
                            'path_parts': path_parts,
                            'sitemap_path': sitemap_path,
                            'outside_sitemap': False,
                            'meta': None,
                            'inv': None,
                        })
                    emitted += 1
            return emitted

        walk(root_nodes)
        referenced_exact_urls = {
            e['exact_url'] for e in entries
            if e['entry_type'] == 'page' and e['exact_url'] is not None
        }
        unlisted_urls = sorted(all_known_urls - referenced_exact_urls, key=lambda u: (u.casefold(), u))
        outside_sitemap_count = len(unlisted_urls)
        for u in unlisted_urls:
            meta = extracted_by_url.get(u) or inventory_by_url.get(u) or {}
            kind = 'readable' if u in extracted_by_url else 'unextracted_in_export'
            entries.append({
                'entry_type': 'page',
                'kind': kind,
                'raw_url': u,
                'exact_url': u,
                'candidates': [],
                'name': str(meta.get('name') or u),
                'sitemap_name': '',
                'path_parts': ('[Unlisted / Outside Sitemap]',),
                'sitemap_path': '[Unlisted / Outside Sitemap]',
                'outside_sitemap': True,
                'meta': extracted_by_url.get(u),
                'inv': inventory_by_url.get(u),
            })
    else:
        order_basis = 'filename_fallback'
        outside_sitemap_count = 0
        for u in sorted(all_known_urls, key=lambda s: (s.casefold(), s)):
            meta = extracted_by_url.get(u) or inventory_by_url.get(u) or {}
            kind = 'readable' if u in extracted_by_url else 'unextracted_in_export'
            entries.append({
                'entry_type': 'page',
                'kind': kind,
                'raw_url': u,
                'exact_url': u,
                'candidates': [],
                'name': str(meta.get('name') or u),
                'sitemap_name': '',
                'path_parts': (),
                'sitemap_path': meta.get('sitemap_path') or '',
                'outside_sitemap': False,
                'meta': extracted_by_url.get(u),
                'inv': inventory_by_url.get(u),
            })

    # Step 1 of scope resolution: Filter FIRST before deduplication.
    def _matches_chapter(entry, tok):
        tok_clean = tok.strip().strip('/')
        if not tok_clean:
            return False
        tok_cf = tok_clean.casefold()
        if entry['outside_sitemap']:
            return tok_cf in {'[unlisted / outside sitemap]', 'unlisted', 'outside_sitemap'}
        sp_cf = (entry['sitemap_path'] or '').casefold()
        if not sp_cf:
            return False
        if sp_cf == tok_cf or sp_cf.startswith(tok_cf + '/'):
            return True
        # A page may be the root of a chapter. A same-named leaf elsewhere is not.
        is_chapter = entry['entry_type'] == 'folder' or entry.get('has_children')
        folder_parts = entry['path_parts'] if is_chapter else entry['path_parts'][:-1]
        return any(part.casefold() == tok_cf for part in folder_parts)

    filtered = entries
    unmatched_chapter_filters = []
    if chapters:
        matched_ch_ids = set()
        for tok in chapters:
            hits = [i for i, e in enumerate(filtered) if _matches_chapter(e, tok)]
            if not hits:
                unmatched_chapter_filters.append(tok)
            matched_ch_ids.update(hits)
        filtered = [e for i, e in enumerate(filtered) if i in matched_ch_ids]

    unmatched_page_filters = []
    if pages:
        page_entries = [e for e in filtered if e['entry_type'] == 'page']
        matched_ids = set()
        for tok in pages:
            tok_cf = tok.casefold()
            tiers = [
                [i for i, e in enumerate(page_entries) if (e['exact_url'] or e['raw_url']) == tok],
                [i for i, e in enumerate(page_entries) if (e['exact_url'] or e['raw_url']).casefold() == tok_cf],
                [i for i, e in enumerate(page_entries)
                 if e['name'].casefold() == tok_cf or (e['sitemap_path'] or '').casefold() == tok_cf],
                [i for i, e in enumerate(page_entries)
                 if tok_cf in f"{e['name']} {e['exact_url'] or e['raw_url']} {e['sitemap_path']}".casefold()],
            ]
            hit = next((t for t in tiers if t), [])
            if not hit:
                unmatched_page_filters.append(tok)
            matched_ids.update(hit)
        filtered = [e for i, e in enumerate(page_entries) if i in matched_ids]

    # Step 2: Deduplicate ONLY entries that resolve to the exact same primary raw URL.
    seen_primary_by_url = {}
    for e in filtered:
        if e['entry_type'] == 'folder':
            e['is_alias'] = False
            continue
        exact_url = e['exact_url']
        if exact_url is not None:
            if exact_url in seen_primary_by_url:
                primary = seen_primary_by_url[exact_url]
                e['is_alias'] = True
                e['alias_target'] = primary
                ref_label = e['sitemap_path'] or e['raw_url']
                if ref_label not in primary['also_referenced_at']:
                    primary['also_referenced_at'].append(ref_label)
            else:
                e['is_alias'] = False
                e['also_referenced_at'] = []
                seen_primary_by_url[exact_url] = e
        else:
            e['is_alias'] = False
            e['also_referenced_at'] = []

    readable_pages = [
        e for e in filtered
        if e['entry_type'] == 'page' and not e['is_alias'] and e['kind'] == 'readable'
    ]
    for idx, e in enumerate(readable_pages, 1):
        e['read_num'] = idx

    unextracted_pages = [
        e for e in filtered
        if e['entry_type'] == 'page' and not e['is_alias'] and e['kind'] == 'unextracted_in_export'
    ]
    missing_pages = [e for e in filtered if e['kind'] == 'missing_in_export']
    ambiguous_pages = [e for e in filtered if e['kind'] == 'ambiguous_url_match']

    name_counts = Counter(
        e['name'].casefold()
        for e in filtered
        if e['entry_type'] == 'page' and not e['is_alias'] and e['kind'] in {'readable', 'unextracted_in_export'}
    )
    for e in filtered:
        if e['entry_type'] == 'page' and not e['is_alias']:
            e['duplicate_name'] = name_counts.get(e['name'].casefold(), 0) > 1

    partial_extract = (len(extracted_by_url) < export_total) or bool(manifest.get('requested_filters'))
    incomplete_scope = bool(
        unextracted_pages or missing_pages or ambiguous_pages or partial_extract
        or unmatched_chapter_filters or unmatched_page_filters
    )

    return {
        'order_basis': order_basis,
        'export_total': export_total,
        'extracted_count': len(extracted_by_url),
        'requested_filters': manifest.get('requested_filters') or [],
        'outside_sitemap_count': outside_sitemap_count,
        'include_history': include_history,
        'chapters': chapters,
        'pages': pages,
        'unmatched_chapter_filters': unmatched_chapter_filters,
        'unmatched_page_filters': unmatched_page_filters,
        'entries': filtered,
        'readable_pages': readable_pages,
        'unextracted_pages': unextracted_pages,
        'missing_pages': missing_pages,
        'ambiguous_pages': ambiguous_pages,
        'partial_extract': partial_extract,
        'incomplete_scope': incomplete_scope,
    }


def _scope_fingerprint(readable_pages, include_history):
    payload = {
        'include_history': bool(include_history),
        'pages': [
            {
                'url': e['exact_url'],
                'file': (e['meta'] or {}).get('file'),
            }
            for e in readable_pages
        ],
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()[:8]


def _page_fingerprint(page_bytes, ordered_items, include_history):
    order_sig = [(it['group_id'], it['kind'], it['orig_idx']) for it in ordered_items]
    meta_bytes = json.dumps(
        {'include_history': bool(include_history), 'order': order_sig},
        ensure_ascii=False, sort_keys=True, separators=(',', ':'),
    ).encode('utf-8')
    return hashlib.sha256(page_bytes + b'\n' + meta_bytes).hexdigest()[:8]


def _sort_row_band(units):
    """Sort units by row-band tolerance (>=50% Y-overlap or <=10px Y-center diff), then X."""
    if len(units) <= 1:
        return list(units)
    ordered = sorted(units, key=lambda u: (u['y'], u['x'], u['orig_idx']))
    bands = []
    cur = [ordered[0]]
    band_y0 = ordered[0]['y']
    band_h = max(0.0, ordered[0]['h'] or 0.0)
    band_y1 = band_y0 + band_h
    band_yc = band_y0 + band_h / 2.0

    for u in ordered[1:]:
        uh = max(0.0, u['h'] or 0.0)
        uy0 = u['y']
        uy1 = uy0 + uh
        uyc = uy0 + uh / 2.0
        min_h = min(uh, band_h)
        overlap = min(uy1, band_y1) - max(uy0, band_y0)
        same_band = (min_h > 0 and overlap / min_h >= 0.50) or (abs(uyc - band_yc) <= 10.0)
        if same_band:
            cur.append(u)
            band_y0 = min(band_y0, uy0)
            band_y1 = max(band_y1, uy1)
            band_h = max(0.0, band_y1 - band_y0)
            band_yc = (band_y0 + band_y1) / 2.0
        else:
            bands.append(cur)
            cur = [u]
            band_y0 = uy0
            band_h = uh
            band_y1 = uy1
            band_yc = uyc
    bands.append(cur)
    result = []
    for band in bands:
        band.sort(key=lambda u: (u['x'], u['y'], u['orig_idx']))
        result.extend(band)
    return result


def _detect_regions(page, located_current):
    """Conservative multi-region detection: non-overlapping frames/modals, clean X-gutters, or single canvas."""
    if not located_current:
        return []
    located_boxes = [(idx, w, w['canvas_bbox']) for idx, w in located_current]
    by_uid = defaultdict(list)
    for idx, w, _ in located_boxes:
        by_uid[w['uid']].append((idx, w))

    # 1. Inspect region_candidates for frames/modals.
    raw_cands = []
    for cand in page.get('region_candidates', []):
        b = cand.get('bbox')
        if not _has_valid_size(b) or b['w'] < 120 or b['h'] < 80:
            continue
        anchors = by_uid.get(cand.get('anchor_uid'), [])
        if not anchors:
            continue
        anchor_idx, anchor_w = anchors[0]
        if (anchor_w.get('model') or {}).get('type') == 'table':
            continue
        inside_cnt = sum(
            1 for idx, _, wb in located_boxes
            if idx != anchor_idx and _has_valid_size(wb) and _contains_point(b, *_center(wb))
        )
        cov = inside_cnt / max(1, len(located_boxes) - 1)
        raw_cands.append({
            'anchor_idx': anchor_idx,
            'anchor_uid': anchor_w['uid'],
            'anchor_label': anchor_w.get('model', {}).get('label') or anchor_w.get('data_label') or anchor_w.get('text', '')[:40],
            'bbox': b,
            'area': b['w'] * b['h'],
            'inside_cnt': inside_cnt,
            'cov': cov,
            'kind': 'frame',
        })

    top_cands = sorted([c for c in raw_cands if c['cov'] <= 0.85], key=lambda c: (-c['area'], c['anchor_idx']))
    selected = []
    for c in top_cands:
        if all(_inter_area(c['bbox'], s['bbox']) / min(c['area'], s['area']) <= 0.30 for s in selected):
            selected.append(c)

    # Detect nested modal/popup candidates inside selected frames or a full-canvas wrapper.
    if selected:
        modals = []
        modal_cands = sorted([c for c in raw_cands if c['inside_cnt'] >= 3], key=lambda c: (-c['area'], c['anchor_idx']))
        for c in modal_cands:
            if any(c['anchor_idx'] == s['anchor_idx'] for s in selected):
                continue
            parent = next((s for s in selected if _contains_point(s['bbox'], *_center(c['bbox']))), None)
            if parent and c['area'] <= 0.55 * parent['area'] and parent['inside_cnt'] - c['inside_cnt'] >= 3:
                if all(_inter_area(c['bbox'], m['bbox']) / min(c['area'], m['area']) <= 0.30 for m in modals):
                    modal = dict(c, kind='modal')
                    modals.append(modal)
        selected.extend(modals)
    else:
        wrappers = [c for c in raw_cands if c['cov'] > 0.85]
        if wrappers:
            wrapper = max(wrappers, key=lambda c: c['area'])
            modals = []
            for c in sorted([c for c in raw_cands if c['cov'] <= 0.65 and c['inside_cnt'] >= 3],
                            key=lambda c: (-c['area'], c['anchor_idx'])):
                if c['anchor_idx'] != wrapper['anchor_idx'] and c['area'] < wrapper['area'] and len(located_boxes) - c['inside_cnt'] >= 3:
                    if all(_inter_area(c['bbox'], m['bbox']) / min(c['area'], m['area']) <= 0.30 for m in modals):
                        modals.append(dict(c, kind='modal'))
            if modals:
                selected = [wrapper] + modals

    if len(selected) >= 2:
        return selected

    # 2. Clean X-gutter column detection when < 2 frame regions exist.
    intervals = []
    for idx, w, b in located_boxes:
        if w.get('role') != 'connector' and _has_valid_size(b) and b['w'] > 0:
            intervals.append((b['x'], b['x'] + b['w']))
    if intervals:
        intervals.sort()
        merged = [list(intervals[0])]
        for x0, x1 in intervals[1:]:
            if x0 <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], x1)
            else:
                merged.append([x0, x1])
        bands = [[merged[0][0], merged[0][1]]]
        for x0, x1 in merged[1:]:
            if x0 - bands[-1][1] >= 80.0:
                bands.append([x0, x1])
            else:
                bands[-1][1] = max(bands[-1][1], x1)
        if len(bands) >= 2:
            col_regions = []
            for bx0, bx1 in bands:
                members = [
                    (idx, w, b) for idx, w, b in located_boxes
                    if w.get('role') != 'connector' and _has_valid_size(b) and bx0 <= _center(b)[0] <= bx1
                ]
                non_ann = [m for m in members if m[1].get('role') != 'annotation' and 'annotation_candidate' not in m[1].get('role_hints', [])]
                if len(non_ann) >= 2:
                    ubox = _union_bbox([b for _, _, b in members])
                    if ubox:
                        col_regions.append({
                            'anchor_idx': None,
                            'anchor_uid': None,
                            'anchor_label': '',
                            'bbox': ubox,
                            'area': ubox['w'] * ubox['h'],
                            'inside_cnt': len(members),
                            'cov': len(members) / max(1, len(located_boxes)),
                            'kind': 'column',
                        })
            if len(col_regions) >= 2:
                return col_regions

    return []


def _order_group_units(items_in_group, group_anchor_uid=None):
    """Form cohesive table and base-image+overlay units, then sort by row-band tolerance."""
    if not items_in_group:
        return []
    by_uid = defaultdict(list)
    by_idx = dict(items_in_group)
    children_map = defaultdict(list)
    idx_set = set(by_idx)
    for idx, w in items_in_group:
        by_uid[w['uid']].append((idx, w))
    for idx, w in items_in_group:
        puid = w.get('parent_uid') or w.get('model_parent_uid')
        if puid and puid in by_uid:
            children_map[puid].append(idx)

    consumed = set()
    units = []

    # 1. Native table units.
    table_roots = [
        (idx, w) for idx, w in items_in_group
        if (w.get('model') or {}).get('type') == 'table'
    ]
    for tidx, tw in table_roots:
        if tidx in consumed:
            continue
        desc = []
        queue = [tw['uid']]
        visited_uids = {tw['uid']}
        while queue:
            cur_uid = queue.pop(0)
            for cidx in children_map.get(cur_uid, []):
                if cidx in idx_set and cidx != tidx and cidx not in consumed:
                    cw = by_idx[cidx]
                    desc.append((cidx, cw))
                    if cw['uid'] not in visited_uids:
                        visited_uids.add(cw['uid'])
                        queue.append(cw['uid'])
        consumed.add(tidx)
        for cidx, _ in desc:
            consumed.add(cidx)
        desc_units = [
            {'x': (cw.get('canvas_bbox') or {}).get('x') or 0.0,
             'y': (cw.get('canvas_bbox') or {}).get('y') or 0.0,
             'h': (cw.get('canvas_bbox') or {}).get('h') or 0.0,
             'orig_idx': cidx,
             'items': [(cidx, cw)]}
            for cidx, cw in desc
        ]
        sorted_desc = [pair for u in _sort_row_band(desc_units) for pair in u['items']]
        tb = tw.get('canvas_bbox') or _union_bbox([cw.get('canvas_bbox') for _, cw in desc]) or {'x': 0.0, 'y': 0.0, 'w': 0.0, 'h': 0.0}
        units.append({
            'x': tb.get('x') or 0.0,
            'y': tb.get('y') or 0.0,
            'h': tb.get('h') or 0.0,
            'orig_idx': tidx,
            'items': [(tidx, tw)] + sorted_desc,
        })

    # 2. Non-full-canvas base image + overlay units.
    remaining = [(idx, w) for idx, w in items_in_group if idx not in consumed]
    base_images = []
    for idx, w in remaining:
        b = w.get('canvas_bbox')
        if w.get('role') == 'image' and _has_valid_size(b) and b['w'] >= 80 and b['h'] >= 80:
            inside_cnt = sum(
                1 for oidx, ow in remaining
                if oidx != idx and _has_valid_size(ow.get('canvas_bbox')) and _contains_point(b, *_center(ow['canvas_bbox']))
            )
            cov = inside_cnt / max(1, len(remaining) - 1) if len(remaining) > 1 else 0.0
            if cov < 0.85 or w['uid'] == group_anchor_uid:
                base_images.append((idx, w, b, b['w'] * b['h']))

    base_idx_set = {idx for idx, _, _, _ in base_images}
    overlays_by_base = defaultdict(list)
    for idx, w in remaining:
        if idx in base_idx_set:
            continue
        wb = w.get('canvas_bbox')
        if not _has_valid_size(wb):
            continue
        cx, cy = _center(wb)
        owners = [
            (area, bidx) for bidx, _, bb, area in base_images
            if _contains_point(bb, cx, cy)
        ]
        if owners:
            owners.sort()
            overlays_by_base[owners[0][1]].append((idx, w))
            consumed.add(idx)

    for bidx, bw, bb, _ in base_images:
        consumed.add(bidx)
        ovs = overlays_by_base.get(bidx, [])
        ov_units = [
            {'x': (ow.get('canvas_bbox') or {}).get('x') or 0.0,
             'y': (ow.get('canvas_bbox') or {}).get('y') or 0.0,
             'h': (ow.get('canvas_bbox') or {}).get('h') or 0.0,
             'orig_idx': oidx,
             'items': [(oidx, ow)]}
            for oidx, ow in ovs
        ]
        sorted_ovs = [pair for u in _sort_row_band(ov_units) for pair in u['items']]
        units.append({
            'x': bb['x'],
            'y': bb['y'],
            'h': bb['h'],
            'orig_idx': bidx,
            'items': [(bidx, bw)] + sorted_ovs,
        })

    # 3. Remaining single widgets.
    for idx, w in items_in_group:
        if idx in consumed:
            continue
        b = w.get('canvas_bbox') or {}
        units.append({
            'x': b.get('x') or 0.0,
            'y': b.get('y') or 0.0,
            'h': b.get('h') or 0.0,
            'orig_idx': idx,
            'items': [(idx, w)],
        })

    sorted_units = _sort_row_band(units)
    return [pair for u in sorted_units for pair in u['items']]


def _group_hint(items, default_hint=''):
    for _, w in items:
        txt = (w.get('text') or '').strip()
        if txt:
            return txt[:48]
        lbl = (w.get('model') or {}).get('label') or w.get('data_label') or ''
        if lbl:
            return str(lbl)[:48]
    return default_hint[:48]


def build_page_plan(page, include_history=False):
    """Stage A: order and group every item in scope, enforcing O(N) pre-filter index conservation."""
    raw_widgets = page.get('widgets', [])
    all_indexed = list(enumerate(raw_widgets))
    current_indexed = [(i, w) for i, w in all_indexed if w.get('scope') != 'historical']
    historical_indexed = [(i, w) for i, w in all_indexed if w.get('scope') == 'historical']
    hidden_in_current = sum(1 for _, w in current_indexed if (w.get('model') or {}).get('visible') is False)

    expected_indices = {i for i, _ in current_indexed}
    if include_history:
        expected_indices |= {i for i, _ in historical_indexed}

    groups = []
    has_page_meta = bool(page.get('page_notes') or page.get('page_annotations') or page.get('page_interactions'))
    if has_page_meta:
        groups.append({
            'gid': 'G0',
            'kind': 'page_meta',
            'bbox': None,
            'hint': 'page notes / annotations / interactions',
            'anchor_label': '',
            'near': [],
            'connects': [],
            'items': [{'kind': 'page_meta', 'orig_idx': -1, 'widget': None}],
        })

    located_current = [(i, w) for i, w in current_indexed if position(w) is not None]
    unlocated_current = [(i, w) for i, w in current_indexed if position(w) is None]

    regions = _detect_regions(page, located_current)
    region_buckets = [[] for _ in regions]
    ungrouped = []
    peripheral = []
    cross_connectors = []

    if regions:
        # Sort regions deterministically in row-band reading order before assigning G1..Gk.
        reg_units = [
            {'x': r['bbox']['x'], 'y': r['bbox']['y'], 'h': r['bbox']['h'], 'orig_idx': idx, 'reg': r}
            for idx, r in enumerate(regions)
        ]
        regions = [u['reg'] for u in _sort_row_band(reg_units)]
        region_buckets = [[] for _ in regions]

        # Build table root membership so tables move atomically with their root.
        by_uid = defaultdict(list)
        children_map = defaultdict(list)
        for i, w in located_current:
            by_uid[w['uid']].append((i, w))
        for i, w in located_current:
            puid = w.get('parent_uid') or w.get('model_parent_uid')
            if puid and puid in by_uid:
                children_map[puid].append(i)

        table_owner_region = {}
        for i, w in located_current:
            if (w.get('model') or {}).get('type') == 'table':
                wb = w.get('canvas_bbox')
                reg_idx = None
                if _has_valid_size(wb):
                    cx, cy = _center(wb)
                    hits = [(r['area'], ri) for ri, r in enumerate(regions) if _contains_point(r['bbox'], cx, cy)]
                    if hits:
                        hits.sort()
                        reg_idx = hits[0][1]
                if reg_idx is not None:
                    queue = [w['uid']]
                    seen = {w['uid']}
                    table_owner_region[i] = reg_idx
                    while queue:
                        cu = queue.pop(0)
                        for ci in children_map.get(cu, []):
                            table_owner_region[ci] = reg_idx
                            cw = raw_widgets[ci]
                            if cw['uid'] not in seen:
                                seen.add(cw['uid'])
                                queue.append(cw['uid'])

        # Map non-connectors to regions first.
        uid_to_region = {}
        non_connectors = [(i, w) for i, w in located_current if w.get('role') != 'connector']
        connectors = [(i, w) for i, w in located_current if w.get('role') == 'connector']

        max_right = max(r['bbox']['x'] + r['bbox']['w'] for r in regions)
        max_bottom = max(r['bbox']['y'] + r['bbox']['h'] for r in regions)

        for i, w in non_connectors:
            reg_idx = table_owner_region.get(i)
            if reg_idx is None:
                anchor_match = [ri for ri, r in enumerate(regions) if r['anchor_idx'] == i]
                if anchor_match:
                    reg_idx = anchor_match[0]
            if reg_idx is None:
                wb = w.get('canvas_bbox')
                if _has_valid_size(wb):
                    cx, cy = _center(wb)
                    hits = [(r['area'], ri) for ri, r in enumerate(regions) if _contains_point(r['bbox'], cx, cy)]
                    if hits:
                        hits.sort()
                        reg_idx = hits[0][1]
                elif position(w) is not None:
                    px, py = wb['x'], wb['y']
                    hits = [(r['area'], ri) for ri, r in enumerate(regions) if _contains_point(r['bbox'], px, py)]
                    if hits:
                        hits.sort()
                        reg_idx = hits[0][1]
            if reg_idx is not None:
                region_buckets[reg_idx].append((i, w))
                uid_to_region.setdefault(w['uid'], reg_idx)
            else:
                wb = w.get('canvas_bbox') or {}
                is_ann = w.get('role') == 'annotation' or 'annotation_candidate' in w.get('role_hints', [])
                outside_edge = (wb.get('x') is not None and wb['x'] > max_right) or (wb.get('y') is not None and wb['y'] > max_bottom)
                if is_ann or outside_edge:
                    pt = _center(wb) if _has_valid_size(wb) else (wb.get('x') or 0.0, wb.get('y') or 0.0)
                    nearest_ri = min(range(len(regions)), key=lambda ri: distance(pt, regions[ri]['bbox']))
                    peripheral.append((i, w, nearest_ri))
                else:
                    ungrouped.append((i, w))

        # Route connectors: cross-region if touching >=2 distinct regions.
        for i, w in connectors:
            touched = set()
            conn = w.get('connector') or {}
            for pt_key in ('origin', 'far_point'):
                pt = conn.get(pt_key)
                if isinstance(pt, (list, tuple)) and len(pt) == 2:
                    for ri, r in enumerate(regions):
                        if distance(pt, r['bbox']) <= 24.0:
                            touched.add(ri)
            for cand_key in ('origin_candidates', 'far_candidates'):
                for c in (conn.get(cand_key) or [])[:2]:
                    if c.get('uid') in uid_to_region and c.get('distance', 9999) <= 40.0:
                        touched.add(uid_to_region[c['uid']])
            wb = w.get('canvas_bbox')
            if _has_valid_size(wb):
                for ri, r in enumerate(regions):
                    if _inter_area(wb, r['bbox']) > 0:
                        touched.add(ri)
            if len(touched) >= 2:
                cross_connectors.append((i, w, sorted(touched)))
            elif len(touched) == 1:
                only_ri = next(iter(touched))
                region_buckets[only_ri].append((i, w))
            else:
                wb = w.get('canvas_bbox') or {}
                is_ann = False
                outside_edge = (wb.get('x') is not None and wb['x'] > max_right) or (wb.get('y') is not None and wb['y'] > max_bottom)
                if outside_edge or is_ann:
                    pt = _center(wb) if _has_valid_size(wb) else (wb.get('x') or 0.0, wb.get('y') or 0.0)
                    nearest_ri = min(range(len(regions)), key=lambda ri: distance(pt, regions[ri]['bbox']))
                    peripheral.append((i, w, nearest_ri))
                else:
                    ungrouped.append((i, w))
    else:
        # Single canvas fallback while still isolating peripheral annotations.
        ann_items = [
            (i, w) for i, w in located_current
            if w.get('role') == 'annotation' or 'annotation_candidate' in w.get('role_hints', [])
        ]
        ann_set = {i for i, _ in ann_items}
        main_items = [(i, w) for i, w in located_current if i not in ann_set]
        if main_items:
            regions = [{'kind': 'canvas', 'bbox': _union_bbox([w.get('canvas_bbox') for _, w in main_items]), 'anchor_uid': None, 'anchor_label': ''}]
            region_buckets = [main_items]
            for i, w in ann_items:
                peripheral.append((i, w, 0))
        elif ann_items:
            regions = [{'kind': 'canvas', 'bbox': _union_bbox([w.get('canvas_bbox') for _, w in ann_items]), 'anchor_uid': None, 'anchor_label': ''}]
            region_buckets = [ann_items]

    # Assign sequential G1..Gk to non-empty region buckets.
    reg_idx_to_gid = {}
    next_gid = 1
    for ri, r in enumerate(regions):
        bucket = region_buckets[ri]
        if not bucket:
            continue
        gid = f'G{next_gid}'
        next_gid += 1
        reg_idx_to_gid[ri] = gid
        ordered_pairs = _order_group_units(bucket, group_anchor_uid=r.get('anchor_uid'))
        groups.append({
            'gid': gid,
            'kind': r['kind'],
            'bbox': r['bbox'],
            'hint': _group_hint(ordered_pairs, r.get('anchor_label', '')),
            'anchor_label': r.get('anchor_label', ''),
            'near': [],
            'connects': [],
            'items': [{'kind': 'widget', 'orig_idx': idx, 'widget': w} for idx, w in ordered_pairs],
        })

    if ungrouped:
        gid = f'G{next_gid}'
        next_gid += 1
        ordered_pairs = _order_group_units(ungrouped)
        groups.append({
            'gid': gid,
            'kind': 'ungrouped',
            'bbox': _union_bbox([w.get('canvas_bbox') for _, w in ordered_pairs]),
            'hint': _group_hint(ordered_pairs, 'ungrouped located items'),
            'anchor_label': '',
            'near': [],
            'connects': [],
            'items': [{'kind': 'widget', 'orig_idx': idx, 'widget': w} for idx, w in ordered_pairs],
        })

    if peripheral:
        gid = f'G{next_gid}'
        next_gid += 1
        periph_pairs = [(i, w) for i, w, _ in peripheral]
        ordered_pairs = _order_group_units(periph_pairs)
        near_gids = sorted({reg_idx_to_gid[ri] for _, _, ri in peripheral if ri in reg_idx_to_gid})
        near_by_idx = {i: reg_idx_to_gid.get(ri) for i, _, ri in peripheral}
        groups.append({
            'gid': gid,
            'kind': 'peripheral',
            'bbox': _union_bbox([w.get('canvas_bbox') for _, w in ordered_pairs]),
            'hint': _group_hint(ordered_pairs, 'peripheral notes / edge items'),
            'anchor_label': '',
            'near': near_gids,
            'connects': [],
            'items': [
                {'kind': 'widget', 'orig_idx': idx, 'widget': w, 'near': [near_by_idx[idx]] if near_by_idx.get(idx) else []}
                for idx, w in ordered_pairs
            ],
        })

    if cross_connectors:
        gid = f'G{next_gid}'
        next_gid += 1
        conn_pairs = [(i, w) for i, w, _ in cross_connectors]
        ordered_pairs = _order_group_units(conn_pairs)
        conn_by_idx = {i: [reg_idx_to_gid[ri] for ri in rlist if ri in reg_idx_to_gid] for i, _, rlist in cross_connectors}
        all_connects = sorted({g for glist in conn_by_idx.values() for g in glist})
        groups.append({
            'gid': gid,
            'kind': 'cross_region_connectors',
            'bbox': _union_bbox([w.get('canvas_bbox') for _, w in ordered_pairs]),
            'hint': _group_hint(ordered_pairs, 'cross-region connectors'),
            'anchor_label': '',
            'near': [],
            'connects': all_connects,
            'items': [
                {'kind': 'widget', 'orig_idx': idx, 'widget': w, 'connects': conn_by_idx.get(idx, [])}
                for idx, w in ordered_pairs
            ],
        })

    if unlocated_current:
        gid = f'G{next_gid}'
        next_gid += 1
        ordered_pairs = sorted(unlocated_current, key=lambda pair: pair[0])
        groups.append({
            'gid': gid,
            'kind': 'unlocated',
            'bbox': None,
            'hint': _group_hint(ordered_pairs, 'widgets without canvas coordinates'),
            'anchor_label': '',
            'near': [],
            'connects': [],
            'items': [{'kind': 'widget', 'orig_idx': idx, 'widget': w} for idx, w in ordered_pairs],
        })

    if include_history and historical_indexed:
        gid = f'G{next_gid}'
        next_gid += 1
        hist_located = [(i, w) for i, w in historical_indexed if position(w) is not None]
        hist_unlocated = [(i, w) for i, w in historical_indexed if position(w) is None]
        ordered_pairs = _order_group_units(hist_located) + sorted(hist_unlocated, key=lambda pair: pair[0])
        groups.append({
            'gid': gid,
            'kind': 'historical',
            'bbox': _union_bbox([w.get('canvas_bbox') for _, w in hist_located]),
            'hint': _group_hint(ordered_pairs, 'historical widgets'),
            'anchor_label': '',
            'near': [],
            'connects': [],
            'items': [{'kind': 'widget', 'orig_idx': idx, 'widget': w} for idx, w in ordered_pairs],
        })

    ordered_items = []
    for g in groups:
        for pos_in_group, item in enumerate(g['items']):
            item['group_id'] = g['gid']
            item['group_kind'] = g['kind']
            item['group_pos'] = pos_in_group
            item['group_ref'] = g
            ordered_items.append(item)

    # Mandatory O(N) conservation assertion before returning.
    actual_indices = [it['orig_idx'] for it in ordered_items if it['kind'] == 'widget']
    if len(actual_indices) != len(set(actual_indices)) or set(actual_indices) != expected_indices:
        raise RuntimeError(
            f'conservation_violation: expected={len(expected_indices)} actual={len(actual_indices)} '
            f'unique={len(set(actual_indices))}'
        )
    if has_page_meta and not any(it['kind'] == 'page_meta' for it in ordered_items):
        raise RuntimeError('conservation_violation: missing G0 page_meta')

    all_boxes = [w.get('canvas_bbox') for _, w in located_current]
    if include_history:
        all_boxes += [w.get('canvas_bbox') for _, w in historical_indexed]
    canvas_bounds = _union_bbox(all_boxes)

    return {
        'groups': groups,
        'ordered_items': ordered_items,
        'canvas_bounds': canvas_bounds,
        'current_count': len(current_indexed),
        'historical_count': len(historical_indexed),
        'hidden_in_current': hidden_in_current,
    }


def _render_widget_lines(out_dir_str, page_url, item):
    w = item['widget']
    orig_idx = item['orig_idx']
    lines = []
    head = [f"  {w['uid']}", f"idx={orig_idx}", f"L{w.get('html_line', '?')}", w['role']]
    if w.get('scope') == 'historical':
        head.append('scope=historical')
    bbox = _bbox_list(w.get('canvas_bbox'))
    if bbox is not None:
        head.append('bbox=' + compact(bbox))
    geo = w.get('geometry_status')
    if geo and geo != 'css_parent_offsets':
        head.append('geo=' + geo)
    model = w.get('model') or {}
    if model.get('visible') is False:
        head.append('visible=false')
    if w.get('state_path'):
        head.append('state=' + compact(w['state_path']))
    if w.get('scope_reason'):
        head.append('scope_reason=' + compact(w['scope_reason']))
    if w.get('role_hints'):
        head.append('role_hints=' + compact(w['role_hints']))
    label = model.get('label') or w.get('data_label')
    if label:
        head.append('label=' + compact(label))
    if item.get('near'):
        head.append('near=' + compact(item['near']))
    if item.get('connects'):
        head.append('connects=' + compact(item['connects']))

    # Text: never truncate normal product text; eliminate text/text_lines duplication.
    text_lines = w.get('text_lines')
    if text_lines and len(text_lines) > 1:
        head.append('lines=' + compact(text_lines))
    elif w.get('text'):
        head.append('text=' + compact(w['text']))
    if w.get('text_marks'):
        head.append('marks=' + compact(w['text_marks']))

    folded = False

    if w.get('controls'):
        controls_out = []
        for c in w['controls']:
            c_out = {
                k: v for k, v in c.items()
                if k not in {'attributes', 'options'} and v is not None and v is not False
            }
            raw_attrs = c.get('attributes') or {}
            extra_attrs = {}
            for k, v in raw_attrs.items():
                if k in {'id', 'type', 'value', 'placeholder', 'disabled', 'checked'}:
                    continue
                if k == 'class' and v == c.get('id'):
                    continue
                extra_attrs[k] = True if v is None else v
            if extra_attrs:
                if len(compact(extra_attrs)) > FOLD_THRESHOLD:
                    c_out['attributes'] = '[see full]'
                    folded = True
                else:
                    c_out['attributes'] = extra_attrs
            if 'options' in c and c['options']:
                if len(compact(c['options'])) > FOLD_THRESHOLD:
                    c_out['options'] = '[see full]'
                    folded = True
                else:
                    c_out['options'] = c['options']
            controls_out.append(c_out)
        head.append('controls=' + compact(controls_out))

    if w.get('images'):
        imgs_out = []
        for im in w['images']:
            im_out = {}
            src = im.get('src')
            if isinstance(src, str) and src.strip().lower().startswith('data:'):
                mime, nbytes, sha12 = _inline_info(src)
                im_out['src'] = f'[inline:data:{mime} bytes={nbytes} sha256={sha12}]'
                folded = True
            else:
                im_out['src'] = src
            if im.get('alt') is not None:
                im_out['alt'] = im['alt']
            imgs_out.append(im_out)
        head.append('images=' + compact(imgs_out))

    embedded = model.get('target') or w.get('frames')
    if embedded:
        head.append('embedded=' + compact(embedded))

    if w.get('connector'):
        conn = {k: v for k, v in w['connector'].items() if k != 'segments'}
        head.append('connector=' + compact(conn))

    if model.get('notes'):
        notes_val = model['notes']
        if len(compact(notes_val)) > FOLD_THRESHOLD:
            head.append('notes="[see full]"')
            folded = True
        else:
            head.append('notes=' + compact(notes_val))

    if w.get('interactions'):
        inter_val = w['interactions']
        if len(compact(inter_val)) > FOLD_THRESHOLD:
            head.append('interactions="[see full]"')
            folded = True
        else:
            head.append('interactions=' + compact(inter_val))

    lines.append(' '.join(head))
    if folded:
        cmd = ['query', out_dir_str, '--page', page_url, '--uid', w['uid'], '--full']
        if w.get('scope') == 'historical':
            cmd.append('--include-history')
        lines.append('    full: ' + shlex.join(cmd))
    return lines


def _render_page_meta_lines(out_dir_str, page_url, page):
    lines = []
    folded = False
    for key in ('page_notes', 'page_annotations', 'page_interactions'):
        val = page.get(key)
        if not val:
            continue
        rendered = compact(val)
        if len(rendered) > FOLD_THRESHOLD:
            lines.append(f'  {key}="[see --page-meta]"')
            folded = True
        else:
            lines.append(f'  {key}={rendered}')
    if folded:
        cmd = ['read', out_dir_str, '--page', page_url, '--page-meta']
        lines.append('    full: ' + shlex.join(cmd))
    return lines


def _render_item_lines(out_dir_str, page_url, page, item):
    if item['kind'] == 'page_meta':
        return _render_page_meta_lines(out_dir_str, page_url, page)
    return _render_widget_lines(out_dir_str, page_url, item)


def _render_assets_footer(page, batch_items, root):
    url = page['url']
    batch_uses = defaultdict(list)
    for it in batch_items:
        if it['kind'] != 'widget':
            continue
        w = it['widget']
        for im in w.get('images', []):
            akey = _asset_identity(url, im.get('src'))
            if w['uid'] not in batch_uses[akey]:
                batch_uses[akey].append(w['uid'])
    if not batch_uses:
        return []

    page_uses = defaultdict(list)
    for w in page.get('widgets', []):
        for im in w.get('images', []):
            akey = _asset_identity(url, im.get('src'))
            if akey in batch_uses:
                page_uses[akey].append(w['uid'])

    lines = ['Assets (visual=unread):']
    for (kind, key), b_uids in batch_uses.items():
        status = file_status(root, key) if kind == 'file' else kind
        all_uids = page_uses[(kind, key)]
        b_set = set(b_uids)
        other_uids = []
        seen_other = set()
        for u in all_uids:
            if u not in b_set and u not in seen_other:
                seen_other.add(u)
                other_uids.append(u)
        parts = [
            f'  asset={compact(key)}',
            f'status={status}',
            f'batch={compact(b_uids)}',
            f'page_uses={len(all_uids)}',
        ]
        if other_uids:
            if len(other_uids) > 10:
                shown = compact(other_uids[:MAX_OTHER_ASSET_UIDS])
                parts.append(f'other_uids={shown} (+{len(other_uids) - MAX_OTHER_ASSET_UIDS} more)')
            else:
                parts.append(f'other_uids={compact(other_uids)}')
        lines.append(' '.join(parts))
    return lines


def _build_next_cmd(args, next_cursor):
    cmd = ['read', args.output, '--at', next_cursor]
    for ch in args.chapter or []:
        cmd += ['--chapter', ch]
    for pg in args.page or []:
        cmd += ['--page', pg]
    if args.include_history:
        cmd.append('--include-history')
    if args.budget is not None:
        cmd += ['--budget', str(args.budget)]
    return shlex.join(cmd)


def run_toc(args):
    out_dir = Path(args.output)
    manifest = _load_manifest(out_dir)
    plan = build_scope_plan(
        out_dir, manifest,
        chapters=args.chapter, pages=args.page, include_history=args.include_history,
    )

    print(f"TOC | order_basis={plan['order_basis']} (for reading organization only; not workflow, version order, or priority)")
    print(
        f"export_total={plan['export_total']} | extracted_scope={plan['extracted_count']} "
        f"(requested_filters={compact(plan['requested_filters'])}) | outside_sitemap_count={plan['outside_sitemap_count']}"
    )
    print(
        f"reading_scope: readable={len(plan['readable_pages'])} "
        f"unextracted_in_export={len(plan['unextracted_pages'])} "
        f"missing_in_export={len(plan['missing_pages'])} "
        f"ambiguous_url_match={len(plan['ambiguous_pages'])} "
        f"include_history={compact(args.include_history)}"
    )
    if manifest.get('document_model_status', 'ok') != 'ok':
        print(f"document_model_status={manifest.get('document_model_status')} error={compact(manifest.get('document_model_error'))}")
    if plan['chapters'] or plan['pages']:
        print(f"filters: chapter={compact(plan['chapters'])} page={compact(plan['pages'])}")
    if plan['unmatched_chapter_filters']:
        print(f"unmatched_chapter_filters={compact(plan['unmatched_chapter_filters'])}")
    if plan['unmatched_page_filters']:
        print(f"unmatched_page_filters={compact(plan['unmatched_page_filters'])}")
    if plan['incomplete_scope']:
        print('WARNING: INCOMPLETE_SCOPE (unextracted/missing/ambiguous pages, unmatched chapter/page filters, or partial extract present in scope)')

    in_unlisted = False
    for e in plan['entries']:
        if e.get('outside_sitemap') and not in_unlisted:
            print('[Unlisted / Outside Sitemap]')
            in_unlisted = True
        if e['entry_type'] == 'folder':
            print(f"  [folder: empty] {e['sitemap_path']}")
            continue
        if e.get('is_alias'):
            target = e['alias_target']
            if target['kind'] == 'readable':
                print(f"  [alias -> see #{target['read_num']} {compact(target['exact_url'])}] path={compact(e['sitemap_path'])}")
            else:
                print(f"  [alias -> see not_extracted {compact(target['exact_url'])}] path={compact(e['sitemap_path'])}")
            continue
        if e['kind'] == 'readable':
            meta = e['meta']
            flags = []
            if e.get('duplicate_name'):
                flags.append('[duplicate_name]')
            if e.get('outside_sitemap'):
                flags.append('[outside_sitemap]')
            line = (
                f"  #{e['read_num']} url={compact(e['exact_url'])} name={compact(e['name'])} "
                f"path={compact(e['sitemap_path'])} widgets={meta.get('widgets', 0)} "
                f"hist={meta.get('historical_widgets', 0)} model={meta.get('model_status', 'unknown')}"
            )
            if flags:
                line += ' ' + ' '.join(flags)
            if e.get('also_referenced_at'):
                line += ' also_referenced_at=' + compact(e['also_referenced_at'])
            if meta.get('warnings'):
                line += ' warnings=' + compact(meta['warnings'])
            print(line)
        elif e['kind'] == 'unextracted_in_export':
            flags = ' [duplicate_name]' if e.get('duplicate_name') else ''
            print(
                f"  [not_extracted] url={compact(e['exact_url'])} name={compact(e['name'])} "
                f"path={compact(e['sitemap_path'])}{flags}"
            )
        elif e['kind'] == 'ambiguous_url_match':
            print(
                f"  [ambiguous_url_match] raw_url={compact(e['raw_url'])} name={compact(e['name'])} "
                f"path={compact(e['sitemap_path'])} candidates={compact(e['candidates'])}"
            )
        elif e['kind'] == 'missing_in_export':
            print(
                f"  [missing_in_export] raw_url={compact(e['raw_url'])} name={compact(e['name'])} "
                f"path={compact(e['sitemap_path'])}"
            )

    if plan['readable_pages']:
        cmd = ['read', args.output]
        for ch in args.chapter or []:
            cmd += ['--chapter', ch]
        for pg in args.page or []:
            cmd += ['--page', pg]
        if args.include_history:
            cmd.append('--include-history')
        print('start:', shlex.join(cmd))
    else:
        print('start: none')
    return 0


def _run_page_meta(out_dir, plan):
    readable = plan['readable_pages']
    if len(readable) != 1:
        info = [
            {'name': e['name'], 'url': e['exact_url'], 'sitemap_path': e['sitemap_path']}
            for e in readable
        ]
        raise ValueError('page_ambiguous: ' + json.dumps(info, ensure_ascii=False))
    entry = readable[0]
    meta = entry['meta']
    page_path = out_dir / meta['file']
    page = _read_json(page_path)
    if page.get('url') != meta['url']:
        raise ValueError('page_url_mismatch: check manifest and page evidence')
    result = {
        'url': page['url'],
        'name': page.get('name'),
        'sitemap_path': entry['sitemap_path'],
        'evidence_file': meta['file'],
        'model_status': page.get('model_status'),
        'warnings': page.get('warnings', []),
        'unmapped_html_uids': page.get('unmapped_html_uids', []),
        'model_only_uids': page.get('model_only_uids', []),
        'page_notes': page.get('page_notes', {}),
        'page_annotations': page.get('page_annotations', []),
        'page_interactions': page.get('page_interactions', {}),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def run_read(args):
    out_dir = Path(args.output)
    manifest = _load_manifest(out_dir)
    plan = build_scope_plan(
        out_dir, manifest,
        chapters=args.chapter, pages=args.page, include_history=args.include_history,
    )

    if args.page_meta:
        return _run_page_meta(out_dir, plan)

    readable = plan['readable_pages']
    if not readable:
        if args.at:
            raise ValueError('cursor_scope_mismatch: no readable pages in current scope')
        print(
            f"reading_scope: readable=0 unextracted_in_export={len(plan['unextracted_pages'])} "
            f"missing_in_export={len(plan['missing_pages'])} ambiguous_url_match={len(plan['ambiguous_pages'])}"
        )
        if plan['unmatched_chapter_filters']:
            print(f"unmatched_chapter_filters={compact(plan['unmatched_chapter_filters'])}")
        if plan['unmatched_page_filters']:
            print(f"unmatched_page_filters={compact(plan['unmatched_page_filters'])}")
        print(
            f"EOF | readable_pages_done=0/0 unextracted_in_export={len(plan['unextracted_pages'])} "
            f"missing_in_export={len(plan['missing_pages'])} ambiguous_url_match={len(plan['ambiguous_pages'])}"
        )
        if plan['incomplete_scope']:
            print(f"INCOMPLETE_SCOPE | run {shlex.join(['toc', args.output])} to inspect scope gaps or unmatched filters")
        return 0

    scope_fp = _scope_fingerprint(readable, args.include_history)
    page_cache = {}

    def load_page_state(p_idx):
        if p_idx in page_cache:
            return page_cache[p_idx]
        entry = readable[p_idx]
        meta = entry['meta']
        page_path = out_dir / meta['file']
        if not page_path.is_file():
            raise ValueError(f"evidence_file_missing: {meta['file']}")
        page_bytes = page_path.read_bytes()
        page = json.loads(page_bytes.decode('utf-8-sig'))
        if page.get('url') != meta['url']:
            raise ValueError('page_url_mismatch: check manifest and page evidence')
        page_plan = build_page_plan(page, include_history=args.include_history)
        pfp = _page_fingerprint(page_bytes, page_plan['ordered_items'], args.include_history)
        state = {
            'entry': entry,
            'meta': meta,
            'page': page,
            'plan': page_plan,
            'page_fp': pfp,
        }
        page_cache[p_idx] = state
        return state

    page_idx = 0
    item_offset = 0
    if args.at:
        parts = args.at.split(':')
        if len(parts) != 5 or parts[0] != 'v1':
            raise ValueError('invalid_cursor: expected v1:<scope_fp>:<page_fp>:<page_idx>:<item_offset>')
        _, cur_scope_fp, cur_page_fp, raw_pidx, raw_offset = parts
        try:
            page_idx = int(raw_pidx)
            item_offset = int(raw_offset)
        except ValueError as exc:
            raise ValueError('invalid_cursor: non-integer page_idx or item_offset') from exc
        if cur_scope_fp != scope_fp:
            raise ValueError(
                'cursor_scope_mismatch: scope or --include-history changed; '
                f'check filters or run {shlex.join(["toc", args.output])}'
            )
        if page_idx < 0 or page_idx >= len(readable):
            raise ValueError(f'cursor_out_of_range: page_idx={page_idx} total={len(readable)}')
        state = load_page_state(page_idx)
        if cur_page_fp != state['page_fp']:
            reanchor = shlex.join(['read', args.output, '--page', state['entry']['exact_url']] + (['--include-history'] if args.include_history else []))
            raise ValueError(
                'cursor_page_evidence_changed: current page evidence or ordering changed while HTML hash may be unchanged; '
                f're-anchor with {reanchor} or {shlex.join(["toc", args.output])}'
            )
        total_items = len(state['plan']['ordered_items'])
        if item_offset < 0 or (total_items > 0 and item_offset >= total_items) or (total_items == 0 and item_offset != 0):
            raise ValueError(f'cursor_item_offset_out_of_range: item_offset={item_offset} total={total_items}')
    else:
        state = load_page_state(0)

    entry = state['entry']
    meta = state['meta']
    page = state['page']
    page_plan = state['plan']
    ordered_items = page_plan['ordered_items']
    total_pages = len(readable)
    total_items = len(ordered_items)
    root = export_root(manifest.get('root'))
    budget = args.budget if args.budget is not None else DEFAULT_BUDGET

    # Pre-render each remaining item so Stage B slices strictly by rendered character budget.
    rendered_map = {}
    for pos in range(item_offset, total_items):
        rendered_map[pos] = _render_item_lines(args.output, page['url'], page, ordered_items[pos])

    if total_items == 0:
        end_offset = 0
    else:
        item_chars = [sum(len(ln) + 1 for ln in rendered_map[pos]) for pos in range(item_offset, total_items)]
        remaining_total_chars = sum(item_chars)
        remaining_count = total_items - item_offset
        if item_offset == 0 and remaining_count <= MAX_ITEMS_PER_BATCH and remaining_total_chars <= int(budget * 1.15):
            end_offset = total_items
        else:
            acc = 0
            end_offset = item_offset
            for offset_delta, chars in enumerate(item_chars):
                pos = item_offset + offset_delta
                if offset_delta >= MAX_ITEMS_PER_BATCH:
                    break
                if offset_delta > 0 and acc + chars > budget:
                    # Absorb tiny tail if total remaining fits within 1.15x budget and item cap.
                    if remaining_count <= MAX_ITEMS_PER_BATCH and remaining_total_chars <= int(budget * 1.15):
                        end_offset = total_items
                    break
                acc += chars
                end_offset = pos + 1
                # Prefer clean group boundary when >=50% budget used and next item starts a new group and overflows.
                if pos + 1 < total_items:
                    next_item = ordered_items[pos + 1]
                    cur_item = ordered_items[pos]
                    if next_item['group_id'] != cur_item['group_id'] and acc >= int(budget * 0.50):
                        next_chars = item_chars[offset_delta + 1]
                        if acc + next_chars > budget:
                            break
            if end_offset == item_offset:
                end_offset = item_offset + 1

    batch_items = ordered_items[item_offset:end_offset]

    # Output header (full PageMap on item_offset == 0; 1-line breadcrumb on continuation).
    if item_offset == 0:
        model_file = next(
            ((w.get('evidence') or {}).get('model_file') for w in page.get('widgets', []) if (w.get('evidence') or {}).get('model_file')),
            f"files/{Path(page['url']).stem}/data.js",
        )
        print(
            f"PAGE {page_idx + 1}/{total_pages} | url={compact(page['url'])} name={compact(page.get('name'))} "
            f"path={compact(entry['sitemap_path'])} order_basis={plan['order_basis']}"
        )
        print(
            f"source: evidence_file={compact(meta['file'])} model_file={compact(model_file)} "
            f"page_html_sha256={page.get('source_sha256', 'missing')} root={'available' if root else 'unavailable'}"
        )
        print(
            f"status: model={page.get('model_status')} doc_model={manifest.get('document_model_status', 'unknown')} "
            f"history_policy={page.get('history_policy', 'not_assumed')} include_history={compact(args.include_history)} "
            f"warnings={compact(page.get('warnings', []))}"
        )
        if page.get('unmapped_html_uids') or page.get('model_only_uids'):
            print(
                f"unmapped: unmapped_html_uids={compact(page.get('unmapped_html_uids', []))} "
                f"model_only_uids={compact(page.get('model_only_uids', []))}"
            )
        print(
            f"counts: current={page_plan['current_count']} hidden_in_current={page_plan['hidden_in_current']} "
            f"historical={page_plan['historical_count']} items_total={total_items}"
        )
        if plan['pages'] and total_pages > 1:
            print(f"scope_note: matched {total_pages} pages for --page filter")
        print(
            f"PageMap (reading aid only; not business grouping) | "
            f"canvas_bounds={compact(_bbox_list(page_plan['canvas_bounds']))}"
        )
        for g in page_plan['groups']:
            rc = dict(Counter(
                it['widget']['role'] if it['kind'] == 'widget' else 'page_meta'
                for it in g['items']
            ))
            extras = []
            if g['near']:
                extras.append('near=' + compact(g['near']))
            if g['connects']:
                extras.append('connects=' + compact(g['connects']))
            extra_str = (' ' + ' '.join(extras)) if extras else ''
            print(
                f"  {g['gid']} [{g['kind']}] bbox={compact(_bbox_list(g['bbox']))} "
                f"items={len(g['items'])} roles={compact(rc)} hint={compact(g['hint'])}{extra_str}"
            )
    else:
        print(
            f"PAGE {page_idx + 1}/{total_pages} (cont) | url={compact(page['url'])} name={compact(page.get('name'))} "
            f"evidence_file={compact(meta['file'])} items={item_offset + 1}..{end_offset}/{total_items}"
        )

    if total_items == 0:
        print('  (empty page: 0 readable items)')
    else:
        active_gid = None
        for idx_in_slice, pos in enumerate(range(item_offset, end_offset)):
            it = ordered_items[pos]
            g = it['group_ref']
            if it['group_id'] != active_gid:
                active_gid = it['group_id']
                extras = []
                if g['near']:
                    extras.append('near=' + compact(g['near']))
                if g['connects']:
                    extras.append('connects=' + compact(g['connects']))
                extra_str = (' ' + ' '.join(extras)) if extras else ''
                if idx_in_slice == 0 and it['group_pos'] > 0:
                    anchor_str = f" anchor={compact(g['anchor_label'])}" if g['anchor_label'] else ''
                    print(
                        f"GROUP {g['gid']} [{g['kind']}] (continued | context_repeat) "
                        f"bbox={compact(_bbox_list(g['bbox']))} hint={compact(g['hint'])}{anchor_str}{extra_str}"
                    )
                else:
                    print(
                        f"GROUP {g['gid']} [{g['kind']}] bbox={compact(_bbox_list(g['bbox']))} "
                        f"items={len(g['items'])} hint={compact(g['hint'])}{extra_str}"
                    )
            for ln in rendered_map[pos]:
                print(ln)

    for ln in _render_assets_footer(page, batch_items, root):
        print(ln)

    cur_cursor = f"v1:{scope_fp}:{state['page_fp']}:{page_idx}:{item_offset}"
    range_str = f"{item_offset + 1}..{end_offset}/{total_items}" if total_items > 0 else "0..0/0"
    print(f"cursor: {cur_cursor} | items={range_str}")

    if end_offset < total_items:
        next_cursor = f"v1:{scope_fp}:{state['page_fp']}:{page_idx}:{end_offset}"
        print('next:', _build_next_cmd(args, next_cursor))
    elif page_idx + 1 < total_pages:
        next_state = load_page_state(page_idx + 1)
        next_cursor = f"v1:{scope_fp}:{next_state['page_fp']}:{page_idx + 1}:0"
        print('next:', _build_next_cmd(args, next_cursor))
    else:
        if plan['unmatched_chapter_filters']:
            print(f"unmatched_chapter_filters={compact(plan['unmatched_chapter_filters'])}")
        if plan['unmatched_page_filters']:
            print(f"unmatched_page_filters={compact(plan['unmatched_page_filters'])}")
        print(
            f"EOF | readable_pages_done={total_pages}/{total_pages} "
            f"unextracted_in_export={len(plan['unextracted_pages'])} "
            f"missing_in_export={len(plan['missing_pages'])} "
            f"ambiguous_url_match={len(plan['ambiguous_pages'])}"
        )
        if plan['incomplete_scope']:
            print(
                f"INCOMPLETE_SCOPE | not entire scope was read; run "
                f"{shlex.join(['toc', args.output])} to inspect unextracted/missing/ambiguous pages or unmatched filters"
            )
    return 0
