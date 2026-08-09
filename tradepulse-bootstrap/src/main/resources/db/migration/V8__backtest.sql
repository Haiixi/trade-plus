CREATE TABLE backtest_jobs (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    strategy_id     BIGINT       NOT NULL REFERENCES strategies(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    start_time      TIMESTAMPTZ  NOT NULL,
    end_time        TIMESTAMPTZ  NOT NULL,
    initial_cash    NUMERIC(36,18) NOT NULL DEFAULT 10000,
    allow_gaps      BOOLEAN      NOT NULL DEFAULT FALSE,
    follow_live     BOOLEAN      NOT NULL DEFAULT FALSE,
    status          VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    params_hash     VARCHAR(64)  NOT NULL,
    data_as_of      TIMESTAMPTZ,
    bar_count       INT,
    cursor_time     TIMESTAMPTZ,
    runner_id       VARCHAR(64),
    heartbeat_at    TIMESTAMPTZ,
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE backtest_jobs IS '回测任务；worker 池 SKIP LOCKED 认领，进度与心跳落库保证可恢复';
COMMENT ON COLUMN backtest_jobs.public_id IS '对外稳定 ID（UUID）';
COMMENT ON COLUMN backtest_jobs.user_id IS '归属用户内部 id（来自 JWT principal，禁止客户端指定）';
COMMENT ON COLUMN backtest_jobs.strategy_id IS '回测所用策略内部 id';
COMMENT ON COLUMN backtest_jobs.instrument_id IS '自策略拷贝的标的';
COMMENT ON COLUMN backtest_jobs.interval IS '自策略拷贝的周期';
COMMENT ON COLUMN backtest_jobs.start_time IS '回测区间起（含）';
COMMENT ON COLUMN backtest_jobs.end_time IS '回测区间止（含）';
COMMENT ON COLUMN backtest_jobs.initial_cash IS '初始资金';
COMMENT ON COLUMN backtest_jobs.allow_gaps IS 'TRUE=空洞跳过并标注；FALSE（默认）=有空洞即 FAILED';
COMMENT ON COLUMN backtest_jobs.follow_live IS '预留；P3 首刀恒 FALSE，不做增量驻留';
COMMENT ON COLUMN backtest_jobs.status IS 'PENDING | RUNNING | SUCCEEDED | FAILED | CANCELLED';
COMMENT ON COLUMN backtest_jobs.params_hash IS '策略版本+区间+周期+初始资金+allow_gaps 指纹';
COMMENT ON COLUMN backtest_jobs.data_as_of IS '所用 candles 的最大 as_of（可复现性）';
COMMENT ON COLUMN backtest_jobs.bar_count IS '实际回放 bar 数';
COMMENT ON COLUMN backtest_jobs.cursor_time IS '预留 follow-live 游标';
COMMENT ON COLUMN backtest_jobs.runner_id IS '认领该任务的 worker 实例';
COMMENT ON COLUMN backtest_jobs.heartbeat_at IS 'worker 心跳；超时 60s 可重置认领';
COMMENT ON COLUMN backtest_jobs.error_message IS 'FAILED 原因（含缺失区间清单）';

CREATE INDEX idx_backtest_jobs_pending ON backtest_jobs (id) WHERE status = 'PENDING';
CREATE INDEX idx_backtest_jobs_user ON backtest_jobs (user_id, created_at DESC);

CREATE TABLE backtest_results (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT       NOT NULL UNIQUE REFERENCES backtest_jobs(id),
    equity          NUMERIC(36,18) NOT NULL DEFAULT 0,
    pnl             NUMERIC(36,18) NOT NULL DEFAULT 0,
    max_drawdown    NUMERIC(36,18) NOT NULL DEFAULT 0,
    trade_count     INT          NOT NULL DEFAULT 0,
    gaps            JSONB,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE backtest_results IS '回测绩效快照（每任务一行，upsert）；仅回测 worker 写，Java 只读';
COMMENT ON COLUMN backtest_results.gaps IS '宽松模式下跳过的空洞区间清单';
COMMENT ON COLUMN backtest_results.equity IS '期末权益';
COMMENT ON COLUMN backtest_results.pnl IS '相对 initial_cash 的盈亏';
COMMENT ON COLUMN backtest_results.max_drawdown IS '最大回撤（0..1 比例）';
COMMENT ON COLUMN backtest_results.trade_count IS '有效开平翻转次数';

CREATE TABLE backtest_equity_points (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT       NOT NULL REFERENCES backtest_jobs(id) ON DELETE CASCADE,
    ts              TIMESTAMPTZ  NOT NULL,
    equity          NUMERIC(36,18) NOT NULL,
    UNIQUE (job_id, ts)
);

COMMENT ON TABLE backtest_equity_points IS '权益曲线（按 bar 追加点）；仅回测 worker 写';
COMMENT ON COLUMN backtest_equity_points.ts IS '对应 bar open_time';
COMMENT ON COLUMN backtest_equity_points.equity IS '该 bar 盯市后权益';
