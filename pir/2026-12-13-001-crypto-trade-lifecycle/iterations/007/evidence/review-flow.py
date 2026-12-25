"""Extend the submitted offline Chrome replay to check the recent execution flow."""
from pathlib import Path
import contextlib
import importlib.util
import io
import json
import sys

path = Path(__file__).with_name("r7-1-review-ui-after.py")
spec = importlib.util.spec_from_file_location("ui_replay", path)
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)
saved = ui.latest_result_json()
sys.argv = [str(path), str(saved)]
parser = ui.Result()
ui.Result = lambda: parser
with contextlib.redirect_stdout(io.StringIO()):
    status = ui.main()
assert status == 0
rows = [json.loads(line) for line in "".join(parser.chunks).splitlines() if line.strip()]
assert len(rows) == 4
bad = []
for row in rows:
    text = row["allDiagnosisText"]
    case = row["case"]
    print(case, row["button"], row["clicked"], text.split("最近一次执行链路")[-1][-170:])
    if case.startswith("T2-") and "等待人工确认" in text:
        bad.append(case)
    if case.startswith("T1-"):
        assert "等待人工确认" in text
assert not bad, f"frozen AUTO rendered as waiting for manual confirmation: {bad}"
