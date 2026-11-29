"""Compare the round 16 fixes and repeated DTO fields on the two local APIs."""
import json
import runpy
import sys
import tempfile
from pathlib import Path


def main():
    evidence = Path(__file__).resolve().parent
    review = runpy.run_path(str(evidence.parents[1] / "015/evidence/review-checkpoints.py"))
    suite = review["suite"]
    suite.suite.EVIDENCE.rmdir()
    cases = {
        "single valid value": '{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        "valid repeated venue before other fields": '{"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        "invalid then valid venue": '{"venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        "invalid then valid symbols": '{"symbols":"BTCUSDT","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        "valid then invalid venue": '{"venue":"BINANCE","venue":{},"productType":"SPOT","symbols":["BTCUSDT"]}',
        "valid repeated venue after other fields": '{"venue":"OKX","productType":"SPOT","symbols":["BTCUSDT"],"venue":"BINANCE"}',
    }
    observed = {}
    start = suite.suite.start_python_api

    def start_in_new_york(name, dsn, port, settings):
        assert "timezone%3DUTC" in dsn
        return start(name, dsn.replace("timezone%3DUTC", "timezone%3DAmerica%2FNew_York"), port, settings)

    def compare(side, port, dsn, open_time):
        standard = review["observe"](side, port, dsn, open_time)
        before = suite.db_counts(dsn)
        observed[side] = {
            key: review["summarize"](review["sign_and_read"](port, raw.encode("utf-8")))
            for key, raw in cases.items()
        }
        assert before == suite.db_counts(dsn) == (1, 1)
        return standard

    with tempfile.TemporaryDirectory() as logs:
        suite.suite.EVIDENCE = Path(logs)
        suite.suite.start_python_api = start_in_new_york
        suite.run_side = compare
        if suite.main() != 0:
            raise RuntimeError("baseline or cleanup failed")
    left, right = observed["java"], observed["python"]
    differences = [key for key in cases if left[key] != right[key]]
    record = {
        "baseline_pass_checks": sum(line.startswith("[PASS]") for line in suite.RESULTS),
        "previous_findings_and_client_flow": review["answers"],
        "raw_inputs": cases,
        "responses": observed,
        "different_responses": differences,
    }
    with Path(sys.argv[1]).open("x") as file:
        json.dump(record, file, indent=2, ensure_ascii=True)
        file.write("\n")
    print("Different responses:", differences)
    return int(bool(differences))


if __name__ == "__main__":
    raise SystemExit(main())
