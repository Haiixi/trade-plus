-- 信号 → 计划 / 影子订单（需求 §15.3 D6/D7/Q7）：
-- 1) position_plans 增加信号归因列：同一信号只允许一份计划（partial unique 幂等键）；
-- 2) execution_task_cursors：position 包自有的轮询游标（不复用 alert 包的 alert_cursors）；
-- 3) shadow_orders：未开启自动执行时的影子订单（只记录、不真实开仓、可统计假设盈亏）。

ALTER TABLE position_plans
    ADD COLUMN signal_id         BIGINT REFERENCES signals(id) ON DELETE SET NULL,
    ADD COLUMN strategy_id       BIGINT REFERENCES strategies(id) ON DELETE SET NULL,
    ADD COLUMN subscription_id   BIGINT REFERENCES strategy_subscriptions(id) ON DELETE SET NULL,
    ADD COLUMN book_id           BIGINT REFERENCES strategy_books(id) ON DELETE SET NULL,
    ADD COLUMN origin            VARCHAR(16) NOT NULL DEFAULT 'MANUAL',
    ADD COLUMN execution_mode    VARCHAR(16) NOT NULL DEFAULT 'PAPER',
    ADD COLUMN auto_attempted_at TIMESTAMPTZ;

COMMENT ON COLUMN position_plans.signal_id IS '来源信号 id（origin=SIGNAL 时非空）；唯一索引保证同一信号只生成一份计划';
COMMENT ON COLUMN position_plans.strategy_id IS '来源策略 id（融合信号为 NULL）；自动执行时用于执行模式解析与订单归因';
COMMENT ON COLUMN position_plans.subscription_id IS '来源订阅 id（融合信号为 NULL）';
COMMENT ON COLUMN position_plans.book_id IS '来源融合组合 id（策略信号为 NULL）';
COMMENT ON COLUMN position_plans.origin IS '计划来源：MANUAL 用户手动创建 / SIGNAL 信号自动生成';
COMMENT ON COLUMN position_plans.execution_mode IS '生成时的执行上下文：PAPER / LIVE（当前计划链路只下 PAPER 单）';
COMMENT ON COLUMN position_plans.auto_attempted_at IS '自动执行已尝试时间；非空表示该计划已尝试过一次自动执行（不重试）';

-- 幂等键：同一信号最多一份计划；手动计划（signal_id IS NULL）不受影响
CREATE UNIQUE INDEX uq_position_plans_signal
    ON position_plans (signal_id)
    WHERE signal_id IS NOT NULL;

-- 补派发扫描索引（D6）：DRAFT 且未尝试过自动执行的计划，不区分来源
-- （扫描只看最近 max-age 内创建的行，created_at 一起进索引便于过滤）
CREATE INDEX idx_position_plans_pending
    ON position_plans (status, created_at)
    WHERE status = 'DRAFT' AND auto_attempted_at IS NULL;

-- position 包轮询游标：name 唯一；last_id 为已消费的最大信号 id
CREATE TABLE execution_task_cursors (
    name       VARCHAR(64) PRIMARY KEY,
    last_id    BIGINT      NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE execution_task_cursors IS 'position 包定时任务游标（信号计划轮询等）：已消费的最大源 id';
COMMENT ON COLUMN execution_task_cursors.name IS '游标名，如 signals_plan.last_id';
COMMENT ON COLUMN execution_task_cursors.last_id IS '已处理的最大信号 id；首行创建时初始化为当前最大 id，不回放历史';

-- 影子订单：信号到达但未（能）真实下单时的假设仓位记录，只做统计、不改任何账户数据
CREATE TABLE shadow_orders (
    id            BIGSERIAL PRIMARY KEY,
    public_id     UUID            NOT NULL UNIQUE,
    user_id       BIGINT          NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    account_id    BIGINT          REFERENCES accounts(id) ON DELETE SET NULL,
    strategy_id   BIGINT          REFERENCES strategies(id) ON DELETE SET NULL,
    book_id       BIGINT          REFERENCES strategy_books(id) ON DELETE SET NULL,
    signal_id     BIGINT          NOT NULL REFERENCES signals(id) ON DELETE CASCADE,
    plan_id       BIGINT          REFERENCES position_plans(id) ON DELETE SET NULL,
    instrument_id VARCHAR(64)     NOT NULL,
    bar_interval  VARCHAR(16)     NOT NULL,
    period        VARCHAR(16)     NOT NULL,
    side          VARCHAR(8)      NOT NULL,
    entry_price   NUMERIC(36, 18) NOT NULL,
    stop_price    NUMERIC(36, 18),
    target_price  NUMERIC(36, 18),
    quantity      NUMERIC(36, 18),
    notional      NUMERIC(28, 8),
    reason        VARCHAR(32)     NOT NULL,
    reason_detail VARCHAR(255),
    status        VARCHAR(16)     NOT NULL DEFAULT 'OPEN',
    opened_at     TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    close_price   NUMERIC(36, 18),
    closed_at     TIMESTAMPTZ,
    close_reason  VARCHAR(32),
    pnl           NUMERIC(28, 8),
    return_pct    NUMERIC(18, 8),
    CONSTRAINT ck_shadow_side CHECK (side IN ('LONG', 'SHORT')),
    CONSTRAINT ck_shadow_reason CHECK (
        reason IN ('MANUAL', 'LIVE_NOT_SUPPORTED', 'AUTO_REJECTED', 'POSITION_PERIOD', 'PLAN_REJECTED')
    ),
    CONSTRAINT ck_shadow_status CHECK (status IN ('OPEN', 'CLOSED', 'REPLACED')),
    CONSTRAINT ck_shadow_close CHECK (
        (status = 'OPEN' AND close_price IS NULL AND closed_at IS NULL AND close_reason IS NULL)
        OR (status IN ('CLOSED', 'REPLACED') AND closed_at IS NOT NULL AND close_reason IS NOT NULL)
    )
);

COMMENT ON TABLE shadow_orders IS '影子订单：未自动执行的信号的假设仓位（只记录与统计，不影响真实/模拟持仓）';
COMMENT ON COLUMN shadow_orders.signal_id IS '来源信号 id（唯一）：一个信号最多一条影子订单';
COMMENT ON COLUMN shadow_orders.plan_id IS '关联的仓位计划（MANUAL 原因的影子）；计划被执行后影子置 REPLACED';
COMMENT ON COLUMN shadow_orders.reason IS '未真实下单的原因：MANUAL 等待人工 / LIVE_NOT_SUPPORTED 暂不支持实盘 / AUTO_REJECTED 自动执行被拒 / POSITION_PERIOD 长线档不自动 / PLAN_REJECTED 计划计算未通过';
COMMENT ON COLUMN shadow_orders.status IS 'OPEN 持有中 / CLOSED 已按 K 线结算 / REPLACED 关联计划已执行（不计盈亏）';
COMMENT ON COLUMN shadow_orders.close_reason IS 'STOP 止损 / TARGET 止盈 / MAX_HOLDING 持有到期 / PLAN_EXECUTED 计划已执行';

CREATE UNIQUE INDEX uq_shadow_orders_signal ON shadow_orders (signal_id);
CREATE INDEX idx_shadow_orders_user_opened ON shadow_orders (user_id, opened_at DESC);
CREATE INDEX idx_shadow_orders_open ON shadow_orders (status) WHERE status = 'OPEN';
