"""Normalize ordinary static Axure CSS evidence; no browser or causal inference."""
import math
import re
from functools import lru_cache


def px(value):
    m = re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)px\s*', value or '')
    return float(m[1]) if m else None


def role(widget):
    kind = widget['model'].get('type') or ''
    cls = widget.get('class', '')
    if re.search('sticky|便签', cls, re.I): return 'annotation'
    if kind == 'connector' or re.search('connector|连接', cls, re.I): return 'connector'
    if kind in {'dynamicPanel', 'repeater'}: return 'excluded'
    if kind == 'inlineFrame' or widget.get('frames'): return 'embedded_page'
    if widget['controls'] or re.search(r'button|checkbox|radio|droplist|text_field|text_area', cls, re.I): return 'control'
    if kind == 'imageBox': return 'image'
    if not kind and (re.search('image|图片',cls,re.I) or any(
            re.search(r'\.(png|jpe?g|gif|webp|bmp)(?:[?#]|$)',i.get('src') or '',re.I) for i in widget['images'])):
        return 'image'
    if kind in {'layer', 'table', 'referenceDiagramObject'}: return 'container'
    return 'content'


def rotated_rect(x, y, width, height, rules):
    angle = re.search(r'rotate\(\s*(-?[\d.]+)deg', rules.get('transform', rules.get('-webkit-transform', '')))
    theta = math.radians(float(angle[1])) if angle else 0
    cx, cy = x + width / 2, y + height / 2
    def rotate(point):
        dx, dy = point[0] - cx, point[1] - cy
        return [round(cx + dx * math.cos(theta) - dy * math.sin(theta), 3),
                round(cy + dx * math.sin(theta) + dy * math.cos(theta), 3)]
    corners = [rotate(p) for p in [(x,y),(x+width,y),(x+width,y+height),(x,y+height)]]
    ends = [(x,y+height/2),(x+width,y+height/2)] if width >= height else [(x+width/2,y),(x+width/2,y+height)]
    return corners, [rotate(p) for p in ends]


def distance(point, box):
    return math.hypot(max(box['x'] - point[0], point[0] - box['x'] - box['w'], 0),
                      max(box['y'] - point[1], point[1] - box['y'] - box['h'], 0))


def normalize(widgets, historical=False):
    """All downstream views share these canvas coordinates and this one scope split."""
    index = {w['uid']: w for w in widgets}
    children = {}
    for w in widgets:
        children.setdefault(w.get('parent_uid'), []).append(w['uid'])
        w['role'] = role(w)

    @lru_cache(None)
    def offset(uid, chain=()):
        if uid not in index or uid in chain: return (0, 0, False)
        w = index[uid]
        b = w.get('css_bbox') or {}
        parent = w.get('parent_uid')
        ox, oy, uncertain = offset(parent, chain + (uid,)) if parent else (0, 0, False)
        rules = w.get('css_rules', {}).get('outer', {})
        transform = rules.get('transform',rules.get('-webkit-transform','none'))
        return ox + (b.get('x') or 0), oy + (b.get('y') or 0), uncertain or transform != 'none'

    for w in widgets:
        local = w.get('css_bbox')
        x, y, uncertain = offset(w['uid'])
        w['canvas_bbox'] = ({'x': x, 'y': y, 'w': local['w'], 'h': local['h']}
                            if local and local['x'] is not None and local['y'] is not None else None)
        w['geometry_status'] = 'requires_visual' if uncertain else 'css_parent_offsets'
        rules = w.get('css_rules',{}).get('outer',{})
        transform = rules.get('transform',rules.get('-webkit-transform','none'))
        simple_rotation = bool(re.fullmatch(r'rotate\(\s*-?[\d.]+deg\s*\)',transform))
        rotated = False
        if simple_rotation and not offset(w.get('parent_uid'))[2] and w['canvas_bbox'] and all(v is not None for v in w['canvas_bbox'].values()) and not rules.get('transform-origin'):
            b=w['canvas_bbox'];corners,_=rotated_rect(b['x'],b['y'],b['w'],b['h'],rules)
            xs,ys=[p[0] for p in corners],[p[1] for p in corners]
            w['canvas_bbox']={'x':min(xs),'y':min(ys),'w':max(xs)-min(xs),'h':max(ys)-min(ys)}
            w['geometry_status'],rotated='css_static_rotation',True
        b=w['canvas_bbox']
        above = b and (b['y']+b['h']<0 if rotated else not uncertain and y<0)
        w['scope'] = 'historical' if historical and above else 'current'
        if w['scope'] == 'historical': w['scope_reason'] = 'owner_confirmed_negative_canvas_y'
        if w['role'] == 'connector' and w['canvas_bbox']:
            origin, segments, points = [x, y], [], []
            for name, rules in sorted(w['css_rules'].items(), key=lambda item: int(item[0][3:]) if item[0].startswith('seg') else -1):
                if not name.startswith('seg'): continue
                values = [px(rules.get(k)) for k in ['left', 'top', 'width', 'height']]
                if any(v is None for v in values): continue
                left, top, width, height = values
                corners, ends = rotated_rect(x + left, y + top, width, height, rules)
                segments.append({'id': w['uid'] + '_' + name, 'corners': corners,
                                 'end_candidates': ends, 'kind': 'marker' if width == height else 'line'})
                points += corners
            if segments:
                far = origin
                for segment in segments:
                    if segment['kind']=='line':
                        far = max(segment['end_candidates'], key=lambda p:math.dist(far,p))
                w['connector'] = {'origin': origin, 'far_point': far, 'segments': segments,
                                  'direction': 'unverified_geometric_ends'}
                xs, ys = [p[0] for p in points], [p[1] for p in points]
                w['canvas_bbox'] = {'x': min(xs), 'y': min(ys), 'w': max(xs)-min(xs), 'h': max(ys)-min(ys)}

    # Group wrappers in RP exports may have a zero-size origin while all content is historical.
    for _ in range(2):
        for w in reversed(widgets):
            members = [index[u] for u in children.get(w['uid'], [])]
            if w['role'] == 'container' and members and all(c['scope'] == 'historical' for c in members):
                w['scope'], w['scope_reason'] = 'historical', 'all_children_historical'

    current = [w for w in widgets if w['scope'] == 'current']
    candidates = [w for w in current if w['role'] not in {'connector','container','excluded'} and
                  w['canvas_bbox'] and all(v is not None for v in w['canvas_bbox'].values()) and
                  w['canvas_bbox']['w'] > 0 and w['canvas_bbox']['h'] > 0]
    for w in widgets:
        if not w.get('connector'): continue
        for end, point in [('origin', w['connector']['origin']), ('far', w['connector']['far_point'])]:
            nearby = sorted(candidates, key=lambda c: (distance(point,c['canvas_bbox']),c['canvas_bbox']['w']*c['canvas_bbox']['h']))[:4]
            w['connector'][end + '_candidates'] = [
                {'uid': c['uid'], 'role': c['role'], 'text': c['text'][:100],
                 'distance': round(distance(point,c['canvas_bbox']),1)} for c in nearby]
    return current


def region_candidates(current):
    rects = [w for w in current if w['role'] not in {'annotation','connector','excluded'} and w['canvas_bbox'] and
             all(v is not None for v in w['canvas_bbox'].values()) and w['canvas_bbox']['w'] > 0 and w['canvas_bbox']['h'] > 0]
    result = []
    for w in rects:
        b = w['canvas_bbox']
        inside = [v['uid'] for v in rects if v['uid'] != w['uid'] and
                  b['x'] <= v['canvas_bbox']['x']+v['canvas_bbox']['w']/2 <= b['x']+b['w'] and
                  b['y'] <= v['canvas_bbox']['y']+v['canvas_bbox']['h']/2 <= b['y']+b['h']]
        if len(inside) >= 3 or w['role'] == 'image':
            result.append({'anchor_uid':w['uid'], 'bbox':b, 'candidate_members':inside,
                           'status':'canvas_geometry_candidate_not_a_confirmed_screen'})
    return sorted(result, key=lambda r:r['bbox']['w']*r['bbox']['h'], reverse=True)


def brief(w):
    result = {k:w.get(k) for k in ['uid','role','scope','text','canvas_bbox','geometry_status','parent_uid','model_parent_uid']}
    if w.get('text_lines') and len(w['text_lines']) > 1: result['text_lines'] = w['text_lines']
    if w.get('text_marks'): result['text_marks'] = w['text_marks']
    if w.get('controls'):
        result['controls'] = [{k:v for k,v in c.items() if k != 'attributes'} for c in w['controls']]
        for c,raw in zip(result['controls'],w['controls']):
            c['constraints'] = {k:v for k,v in raw.get('attributes',{}).items() if k in {'readonly','min','max','step','maxlength','multiple'}}
    if w.get('images'): result['images'] = w['images']
    if w.get('frames') or w['model'].get('target'): result['embedded_target'] = w['model'].get('target') or w['frames']
    if w.get('connector'): result['connector'] = {k:v for k,v in w['connector'].items() if k != 'segments'}
    if w['interactions']: result['interactions'] = w['interactions']
    if w['model'].get('notes'): result['notes'] = w['model']['notes']
    if w['model'].get('label') or w.get('data_label'): result['label'] = w['model'].get('label') or w.get('data_label')
    result['source'] = w['evidence']
    return result
