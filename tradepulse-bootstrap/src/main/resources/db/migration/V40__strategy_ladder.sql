-- 策略额度阶梯（需求 §6.2）：L0 纸面 / L1 孵化 / L2 试运行 / L3 生产 / HALTED。
-- 每个策略一行当前状态；全部迁移历史记在 strategy_ladder_events。

CREATE TABLE strategy_ladder_states (
    strategy_id           BIGINT PRIMARY KEY REFERENCES strategies(id) ON DELETE CASCADE,
    level                 VARCHAR(8)  NOT NULL DEFAULT 'L0',
    entered_at            TIMESTAMPTZ NOT NULL,
    consecutive_demotions INT         NOT NULL DEFAULT 0,
    consecutive_blocks    INT         NOT NULL DEFAULT 0,
    attempts              INT         NOT NULL DEFAULT 0,
    blocks                INT         NOT NULL DEFAULT 0,
    last_demoted_at       TIMESTAMPTZ,
    confirmed_by          BIGINT REFERENCES users(id) ON DELETE SET NULL,
    confirmed_at          TIMESTAMPTZ,
    note                  VARCHAR(500),
    updated_at            TIMESTAMPTZ NOT NULL,
    CONSTRAINT ck_strategy_ladder_level CHECK (level IN ('L0','L1','L2','L3','HALTED'))
);

COMMENT ON TABLE strategy_ladder_states IS '策略额度阶梯当前状态；一行一策略，惰性创建（默认 L0）';
COMMENT ON COLUMN strategy_ladder_states.level IS 'L0 纸面 | L1 孵化 | L2 试运行 | L3 生产 | HALTED 暂停实盘';
COMMENT ON COLUMN strategy_ladder_states.entered_at IS '进入当前等级的时刻：样本统计与阶段天数的起点';
COMMENT ON COLUMN strategy_ladder_states.consecutive_demotions IS '连续自动降级计数；达到 2 → HALTED 并归零，自动晋升时归零（人工确认进入 L1 不清零）';
COMMENT ON COLUMN strategy_ladder_states.consecutive_blocks IS '连续被阶梯限额拦截的实盘下单次数；放行一次即归零';
COMMENT ON COLUMN strategy_ladder_states.attempts IS '当前阶段实盘评估总次数（含被拦截），供拒绝率计算';
COMMENT ON COLUMN strategy_ladder_states.blocks IS '当前阶段被阶梯限额拦截的次数，供拒绝率计算';
COMMENT ON COLUMN strategy_ladder_states.last_demoted_at IS '最近一次自动降级时刻';
COMMENT ON COLUMN strategy_ladder_states.confirmed_by IS '人工确认进入 L1 的用户（users.id），审计用';
COMMENT ON COLUMN strategy_ladder_states.confirmed_at IS '人工确认进入 L1 的时刻';
COMMENT ON COLUMN strategy_ladder_states.note IS '最近一次迁移原因 / 人工备注';

CREATE TABLE strategy_ladder_events (
    id          BIGSERIAL PRIMARY KEY,
    strategy_id BIGINT NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    from_level  VARCHAR(8)  NOT NULL,
    to_level    VARCHAR(8)  NOT NULL,
    reason      VARCHAR(500) NOT NULL,
    detail      JSONB,
    created_at  TIMESTAMPTZ NOT NULL
);

COMMENT ON TABLE strategy_ladder_events IS '阶梯迁移历史：自动晋级 / 自动降级 / 人工确认进入 L1';
COMMENT ON COLUMN strategy_ladder_events.from_level IS '迁移前等级（L0..L3/HALTED）';
COMMENT ON COLUMN strategy_ladder_events.to_level IS '迁移后等级（L0..L3/HALTED）';
COMMENT ON COLUMN strategy_ladder_events.reason IS '迁移原因（人类可读）';

CREATE INDEX idx_strategy_ladder_events_strategy ON strategy_ladder_events (strategy_id, id);
CREATE INDEX IF NOT EXISTS idx_orders_strategy_mode_created ON orders (strategy_id, mode, created_at);
