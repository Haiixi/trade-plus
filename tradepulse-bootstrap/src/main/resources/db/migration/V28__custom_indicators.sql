CREATE TABLE custom_indicators (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(128) NOT NULL,
    description     VARCHAR(512) NOT NULL DEFAULT '',
    overlay         BOOLEAN      NOT NULL DEFAULT FALSE,
    warmup          INT          NOT NULL DEFAULT 250,
    params_schema   JSONB        NOT NULL DEFAULT '[]'::jsonb,
    series          JSONB        NOT NULL DEFAULT '[]'::jsonb,
    source_text     TEXT         NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'ACTIVE',
    last_error      TEXT,
    visibility      VARCHAR(32)  NOT NULL DEFAULT 'PRIVATE',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_custom_indicators_status CHECK (status IN ('ACTIVE', 'ERROR')),
    CONSTRAINT ck_custom_indicators_visibility CHECK (visibility IN ('PRIVATE', 'PUBLIC'))
);

COMMENT ON TABLE custom_indicators IS '用户自定义指标：Python compute(ctx) + META 声明；计算走 Python Runtime';
COMMENT ON COLUMN custom_indicators.overlay IS 'true=主图叠加（共享价格轴），false=副图独立窗格';
COMMENT ON COLUMN custom_indicators.warmup IS '计算 warmup bar 数，来自 META 声明（默认 250）';
COMMENT ON COLUMN custom_indicators.params_schema IS '[{key,type:int|float,default,min,max,step}]，≤8 个';
COMMENT ON COLUMN custom_indicators.series IS '[{key,type:line|histogram,color}]，≤6 个，key 唯一';
COMMENT ON COLUMN custom_indicators.status IS 'ACTIVE=校验+试跑通过；ERROR=失败（看 last_error），实体仍保留';

CREATE INDEX idx_custom_indicators_user ON custom_indicators (user_id, created_at DESC);
