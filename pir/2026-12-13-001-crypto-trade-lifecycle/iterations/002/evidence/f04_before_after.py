"""F-04 before/after: run the role-SQL regression tests against two script forms.

Usage (from the repository root):
    python3 -B f04_before_after.py <round1-form.sql> <current.sql>

The working tree is not modified: ROLE_SQL is rebound through the test
functions' own globals (runpy.run_path returns a copy of the module globals,
so rebinding that copy would silently test the current file twice).
Exit code = number of failing tests in the first form (3 here: the db_name test
also fails because the round-1 form hardcodes the CONNECT database).
"""
import hashlib
import runpy
import sys
from pathlib import Path

ROOT = Path.cwd()
ns = runpy.run_path(
    str(ROOT / "runtime/python/tests/test_strategy_runner_role_sql.py")
)
tests = [(k, v) for k, v in ns.items() if k.startswith("test_") and callable(v)]
GLOBALS = tests[0][1].__globals__


def run(label: str, sql: Path) -> int:
    GLOBALS["ROLE_SQL"] = sql
    assert tests[0][1].__globals__["ROLE_SQL"] == sql, "ROLE_SQL rebind failed"
    print(f"{label}: {sql.name} sha256={hashlib.sha256(sql.read_bytes()).hexdigest()}")
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS {name}")
        except AssertionError as exc:
            failed += 1
            reason = str(exc).splitlines()[0][:160] if str(exc) else "断言失败（见 traceback 行号）"
            tb = exc.__traceback__
            while tb.tb_next:
                tb = tb.tb_next
            print(f"  FAIL {name} (line {tb.tb_lineno}): {reason}")
    print(f"  => {len(tests) - failed} passed, {failed} failed")
    return failed


before_failed = run("修复前形态", Path(sys.argv[1]).resolve())
run("修复后", Path(sys.argv[2]).resolve())
sys.exit(before_failed)
