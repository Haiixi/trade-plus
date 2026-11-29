-- Strategy runner sandbox DB role (P2). NOT run by Flyway.
--
-- Run after Flyway V7, before starting the strategy runner (requires CREATEROLE):
--
--   psql -h <host> -U postgres -d tradepulse \
--     -v sandbox_password='your_secret' \
--     -f tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql
--
-- Omit -v for local dev default password tradepulse_sandbox.
--
-- Idempotent: skips CREATE ROLE if runtime_sandbox already exists.
-- GRANTs are safe to re-run.

\if :{?sandbox_password}
\else
\set sandbox_password 'tradepulse_sandbox'
\endif

SELECT format(
  'CREATE ROLE runtime_sandbox LOGIN PASSWORD %L',
  :'sandbox_password'
)
WHERE NOT EXISTS (
  SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox'
)\gexec

-- CONNECT must name the database actually being configured; a hardcoded name
-- fails on custom deployments (exit 3) before the remaining grants run.
SELECT format('GRANT CONNECT ON DATABASE %I TO runtime_sandbox', current_database()) \gexec
GRANT USAGE ON SCHEMA public TO runtime_sandbox;
GRANT SELECT ON TABLE candles, instruments, strategies, strategy_versions, strategy_subscriptions, custom_indicators TO runtime_sandbox;
-- UPDATE strategies: runner may only touch error_count, status=ERROR, last_error, updated_at
-- (enforced in application code; P2 uses table-level GRANT, not column grants)
-- No GRANT on users, watchlist, or other tables — sandbox isolation by omission
GRANT UPDATE ON TABLE strategies TO runtime_sandbox;
-- ON CONFLICT needs the conflict-key columns only; payload must stay unreadable.
REVOKE SELECT ON TABLE signals FROM runtime_sandbox;
GRANT SELECT (strategy_id, instrument_id, interval, bar_time) ON TABLE signals TO runtime_sandbox;
GRANT INSERT ON TABLE signals TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_sandbox;
