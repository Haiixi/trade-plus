-- 按策略的最近一次评估事实（F-14）：runner 每次真正尝试评估一根 K 线（on_bar 成功含 FLAT，
-- 或 on_bar 报错）后按 (strategy, instrument, interval) 写入最近评估 K 线的开盘时间；仅 ACTIVE
-- 策略写入，非 ACTIVE 期间不写。供交易运行诊断区分「该策略已评估」与「尚未评估」。
CREATE TABLE strategy_evaluations (
    strategy_id        BIGINT       NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    instrument_id      VARCHAR(64)  NOT NULL,
    interval           VARCHAR(16)  NOT NULL,
    last_bar_open_time TIMESTAMPTZ  NOT NULL,
    last_evaluated_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    PRIMARY KEY (strategy_id, instrument_id, interval)
);

COMMENT ON TABLE strategy_evaluations IS '按策略的最近一次评估事实（策略 × 标的 × 周期）；runner 写入，诊断只读';
COMMENT ON COLUMN strategy_evaluations.strategy_id IS '策略 id；策略删除时级联清理';
COMMENT ON COLUMN strategy_evaluations.instrument_id IS '标的（如 BINANCE:SPOT:BTCUSDT）';
COMMENT ON COLUMN strategy_evaluations.interval IS '周期：1m / 5m / 15m / 30m / 1h / 4h / 1d / 1w 等';
COMMENT ON COLUMN strategy_evaluations.last_bar_open_time IS '该策略最近一次真正尝试评估的 K 线开盘时间（只前进不回退，由 runner 以 GREATEST 保证）';
COMMENT ON COLUMN strategy_evaluations.last_evaluated_at IS '最近一次写入 / 评估事实更新时间';
