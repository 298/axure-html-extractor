"""Synthetic adversarial tests for continuous reading (toc / read / extract --brief)."""
import base64
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/axure_extract.py'


def _make_widget(uid, xy=None, wh=(60, 20), role='content', scope='current',
                 text='', text_lines=None, html_line=10, parent_uid=None,
                 model_parent_uid=None, model=None, controls=None, images=None,
                 interactions=None, role_hints=None, state_path=None,
                 scope_reason=None, connector=None, geometry_status='css_parent_offsets'):
    bbox = dict(x=xy[0], y=xy[1], w=wh[0], h=wh[1]) if xy is not None else None
    w = {
        'uid': uid,
        'parent_uid': parent_uid,
        'model_parent_uid': model_parent_uid,
        'class': 'ax_default',
        'text': text,
        'controls': controls or [],
        'images': images or [],
        'frames': [],
        'html_style': '',
        'html_line': html_line,
        'model': model or {},
        'instance_path': [],
        'state_path': state_path or [],
        'model_pointer': None,
        'interactions': interactions or {},
        'css_bbox': bbox,
        'css_rules': {},
        'evidence': {'html': 'page.html', 'line': html_line, 'selector': '#' + uid},
        'role_hints': role_hints or [],
        'role': role,
        'canvas_bbox': bbox,
        'geometry_status': geometry_status,
        'scope': scope,
    }
    if text_lines is not None:
        w['text_lines'] = text_lines
    if scope_reason:
        w['scope_reason'] = scope_reason
    if connector:
        w['connector'] = connector
    return w


class ReaderContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)

    def cli(self, *args, code=0):
        run = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True, encoding='utf8',
        )
        self.assertEqual(run.returncode, code, f'cmd={args}\nstdout={run.stdout}\nstderr={run.stderr}')
        return run.stderr if code else run.stdout

    def write_evidence(self, out_dir, manifest, pages_map):
        (out_dir / 'pages').mkdir(parents=True, exist_ok=True)
        (out_dir / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')
        for rel_file, page_obj in pages_map.items():
            p = out_dir / rel_file
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(page_obj, ensure_ascii=False, indent=2), encoding='utf8')

    def collect_read_loop(self, *initial_args, max_steps=100):
        outputs = []
        out = self.cli('read', *initial_args)
        outputs.append(out)
        steps = 1
        while True:
            next_line = next((ln for ln in out.splitlines() if ln.startswith('next: ')), None)
            if next_line is None:
                break
            self.assertLess(steps, max_steps, 'exceeded max_steps in read loop')
            cmd = shlex.split(next_line[6:])
            out = self.cli(*cmd)
            outputs.append(out)
            steps += 1
        return outputs

    @staticmethod
    def extract_widget_idxs(outputs):
        idxs = []
        for out in outputs:
            for ln in out.splitlines():
                m = re.match(r'^  (u\d+(?:-\d+)?) idx=(\d+) L', ln)
                if m:
                    idxs.append(int(m.group(2)))
        return idxs

    def test_acceptance_case_1_exact_url_collision_cross_page_and_prefilter_index(self):
        out = self.base / 'ev_case1'
        pages_data = {
            'pages/p_space.json': {
                'schema_version': '1.0', 'name': 'Space Page', 'url': 'A B.html',
                'source_sha256': '1' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [_make_widget('u1', (10, 10), text='Space Exact')],
            },
            'pages/p_pct.json': {
                'schema_version': '1.0', 'name': 'Pct Page', 'url': 'A%20B.html',
                'source_sha256': '2' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [_make_widget('u1', (10, 10), text='Percent Exact')],
            },
            'pages/p_notes_only.json': {
                'schema_version': '1.0', 'name': 'Notes Only', 'url': 'notes_only.html',
                'source_sha256': '3' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {'summary': 'Page note on widgetless page'}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [], 'widgets': [],
            },
            'pages/p_blank.json': {
                'schema_version': '1.0', 'name': 'Blank', 'url': 'blank.html',
                'source_sha256': '4' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [], 'widgets': [],
            },
            'pages/p_detail1.json': {
                'schema_version': '1.0', 'name': 'Detail', 'url': 'ch1/detail.html',
                'source_sha256': '5' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [_make_widget('u1', (10, 10), text='Detail One')],
            },
            'pages/p_detail2.json': {
                'schema_version': '1.0', 'name': 'Detail', 'url': 'ch2/detail.html',
                'source_sha256': '6' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [_make_widget('u1', (10, 10), text='Detail Two')],
            },
            'pages/p_hist_mix.json': {
                'schema_version': '1.0', 'name': 'Hist Mix', 'url': 'hist_mix.html',
                'source_sha256': '7' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'owner_confirmed_negative_canvas_y',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [
                    _make_widget('u1', (10, -200), scope='historical', scope_reason='owner_confirmed_negative_canvas_y', text='Old 1'),
                    _make_widget('u2', (10, 20), scope='current', text='Curr 1'),
                    _make_widget('u3', (10, -100), scope='historical', scope_reason='owner_confirmed_negative_canvas_y', text='Old 2'),
                    _make_widget('u4', (10, 60), scope='current', text='Curr 2'),
                ],
            },
            'pages/p_unlisted.json': {
                'schema_version': '1.0', 'name': 'Unlisted', 'url': 'unlisted.html',
                'source_sha256': '8' * 64, 'model_status': 'ok', 'warnings': [],
                'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
                'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
                'region_candidates': [],
                'widgets': [_make_widget('u1', (10, 10), text='Outside Sitemap Page')],
            },
        }
        manifest = {
            'schema_version': '1.0',
            'root': str(self.base / 'missing_root'),
            'document_model_status': 'ok',
            'discovered_page_count': 9,
            'requested_filters': [],
            'sitemap': {'rootNodes': [
                {'pageName': 'EmptySec', 'children': []},
                {'pageName': 'Ch1', 'children': [
                    {'pageName': 'Space Page', 'url': 'A B.html'},
                    {'pageName': 'Pct Page', 'url': 'A%20B.html'},
                    {'pageName': 'Notes Only', 'url': 'notes_only.html'},
                    {'pageName': 'Blank', 'url': 'blank.html'},
                    {'pageName': 'Detail', 'url': 'ch1/detail.html'},
                    {'pageName': 'Ambiguous Ref', 'url': './A%20B.html?v=1'},
                    {'pageName': 'Unextracted', 'url': 'unextracted.html'},
                    {'pageName': 'Missing Target', 'url': 'missing.html'},
                ]},
                {'pageName': 'Ch2', 'children': [
                    {'pageName': 'Space Alias', 'url': 'A B.html'},
                    {'pageName': 'Detail', 'url': 'ch2/detail.html'},
                    {'pageName': 'Hist Mix', 'url': 'hist_mix.html'},
                ]},
            ]},
            'page_inventory': [
                {'url': 'A B.html', 'name': 'Space Page'},
                {'url': 'A%20B.html', 'name': 'Pct Page'},
                {'url': 'notes_only.html', 'name': 'Notes Only'},
                {'url': 'blank.html', 'name': 'Blank'},
                {'url': 'ch1/detail.html', 'name': 'Detail'},
                {'url': 'ch2/detail.html', 'name': 'Detail'},
                {'url': 'hist_mix.html', 'name': 'Hist Mix'},
                {'url': 'unlisted.html', 'name': 'Unlisted'},
                {'url': 'unextracted.html', 'name': 'Unextracted'},
            ],
            'pages': [
                {'name': p['name'], 'url': p['url'], 'file': f, 'widgets': len([w for w in p['widgets'] if w['scope'] == 'current']),
                 'historical_widgets': len([w for w in p['widgets'] if w['scope'] == 'historical']), 'model_status': 'ok', 'warnings': []}
                for f, p in pages_data.items()
            ],
        }
        self.write_evidence(out, manifest, pages_data)

        toc_out = self.cli('toc', str(out))
        self.assertIn('order_basis=sitemap_author_order', toc_out)
        self.assertIn('export_total=9 | extracted_scope=8', toc_out)
        self.assertIn('outside_sitemap_count=1', toc_out)
        self.assertIn('WARNING: INCOMPLETE_SCOPE', toc_out)
        self.assertIn('[folder: empty] EmptySec', toc_out)
        self.assertIn('url="A B.html"', toc_out)
        self.assertIn('url="A%20B.html"', toc_out)
        self.assertIn('[alias -> see #1 "A B.html"]', toc_out)
        self.assertIn('[ambiguous_url_match] raw_url="./A%20B.html?v=1"', toc_out)
        self.assertIn('[not_extracted] url="unextracted.html"', toc_out)
        self.assertIn('[missing_in_export] raw_url="missing.html"', toc_out)
        self.assertIn('[Unlisted / Outside Sitemap]', toc_out)
        self.assertIn('[duplicate_name]', toc_out)

        # Independent cross-page traversal verification against raw manifest['pages'].
        expected_urls = [p['url'] for p in manifest['pages']]
        batches = self.collect_read_loop(str(out), '--budget', '180')
        visited_urls = []
        for b in batches:
            for ln in b.splitlines():
                m = re.match(r'^PAGE \d+/\d+ \| url=("[^"]+")', ln)
                if m:
                    visited_urls.append(json.loads(m.group(1)))
        self.assertEqual(len(visited_urls), len(expected_urls))
        self.assertEqual(set(visited_urls), set(expected_urls))
        full_text = '\n'.join(batches)
        self.assertIn('Space Exact', full_text)
        self.assertIn('Percent Exact', full_text)
        self.assertIn('Page note on widgetless page', full_text)
        self.assertIn('(empty page: 0 readable items)', full_text)
        self.assertIn('EOF | readable_pages_done=8/8 unextracted_in_export=1 missing_in_export=1 ambiguous_url_match=1', batches[-1])
        self.assertIn('INCOMPLETE_SCOPE', batches[-1])

        # Filter-first then dedup: Ch2 alone must still read A B.html!
        ch2_batches = self.collect_read_loop(str(out), '--chapter', 'Ch2')
        ch2_text = '\n'.join(ch2_batches)
        self.assertIn('url="A B.html"', ch2_text)
        self.assertIn('Space Exact', ch2_text)
        self.assertNotIn('Percent Exact', ch2_text)

        # Duplicate-name read reads both pages; --page-meta rejects ambiguity.
        dup_out = '\n'.join(self.collect_read_loop(str(out), '--page', 'Detail'))
        self.assertIn('matched 2 pages for --page filter', dup_out)
        self.assertIn('Detail One', dup_out)
        self.assertIn('Detail Two', dup_out)
        self.assertIn('page_ambiguous', self.cli('read', str(out), '--page', 'Detail', '--page-meta', code=2))

        # Pre-filter original array index conservation on hist_mix.html (without & with --include-history).
        raw_hist_widgets = pages_data['pages/p_hist_mix.json']['widgets']
        for inc_flag, expected_set in [
            ([], {i for i, w in enumerate(raw_hist_widgets) if w['scope'] != 'historical'}),
            (['--include-history'], set(range(len(raw_hist_widgets)))),
        ]:
            hm_batches = self.collect_read_loop(str(out), '--page', 'hist_mix.html', '--budget', '120', *inc_flag)
            got_idxs = self.extract_widget_idxs(hm_batches)
            self.assertEqual(len(got_idxs), len(set(got_idxs)))
            self.assertEqual(set(got_idxs), expected_set)

        # Missing sitemap fallback -> filename_fallback.
        manifest_no_map = dict(manifest, sitemap=None)
        out2 = self.base / 'ev_nomap'
        self.write_evidence(out2, manifest_no_map, pages_data)
        self.assertIn('order_basis=filename_fallback', self.cli('toc', str(out2)))

    def test_category_2_layout_proximity_and_structure_fidelity(self):
        out = self.base / 'ev_cat2'
        # Page 1: side-by-side frame + modal, row-band, table, cross-region connector, peripheral, unlocated, ungrouped, G0, model_only_uids.
        widgets = [
            _make_widget('u1', (0, 0), (420, 400), role='container', model={'type': 'layer', 'label': 'Screen Left'}),
            _make_widget('u2', (20, 42), (60, 20), role='content', text='Amount'),
            _make_widget('u3', (90, 40), (100, 24), role='control', controls=[{'tag': 'input', 'id': 'u3_input', 'value': '10', 'attributes': {'max': '99'}}]),
            _make_widget('u4', (200, 41), (30, 20), role='content', text='USD'),
            # Modal inside left screen
            _make_widget('u5', (50, 120), (200, 180), role='container', model={'type': 'layer', 'label': 'Confirm Modal'}),
            _make_widget('u6', (70, 140), (140, 20), role='content', text='Modal Title'),
            _make_widget('u7', (70, 180), (140, 20), role='content', text='Modal Body'),
            _make_widget('u8', (70, 220), (80, 28), role='control', text='Confirm'),
            # Right screen with native table
            _make_widget('u10', (500, 0), (400, 400), role='container', model={'type': 'layer', 'label': 'Screen Right'}),
            _make_widget('u11', (520, 30), (300, 120), role='container', model={'type': 'table'}),
            _make_widget('u12', (520, 30), (150, 40), role='content', parent_uid='u11', text='Col A'),
            _make_widget('u13', (670, 30), (150, 40), role='content', parent_uid='u11', text='Col B'),
            _make_widget('u14', (520, 70), (150, 40), role='content', parent_uid='u11', text='Val A'),
            _make_widget('u15', (670, 70), (150, 40), role='content', parent_uid='u11', text='Val B'),
            # Cross-region connector
            _make_widget('u20', (415, 50), (90, 10), role='connector', connector={
                'origin': [415, 55], 'far_point': [505, 55],
                'origin_candidates': [{'uid': 'u1', 'distance': 0.0}],
                'far_candidates': [{'uid': 'u10', 'distance': 0.0}],
            }),
            # Peripheral annotation on right edge
            _make_widget('u21', (940, 20), (180, 60), role='annotation', role_hints=['annotation_candidate'], text='Right edge spec note'),
            # Ungrouped located widget in middle gap
            _make_widget('u22', (435, 200), (50, 20), role='content', text='Loose gap text'),
            # Unlocated widget
            _make_widget('u23', None, role='content', text='Unlocated note'),
        ]
        page = {
            'schema_version': '1.0', 'name': 'Layout Page', 'url': 'layout.html',
            'source_sha256': 'a' * 64, 'model_status': 'failed',
            'warnings': ['interaction_coverage_unknown', 'unmapped_html_widgets', 'model_only_widgets'],
            'unmapped_html_uids': ['u22'], 'model_only_uids': ['u99'],
            'history_policy': 'not_assumed',
            'page_notes': {'overview': 'P' * 1200},
            'page_annotations': ['Global note'],
            'page_interactions': {'onLoad': {'cases': [{'actions': []}]}},
            'region_candidates': [
                {'anchor_uid': 'u1', 'bbox': {'x': 0, 'y': 0, 'w': 420, 'h': 400}, 'candidate_members': ['u2', 'u3', 'u4', 'u5', 'u6', 'u7', 'u8']},
                {'anchor_uid': 'u5', 'bbox': {'x': 50, 'y': 120, 'w': 200, 'h': 180}, 'candidate_members': ['u6', 'u7', 'u8']},
                {'anchor_uid': 'u10', 'bbox': {'x': 500, 'y': 0, 'w': 400, 'h': 400}, 'candidate_members': ['u11', 'u12', 'u13', 'u14', 'u15']},
            ],
            'widgets': widgets,
        }
        manifest = {
            'schema_version': '1.0', 'root': str(self.base / 'none'), 'document_model_status': 'ok',
            'discovered_page_count': 2, 'requested_filters': [],
            'sitemap': {'rootNodes': [
                {'pageName': 'Layout Page', 'url': 'layout.html'},
                {'pageName': 'X-Gutter Page', 'url': 'xgutter.html'},
            ]},
            'page_inventory': [{'url': 'layout.html', 'name': 'Layout Page'}, {'url': 'xgutter.html', 'name': 'X-Gutter Page'}],
            'pages': [
                {'name': 'Layout Page', 'url': 'layout.html', 'file': 'pages/layout.json', 'widgets': len(widgets), 'historical_widgets': 0, 'model_status': 'failed', 'warnings': page['warnings']},
                {'name': 'X-Gutter Page', 'url': 'xgutter.html', 'file': 'pages/xgutter.json', 'widgets': 4, 'historical_widgets': 0, 'model_status': 'ok', 'warnings': []},
            ],
        }
        xgutter_page = {
            'schema_version': '1.0', 'name': 'X-Gutter Page', 'url': 'xgutter.html',
            'source_sha256': 'b' * 64, 'model_status': 'ok', 'warnings': [],
            'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
            'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
            'region_candidates': [],
            'widgets': [
                _make_widget('u1', (10, 10), (80, 20), text='Col1 A'),
                _make_widget('u2', (10, 50), (80, 20), text='Col1 B'),
                _make_widget('u3', (300, 10), (80, 20), text='Col2 A'),
                _make_widget('u4', (300, 50), (80, 20), text='Col2 B'),
            ],
        }
        self.write_evidence(out, manifest, {'pages/layout.json': page, 'pages/xgutter.json': xgutter_page})

        layout_out = self.cli('read', str(out), '--page', 'layout.html', '--budget', '50000')
        self.assertIn('G0 [page_meta]', layout_out)
        self.assertIn('[frame]', layout_out)
        self.assertIn('[modal]', layout_out)
        self.assertIn('[ungrouped]', layout_out)
        self.assertIn('[peripheral]', layout_out)
        self.assertIn('[cross_region_connectors]', layout_out)
        self.assertIn('[unlocated]', layout_out)
        self.assertIn('unmapped_html_uids=["u22"]', layout_out)
        self.assertIn('model_only_uids=["u99"]', layout_out)
        self.assertIn('model=failed', layout_out)
        # Row-band order check: Amount -> u3 -> USD
        pos_amt = layout_out.index('"Amount"')
        pos_inp = layout_out.index('  u3 idx=2')
        pos_usd = layout_out.index('"USD"')
        self.assertLess(pos_amt, pos_inp)
        self.assertLess(pos_inp, pos_usd)
        # Page meta expansion check
        meta_cmd = next(ln.strip()[6:] for ln in layout_out.splitlines() if '--page-meta' in ln and ln.strip().startswith('full: '))
        meta_json = json.loads(self.cli(*shlex.split(meta_cmd)))
        self.assertEqual(meta_json['page_notes']['overview'], 'P' * 1200)
        # X-gutter column detection check
        xg_out = self.cli('read', str(out), '--page', 'xgutter.html')
        self.assertEqual(xg_out.count('[column]'), 4)  # 2 in PageMap + 2 group headers

    def test_category_3_continuous_pagination_budgets_and_conservation(self):
        out = self.base / 'ev_cat3'
        long_product_text = 'L' * 1350
        widgets = [
            _make_widget('u1', (10, 10), (300, 300), role='container', model={'type': 'layer', 'label': 'Main Panel'}),
            _make_widget('u2', (20, 20), (200, 30), text=long_product_text, model={'visible': False, 'notes': 'N' * 1200}),
            _make_widget('u3', (20, 60), (200, 30), role='control',
                         controls=[{'tag': 'select', 'id': 'u3_input', 'attributes': {}, 'options': ['O' * 1200]}],
                         interactions={'onClick': {'cases': [{'actions': ['A' * 1200]}]}}),
        ]
        for idx in range(4, 24):
            widgets.append(_make_widget(f'u{idx}', (20, 60 + idx * 15), (150, 12), text=f'Row item {idx}'))
        page = {
            'schema_version': '1.0', 'name': 'Budget Page', 'url': 'budget.html',
            'source_sha256': 'c' * 64, 'model_status': 'ok', 'warnings': [],
            'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
            'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
            'region_candidates': [{'anchor_uid': 'u1', 'bbox': {'x': 10, 'y': 10, 'w': 300, 'h': 500}, 'candidate_members': [f'u{i}' for i in range(2, 24)]}],
            'widgets': widgets,
        }
        manifest = {
            'schema_version': '1.0', 'root': str(self.base / 'none'), 'document_model_status': 'ok',
            'discovered_page_count': 1, 'requested_filters': [],
            'sitemap': {'rootNodes': [{'pageName': 'Budget Page', 'url': 'budget.html'}]},
            'page_inventory': [{'url': 'budget.html', 'name': 'Budget Page'}],
            'pages': [{'name': 'Budget Page', 'url': 'budget.html', 'file': 'pages/budget.json', 'widgets': len(widgets), 'historical_widgets': 0, 'model_status': 'ok', 'warnings': []}],
        }
        self.write_evidence(out, manifest, {'pages/budget.json': page})

        for budget in (300, 800, 6000, 50000):
            batches = self.collect_read_loop(str(out), '--budget', str(budget))
            joined = '\n'.join(batches)
            # Normal long text must never be truncated.
            self.assertIn(long_product_text, joined)
            self.assertIn('visible=false', joined)
            # Folded fields should not dump raw 1200-char notes/options/interactions.
            self.assertNotIn('N' * 1200, joined)
            self.assertNotIn('O' * 1200, joined)
            self.assertNotIn('A' * 1200, joined)
            got_idxs = self.extract_widget_idxs(batches)
            self.assertEqual(len(got_idxs), len(widgets))
            self.assertEqual(set(got_idxs), set(range(len(widgets))))
            if budget == 300:
                self.assertIn('context_repeat', joined)
            if budget == 50000:
                self.assertEqual(len(batches), 1)

        # Verify full: command on folded u2 returns full notes.
        batches_800 = self.collect_read_loop(str(out), '--budget', '800')
        full_cmd = next(ln.strip()[6:] for b in batches_800 for ln in b.splitlines() if ln.strip().startswith('full: ') and '--uid u2' in ln)
        full_out = self.cli(*shlex.split(full_cmd))
        self.assertIn('N' * 1200, full_out)

    def test_category_4_images_base64_folding_and_instance_fidelity(self):
        out = self.base / 'ev_cat4'
        root = self.base / 'export_root'
        (root / 'images').mkdir(parents=True)
        (root / 'images/shared.png').write_bytes(b'PNGDATA')
        b64_a = 'data:image/png;base64,' + base64.b64encode(b'A' * 1200).decode('ascii')
        b64_b = 'data:image/png;base64,' + base64.b64encode(b'B' * 1200).decode('ascii')
        widgets = [
            _make_widget('u1', (10, 10), (160, 120), role='image',
                         images=[{'src': 'images/shared.png', 'alt': 'First Banner'}],
                         model={'visible': True, 'notes': 'Active banner'}),
            _make_widget('u2', (20, 30), (80, 20), role='content', text='Overlay Text A'),
            _make_widget('u3', (250, 10), (160, 120), role='image',
                         images=[{'src': './images/shared.png?v=2', 'alt': 'Hidden State Banner'}],
                         model={'visible': False, 'notes': 'Disabled banner'}, state_path=[{'id': 's2', 'label': 'Empty'}]),
            _make_widget('u4', (10, -200), (160, 120), role='image', scope='historical',
                         scope_reason='owner_confirmed_negative_canvas_y',
                         images=[{'src': b64_b, 'alt': 'Hist Inline'}]),
            _make_widget('u5', (500, 10), (100, 100), role='image',
                         images=[{'src': b64_a, 'alt': 'Curr Inline'}]),
            _make_widget('u6', (620, 10), (80, 30), role='content',
                         model={'type': 'vectorShape'}, images=[{'src': 'images/shape.svg', 'alt': 'Shape Icon'}]),
        ]
        # Add 11 extra uses of shared.png to verify other_uids folding (>10).
        for k in range(10, 21):
            widgets.append(_make_widget(f'u{k}', (10, 200 + k * 25), (30, 20), role='image',
                                        images=[{'src': 'images/shared.png', 'alt': f'Extra {k}'}]))
        page = {
            'schema_version': '1.0', 'name': 'Assets Page', 'url': 'assets.html',
            'source_sha256': 'd' * 64, 'model_status': 'ok', 'warnings': [],
            'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'owner_confirmed_negative_canvas_y',
            'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
            'region_candidates': [], 'widgets': widgets,
        }
        manifest = {
            'schema_version': '1.0', 'root': str(root), 'document_model_status': 'ok',
            'discovered_page_count': 1, 'requested_filters': [],
            'sitemap': {'rootNodes': [{'pageName': 'Assets Page', 'url': 'assets.html'}]},
            'page_inventory': [{'url': 'assets.html', 'name': 'Assets Page'}],
            'pages': [{'name': 'Assets Page', 'url': 'assets.html', 'file': 'pages/assets.json',
                       'widgets': len(widgets) - 1, 'historical_widgets': 1, 'model_status': 'ok', 'warnings': []}],
        }
        self.write_evidence(out, manifest, {'pages/assets.json': page})

        first = self.cli('read', str(out), '--include-history', '--budget', '300')
        self.assertIn('Assets (visual=unread):', first)
        self.assertIn('asset="images/shared.png" status=local', first)
        self.assertIn('(+3 more)', first)
        self.assertIn('First Banner', first)
        self.assertIn('Overlay Text A', first)
        self.assertNotIn(b64_a, first)
        self.assertNotIn(b64_b, first)

        all_batches = self.collect_read_loop(str(out), '--include-history', '--budget', '1100')
        joined = '\n'.join(all_batches)
        self.assertIn('Hidden State Banner', joined)
        self.assertIn('[inline:data:image/png bytes=', joined)
        self.assertIn('Shape Icon', joined)
        self.assertNotIn(b64_a, joined)
        self.assertNotIn(b64_b, joined)
        # Two distinct inline images stay distinct in Assets footer.
        inline_asset_lines = [ln for ln in joined.splitlines() if 'data:image/png#sha256=' in ln]
        self.assertEqual(len({ln.split()[0] for ln in inline_asset_lines}), 2)
        # Historical inline full: command must carry --include-history and return full payload.
        hist_full_cmd = next(
            ln.strip()[6:] for ln in joined.splitlines()
            if ln.strip().startswith('full: ') and '--uid u4' in ln
        )
        self.assertIn('--include-history', hist_full_cmd)
        self.assertIn(b64_b, self.cli(*shlex.split(hist_full_cmd)))

    def test_acceptance_case_2a_and_2b_resume_variable_budget_and_fingerprints(self):
        src = self.base / 'src_case2'
        (src / 'data').mkdir(parents=True)
        (src / 'files/sec_a').mkdir(parents=True)
        (src / 'files/sec_b').mkdir(parents=True)
        (src / 'data/document.js').write_text('$axure.loadDocument(' + json.dumps({
            'sitemap': {'rootNodes': [
                {'pageName': 'SecA', 'children': [{'pageName': 'Alpha', 'url': 'sec_a.html'}]},
                {'pageName': 'SecB', 'children': [
                    {'pageName': 'Beta', 'url': 'sec_b.html'},
                    {'pageName': 'Gamma', 'url': 'sec_c.html'},
                ]},
            ]}
        }) + ');', encoding='utf8')
        (src / 'files/sec_c').mkdir(parents=True)
        (src / 'sec_a.html').write_text('<div id="u1"><div id="u1_text">Alpha Body</div></div>', encoding='utf8')
        (src / 'files/sec_a/styles.css').write_text('#u1{left:10px;top:10px;width:100px;height:20px;}', encoding='utf8')
        (src / 'files/sec_a/data.js').write_text('$axure.loadCurrentPage({"page":{"name":"Alpha"}});', encoding='utf8')

        long_hist_note = 'HNOTE_' + ('X' * 1200)
        long_hist_act = 'HACT_' + ('Y' * 1200)
        (src / 'sec_b.html').write_text(
            '<div id="u1"><div id="u1_text">Hist Note Item</div></div>'
            '<div id="u2"><div id="u2_text">Curr Item 1</div></div>'
            '<div id="u3"><div id="u3_text">Curr Item 2</div></div>'
            '<div id="u4"><div id="u4_text">Curr Item 3</div></div>'
            '<div id="u5"><div id="u5_text">Curr Item 4</div></div>',
            encoding='utf8',
        )
        (src / 'files/sec_b/styles.css').write_text(
            '#u1{left:10px;top:-200px;width:180px;height:24px;}'
            '#u2{left:10px;top:20px;width:180px;height:24px;}'
            '#u3{left:10px;top:60px;width:180px;height:24px;}'
            '#u4{left:10px;top:100px;width:180px;height:24px;}'
            '#u5{left:10px;top:140px;width:180px;height:24px;}',
            encoding='utf8',
        )
        (src / 'files/sec_b/data.js').write_text('$axure.loadCurrentPage(' + json.dumps({
            'page': {
                'name': 'Beta',
                'notes': {'pg': 'Beta page level note'},
                'diagram': {'objects': [
                    {'id': 'M1', 'type': 'button', 'notes': long_hist_note,
                     'interactionMap': {'onClick': {'cases': [{'actions': [long_hist_act]}]}}},
                    {'id': 'M2', 'type': 'button'},
                    {'id': 'M3', 'type': 'button'},
                    {'id': 'M4', 'type': 'button'},
                    {'id': 'M5', 'type': 'button'},
                ]},
            },
            'objectPaths': {'M1': {'scriptId': 'u1'}, 'M2': {'scriptId': 'u2'}, 'M3': {'scriptId': 'u3'}, 'M4': {'scriptId': 'u4'}, 'M5': {'scriptId': 'u5'}},
        }) + ');', encoding='utf8')
        (src / 'sec_c.html').write_text('<div id="u1"><div id="u1_text">Gamma Tail</div></div>', encoding='utf8')
        (src / 'files/sec_c/styles.css').write_text('#u1{left:10px;top:10px;width:100px;height:20px;}', encoding='utf8')
        (src / 'files/sec_c/data.js').write_text('$axure.loadCurrentPage({"page":{"name":"Gamma"}});', encoding='utf8')

        out = self.base / 'ev_case2'
        brief_out = self.cli('extract', str(src), '--out', str(out), '--history-above-origin', '--brief')
        self.assertIn('extracted_pages=3/3', brief_out)

        # Case 2A: read SecB with --include-history --budget 350, resume via copied next:, interleave lookups, change budget to 2000.
        b1 = self.cli('read', str(out), '--chapter', 'SecB', '--include-history', '--budget', '350')
        next1 = next(ln[6:] for ln in b1.splitlines() if ln.startswith('next: '))
        self.assertIn('--chapter SecB', next1)
        self.assertIn('--include-history', next1)

        # Interleave temporary lookups in separate subprocesses (must not pollute main reading order).
        self.assertIn('Alpha Body', self.cli('read', str(out), '--page', 'sec_a.html'))
        self.assertIn('Beta page level note', self.cli('read', str(out), '--page', 'sec_b.html', '--page-meta'))
        self.assertIn('sec_b.html#u2', self.cli('query', str(out), '--page', 'sec_b.html', '--view'))

        # Resume in fresh subprocess via exact copied command.
        b2 = self.cli(*shlex.split(next1))
        batches = [b1, b2]
        # Keep advancing until we hit the historical item's full: command or EOF, then switch budget to 2000.
        cur = b2
        switched = False
        while True:
            nxt = next((ln[6:] for ln in cur.splitlines() if ln.startswith('next: ')), None)
            if not nxt:
                break
            cmd = shlex.split(nxt)
            if not switched:
                idx_b = cmd.index('--budget')
                cmd[idx_b + 1] = '2000'
                switched = True
            cur = self.cli(*cmd)
            batches.append(cur)

        joined = '\n'.join(batches)
        self.assertNotIn('Alpha Body', joined)
        self.assertIn('Gamma Tail', joined)
        self.assertIn('scope=historical', joined)
        # Verify historical full: command includes --include-history and returns full long note/action.
        hist_full = next(ln.strip()[6:] for ln in joined.splitlines() if ln.strip().startswith('full: ') and '--uid u1' in ln)
        self.assertIn('--include-history', hist_full)
        hist_full_out = self.cli(*shlex.split(hist_full))
        self.assertIn(long_hist_note, hist_full_out)
        self.assertIn(long_hist_act, hist_full_out)

        # Verify Beta's pre-filter indices 0..4 are all present exactly once across Beta batches.
        beta_batches = [b for b in batches if 'url="sec_b.html"' in b]
        beta_idxs = self.extract_widget_idxs(beta_batches)
        self.assertEqual(len(beta_idxs), 5)
        self.assertEqual(set(beta_idxs), {0, 1, 2, 3, 4})

        # Verify cursor scope mismatch & invalid cursor errors.
        bad_scope_cmd = shlex.split(next1)
        bad_scope_cmd = [x for x in bad_scope_cmd if x != '--include-history']
        self.assertIn('cursor_scope_mismatch', self.cli(*bad_scope_cmd, code=2))
        self.assertIn('invalid_cursor', self.cli('read', str(out), '--at', 'bad', code=2))

        # Case 2B: Keep HTML & source_sha256 unchanged, mutate page JSON widget coordinates so order changes.
        beta_json_path = out / 'pages/sec_b.json'
        beta_json = json.loads(beta_json_path.read_text(encoding='utf8'))
        old_sha = beta_json['source_sha256']
        beta_json['widgets'][1]['canvas_bbox']['y'] = 500.0
        beta_json_path.write_text(json.dumps(beta_json, ensure_ascii=False, indent=2), encoding='utf8')
        self.assertEqual(json.loads(beta_json_path.read_text(encoding='utf8'))['source_sha256'], old_sha)
        err_2b = self.cli(*shlex.split(next1), code=2)
        self.assertIn('cursor_page_evidence_changed', err_2b)
        self.assertIn('re-anchor with', err_2b)

    def test_category_6_compatibility_brief_and_readonly_evidence(self):
        src = self.base / 'src_cat6'
        (src / 'data').mkdir(parents=True)
        (src / 'files/p1').mkdir(parents=True)
        (src / 'data/document.js').write_text('$axure.loadDocument({"sitemap":{"rootNodes":[{"pageName":"P1","url":"p1.html"}]}});', encoding='utf8')
        (src / 'p1.html').write_text('<div id="u1"><div id="u1_text">Hello</div></div>', encoding='utf8')
        (src / 'files/p1/styles.css').write_text('#u1{left:10px;top:10px;width:80px;height:20px;}', encoding='utf8')
        (src / 'files/p1/data.js').write_text('$axure.loadCurrentPage({"page":{"name":"P1"}});', encoding='utf8')

        out_def = self.base / 'out_def'
        out_brief = self.base / 'out_brief'
        stdout_def = self.cli('extract', str(src), '--out', str(out_def))
        stdout_brief = self.cli('extract', str(src), '--out', str(out_brief), '--brief')
        self.assertIn('"name": "P1"', stdout_def)
        self.assertNotIn('"name": "P1"', stdout_brief)
        self.assertLessEqual(len(stdout_brief.strip().splitlines()), 3)
        self.assertEqual((out_def / 'pages/p1.json').read_text(encoding='utf8'),
                         (out_brief / 'pages/p1.json').read_text(encoding='utf8'))

        # Verify toc and read never write or modify anything in out_brief.
        def snapshot(directory):
            return sorted(
                (str(p.relative_to(directory)), p.stat().st_size, p.stat().st_mtime_ns)
                for p in directory.rglob('*')
            )

        before = snapshot(out_brief)
        self.cli('toc', str(out_brief))
        self.cli('read', str(out_brief))
        self.cli('read', str(out_brief), '--page', 'p1.html', '--page-meta')
        after = snapshot(out_brief)
        self.assertEqual(before, after)

        # CLI argument validation
        self.cli('read', str(out_brief), '--budget', '0', code=2)
        self.cli('read', str(out_brief), '--page-meta', '--at', 'v1:a:b:0:0', code=2)

    def test_nested_chapter_keeps_parent_page_but_not_unrelated_leaf(self):
        src, out = self.base / 'source', self.base / 'reading copy'
        (src / 'data').mkdir(parents=True)
        nodes = [
            {'pageName': 'Admin', 'children': [
                {'pageName': 'Order', 'url': 'parent.html', 'children': [
                    {'pageName': 'Details', 'url': 'child.html'}]}]},
            {'pageName': 'Archive', 'children': [
                {'pageName': 'Order', 'url': 'other.html'}]},
        ]
        (src / 'data/document.js').write_text(
            '$axure.loadDocument(' + json.dumps({'sitemap': {'rootNodes': nodes}}) + ');',
            encoding='utf8')
        for stem in ('parent', 'child', 'other'):
            folder = src / 'files' / stem
            folder.mkdir(parents=True)
            (folder / 'data.js').write_text(
                '$axure.loadCurrentPage({"page":{"name":"' + stem + '"}});', encoding='utf8')
            (src / (stem + '.html')).write_text(
                f'<div id="u1"><div id="u1_text">{stem}</div></div>', encoding='utf8')
        self.cli('extract', str(src), '--out', str(out), '--brief')

        for filters, expected in [
            (['--chapter', 'Order'], ['parent.html', 'child.html']),
            (['--chapter', 'Admin/Order'], ['parent.html', 'child.html']),
            (['--chapter', 'Order', '--page', 'parent.html'], ['parent.html']),
            (['--chapter', 'Order', '--chapter', 'Archive', '--page', 'other.html',
              '--page', 'parent.html'], ['parent.html', 'other.html']),
        ]:
            with self.subTest(filters=filters):
                toc = self.cli('toc', str(out), *filters)
                self.assertNotIn('INCOMPLETE_SCOPE', toc)
                self.assertEqual(re.findall(r'^  #\d+ url="([^"]+)"', toc, re.M), expected)
                start = shlex.split(toc.split('start: ')[-1])
                self.assertEqual(start[0], 'read')
                batches = self.collect_read_loop(*start[1:])
                self.assertEqual([re.search(r'url="([^"]+)"', b)[1] for b in batches], expected)
                self.assertIn('EOF', batches[-1])
                self.assertNotIn('INCOMPLETE_SCOPE', batches[-1])

    def test_unmatched_chapter_filters_report_incomplete_scope(self):
        out = self.base / 'ev_unmatched_ch'
        page = {
            'schema_version': '1.0', 'name': 'P', 'url': 'p.html',
            'source_sha256': 'e' * 64, 'model_status': 'ok', 'warnings': [],
            'unmapped_html_uids': [], 'model_only_uids': [], 'history_policy': 'not_assumed',
            'page_notes': {}, 'page_annotations': [], 'page_interactions': {},
            'region_candidates': [],
            'widgets': [_make_widget('u1', (10, 10), text='Chapter A body')],
        }
        manifest = {
            'schema_version': '1.0', 'root': str(self.base / 'none'), 'document_model_status': 'ok',
            'discovered_page_count': 1, 'requested_filters': [],
            'sitemap': {'rootNodes': [{'pageName': 'A', 'children': [{'pageName': 'P', 'url': 'p.html'}]}]},
            'page_inventory': [{'url': 'p.html', 'name': 'P'}],
            'pages': [{'name': 'P', 'url': 'p.html', 'file': 'pages/p.json', 'widgets': 1, 'historical_widgets': 0, 'model_status': 'ok', 'warnings': []}],
        }
        self.write_evidence(out, manifest, {'pages/p.json': page})

        # Partial miss: --chapter A --chapter Missing
        toc_partial = self.cli('toc', str(out), '--chapter', 'A', '--chapter', 'Missing')
        self.assertIn('unmatched_chapter_filters=["Missing"]', toc_partial)
        self.assertIn('WARNING: INCOMPLETE_SCOPE', toc_partial)
        read_partial = self.cli('read', str(out), '--chapter', 'A', '--chapter', 'Missing')
        self.assertIn('Chapter A body', read_partial)
        self.assertIn('unmatched_chapter_filters=["Missing"]', read_partial)
        self.assertIn('EOF | readable_pages_done=1/1', read_partial)
        self.assertIn('INCOMPLETE_SCOPE', read_partial)

        # Complete miss: --chapter Missing
        toc_all_miss = self.cli('toc', str(out), '--chapter', 'Missing')
        self.assertIn('unmatched_chapter_filters=["Missing"]', toc_all_miss)
        self.assertIn('reading_scope: readable=0', toc_all_miss)
        self.assertIn('WARNING: INCOMPLETE_SCOPE', toc_all_miss)
        read_all_miss = self.cli('read', str(out), '--chapter', 'Missing')
        self.assertIn('unmatched_chapter_filters=["Missing"]', read_all_miss)
        self.assertIn('EOF | readable_pages_done=0/0', read_all_miss)
        self.assertIn('INCOMPLETE_SCOPE', read_all_miss)

    def test_control_business_attributes_preserved_and_folded_with_full_lookup(self):
        src = self.base / 'src_ctrl_attrs'
        (src / 'data').mkdir(parents=True)
        (src / 'files/p').mkdir(parents=True)
        (src / 'data/document.js').write_text(
            '$axure.loadDocument({"sitemap":{"rootNodes":[{"pageName":"P","url":"p.html"}]}});',
            encoding='utf8',
        )
        long_title = 'TIP_' + ('Z' * 1200)
        long_hist_title = 'HTIP_' + ('Q' * 1200)
        (src / 'p.html').write_text(
            '<div id="u1"><input id="u1_input" type="text" required minlength="4" pattern="[0-9]+" title="Digits only" aria-label="Member ID"></div>'
            f'<div id="u2"><input id="u2_input" type="text" title="{long_title}"></div>'
            f'<div id="u3"><input id="u3_input" type="text" title="{long_hist_title}"></div>',
            encoding='utf8',
        )
        (src / 'files/p/styles.css').write_text(
            '#u1{left:10px;top:10px;width:120px;height:24px;}'
            '#u2{left:10px;top:50px;width:120px;height:24px;}'
            '#u3{left:10px;top:-200px;width:120px;height:24px;}',
            encoding='utf8',
        )
        (src / 'files/p/data.js').write_text('$axure.loadCurrentPage({"page":{"name":"P"}});', encoding='utf8')

        out = self.base / 'out_ctrl_attrs'
        self.cli('extract', str(src), '--out', str(out), '--history-above-origin', '--brief')
        read_out = self.cli('read', str(out), '--include-history', '--budget', '50000')

        for token in ('"required":true', '"minlength":"4"', '"pattern":"[0-9]+"', '"title":"Digits only"', '"aria-label":"Member ID"'):
            self.assertIn(token, read_out)

        # Oversized attributes on u2 and historical u3 must fold with working full: lookup commands.
        self.assertNotIn(long_title, read_out)
        self.assertNotIn(long_hist_title, read_out)
        self.assertIn('"attributes":"[see full]"', read_out)

        u2_full = next(ln.strip()[6:] for ln in read_out.splitlines() if ln.strip().startswith('full: ') and '--uid u2' in ln)
        self.assertNotIn('--include-history', u2_full)
        self.assertIn(long_title, self.cli(*shlex.split(u2_full)))

        u3_full = next(ln.strip()[6:] for ln in read_out.splitlines() if ln.strip().startswith('full: ') and '--uid u3' in ln)
        self.assertIn('--include-history', u3_full)
        self.assertIn(long_hist_title, self.cli(*shlex.split(u3_full)))


if __name__ == '__main__':
    unittest.main()
