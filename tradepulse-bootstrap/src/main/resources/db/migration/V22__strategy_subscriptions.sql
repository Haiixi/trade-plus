-- Strategy library + mount bindings. Strategies no longer require instrument/interval.
-- Existing rows get one backfilled subscription so runner/execution keep working.

CREATE TABLE strategy_subscriptions (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    strategy_id     BIGINT       NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'PAUSED',
    execution_json  JSONB        NOT NULL DEFAULT '{"mode":"OFF"}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_strategy_subscriptions_binding
        UNIQUE (strategy_id, instrument_id, interval),
    CONSTRAINT chk_strategy_subscriptions_status
        CHECK (status IN ('ACTIVE', 'PAUSED'))
);

COMMENT ON TABLE strategy_subscriptions IS
    '把策略库挂到具体标的+周期；PAPER/LIVE 执行配置在此，不在 strategies';
COMMENT ON COLUMN strategy_subscriptions.public_id IS '对外稳定 ID（UUID）';
COMMENT ON COLUMN strategy_subscriptions.strategy_id IS '所属策略（库）';
COMMENT ON COLUMN strategy_subscriptions.user_id IS '归属用户；须与策略属主一致';
COMMENT ON COLUMN strategy_subscriptions.instrument_id IS '驱动标的，对应 instruments.instrument_id';
COMMENT ON COLUMN strategy_subscriptions.interval IS '驱动周期：该标的该周期每根新 bar 触发一次 on_bar';
COMMENT ON COLUMN strategy_subscriptions.status IS 'ACTIVE | PAUSED；runner 还要求 strategy.status=ACTIVE';
COMMENT ON COLUMN strategy_subscriptions.execution_json IS
    '{"mode":"OFF|PAPER|LIVE","accountPublicId":"<uuid>","qty":"<decimal>","connectionPublicId":"<uuid>"}';

INSERT INTO strategy_subscriptions (
    public_id,
    strategy_id,
    user_id,
    instrument_id,
    interval,
    status,
    execution_json,
    created_at,
    updated_at
)
SELECT
    gen_random_uuid(),
    s.id,
    s.user_id,
    s.instrument_id,
    s.interval,
    CASE WHEN s.status = 'ACTIVE' THEN 'ACTIVE' ELSE 'PAUSED' END,
    COALESCE(s.execution_json, '{"mode":"OFF"}'::jsonb),
    s.created_at,
    s.updated_at
FROM strategies s
WHERE s.instrument_id IS NOT NULL
  AND s.interval IS NOT NULL;

ALTER TABLE strategies
    ALTER COLUMN instrument_id DROP NOT NULL;
ALTER TABLE strategies
    ALTER COLUMN interval DROP NOT NULL;

COMMENT ON TABLE strategies IS
    '用户策略库（基建）：名称、资产类别、方言、源码、ACTIVE/PAUSED/ERROR；标的+周期由 strategy_subscriptions 挂载';
COMMENT ON COLUMN strategies.instrument_id IS
    '遗留展示字段；新创建不再写入。调度以 strategy_subscriptions.instrument_id 为准';
COMMENT ON COLUMN strategies.interval IS
    '遗留展示字段；新创建不再写入。调度以 strategy_subscriptions.interval 为准';

DROP INDEX IF EXISTS idx_strategies_active_lookup;

CREATE INDEX idx_strategy_subscriptions_active_lookup
    ON strategy_subscriptions (instrument_id, interval)
    WHERE status = 'ACTIVE';

CREATE INDEX idx_strategy_subscriptions_user
    ON strategy_subscriptions (user_id, updated_at DESC);

ALTER TABLE signals
    ADD COLUMN subscription_id BIGINT REFERENCES strategy_subscriptions(id) ON DELETE SET NULL;

COMMENT ON COLUMN signals.subscription_id IS
    '产生该信号的订阅；旧行可为 NULL，drain 回退 strategies.execution_json';

CREATE INDEX idx_signals_subscription_id
    ON signals (subscription_id)
    WHERE subscription_id IS NOT NULL;
