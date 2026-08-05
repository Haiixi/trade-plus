CREATE TABLE indicator_recompute_jobs (
    id              BIGSERIAL PRIMARY KEY,
    job_id          VARCHAR(64)  NOT NULL UNIQUE,
    requested_by    BIGINT       NOT NULL REFERENCES users(id),
    scope_json      JSONB        NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    progress_done   INT          NOT NULL DEFAULT 0,
    progress_total  INT          NOT NULL DEFAULT 0,
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    started_at      TIMESTAMPTZ,
    finished_at     TIMESTAMPTZ
);

COMMENT ON TABLE indicator_recompute_jobs IS '指标异步重算任务（P1 极简；非完整任务中心）';
COMMENT ON COLUMN indicator_recompute_jobs.job_id IS '对外任务 ID（UUID）';
COMMENT ON COLUMN indicator_recompute_jobs.requested_by IS '发起用户内部 id';
COMMENT ON COLUMN indicator_recompute_jobs.scope_json IS '重算范围，如 {"assetClass":"CN_STOCK","intervals":["1d"],"indicators":["MA","BOLL","MACD","KDJ"],"instrumentIds":["CN:SPOT:600519.SH"]}；缺省字段表示该维全选';
COMMENT ON COLUMN indicator_recompute_jobs.status IS 'PENDING | RUNNING | SUCCEEDED | FAILED | CANCELLED';
COMMENT ON COLUMN indicator_recompute_jobs.progress_done IS '已完成标的×周期（或等价工作单元）数';
COMMENT ON COLUMN indicator_recompute_jobs.progress_total IS '计划工作单元总数；入队后尽快估算写入';
COMMENT ON COLUMN indicator_recompute_jobs.error_message IS '失败时的简要原因';
