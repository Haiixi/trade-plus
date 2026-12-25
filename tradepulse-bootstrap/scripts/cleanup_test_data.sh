#!/usr/bin/env bash
# cleanup_test_data.sh — 测试数据清理入口（需求 §15.7 R5 / 验收 C.5）
#
# 用途：
#   按「开头锚定 + 大小写不敏感」的前缀识别测试数据（E2E / 冒烟 / pytest / 图表参考
#   测试产生的策略、组合、信号、连接、账户、图表产物、行情等），在单个事务里清理。
#   默认 dry-run：完整执行与真实删除同一套语句，只在事务末尾 ROLLBACK —— 库里数据
#   一行不少，安全可反复跑；显式 --apply 才提交。
#   绝不触碰平台内置资源（is_platform=TRUE / user_id IS NULL / builtin_key 非空；
#   SQL 里有 RETURNING 守卫，任何平台行混入即整体回滚）。
#
# 识别规则（完整说明见同目录 cleanup_test_data.sql 头注释）：
#   * 测试用户：users.email 本地部分以前缀开头 → 连同其全部数据删除；
#   * 真实用户名下的测试数据：策略 / 图表产物 / 自定义指标 / Book / 账户 / 交易所连接
#     / 自选分组 / Agent 会话 / 提醒渠道 / 用户分类的名称列以前缀开头；
#   * E2E 行情（symbol 形如 E2EAE1234567，即 E2E + [A-D] + E + 数字，来自
#     apps/web/tests/browser/chart-studies.e2e.mjs）：默认只列出，--marketdata 才删除。
#   默认前缀：e2e-, chart-ref-, test, smoke-, pytest-。需求原文只列了前三个；
#   smoke- 是 runtime/python/scripts/smoke_p*.py 实际使用的前缀，pytest- 是
#   runtime/python/tests 集成测试的前缀，一并纳入。可用环境变量
#   TEST_DATA_PREFIXES（逗号分隔）覆盖，例如只清理 E2E：
#     TEST_DATA_PREFIXES='e2e-' ./cleanup_test_data.sh -d tradepulse
#
# 风险：`test` 前缀较宽（^test 会命中一切 test 开头的名字），务必先看 dry-run 报告
#   里的样例名称再 --apply；apply 前建议 pg_dump 相关表留底（users / strategies /
#   orders / accounts …）。
# 与 Java 删除逻辑（StrategyService.delete）的级联对应关系见 .sql 头注释。
#
# 用法：
#   ./cleanup_test_data.sh [选项] -d <目标库> [任意 psql 连接参数...]
# 选项：
#   --apply        真正提交（默认 dry-run 只报告）。提交前要求确认：输入
#                  「delete <将删除的总行数>」；非交互场景用 --yes 跳过
#   --yes          跳过交互确认（仅与 --apply 搭配）
#   --marketdata   连 E2E 行情（标的 + K 线 + 指标缓存）一起删除；默认只列出
# 示例：
#   ./cleanup_test_data.sh -d tradepulse -U postgres            # dry-run，无副作用
#   ./cleanup_test_data.sh --apply -d tradepulse                # 交互确认后删除
#   ./cleanup_test_data.sh --apply --yes --marketdata -d tradepulse
#
# 不带 -d 拒绝运行（不设默认库）。结束后建议运行同目录 check_orphans.sql 复核
# 软引用孤儿（若该文件尚不存在，可忽略本提示）。
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
用法: cleanup_test_data.sh [选项] -d <目标库> [任意 psql 连接参数...]
  必须用 -d 显式指定目标库，不设默认库。
选项:
  --apply        真正提交（默认 dry-run 只报告，事务末尾 ROLLBACK）
  --yes          跳过 --apply 的交互确认（非交互场景用）
  --marketdata   连 E2E 行情（标的 + K 线 + 指标缓存）一起删除；默认只列出
示例:
  cleanup_test_data.sh -d tradepulse -U postgres
  cleanup_test_data.sh --apply -d tradepulse
  cleanup_test_data.sh --apply --yes --marketdata -d tradepulse
  TEST_DATA_PREFIXES='e2e-' cleanup_test_data.sh --apply -d tradepulse
环境变量:
  TEST_DATA_PREFIXES   逗号分隔的识别前缀，默认 e2e-,chart-ref-,test,smoke-,pytest-
EOF
}

APPLY=0
YES=0
MARKETDATA=0
PSQL_ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --yes) YES=1; shift ;;
    --marketdata) MARKETDATA=1; shift ;;
    -h|--help|help) usage; exit 0 ;;
    *) PSQL_ARGS+=("$1"); shift ;;
  esac
done

# 必须显式 -d / --dbname（含 -dfoo / --dbname=foo 形式），否则拒绝运行
HAVE_DB=0
for a in "${PSQL_ARGS[@]:-}"; do
  [ -n "$a" ] || continue
  case "$a" in
    -d|--dbname|-d*|--dbname=*) HAVE_DB=1 ;;
  esac
done
if [ "$HAVE_DB" != 1 ]; then
  echo "FAIL: 缺少 -d <目标库>，不设默认库" >&2
  usage
  exit 2
fi

command -v psql >/dev/null 2>&1 || { echo "FAIL: 缺少 psql 命令" >&2; exit 1; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SQL_FILE="$SCRIPT_DIR/cleanup_test_data.sql"
[ -f "$SQL_FILE" ] || { echo "FAIL: 找不到 $SQL_FILE" >&2; exit 1; }

# 前缀 → 锚定正则：^(p1|p2|...)，配合 SQL 里的 ~* 大小写不敏感
# 只允许安全字符，防止构造出意外正则（如注入括号/管道/引号）
PREFIXES="${TEST_DATA_PREFIXES:-e2e-,chart-ref-,test,smoke-,pytest-}"
IFS=',' read -r -a PREFIX_PARTS <<< "$PREFIXES"
RE_PARTS=()
for p in "${PREFIX_PARTS[@]}"; do
  p="$(printf '%s' "$p" | tr -d '[:space:]')"
  if [ -z "$p" ]; then
    echo "FAIL: TEST_DATA_PREFIXES 含空前缀: '$PREFIXES'" >&2
    exit 2
  fi
  case "$p" in
    *[!A-Za-z0-9._@-]*)
      echo "FAIL: 前缀含不支持字符（仅允许字母/数字/._@-）: '$p'" >&2
      exit 2
      ;;
  esac
  RE_PARTS+=("$p")
done
MATCH_RE="^($(IFS='|'; echo "${RE_PARTS[*]}"))"

run_sql() { # $1 = apply(0/1)
  psql "${PSQL_ARGS[@]}" \
    -v ON_ERROR_STOP=1 \
    -v apply="$1" \
    -v marketdata="$MARKETDATA" \
    -v match_re="$MATCH_RE" \
    -f "$SQL_FILE"
}

if [ "$APPLY" = 1 ]; then
  # 先跑一遍 dry-run（同一套语句，末尾 ROLLBACK）：给用户看报告 + 取总行数用于确认
  DRY_OUT="$(run_sql 0)"
  printf '%s\n' "$DRY_OUT"
  TOTAL="$(printf '%s\n' "$DRY_OUT" | sed -n 's/^TOTAL_ROWS|\([0-9]\{1,\}\)$/\1/p' | tail -n 1)"
  TOTAL="${TOTAL:-0}"
  if [ "$TOTAL" = 0 ]; then
    echo "DONE: 没有匹配的测试数据，无需删除（未做任何更改）"
    exit 0
  fi
  if [ "$YES" != 1 ]; then
    printf '将实际删除/更新共 %s 行。输入 "delete %s" 确认，其它任意输入取消: ' "$TOTAL" "$TOTAL" >&2
    TOKEN=""
    read -r TOKEN || TOKEN=""
    if [ "$TOKEN" != "delete $TOTAL" ]; then
      echo "已取消：确认输入不匹配，未做任何更改（dry-run 的更改已回滚）。" >&2
      exit 1
    fi
  fi
  run_sql 1
  echo "DONE: 已提交，共删除/更新 $TOTAL 行"
  echo "NEXT: 建议运行同目录 check_orphans.sql 复核软引用孤儿（若该文件尚不存在，可忽略本提示）"
else
  run_sql 0
  echo "DRY-RUN 结束：事务已回滚，库里数据未变。确认无误后加 --apply（交互确认）或 --apply --yes。"
fi
