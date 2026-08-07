CREATE TABLE strategies (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(128) NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'DRAFT',
    error_count     INT          NOT NULL DEFAULT 0,
    last_error      TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE strategies IS '用户策略主档；一个策略绑定单一标的+周期（P2 简化，组合/多标的由 P4 Book 承担）';
COMMENT ON COLUMN strategies.public_id IS '对外稳定 ID（UUID）';
COMMENT ON COLUMN strategies.user_id IS '归属用户内部 id（来自 JWT principal，禁止客户端指定）';
COMMENT ON COLUMN strategies.asset_class IS 'CN_STOCK | CRYPTO；须与 instrument 一致';
COMMENT ON COLUMN strategies.instrument_id IS '驱动标的，对应 instruments.instrument_id';
COMMENT ON COLUMN strategies.interval IS '驱动周期：该标的该周期每根新 bar 触发一次 on_bar';
COMMENT ON COLUMN strategies.status IS 'DRAFT | ACTIVE | PAUSED | ERROR';
COMMENT ON COLUMN strategies.error_count IS '连续执行异常计数；≥5 自动置 ERROR';
COMMENT ON COLUMN strategies.last_error IS '最近一次异常摘要（截断存储）';

CREATE INDEX idx_strategies_active_lookup
    ON strategies (instrument_id, interval) WHERE status = 'ACTIVE';

CREATE TABLE strategy_versions (
    id                 BIGSERIAL PRIMARY KEY,
    strategy_id        BIGINT       NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    version_no         INT          NOT NULL,
    dialect            VARCHAR(32)  NOT NULL,
    source_text        TEXT         NOT NULL,
    transpile_status   VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    transpile_error    TEXT,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (strategy_id, version_no)
);

COMMENT ON TABLE strategy_versions IS '策略版本；P2 每次保存生成新版本，执行始终用最新版本';
COMMENT ON COLUMN strategy_versions.dialect IS 'PYTHON | PINE_LIKE | …（P2 仅 PYTHON 可激活）';
COMMENT ON COLUMN strategy_versions.source_text IS '用户源码（PYTHON 方言即最终执行码）';
COMMENT ON COLUMN strategy_versions.transpile_status IS 'PENDING | OK | FAILED；PYTHON 方言语法校验通过即 OK';
COMMENT ON COLUMN strategy_versions.transpile_error IS '校验/转译失败原因';

CREATE TABLE signals (
    id              BIGSERIAL PRIMARY KEY,
    strategy_id     BIGINT       REFERENCES strategies(id),
    book_id         BIGINT,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    side            VARCHAR(16)  NOT NULL,
    strength        NUMERIC(18, 8),
    bar_time        TIMESTAMPTZ  NOT NULL,
    payload         JSONB,
    runner_id       VARCHAR(64),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_signals_source CHECK (
        (strategy_id IS NOT NULL AND book_id IS NULL)
        OR (strategy_id IS NULL AND book_id IS NOT NULL)
    )
);

COMMENT ON TABLE signals IS '信号事实表；策略信号由 strategy runner 直写，融合信号（P4）由融合引擎写入；Java/执行器只读';
COMMENT ON COLUMN signals.strategy_id IS '产生信号的策略；P4 融合信号为 NULL（与 book_id 二选一，CHECK 保证）';
COMMENT ON COLUMN signals.book_id IS 'P4 融合信号所属 Book；策略信号恒为 NULL';
COMMENT ON COLUMN signals.side IS 'BUY | SELL（FLAT 不落库）';

CREATE UNIQUE INDEX uq_signals_strategy
    ON signals (strategy_id, instrument_id, interval, bar_time) WHERE strategy_id IS NOT NULL;
CREATE UNIQUE INDEX uq_signals_book
    ON signals (book_id, instrument_id, interval, bar_time) WHERE book_id IS NOT NULL;
COMMENT ON COLUMN signals.strength IS '信号强度 0..1，策略自定义语义';
COMMENT ON COLUMN signals.bar_time IS '触发信号的 bar open_time；与策略 interval 对齐';
COMMENT ON COLUMN signals.payload IS '策略返回的扩展信息，如 {"reason":"up-bar"}';
COMMENT ON COLUMN signals.runner_id IS '写入该信号的 worker 实例标识，供审计';
COMMENT ON COLUMN signals.created_at IS '写入本库时间';

CREATE INDEX idx_signals_instrument_time ON signals (instrument_id, bar_time DESC);

-- Flyway: ${sandboxPassword} 在 application.yml 配置 flyway.placeholders.sandboxPassword
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox') THEN
    CREATE ROLE runtime_sandbox LOGIN PASSWORD '${sandboxPassword}';
  END IF;
END $$;

-- GRANT CONNECT 须硬编码库名（PG 不接受 CURRENT_DATABASE() 作为 DATABASE 标识符）
GRANT CONNECT ON DATABASE tradepulse TO runtime_sandbox;
GRANT USAGE ON SCHEMA public TO runtime_sandbox;
GRANT SELECT ON TABLE candles, instruments, strategies, strategy_versions TO runtime_sandbox;
GRANT UPDATE ON TABLE strategies TO runtime_sandbox;
GRANT INSERT ON TABLE signals TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_sandbox;
