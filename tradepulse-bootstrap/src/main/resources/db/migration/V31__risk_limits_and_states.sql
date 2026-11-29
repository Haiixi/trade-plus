-- 风控限额、熔断状态与快照（设计 §6 / §10，M2）

CREATE TABLE risk_limits (
    id         BIGSERIAL PRIMARY KEY,
    scope      VARCHAR(16) NOT NULL,
    owner_id   BIGINT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_risk_limits_scope CHECK (scope IN ('SYSTEM', 'USER', 'ACCOUNT')),
    CONSTRAINT ck_risk_limits_owner CHECK (
        (scope = 'SYSTEM' AND owner_id IS NULL) OR (scope <> 'SYSTEM' AND owner_id IS NOT NULL)
    ),
    CONSTRAINT uq_risk_limits_scope_owner UNIQUE (scope, owner_id)
);

COMMENT ON TABLE risk_limits IS '风控限额覆盖：SYSTEM 默认 / USER 用户 / ACCOUNT 账户，生效优先级 账户 > 用户 > 系统（设计 §6）';

CREATE TABLE risk_limit_items (
    id         BIGSERIAL PRIMARY KEY,
    limit_id   BIGINT        NOT NULL REFERENCES risk_limits(id) ON DELETE CASCADE,
    limit_key  VARCHAR(64)   NOT NULL,
    low_value  NUMERIC(18, 6) NOT NULL,
    medium_value NUMERIC(18, 6) NOT NULL,
    high_value NUMERIC(18, 6) NOT NULL,
    action     VARCHAR(24)   NOT NULL DEFAULT 'REJECT',
    CONSTRAINT uq_risk_limit_items_key UNIQUE (limit_id, limit_key)
);

COMMENT ON TABLE risk_limit_items IS '限额项：每个键在低/中/高三档的阈值与超限动作';

CREATE TABLE risk_states (
    account_id         BIGINT PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    kill_triggered_at  TIMESTAMPTZ,
    kill_reason        VARCHAR(500),
    cooldown_until     TIMESTAMPTZ,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE risk_states IS '账户级风控状态：熔断开关与冷静期（设计 §6）';

CREATE TABLE risk_snapshots (
    id                BIGSERIAL PRIMARY KEY,
    account_id        BIGINT        NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    order_id          BIGINT,
    position_id       BIGINT,
    equity            NUMERIC(36, 18) NOT NULL,
    margin_usage_pct  NUMERIC(9, 4),
    exposure_multiple NUMERIC(18, 6),
    risk_pct          NUMERIC(9, 4),
    risk_tier         VARCHAR(16),
    zone_public_id    UUID,
    payload           JSONB         NOT NULL,
    created_at        TIMESTAMPTZ   NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE risk_snapshots IS '风控快照：每次预检/下单记录当时的权益、占用、敞口与等级，供复盘归因（设计 §6）';

CREATE INDEX idx_risk_snapshots_account_created ON risk_snapshots (account_id, created_at DESC);
CREATE INDEX idx_risk_snapshots_order ON risk_snapshots (order_id);
