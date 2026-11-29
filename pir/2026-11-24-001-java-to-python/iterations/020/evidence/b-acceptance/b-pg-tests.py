"""B：在一次性 PG16 集群上运行需要 ``TRADEPULSE_TEST_PG_DSN`` 的 Python 测试。

复用第 9 轮夹具的原语（只读），自持服务锁；集群、角色、库全部是本次运行新建的，
结束时只清理本次运行自己获得的资源（``suite.cleanup``）。

从仓库根运行：
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/b-acceptance/b-pg-tests.py [pytest 参数...]
"""
import fcntl
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
sys.path.insert(0, str(HERE.parent / "java-baseline"))
import baseline_common as common  # noqa: E402

PYTEST_ARGS = sys.argv[1:] or ["tests/test_public_api_pg.py"]
ROLE = "pir20_b_pytest"
DB = "pir20_b_pytest_test"

lock = open("/tmp/pir20-services.lock", "w")
fcntl.flock(lock, fcntl.LOCK_EX)  # 阻塞等待：与其他会启动集群/服务的运行互斥

work = Path(tempfile.mkdtemp(prefix="pir20_b_pgtests_"))
suite = common.load_suite(work / "evidence")
common.adapt_suite(suite)
resources = suite.Resources()
pg_password = secrets.token_hex(16)
rc = 1
try:
    port = suite.free_port()
    resources.pg_port = port
    resources.ports.append(port)
    suite.acquire_workspace(resources)
    data_dir, sock_dir, pg_log = resources.data_dir, resources.sock_dir, resources.pg_log
    suite.su(f"{suite.PG_BIN}/initdb -D {data_dir} -A trust --no-locale -E UTF8 >/dev/null")
    resources.start_attempted = True
    start = suite._su_run(
        f"{suite.PG_BIN}/pg_ctl -D {data_dir} -l {pg_log} "
        f"-o '-p {port} -k {sock_dir} -c listen_addresses=127.0.0.1' start")
    resources.start_attempt_rc = start.returncode
    if start.returncode != 0:
        raise RuntimeError(f"pg_ctl start failed rc={start.returncode}: {start.stderr[:200]}")
    resources.cluster_started = True
    suite.su(f"{suite.PG_BIN}/psql -h {sock_dir} -p {port} -d postgres -c "
             f"\"CREATE ROLE {ROLE} LOGIN PASSWORD '{pg_password}'\"")
    suite.su(f"{suite.PG_BIN}/createdb -h {sock_dir} -p {port} -O {ROLE} {DB}")
    # 这些用例要求目标库已迁移到 V28：用固定基线制品对这个空库跑一遍 Flyway
    #（与回放驱动生成种子库的方式相同），健康后即停。
    artifact = common.JAVA_BASELINE / "java-artifact.json"
    import json
    jar_path = Path(json.loads(artifact.read_text())["jar_path"])
    http_port = suite.free_port()
    resources.ports.append(http_port)
    service = suite.Service(
        "b-pg-migrate-java",
        {**os.environ,
         "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{port}/{DB}",
         "SPRING_DATASOURCE_USERNAME": ROLE,
         "SPRING_DATASOURCE_PASSWORD": pg_password,
         "SERVER_PORT": str(http_port),
         "SERVER_ADDRESS": "127.0.0.1",
         "TRADEPULSE_JWT_SECRET": secrets.token_hex(24)},
        ["java", "-jar", str(jar_path)])
    resources.services.append(service)
    suite.wait_health(http_port)
    dsn = f"postgresql://{ROLE}:{pg_password}@127.0.0.1:{port}/{DB}"
    top = suite.query(dsn, "SELECT version FROM flyway_schema_history WHERE success = true"
                           " ORDER BY installed_rank DESC LIMIT 1")[0][0]
    print(f"migrated by baseline jar: flyway top version {top}")
    if not service.stop():
        raise RuntimeError("migration instance exit not confirmed")
    resources.services.remove(service)
    env = {k: v for k, v in os.environ.items() if k != "PG_DSN"}
    env["TRADEPULSE_TEST_PG_DSN"] = dsn
    proc = subprocess.run(
        [str(common.VENV_PY), "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rs",
         *PYTEST_ARGS],
        cwd=ROOT / "runtime/python", env=env, capture_output=True, text=True)
    out = "\n".join(proc.stdout.splitlines()[-25:])
    print(out.replace(pg_password, "<pg-password>"))
    if proc.returncode != 0:
        print(proc.stderr[-1500:].replace(pg_password, "<pg-password>"), file=sys.stderr)
    rc = proc.returncode
    print(f"pytest exit={rc}")
finally:
    diagnostic = suite.cleanup(resources)
    print(f"cleanup diagnostic: {diagnostic}")
    if diagnostic is not None:
        rc = rc or 1
    if work.exists():
        import shutil
        shutil.rmtree(work, ignore_errors=True)
raise SystemExit(rc)
