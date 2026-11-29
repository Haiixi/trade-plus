import copy,json,subprocess,sys,tempfile
from pathlib import Path
idx=next(Path('pir').glob('*/iterations/019/evidence/index'))
base=json.loads((idx/'evidence-index.json').read_text())
def check(label,doc):
    with tempfile.TemporaryDirectory() as out:
        p=Path(out)/'evidence-index.json'
        p.write_text(json.dumps(doc))
        run=subprocess.run([sys.executable,'-B',str(idx/'check_evidence_index.py'),str(p)],capture_output=True,text=True)
        print(label,run.returncode,run.stdout.strip().splitlines()[:2])
def entry(d,eid):
    return next(e for e in d['evidence_register'] if e['id']==eid)
def row(d,key):
    return next(r for r in d['mappings'] if r['key']==key)
me='GET /api/v1/auth/me'
d=copy.deepcopy(base)
row(d,me)['dual_verified']=True
d['summary']['dual_verified']+=1
check('false-me-without-record',d)
eid='ev-008-compare-java'
entry(d,eid)['covers'].append(me)
row(d,me)['evidence'].append(eid)
check('false-me-with-unrelated-candles-record',d)
d=copy.deepcopy(base)
entry(d,eid)['script']=None
check('passing-replay-script-missing',d)
d=copy.deepcopy(base)
key='POST /internal/v1/marketdata/crypto/candles';c=row(d,key);c['evidence']=['ev-016-probe-checkpoints']
check('only-candles-partial-record',d)
