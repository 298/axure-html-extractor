"""Synthetic exports and evidence for the opt-in reading view."""
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/axure_extract.py'


class ViewContracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'nested export'
        self.root.mkdir()
        self.out = Path(tmp.name) / 'evidence'
        (self.out / 'pages').mkdir(parents=True)
        self.page = dict(name='Board', url='a/show.html', source_sha256='a' * 64,
                         model_status='ok', warnings=[], widgets=[], history_policy='not_assumed',
                         page_annotations=[], page_notes={}, page_interactions={})
        self.meta = dict(name='Board', url='a/show.html', file='pages/one.json')
        self.manifest = dict(root=str(self.root), pages=[self.meta], schema_version='1.0')

    def add(self, uid, xy=None, role='content', scope='current', **fields):
        box = dict(x=xy[0], y=xy[1], w=20, h=20) if xy else None
        w = dict(uid=uid, role=role, scope=scope, canvas_bbox=box, model={}, controls=[],
                 text='', images=[], interactions={}, evidence={'html': self.page['url'], 'selector': '#'+uid})
        w.update(fields)
        self.page['widgets'].append(w)
        return w

    def cli(self, *args, code=0):
        run = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
        self.assertEqual(run.returncode, code, run.stderr)
        return run.stderr if code else run.stdout

    def query(self, *args, page='a/show.html', code=0):
        for name, obj in [('manifest.json', self.manifest), (self.meta['file'], self.page)]:
            (self.out / name).write_text(json.dumps(obj), encoding='utf8')
        return self.cli('query', str(self.out), '--page', page, *args, code=code)

    def test_box_reports_outside_origins_without_changing_matches(self):
        for n, role in enumerate(('image', 'container', 'annotation', 'connector'), 1):
            self.add('u'+str(n), (0, 1), role)
        self.add('u5', (10, 10), geometry_status='requires_visual')
        self.add('u6', (90, 90))
        self.add('u7')
        self.add('u8', (None, 5))
        self.add('u9', (5, None))
        box = ('--box', '10', '10', '5', '5')
        view = self.query('--view', *box)
        self.assertEqual([w['uid'] for w in json.loads(self.query(*box))['widgets']], ['u5'])
        for label in ('crossing=4', 'image=u1', 'container=u2', 'annotation=u3', 'connector=u4',
                      'unlocated=3', 'without --box', 'requires_visual=1', 'total_matches=1',
                      'a/show.html#u5'):
            self.assertIn(label, view)
        self.assertIn('crossing=4', self.query('--view', *box, '--uid', 'u6'))

    def test_negative_box_rejected_in_both_formats(self):
        for mode in ([], ['--view']):
            for size in [('-1', '1'), ('1', '-1')]:
                self.assertIn('--box', self.query(*mode, '--box', '0', '0', *size, code=2))

    def test_pagination_preserves_scope_ties_and_source_indexes(self):
        self.add('u0', (1, -1), scope='historical', scope_reason='owner_confirmed_negative_canvas_y')
        self.add('u1', (None, 1))
        self.add('u2', (3, 4))
        self.add('u3', (2, 4))
        self.add('u4', (2, 4))
        self.add('u5')
        self.add('u6', (0, None))
        self.add('u7', (10, 0), role='control')
        view = self.query('--view', '--role', 'content', '--include-history', '--limit', '5')
        self.assertIn('page current=7 historical=1', view)
        self.assertIn('matched current=6 historical=1', view)
        self.assertIn('truncated=true next_offset=5', view)
        cmd = next(line[5:] for line in view.splitlines() if line.startswith('next '))
        self.assertIn('--page a/show.html', cmd)
        tail = self.cli(*shlex.split(cmd))
        self.assertIn('truncated=false', tail)
        self.assertIn('scope_reason="owner_confirmed_negative_canvas_y"', tail)
        rows = [s for s in (view + tail).splitlines() if s.startswith('a/show.html#')]
        self.assertEqual([s.split()[0] for s in rows], ['a/show.html#u'+n for n in '3421560'])
        for row, n in zip(rows, '3421560'):
            self.assertIn('source_index='+n, row)
        self.assertIn('scope=historical', rows[-1])
        self.assertNotIn('a/show.html#u0', self.query('--view'))

    def test_image_index_keeps_every_reference_across_pages_of_results(self):
        (self.root / 'a').mkdir()
        (self.root / 'a/icon x.svg').write_text('<svg/>', encoding='utf8')
        self.add('u1', (2, 1), images=[dict(src='icon%20x.svg?v=1', alt='first')])
        self.add('u2', (3, 1), 'image', images=[dict(src='./icon x.svg', alt='second')])
        self.add('u3', (2, -5), scope='historical', images=[dict(src='../a/icon%20x.svg#part')])
        for args, src, alt in [(('--limit', '1'), 'icon%20x.svg?v=1', 'first'),
                               (('--box', '3', '1', '0', '0'), './icon x.svg', 'second'),
                               (('--offset', '1'), './icon x.svg', 'second')]:
            view = self.query('--view', *args)
            self.assertIn('"src":"'+src+'"', view)
            self.assertIn('"alt":"'+alt+'"', view)
            self.assertEqual(view.count('asset="a/icon x.svg" status=local'), 1)
            for ref in ('a/show.html#u1 current content [2,1,20,20]',
                        'a/show.html#u2 current image [3,1,20,20]',
                        'a/show.html#u3 historical content [2,-5,20,20]'):
                self.assertIn(ref, view)
        self.page['url'] = self.meta['url'] = 'b/show.html'
        view = self.query('--view', page='b/show.html')
        self.assertIn('asset="b/icon x.svg" status=missing', view)

    def test_missing_root_and_unsafe_image_sources_survive(self):
        sources = ['', None, 'data:image/png;base64,AA==', 'https://example.invalid/a',
                   '//example.invalid/a', '%2e%2e/../x', '/outside', 'missing.png', 'ok.png']
        self.add('u1', images=[dict(src=s) for s in sources])
        (self.root / 'a').mkdir()
        (self.root / 'a/ok.png').touch()
        view = self.query('--view')
        for status in ('empty', 'inline', 'external', 'outside', 'missing', 'local'):
            self.assertIn('status='+status, view)
        self.root.rename(self.root.with_name('moved'))
        moved = self.query('--view')
        self.assertIn('root=unavailable', moved)
        self.assertIn('asset="a/ok.png" status=root_unavailable', moved)
        for src in sources:
            self.assertIn('"src":'+json.dumps(src), moved)
        self.assertEqual(moved.count(sources[2]), 1, 'inline payload belongs in the widget only')

    def test_nested_export_replays_box_pagination_with_exact_page_and_assets(self):
        archive = self.root.parent / 'demo.zip'
        output = self.root.parent / 'result with spaces'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('app/images/sample one.svg', '<svg/>')
            for stem in ('room A', 'room B'):
                z.writestr(f'app/{stem}.html', ''.join(
                    f'<div id="u{n}"><div id="u{n}_text">{stem} {n}</div>'
                    f'<img id="u{n}_img" src="images/sample%20one.svg" alt="icon"></div>'
                    for n in (1, 2, 3, 4)))
                z.writestr(f'app/files/{stem}/styles.css', ''.join(
                    f'#u{n}{{left:{x}px;top:10px;width:20px;height:12px;}}'
                    for n, x in enumerate((1, 13, 11, 91), 1)))
                z.writestr(f'app/files/{stem}/data.js',
                           '$axure.loadCurrentPage({"page":{"name":"Room"}});')
        self.cli('extract', str(archive), '--out', str(output))
        cmd = ('query', str(output), '--view', '--page')
        self.assertIn('page_ambiguous', self.cli(*cmd, 'Room', code=2))
        first = self.cli(*cmd, 'room B.html', '--box', '10', '0', '10', '30',
                         '--text', 'room B', '--limit', '1')
        self.assertIn('room B.html#u3 content scope=current', first)
        self.assertIn('crossing=1', first)
        self.assertIn('asset="images/sample one.svg" status=local', first)
        (output / 'source').rename(output / 'old')
        tail = self.cli(*shlex.split(next(s[5:] for s in first.splitlines() if s.startswith('next '))))
        self.assertIn('room B.html#u2 content scope=current', tail)
        self.assertIn('total_matches=2', tail)
        self.assertIn('truncated=false', tail)
        self.assertIn('status=root_unavailable', tail)
        self.assertNotIn('room A', tail)

    def test_same_name_needs_url_and_manifest_must_agree(self):
        self.manifest['pages'].append(dict(name='Board', url='b.html', file='pages/other.json'))
        self.add('u1')
        self.assertIn('page_ambiguous', self.query('--view', page='Board', code=2))
        view = self.query('--view')
        for key in ('url="a/show.html"', 'name="Board"', 'sitemap_path=missing',
                    'evidence_file="pages/one.json"', 'page_html_sha256='+'a'*64, 'a/show.html#u1'):
            self.assertIn(key, view)
        self.page['url'] = 'b.html'
        self.assertIn('page_url_mismatch', self.query('--view', code=2))

    def test_view_rejects_json_flags_without_writing(self):
        target = self.out / 'result.json'
        for arg in [('--full',), ('--output-file', str(target))]:
            self.assertIn(arg[0], self.query('--view', *arg, code=2))
        self.assertFalse(target.exists())

    def test_legacy_default_order_fields_and_limit(self):
        for n in range(21):
            self.add('u'+str(n), (1, 21-n))
        result = json.loads(self.query())
        self.assertEqual(list(result), ['page', 'model_status', 'warnings', 'history_policy',
            'includes_history', 'total_matches', 'offset', 'next_offset', 'truncated', 'widgets'])
        self.assertEqual([w['uid'] for w in result['widgets']], ['u'+str(n) for n in range(20)])
        self.assertEqual(result['next_offset'], 20)
        self.assertEqual(list(result['widgets'][0]), ['uid','role','scope','text','canvas_bbox',
            'geometry_status','parent_uid','model_parent_uid','source'])
        self.assertIn('next_offset=20', self.query('--view'))

    def test_view_keeps_control_state_connector_and_raw_text(self):
        self.page.update(page_notes={'a':'b'}, page_annotations=['a'], page_interactions={'onLoad':{}})
        self.add('u1', model={'visible':False, 'notes':'x'*2000}, state_path=['S'],
                 role_hints=['annotation_candidate'], text='A ⩽ 7 kg', text_lines=['A', '⩽ 7 kg'],
                 interactions={'click':'z'*2000}, controls=[dict(value='7', attributes={'max':'7'},
                 options=['q'*2000])])
        self.add('u2', role='connector', connector=dict(origin=[1,2], far_point=[2,3],
                 origin_candidates=[{'uid':'u1'}], far_candidates=[{'uid':'u3'}]))
        view = self.query('--view')
        for token in ('visible=false', 'state_path=["S"]', 'role_hints=["annotation_candidate"]',
                      'page_notes=yes', 'page_annotations=yes', 'page_interactions=yes',
                      'A ⩽ 7 kg', '["A","⩽ 7 kg"]', '"value":"7"', '"max":"7"', '"origin":[1,2]',
                      '"far_point":[2,3]', '"origin_candidates":[{"uid":"u1"}]',
                      '"far_candidates":[{"uid":"u3"}]', '"selector":"#u1"',
                      '--page a/show.html --uid u1 --full'):
            self.assertIn(token, view)
        for c in 'xqz':
            self.assertNotIn(c*2000, view)
        command = next(s[5:] for s in view.splitlines() if s.startswith('full '))
        full = self.cli(*shlex.split(command))
        for c in 'xqz':
            self.assertIn(c*2000, full)

    def test_real_export_with_no_model_or_current_widgets(self):
        (self.root / 'files').mkdir()
        (self.root / 'blank.html').write_text('<html></html>', encoding='utf8')
        self.cli('extract', str(self.root), '--no-model', '--out', str(self.root.parent/'empty'))
        output = self.root.parent/'empty'
        manifest = json.loads((output/'manifest.json').read_text(encoding='utf8'))
        self.assertEqual(manifest['schema_version'], '1.0')
        self.assertEqual(json.loads((output/'pages/blank.json').read_text(encoding='utf8'))['schema_version'], '1.0')
        view = self.cli('query', str(output), '--page', 'blank.html', '--view')
        for s in ('total_matches=0', 'model_status=disabled', 'interaction_coverage_unknown',
                  'page_notes=no', 'page_annotations=no', 'page_interactions=no'):
            self.assertIn(s, view)
