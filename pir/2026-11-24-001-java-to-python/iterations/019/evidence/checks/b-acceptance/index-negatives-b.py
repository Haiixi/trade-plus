"""B's negative controls for the round-19 index checker, part 2 (verb mismatch, shorter route, class mix, downgraded evidence)."""
import copy, json, re, subprocess, sys, tempfile
from pathlib import Path
sys.argv = ['x', '/root/workspace/projects/trade-pulse']
src = (Path(__file__).resolve().parent / "index-verifier.py").read_text().split('# ---- Part 1')[0]
ns = {}; exec(src, ns)
ROOT = ns['ROOT']; T = ns['TEST']; I = ROOT / 'pir/2026-11-24-001-java-to-python/iterations/019/evidence/index'
END = json.loads((I / 'evidence-index.json').read_text())

def run(data):
    with tempfile.TemporaryDirectory(prefix='pir19-bneg-') as tmp:
        p = Path(tmp) / 'evidence-index.json'
        p.write_text(json.dumps(data, ensure_ascii=False))
        r = subprocess.run([sys.executable, '-B', str(I / 'check_evidence_index.py'), str(p)], capture_output=True, text=True)
        detail = [l.strip()[:170] for l in (r.stdout + r.stderr).splitlines() if l.strip().startswith('- ')]
        return r.returncode, detail[:2]

def methods(cls):
    f = list(T.rglob(cls + '.java'))[0]; t = f.read_text(encoding='utf-8'); s = ns['strip_java'](t); out = {}
    for m in re.finditer(r'void\s+(\w+)\s*\([^)]*\)\s*(?:throws\s+[\w,\s.]+)?\{', s):
        b = ns['method_body'](t, m.group(1))
        if b is not None: out[m.group(1)] = [(v, tp) for v, tp, ok in ns['requests_in'](b) if ok]
    return out

# auto-find: a test method that sends verb V on a static route R but not sibling verb V' on R,
# where the index has a mapping (V', R).
keys = {x['key'] for x in END['mappings']}
VERBS = ('GET', 'POST', 'PUT', 'PATCH', 'DELETE')
cand = None
for f in sorted(T.rglob('*ApiTest.java')):
    t = f.read_text(encoding='utf-8'); st = ns['strip_java'](t)
    for m in re.finditer(r'void\s+(\w+)\s*\([^)]*\)\s*(?:throws\s+[\w,\s.]+)?\{', st):
        b = ns['method_body'](t, m.group(1))
        if b is None: continue
        reqs = [(v, tp) for v, tp, ok in ns['requests_in'](b) if ok and '{v}' not in tp]
        for v, tp in reqs:
            for v2 in VERBS:
                if v2 != v and (v2 + ' ' + tp) in keys and (v2, tp) not in reqs:
                    cand = (f.stem, m.group(1), v2, tp); break
            if cand: break
        if cand: break
    if cand: break
cls, meth, v2, tp = cand
mc = methods('CategoryApiTest')
list_only = next(n for n, r in mc.items() if ('GET', '/api/v1/marketdata/categories') in r and not any(x.startswith('/api/v1/marketdata/categories/{v}') for _, x in r))
print('verb-mismatch candidate:', cand, '| list-only category method:', list_only)

def row(d, k): return next(x for x in d['mappings'] if x['key'] == k)
def reg(d, i): return next(e for e in d['evidence_register'] if e['id'] == i)
def entry(test, kind='direct', request=None, basis='方法体内直接发出该请求'):
    return {'test': test, 'kind': kind, 'request': request, 'basis': basis}

def B(): d = copy.deepcopy(END); row(d, v2 + ' ' + tp)['java_tests'].append(entry(f'{cls}#{meth}', request=v2 + ' ' + tp)); return d
def P(): d = copy.deepcopy(END); row(d, 'PATCH /api/v1/marketdata/categories/{categoryId}')['java_tests'].append(entry(f'CategoryApiTest#{list_only}', request='PATCH /api/v1/marketdata/categories/{categoryId}')); return d
def Q(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['java_tests'][0]['test'] = 'AgentFullToolsApiTest#listTools_returnsItems'; return d
def R(): d = copy.deepcopy(END); r = row(d, 'GET /api/v1/watchlists/groups'); r['status'] = 'measured'; r['evidence'].append('ev-018-java-baseline'); reg(d, 'ev-018-java-baseline')['covers'].append('GET /api/v1/watchlists/groups'); return d
def S(): d = copy.deepcopy(END); reg(d, 'ev-019-java-baseline')['result_read'] = {'forbid_any': ['NEVER_APPEARS_XYZ'], 'require_all': ['ALSO_NEVER_APPEARS_XYZ'], 'results': ['iterations/019/evidence/java-baseline/latest.json']}; return d   # markers not satisfiable -> must not stay PASS
def U(): d = copy.deepcopy(END); r = row(d, 'GET /api/v1/auth/me'); r['response']['fields'] = list(reversed(r['response']['fields'])); return d   # order matters for a JSON record? record order is the wire order
def V(): d = copy.deepcopy(END); r = row(d, 'POST /api/v1/agent/sessions/{publicId}/messages'); r['java_tests'].append(entry('AgentChatSessionsApiTest#sessions_crud_and_chat_persists', request='DELETE /api/v1/agent/sessions/{publicId}')); return d   # correct method, but request names a sibling mapping
def W(): d = copy.deepcopy(END); row(d, 'POST /internal/v1/marketdata/crypto/checkpoints')['evidence'] = ['ev-016-reviewer-checkpoints', 'ev-015-checkpoints-suite', 'ev-017-probe-duplicates', 'ev-019-java-baseline']; return d   # control: same replay set must stay valid
def X(): d = copy.deepcopy(END); e = reg(d, 'ev-015-checkpoints-suite'); e['result_read']['results'] = ['iterations/015/evidence/run-20261126T142047Z-dd9383/checkpoints-parity.txt']; return d   # failed record inside a PASS-graded entry
def Y(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['java_tests'].append(entry('AgentApiTest#listTools_returnsItems', request='GET /api/v1/agent/tools?x=1')); return d   # request with extra query/suffix

for name, fn in [('B method that never sends ' + v2 + ' on ' + tp + ' cited for that mapping (verb mismatch)', B), ('P shorter list route cited for PATCH /{categoryId}', P), ('Q method that exists only in another class', Q), ('R downgraded 018 baseline used to claim measured', R), ('S replay entry whose result markers cannot be satisfied', S), ('U response fields reordered', U), ('V entry request names a sibling mapping', V), ('W control: valid replay evidence set', W), ('X failed record inside replay-dual entry', X), ('Y entry request carries an extra query string', Y)]:
    rc, detail = run(fn())
    expect_zero = name.startswith('W control')
    verdict = 'OK' if (rc == 0) == expect_zero else 'UNEXPECTED'
    print(f"{verdict}  {'ACCEPTED' if rc == 0 else 'REJECTED'} exit={rc}  {name}")
    for l in detail: print('        ', l)
