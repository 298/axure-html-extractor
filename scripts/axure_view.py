"""Read one page of existing evidence. No rendering, downloads or evidence writes."""
import json
import shlex
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from axure_geometry import brief


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def position(widget):
    b = widget.get('canvas_bbox') or {}
    if b.get('x') is None or b.get('y') is None:
        return None
    return b['y'], b['x']


def report_box(widgets, box):
    """Audit the whole active scope, independent of filters and pagination."""
    x, y, width, height = box
    crossing = defaultdict(list)
    unlocated = visual = incomplete = 0
    for w in widgets:
        visual += w.get('geometry_status') == 'requires_visual'
        if position(w) is None:
            unlocated += 1
            continue
        b = w['canvas_bbox']
        if b.get('w') is None or b.get('h') is None:
            incomplete += 1
            continue
        bx, by = b['x'], b['y']
        if (bx < x or by < y) and bx <= x+width and by <= y+height and bx+b['w'] >= x and by+b['h'] >= y:
            crossing[w['role']].append(w['uid'])
    print(f'box={compact(box)} origin-only | crossing={sum(map(len, crossing.values()))}',
          *(f'{role}={",".join(ids)}' for role, ids in crossing.items()))
    print(f'unlocated={unlocated} incomplete_size={incomplete} requires_visual={visual}',
          '| check without --box and inspect uncertain geometry')


def asset_key(url, src):
    """Resolve browser-relative paths lexically before checking the filesystem."""
    if not src or not src.strip():
        return 'empty', src
    raw = src.strip().replace('\\', '/')
    if raw.lower().startswith('data:'):
        return 'inline', src
    try:
        parts = urlsplit(raw)
        if raw.startswith('//') or parts.scheme or parts.netloc:
            return 'external', src
        path = unquote(parts.path, errors='strict').replace('\\', '/')
    except ValueError:
        return 'invalid', src
    if not path:
        return 'empty', src
    if path.startswith('/') or ':' in path or '\x00' in path:
        return 'outside', src
    components = []
    # Page URLs in the manifest are filesystem-relative names, already decoded.
    for part in (PurePosixPath(url).parent / path).parts:
        if part == '..':
            if not components:
                return 'outside', src
            components.pop()
        elif ':' in part or '/' in part or '\\' in part:
            return 'outside', src
        else:
            components.append(part)
    return 'file', '/'.join(components)


def export_root(raw):
    try:
        if raw and Path(raw).is_absolute() and Path(raw).is_dir():
            return Path(raw).resolve(strict=True)
    except (ValueError, OSError, RuntimeError):
        pass
    return None


def file_status(root, key):
    if root is None:
        return 'root_unavailable'
    try:
        target = (root / key).resolve()
        if not target.is_relative_to(root):
            return 'outside'
        return 'local' if target.is_file() else 'missing'
    except (ValueError, OSError, RuntimeError):
        return 'unavailable'


def image_index(page, rows, root):
    """Index displayed assets only. Include every use on this canvas, even off-slice."""
    url = page['url']
    refs = {asset_key(url, im.get('src')): [] for _, w in rows for im in w.get('images', [])}
    if not refs:
        return
    for w in page['widgets']:
        for n, im in enumerate(w.get('images', [])):
            key = asset_key(url, im.get('src'))
            if key in refs:
                b = w.get('canvas_bbox')
                rect = [b.get(k) for k in ('x', 'y', 'w', 'h')] if b else None
                refs[key].append(f"{url}#{w['uid']} {w['scope']} {w['role']} {compact(rect)} images[{n}]")
    print('Images | all references on this page [x,y,w,h] | contents unread')
    for (kind, key), uses in refs.items():
        status = file_status(root, key) if kind == 'file' else kind
        # Inline bytes are already present verbatim in each displayed images array.
        label = 'data:' if kind == 'inline' else key
        print(f'asset={compact(label)} status={status} | ' + ' | '.join(uses))


def query_args(args, url):
    return ['query', args.output, '--page', url]


def continuation(args, url, end):
    cmd = query_args(args, url) + ['--view', '--offset', str(end), '--limit', str(args.limit)]
    if args.include_history:
        cmd.append('--include-history')
    for flag, values in [('--role', args.role), ('--uid', args.uid)]:
        for value in values or []:
            cmd += [flag, value]
    if args.text:
        cmd.append('--text=' + args.text)
    if args.box:
        cmd += ['--box', *map(str, args.box)]
    return shlex.join(cmd)


def show_widget(args, url, index, w):
    fields = brief(w)
    for key in ('uid', 'role', 'scope'):
        del fields[key]
    if w['model'].get('visible') is not None:
        fields['visible'] = w['model']['visible']
    for key in ('text_lines', 'state_path', 'role_hints', 'scope_reason'):
        if w.get(key):
            fields[key] = w[key]
    # Keep native attributes too (including constraints outside the brief subset).
    if w.get('controls'):
        fields['controls'] = [dict(c) for c in w['controls']]
    folded = False
    for record, key in [(fields, 'interactions'), (fields, 'notes')] + [
            (c, 'options') for c in fields.get('controls', [])]:
        if key in record and len(compact(record[key])) > 1024:
            folded = True
            record[key] = '[see full]'
    print(f"{url}#{w['uid']} {w['role']} scope={w['scope']} source_index={index}",
          *(f'{k}={compact(v)}' for k, v in fields.items() if v is not None))
    if folded:
        cmd = query_args(args, url) + ['--uid', w['uid'], '--full']
        if w['scope'] == 'historical':
            cmd.append('--include-history')
        print('full', shlex.join(cmd))


def scope_counts(widgets):
    counts = Counter(w['scope'] for w in widgets)
    return f"current={counts['current']} historical={counts['historical']}"


def show_view(args, manifest, meta, page, matches):
    url = page['url']
    root = export_root(manifest.get('root'))
    sitemap = compact(meta['sitemap_path']) if meta.get('sitemap_path') else 'missing'
    print(f"url={compact(url)} name={compact(page['name'])} sitemap_path={sitemap}",
          f"evidence_file={compact(meta['file'])}")
    print(f"page_html_sha256={page.get('source_sha256', 'missing')} (HTML only, verify export separately)",
          'root=' + ('available' if root else 'unavailable'))
    print(f"model_status={page['model_status']} warnings={compact(page['warnings'])}",
          f"document_model_status={manifest.get('document_model_status', 'unknown')}",
          f"history_policy={page.get('history_policy', 'not_assumed')}")
    print('page', scope_counts(page['widgets']), '| matched', scope_counts(matches),
          f'include_history={compact(args.include_history)}')
    print('Inspect evidence_file keys |', *(k + ('=yes' if page.get(k) else '=no')
          for k in ('page_notes', 'page_annotations', 'page_interactions')))
    if args.box:
        report_box((w for w in page['widgets'] if args.include_history or w['scope'] == 'current'), args.box)

    # Filters retain the original widget objects. Source indexes precede all filters.
    indexes = {id(w): i for i, w in enumerate(page['widgets'])}
    rows = [(indexes[id(w)], w) for w in matches]
    rows.sort(key=lambda row: (row[1]['scope'] == 'historical',
                               position(row[1]) or (float('inf'),), row[0]))
    end = args.offset + args.limit
    more = end < len(rows)
    print(f'total_matches={len(rows)} offset={args.offset} limit={args.limit}',
          f'truncated={compact(more)} next_offset={end if more else "none"}')
    if more:
        print('next', continuation(args, url, end))
    selected = rows[args.offset:end]
    for index, w in selected:
        show_widget(args, url, index, w)
    image_index(page, selected, root)
