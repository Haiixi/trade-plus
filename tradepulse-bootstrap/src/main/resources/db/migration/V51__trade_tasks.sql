-- 交易管理（需求 docs/references/requirements/2026-12-09-account-trade-management-requirements.md §5）：
-- 「交易」= 账户 + 策略 + 标的 + 周期 + 金额 的配置单元；开启时把订阅执行配置、资金桶、
-- 执行模式一次写好，关闭时复位。订单 / 计划 / 影子订单补 trade_task_id 归因列（A 方案：
-- 明细页直接读现有表，另加交易运行日志表；Python 引擎按显式列名读写，可空列不影响）。

CREATE TABLE trade_tasks (
    id                     BIGSERIAL PRIMARY KEY,
    public_id              UUID NOT NULL UNIQUE,
    user_id                BIGINT NOT NULL REFERENCES users (id),
    name                   VARCHAR(64) NOT NULL,
    account_id             BIGINT NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    strategy_id            BIGINT NOT NULL REFERENCES strategies (id) ON DELETE CASCADE,
    subscription_id        BIGINT NOT NULL REFERENCES strategy_subscriptions (id) ON DELETE CASCADE,
    allocation_id          BIGINT REFERENCES strategy_allocations (id) ON DELETE SET NULL,
    instrument_id          VARCHAR(64) NOT NULL,
    bar_interval           VARCHAR(16) NOT NULL,
    amount                 NUMERIC(36, 18) NOT NULL CHECK (amount > 0),
    execution_mode         VARCHAR(16) NOT NULL DEFAULT 'AUTO' CHECK (execution_mode IN ('AUTO', 'MANUAL')),
    risk_pct               NUMERIC(10, 4),
    max_notional_per_order NUMERIC(36, 18),
    max_auto_orders_per_day INT,
    enabled                BOOLEAN NOT NULL DEFAULT FALSE,
    suspended_reason       VARCHAR(32),
    archived               BOOLEAN NOT NULL DEFAULT FALSE,
    origin                 VARCHAR(16) NOT NULL DEFAULT 'MANUAL' CHECK (origin IN ('MANUAL', 'IMPORTED')),
    notes                  VARCHAR(500),
    created_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    -- 一个订阅最多一个交易（唯一约束兜底）
    CONSTRAINT uq_trade_tasks_subscription UNIQUE (subscription_id)
);

COMMENT ON TABLE trade_tasks IS '交易：账户 + 策略 + 标的 + 周期 + 金额 的配置单元（交易管理）';
COMMENT ON COLUMN trade_tasks.public_id IS '对外 publicId（UUID）';
COMMENT ON COLUMN trade_tasks.user_id IS '属主用户 id（多用户隔离）';
COMMENT ON COLUMN trade_tasks.name IS '交易名称（≤64 字，缺省「策略名 · 标的 · 周期」）';
COMMENT ON COLUMN trade_tasks.account_id IS '账户 id；账户删除时交易级联删除';
COMMENT ON COLUMN trade_tasks.strategy_id IS '策略 id；策略删除时交易级联删除';
COMMENT ON COLUMN trade_tasks.subscription_id IS '订阅 id（策略 × 标的 × 周期），一交易一订阅；订阅删除时交易级联删除';
COMMENT ON COLUMN trade_tasks.allocation_id IS '所在资金桶 id；桶删除时置空（交易保留）';
COMMENT ON COLUMN trade_tasks.instrument_id IS '标的（如 BINANCE:SPOT:BTCUSDT）';
COMMENT ON COLUMN trade_tasks.bar_interval IS '周期：1m / 5m / 15m / 1h / 4h / 1d / 1w / 1M / 1y（对外字段名 interval）';
COMMENT ON COLUMN trade_tasks.amount IS '该交易的资金上限（> 0，最多 8 位小数）';
COMMENT ON COLUMN trade_tasks.execution_mode IS '执行方式：AUTO 自动执行 | MANUAL 人工确认';
COMMENT ON COLUMN trade_tasks.risk_pct IS '单笔风险比例（%）；NULL = 用周期档默认';
COMMENT ON COLUMN trade_tasks.max_notional_per_order IS '单笔名义上限；NULL = 不限';
COMMENT ON COLUMN trade_tasks.max_auto_orders_per_day IS '每日自动下单笔数上限；NULL = 不限';
COMMENT ON COLUMN trade_tasks.enabled IS '开关（用户意图）：TRUE 开启中 | FALSE 未开启';
COMMENT ON COLUMN trade_tasks.suspended_reason IS '暂停原因代码：ACCOUNT_FROZEN | STRATEGY_PAUSED | STRATEGY_ERROR | AUTH_INVALID | EXECUTION_OFF | EXECUTION_MODE_OFF；NULL = 未暂停';
COMMENT ON COLUMN trade_tasks.archived IS 'TRUE = 已归档（默认列表隐藏）';
COMMENT ON COLUMN trade_tasks.origin IS '来源：MANUAL 手动创建 | IMPORTED 存量订阅懒迁移';
COMMENT ON COLUMN trade_tasks.notes IS '备注（≤500 字）';
COMMENT ON COLUMN trade_tasks.created_at IS '创建时间';
COMMENT ON COLUMN trade_tasks.updated_at IS '最后更新时间';

CREATE INDEX ix_trade_tasks_user ON trade_tasks (user_id, created_at DESC);
CREATE INDEX ix_trade_tasks_account ON trade_tasks (account_id);
CREATE INDEX ix_trade_tasks_strategy ON trade_tasks (strategy_id);

-- 交易运行日志（生命周期事件 + 归因明细的统一时间线，与影子订单 WARN 记录在查询侧合并）
CREATE TABLE trade_task_logs (
    id            BIGSERIAL PRIMARY KEY,
    trade_task_id BIGINT NOT NULL REFERENCES trade_tasks (id) ON DELETE CASCADE,
    user_id       BIGINT NOT NULL,
    event         VARCHAR(32) NOT NULL,
    level         VARCHAR(8) NOT NULL DEFAULT 'INFO',
    message       VARCHAR(1000),
    ref_type      VARCHAR(16),
    ref_public_id UUID,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE trade_task_logs IS '交易运行日志：开启 / 关闭 / 暂停 / 恢复 / 导入等生命周期事件';
COMMENT ON COLUMN trade_task_logs.trade_task_id IS '所属交易 id；交易删除时级联删除';
COMMENT ON COLUMN trade_task_logs.user_id IS '属主用户 id（冗余，便于按用户查询）';
COMMENT ON COLUMN trade_task_logs.event IS '事件：CREATED / ENABLED / DISABLED / RESUMED / SUSPENDED / UPDATED / ARCHIVED / UNARCHIVED / IMPORTED';
COMMENT ON COLUMN trade_task_logs.level IS '级别：INFO | WARN';
COMMENT ON COLUMN trade_task_logs.message IS '说明（中文，≤1000 字）';
COMMENT ON COLUMN trade_task_logs.ref_type IS '关联对象类型：SIGNAL / PLAN / ORDER / SHADOW_ORDER 等';
COMMENT ON COLUMN trade_task_logs.ref_public_id IS '关联对象 publicId';
COMMENT ON COLUMN trade_task_logs.created_at IS '发生时间';

CREATE INDEX ix_trade_task_logs_task ON trade_task_logs (trade_task_id, created_at DESC);
CREATE INDEX ix_trade_task_logs_user ON trade_task_logs (user_id, created_at DESC);

-- 交易归因（A 方案，Q-12）：订单 / 计划 / 影子订单记录交易编号，明细页直接读现有表
ALTER TABLE orders ADD COLUMN trade_task_id BIGINT REFERENCES trade_tasks (id) ON DELETE SET NULL;
ALTER TABLE position_plans ADD COLUMN trade_task_id BIGINT REFERENCES trade_tasks (id) ON DELETE SET NULL;
ALTER TABLE shadow_orders ADD COLUMN trade_task_id BIGINT REFERENCES trade_tasks (id) ON DELETE SET NULL;

COMMENT ON COLUMN orders.trade_task_id IS '归属交易 id；交易删除时置空';
COMMENT ON COLUMN position_plans.trade_task_id IS '归属交易 id；交易删除时置空';
COMMENT ON COLUMN shadow_orders.trade_task_id IS '归属交易 id；交易删除时置空';

CREATE INDEX ix_orders_trade_task ON orders (trade_task_id);
CREATE INDEX ix_position_plans_trade_task ON position_plans (trade_task_id);
CREATE INDEX ix_shadow_orders_trade_task ON shadow_orders (trade_task_id);
