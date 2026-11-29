"""B's independent verifier for the round-19 index (own parser, not the implementer's)."""
import glob, json, re, sys
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else '/root/workspace/projects/trade-pulse')
IDX = ROOT / 'pir/2026-11-24-001-java-to-python/iterations/019/evidence/index/evidence-index.json'
BATCH = ROOT / 'pir/2026-11-24-001-java-to-python'
TEST = ROOT / 'tradepulse-bootstrap/src/test/java'
MAIN = ROOT / 'tradepulse-bootstrap/src/main/java'
d = json.loads(IDX.read_text(encoding='utf-8'))
rows = d['mappings']
reg = {e['id']: e for e in d['evidence_register']}

def strip_java(text):
    """Blank out comments and literals, preserving offsets."""
    out = list(text); i = 0; n = len(text)
    while i < n:
        c = text[i]
        if text.startswith('"""', i):
            j = text.find('"""', i + 3); j = n if j < 0 else j + 3
            for k in range(i, j): out[k] = ' '
            i = j
        elif text.startswith('//', i):
            j = text.find('\n', i); j = n if j < 0 else j
            for k in range(i, j): out[k] = ' '
            i = j
        elif text.startswith('/*', i):
            j = text.find('*/', i + 2); j = n if j < 0 else j + 2
            for k in range(i, j): out[k] = ' '
            i = j
        elif c == '"' or c == "'":
            q = c; j = i + 1
            while j < n and text[j] != q:
                j += 2 if text[j] == '\\' else 1
            for k in range(i + 1, min(j, n)): out[k] = ' '
            i = j + 1
        else:
            i += 1
    return ''.join(out)

def balanced(text, open_idx):
    """Index just past the closer matching text[open_idx] ('(' or '{')."""
    o = text[open_idx]; c = {'(': ')', '{': '}'}[o]; depth = 0
    for k in range(open_idx, len(text)):
        if text[k] == o: depth += 1
        elif text[k] == c:
            depth -= 1
            if depth == 0: return k + 1
    return len(text)

def method_body(text, meth):
    s = strip_java(text)
    for m in re.finditer(r'(?<![\w.])' + re.escape(meth) + r'\s*\(', s):
        close = balanced(s, m.end() - 1)
        j = close
        while j < len(s) and s[j] not in '{;=':
            j += 1
        if j < len(s) and s[j] == '{' and re.search(r'(void|public|private|protected|static)\b', s[max(0, m.start() - 80):m.start()]):
            return text[j + 1:balanced(s, j) - 1]
    return None

CALL = re.compile(r'(?:(?<![\w.])(get|post|put|patch|delete)\s*\()|(?:\.\s*(?:perform\s*\(\s*)?(get|post|put|patch|delete)\s*\()|(?:\.request\s*\(\s*HttpMethod\.(GET|POST|PUT|PATCH|DELETE)\s*,)')
LIT = re.compile(r'"((?:[^"\\]|\\.)*)"')

def first_arg(text, start):
    """Text of the first argument of a call whose '(' is at start."""
    close = balanced(text, start); depth = 0; seg = []
    for k in range(start + 1, close - 1):
        ch = text[k]
        if ch in '([{': depth += 1
        elif ch in ')]}': depth -= 1
        if ch == ',' and depth == 0: break
        seg.append(ch)
    return ''.join(seg)

def route_template(expr):
    """'/a/' + x + '/b' -> '/a/{v}/b'; returns (template, resolved)."""
    out = []; buf = ''; i = 0; resolved = True
    expr = expr.strip()
    # tokenise top-level '+' separated chunks
    chunks = []; depth = 0; cur = ''
    for ch in expr:
        if ch in '([{': depth += 1
        if ch in ')]}': depth -= 1
        if ch == '+' and depth == 0:
            chunks.append(cur); cur = ''
        else: cur += ch
    chunks.append(cur)
    for ch in chunks:
        ch = ch.strip()
        if not ch: continue
        if ch.startswith('"'):
            out.append(LIT.match(ch).group(1) if LIT.match(ch) else ch); continue
        # non-literal: simple identifier / field / call with no args is a path variable
        if re.fullmatch(r'[\w.]+(\(\))?', ch) or re.fullmatch(r'String\.valueOf\([\w.]+\)', ch):
            out.append('{v}')
        else:
            out.append('{v}'); resolved = False
    return ''.join(out), resolved

def requests_in(body):
    res = []
    for m in CALL.finditer(body):
        verb = next(g for g in m.groups() if g)
        if m.group(2): open_idx = m.start() + len(m.group(0)) - 1
        else: open_idx = body.index('(', m.start())
        if m.group(3):
            comma = body.index(',', open_idx); start = comma + 1
            arg = first_arg(body, open_idx)
            arg = arg.split(',', 1)[1] if ',' in arg else arg
        else:
            arg = first_arg(body, open_idx)
        tpl, resolved = route_template(arg)
        res.append((verb.upper(), tpl, resolved))
    return res

def seg_match(mapping_path, tpl):
    a = mapping_path.strip('/').split('/'); b = tpl.strip('/').split('/')
    if len(a) != len(b): return False
    for x, y in zip(a, b):
        if x.startswith('{') or y.startswith('{'): continue
        if x != y: return False
    return True

# ---- Part 1: test attribution
stats = {'direct_match': 0, 'mismatch': [], 'unresolved': [], 'method_missing': [], 'indirect': []}
for r in rows:
    for t in r['java_tests']:
        cls, meth = t['test'].split('#')
        files = list(TEST.rglob(cls + '.java'))
        if not files: stats['method_missing'].append((r['key'], t['test'], 'class')); continue
        body = method_body(files[0].read_text(encoding='utf-8'), meth)
        if body is None: stats['method_missing'].append((r['key'], t['test'], 'method')); continue
        verb, path = r['key'].split(' ', 1)
        reqs = requests_in(body)
        if t['kind'] == 'indirect':
            stats['indirect'].append((r['key'], t['test'], t['basis'][:60])); continue
        hit = [x for x in reqs if x[0] == verb and x[2] and seg_match(path, x[1])]
        if hit: stats['direct_match'] += 1
        else: stats['mismatch'].append((r['key'], t['test'], reqs[:4]))
print('PART1 direct matched:', stats['direct_match'], '| mismatch:', len(stats['mismatch']), '| missing:', stats['method_missing'][:5], '| indirect:', len(stats['indirect']))
for x in stats['mismatch'][:12]: print('   MISMATCH', x)

# ---- Part 2: response DTO vs handler return type vs record components
bad2 = []
for r in rows:
    src, line = r['source'].rsplit(':', 1)
    text = (ROOT / src).read_text(encoding='utf-8')
    m = re.search(r'public\s+([\w<>\[\],\s.?]+?)\s+' + re.escape(r['handler']) + r'\s*\(', text)
    ret = re.sub(r'\s+', '', m.group(1)) if m else None
    resp = r.get('response') or {}
    inner = ret[len('ResponseEntity<'):-1] if ret and ret.startswith('ResponseEntity<') else ret
    expect = {'no-body': None, 'record': inner if inner and '<' not in inner else None, 'map': None, 'list': None}
    if resp.get('shape') == 'no-body' and ret != 'ResponseEntity<Void>': bad2.append((r['key'], 'shape no-body but return ' + str(ret)))
    if resp.get('shape') == 'record' and inner and '<' in inner:
        outer = inner.split('<', 1)[0]
        if resp.get('dto') != outer: bad2.append((r['key'], f"dto {resp.get('dto')} != wrapper {outer}"))
        inner = outer
    if resp.get('shape') == 'record':
        if not inner: bad2.append((r['key'], 'record but return ' + str(ret)))
        else:
            if resp.get('dto') != inner: bad2.append((r['key'], f"dto {resp.get('dto')} != return type {inner}"))
            rec = list(MAIN.rglob(resp['dto'] + '.java'))
            if not rec: bad2.append((r['key'], 'dto file missing'))
            else:
                rt = rec[0].read_text(encoding='utf-8')
                mm = re.search(r'record\s+' + re.escape(resp['dto']) + r'\s*\(', rt)
                if not mm: bad2.append((r['key'], 'not a record: ' + resp['dto']))
                else:
                    header = rt[mm.end():balanced(rt, mm.end() - 1) - 1]
                    comps = []; depth = 0; cur = ''
                    for ch in header:
                        if ch in '<([{': depth += 1
                        if ch in '>)]}': depth -= 1
                        if ch == ',' and depth == 0: comps.append(cur); cur = ''
                        else: cur += ch
                    comps.append(cur)
                    names = [c.strip().split()[-1] for c in comps if c.strip()]
                    names = [re.sub(r'^(\w+)\s*\(\)\s*$', r'\1', n) for n in names]
                    if names != resp.get('fields'): bad2.append((r['key'], f"fields {resp.get('fields')} != record components {names}"))
    if resp.get('shape') in ('map', 'list') and inner and '<' not in inner: bad2.append((r['key'], f"shape {resp.get('shape')} but simple return {ret}"))
print('PART2 response/DTO mismatches:', len(bad2))
for x in bad2: print('   ', x)

# ---- Part 3: evidence grading recomputed
def record_pass(e):
    rr = e.get('result_read') or {}
    if rr.get('mode') == 'java-baseline':
        ptr = BATCH / e['record'][0]
        if not ptr.is_file(): return False
        p = json.loads(ptr.read_text())
        if p.get('exit_code') != 0: return False
        res = BATCH / (str(ptr.parent.relative_to(BATCH) / '') ) if False else ptr.parent / p['results']
        res = ptr.parent / p['results']
        if not res.is_file(): return False
        return True
    files = []
    for pat in rr.get('results', []):
        files += [Path(x) for x in glob.glob(str(BATCH / pat))]
    if not files: return False
    for f in files:
        t = f.read_text(encoding='utf-8', errors='replace')
        if any(x in t for x in rr.get('forbid_any', [])): return False
        if not all(x in t for x in rr.get('require_all', [])): return False
    return True

bad3 = []; measured_rows = []; dual_rows = []
for r in rows:
    measured = False; dual = False
    for eid in r['evidence']:
        e = reg.get(eid)
        if not e or not e['kind'].startswith('replay'): continue
        if r['key'] not in e['covers']: continue
        sp = e.get('script'); script = (BATCH / sp) if sp and sp.startswith(('iterations/', 'evidence/')) else ((ROOT / sp) if sp else None)
        if script is not None and not script.is_file(): continue
        if not record_pass(e): continue
        if e.get('result_read', {}).get('mode') == 'java-baseline':
            ptr = BATCH / e['record'][0]; p = json.loads(ptr.read_text()); res = json.loads((ptr.parent / p['results']).read_text())
            mp = next((x for x in res['mappings'] if x['method'] + ' ' + x['path'] == r['key']), None)
            if not mp or mp['status'] != 'PASS' or not {'clone-a', 'clone-b'} <= set(mp['replayed_on']): continue
            per = {c: [a for a in res['assertions'] if a['clone'] == c and a['mapping'] == r['key']] for c in ('clone-a', 'clone-b')}
            if not all(len(v) >= 1 and all(a['result'] == 'PASS' for a in v) for v in per.values()): continue
        measured = True
        if e['kind'] == 'replay-dual': dual = True
    if measured: measured_rows.append(r['key'])
    if dual: dual_rows.append(r['key'])
    if (r['status'] == 'measured') != measured: bad3.append((r['key'], 'status', r['status'], measured))
    if bool(r['dual_verified']) != dual: bad3.append((r['key'], 'dual', r['dual_verified'], dual))
    exp = 'measured' if measured else ('partial' if (r['java_tests'] or r['evidence']) else 'pending')
    if r['status'] != exp: bad3.append((r['key'], 'partial/pending', r['status'], exp))
print('PART3 measured rows:', len(measured_rows), '| dual rows:', dual_rows)
print('PART3 recomputation mismatches:', len(bad3), bad3[:8])
print('status counts:', {s: sum(1 for r in rows if r['status'] == s) for s in ('measured', 'partial', 'pending')}, '| summary:', d['summary']['status'])
