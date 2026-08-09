-- Backtest worker DB role (P3). NOT run by Flyway.
--
-- Run after Flyway V8 (requires CREATEROLE):
--
--   psql -h <host> -U postgres -d tradepulse \
--     -v backtest_password='your_secret' \
--     -f tradepulse-bootstrap/scripts/create_runtime_backtest_role.sql
--
-- Omit -v for local default password tradepulse_backtest.
-- Idempotent: skips CREATE ROLE if runtime_backtest already exists.

\if :{?backtest_password}
\else
\set backtest_password 'tradepulse_backtest'
\endif

SELECT format(
  'CREATE ROLE runtime_backtest LOGIN PASSWORD %L',
  :'backtest_password'
)
WHERE NOT EXISTS (
  SELECT 1 FROM pg_roles WHERE rolname = 'runtime_backtest'
)\gexec

GRANT CONNECT ON DATABASE tradepulse TO runtime_backtest;
GRANT USAGE ON SCHEMA public TO runtime_backtest;
GRANT SELECT ON TABLE candles, instruments, strategies, strategy_versions TO runtime_backtest;
GRANT SELECT, UPDATE ON TABLE backtest_jobs TO runtime_backtest;
GRANT SELECT, INSERT, UPDATE ON TABLE backtest_results TO runtime_backtest;
GRANT SELECT, INSERT ON TABLE backtest_equity_points TO runtime_backtest;
GRANT USAGE, SELECT ON SEQUENCE backtest_jobs_id_seq TO runtime_backtest;
GRANT USAGE, SELECT ON SEQUENCE backtest_results_id_seq TO runtime_backtest;
GRANT USAGE, SELECT ON SEQUENCE backtest_equity_points_id_seq TO runtime_backtest;
