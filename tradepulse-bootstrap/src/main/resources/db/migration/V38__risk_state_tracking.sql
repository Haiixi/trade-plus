-- 风控状态跟踪列（批次 A）：权益峰值 / 当日基线 / 连亏起点 / 风险等级，
-- 支撑日亏损、最大回撤、连亏三项限额的执行点与「确认恢复」语义。

ALTER TABLE risk_states
    ADD COLUMN peak_equity       NUMERIC(36,18),
    ADD COLUMN peak_at           TIMESTAMPTZ,
    ADD COLUMN day_start_equity  NUMERIC(36,18),
    ADD COLUMN equity_day        DATE,
    ADD COLUMN streak_reset_at   TIMESTAMPTZ,
    ADD COLUMN last_risk_tier    VARCHAR(16);

COMMENT ON COLUMN risk_states.peak_equity IS '权益峰值：最大回撤的水位线，人工 RESET 时重置为当前权益';
COMMENT ON COLUMN risk_states.peak_at IS '权益峰值出现时间';
COMMENT ON COLUMN risk_states.day_start_equity IS '当日（UTC）首次观察到的权益：日亏损基线，人工 RESET 时重置为当前权益';
COMMENT ON COLUMN risk_states.equity_day IS 'day_start_equity 所属的自然日（UTC）';
COMMENT ON COLUMN risk_states.streak_reset_at IS '连亏计数起点：只统计此后平仓的记录，人工 RESET 时置为当前时间';
COMMENT ON COLUMN risk_states.last_risk_tier IS '上次观察到的风险等级（本批只写入，供后续监控使用）';
