-- LIVE risk rules (per account). NULL numeric fields = no limit for that field.
CREATE TABLE risk_rules (
    id                              BIGSERIAL PRIMARY KEY,
    account_id                      BIGINT       NOT NULL UNIQUE REFERENCES accounts(id) ON DELETE CASCADE,
    max_order_value                 NUMERIC(36, 18),
    max_position_value_per_instrument NUMERIC(36, 18),
    max_total_position_value        NUMERIC(36, 18),
    max_orders_per_minute           INT          NOT NULL DEFAULT 10,
    updated_at                      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE risk_rules IS '执行器风控规则（每账户一行；NULL 字段表示不限制）';

-- Seed defaults for existing accounts (conservative order notional + rate).
INSERT INTO risk_rules (account_id, max_order_value, max_orders_per_minute, updated_at)
SELECT a.id, 10000, 10, NOW()
FROM accounts a
ON CONFLICT (account_id) DO NOTHING;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'runtime_executor') THEN
    EXECUTE 'GRANT SELECT ON TABLE risk_rules TO runtime_executor';
  END IF;
END $$;
