-- PAPER execution engine DB role. NOT run by Flyway.
-- Requires CREATEROLE. Default password: tradepulse_executor
--
-- Signal-driven execution (p3-paper-signal) will need SELECT on signals, strategies
-- plus INSERT on orders. Concrete GRANTs are deferred to Task 3 with ops runbook.

\if :{?executor_password}
\else
\set executor_password 'tradepulse_executor'
\endif

SELECT format(
  'CREATE ROLE runtime_executor LOGIN PASSWORD %L',
  :'executor_password'
)
WHERE NOT EXISTS (
  SELECT 1 FROM pg_roles WHERE rolname = 'runtime_executor'
)\gexec

GRANT CONNECT ON DATABASE tradepulse TO runtime_executor;
GRANT USAGE ON SCHEMA public TO runtime_executor;
GRANT SELECT ON TABLE instruments, candles TO runtime_executor;
GRANT SELECT, UPDATE ON TABLE accounts, positions, orders TO runtime_executor;
GRANT SELECT, INSERT ON TABLE fills TO runtime_executor;
GRANT INSERT, UPDATE ON TABLE positions TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE accounts_id_seq, positions_id_seq, orders_id_seq, fills_id_seq TO runtime_executor;
