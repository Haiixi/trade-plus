"""Test required identity observations and consistency of the a38 diagnostic."""
from itertools import count
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "java-baseline"))
import run_java_baseline as r

redactor = r.common.Redactor()
prior = None
for clone in r.CLONES:
    ctx = r.common.ScenarioContext(clone, 0, "", None, None, redactor, r.common.Normalizer(redactor),
                                   r.common.Asserter(clone), 0, {})
    counter = count()
    def issue_one(_context):
        return f"synthetic-value-{next(counter)}" if clone == "clone-a" else prior
    with patch.object(r, "_probe_login", issue_one), patch.object(r, "_wait_second_boundary"):
        identity, first, _ = r.run_token_identity_probe(ctx, prior)
    print(clone, {k:v["observed"] for k,v in identity["facts"].items()}, "failures", ctx.asserter.failed)
    prior = first

subject = "fixture-subject"
now = 1000
claims = dict(sub=subject, email=r.scenario_auth.EMAIL_A, role="USER", iat=now, exp=now+900, ver=2)
for label, overrides in [("normal", {}), ("role", {"role":"other"}), ("email", {"email":"other@example.invalid"}),
                         ("time", {"iat":now-200, "exp":now+700})]:
    expected, actual, passed = r.scenario_auth.a38_check({"alg":"HS256"}, claims | overrides, subject, now)
    print(label, "expected equals actual", expected == actual, "verdict", passed)
