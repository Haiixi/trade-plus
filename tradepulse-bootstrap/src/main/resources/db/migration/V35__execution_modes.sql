-- 执行模式与自动执行配置（设计 §9，M4）

CREATE TABLE execution_modes (
    id                       BIGSERIAL PRIMARY KEY,
    account_id               BIGINT       NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    strategy_id              BIGINT       REFERENCES strategies(id) ON DELETE CASCADE,
    instrument_id            VARCHAR(64),
    mode                     VARCHAR(24)  NOT NULL DEFAULT 'MANUAL',
    max_notional_per_order   NUMERIC(36, 18),
    max_auto_orders_per_day  INT          NOT NULL DEFAULT 3,
    acknowledged_risk        BOOLEAN      NOT NULL DEFAULT FALSE,
    updated_at               TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_exec_mode CHECK (mode IN ('MANUAL', 'AUTO', 'AUTO_LIMITED'))
);

COMMENT ON TABLE execution_modes IS '执行模式：按 账户 × 策略 × 标的 维度配置 MANUAL/AUTO/AUTO_LIMITED（设计 §9）';
COMMENT ON COLUMN execution_modes.max_notional_per_order IS 'AUTO_LIMITED 单笔名义上限；AUTO 为空表示不额外限制';
COMMENT ON COLUMN execution_modes.acknowledged_risk IS '切 AUTO 前必须勾选风险声明，用于审计';

CREATE UNIQUE INDEX uq_execution_modes_scope
    ON execution_modes (account_id, COALESCE(strategy_id, 0), COALESCE(instrument_id, ''));

CREATE TABLE execution_audits (
    id          BIGSERIAL PRIMARY KEY,
    account_id  BIGINT       NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    plan_id     BIGINT,
    action      VARCHAR(32)  NOT NULL,
    detail      VARCHAR(500),
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE execution_audits IS '执行模式切换与自动执行的审计留痕（设计 §9）';
