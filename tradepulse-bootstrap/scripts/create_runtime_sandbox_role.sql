-- Strategy runner sandbox DB role (P2). NOT run by Flyway.
--
-- Run after Flyway V7, before starting the strategy runner (requires CREATEROLE):
--
--   psql -h <host> -U postgres -d tradepulse \
--     -v sandbox_password='your_secret' \
--     -v db_name='tradepulse' \
--     -f tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql
--
-- Omit -v for local dev defaults (password tradepulse_sandbox, db_name tradepulse).
-- 隔离库环境用 -v db_name=<库名> 指定 CONNECT 目标库。
--
-- Idempotent: skips CREATE ROLE if runtime_sandbox already exists.
-- GRANTs are safe to re-run.

\if :{?sandbox_password}
\else
\set sandbox_password 'tradepulse_sandbox'
\endif

\if :{?db_name}
\else
\set db_name 'tradepulse'
\endif

SELECT format(
  'CREATE ROLE runtime_sandbox LOGIN PASSWORD %L',
  :'sandbox_password'
)
WHERE NOT EXISTS (
  SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox'
)\gexec

-- GRANT CONNECT 目标库名用 psql 变量 :"db_name"（默认 tradepulse），
-- 便于在非默认库名的隔离环境复用本脚本。
GRANT CONNECT ON DATABASE :"db_name" TO runtime_sandbox;
GRANT USAGE ON SCHEMA public TO runtime_sandbox;
GRANT SELECT ON TABLE candles, instruments, strategies, strategy_versions, strategy_subscriptions TO runtime_sandbox;
-- custom_indicators: ctx["indicator"] 读取属主 ACTIVE 指标源
GRANT SELECT ON TABLE custom_indicators TO runtime_sandbox;
-- UPDATE strategies: runner may only touch error_count, status=ERROR, last_error, updated_at
-- (enforced in application code; P2 uses table-level GRANT, not column grants)
-- No GRANT on users, watchlist, or other tables — sandbox isolation by omission
GRANT UPDATE ON TABLE strategies TO runtime_sandbox;
-- signals: INSERT ... ON CONFLICT DO NOTHING 的冲突判定只需冲突键列的读权，
-- 因此只授列级 SELECT（strategy_id, instrument_id, interval, bar_time），
-- 信号正文 payload 等其余列对 runner 不可读。先 REVOKE 收回旧版本可能已授予的整表读权
-- （首次安装时为空操作），保持脚本幂等且最小权限。
REVOKE SELECT ON TABLE signals FROM runtime_sandbox;
GRANT SELECT (strategy_id, instrument_id, interval, bar_time), INSERT ON TABLE signals TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_sandbox;
-- zones: 区域快照 upsert/过期 + insert_signals 关联 zone_id 子查询需要 SELECT
GRANT SELECT, INSERT, UPDATE ON TABLE zones TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE zones_id_seq TO runtime_sandbox;
-- execution_task_cursors: runner 只把「最新一根已有结论的 K 线」进度写入
-- strategy_runner:<标的>:<周期> 行（last_id = 该 K 线开盘时间 epoch 秒），
-- 供交易运行诊断区分「无触发」与「尚未处理」。
GRANT SELECT, INSERT, UPDATE ON TABLE execution_task_cursors TO runtime_sandbox;
-- strategy_evaluations: runner 记录按策略的最近一次评估事实（成功或报错），
-- 供交易运行诊断区分「已评估」与「尚未评估」；ON CONFLICT 判定需要 SELECT。
GRANT SELECT, INSERT, UPDATE ON TABLE strategy_evaluations TO runtime_sandbox;
