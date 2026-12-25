"""Render the submitted diagnosis snapshots with the real TradeDetail in offline Chrome."""
import json
import subprocess
import tempfile
from pathlib import Path
from html.parser import HTMLParser

evidence = Path(__file__).resolve().parent
data = json.loads((evidence / "r6-1-trade-control-20261215T042754Z.json").read_text())
cases = [
    ("T1", "RUNNING", data["diagnoses"]["manualWaiting"]),
    ("T2", "PAUSED", data["diagnoses"]["afterUnfreeze"]["T2"]),
    ("T3", "OFF", data["diagnoses"]["afterDisable"]["T3"]),
]
snapshots = {}
for key, status, diagnosis in cases:
    view = dict(data["final"][key]["detail"], status=status, enabled=status != "OFF",
                pauseReason="ACCOUNT_FROZEN" if status == "PAUSED" else None)
    snapshots[key] = dict(view=view, diagnosis=diagnosis)

entry = """
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { TradeDetail } from './src/features/trades/components/TradeDetail';
const snapshots = SNAPSHOTS;
window.fetch = async url => {
    const [, key, tab] = url.match(/trade-tasks\\/(T[123])(?:\\/([a-z-]+))?/);
    const value = !tab ? snapshots[key].view : tab === 'diagnosis' ? snapshots[key].diagnosis :
        {items:[],total:0,page:0,size:20};
    return Response.json(value);
};
createRoot(document.getElementById('root')).render(<MemoryRouter>
    {Object.keys(snapshots).map(key => <div key={key} id={key}>
        <TradeDetail publicId={key} refreshToken={0} onBack={()=>{}}
          onToggleTask={()=>document.getElementById(key).dataset.clicked='yes'} />
    </div>)}
</MemoryRouter>);
setTimeout(() => {
    document.getElementById('result').textContent = Object.keys(snapshots).map(key => {
        const section = document.getElementById(key);
        const button = section.querySelector('[data-testid="trade-detail-switch"]');
        button?.click();
        return [key,button?.innerText,section.dataset.clicked,
            section.querySelector('[data-testid="trade-diagnosis"]')?.innerText].join(' ');
    }).join('\\n');
}, 1500);
""".replace("SNAPSHOTS", json.dumps(snapshots))

class Result(HTMLParser):
    capture = False
    def handle_starttag(self, tag, attrs):
        self.capture = dict(attrs).get("id") == "result"
    def handle_data(self, data):
        if self.capture:
            print(data)

with tempfile.TemporaryDirectory(dir=evidence) as tmp:
    root = Path(tmp)
    subprocess.run(["node_modules/.bin/esbuild","--bundle","--loader=tsx","--jsx=automatic",
                    "--define:import.meta.env={}",'--define:process.env.NODE_ENV="production"',
                    "--outfile=" + str(root / "app.js")], cwd="apps/web",input=entry,text=True,check=True)
    page = root / "index.html"
    page.write_text('<meta charset="utf-8"><div id="root"></div><pre id="result"></pre><script src="app.js"></script>')
    run = subprocess.run(["/opt/chrome-testing/chrome-wrapper.sh","--headless","--disable-background-networking",
                          "--user-data-dir=" + str(root / "profile"),"--virtual-time-budget=4000","--dump-dom",
                          page.as_uri()],text=True,capture_output=True,check=True, timeout=25)
    Result().feed(run.stdout)
