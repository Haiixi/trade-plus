#!/usr/bin/env bash
# =============================================================================
# R19 主会话：S8 真实链路探测（PAPER 验收隔离栈 + 隔离 PostgreSQL V66）
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence/r19-1-main-s8-probe.sh \
#          baseline|seed|seed-verify|status|assert-control|assert-fixed|assert-aggregated|cleanup
#
# 证明什么（对应 F-17 / F-21 / F-20）：
#   F-17  有归属持仓（id 107，归属交易 333）的已有错标，被 60 秒一次的 PositionTagReconciler
#         按本交易计划（计划 236）原地重算：同一行、同 id、同 created_at。
#   F-21  第 201 行之后的「有归属已有错标」「有归属未打标」持仓同样被处理：先插 110 行惰性持仓
#         （数量 0、无归属、无标签），两个目标落在第 216 / 217 行。
#   F-20  同账户 / 标的 / 方向、不同资金桶的两个无归属持仓共享同一份无归属 EXECUTED 计划并同时触及止损：
#         旧键（无持仓身份）合并为一条 aggregated_count=2；新键两条独立事件，各 aggregated_count=1；
#         静默窗口内重启 Java 后同键只累加、不新增行（AlertEventService 既有节流语义不变）。
#
# 数据怎么来：V66 / 第 18 轮之后，正式业务入口已不可能再造出「无归属持仓共享旧计划」这类升级前遗留数据，
# 所以遗留行一律用 SQL 直接构造（隔离验收库），被测链路仍是真实运行的调度器与 AlertEventService：
#   * 持仓 107 的标签先改错（原值记入 baseline，修复后按计划 236 重算，risk_pct 由空补成 0.5）。
#   * F-20 用账户 204（升级前遗留的 PAPER 账户，已有无归属持仓 61 与无归属计划 161）：
#     补一根已收盘 1h K 线作标记价（收盘 100），新建一个策略及其资金桶（桶有 (account_id, strategy_id) 唯一约束）、一份止损 150 的无归属 EXECUTED
#     计划（落在原资金桶 241）、两行数量为 1 的无归属持仓（资金桶 241 与新桶）。既有持仓 61 仍匹配
#     同桶的计划 161（止损 93，不触发），不属于本场景。
#
# 绝不触碰：tradepulse-*.service 常驻服务、PG 容器本身（只经 docker exec 执行 SQL）、Python Runtime（18091）、
# 仓库工作区。cleanup 只删除本脚本 seed 写入的行；探测期间产生的 alert_events 作为证据保留。
# 输出不含口令 / 密钥 / token（经 docker exec 走本地 socket，不使用 DSN）。
# =============================================================================
set -euo pipefail

PG_CONTAINER=tradepulse-paper-e2e-pg
STATE=/tmp/pir-r19/s8
SEED="$STATE/seed.env"
BASE="$STATE/baseline.env"
OWNED_POS=107
F17_INSTRUMENT='BINANCE:SPOT:PIR7MDL3USDT'
F20_ACCOUNT=204
F20_INSTRUMENT='BINANCE:SPOT:PIRPCJ8QDUSDT'
F20_USER=72
F20_CANDLE_OPEN='2026-12-20 06:00:00+00'

PASS=0
FAIL=0
ok()   { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$*"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$*"; }
check() { local name="$1" expect="$2" actual="$3"; if [ "$expect" = "$actual" ]; then ok "$name: $actual"; else bad "$name: expected [$expect] actual [$actual]"; fi; }
say()  { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
summary() {
  local n="$1"
  echo "S8_${n}_PASS=$PASS S8_${n}_FAIL=$FAIL"
  [ "$FAIL" -eq 0 ]
}

# 只读 / 写入都走这一条连接；-X 不读 psqlrc，-q -tA 只输出数据
sql() { docker exec -i "$PG_CONTAINER" psql -U tradepulse -d tradepulse_e2e -X -q -tA -F '|' -v ON_ERROR_STOP=1 "$@"; }
one() { sql -c "$1"; }
# 数值格式：风险金额去掉末尾的 0（5.000… → 5.，500.000… → 500.），riskPct 保持列标度（0.5000 / 5.0000）
tag_fmt() { printf '%s' "select id || '|' || layer || '|' || period || '|' || rtrim(risk_amount::text, '0') || '|' || coalesce(risk_pct::text, '<null>') from position_tags where position_id = $1"; }

java_identity() {
  local u pid jar
  for u in r18-java r19-java; do
    if [ "$(systemctl show -p ActiveState --value "$u.service" 2>/dev/null)" = active ]; then
      pid="$(systemctl show -p MainPID --value "$u.service")"
      jar="$(tr '\0' '\n' <"/proc/$pid/cmdline" | grep -E '\.jar$' | head -n 1)"
      echo "java_unit=$u pid=$pid jar=$jar"
      echo "java_jar_sha256=$(sha256sum "$jar" | cut -c1-64) java_started_utc=$(date -u -d "@$(stat -c %Y "/proc/$pid")" '+%Y-%m-%dT%H:%M:%SZ')"
    fi
  done
}

counts() { one "select (select count(*) from positions) || ' positions, ' || (select count(*) from position_tags) || ' tags, ' || (select count(*) from position_plans) || ' plans, ' || (select count(*) from alert_events) || ' alert_events'"; }
f20_where() { printf '%s' "event_type = 'SL_TP_TRIGGERED' and payload like '{\"accountId\":$F20_ACCOUNT,%'"; }
f20_events() { one "select id || ' | ' || event_key || ' | n=' || aggregated_count || ' | ' || payload from alert_events where $(f20_where) order by id"; }
reconcile_log() {
  local f="$1" n="$2"
  [ -f "$f" ] || { echo "$f: (no log)"; return 0; }
  echo "$f（最近 $n 行）:"
  grep -E '持仓标签对账' "$f" | tail -n "$n" | sed -E 's/^.*(INFO|WARN|ERROR) +[0-9]+ --- /[\1] /' | cut -c1-160 || true
}

load_seed() { [ -f "$SEED" ] || { echo "找不到 $SEED（先运行 seed）" >&2; exit 1; }; . "$SEED"; }
load_base() { [ -f "$BASE" ] || { echo "找不到 $BASE（先运行 baseline）" >&2; exit 1; }; . "$BASE"; }

cmd_baseline() {
  say "== baseline（只读）=="
  java_identity
  echo "before: $(counts)"
  [ -f "$SEED" ] && { echo "seed.env 已存在（上一轮种子未清理），拒绝重复取基线"; exit 1; }
  : >"$BASE"; chmod 600 "$BASE"
  check "F-17 目标持仓 $OWNED_POS（账户 297 / 标的 / 资金桶 327 / 多头 / 归属交易 333）" \
    "$OWNED_POS|297|$F17_INSTRUMENT|327|LONG|333" \
    "$(one "select id || '|' || account_id || '|' || instrument_id || '|' || allocation_id || '|' || direction || '|' || trade_task_id from positions where id = $OWNED_POS")"
  check "F-17 目标标签的原值（id|层|周期|风险金额|riskPct）" \
    "$OWNED_POS|SATELLITE|SCALP|5.|<null>" "$(one "$(tag_fmt "$OWNED_POS")")"
  one "select 'owned_tag_created_at=' || quote_literal(created_at) || ' owned_tag_id=' || id from position_tags where position_id = $OWNED_POS" >>"$BASE"
  check "交易 333 的本交易 EXECUTED 计划恰好一份（SCALP / 风险预算 5.0 / riskPct 0.5 / 资金桶 327 / 多头）" \
    "1" "$(one "select count(*) from position_plans where trade_task_id = 333 and status = 'EXECUTED' and instrument_id = '$F17_INSTRUMENT'")"
  check "该计划的派生值（id|周期|风险预算|riskPct|资金桶|方向）" "236|SCALP|5.0|0.5|327|LONG" \
    "$(one "select id || '|' || (input->>'period') || '|' || (computed->>'riskBudget') || '|' || (computed->>'riskPct') || '|' || allocation_id || '|' || (input->>'side') from position_plans where trade_task_id = 333 and status = 'EXECUTED' and instrument_id = '$F17_INSTRUMENT'")"
  check "F-20 遗留账户（用户 / PAPER / ACTIVE）" "$F20_ACCOUNT|$F20_USER|PAPER|ACTIVE" \
    "$(one "select id || '|' || user_id || '|' || mode || '|' || status from accounts where id = $F20_ACCOUNT")"
  check "F-20 该账户既有资金桶 241 归属正确" "1" "$(one "select count(*) from strategy_allocations where id = 241 and account_id = $F20_ACCOUNT and user_id = $F20_USER")"
  check "F-20 既有持仓 61：无归属、空资金桶、多头、数量非 0" "61||LONG|1" \
    "$(one "select id || '|' || coalesce(allocation_id::text, '') || '|' || direction || '|' || (quantity <> 0)::int from positions where id = 61 and account_id = $F20_ACCOUNT")"
  check "F-20 既有计划 161：无归属、空资金桶、多头、EXECUTED、止损 93" "161||LONG|EXECUTED|93.0" \
    "$(one "select id || '|' || coalesce(allocation_id::text, '') || '|' || (input->>'side') || '|' || status || '|' || (input->>'stop') from position_plans where id = 161 and account_id = $F20_ACCOUNT")"
  check "F-20 标的尚无 1d / 1h K 线（标记价为空，既有持仓 61 当前不会触发）" "0" \
    "$(one "select count(*) from candles where instrument_id = '$F20_INSTRUMENT' and \"interval\" in ('1d', '1h')")"
  check "F-20 该账户此前没有止损止盈事件" "0" "$(one "select count(*) from alert_events where $(f20_where)")"
  check "填充标的尚不存在" "0" "$(one "select count(*) from positions where instrument_id = 'BINANCE:SPOT:PIRFILLRUSDT'")"
  echo "持仓行数：$(one "select count(*) from positions")；id 最大的 3 行：$(one "select string_agg(id::text, ',' order by id desc) from (select id from positions order by id desc limit 3) x")"
  reconcile_log /tmp/tradepulse-paper-e2e/r18-java.log 2
  summary BASELINE
}

cmd_seed() {
  say "== seed（单事务写入种子；在当前运行的第 18 轮构建上由 assert-control 取对照）=="
  java_identity
  [ -f "$SEED" ] && { echo "seed.env 已存在，拒绝重复写入种子"; exit 1; }
  [ -f "$BASE" ] || { echo "先运行 baseline"; exit 1; }
  local out
  # \gset 必须直接结束语句（不能先写分号），否则 psql 会重发上一条语句造成重复插入
  # SEED_DRY_RUN=1：在同一隔离库上完整执行种子 SQL 但最后 ROLLBACK，且不写 seed.env（只用于验证脚本本身）
  local commit="COMMIT;"
  [ "${SEED_DRY_RUN:-0}" = 1 ] && commit="ROLLBACK;"
  out="$(sql -v commit="$commit" <<'SQL'
BEGIN;
-- F-17：把有归属持仓 107 的标签改错（模拟上一轮被别的交易计划错写）
UPDATE position_tags SET layer = 'CORE', period = 'POSITION', risk_amount = 500, risk_pct = 5.0000
 WHERE position_id = 107 AND id = 107 AND layer = 'SATELLITE';
-- F-21：110 行惰性持仓（数量 0、无归属、无标签、专用标的），把目标挤到第 201 行之后
INSERT INTO positions (account_id, instrument_id, quantity, avg_price, strategy_id, allocation_id, direction, leverage, margin, trade_task_id)
SELECT 297, 'BINANCE:SPOT:PIRFILLRUSDT', 0, 0, NULL, NULL, 'LONG', 1, 0, NULL FROM generate_series(1, 110);
-- 目标 T2：有归属、已有错标；目标 T3：有归属、未打标（都归交易 333，空资金桶，数量 0，与持仓 107 的逻辑键不冲突）
INSERT INTO positions (account_id, instrument_id, quantity, avg_price, strategy_id, allocation_id, direction, leverage, margin, trade_task_id)
VALUES (297, 'BINANCE:SPOT:PIR7MDL3USDT', 0, 104, NULL, NULL, 'LONG', 1, 0, 333) RETURNING id AS t2
\gset
INSERT INTO position_tags (position_id, layer, period, risk_amount, risk_pct)
VALUES (:'t2', 'CORE', 'POSITION', 500, 5.0000) RETURNING id AS t2_tag
\gset
INSERT INTO positions (account_id, instrument_id, quantity, avg_price, strategy_id, allocation_id, direction, leverage, margin, trade_task_id)
VALUES (297, 'BINANCE:SPOT:PIR7MDL3USDT', 0, 104, NULL, NULL, 'LONG', 1, 0, 333) RETURNING id AS t3
\gset
SELECT count(*) + 1 AS t2_ordinal FROM positions WHERE id <= :'t2'
\gset
-- F-20：标记价（已收盘的 1h K 线，收盘 100）
INSERT INTO candles (instrument_id, venue, "interval", open_time, open, high, low, close, volume, source, as_of)
VALUES ('BINANCE:SPOT:PIRPCJ8QDUSDT', 'BINANCE', '1h', '2026-12-20 06:00:00+00', 100, 101, 99, 100, 10, 'BINANCE_SPOT_REST', '2026-12-20 07:00:02+00');
-- 资金桶有 (account_id, strategy_id) 唯一约束：第二个桶需要该用户的另一个策略（专用、执行配置默认 OFF）
INSERT INTO strategies (public_id, user_id, name, asset_class, status)
VALUES (gen_random_uuid(), 72, 'R19 S8 probe strategy', 'CRYPTO', 'ACTIVE') RETURNING id AS strat2
\gset
INSERT INTO strategy_allocations (public_id, user_id, account_id, strategy_id, allocated_amount, status, origin)
VALUES (gen_random_uuid(), 72, 204, :'strat2', 1000, 'ACTIVE', 'MANUAL') RETURNING id AS alloc2
\gset
SELECT gen_random_uuid()::text AS plan_pub
\gset
-- 无归属 EXECUTED 计划：落在既有资金桶 241，止损 150（≥ 标记价 100）→ 多头立即触发止损；止盈 1000 不触发
INSERT INTO position_plans (public_id, user_id, account_id, instrument_id, stop_mode, input, computed, verdict, status, allocation_id, trade_task_id, origin, execution_mode)
VALUES (:'plan_pub', 72, 204, 'BINANCE:SPOT:PIRPCJ8QDUSDT', 'PRICE',
  '{"side": "LONG", "stop": "150.0", "entry": "100.0", "equity": "10000.0", "period": "SCALP", "target": "1000.0", "feeRate": "0.0005", "zoneTop": null, "leverage": 1, "stopMode": "PRICE", "riskLevel": "MEDIUM", "stopSource": "MANUAL", "zoneBottom": null, "instrumentId": "BINANCE:SPOT:PIRPCJ8QDUSDT", "zonePublicId": null, "interval": "1h"}',
  '{"rr": "3.0", "qty": "1.0", "fees": "0.05", "margin": "100.0", "riskPct": "1.0", "stopPct": "50.0", "notional": "100.0", "converged": false, "riskBudget": "100.0", "stopDistance": "50.0", "marginUsagePct": "1.0", "exposureMultiple": "0.01"}',
  '{"allowed": true}', 'EXECUTED', 241, NULL, 'MANUAL', 'PAPER') RETURNING id AS plan
\gset
INSERT INTO positions (account_id, instrument_id, quantity, avg_price, strategy_id, allocation_id, direction, leverage, margin, trade_task_id)
VALUES (204, 'BINANCE:SPOT:PIRPCJ8QDUSDT', 1, 100, NULL, 241, 'LONG', 1, 100, NULL) RETURNING id AS q2
\gset
INSERT INTO positions (account_id, instrument_id, quantity, avg_price, strategy_id, allocation_id, direction, leverage, margin, trade_task_id)
VALUES (204, 'BINANCE:SPOT:PIRPCJ8QDUSDT', 1, 100, NULL, :'alloc2', 'LONG', 1, 100, NULL) RETURNING id AS q3
\gset
SELECT 'SEED ' || 't2=' || :'t2' || ' t2_tag=' || :'t2_tag' || ' t3=' || :'t3' || ' t2_ordinal=' || :'t2_ordinal'
    || ' strat2=' || :'strat2' || ' alloc2=' || :'alloc2' || ' plan=' || :'plan' || ' plan_pub=' || :'plan_pub' || ' q2=' || :'q2' || ' q3=' || :'q3';
:commit
SQL
)"
  if [ "${SEED_DRY_RUN:-0}" = 1 ]; then
    echo "-- 回滚试跑（未提交）--"; printf '%s\n' "$out"
    check "回滚试跑后库内没有留下任何种子" "105|105|285|0|0|0" "$(one "select (select count(*) from positions) || '|' || (select count(*) from position_tags) || '|' || (select count(*) from position_plans) || '|' || (select count(*) from positions where instrument_id = 'BINANCE:SPOT:PIRFILLRUSDT') || '|' || (select count(*) from candles where instrument_id = '$F20_INSTRUMENT' and \"interval\" = '1h') || '|' || (select count(*) from strategies where name = 'R19 S8 probe strategy')")"
    summary "SEED_DRY_RUN"
    return 0
  fi
  # \gset 不输出；UPDATE 没有 RETURNING，所以受影响行数提交后用独立查询核对
  local upd
  upd="$(one "select count(*) from position_tags where position_id = 107 and id = 107 and layer = 'CORE' and period = 'POSITION' and risk_amount = 500 and risk_pct = 5.0000")"
  check "持仓 107 的标签恰好 1 行被改错" "1" "$upd"
  # 最后一行 SELECT 输出成一行空格分隔的 key=value，按空格拆成多行
  local kv
  kv="$(printf '%s\n' "$out" | grep '^SEED ' | tail -n 1 | sed 's/^SEED //' | tr ' ' '\n' | grep -E '^[a-z0-9_]+=')"
  { echo "seeded_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "$kv"; } >"$SEED"
  chmod 600 "$SEED"
  echo "-- 种子 --"; cat "$SEED"
  seed_checks
  summary SEED
}

# 提交后的种子校验（seed 与 seed-verify 共用；只读）
seed_checks() {
  load_seed
  check "目标 T2（有归属已有错标）" "$t2|333|$t2_tag|CORE|POSITION" \
    "$(one "select p.id || '|' || p.trade_task_id || '|' || t.id || '|' || t.layer || '|' || t.period from positions p join position_tags t on t.position_id = p.id where p.id = $t2")"
  check "目标 T3（有归属未打标）" "$t3|333|0" "$(one "select id || '|' || trade_task_id || '|' || (select count(*) from position_tags t where t.position_id = p.id) from positions p where id = $t3")"
  check "两个目标都在第 201 行之后（按 id 升序的名次：T2 第 $t2_ordinal 行、T3 第 $((t2_ordinal + 1)) 行）" "yes" "$([ "$t2_ordinal" -gt 200 ] && echo yes || echo no)"
  check "惰性持仓行数" "110" "$(one "select count(*) from positions where instrument_id = 'BINANCE:SPOT:PIRFILLRUSDT'")"
  check "F-20 两个无归属持仓分属不同资金桶（id|资金桶，按 id 升序）" "$q2|241|$q3|$alloc2" "$(one "select string_agg(id || '|' || allocation_id, '|' order by id) from positions where id in ($q2, $q3)")"
  check "F-20 标记价（最新 1h 收盘）" "100." "$(one "select rtrim(close::text, '0') from candles where instrument_id = '$F20_INSTRUMENT' and \"interval\" = '1h' order by open_time desc limit 1")"
  check "F-20 两个持仓能匹配到的无归属 EXECUTED 计划只有计划 161 与新计划（按创建时间倒序：新计划在前）" "$plan|161" \
    "$(one "select string_agg(id::text, '|' order by created_at desc, id desc) from position_plans where account_id = $F20_ACCOUNT and instrument_id = '$F20_INSTRUMENT' and status = 'EXECUTED' and trade_task_id is null")"
  check "新计划的止损高于标记价（多头立即触发）" "hit" "$(one "select case when (input->>'stop')::numeric >= 100 then 'hit' else 'no' end from position_plans where id = $plan")"
  echo "after: $(counts)"
}

cmd_seed_verify() {
  say "== seed-verify（只读：按 seed.env 复核已提交的种子）=="
  java_identity
  echo "-- 种子 --"; cat "$SEED"
  seed_checks
  summary SEED_VERIFY
}

cmd_status() {
  say "== status（只读）=="
  java_identity
  echo "$(counts)"
  if [ -f "$SEED" ]; then
    load_seed
    echo "-- 标签 --"
    echo "持仓 $OWNED_POS：$(one "$(tag_fmt "$OWNED_POS")")"
    echo "T2：$(one "$(tag_fmt "$t2")")"
    echo "T3：$(one "$(tag_fmt "$t3")")（无输出 = 尚无标签）"
    echo "Q2：$(one "$(tag_fmt "$q2")")（无输出 = 尚无标签）"
    echo "Q3：$(one "$(tag_fmt "$q3")")（无输出 = 尚无标签）"
    echo "-- 账户 $F20_ACCOUNT 的止损止盈事件 --"
    f20_events
  fi
  reconcile_log /tmp/tradepulse-paper-e2e/r18-java.log 3
  reconcile_log /tmp/tradepulse-paper-e2e/r19-java.log 4
}

# 标签断言。$1 = control | fixed
assert_tags() {
  local mode="$1" want_owned want_t2 want_t3 got_t3
  load_seed; load_base
  if [ "$mode" = control ]; then
    want_owned="$OWNED_POS|CORE|POSITION|500.|5.0000|$owned_tag_created_at"
    want_t2="$t2_tag|CORE|POSITION|500.|5.0000"
    want_t3="<none>"
  else
    # 计划 236：period SCALP → SATELLITE；riskBudget 5.0；riskPct 0.5
    want_owned="$OWNED_POS|SATELLITE|SCALP|5.|0.5000|$owned_tag_created_at"
    want_t2="$t2_tag|SATELLITE|SCALP|5.|0.5000"
    want_t3="*|SATELLITE|SCALP|5.|0.5000"
  fi
  check "[$mode] 有归属持仓 $OWNED_POS 的标签（id|层|周期|风险金额|riskPct|created_at）" \
    "$want_owned" "$(one "select id || '|' || layer || '|' || period || '|' || rtrim(risk_amount::text, '0') || '|' || coalesce(risk_pct::text, '<null>') || '|' || created_at from position_tags where position_id = $OWNED_POS")"
  check "[$mode] 第 $t2_ordinal 行：有归属已有错标 T2 的标签（id|层|周期|风险金额|riskPct）" \
    "$want_t2" "$(one "select coalesce((select id || '|' || layer || '|' || period || '|' || rtrim(risk_amount::text, '0') || '|' || coalesce(risk_pct::text, '<null>') from position_tags where position_id = $t2), '<none>')")"
  got_t3="$(one "select coalesce((select id || '|' || layer || '|' || period || '|' || rtrim(risk_amount::text, '0') || '|' || coalesce(risk_pct::text, '<null>') from position_tags where position_id = $t3), '<none>')")"
  check "[$mode] 第 $((t2_ordinal + 1)) 行：有归属未打标 T3 的标签行数（control 应为 0，fixed 应为 1）" \
    "$([ "$mode" = control ] && echo 0 || echo 1)" "$(one "select count(*) from position_tags where position_id = $t3")"
  if [ "$mode" = fixed ]; then
    check "[fixed] T3 新标签字段（id|层|周期|风险金额|riskPct）" "$want_t3" "$(printf '%s\n' "$got_t3" | sed -E 's/^[0-9]+\|/*|/')"
  fi
  check "[$mode] 持仓 $OWNED_POS 只有一行标签（没有新建第二行）" "1" "$(one "select count(*) from position_tags where position_id = $OWNED_POS")"
  check "[$mode] T2 只有一行标签（原地更新，没有新建第二行）" "1" "$(one "select count(*) from position_tags where position_id = $t2")"
}

# 事件断言。$1 = 期望的 aggregated_count（fixed 首次为 1，静默窗口内重启后为 2）
assert_events_fixed() {
  local n="$1" old new k2 k3 maxlen
  load_seed
  old="$(one "select count(*) from alert_events where event_key = 'sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:STOP_LOSS'")"
  new="$(one "select count(*) from alert_events where $(f20_where) and event_key like 'sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:%'")"
  check "[fixed] 旧格式键（不含持仓身份）的事件行数不再增加（仍只有对照阶段那 1 条）" "1" "$old"
  check "[fixed] 账户 $F20_ACCOUNT 的止损止盈事件总行数：对照 1 条 + 两个持仓各 1 条" "3" "$new"
  k2="$(one "select event_key || ' n=' || aggregated_count || ' ' || payload from alert_events where event_key = 'sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:$q2:STOP_LOSS'")"
  k3="$(one "select event_key || ' n=' || aggregated_count || ' ' || payload from alert_events where event_key = 'sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:$q3:STOP_LOSS'")"
  check "[fixed] 持仓 $q2 的独立事件（键 n=聚合次数 payload）" \
    "sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:$q2:STOP_LOSS n=$n {\"accountId\":$F20_ACCOUNT,\"instrumentId\":\"$F20_INSTRUMENT\",\"interval\":\"5m\",\"planPublicId\":\"$plan_pub\",\"tradeTaskId\":null,\"positionId\":$q2,\"kind\":\"STOP_LOSS\"}" "$k2"
  check "[fixed] 持仓 $q3 的独立事件（键 n=聚合次数 payload）" \
    "sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:$q3:STOP_LOSS n=$n {\"accountId\":$F20_ACCOUNT,\"instrumentId\":\"$F20_INSTRUMENT\",\"interval\":\"5m\",\"planPublicId\":\"$plan_pub\",\"tradeTaskId\":null,\"positionId\":$q3,\"kind\":\"STOP_LOSS\"}" "$k3"
  maxlen="$(one "select coalesce(max(length(event_key)), 0) from alert_events where event_key like 'sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:%'")"
  check "[fixed] 新键在库中的实际最大长度为 $maxlen 字符（列宽 160）" "lt160" "$([ "$maxlen" -lt 160 ] && echo lt160 || echo ge160)"
}

cmd_assert_control() {
  say "== assert-control（第 18 轮构建：缺陷应在真实调度下原样复现）=="
  java_identity
  check "运行中的是第 18 轮 Java" "r18-java" "$(systemctl show -p ActiveState --value r18-java.service | sed 's/^active$/r18-java/')"
  assert_tags control
  load_seed
  local rows keys agg
  rows="$(one "select count(*) from alert_events where $(f20_where)")"
  keys="$(one "select string_agg(event_key, ' , ' order by id) from alert_events where $(f20_where)")"
  agg="$(one "select string_agg(aggregated_count::text, ',' order by id) from alert_events where $(f20_where)")"
  check "[control] 账户 $F20_ACCOUNT 的止损止盈事件：两个无归属持仓只落成一条" "1" "$rows"
  check "[control] 事件键不含持仓身份（两个持仓共用同一把键 → 被合并）" \
    "sl-tp:$F20_ACCOUNT:$F20_INSTRUMENT:$plan_pub:STOP_LOSS" "$keys"
  check "[control] 被合并的那条 aggregated_count（两份持仓各发布一次）" "2" "$agg"
  echo "-- 该事件的 payload（只保留第一个持仓的 positionId）--"
  f20_events
  reconcile_log /tmp/tradepulse-paper-e2e/r18-java.log 3
  summary CONTROL
}

cmd_assert_fixed() {
  say "== assert-fixed（第 19 轮构建：错标原地重算、第 201 行之后被处理、两个持仓两条独立事件）=="
  java_identity
  check "运行中的是第 19 轮 Java" "r19-java" "$(systemctl show -p ActiveState --value r19-java.service | sed 's/^active$/r19-java/')"
  check "第 18 轮 Java 已停止" "inactive" "$(systemctl show -p ActiveState --value r18-java.service)"
  assert_tags fixed
  assert_events_fixed 1
  reconcile_log /tmp/tradepulse-paper-e2e/r19-java.log 4
  summary FIXED
}

cmd_assert_aggregated() {
  say "== assert-aggregated（第 19 轮构建静默窗口内重启：同键只累加、不新增行）=="
  java_identity
  assert_events_fixed 2
  reconcile_log /tmp/tradepulse-paper-e2e/r19-java.log 4
  summary AGGREGATED
}

cmd_cleanup() {
  say "== cleanup（只删除本脚本 seed 写入的行；alert_events 保留作证据）=="
  load_seed; load_base
  echo "before: $(counts)"
  sql <<SQL
BEGIN;
DELETE FROM positions WHERE id IN ($q2, $q3) AND account_id = $F20_ACCOUNT AND trade_task_id IS NULL;
DELETE FROM position_plans WHERE id = $plan AND public_id = '$plan_pub' AND trade_task_id IS NULL;
DELETE FROM strategy_allocations WHERE id = $alloc2 AND account_id = $F20_ACCOUNT AND user_id = $F20_USER;
DELETE FROM strategies WHERE id = $strat2 AND user_id = $F20_USER AND name = 'R19 S8 probe strategy';
DELETE FROM candles WHERE instrument_id = '$F20_INSTRUMENT' AND "interval" = '1h' AND open_time = '$F20_CANDLE_OPEN';
DELETE FROM positions WHERE id IN ($t2, $t3) AND trade_task_id = 333 AND quantity = 0;
DELETE FROM positions WHERE instrument_id = 'BINANCE:SPOT:PIRFILLRUSDT' AND quantity = 0 AND trade_task_id IS NULL;
COMMIT;
SQL
  echo "after: $(counts)"
  check "F-20 种子持仓已删除" "0" "$(one "select count(*) from positions where id in ($q2, $q3)")"
  check "F-20 种子持仓的标签随外键级联删除" "0" "$(one "select count(*) from position_tags where position_id in ($q2, $q3)")"
  check "F-20 种子计划 / 新资金桶 / 探测策略 / 1h K 线已删除（计划|资金桶|策略|K 线）" "0|0|0|0" \
    "$(one "select (select count(*) from position_plans where id = $plan) || '|' || (select count(*) from strategy_allocations where id = $alloc2) || '|' || (select count(*) from strategies where id = $strat2) || '|' || (select count(*) from candles where instrument_id = '$F20_INSTRUMENT' and \"interval\" = '1h')")"
  check "F-21 种子已删除（惰性持仓|两个目标）" "0|0" "$(one "select (select count(*) from positions where instrument_id = 'BINANCE:SPOT:PIRFILLRUSDT') || '|' || (select count(*) from positions where id in ($t2, $t3))")"
  check "F-21 种子的标签已随外键级联删除" "0" "$(one "select count(*) from position_tags where position_id in ($t2, $t3)")"
  check "既有持仓 61 / 计划 161 / 资金桶 241 未受影响（持仓|计划|资金桶）" "1|1|1" \
    "$(one "select (select count(*) from positions where id = 61 and account_id = $F20_ACCOUNT and trade_task_id is null) || '|' || (select count(*) from position_plans where id = 161) || '|' || (select count(*) from strategy_allocations where id = 241)")"
  check "持仓 $OWNED_POS 的标签行仍是原行（id|created_at），值为计划 236 的重算结果" "$owned_tag_id|$owned_tag_created_at|SATELLITE|SCALP|5.|0.5000" \
    "$(one "select id || '|' || created_at || '|' || layer || '|' || period || '|' || rtrim(risk_amount::text, '0') || '|' || risk_pct from position_tags where position_id = $OWNED_POS")"
  echo "保留的探测证据事件（账户 $F20_ACCOUNT）："; f20_events
  rm -f "$SEED"
  summary CLEANUP
}

MODE="${1:-status}"
mkdir -p -m 700 "$STATE"
case "$MODE" in
  baseline) cmd_baseline ;;
  seed) cmd_seed ;;
  status) cmd_status ;;
  assert-control) cmd_assert_control ;;
  assert-fixed) cmd_assert_fixed ;;
  assert-aggregated) cmd_assert_aggregated ;;
  seed-verify) cmd_seed_verify ;;
  cleanup) cmd_cleanup ;;
  *) echo "unknown mode: $MODE" >&2; exit 2 ;;
esac
