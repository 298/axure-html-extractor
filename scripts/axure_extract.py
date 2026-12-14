#!/usr/bin/env python3
"""Evidence extraction for trusted Axure HTML exports; Python 3.9+, optional Node 18+."""
import argparse
import hashlib
import json
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from axure_geometry import normalize, region_candidates, brief

UID = re.compile(r'u\d+(?:-\d+)?$')
WRAPPERS = {'index.html', 'start.html', 'start_c_1.html', 'start_with_pages.html'}
VOID = {'input', 'img', 'br', 'hr', 'meta', 'link', 'area', 'base', 'embed', 'source', 'wbr'}


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def text(value):
    return re.sub(r'[\s\xa0]+', ' ', value).strip()


def read(path):
    return path.read_text(encoding='utf-8-sig', errors='strict')


def unpack(source, target):
    """Validate every member before writing; keep UTF-8 flags and decode legacy ZIP names."""
    with zipfile.ZipFile(source) as z:
        items = z.infolist()
        if len(items) > 50000 or sum(i.file_size for i in items) > 1024 ** 3:
            raise ValueError('unsafe_archive: archive limits exceeded (50000 files / 1 GiB)')
        planned, seen = [], set()
        for item in items:
            name = item.filename
            if not item.flag_bits & 0x800:
                raw = name.encode('cp437')
                # ASCII is identical; legacy Axure Windows exports commonly use GB18030.
                for encoding in ('utf8', 'gb18030'):
                    try:
                        name = raw.decode(encoding)
                        break
                    except UnicodeDecodeError:
                        continue
            name = name.replace('\\', '/')
            parts = PurePosixPath(name).parts
            mode = item.external_attr >> 16
            if (not parts or name.startswith('/') or '..' in parts or
                    re.match(r'^[A-Za-z]:', name) or stat.S_ISLNK(mode)):
                raise ValueError('unsafe_archive: invalid path or symlink')
            canonical = '/'.join(parts).casefold()
            if canonical in seen:
                raise ValueError('unsafe_archive: duplicate decoded path')
            seen.add(canonical)
            out = target.joinpath(*parts)
            if not out.resolve().is_relative_to(target.resolve()):
                raise ValueError('unsafe_archive: path escapes output')
            planned.append((item, out))
        for item, out in planned:
            if item.is_dir():
                out.mkdir(parents=True, exist_ok=True)
            else:
                out.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as inp, out.open('wb') as dest:
                    shutil.copyfileobj(inp, dest)


class ExportHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.widgets, self.stack, self.warnings = {}, [], []

    def owner(self):
        return next((f['uid'] for f in reversed(self.stack) if f.get('uid')), None)

    def widget(self, uid):
        return self.widgets.setdefault(uid, {
            'uid': uid, 'parent_uid': None, 'class': '', 'text': '',
            'controls': [], 'images': [], 'frames': [], 'html_style': '', 'html_line': self.getpos()[0]
        })

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        identifier = a.get('id', '')
        frame = {'tag': tag}
        if tag == 'div' and UID.fullmatch(identifier):
            if identifier in self.widgets:
                self.warnings.append('duplicate_html_id:' + identifier)
            w = self.widget(identifier)
            w.update(parent_uid=self.owner(), **{'class': a.get('class', ''),
                                               'data_label': a.get('data-label'),
                                               'html_style': a.get('style', '')})
            frame['uid'] = identifier
        uid = self.owner() or (identifier if UID.fullmatch(identifier) else None)
        if identifier.endswith('_text') and UID.fullmatch(identifier[:-5]):
            uid = identifier[:-5]
            frame.update(text_uid=uid, buf=[])
            self.widget(uid)
        if tag in {'input', 'select', 'textarea'}:
            base = identifier.removesuffix('_input')
            uid = base if UID.fullmatch(base) else uid
            if uid:
                control = {'tag': tag, 'id': identifier, 'type': a.get('type'),
                           'attributes': a,
                           'value': a.get('value'), 'placeholder': a.get('placeholder'),
                           'disabled': 'disabled' in a, 'checked': 'checked' in a}
                if tag == 'select': control['options'] = []
                self.widget(uid)['controls'].append(control)
                frame.update(control=control, buf=[])
        if tag == 'option':
            frame.update(option={'text': '', 'value': a.get('value'), 'selected': 'selected' in a}, buf=[])
        if tag == 'img' and uid:
            self.widget(uid)['images'].append({'src': a.get('src'), 'alt': a.get('alt')})
        if tag == 'iframe' and uid: self.widget(uid)['frames'].append({'src':a.get('src')})
        if tag == 'span' and a.get('style') and re.search('color|line-through',a['style']):
            frame.update(mark_uid=uid, mark_style=a['style'], buf=[])
        if tag == 'br': self.handle_data('\n')
        if tag in {'p', 'li'}: self.handle_data('\n')
        if tag not in VOID: self.stack.append(frame)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID: self.handle_endtag(tag)

    def handle_data(self, data):
        for frame in self.stack:
            if 'buf' in frame: frame['buf'].append(data)

    def handle_endtag(self, tag):
        index = next((i for i in range(len(self.stack) - 1, -1, -1)
                      if self.stack[i]['tag'] == tag), None)
        if index is None: return
        frames, self.stack = self.stack[index:], self.stack[:index]
        for frame in reversed(frames):
            value = text(''.join(frame.get('buf', [])))
            if 'text_uid' in frame:
                self.widget(frame['text_uid'])['text'] = value
                self.widget(frame['text_uid'])['text_lines'] = [text(t) for t in ''.join(frame['buf']).splitlines() if text(t)]
            if frame.get('mark_uid'):
                self.widget(frame['mark_uid']).setdefault('text_marks',[]).append({'text':value,'style':frame['mark_style']})
            if 'control' in frame and frame['tag'] == 'textarea': frame['control']['value'] = value
            if 'option' in frame:
                frame['option']['text'] = value
                select = next((f['control'] for f in reversed(self.stack)
                               if f.get('control', {}).get('tag') == 'select'), None)
                if select is not None: select['options'].append(frame['option'])


def css_geometry(css):
    records = defaultdict(dict)
    for m in re.finditer(r'(?:^|(?<=}))\s*#(u\d+(?:-\d+)?)(?:_(div|img|input|text|seg\d+))?\s*\{([^}]*)\}', css, re.M):
        uid, suffix, body = m.groups()
        props = dict(re.findall(r'(?:^|;)\s*([\w-]+)\s*:\s*([^;]+)', body))
        records[uid].setdefault(suffix or 'outer',{}).update(props)
    result = {}
    for uid, rules in records.items():
        outer = rules.get('outer', {})
        dims = {**rules.get('text', {}), **rules.get('input', {}),
                **rules.get('img', {}), **rules.get('div', {}), **outer}
        bbox = {}
        for key, prop in [('x', 'left'), ('y', 'top'), ('w', 'width'), ('h', 'height')]:
            value = outer.get(prop) if key in ('x', 'y') else dims.get(prop)
            number = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)px\s*', value or '')
            bbox[key] = float(number[1]) if number else None
        result[uid] = {'bbox': bbox, 'rules': rules}
    return result


def load_model(path, disabled=False):
    if disabled: return None, 'disabled', None
    if not path.is_file(): return None, 'missing', 'data.js not found'
    node = shutil.which('node') or shutil.which('node.exe')
    if not node: return None, 'unavailable', 'Node not found'
    try:
        r = subprocess.run([node, '--max-old-space-size=256', str(Path(__file__).with_name('read_model.js')),
                            str(path.resolve())], capture_output=True, text=True, encoding='utf8', timeout=10)
        if r.returncode: return None, 'failed', r.stderr.strip()[:300]
        return json.loads(r.stdout), 'ok', None
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return None, 'failed', type(exc).__name__


def model_index(cap):
    """Definitions and instances are separate: a master definition may occur many times."""
    definitions, instances = {}, {}

    def walk(value, pointer='', parent=None, states=None):
        states = states or []
        if isinstance(value, dict):
            is_object = 'id' in value and ('type' in value or 'styleType' in value)
            if is_object:
                definitions[value['id']] = {'raw': value, 'pointer': pointer, 'parent': parent,
                                            'states': states}
                parent = value['id']
                if 'PanelDiagram' in value.get('type', ''):
                    states = states + [{'id': value['id'], 'label': value.get('label') or value.get('name', '')}]
            for key, child in value.items():
                if key not in {'interactionMap', 'objectPaths', 'style', 'adaptiveStyles'}:
                    walk(child, pointer + '/' + key.replace('~', '~0').replace('/', '~1'), parent, states)
        elif isinstance(value, list):
            for i, child in enumerate(value): walk(child, pointer + '/' + str(i), parent, states)

    def paths(mapping, ids=None):
        for guid, info in mapping.items():
            if not isinstance(info, dict): continue
            chain = (ids or []) + [guid]
            if isinstance(info.get('scriptId'), str):
                instances[info['scriptId']] = {'guid': guid, 'instance_path': chain}
            paths({k: v for k, v in info.items() if isinstance(v, dict)}, chain)

    walk(cap.get('page', {}), '/page')
    walk(cap.get('masters', {}), '/masters')
    paths(cap.get('objectPaths', {}))
    return definitions, instances


def interaction_cases(widgets, page_interactions, instances):
    """Keep case ordering, full conditions and raw actions; target resolution is diagnostic."""
    by_guid = defaultdict(list)
    for uid, inst in instances.items(): by_guid[inst['guid']].append(uid)
    out = []

    def targets(value):
        found = []
        if isinstance(value, dict):
            if isinstance(value.get('objectPath'), list):
                ids = value['objectPath']
                exact = [uid for uid, inst in instances.items() if inst['instance_path'] == ids]
                found += exact or (by_guid.get(ids[-1], []) if ids else [])
            for child in value.values(): found += targets(child)
        elif isinstance(value, list):
            for child in value: found += targets(child)
        return found

    sources = [('page', page_interactions)] + [(w['uid'], w['interactions']) for w in widgets]
    for uid, events in sources:
        for event, definition in events.items():
            if not isinstance(definition, dict): continue
            for i, case in enumerate(definition.get('cases', [])):
                out.append({'source_uid': uid, 'event': event, 'case_index': i,
                            'condition': case.get('conditionString'), 'condition_ast': case.get('condition'),
                            'is_new_if_group': case.get('isNewIfGroup'), 'case_description': case.get('description'),
                            'actions': case.get('actions', []), 'target_uids': sorted(set(targets(case.get('actions', [])))),
                            'target_resolution': 'candidates_not_runtime_verified'})
    return out


def parse_page(root, html_path, no_model, history_above_origin=False):
    parser = ExportHTML()
    parser.feed(read(html_path))
    relative = html_path.relative_to(root).as_posix()
    folder = root / 'files' / html_path.stem
    css = css_geometry(read(folder / 'styles.css')) if (folder / 'styles.css').is_file() else {}
    cap, status, failure = load_model(folder / 'data.js', no_model)
    definitions, instances = model_index(cap or {})
    warnings = parser.warnings[:]
    if status != 'ok': warnings.append('interaction_coverage_unknown')
    unmatched = []
    for uid, w in parser.widgets.items():
        inst = instances.get(uid, {})
        definition = definitions.get(inst.get('guid'), {})
        model = definition.get('raw', {})
        style = model.get('style', {})
        w.update(model={'id': model.get('id'), 'type': model.get('type'), 'label': model.get('label'),
                        'target': model.get('target'), 'master_id': model.get('masterId'),
                        'visible': model.get('visible'), 'style': style, 'notes': model.get('notes'),
                        'adaptive_styles': model.get('adaptiveStyles', {})},
                 instance_path=inst.get('instance_path', []), state_path=definition.get('states', []),
                 model_pointer=definition.get('pointer'), interactions=model.get('interactionMap', {}),
                 css_bbox=css.get(uid, {}).get('bbox'), css_rules=css.get(uid, {}).get('rules', {}))
        w['evidence'] = {'html': relative, 'line': w['html_line'], 'selector': '#' + uid,
                         'model_file': 'files/' + html_path.stem + '/data.js',
                         'model_pointer': definition.get('pointer')}
        w['role_hints'] = [role for pattern, role in [('sticky|便签', 'annotation_candidate'),
                           ('connector|连接', 'connector_candidate'), ('imageBox|图片', 'image_candidate')]
                           if re.search(pattern, w['class'] + ' ' + str(model.get('type', '')) + ' ' + str(model.get('friendlyType', '')), re.I)]
        if status == 'ok' and not model: unmatched.append(uid)
        chain = inst.get('instance_path',[])
        parent_guid = definition.get('parent')
        parents = [u for u,i in instances.items() if i['guid']==parent_guid and i['instance_path'][:-1]==chain[:-1]]
        w['model_parent_uid'] = parents[0] if len(parents)==1 else next((u for u,i in instances.items() if len(chain)>1 and i['instance_path']==chain[:-1]),None)
    model_only = [uid for uid in instances if uid not in parser.widgets]
    if unmatched: warnings.append('unmapped_html_widgets')
    if model_only: warnings.append('model_only_widgets')
    pg = (cap or {}).get('page', {})
    if (cap or {}).get('adaptiveViews'): warnings.append('adaptive_views_require_browser')
    widgets = list(parser.widgets.values())
    current = normalize(widgets, history_above_origin)
    if any(w['geometry_status']=='requires_visual' for w in widgets):warnings.append('static_geometry_requires_visual')
    cases = interaction_cases(widgets, pg.get('interactionMap', {}), instances)
    return {'schema_version': '1.0', 'name': pg.get('name') or html_path.stem, 'url': relative,
            'source_sha256': hashlib.sha256(html_path.read_bytes()).hexdigest(), 'model_status': status,
            'model_error': failure, 'warnings': warnings, 'unmapped_html_uids': unmatched,
            'model_only_uids': model_only, 'widgets': widgets, 'interaction_cases': cases,
            'page_interactions': pg.get('interactionMap', {}), 'page_notes': pg.get('notes', {}),
            'page_annotations': pg.get('annotations', []),
            'history_policy': 'owner_confirmed_negative_canvas_y' if history_above_origin else 'not_assumed',
            'region_candidates': region_candidates(current), 'model_sources': {'definitions': len(definitions), 'instances': len(instances)},
            'excluded_candidates': [w['uid'] for w in widgets if w['role']=='excluded']}


def site_pages(sitemap):
    result = {}
    def walk(nodes, parents=()):
        for node in nodes or []:
            name = node.get('pageName') or node.get('name','')
            path = parents + (name,)
            if node.get('url'):
                result[unquote(node['url'])] = {'name':name,'sitemap_path':'/'.join(path)}
            walk(node.get('children'),path)
    walk((sitemap or {}).get('rootNodes'))
    return result


def extract(args):
    source, out = Path(args.source).resolve(), Path(args.out).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError('output_not_empty: choose a new output directory')
    out.mkdir(parents=True, exist_ok=True)
    if source.is_file() and source.suffix.lower() == '.zip':
        unpack(source, out / 'source')
        search = out / 'source'
    elif source.is_dir():
        if out == source or source in out.parents:
            raise ValueError('output_inside_source: choose a separate directory')
        search = source
    else: raise ValueError('source_not_found: expected ZIP or directory')
    roots = sorted({p.parent.parent for p in search.rglob('document.js') if p.parent.name == 'data' and '__MACOSX' not in p.parts})
    if not roots and (search / 'data/document.js').exists(): roots = [search]
    if not roots:
        roots = sorted({p.parent for p in search.rglob('files') if p.is_dir() and '__MACOSX' not in p.parts})
    if len(roots) != 1: raise ValueError('export_root_ambiguous: expected one export, found ' + str(len(roots)))
    root = roots[0]
    document, document_status, document_error = load_model(root / 'data/document.js', args.no_model)
    sitemap = site_pages((document or {}).get('sitemap'))
    inventory = sorted(p for p in root.glob('*.html') if p.name not in WRAPPERS)
    files = inventory
    if args.page:
        files = [p for p in files if any(token.casefold() in (p.name+' '+str(sitemap.get(p.name,{}))).casefold() for token in args.page)]
    if not files: raise ValueError('no_pages: no matching product HTML files')
    manifest = {'schema_version': '1.0', 'source': str(source), 'root': str(root),
                'document_model_status': document_status, 'document_model_error': document_error,
                'sitemap': (document or {}).get('sitemap'),
                'global_variables': (document or {}).get('globalVariables'),
                'discovered_page_count':len(inventory), 'requested_filters':args.page or [],
                'page_inventory':[{'url':p.name,**sitemap.get(p.name,{})} for p in inventory],
                'page_count': len(files), 'pages': [], 'scope': 'current evidence unless history explicitly requested; no semantic verification'}
    for html_path in files:
        page = parse_page(root, html_path, args.no_model, args.history_above_origin)
        file = 'pages/' + html_path.stem + '.json'
        save(out / file, page)
        current = [w for w in page['widgets'] if w['scope']=='current']
        historical = [w for w in page['widgets'] if w['scope']=='historical']
        current_ids = {w['uid'] for w in current} | {'page'}
        summary = {'name': page['name'], 'url': page['url'], 'file': file,
                   'sitemap_path':sitemap.get(page['url'],{}).get('sitemap_path'),
                   'widgets': len(current), 'total_widgets':len(page['widgets']), 'model_status': page['model_status'],
                   'mapped_widgets': sum(w['model']['id'] is not None for w in current),
                   'total_mapped_widgets':sum(w['model']['id'] is not None for w in page['widgets']),
                   'native_controls': sum(len(w['controls']) for w in current),
                   'historical_widgets':len(historical), 'historical_controls':sum(len(w['controls']) for w in historical),
                   'history_policy': page['history_policy'],
                   'interaction_cases': sum(c['source_uid'] in current_ids for c in page['interaction_cases']),
                   'role_counts':dict(Counter(w['role'] for w in current)), 'warnings': page['warnings']}
        manifest['pages'].append(summary)
        if not getattr(args, 'brief', False):
            print(json.dumps(summary, ensure_ascii=False))
    save(out / 'manifest.json', manifest)
    if getattr(args, 'brief', False):
        total_current = sum(p['widgets'] for p in manifest['pages'])
        total_hist = sum(p['historical_widgets'] for p in manifest['pages'])
        warn_pages = sum(1 for p in manifest['pages'] if p['warnings'])
        print(f"extracted_pages={manifest['page_count']}/{manifest['discovered_page_count']} current_widgets={total_current} historical_widgets={total_hist} pages_with_warnings={warn_pages} doc_model={document_status}")
        if manifest['requested_filters'] or manifest['page_count'] < manifest['discovered_page_count']:
            print(f"partial_extract=true requested_filters={json.dumps(manifest['requested_filters'], ensure_ascii=False)}")
    print('manifest:', out / 'manifest.json')


def origin_in_box(widget, box):
    b = widget.get('canvas_bbox') or {}
    x, y, width, height = box
    return (b.get('x') is not None and b.get('y') is not None and
            x <= b['x'] <= x + width and y <= b['y'] <= y + height)


def query(args):
    out = Path(args.output)
    manifest = json.loads(read(out / 'manifest.json'))
    needle = args.page.casefold()
    pages = [p for p in manifest['pages'] if needle == p['url'].casefold()]
    if not pages: pages = [p for p in manifest['pages'] if needle == p['name'].casefold()]
    if not pages: pages = [p for p in manifest['pages'] if needle in (p['name']+' '+p['url']+' '+str(p.get('sitemap_path',''))).casefold()]
    if len(pages) != 1: raise ValueError('page_ambiguous: ' + json.dumps([{k:p.get(k) for k in ['name','url','sitemap_path']} for p in pages], ensure_ascii=False))
    page = json.loads(read(out / pages[0]['file']))
    if args.command == 'query' and args.view and page.get('url') != pages[0]['url']:
        raise ValueError('page_url_mismatch: check manifest and page evidence')
    widgets = page['widgets']
    if not args.include_history: widgets = [w for w in widgets if w.get('scope') != 'historical']
    if args.command=='summary':
        boxes = [w['canvas_bbox'] for w in widgets if w.get('canvas_bbox') and all(v is not None for v in w['canvas_bbox'].values())]
        bounds = {'x':min(b['x'] for b in boxes),'y':min(b['y'] for b in boxes),
                  'right':max(b['x']+b['w'] for b in boxes),'bottom':max(b['y']+b['h'] for b in boxes)} if boxes else None
        result={'page':pages[0], 'role_counts':dict(Counter(w['role'] for w in widgets)), 'canvas_bounds':bounds,
                'region_candidate_count':len(page['region_candidates']),
                'regions':[{'anchor_uid':r['anchor_uid'],'bbox':r['bbox'],'members':len(r['candidate_members'])} for r in page['region_candidates'][:20]],
                'regions_truncated':len(page['region_candidates'])>20,
                'annotation_examples':[{'uid':w['uid'],'text':w['text'][:160]} for w in widgets if w['role']=='annotation'][:5],
                'warnings':page['warnings'],'history_policy':page['history_policy']}
        print(json.dumps(result,ensure_ascii=False,indent=2));return
    if args.role: widgets = [w for w in widgets if w['role'] in args.role]
    if args.uid: widgets = [w for w in widgets if w['uid'] in args.uid]
    if args.text: widgets = [w for w in widgets if args.text in json.dumps([w['text'], w['controls'], w['model'].get('notes')], ensure_ascii=False)]
    if args.box:
        widgets = [w for w in widgets if origin_in_box(w, args.box)]
    if args.view:
        from axure_view import show_view
        return show_view(args, manifest, pages[0], page, widgets)
    end = args.offset + args.limit
    result = {'page': page['name'], 'model_status': page['model_status'], 'warnings': page['warnings'],
              'history_policy': page.get('history_policy', 'not_assumed'), 'includes_history': args.include_history,
              'total_matches':len(widgets),'offset':args.offset,'next_offset':end if end<len(widgets) else None,
              'truncated':end<len(widgets),'widgets':widgets[args.offset:end] if args.full else [brief(w) for w in widgets[args.offset:end]]}
    if args.output_file: save(Path(args.output_file), result)
    else: print(json.dumps(result, ensure_ascii=False, indent=2))


def validate(args):
    """Check references and evidence completeness, NOT the truth of business interpretation."""
    out = Path(args.evidence)
    manifest = json.loads(read(out / 'manifest.json'))
    pages = {p['url']: json.loads(read(out / p['file'])) for p in manifest['pages']}
    index = {p: {w['uid']: w for w in page['widgets']} for p, page in pages.items()}
    payload = json.loads(read(Path(args.result)))
    relations = payload.get('relations') if isinstance(payload, dict) else None
    if not isinstance(relations, list): raise ValueError('relations must be an array')
    errors, ids = [], set()

    def error(rid, message): errors.append({'relation': rid, 'error': message})

    known_pages = {p['url'] for p in manifest.get('page_inventory',manifest['pages'])} | set(site_pages(manifest.get('sitemap')))

    def ref(rid, page, item, product=False, exact=False, navigation=False, historical=False):
        uid = item.get('uid')
        if exact and not isinstance(uid,str): error(rid,'evidence_uid_required');return None
        if navigation and uid is None and page in known_pages and page not in pages:return None
        if page not in pages:
            error(rid, 'unknown_page:' + str(page)); return None
        if uid == 'page':
            return {'text': '', 'model': {'notes': pages[page]['page_notes']},
                    'interactions': pages[page]['page_interactions']}
        if uid is None:
            if not item.get('visual_ref') and not item.get('label'):
                error(rid, 'missing_uid_or_visual_anchor')
            if product and not navigation and not item.get('visual_ref') and relation.get('status') not in {'unknown','conflict'}:
                error(rid,'visual_anchor_required_for_concept_object')
            return None
        if not isinstance(uid,str):error(rid,'invalid_uid');return None
        if uid not in index[page]: error(rid, 'unknown_uid:' + str(uid))
        w = index[page].get(uid)
        if w and not historical and w.get('scope')=='historical':error(rid,'historical_reference_in_current_relation')
        if w and product and (w.get('role') in {'annotation','connector','excluded'} or
                              'annotation_candidate' in w.get('role_hints',[])):
            error(rid,'evidence_object_used_as_product_control')
        return w

    for number, relation in enumerate(relations):
        if not isinstance(relation, dict): error(number, 'relation_must_be_object'); continue
        rid = relation.get('id', number)
        if not isinstance(rid,(str,int)):error(number,'invalid_relation_id');continue
        if rid in ids: error(rid, 'duplicate_relation_id')
        ids.add(rid)
        for key in ['id', 'page', 'trigger', 'condition', 'effects', 'status', 'evidence']:
            if key not in relation: error(rid, 'missing:' + key)
        page, status = relation.get('page'), relation.get('status')
        if not isinstance(status,str) or status not in {'observed', 'specified', 'inferred', 'conflict', 'unknown'}: error(rid, 'invalid_status')
        history = relation.get('scope')=='historical'
        trigger = relation.get('trigger')
        if not isinstance(trigger, dict): error(rid, 'trigger_must_be_object')
        else: ref(rid, page, trigger,product=True,historical=history)
        effects = relation.get('effects', [])
        if not isinstance(effects, list) or not effects: error(rid, 'effects_must_be_nonempty_array'); effects = []
        for effect in effects:
            if not isinstance(effect, dict): error(rid, 'effect_must_be_object'); continue
            if not effect.get('action'): error(rid, 'effect_action_required')
            target_kind=effect.get('target_kind','product')
            if target_kind not in {'product','outcome'}:error(rid,'invalid_target_kind')
            if target_kind=='outcome' and (effect.get('uid') is not None or not isinstance(effect.get('label'),str) or not effect['label'].strip()):
                error(rid,'outcome_requires_label_and_no_canvas_uid')
            ref(rid,effect.get('page') or page,effect,product=target_kind!='outcome',navigation=effect.get('action')=='navigate',historical=history)
        evidence = relation.get('evidence', [])
        if not isinstance(evidence, list) or not evidence: error(rid, 'evidence_required'); evidence = []
        kinds = set()
        for item in evidence:
            if not isinstance(item, dict): error(rid, 'evidence_must_be_object'); continue
            kind = item.get('kind')
            if not isinstance(kind,str):error(rid,'invalid_evidence_kind');continue
            kinds.add(kind)
            if kind not in {'model', 'annotation', 'visual', 'runtime', 'user'}: error(rid, 'invalid_evidence_kind')
            if kind in {'annotation', 'model'}:
                w = ref(rid,item.get('page') or page,item,exact=True,historical=history)
                if kind == 'annotation':
                    if not isinstance(item.get('quote'),str) or not text(item['quote']): error(rid, 'annotation_quote_required')
                    elif w and text(item['quote']) not in text(w['text'] + ' ' + json.dumps(w['model'].get('notes'), ensure_ascii=False)):
                        error(rid, 'quote_not_in_widget')
                if kind == 'model' and w and not w['interactions']: error(rid, 'model_has_no_widget_interaction')
            if kind in {'visual', 'runtime'} and not item.get('artifact'): error(rid, 'artifact_required')
            if kind == 'runtime' and (not item.get('steps') or not item.get('observed')): error(rid, 'runtime_steps_and_result_required')
            if kind == 'user' and not item.get('quote'): error(rid, 'user_quote_required')
        if status == 'observed' and 'runtime' not in kinds: error(rid, 'observed_requires_runtime_record')
        if status == 'specified' and not kinds.intersection({'model', 'annotation', 'user'}): error(rid, 'specified_requires_explicit_source')
        if status in {'conflict', 'unknown'} and not relation.get('question'): error(rid, 'question_required')
        if status=='inferred' and not relation.get('reason'):error(rid,'inference_reason_required')
    print(json.dumps({'checked': len(relations), 'errors': errors,
                      'semantic_accuracy': 'not_checked'}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='command', required=True)
    ex = sub.add_parser('extract', help='Extract ZIP/directory to a new evidence directory')
    ex.add_argument('source'); ex.add_argument('--out', required=True)
    ex.add_argument('--no-model', action='store_true', help='HTML/CSS only; interaction coverage becomes unknown')
    ex.add_argument('--page', action='append', help='Page name substring; repeatable')
    ex.add_argument('--history-above-origin', action='store_true', help='Owner-confirmed convention: negative CSS top and descendants are historical; retain separately')
    ex.add_argument('--brief', action='store_true', help='Print compact extraction summary instead of per-page JSON lines')
    ex.set_defaults(func=extract)
    t = sub.add_parser('toc', help='Show sitemap chapters, reading scope and unextracted/ambiguous pages')
    t.add_argument('output')
    t.add_argument('--chapter', action='append', help='Filter by sitemap chapter path/name; repeatable')
    t.add_argument('--page', action='append', help='Filter by exact URL, name, or substring; repeatable')
    t.add_argument('--include-history', action='store_true', help='Include separately retained historical widgets in reading plan')
    t.set_defaults(func=lambda a: __import__('axure_reader').run_toc(a))
    r = sub.add_parser('read', help='Continuously read pages in natural order with stateless cursors')
    r.add_argument('output')
    r.add_argument('--at', help='Stateless resume cursor from a previous read output')
    r.add_argument('--chapter', action='append', help='Filter by sitemap chapter path/name; repeatable')
    r.add_argument('--page', action='append', help='Filter by exact URL, name, or substring; repeatable')
    r.add_argument('--budget', type=int, default=None, help='Target rendered character budget per batch (default: 6000)')
    r.add_argument('--include-history', action='store_true', help='Include separately retained historical widgets')
    r.add_argument('--page-meta', action='store_true', help='Show full untruncated page-level notes, annotations and interactions for one page')
    r.set_defaults(func=lambda a: __import__('axure_reader').run_read(a))
    q = sub.add_parser('query', help='Read lightweight page evidence; --full opts into original styles')
    q.add_argument('output'); q.add_argument('--page', required=True)
    q.add_argument('--uid', action='append'); q.add_argument('--text')
    q.add_argument('--box', type=float, nargs=4, metavar=('X', 'Y', 'W', 'H'))
    q.add_argument('--limit', type=int, default=20); q.add_argument('--output-file')
    q.add_argument('--offset',type=int,default=0)
    q.add_argument('--role',action='append',choices=['annotation','connector','control','image','container','content','embedded_page','excluded'])
    q.add_argument('--full',action='store_true')
    q.add_argument('--view', action='store_true',
                   help='Plain text in canvas order, 20 per page. Incompatible with --full or --output-file')
    q.add_argument('--include-history', action='store_true', help='Include separately retained historical widgets')
    q.set_defaults(func=query)
    s = sub.add_parser('summary',help='Show current page role counts, canvas bounds and region anchors')
    s.add_argument('output');s.add_argument('--page',required=True);s.add_argument('--include-history',action='store_true')
    s.set_defaults(func=query)
    v = sub.add_parser('validate', help='Validate relation references and evidence slots, not semantic truth')
    v.add_argument('result'); v.add_argument('--evidence', required=True)
    v.set_defaults(func=validate)
    args = ap.parse_args()
    if args.command == 'query':
        if args.view and (args.full or args.output_file is not None):
            ap.error('--view cannot be combined with --full or --output-file')
        if args.box and any(size < 0 for size in args.box[2:]):
            ap.error('--box requires nonnegative W and H')
    if args.command == 'read':
        if args.budget is not None and args.budget < 1:
            ap.error('--budget must be positive')
        if args.page_meta and args.at:
            ap.error('--page-meta cannot be combined with --at')
    if getattr(args, 'limit', 1) < 1: ap.error('--limit must be positive')
    if getattr(args,'offset',0)<0:ap.error('--offset must be nonnegative')
    try: return args.func(args) or 0
    except (ValueError, OSError, zipfile.BadZipFile) as exc:
        print('ERROR:', exc, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
