-- Strategy runner sandbox DB role (P2). NOT run by Flyway.
--
-- Must be executed by a PostgreSQL role with CREATEROLE (e.g. superuser), OR
-- pre-create runtime_sandbox manually then run only the GRANT section below as
-- the table owner (tradepulse) or another role with GRANT OPTION.
--
-- Password: default local dev value `tradepulse_sandbox`; production should set
-- TRADEPULSE_SANDBOX_PASSWORD before running (replace :sandbox_password below).

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox') THEN
    CREATE ROLE runtime_sandbox LOGIN PASSWORD 'tradepulse_sandbox';
  END IF;
END $$;

-- GRANT CONNECT 须硬编码库名（PG 不接受 CURRENT_DATABASE() 作为 DATABASE 标识符）
GRANT CONNECT ON DATABASE tradepulse TO runtime_sandbox;
GRANT USAGE ON SCHEMA public TO runtime_sandbox;
GRANT SELECT ON TABLE candles, instruments, strategies, strategy_versions TO runtime_sandbox;
GRANT UPDATE ON TABLE strategies TO runtime_sandbox;
GRANT INSERT ON TABLE signals TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_sandbox;
