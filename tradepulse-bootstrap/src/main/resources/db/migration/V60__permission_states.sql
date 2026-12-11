-- 趋势 + SMC 入场权限状态（B30-B33）
CREATE TABLE permission_states (
    id                      BIGSERIAL PRIMARY KEY,
    owner_key               VARCHAR(64)   NOT NULL,
    strategy_id             BIGINT        REFERENCES strategies(id) ON DELETE CASCADE,
    book_id                 BIGINT        REFERENCES strategy_books(id) ON DELETE CASCADE,
    instrument_id           VARCHAR(64)   NOT NULL,
    interval                VARCHAR(16)   NOT NULL,
    state                   VARCHAR(24)   NOT NULL,
    allow_long              BOOLEAN       NOT NULL,
    allow_short             BOOLEAN       NOT NULL,
    size_multiplier         NUMERIC(9, 4) NOT NULL DEFAULT 1,
    reason                  VARCHAR(500),
    checks                  JSONB         NOT NULL DEFAULT '[]'::jsonb,
    previous_state          VARCHAR(24),
    transition_count        INTEGER       NOT NULL DEFAULT 0,
    last_signal_id          BIGINT,
    changed_at              TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    created_at              TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_permission_states_key UNIQUE (owner_key, instrument_id, interval),
    CONSTRAINT ck_permission_states_state CHECK (state IN (
        'LONG_ONLY', 'SHORT_ONLY', 'OBSERVE', 'BOTH_REDUCED',
        'RANGE_BOUND', 'VETO_LONG', 'VETO_SHORT'
    )),
    CONSTRAINT ck_permission_states_size CHECK (size_multiplier >= 0 AND size_multiplier <= 1)
);

CREATE INDEX idx_permission_states_lookup
    ON permission_states (instrument_id, interval, updated_at DESC);
CREATE INDEX idx_permission_states_strategy
    ON permission_states (strategy_id, updated_at DESC);

COMMENT ON TABLE permission_states IS '入场权限当前状态（R1-R8）；Python 计算 permission，Java 持久化并在预检/执行时复核';
COMMENT ON COLUMN permission_states.owner_key IS '归属键：strategy:<id> / book:<id>，用于无策略的融合信号';
COMMENT ON COLUMN permission_states.size_multiplier IS '建议仓位比例 0..1；0 表示权限拒绝，0.5 为半仓';
COMMENT ON COLUMN permission_states.previous_state IS '上一次状态，便于审计状态机迁移';
COMMENT ON COLUMN permission_states.transition_count IS '状态/仓位建议变化次数';

ALTER TABLE position_plans ADD COLUMN permission_state VARCHAR(24);
ALTER TABLE position_plans ADD COLUMN permission_size_multiplier NUMERIC(9, 4);
COMMENT ON COLUMN position_plans.permission_state IS '生成计划时的入场权限状态快照（B32）';
COMMENT ON COLUMN position_plans.permission_size_multiplier IS '生成计划时的权限仓位乘数快照（B32）';
