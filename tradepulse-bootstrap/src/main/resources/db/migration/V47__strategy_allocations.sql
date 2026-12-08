-- 策略资金桶（账户 → 策略资金 → 订阅/执行）
-- 设计：docs/superpowers/specs/2026-12-08-strategy-capital-allocation-design.md
CREATE TABLE strategy_allocations (
    id BIGSERIAL PRIMARY KEY,
    public_id UUID NOT NULL UNIQUE,
    user_id BIGINT NOT NULL,
    account_id BIGINT NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    strategy_id BIGINT NOT NULL REFERENCES strategies (id) ON DELETE CASCADE,
    allocated_amount NUMERIC(36, 18) NOT NULL CHECK (allocated_amount >= 0),
    risk_pct NUMERIC(10, 4),
    max_position_notional NUMERIC(36, 18),
    status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    origin VARCHAR(16) NOT NULL DEFAULT 'MANUAL',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_strategy_allocation UNIQUE (account_id, strategy_id)
);

CREATE INDEX ix_strategy_allocations_user ON strategy_allocations (user_id);

ALTER TABLE orders
    ADD COLUMN allocation_id BIGINT REFERENCES strategy_allocations (id);
ALTER TABLE position_plans
    ADD COLUMN allocation_id BIGINT REFERENCES strategy_allocations (id);
ALTER TABLE positions
    ADD COLUMN allocation_id BIGINT REFERENCES strategy_allocations (id);

CREATE INDEX ix_orders_allocation ON orders (allocation_id);
CREATE INDEX ix_position_plans_allocation ON position_plans (allocation_id);
CREATE INDEX ix_positions_allocation ON positions (allocation_id);

-- 存量数据：为出现过的 (account, strategy) 建默认桶，并回填历史记录
INSERT INTO strategy_allocations (public_id, user_id, account_id, strategy_id, allocated_amount, origin, status)
SELECT gen_random_uuid(), a.user_id, src.account_id, src.strategy_id, a.cash, 'DEFAULT', 'ACTIVE'
FROM (
    SELECT DISTINCT account_id, strategy_id FROM orders WHERE strategy_id IS NOT NULL
    UNION
    SELECT DISTINCT account_id, strategy_id FROM position_plans WHERE strategy_id IS NOT NULL
    UNION
    SELECT DISTINCT account_id, strategy_id FROM positions WHERE strategy_id IS NOT NULL
) src
JOIN accounts a ON a.id = src.account_id
ON CONFLICT (account_id, strategy_id) DO NOTHING;

UPDATE orders o
SET allocation_id = sa.id
FROM strategy_allocations sa
WHERE o.allocation_id IS NULL
  AND sa.account_id = o.account_id
  AND sa.strategy_id = o.strategy_id;

UPDATE position_plans p
SET allocation_id = sa.id
FROM strategy_allocations sa
WHERE p.allocation_id IS NULL
  AND sa.account_id = p.account_id
  AND sa.strategy_id = p.strategy_id;

UPDATE positions pos
SET allocation_id = sa.id
FROM strategy_allocations sa
WHERE pos.allocation_id IS NULL
  AND sa.account_id = pos.account_id
  AND sa.strategy_id = pos.strategy_id;
