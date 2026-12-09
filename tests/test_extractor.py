"""Hand-derived observable extraction contracts; fixtures contain no business names."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/axure_extract.py'


class ExtractorContracts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / '导出'
        (self.source / 'files/示例').mkdir(parents=True)
        (self.source / 'data').mkdir()
        self.out = self.root / 'out'
        self.cap = {
            'page': {'name': '示例', 'diagram': {'objects': [
                {'id': 'B', 'type': 'button', 'visible': True,
                 'interactionMap': {'onClick': {'cases': [{'conditionString': 'x = 1',
                    'actions': [{'action': 'showWidget', 'objectsToShow': [{'objectPath': ['A']}]}]}]}}},
                {'id': 'group', 'type': 'layer', 'objs': [{'id': 'A', 'type': 'textBox', 'visible': False}]},
                {'id': 'panel', 'type': 'dynamicPanel', 'diagrams': [{'id': 'state', 'label': '展开',
                    'type': 'Axure:PanelDiagram', 'objects': [{'id': 'C', 'type': 'textArea'}]}]},
            ]}},
            'objectPaths': {'A': {'scriptId': 'u1'}, 'B': {'scriptId': 'u2'},
                            'group': {'scriptId': 'u3'}, 'panel': {'scriptId': 'u4'},
                            'C': {'scriptId': 'u5'}},
        }
        self.html = '''<html><body><div id="u3" class="ax_default"><div id="u1" class="ax_default text_field" style="display:none"><input id="u1_input" value="初始值" placeholder="输入内容" disabled></div></div>
        <div id="u2" class="ax_default button"><div id="u2_text"><p><span>执</span><span>行</span></p></div></div>
        <div id="u4" class="ax_default"><div id="u5" class="ax_default"><textarea id="u5_input">多行内容</textarea></div></div>
        <div id="u6" class="ax_default droplist"><select id="u6_input"><option>甲</option><option selected>乙</option></select></div></body></html>'''
        self.write_source()

    def write_source(self):
        (self.source / '示例.html').write_text(self.html, encoding='utf8')
        (self.source / 'files/示例/data.js').write_text('$axure.loadCurrentPage(' + json.dumps(self.cap, ensure_ascii=False) + ');', encoding='utf8')
        (self.source / 'files/示例/styles.css').write_text('#u1 {left:-1.5px;top:20px;border-width:0px;} #u1_div {width:110.5px;height:24px;} #u2{left:40px;top:20px;width:80px;height:30px;}', encoding='utf8')

    def run_extract(self, source=None, extra=()):
        result = subprocess.run([sys.executable, str(SCRIPT), 'extract', str(source or self.source),
                                 '--out', str(self.out), *extra], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((self.out / 'manifest.json').read_text())
        self.assertEqual(manifest['page_count'], 1)
        return json.loads((self.out / manifest['pages'][0]['file']).read_text())

    def test_mapping_is_by_identifier_and_nested_objects_are_retained(self):
        page = self.run_extract()
        ws = {w['uid']: w for w in page['widgets']}
        self.assertEqual(ws['u1']['model']['id'], 'A')
        self.assertEqual(ws['u2']['model']['id'], 'B')
        self.assertEqual(ws['u1']['parent_uid'], 'u3')
        self.assertEqual(ws['u1']['interactions'], {})
        self.assertEqual(ws['u2']['interactions']['onClick']['cases'][0]['conditionString'], 'x = 1')
        self.assertEqual(ws['u5']['state_path'][0]['id'], 'state')
        self.assertEqual(page['interaction_cases'][0]['target_uids'], ['u1'])

    def test_native_fields_hidden_content_and_css_are_not_lost(self):
        page = self.run_extract()
        ws = {w['uid']: w for w in page['widgets']}
        self.assertEqual(ws['u1']['controls'][0]['value'], '初始值')
        self.assertEqual(ws['u1']['controls'][0]['placeholder'], '输入内容')
        self.assertTrue(ws['u1']['controls'][0]['disabled'])
        self.assertFalse(ws['u1']['model']['visible'])
        self.assertEqual(ws['u5']['controls'][0]['value'], '多行内容')
        self.assertEqual(ws['u6']['controls'][0]['options'], [{'text': '甲', 'value': None, 'selected': False}, {'text': '乙', 'value': None, 'selected': True}])
        self.assertEqual(ws['u1']['css_bbox'], {'x': -1.5, 'y': 20.0, 'w': 110.5, 'h': 24.0})
        self.assertEqual(ws['u2']['text'], '执行')

    def test_no_model_is_explicit_degradation(self):
        page = self.run_extract(extra=('--no-model',))
        self.assertEqual(page['model_status'], 'disabled')
        self.assertIn('interaction_coverage_unknown', page['warnings'])
        self.assertEqual(len(page['widgets']), 6)

    def test_utf8_zip_and_nested_root(self):
        archive = self.root / '输入.zip'
        with zipfile.ZipFile(archive, 'w') as z:
            for path in self.source.rglob('*'):
                if path.is_file(): z.write(path, '外层/导出/' + path.relative_to(self.source).as_posix())
        self.assertEqual(self.run_extract(archive)['name'], '示例')

    def test_archive_traversal_is_rejected_before_writing(self):
        archive = self.root / 'bad.zip'
        with zipfile.ZipFile(archive, 'w') as z: z.writestr('../escape', 'bad')
        result = subprocess.run([sys.executable, str(SCRIPT), 'extract', str(archive), '--out', str(self.out)], capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'unsafe_archive', result.stderr)
        self.assertFalse((self.root / 'escape').exists())

    def test_repeated_master_instances_keep_different_dom_ids(self):
        self.cap['masters'] = {'M': {'diagram': {'objects': [{'id': 'shared', 'type': 'button'}]}}}
        self.cap['page']['diagram']['objects'] += [{'id': 'r1', 'type': 'referenceDiagramObject', 'masterId': 'M'}, {'id': 'r2', 'type': 'referenceDiagramObject', 'masterId': 'M'}]
        self.cap['objectPaths'].update({'r1': {'scriptId': 'u10', 'shared': {'scriptId': 'u11'}}, 'r2': {'scriptId': 'u12', 'shared': {'scriptId': 'u13'}}})
        self.html += '<div id="u11"></div><div id="u10" style="display:none;visibility:hidden"></div><div id="u13"></div><div id="u12" style="display:none;visibility:hidden"></div>'
        self.write_source()
        ws = {w['uid']: w for w in self.run_extract()['widgets']}
        self.assertEqual(ws['u11']['model']['id'], 'shared')
        self.assertEqual(ws['u13']['model']['id'], 'shared')
        self.assertNotEqual(ws['u11']['instance_path'], ws['u13']['instance_path'])
        self.assertIsNone(ws['u11']['parent_uid'])
        self.assertEqual(ws['u11']['model_parent_uid'], 'u10')

    def test_failed_model_is_reported_and_html_survives(self):
        (self.source / 'files/示例/data.js').write_text('throw Error("broken")', encoding='utf8')
        page = self.run_extract()
        self.assertEqual(page['model_status'], 'failed')
        self.assertIn('interaction_coverage_unknown', page['warnings'])
        self.assertEqual(len(page['widgets']), 6)

    def test_query_filters_by_real_content(self):
        self.run_extract()
        r = subprocess.run([sys.executable, str(SCRIPT), 'query', str(self.out), '--page', '示例', '--text', '输入内容'], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([w['uid'] for w in json.loads(r.stdout)['widgets']], ['u1'])

    def test_unverified_click_cannot_claim_observed_status(self):
        self.run_extract()
        relation = {'id': 'r1', 'page': '示例.html', 'trigger': {'uid': 'u2', 'event': 'click'},
                    'condition': 'x = 1', 'effects': [{'action': 'show', 'page': '示例.html', 'uid': 'u1'}],
                    'status': 'observed', 'evidence': [{'kind': 'model', 'page': '示例.html', 'uid': 'u2'}]}
        result = self.root / 'relations.json'
        result.write_text(json.dumps({'relations': [relation]}), encoding='utf8')
        r = subprocess.run([sys.executable, str(SCRIPT), 'validate', str(result), '--evidence', str(self.out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('observed_requires_runtime_record', r.stdout)

    def test_relation_uid_and_annotation_quote_are_checked(self):
        self.run_extract()
        relation = {'id': 'r1', 'page': '示例.html', 'trigger': {'uid': 'u2', 'event': 'click'},
                    'condition': None, 'effects': [{'action': 'show', 'page': '示例.html', 'uid': 'u99'}],
                    'status': 'specified', 'evidence': [{'kind': 'annotation', 'page': '示例.html', 'uid': 'u2', 'quote': '从未出现的批注'}]}
        result = self.root / 'relations.json'
        result.write_text(json.dumps({'relations': [relation]}), encoding='utf8')
        r = subprocess.run([sys.executable, str(SCRIPT), 'validate', str(result), '--evidence', str(self.out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn('unknown_uid', r.stdout)
        self.assertIn('quote_not_in_widget', r.stdout)

    def test_valid_specified_relation_keeps_unknown_condition_explicit(self):
        self.run_extract()
        relation = {'id': 'r1', 'page': '示例.html', 'trigger': {'uid': 'u2', 'event': 'onClick'},
                    'condition': 'x = 1', 'effects': [{'action': 'show', 'page': '示例.html', 'uid': 'u1'}],
                    'status': 'specified', 'evidence': [{'kind': 'model', 'page': '示例.html', 'uid': 'u2'}]}
        result = self.root / 'relations.json'
        result.write_text(json.dumps({'relations': [relation]}), encoding='utf8')
        r = subprocess.run([sys.executable, str(SCRIPT), 'validate', str(result), '--evidence', str(self.out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)['semantic_accuracy'], 'not_checked')

    def test_page_event_can_be_an_evidence_anchor(self):
        self.cap['page']['interactionMap'] = {'onLoad': {'cases': [{'actions': []}]}}
        self.write_source()
        self.run_extract()
        result = self.root / 'relations.json'
        result.write_text(json.dumps({'relations': [{'id': 'r', 'page': '示例.html',
            'trigger': {'uid': 'page', 'event': 'onLoad'}, 'condition': 'always',
            'effects': [{'action': 'show', 'uid': 'u1'}], 'status': 'specified',
            'evidence': [{'kind': 'model', 'page': '示例.html', 'uid': 'page'}]}]}), encoding='utf8')
        r = subprocess.run([sys.executable, str(SCRIPT), 'validate', str(result), '--evidence', str(self.out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_native_constraints_are_preserved(self):
        self.html = self.html.replace('placeholder="输入内容" disabled', 'placeholder="输入内容" disabled readonly maxlength="20" min="2" max="8" step="0.5"')
        self.write_source()
        w = next(w for w in self.run_extract()['widgets'] if w['uid'] == 'u1')
        self.assertEqual(w['controls'][0]['attributes']['maxlength'], '20')
        self.assertIn('readonly', w['controls'][0]['attributes'])

    def test_confirmed_history_is_retained_but_excluded_from_current_query(self):
        self.html += '<div id="u7"><div id="u8"><div id="u8_text">旧规则</div></div></div><div id="u9"><div id="u9_text">左侧当前字段</div></div>'
        self.write_source()
        css = self.source / 'files/示例/styles.css'
        css.write_text(css.read_text() + '#u7{left:20px;top:-300px;width:200px;height:200px;} #u8{left:30px;top:40px;width:100px;height:20px;} #u9{left:-10px;top:20px;width:100px;height:20px;}', encoding='utf8')
        page = self.run_extract(extra=('--history-above-origin',))
        ws = {w['uid']: w for w in page['widgets']}
        self.assertEqual(ws['u7']['scope'], 'historical')
        self.assertEqual(ws['u8']['scope'], 'historical')
        self.assertNotEqual(ws['u9']['scope'], 'historical')
        r = subprocess.run([sys.executable, str(SCRIPT), 'query', str(self.out), '--page', '示例', '--text', '旧规则'], capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)['total_matches'], 0)
        r = subprocess.run([sys.executable, str(SCRIPT), 'query', str(self.out), '--page', '示例', '--text', '旧规则', '--include-history'], capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)['total_matches'], 1)

    def test_canvas_scope_is_shared_by_tables_regions_queries_and_counts(self):
        self.html += '''<div id="u10"><div id="u11"><input id="u11_input" value="旧值"></div></div>
        <div id="u12"><div id="u13"><div id="u13_text">当前字段</div></div></div>
        <div id="u14"><div id="u15"><div id="u15_text">历史分组</div></div></div>'''
        self.cap['page']['diagram']['objects'].append({'id':'oldgroup','type':'layer'})
        self.cap['objectPaths']['oldgroup'] = {'scriptId':'u14'}
        self.write_source()
        css = self.source / 'files/示例/styles.css'
        css.write_text(css.read_text()+'''#u10{left:200px;top:-100px;width:200px;height:40px;}
#u11{left:0px;top:0px;width:100px;height:20px;}
#u12{left:100px;top:500px;width:200px;height:100px;}
#u13{left:10px;top:-8px;width:100px;height:20px;}
#u14{left:0px;top:0px;width:0px;height:0px;}
#u15{left:10px;top:-100px;width:100px;height:20px;}''',encoding='utf8')
        page = self.run_extract(extra=('--history-above-origin',))
        ws = {w['uid']:w for w in page['widgets']}
        self.assertEqual(ws['u11']['canvas_bbox']['y'], -100)
        self.assertEqual(ws['u13']['canvas_bbox']['y'], 492)
        self.assertEqual(ws['u13']['scope'], 'current')
        self.assertEqual(ws['u14']['scope'], 'historical')
        self.assertTrue(all(ws[r['anchor_uid']]['scope']=='current' for r in page['region_candidates']))
        self.assertTrue(all(ws[u]['scope']=='current' for r in page['region_candidates'] for u in r['candidate_members']))
        meta = json.loads((self.out/'manifest.json').read_text())['pages'][0]
        self.assertEqual((meta['widgets'],meta['total_widgets'],meta['native_controls'],meta['historical_controls']), (8,12,3,1))

    def test_connector_route_and_lightweight_default_are_readable(self):
        self.html += '<div id="u20" class="ax_default connector"></div><div id="u21" class="ax_default primary_button"><div id="u21_text">操作</div></div><div id="u22" class="ax_default sticky_1"><div id="u22_text">操作说明</div></div>'
        self.write_source()
        css = self.source/'files/示例/styles.css'
        css.write_text(css.read_text()+'''#u20{left:50px;top:500px;width:0px;height:0px;}
#u20_seg0{left:-5px;top:0px;width:10px;height:100px;}
#u20_seg1{left:-5px;top:95px;width:210px;height:10px;}
#u20_seg2{left:190px;top:90px;width:20px;height:20px;transform:rotate(0deg);}
#u21{left:45px;top:490px;width:80px;height:30px;}
#u22{left:260px;top:580px;width:150px;height:40px;}''',encoding='utf8')
        page=self.run_extract()
        line=next(w for w in page['widgets'] if w['uid']=='u20')
        self.assertEqual(line['connector']['origin'], [50,500])
        self.assertEqual(len(line['connector']['segments']),3)
        self.assertGreater(line['canvas_bbox']['w'],200)
        self.assertIn('u21',[r['uid'] for r in line['connector']['origin_candidates']])
        self.assertIn('u22',[r['uid'] for r in line['connector']['far_candidates']])
        r=subprocess.run([sys.executable,str(SCRIPT),'query',str(self.out),'--page','示例.html','--role','connector'],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        result=json.loads(r.stdout)
        self.assertEqual([w['uid'] for w in result['widgets']],['u20'])
        self.assertNotIn('css_rules',result['widgets'][0])
        r=subprocess.run([sys.executable,str(SCRIPT),'summary',str(self.out),'--page','示例.html'],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(json.loads(r.stdout)['role_counts']['connector'],1)

    def test_paging_is_explicit_and_full_details_are_opt_in(self):
        self.run_extract()
        base=[sys.executable,str(SCRIPT),'query',str(self.out),'--page','示例.html','--limit','2']
        r=subprocess.run(base,capture_output=True,text=True)
        x=json.loads(r.stdout)
        self.assertEqual(x['next_offset'],2)
        self.assertEqual(len(x['widgets']),2)
        self.assertNotIn('css_rules',x['widgets'][0])
        r=subprocess.run(base+['--full','--offset','2'],capture_output=True,text=True)
        self.assertIn('css_rules',json.loads(r.stdout)['widgets'][0])

    def test_relation_anchors_are_not_annotations_and_evidence_cannot_be_empty(self):
        self.html += '<div id="u30" class="ax_default sticky_1"><div id="u30_text">选择甲时显示输入框</div></div>'
        self.write_source();self.run_extract()
        def relation(rid,trigger,evidence,status='specified'):
            return {'id':rid,'page':'示例.html','trigger':trigger,'condition':'选中甲',
                    'effects':[{'action':'show','uid':'u1'}],'status':status,'evidence':evidence}
        records=[
            relation('note-control',{'uid':'u30'},[{'kind':'annotation','uid':'u30','quote':'选择甲时显示输入框'}]),
            relation('null-evidence',{'uid':'u2'},[{'kind':'model','uid':None,'label':'随便'}]),
            relation('blank-quote',{'uid':'u2'},[{'kind':'annotation','uid':'u30','quote':'   '}]),
            relation('no-reason',{'uid':'u2'},[{'kind':'model','uid':'u2'}],'inferred')]
        path=self.root/'invalid.json';path.write_text(json.dumps({'relations':records}),encoding='utf8')
        r=subprocess.run([sys.executable,str(SCRIPT),'validate',str(path),'--evidence',str(self.out)],capture_output=True,text=True)
        self.assertEqual(r.returncode,1,r.stdout)
        errors=json.loads(r.stdout)['errors']
        self.assertEqual({e['relation'] for e in errors},{'note-control','null-evidence','blank-quote','no-reason'})

    def test_partial_extract_keeps_legal_navigation_targets(self):
        (self.source/'另页.html').write_text('<div id="u90"></div>',encoding='utf8')
        (self.source/'data/document.js').write_text('$axure.loadDocument('+json.dumps({'sitemap':{'rootNodes':[
            {'pageName':'示例','type':'Wireframe','url':'示例.html'},
            {'pageName':'另页','type':'Wireframe','url':'另页.html'}]}})+');',encoding='utf8')
        self.run_extract(extra=('--page','示例.html',))
        path=self.root/'navigate.json';path.write_text(json.dumps({'relations':[{'id':'nav','page':'示例.html',
            'trigger':{'uid':'u2'},'condition':'always','effects':[{'action':'navigate','page':'另页.html','uid':None,'label':'另页'}],
            'status':'specified','evidence':[{'kind':'model','uid':'u2'}]}]}),encoding='utf8')
        r=subprocess.run([sys.executable,str(SCRIPT),'validate',str(path),'--evidence',str(self.out)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stdout)

    def test_route_end_follows_ordered_strokes_instead_of_farthest_bend(self):
        self.html += '<div id="u40" class="ax_default connector"></div>'
        self.write_source()
        css=self.source/'files/示例/styles.css'
        css.write_text(css.read_text()+'''#u40{left:100px;top:500px;width:0px;height:0px;}
#u40_seg0{left:-100px;top:-5px;width:100px;height:10px;}
#u40_seg1{left:-100px;top:-105px;width:10px;height:100px;}
#u40_seg2{left:-100px;top:-105px;width:95px;height:10px;}''',encoding='utf8')
        w=next(w for w in self.run_extract()['widgets'] if w['uid']=='u40')
        self.assertEqual(w['connector']['far_point'],[95,400])

    def test_svg_rendering_assets_do_not_turn_cells_and_shapes_into_screenshots(self):
        self.html += '<div id="u50"><img id="u50_img" src="cell.svg"></div><div id="u51"><img id="u51_img" src="shape.svg"></div><div id="u52"><img id="u52_img" src="photo.png"></div>'
        for uid,kind in [('u50','tableCell'),('u51','vectorShape'),('u52','imageBox')]:
            self.cap['page']['diagram']['objects'].append({'id':uid,'type':kind})
            self.cap['objectPaths'][uid]={'scriptId':uid}
        self.write_source()
        ws={w['uid']:w for w in self.run_extract()['widgets']}
        self.assertEqual([ws[u]['role'] for u in ['u50','u51','u52']],['content','content','image'])

    def test_rotation_does_not_bring_deep_historical_shapes_back_into_current(self):
        self.html += '<div id="u60"></div><div id="u61"></div>'
        self.write_source()
        css=self.source/'files/示例/styles.css'
        css.write_text(css.read_text()+'''#u60{left:100px;top:-200px;width:100px;height:20px;transform:rotate(90deg);}
#u61{left:100px;top:0px;width:100px;height:20px;transform:rotate(90deg);}''',encoding='utf8')
        ws={w['uid']:w for w in self.run_extract(extra=('--history-above-origin',))['widgets']}
        self.assertEqual(ws['u60']['scope'],'historical')
        self.assertEqual(ws['u60']['canvas_bbox'],{'x':140,'y':-240,'w':20,'h':100})
        self.assertEqual(ws['u61']['scope'],'current')

    def test_non_canvas_outcomes_need_evidence_but_no_invented_visual_coordinates(self):
        self.html += '<div id="u70" class="ax_default sticky_1"><div id="u70_text">操作后提示完成、拨号、无需传额外内容</div></div>'
        self.write_source();self.run_extract()
        relation={'id':'outcomes','page':'示例.html','trigger':{'uid':'u2','event':'onClick'},
          'condition':'always','status':'specified','effects':[
            {'action':action,'uid':None,'target_kind':'outcome','label':label,'page':None}
            for action,label in [('toast','完成'),('dial','123'),('not_required','额外内容')]],
          'evidence':[{'kind':'annotation','page':None,'uid':'u70','quote':'操作后提示完成、拨号、无需传额外内容'}]}
        path=self.root/'outcomes.json';path.write_text(json.dumps({'relations':[relation]}),encoding='utf8')
        r=subprocess.run([sys.executable,str(SCRIPT),'validate',str(path),'--evidence',str(self.out)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stdout)
        relation['effects']=[{'action':'show','uid':None,'label':'实际输入框'}]
        path.write_text(json.dumps({'relations':[relation]}),encoding='utf8')
        r=subprocess.run([sys.executable,str(SCRIPT),'validate',str(path),'--evidence',str(self.out)],capture_output=True,text=True)
        self.assertEqual(r.returncode,1,r.stdout)
        self.assertIn('visual_anchor_required',r.stdout)


if __name__ == '__main__':
    unittest.main()
