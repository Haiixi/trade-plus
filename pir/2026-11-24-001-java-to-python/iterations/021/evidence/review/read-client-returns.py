"""From the trade-pulse repo root, use the project Python. All run outputs go to a fresh directory."""
import os,json,shutil,sys,subprocess,tempfile
from pathlib import Path
root=Path.cwd()
out=Path(tempfile.mkdtemp(prefix='pir21-review-caller-'))
print('Per-run outputs:',out,flush=True)
(out/'client').mkdir()
module=root/'pir/2026-11-24-001-java-to-python/iterations/021/evidence/marketdata-candles'
sys.path.insert(0,str(module))
import run_marketdata_candles as driver
driver.MY_DIR=out
for name in ('reference.json','latest.json'): shutil.copyfile(module/name,out/name)
driver.redirect(out/'runs',out/'latest.json',out/'reference.json')
original=driver.run_client_chain
client_js='''
import {fetchInstruments,fetchInstrument,fetchCandles} from "MARKET";
import {bindHttpAuth} from "HTTP";
bindHttpAuth({getAccessToken:()=>process.env.PIR21_A_TOKEN,tryRefresh:async()=>false});
(async()=>{
  const list=await fetchInstruments({assetClass:"CRYPTO",q:"Bit"});
  const id=list.items[0].instrumentId;
  const detail=await fetchInstrument(id);
  const series=await fetchCandles({instrumentId:id,interval:"1d"});
  const latest=series.items.at(-1);
  console.log(JSON.stringify({id,detail:detail.instrumentId,count:series.items.length,price:detail.lastPrice,close:latest.close,asOf:series.asOf,time:latest.openTime}));
})().catch(()=>process.exit(2));
'''.replace('MARKET',str(root/'apps/web/src/features/markets/api.ts')).replace('HTTP',str(root/'apps/web/src/shared/http/index.ts'))
source=out/'caller.ts'
source.write_text(client_js)
def inspect(suite,backend,bundle,access_token,mode):
    result=original(suite,backend,bundle,access_token,mode)
    from urllib.parse import urlsplit
    endpoint=urlsplit(result['requests'][0]['url'])
    built=out/(backend+'.cjs')
    cmd=[root/'apps/web/node_modules/.bin/esbuild',source,'--bundle','--platform=node','--format=cjs','--define:import.meta.env.VITE_API_BASE_URL='+json.dumps(endpoint.scheme+'://'+endpoint.netloc),'--outfile='+str(built),'--log-level=warning']
    subprocess.run(cmd,check=True)
    capture=subprocess.check_output(['node',built],env={**os.environ,'PIR21_A_TOKEN':access_token},text=True)
    observed=json.loads(capture)
    assert observed['id']==observed['detail']=='BINANCE:SPOT:BTCUSDT' and observed['count']==5 and observed['price']==observed['close']=='109.35'
    print(backend,json.dumps(observed),flush=True)
    (out/(backend+'.json')).write_text(json.dumps(observed,indent=2)+'\n')
    return result
driver.run_client_chain=inspect
sys.argv=['run_marketdata_candles.py','--label','independent-caller']
raise SystemExit(driver.main())
