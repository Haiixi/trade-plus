-- 标的交易规则元数据（需求 A08：加密现货最小下单量 / 数量步长 / 最小名义）：
-- 独立于 instruments 主数据表，避免给 4 个 JPA 写入点与离线导入脚本增加列；
-- 规则来自交易所公开接口（Binance exchangeInfo / OKX public instruments），
-- 只在同步/查询时兜底刷新，拉取失败只记日志、不影响行情同步。
-- 不包含 tick_size：最小变动价位由另一条线的 V55 负责。

CREATE TABLE instrument_trading_filters (
    id            BIGSERIAL PRIMARY KEY,
    instrument_id VARCHAR(64)    NOT NULL UNIQUE
        REFERENCES instruments (instrument_id) ON DELETE CASCADE,
    min_qty       NUMERIC(36, 18) NOT NULL,
    qty_step      NUMERIC(36, 18) NOT NULL,
    min_notional  NUMERIC(28, 8),
    source        VARCHAR(64)    NOT NULL,
    synced_at     TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE instrument_trading_filters IS '加密现货标的交易规则元数据（最小下单量 / 步长 / 最小名义）；一个标的至多一行';
COMMENT ON COLUMN instrument_trading_filters.instrument_id IS '对应 instruments.instrument_id；随标的删除级联清理';
COMMENT ON COLUMN instrument_trading_filters.min_qty IS '最小下单数量（Binance LOT_SIZE.minQty / OKX minSz）';
COMMENT ON COLUMN instrument_trading_filters.qty_step IS '数量步长（Binance LOT_SIZE.stepSize / OKX lotSz）';
COMMENT ON COLUMN instrument_trading_filters.min_notional IS '最小名义金额（Binance NOTIONAL / MIN_NOTIONAL）；OKX 不提供时为 NULL，对应检查跳过';
COMMENT ON COLUMN instrument_trading_filters.source IS '来源：BINANCE_EXCHANGE_INFO | OKX_INSTRUMENTS';
COMMENT ON COLUMN instrument_trading_filters.synced_at IS '最近一次从交易所刷新该行的时间';
