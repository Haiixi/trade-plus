-- PAPER execution engine DB role. NOT run by Flyway.
-- Requires CREATEROLE. Default password: tradepulse_executor
--
-- Signal-driven PAPER (p3-paper-signal Task 3): SELECT signals/strategies/accounts;
-- INSERT orders (claim path still needs SELECT+UPDATE on orders).
-- StrategyBook fusion (P4): SELECT strategy_books/members; INSERT signals.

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
GRANT SELECT ON TABLE signals, strategies, strategy_subscriptions, accounts TO runtime_executor;
GRANT SELECT ON TABLE strategy_books, strategy_book_members TO runtime_executor;
-- V17 execution_* / account_id / connection_id are on strategy_books (same GRANT).
GRANT INSERT ON TABLE signals TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_executor;
GRANT SELECT ON TABLE exchange_connections, exchange_secrets TO runtime_executor;
GRANT SELECT ON TABLE risk_rules TO runtime_executor;
GRANT SELECT, UPDATE ON TABLE accounts, positions, orders TO runtime_executor;
GRANT INSERT ON TABLE orders TO runtime_executor;
GRANT SELECT, INSERT ON TABLE fills TO runtime_executor;
GRANT INSERT, UPDATE ON TABLE positions TO runtime_executor;
-- The engine deletes the share row when a position is fully closed or liquidated.
GRANT DELETE ON TABLE positions TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE accounts_id_seq, positions_id_seq, orders_id_seq, fills_id_seq TO runtime_executor;

-- R20 real execution engine:
-- trade_tasks: read execution_channel / execution_connection_id for routing and D3 ownership.
GRANT SELECT ON TABLE trade_tasks TO runtime_executor;
-- order_submit_intents: single-statement transition + row lock (SELECT ... FOR UPDATE,
-- UPDATE ... WHERE id = ? AND state = 'PENDING') before calling Deepcoin.
GRANT SELECT, UPDATE ON TABLE order_submit_intents TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE order_submit_intents_id_seq TO runtime_executor;
-- risk_states: account-level kill switch / cooldown read for submission decisions.
GRANT SELECT ON TABLE risk_states TO runtime_executor;
-- strategy_allocations: F-34 bucket-level serialization; Python locks the bucket row with
-- SELECT ... FOR UPDATE before booking a REAL fill, which requires SELECT + UPDATE privileges.
-- 仅用于资金桶桶级串行化，不授予其他门禁表权限。
GRANT SELECT, UPDATE ON TABLE strategy_allocations TO runtime_executor;
