ALTER TABLE cn_marketdata_sync_runs
    ADD COLUMN missing_symbols INT NOT NULL DEFAULT 0;

CREATE TABLE cn_market_sessions (
    trade_date          DATE PRIMARY KEY,
    provider            VARCHAR(32) NOT NULL,
    status              VARCHAR(16) NOT NULL,
    expected_symbols    INT NOT NULL DEFAULT 0,
    received_symbols    INT NOT NULL DEFAULT 0,
    missing_symbols     INT NOT NULL DEFAULT 0,
    source_as_of        TIMESTAMPTZ,
    last_run_id         UUID REFERENCES cn_marketdata_sync_runs(run_id),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_cn_market_session_status
        CHECK (status IN ('COMPLETE', 'PARTIAL'))
);

CREATE TABLE cn_marketdata_sync_missing (
    run_id              UUID NOT NULL REFERENCES cn_marketdata_sync_runs(run_id) ON DELETE CASCADE,
    trade_date          DATE NOT NULL,
    instrument_id       VARCHAR(64) NOT NULL,
    reason              VARCHAR(64) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (run_id, trade_date, instrument_id)
);

CREATE INDEX idx_cn_marketdata_sync_missing_date
    ON cn_marketdata_sync_missing (trade_date, instrument_id);

COMMENT ON TABLE cn_market_sessions IS '供应商视角的A股交易日覆盖统计；PARTIAL 需要结合停牌/上市状态解释';
COMMENT ON TABLE cn_marketdata_sync_missing IS '某次供应商同步窗口内未返回日线的标的明细';
COMMENT ON COLUMN cn_market_sessions.expected_symbols IS '本次供应商 universe 文件数，不等同于全市场交易股票数';
