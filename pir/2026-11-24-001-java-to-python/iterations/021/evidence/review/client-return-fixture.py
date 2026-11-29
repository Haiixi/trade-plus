import json, os, pathlib, subprocess, tempfile
root=pathlib.Path.cwd()
d=root/'pir/2026-11-24-001-java-to-python/iterations/021/evidence/marketdata-candles'
run=d/json.loads((d/'latest.json').read_text())['run_dir']
actual=json.loads((run/'client-chain.json').read_text())['backends']['clone-python']['requests']
code=(d/'client/bundle-clone-python.cjs').read_text()
with tempfile.TemporaryDirectory() as tmp:
 t=pathlib.Path(tmp)
 preload=t/'preload.cjs'; fixture=t/'wire-responses.json'; fixture.write_text(json.dumps(actual))
 preload.write_text("const wire = require('./wire-responses.json'); let n=0; global.fetch = async function(url){ const r=wire[n++]; if(new URL(r.url).pathname!==new URL(url).pathname) throw Error('bad request order'); return new Response(JSON.stringify(r.body),{status:r.status,headers:{'content-type':r.contentType}}); };")
 # The frozen HTTP response stays identical. Only the value returned to the consumer differs.
 mark=code.index('async function fetchCandles(opts)')
 at=code.index('  return apiFetch(',mark)
 end=code.index('\n}',at)
 bad=code[:at]+code[at:end].replace('return apiFetch','const reply = await apiFetch')+'\n  process.stderr.write("caller receives lastPrice = 0\\n");\n  reply.items.at(-1).close="0";\n  return reply;'+code[end:]
 rows=[]
 for label,src in [('normal',code),('wrong-caller-price',bad)]:
  site='await fetchCandles({ instrumentId: candlesId, interval: "1d" });'
  assert site in src; src=src.replace(site,'const consumed = '+site+' process.stderr.write(JSON.stringify({callerBarCount:consumed.items.length, callerLastClose:consumed.items.at(-1).close}) + "\\n");'); b=t/(label+'.cjs'); b.write_text(src)
  proc=subprocess.run(['node','--require',str(preload),str(b)],capture_output=True,text=True,env={**os.environ,'PIR21_TOKEN':'test-only','PIR21_CHAIN_MODE':'normal'},check=True)
  record=json.loads(proc.stdout); assert not record['errors']
  rows.append(record); print(label,'wire lastPrice',record['requests'][-1]['body']['items'][-1]['close'],proc.stderr.strip())
 assert rows[0]==rows[1]; print('identical client entry JSON on distinct application results:',rows[0]==rows[1])
