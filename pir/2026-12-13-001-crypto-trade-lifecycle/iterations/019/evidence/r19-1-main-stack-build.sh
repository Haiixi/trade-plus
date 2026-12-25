#!/usr/bin/env bash
# =============================================================================
# R19 主会话：在仓库外副本构建第 19 轮隔离栈 jar（供 r19-java 使用）
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence/r19-1-main-stack-build.sh
#
# 为什么在仓库外构建：常驻服务 tradepulse-bootstrap.service 正在使用仓库内
# tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar，仓库内不得执行 package。
# 做法：把 pom.xml、.mvn、tradepulse-bootstrap/pom.xml、tradepulse-bootstrap/src/main 复制到
# /root/.cache/pir-acceptance/r19/jarbuild（即工作区当前字节 = HEAD + 本轮未提交改动），
# 在副本里 mvn -o -pl tradepulse-bootstrap -Dmaven.test.skip=true package，产物复制到 deploy/ 并校验。
# 绝不触碰：常驻服务、仓库内 target/、PG 容器、Python Runtime。
# =============================================================================
set -euo pipefail

REPO=/root/workspace/projects/trade-pulse
BASE=/root/.cache/pir-acceptance/r19
BUILD="$BASE/jarbuild"
DEPLOY_DIR="$BASE/deploy"
DEPLOY="$DEPLOY_DIR/tradepulse-bootstrap-r19.jar"
RESIDENT_JAR="$REPO/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
# class 路径相对 BOOT-INF/classes；# 后为必须出现在该 class 常量池里的符号
R19_JAR_CHECKS="${R19_JAR_CHECKS:-com/tradepulse/paper/repo/PositionRepository.class#findTagReconcileCandidatesAfter
com/tradepulse/position/service/PositionTagReconciler.class#findTagReconcileCandidatesAfter
com/tradepulse/position/service/PositionTagReconciler.class#riskPctOf
com/tradepulse/position/service/PositionRiskMonitor.class#stopTakeProfitEventKey}"

say() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { printf '[FATAL] %s\n' "$*" >&2; exit 1; }

say "== 第 19 轮构建隔离栈 jar（仓库外副本）=="
echo "HEAD=$(git -C "$REPO" rev-parse HEAD) branch=$(git -C "$REPO" rev-parse --abbrev-ref HEAD)"
echo "-- 常驻 jar（构建前；构建后必须完全一致）--"
RES_BEFORE="$(sha256sum "$RESIDENT_JAR" | cut -c1-64) $(stat -c '%Y %s' "$RESIDENT_JAR")"
ls -la --time-style=full-iso "$RESIDENT_JAR" | sed -E 's/  +/ /g'
echo "sha256 $RES_BEFORE"

echo "-- 构建副本内的 tradepulse-bootstrap/src/main 相对 HEAD 的改动文件及 SHA-256 --"
cd "$REPO"
git diff --name-only HEAD -- tradepulse-bootstrap/src/main | while read -r f; do
  [ -f "$f" ] && echo "$(sha256sum "$f" | cut -c1-64)  $f"
done
git ls-files --others --exclude-standard -- tradepulse-bootstrap/src/main | while read -r f; do
  [ -f "$f" ] && echo "$(sha256sum "$f" | cut -c1-64)  $f (untracked)"
done
echo "（Python 未改，执行引擎与 runner 仍由工作区直接运行，不进 jar）"
echo "runtime 源码改动文件数: $(git status --short --untracked-files=all -- runtime/python | grep -v '^ M pir/' | wc -l)"

echo "-- 复制源码到副本 --"
rm -rf "$BUILD"
mkdir -p "$BUILD/tradepulse-bootstrap/src"
cp -a "$REPO/pom.xml" "$REPO/.mvn" "$BUILD/"
cp -a "$REPO/tradepulse-bootstrap/pom.xml" "$BUILD/tradepulse-bootstrap/"
cp -a "$REPO/tradepulse-bootstrap/src/main" "$BUILD/tradepulse-bootstrap/src/main"
REPO_N="$(find "$REPO/tradepulse-bootstrap/src/main" -type f | wc -l)"
COPY_N="$(find "$BUILD/tradepulse-bootstrap/src/main" -type f | wc -l)"
echo "副本内源码文件数: $COPY_N（仓库内: $REPO_N）"
[ "$REPO_N" = "$COPY_N" ] || die "副本与仓库的源码文件数不一致"

echo "-- 构建（仓库内不执行 package）--"
MVN_LOG="$BASE/mvn-package.log"
( cd "$BUILD" && mvn -o -B -pl tradepulse-bootstrap -Dmaven.test.skip=true package ) >"$MVN_LOG" 2>&1 && MVN_EXIT=0 || MVN_EXIT=$?
grep -E "maven-jar-plugin|spring-boot-maven-plugin|Building jar|BUILD (SUCCESS|FAILURE)|Total time|ERROR" "$MVN_LOG" | head -n 20
echo "MVN_EXIT=$MVN_EXIT（完整日志 $MVN_LOG）"
[ "$MVN_EXIT" = 0 ] || die "构建失败"

BUILT="$BUILD/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
[ -f "$BUILT" ] || die "副本里没有产出 jar"
mkdir -p "$DEPLOY_DIR"
cp -p "$BUILT" "$DEPLOY"
chmod 644 "$DEPLOY"
echo "-- jar --"
ls -la --time-style=full-iso "$DEPLOY" | sed -E 's/  +/ /g'
JAR_SHA="$(sha256sum "$DEPLOY" | cut -c1-64)"
echo "sha256 $JAR_SHA  $DEPLOY"

echo "-- 内容检查（Python zipfile；本机无 unzip）--"
JAR="$DEPLOY" CHECKS="$R19_JAR_CHECKS" REPO="$REPO" python3 - <<'PY'
import os, sys, zipfile
jar, checks, repo = os.environ["JAR"], os.environ["CHECKS"].split(), os.environ["REPO"]
ok = True
with zipfile.ZipFile(jar) as z:
    names = set(z.namelist())
    for item in checks:
        path, symbol = item.split("#", 1)
        entry = "BOOT-INF/classes/" + path
        present = entry in names
        found = present and symbol.encode() in z.read(entry)
        print(f"{'PASS' if found else 'FAIL'}  {path} contains {symbol!r}: {found} (entry present: {present})")
        ok = ok and found
    mig = sorted(n for n in names if n.startswith("BOOT-INF/classes/db/migration/") and n.endswith(".sql"))
    repo_mig = sorted(f for f in os.listdir(os.path.join(repo, "tradepulse-bootstrap/src/main/resources/db/migration")) if f.endswith(".sql"))
    same = [os.path.basename(m) for m in mig] == repo_mig
    print(f"{'PASS' if same else 'FAIL'}  migrations in jar == repo ({len(mig)} == {len(repo_mig)}): {same}")
    v66 = "BOOT-INF/classes/db/migration/V66__positions_trade_task.sql" in names
    newer = [m for m in mig if os.path.basename(m) > "V66__" and os.path.basename(m)[:1] >= "6" and os.path.basename(m).split("__")[0][1:].isdigit() and int(os.path.basename(m).split("__")[0][1:]) > 66]
    print(f"{'PASS' if v66 and not newer else 'FAIL'}  V66 present and no migration newer than V66 (本轮不新增迁移): V66={v66} newer={newer}")
    ok = ok and same and v66 and not newer
print("ALL_JAR_CHECKS_PASS=" + str(ok))
sys.exit(0 if ok else 1)
PY
[ "$?" = 0 ] || die "jar 内容检查未通过"

echo "-- 常驻 jar 未被触碰（修改时间、大小与 SHA-256 与构建前一致）--"
RES_AFTER="$(sha256sum "$RESIDENT_JAR" | cut -c1-64) $(stat -c '%Y %s' "$RESIDENT_JAR")"
[ "$RES_BEFORE" = "$RES_AFTER" ] && echo "PASS  resident jar unchanged: $RES_AFTER" || die "常驻 jar 发生了变化"
ls -la --time-style=full-iso "$RESIDENT_JAR" | sed -E 's/  +/ /g'
echo "JAR_SHA256=$JAR_SHA"
echo "STACK_BUILD_OK=1"
