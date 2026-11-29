"""B's first 15 negative controls for the round-19 index checker (clean copy)."""
import copy, json, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path('/root/workspace/projects/trade-pulse')
I = ROOT / 'pir/2026-11-24-001-java-to-python/iterations/019/evidence/index'
END = json.loads((I / 'evidence-index.json').read_text())
START = json.loads((I / 'evidence-index.start.json').read_text())

def run(data, start=False):
    with tempfile.TemporaryDirectory(prefix='pir19-bneg-') as tmp:
        p = Path(tmp) / ('evidence-index.start.json' if start else 'evidence-index.json')
        p.write_text(json.dumps(data, ensure_ascii=False))
        r = subprocess.run([sys.executable, '-B', str(I / 'check_evidence_index.py'), str(p)], capture_output=True, text=True)
        return r.returncode

def row(d, k): return next(x for x in d['mappings'] if x['key'] == k)
def reg(d, i): return next(e for e in d['evidence_register'] if e['id'] == i)
def entry(test, kind='direct', request=None, basis='方法体内直接发出该请求'):
    return {'test': test, 'kind': kind, 'request': request, 'basis': basis}
T = ROOT / 'tradepulse-bootstrap/src/test/java'

def A(): d = copy.deepcopy(END); row(d, 'GET /api/v1/backtests/{publicId}')['java_tests'] = [entry('BacktestApiTest#result_beforeWorker_returns404', request='GET /api/v1/backtests/{publicId}')]; return d
def C(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['java_tests'][0]['request'] = 'DELETE /api/v1/agent/tools'; return d
def D(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['response']['fields'] = ['tools']; return d
def E(): d = copy.deepcopy(END); r = row(d, 'POST /api/v1/auth/login'); r['response']['fields'] = r['response']['fields'][:-1]; return d
def F(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['response']['dto'] = 'UserResponse'; row(d, 'GET /api/v1/agent/tools')['response']['fields'] = ['publicId', 'email', 'role', 'status']; return d
def G(): d = copy.deepcopy(END); row(d, 'GET /api/v1/backtests/{publicId}')['java_tests'] = [entry('BacktestApiTest#noSuchMethod', request='GET /api/v1/backtests/{publicId}')]; return d
def H(): d = copy.deepcopy(END); row(d, 'PUT /api/v1/agent/settings')['java_tests'].append(entry('AgentUserSettingsApiTest#userA_keyDoesNotAffectUserB', request='PUT /api/v1/agent/settings')); return d
def I_(): d = copy.deepcopy(END); row(d, 'GET /api/v1/custom-indicators/{publicId}')['java_tests'] = [entry('CustomIndicatorApiTest#builtins_returnsSixBasicIndicatorsWithTypeAndOverlay', request='GET /api/v1/custom-indicators/{publicId}')]; return d
def J(): d = copy.deepcopy(END); row(d, 'GET /api/v1/backtests/{publicId}')['java_tests'] = [entry('BacktestApiTest#result_beforeWorker_returns404', 'indirect', 'GET /api/v1/backtests/{publicId}', 'helper noSuchHelper')]; return d
def K(): d = copy.deepcopy(END); row(d, 'GET /api/v1/agent/tools')['status'] = 'measured'; return d
def L(): d = copy.deepcopy(END); r = row(d, 'GET /api/v1/agent/tools'); r['status'] = 'measured'; d['summary']['status']['measured'] += 1; d['summary']['status']['partial'] -= 1; return d
def M(): d = copy.deepcopy(END); reg(d, 'ev-019-java-baseline')['record'] = ['iterations/019/evidence/java-baseline/does-not-exist.json']; return d
def N(): d = copy.deepcopy(START); r = row(d, 'POST /internal/v1/marketdata/crypto/checkpoints'); r['evidence'] = ['ev-015-checkpoints-suite']; reg(d, 'ev-015-checkpoints-suite')['record'] = ['iterations/015/evidence/run-20261126T142047Z-dd9383/checkpoints-parity.txt']; return d
def O(): d = copy.deepcopy(END); r = row(d, 'GET /api/v1/auth/me'); r['dual_verified'] = True; d['summary']['dual_verified'] += 1; return d
def Z(): return copy.deepcopy(END)   # control
cases = [('A sibling /result cited for detail route', A, False), ('C entry request verb wrong', C, False), ('D response fields tools', D, False), ('E response field removed', E, False), ('F dto swapped', F, False), ('G missing method', G, False), ('H helper-only method marked direct', H, False), ('I literal sibling builtins cited for {publicId} route', I_, False), ('J indirect with unknown helper', J, False), ('K status upgraded, summary untouched', K, False), ('L status upgraded + summary', L, False), ('M pointer record path missing', M, False), ('N failed-only record (reviewer)', N, True), ('O dual claim (reviewer)', O, False), ('Z control: untouched copy', Z, False)]
bad = 0
for name, fn, start in cases:
    rc = run(fn(), start); expect_zero = name.startswith('Z control'); ok = (rc == 0) == expect_zero; bad += (not ok)
    print(f"{'OK ' if ok else 'BAD'} {'ACCEPTED' if rc == 0 else 'REJECTED'} exit={rc}  {name}")
print('unexpected outcomes:', bad)
