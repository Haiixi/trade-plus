-- 仓位分仓配置与仓位账本标签（设计 §10，M1.5）
-- 一张账户一行配置；标签一笔持仓一行，用于按层归因与锁仓判定。

CREATE TABLE position_allocations (
    id             BIGSERIAL PRIMARY KEY,
    account_id     BIGINT        NOT NULL UNIQUE REFERENCES accounts(id) ON DELETE CASCADE,
    core_pct       NUMERIC(5, 2) NOT NULL DEFAULT 60.00,
    satellite_pct  NUMERIC(5, 2) NOT NULL DEFAULT 30.00,
    reserve_pct    NUMERIC(5, 2) NOT NULL DEFAULT 10.00,
    leverage       INT           NOT NULL DEFAULT 2,
    risk_tier      VARCHAR(16)   NOT NULL DEFAULT 'MEDIUM',
    updated_at     TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_alloc_pct_sum CHECK (core_pct + satellite_pct + reserve_pct = 100),
    CONSTRAINT ck_alloc_core_min CHECK (core_pct >= 50),
    CONSTRAINT ck_alloc_satellite_max CHECK (satellite_pct <= 40),
    CONSTRAINT ck_alloc_leverage CHECK (leverage BETWEEN 1 AND 10),
    CONSTRAINT ck_alloc_tier CHECK (risk_tier IN ('LOW', 'MEDIUM', 'HIGH'))
);

COMMENT ON TABLE position_allocations IS '账户级分仓配置：底仓/卫星/储备比例与杠杆、风险等级（设计 §5.3）';
COMMENT ON COLUMN position_allocations.core_pct IS '底仓占比（%），硬约束 >= 50';
COMMENT ON COLUMN position_allocations.satellite_pct IS '卫星占比（%），硬约束 <= 40';

CREATE TABLE position_tags (
    id               BIGSERIAL PRIMARY KEY,
    position_id      BIGINT        NOT NULL UNIQUE REFERENCES positions(id) ON DELETE CASCADE,
    layer            VARCHAR(16)   NOT NULL,
    strategy_role    VARCHAR(16),
    period           VARCHAR(16),
    zone_public_id   UUID,
    permission_state VARCHAR(32),
    risk_amount      NUMERIC(36, 18),
    risk_pct         NUMERIC(9, 4),
    created_at       TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_tag_layer CHECK (layer IN ('CORE', 'SATELLITE', 'RESERVE', 'UNCLASSIFIED'))
);

COMMENT ON TABLE position_tags IS '持仓分仓标签：按层统计与复盘归因（设计 §4.3/§5.3）';
COMMENT ON COLUMN position_tags.layer IS 'CORE 底仓 / SATELLITE 卫星 / RESERVE 储备 / UNCLASSIFIED 未分类（只计入总量）';
COMMENT ON COLUMN position_tags.risk_amount IS '建仓时声明的风险预算（金额）';

CREATE INDEX idx_position_tags_layer ON position_tags (layer);

CREATE TABLE position_plans (
    id                BIGSERIAL PRIMARY KEY,
    public_id         UUID          NOT NULL UNIQUE,
    user_id           BIGINT        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    account_id        BIGINT        NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    instrument_id     VARCHAR(64)   NOT NULL,
    stop_mode         VARCHAR(16)   NOT NULL,
    stop_trigger_mode VARCHAR(24),
    zone_public_id    UUID,
    input             JSONB         NOT NULL,
    computed          JSONB         NOT NULL,
    verdict           JSONB         NOT NULL,
    status            VARCHAR(16)   NOT NULL,
    order_token       VARCHAR(64),
    note              VARCHAR(500),
    expires_at        TIMESTAMPTZ,
    created_at        TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_plan_mode CHECK (stop_mode IN ('PRICE', 'ZONE', 'WITH_STOP', 'NO_STOP')),
    CONSTRAINT ck_plan_trigger CHECK (stop_trigger_mode IS NULL OR stop_trigger_mode IN ('FULL_CLOSE', 'HALF_CLOSE', 'TRAIL_TO_BREAKEVEN')),
    CONSTRAINT ck_plan_status CHECK (status IN ('DRAFT', 'APPROVED', 'EXECUTED', 'EXPIRED', 'REJECTED'))
);

COMMENT ON TABLE position_plans IS '仓位计划：计算快照 + 审批/执行状态（设计 API §1）';
COMMENT ON COLUMN position_plans.input IS '计算输入快照（含权益、杠杆、区域、周期档、风险等级）';
COMMENT ON COLUMN position_plans.computed IS '计算结果快照（手数、名义、保证金、敞口、R:R）';
COMMENT ON COLUMN position_plans.verdict IS '校验明细与建议';
COMMENT ON COLUMN position_plans.order_token IS '预检签发的下单令牌（一次有效，5 分钟）';

CREATE INDEX idx_position_plans_user_created ON position_plans (user_id, created_at DESC);
CREATE INDEX idx_position_plans_account ON position_plans (account_id, created_at DESC);
CREATE INDEX idx_position_plans_status ON position_plans (status);
