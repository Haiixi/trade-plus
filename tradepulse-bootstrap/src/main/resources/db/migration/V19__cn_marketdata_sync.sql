CREATE TABLE cn_marketdata_sync_runs (
    id                  BIGSERIAL PRIMARY KEY,
    run_id              UUID NOT NULL UNIQUE,
    provider            VARCHAR(32) NOT NULL,
    mode                VARCHAR(16) NOT NULL,
    status              VARCHAR(16) NOT NULL,
    requested_from      DATE,
    requested_to        DATE,
    source_as_of        TIMESTAMPTZ,
    instrument_count    INT NOT NULL DEFAULT 0,
    staged_bars         INT NOT NULL DEFAULT 0,
    inserted_bars       INT NOT NULL DEFAULT 0,
    updated_bars        INT NOT NULL DEFAULT 0,
    unchanged_bars      INT NOT NULL DEFAULT 0,
    skipped_rows        INT NOT NULL DEFAULT 0,
    repaired_rows       INT NOT NULL DEFAULT 0,
    error_message       TEXT,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at         TIMESTAMPTZ,
    CONSTRAINT chk_cn_marketdata_sync_mode
        CHECK (mode IN ('INCREMENTAL', 'BACKFILL')),
    CONSTRAINT chk_cn_marketdata_sync_status
        CHECK (status IN ('RUNNING', 'SUCCEEDED', 'PARTIAL', 'FAILED'))
);

COMMENT ON TABLE cn_marketdata_sync_runs IS 'A股日线增量/回补运行审计；每次运行保留范围、写入统计和失败原因';
COMMENT ON COLUMN cn_marketdata_sync_runs.provider IS '数据供应方标识，如 VENDOR_CSV、THS';
COMMENT ON COLUMN cn_marketdata_sync_runs.requested_from IS '本次扫描并允许写入的最早交易日';
COMMENT ON COLUMN cn_marketdata_sync_runs.requested_to IS '本次实际扫描到的最晚交易日';
COMMENT ON COLUMN cn_marketdata_sync_runs.updated_bars IS 'OHLCV 发生变化并被修正的已有 K 线数';

CREATE INDEX idx_cn_marketdata_sync_runs_started
    ON cn_marketdata_sync_runs (started_at DESC);
