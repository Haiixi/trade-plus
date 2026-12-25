-- 流动性/时段闸门配置（设计 §6，M2）

CREATE TABLE instrument_gates (
    instrument_id       VARCHAR(64) PRIMARY KEY,
    trading_windows     VARCHAR(200) NOT NULL DEFAULT '',
    liquidity_enforced  BOOLEAN      NOT NULL DEFAULT FALSE,
    min_turnover_ratio  NUMERIC(18, 6) NOT NULL DEFAULT 0.3,
    max_spread_ratio    NUMERIC(18, 6) NOT NULL DEFAULT 3.0,
    min_depth_multiple  NUMERIC(18, 6) NOT NULL DEFAULT 3.0,
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE instrument_gates IS '标的级时段与流动性闸门配置：trading_windows 为 UTC 的 HH:mm-HH:mm 逗号列表，空表示不限时段';
COMMENT ON COLUMN instrument_gates.liquidity_enforced IS '无实时深度数据时按最严：true 表示直接拒绝开仓（数据源未接入前）';
