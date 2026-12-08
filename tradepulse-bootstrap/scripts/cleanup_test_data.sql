-- ============================================================================
-- cleanup_test_data.sql — 测试数据清理逻辑（由同目录 cleanup_test_data.sh 调用）
--
-- 需求 §15.7 R5「测试策略 / 测试数据」+ 验收 C.5「测试数据可识别」：
-- 按「开头锚定 + 大小写不敏感」的前缀规则识别 E2E / 冒烟 / pytest 产生的测试数据，
-- 在单个事务里清理；绝不触碰平台内置资源（is_platform = TRUE / user_id IS NULL /
-- builtin_key 非空，见 V37__platform_builtins.sql）。
--
-- 识别规则（默认前缀 e2e-, chart-ref-, test, smoke-, pytest-；可用 TEST_DATA_PREFIXES 覆盖）：
--   1) 测试用户：users.email 的本地部分（@ 之前）以任一前缀开头 → 删除该用户及其全部数据；
--   2) 真实用户名下的测试数据：下列名称列以任一前缀开头、且非平台内置资源 → 删除
--      （列名逐表对照迁移确认）：
--        strategies.name            策略主档
--        chart_artifacts.name       图表编译产物（E2E 的 e2e-sma-* 等）
--        custom_indicators.name     自定义指标
--        strategy_books.name        策略融合 Book
--        accounts.name              模拟/交易账户（V12 起有 name）
--        exchange_connections.label 交易所连接标签（testnet / test-net 等开头除外，视为真实连接）
--        watchlist_groups.name      自选分组
--        agent_chat_sessions.title  Agent 会话标题
--        alert_channels.name        提醒渠道
--        categories.name            仅 scope='USER' 的用户自建分类
--   3) E2E 行情：instruments.symbol 形如 E2E + [A-D] + E + 数字（如 E2EAE1234567）。
--      命名来自 apps/web/tests/browser/chart-studies.e2e.mjs:129-140（SUFFIX =
--      E + Date.now() % 10000000）。仅 --marketdata 时删除（连同 candles /
--      indicator_series）；默认只在报告里列出，不删除。
--
-- 风险提示：
--   * `test` 前缀较宽（^test 会命中一切 test 开头的名字，如「test-手动策略」、
--     "test webhook"），务必先看 dry-run 报告里逐表样例再 --apply；
--   * 锚定规则：名称列用 ^... 正则配合大小写不敏感的 ~* 匹配，邮箱用本地部分整体锚定，
--     不会把「e2e」出现在中间的行误判为测试数据；
--   * orders / positions 是交易记录：删除测试策略时只把它们的 strategy_id 置 NULL
--     解绑（无外键的软引用），订单、成交、持仓行本身保留；
--   * alert_rules.channel_public_ids 里对被删渠道的悬空 id 故意不清——应用层会安全忽略，
--     清掉反而可能扩大发送范围（见 retire_wecom_alert_channels.sh 头注释）；
--   * watchlist_items.instrument_id 是软引用，删 E2E 标的后会留下悬空自选项（无外键，不报错）；
--   * 删除测试命名的交易所连接前，先停用绑定该连接的组合执行
--     （strategy_books.execution_enabled → FALSE），并把仍保留的订阅 / 遗留策略
--     execution_json 中指向该连接的执行配置重置为 {"mode":"OFF"}：否则删除连接时
--     connection_id 的 ON DELETE SET NULL 会撞上 V17 的
--     chk_strategy_books_execution_live（LIVE 执行必须带连接）而整体报错回滚；
--     与 Java 侧连接删除（先停用绑定组合执行）口径一致。同理，删除目标账户前也先
--     停用绑定该账户的组合执行（account_id 的 SET NULL 受
--     chk_strategy_books_execution_account 约束），并把仍保留的订阅 / 遗留策略
--     execution_json 里指向该账户的 accountPublicId 重置为 {"mode":"OFF"}——
--     accountPublicId 是无外键软引用，不重置会留下悬空引用（check_orphans.sql 会报孤儿）。
--
-- 与 Java 删除逻辑的对应（StrategyService.delete，单事务；本脚本按同一顺序）：
--   backtest_results        ← backtestJobRepository 级联的回测绩效（job_id 无 ON DELETE，必须先删）
--   strategy_subscriptions  ← subscriptionRepository.deleteByStrategyId
--   backtest_jobs           ← backtestJobRepository.deleteByStrategyId
--   strategy_book_members   ← bookMemberRepository.deleteByStrategyId
--   strategy_ladder_events  ← ladderEventRepository.deleteByStrategyId
--   strategy_ladder_states  ← ladderStateRepository.deleteByStrategyId
--   signals                 ← signalRepository.deleteByStrategyId
--   strategy_versions       ← strategyVersionRepository.deleteByStrategyId
--   strategies              ← strategyRepository.delete
--   另补：execution_modes.strategy_id（库级 CASCADE，显式删以便统计）、
--         orders.strategy_id / positions.strategy_id 置 NULL（Java 侧为软引用，删库时不处理）。
--   删测试用户 = 上述级联 + 用户全部其它数据按外键依赖顺序删除（见下方分阶段注释）。
--
-- 回滚方式：
--   * 默认 dry-run：下面所有 DELETE/UPDATE 与 --apply 是同一套语句，只在事务末尾
--     ROLLBACK —— 天然安全，库里数据一行不少；报告中 kind=DELETE/UPDATE 的行数
--     即「将删除/更新的行数」，INFO 行仅供参考；
--   * --apply：事务末尾 COMMIT；shell 入口在此前已要求人工确认；
--   * apply 前建议先 pg_dump 相关表留底（users / strategies / orders / accounts …）。
--
-- 平台内置资源守卫：strategies / custom_indicators / chart_artifacts 三表的 DELETE 用
-- RETURNING 捕获 is_platform / builtin_key，任何一行命中即 RAISE EXCEPTION 整体回滚；
-- 其余表没有 is_platform 列，但全部以 user_id IS NOT NULL（或归属目标用户）限定，
-- 平台行 user_id 恒为 NULL，天然不命中。
--
-- psql 变量（cleanup_test_data.sh 传入；直接手工执行时用安全默认值）：
--   :apply        1 = 末尾 COMMIT；0（默认）= 末尾 ROLLBACK
--   :marketdata   1 = 连 E2E 行情一起删；0（默认）= 只列出
--   :match_re     开头锚定的前缀正则（配合 ~* 大小写不敏感）
--   :e2e_sym_re   E2E 标的符号正则（默认 ^e2e[a-d]e[0-9]+$，见识别规则 3）
-- ============================================================================

\set ON_ERROR_STOP on

\if :{?apply}
\else
\set apply 0
\endif
\if :{?marketdata}
\else
\set marketdata 0
\endif
\if :{?match_re}
\else
\set match_re '^(e2e-|chart-ref-|test|smoke-|pytest-)'
\endif
\if :{?e2e_sym_re}
\else
\set e2e_sym_re '^e2e[a-d]e[0-9]+$'
\endif

BEGIN;

-- ----------------------------------------------------------------------------
-- 报告表：每条 DELETE/UPDATE 以 data-modifying CTE 写入自身行数；样例与行情列出为 INFO。
-- ----------------------------------------------------------------------------

CREATE TABLE pg_temp.cleanup_report (
    ord       BIGSERIAL PRIMARY KEY,
    kind      TEXT NOT NULL,            -- DELETE | UPDATE | INFO
    step      TEXT NOT NULL,            -- 表名
    detail    TEXT NOT NULL,
    rows      BIGINT NOT NULL DEFAULT 0,
    samples   TEXT,
    guard_bad BIGINT NOT NULL DEFAULT 0 -- 删除集合里混入的平台内置资源行数（守卫）
);

-- ----------------------------------------------------------------------------
-- 目标集合：测试用户 + 真实用户名下的测试命名实体（排除平台内置资源）
-- ----------------------------------------------------------------------------

-- 1) 测试用户：邮箱本地部分开头锚定、大小写不敏感
CREATE TABLE pg_temp.target_users AS
SELECT id, email
FROM users
WHERE split_part(lower(email), '@', 1) ~ :'match_re';

-- 2) 目标策略：目标用户全部策略 ∪ 真实用户名下测试命名的策略（排除平台内置）
CREATE TABLE pg_temp.target_strategies AS
SELECT id, name
FROM strategies
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL
       AND is_platform IS NOT TRUE
       AND builtin_key IS NULL
       AND name ~* :'match_re');

CREATE TABLE pg_temp.target_accounts AS
SELECT id, name
FROM accounts
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL AND name ~* :'match_re');

CREATE TABLE pg_temp.target_books AS
SELECT id, name
FROM strategy_books
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL AND name ~* :'match_re');

CREATE TABLE pg_temp.target_conns AS
SELECT id, label
FROM exchange_connections
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   -- testnet / test-net / test_net / test net 开头是真实测试网连接的常见命名，不算测试连接
   -- （与账户页「测试连接」标识同口径：批量删除宁可漏删不可误删）
   OR (user_id IS NOT NULL AND label ~* :'match_re' AND label !~* '^test[-_ ]?net');

CREATE TABLE pg_temp.target_groups AS
SELECT id, name
FROM watchlist_groups
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL AND name ~* :'match_re');

CREATE TABLE pg_temp.target_artifacts AS
SELECT id, name
FROM chart_artifacts
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL
       AND is_platform IS NOT TRUE
       AND builtin_key IS NULL
       AND name ~* :'match_re');

CREATE TABLE pg_temp.target_indicators AS
SELECT id, name
FROM custom_indicators
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL
       AND is_platform IS NOT TRUE
       AND builtin_key IS NULL
       AND name ~* :'match_re');

CREATE TABLE pg_temp.target_categories AS
SELECT id, category_id, name
FROM categories
WHERE (scope = 'USER' AND owner_user_id IN (SELECT id FROM pg_temp.target_users))
   OR (scope = 'USER' AND owner_user_id IS NOT NULL AND name ~* :'match_re');

CREATE TABLE pg_temp.target_chats AS
SELECT id, title
FROM agent_chat_sessions
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL AND title ~* :'match_re');

CREATE TABLE pg_temp.target_alert_channels AS
SELECT id, name
FROM alert_channels
WHERE user_id IN (SELECT id FROM pg_temp.target_users)
   OR (user_id IS NOT NULL AND name ~* :'match_re');

-- 样例（每表最多 10 条，INFO 行不影响 TOTAL）
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'users', '测试用户样例（连同其全部数据）', 0,
       (SELECT string_agg(email, ' | ') FROM (SELECT email FROM pg_temp.target_users ORDER BY id LIMIT 10) t)
FROM pg_temp.target_users LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'strategies', '目标策略样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_strategies ORDER BY id LIMIT 10) t)
FROM pg_temp.target_strategies LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'accounts', '目标账户样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_accounts ORDER BY id LIMIT 10) t)
FROM pg_temp.target_accounts LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'strategy_books', '目标 Book 样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_books ORDER BY id LIMIT 10) t)
FROM pg_temp.target_books LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'exchange_connections', '目标交易所连接样例', 0,
       (SELECT string_agg(label, ' | ') FROM (SELECT label FROM pg_temp.target_conns ORDER BY id LIMIT 10) t)
FROM pg_temp.target_conns LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'chart_artifacts', '目标图表产物样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_artifacts ORDER BY id LIMIT 10) t)
FROM pg_temp.target_artifacts LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'custom_indicators', '目标自定义指标样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_indicators ORDER BY id LIMIT 10) t)
FROM pg_temp.target_indicators LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'watchlist_groups', '目标自选分组样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_groups ORDER BY id LIMIT 10) t)
FROM pg_temp.target_groups LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'agent_chat_sessions', '目标 Agent 会话样例', 0,
       (SELECT string_agg(title, ' | ') FROM (SELECT title FROM pg_temp.target_chats ORDER BY id LIMIT 10) t)
FROM pg_temp.target_chats LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'alert_channels', '目标提醒渠道样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_alert_channels ORDER BY id LIMIT 10) t)
FROM pg_temp.target_alert_channels LIMIT 1;
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'categories', '目标用户分类样例', 0,
       (SELECT string_agg(name, ' | ') FROM (SELECT name FROM pg_temp.target_categories ORDER BY id LIMIT 10) t)
FROM pg_temp.target_categories LIMIT 1;

-- ----------------------------------------------------------------------------
-- 阶段 A：目标策略（测试用户全部策略 + 真实用户名下测试命名策略）—— Java 级联顺序
-- ----------------------------------------------------------------------------

-- A1 回测绩效：backtest_results.job_id 无 ON DELETE，必须先于 backtest_jobs
WITH del AS (
    DELETE FROM backtest_results r
    USING backtest_jobs j
    WHERE r.job_id = j.id
      AND j.strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'backtest_results', '回测绩效快照（按目标策略的任务）', count(*) FROM del;

-- A2 订阅（Java 第 1 步；signals.subscription_id 自动置 NULL）
WITH del AS (
    DELETE FROM strategy_subscriptions
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_subscriptions', '策略订阅（Java delete 第 1 步）', count(*) FROM del;

-- A3 回测任务（Java 第 2 步；backtest_equity_points 库级 CASCADE 随之）
WITH del AS (
    DELETE FROM backtest_jobs
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'backtest_jobs', '回测任务（Java delete 第 2 步；权益曲线级联）', count(*) FROM del;

-- A4 组合成员（Java 第 3 步）
WITH del AS (
    DELETE FROM strategy_book_members
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_book_members', 'Book 成员（Java delete 第 3 步）', count(*) FROM del;

-- A5 阶梯事件（Java 第 4 步）
WITH del AS (
    DELETE FROM strategy_ladder_events
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_ladder_events', '阶梯迁移历史（Java delete 第 4 步）', count(*) FROM del;

-- A6 阶梯状态（Java 第 5 步；confirmed_by 对 users 为 SET NULL，不阻塞）
WITH del AS (
    DELETE FROM strategy_ladder_states
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_ladder_states', '阶梯当前状态（Java delete 第 5 步）', count(*) FROM del;

-- A7 信号（Java 第 6 步）
WITH del AS (
    DELETE FROM signals
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'signals', '策略信号（Java delete 第 6 步）', count(*) FROM del;

-- A8 版本（Java 第 7 步）
WITH del AS (
    DELETE FROM strategy_versions
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_versions', '策略版本（Java delete 第 7 步）', count(*) FROM del;

-- A9 订单解绑：strategy_id 是无外键软引用，置 NULL 保留交易记录
WITH upd AS (
    UPDATE orders
    SET strategy_id = NULL
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'orders', '订单解绑（strategy_id → NULL，订单行保留）', count(*) FROM upd;

-- A10 持仓解绑：同上
WITH upd AS (
    UPDATE positions
    SET strategy_id = NULL
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'positions', '持仓解绑（strategy_id → NULL，持仓行保留）', count(*) FROM upd;

-- A11 执行模式（strategy_id 库级 CASCADE，显式删以便统计）
WITH del AS (
    DELETE FROM execution_modes
    WHERE strategy_id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'execution_modes', '执行模式（按目标策略）', count(*) FROM del;

-- A12 策略主档（Java 最后一步；守卫捕获平台行）
WITH del AS (
    DELETE FROM strategies s
    WHERE s.id IN (SELECT id FROM pg_temp.target_strategies)
    RETURNING (s.is_platform IS TRUE OR s.builtin_key IS NOT NULL) AS bad
), agg AS (
    SELECT count(*) AS n, COALESCE(sum(CASE WHEN bad THEN 1 ELSE 0 END), 0) AS bad FROM del
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, guard_bad)
SELECT 'DELETE', 'strategies', '策略主档（Java delete 最后一步）', n, bad FROM agg;

-- ----------------------------------------------------------------------------
-- 阶段 B：测试命名的 Book / 交易所连接
-- ----------------------------------------------------------------------------

-- B1 目标 Book 的剩余成员（A4 只删了按策略命中的）
WITH del AS (
    DELETE FROM strategy_book_members
    WHERE book_id IN (SELECT id FROM pg_temp.target_books)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_book_members', 'Book 成员（按目标 Book）', count(*) FROM del;

-- B2 目标 Book 的融合信号（book_id FK 级联，显式删以便统计）
WITH del AS (
    DELETE FROM signals
    WHERE book_id IN (SELECT id FROM pg_temp.target_books)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'signals', '融合信号（按目标 Book）', count(*) FROM del;

-- B3 Book 主档
WITH del AS (
    DELETE FROM strategy_books
    WHERE id IN (SELECT id FROM pg_temp.target_books)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'strategy_books', '策略融合 Book', count(*) FROM del;

-- B4 订单解绑：目标连接被删前把 orders.connection_id（无级联 FK）置 NULL，保留交易记录
WITH upd AS (
    UPDATE orders
    SET connection_id = NULL
    WHERE connection_id IN (SELECT id FROM pg_temp.target_conns)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'orders', '订单解绑（connection_id → NULL，订单行保留）', count(*) FROM upd;

-- B4b 组合执行停用：删除连接时 connection_id 的 ON DELETE SET NULL 受 V17
-- chk_strategy_books_execution_live 约束（LIVE 执行必须带连接），先停用再删连接；
-- 与 Java 侧连接删除（先停用绑定组合执行）口径一致。目标 Book 已在 B3 删除，此处
-- 只会命中真实用户名下仍保留的组合。
WITH upd AS (
    UPDATE strategy_books
    SET execution_enabled = FALSE
    WHERE connection_id IN (SELECT id FROM pg_temp.target_conns)
      AND execution_enabled IS TRUE
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'strategy_books', '绑定被删连接的组合停用执行（execution_enabled → FALSE）', count(*) FROM upd;

-- B4c 真实用户名下仍保留的订阅：execution_json 指向被删连接的执行配置重置为 OFF
-- （目标用户的订阅已在阶段 A 删除，此处只会命中真实用户的订阅）
WITH upd AS (
    UPDATE strategy_subscriptions sub
    SET execution_json = '{"mode": "OFF"}'::jsonb
    WHERE sub.execution_json ->> 'connectionPublicId' IN (
              SELECT c.public_id::text
              FROM exchange_connections c
              WHERE c.id IN (SELECT id FROM pg_temp.target_conns))
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'strategy_subscriptions', '订阅执行配置重置（connectionPublicId 指向被删连接 → OFF）', count(*) FROM upd;

-- B4d 遗留 strategies.execution_json 的同类引用同样重置（守卫捕获平台行）
WITH upd AS (
    UPDATE strategies s
    SET execution_json = '{"mode": "OFF"}'::jsonb
    WHERE s.execution_json ->> 'connectionPublicId' IN (
              SELECT c.public_id::text
              FROM exchange_connections c
              WHERE c.id IN (SELECT id FROM pg_temp.target_conns))
    RETURNING (s.is_platform IS TRUE OR s.builtin_key IS NOT NULL) AS bad
), agg AS (
    SELECT count(*) AS n, COALESCE(sum(CASE WHEN bad THEN 1 ELSE 0 END), 0) AS bad FROM upd
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, guard_bad)
SELECT 'UPDATE', 'strategies', '遗留策略执行配置重置（connectionPublicId 指向被删连接 → OFF）', n, bad FROM agg;

-- B5 连接密文（CASCADE，显式删以便统计）
WITH del AS (
    DELETE FROM exchange_secrets
    WHERE connection_id IN (SELECT id FROM pg_temp.target_conns)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'exchange_secrets', '交易所连接密文', count(*) FROM del;

-- B6 连接主档
WITH del AS (
    DELETE FROM exchange_connections
    WHERE id IN (SELECT id FROM pg_temp.target_conns)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'exchange_connections', '交易所连接', count(*) FROM del;

-- ----------------------------------------------------------------------------
-- 阶段 C：目标账户子树（测试用户账户 ∪ 真实用户名下测试命名账户）—— 外键依赖顺序
-- ----------------------------------------------------------------------------

-- C1 成交记录：fills.order_id 无 ON DELETE，必须先于 orders
WITH del AS (
    DELETE FROM fills f
    USING orders o
    WHERE f.order_id = o.id
      AND o.account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'fills', '成交记录（目标账户的订单）', count(*) FROM del;

-- C2 风控快照
WITH del AS (
    DELETE FROM risk_snapshots
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'risk_snapshots', '风控快照（目标账户）', count(*) FROM del;

-- C3 订单（account_id 无 ON DELETE，必须显式删）
WITH del AS (
    DELETE FROM orders
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'orders', '订单（目标账户）', count(*) FROM del;

-- C4 持仓标签（positions 级联，显式删以便统计）
WITH del AS (
    DELETE FROM position_tags
    WHERE position_id IN (
        SELECT p.id FROM positions p
        WHERE p.account_id IN (SELECT id FROM pg_temp.target_accounts))
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'position_tags', '持仓分仓标签（目标账户）', count(*) FROM del;

-- C5 持仓
WITH del AS (
    DELETE FROM positions
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'positions', '持仓（目标账户）', count(*) FROM del;

-- C6 风控规则
WITH del AS (
    DELETE FROM risk_rules
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'risk_rules', '风控规则（目标账户）', count(*) FROM del;

-- C7 风控状态
WITH del AS (
    DELETE FROM risk_states
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'risk_states', '风控状态（目标账户）', count(*) FROM del;

-- C8 风控限额项：risk_limits.owner_id 是无外键软引用（ACCOUNT=账户 id / USER=用户 id）
WITH del AS (
    DELETE FROM risk_limit_items li
    USING risk_limits l
    WHERE li.limit_id = l.id
      AND ((l.scope = 'ACCOUNT' AND l.owner_id IN (SELECT id FROM pg_temp.target_accounts))
        OR (l.scope = 'USER' AND l.owner_id IN (SELECT id FROM pg_temp.target_users)))
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'risk_limit_items', '风控限额项（目标账户/用户，软引用）', count(*) FROM del;

-- C9 风控限额
WITH del AS (
    DELETE FROM risk_limits l
    WHERE (l.scope = 'ACCOUNT' AND l.owner_id IN (SELECT id FROM pg_temp.target_accounts))
       OR (l.scope = 'USER' AND l.owner_id IN (SELECT id FROM pg_temp.target_users))
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'risk_limits', '风控限额（目标账户/用户，软引用）', count(*) FROM del;

-- C10 分仓配置
WITH del AS (
    DELETE FROM position_allocations
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'position_allocations', '分仓配置（目标账户）', count(*) FROM del;

-- C11 执行模式（按目标账户）
WITH del AS (
    DELETE FROM execution_modes
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'execution_modes', '执行模式（按目标账户）', count(*) FROM del;

-- C12 执行审计
WITH del AS (
    DELETE FROM execution_audits
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'execution_audits', '执行审计（目标账户）', count(*) FROM del;

-- C13 仓位计划（user/account 均 CASCADE，显式删以便统计）
WITH del AS (
    DELETE FROM position_plans
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'position_plans', '仓位计划（目标账户）', count(*) FROM del;

-- C13b 组合执行停用（目标账户）：删除账户时 account_id 的 ON DELETE SET NULL 受
-- V17 chk_strategy_books_execution_account 约束（执行启用必须带账户），先停用再删账户
WITH upd AS (
    UPDATE strategy_books
    SET execution_enabled = FALSE
    WHERE account_id IN (SELECT id FROM pg_temp.target_accounts)
      AND execution_enabled IS TRUE
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'strategy_books', '绑定目标账户的组合停用执行（execution_enabled → FALSE）', count(*) FROM upd;

-- C13c 真实用户名下仍保留的订阅：execution_json 指向被删账户的执行配置重置为 OFF
-- （accountPublicId 是无外键软引用，必须在 C14 删账户前重置；目标用户的订阅已在
-- 阶段 A 删除，此处只会命中真实用户的订阅）
WITH upd AS (
    UPDATE strategy_subscriptions sub
    SET execution_json = '{"mode": "OFF"}'::jsonb
    WHERE sub.execution_json ->> 'accountPublicId' IN (
              SELECT a.public_id::text
              FROM accounts a
              WHERE a.id IN (SELECT id FROM pg_temp.target_accounts))
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'UPDATE', 'strategy_subscriptions', '订阅执行配置重置（accountPublicId 指向被删账户 → OFF）', count(*) FROM upd;

-- C13d 遗留 strategies.execution_json 的同类引用同样重置（守卫捕获平台行）
WITH upd AS (
    UPDATE strategies s
    SET execution_json = '{"mode": "OFF"}'::jsonb
    WHERE s.execution_json ->> 'accountPublicId' IN (
              SELECT a.public_id::text
              FROM accounts a
              WHERE a.id IN (SELECT id FROM pg_temp.target_accounts))
    RETURNING (s.is_platform IS TRUE OR s.builtin_key IS NOT NULL) AS bad
), agg AS (
    SELECT count(*) AS n, COALESCE(sum(CASE WHEN bad THEN 1 ELSE 0 END), 0) AS bad FROM upd
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, guard_bad)
SELECT 'UPDATE', 'strategies', '遗留策略执行配置重置（accountPublicId 指向被删账户 → OFF）', n, bad FROM agg;

-- C14 账户主档
WITH del AS (
    DELETE FROM accounts
    WHERE id IN (SELECT id FROM pg_temp.target_accounts)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'accounts', '交易账户（模拟/LIVE）', count(*) FROM del;

-- ----------------------------------------------------------------------------
-- 阶段 D：目标用户其余数据（全部无级联 FK 的表先于 users 删除）
-- ----------------------------------------------------------------------------

-- D1 自选成员（分组级联，显式删以便统计）
WITH del AS (
    DELETE FROM watchlist_items
    WHERE group_id IN (SELECT id FROM pg_temp.target_groups)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'watchlist_items', '自选成员（目标分组）', count(*) FROM del;

-- D2 自选分组
WITH del AS (
    DELETE FROM watchlist_groups
    WHERE id IN (SELECT id FROM pg_temp.target_groups)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'watchlist_groups', '自选分组', count(*) FROM del;

-- D3 Agent 消息（会话级联，显式删以便统计）
WITH del AS (
    DELETE FROM agent_chat_messages
    WHERE session_id IN (SELECT id FROM pg_temp.target_chats)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'agent_chat_messages', 'Agent 会话消息', count(*) FROM del;

-- D4 Agent 会话
WITH del AS (
    DELETE FROM agent_chat_sessions
    WHERE id IN (SELECT id FROM pg_temp.target_chats)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'agent_chat_sessions', 'Agent 会话', count(*) FROM del;

-- D5 Agent 设置（PK=用户，库级 CASCADE，显式删以便统计）
WITH del AS (
    DELETE FROM user_agent_settings
    WHERE user_id IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'user_agent_settings', 'Agent 账号设置', count(*) FROM del;

-- D6 指标重算任务：requested_by 无 ON DELETE
WITH del AS (
    DELETE FROM indicator_recompute_jobs
    WHERE requested_by IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'indicator_recompute_jobs', '指标重算任务（requested_by）', count(*) FROM del;

-- D7 图表产物（守卫捕获平台行）
WITH del AS (
    DELETE FROM chart_artifacts c
    WHERE c.id IN (SELECT id FROM pg_temp.target_artifacts)
    RETURNING (c.is_platform IS TRUE OR c.builtin_key IS NOT NULL) AS bad
), agg AS (
    SELECT count(*) AS n, COALESCE(sum(CASE WHEN bad THEN 1 ELSE 0 END), 0) AS bad FROM del
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, guard_bad)
SELECT 'DELETE', 'chart_artifacts', '图表编译产物', n, bad FROM agg;

-- D8 自定义指标（守卫捕获平台行）
WITH del AS (
    DELETE FROM custom_indicators ci
    WHERE ci.id IN (SELECT id FROM pg_temp.target_indicators)
    RETURNING (ci.is_platform IS TRUE OR ci.builtin_key IS NOT NULL) AS bad
), agg AS (
    SELECT count(*) AS n, COALESCE(sum(CASE WHEN bad THEN 1 ELSE 0 END), 0) AS bad FROM del
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, guard_bad)
SELECT 'DELETE', 'custom_indicators', '自定义指标', n, bad FROM agg;

-- D9 提醒渠道
WITH del AS (
    DELETE FROM alert_channels
    WHERE id IN (SELECT id FROM pg_temp.target_alert_channels)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'alert_channels', '提醒渠道', count(*) FROM del;

-- D10 提醒规则（目标用户全部；真实用户的规则不删，channel_public_ids 悬空 id 保留）
WITH del AS (
    DELETE FROM alert_rules
    WHERE user_id IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'alert_rules', '提醒规则（目标用户）', count(*) FROM del;

-- D11 提醒事件（目标用户全部）
WITH del AS (
    DELETE FROM alert_events
    WHERE user_id IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'alert_events', '提醒事件（目标用户）', count(*) FROM del;

-- D12 分类成员（分类级联，显式删以便统计）
WITH del AS (
    DELETE FROM instrument_categories
    WHERE category_id IN (SELECT category_id FROM pg_temp.target_categories)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'instrument_categories', '分类成员（目标用户分类）', count(*) FROM del;

-- D13 用户分类（owner_user_id 无 ON DELETE）
WITH del AS (
    DELETE FROM categories
    WHERE id IN (SELECT id FROM pg_temp.target_categories)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'categories', '用户自建分类', count(*) FROM del;

-- D14 登录会话：user_id 无 ON DELETE
WITH del AS (
    DELETE FROM refresh_sessions
    WHERE user_id IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'refresh_sessions', '登录刷新会话', count(*) FROM del;

-- D15 用户主档（最后；若上面有遗漏的引用行，这一步会 FK 报错并整体回滚）
WITH del AS (
    DELETE FROM users
    WHERE id IN (SELECT id FROM pg_temp.target_users)
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'users', '测试用户', count(*) FROM del;

-- ----------------------------------------------------------------------------
-- 阶段 E：E2E 行情（仅 --marketdata 时删除；默认只列出）
-- ----------------------------------------------------------------------------

\if :marketdata
WITH del AS (
    DELETE FROM indicator_series i
    USING instruments m
    WHERE i.instrument_id = m.instrument_id
      AND m.symbol ~* :'e2e_sym_re'
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'indicator_series', '指标缓存（E2E 标的）', count(*) FROM del;

WITH del AS (
    DELETE FROM candles c
    USING instruments m
    WHERE c.instrument_id = m.instrument_id
      AND m.symbol ~* :'e2e_sym_re'
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'candles', 'K 线（E2E 标的）', count(*) FROM del;

WITH del AS (
    DELETE FROM instruments
    WHERE symbol ~* :'e2e_sym_re'
    RETURNING 1
)
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows)
SELECT 'DELETE', 'instruments', 'E2E 标的主数据', count(*) FROM del;
\else
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'instruments', 'E2E 行情标的（仅列出；加 --marketdata 才删除）', count(*),
       (SELECT string_agg(x, ' | ') FROM (
           SELECT instrument_id AS x FROM instruments WHERE symbol ~* :'e2e_sym_re' ORDER BY id LIMIT 10) t)
FROM instruments WHERE symbol ~* :'e2e_sym_re';
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'candles', 'E2E 标的 K 线（仅列出）', count(*), NULL
FROM candles c JOIN instruments m ON c.instrument_id = m.instrument_id
WHERE m.symbol ~* :'e2e_sym_re';
INSERT INTO pg_temp.cleanup_report (kind, step, detail, rows, samples)
SELECT 'INFO', 'indicator_series', 'E2E 标的指标缓存（仅列出）', count(*), NULL
FROM indicator_series i JOIN instruments m ON i.instrument_id = m.instrument_id
WHERE m.symbol ~* :'e2e_sym_re';
\endif

-- ----------------------------------------------------------------------------
-- 报告输出 → 平台资源守卫 → 提交/回滚
-- ----------------------------------------------------------------------------

\pset tuples_only on
\pset format unaligned
SELECT 'CLEANUP_MODE|' || CASE WHEN :'apply' = '1' THEN 'APPLY' ELSE 'DRY-RUN' END;
SELECT 'TOTAL_ROWS|' || COALESCE(sum(rows) FILTER (WHERE kind IN ('DELETE', 'UPDATE')), 0)
FROM pg_temp.cleanup_report;
\pset format aligned
\pset tuples_only off

\echo
\echo '==== 清理报告（DELETE/UPDATE 行数 = 将实际删除/更新的行数；dry-run 时全部回滚） ===='
SELECT kind, step, detail, rows, COALESCE(samples, '-') AS samples
FROM pg_temp.cleanup_report
ORDER BY ord;

-- 平台内置资源守卫：任何一行混入即报错回滚（配合每条 DELETE 里的显式排除条件）
DO $$
DECLARE bad BIGINT;
BEGIN
    SELECT COALESCE(sum(guard_bad), 0) INTO bad FROM pg_temp.cleanup_report;
    IF bad <> 0 THEN
        RAISE EXCEPTION '平台内置资源守卫触发：% 行 is_platform=TRUE / builtin_key 非空的行进入了删除集合，整体回滚', bad;
    END IF;
END
$$;

SELECT CASE WHEN :'apply' = '1' THEN 'COMMIT' ELSE 'ROLLBACK' END AS txn_outcome
\gexec
