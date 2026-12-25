CREATE TABLE chart_artifacts (
    id            BIGSERIAL PRIMARY KEY,
    public_id     UUID         NOT NULL UNIQUE,
    user_id       BIGINT       NOT NULL REFERENCES users(id),
    kind          VARCHAR(32)  NOT NULL,
    name          VARCHAR(128) NOT NULL,
    language      VARCHAR(32)  NOT NULL,
    source_text   TEXT         NOT NULL,
    source_digest CHAR(64)     NOT NULL,
    overlay       BOOLEAN      NOT NULL,
    warmup        INT          NOT NULL,
    meta          JSONB        NOT NULL,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_chart_artifacts_kind CHECK (kind IN ('INDICATOR', 'STRATEGY')),
    CONSTRAINT ck_chart_artifacts_language CHECK (language IN ('PYTHON')),
    CONSTRAINT uq_chart_artifacts_source UNIQUE (user_id, kind, language, source_digest)
);

COMMENT ON TABLE chart_artifacts IS '私有图表编译产物：schemaVersion=2 图表脚本（Python 图表入口）经校验后的不可变快照，可重复挂载到图表会话';
COMMENT ON COLUMN chart_artifacts.public_id IS '产物对外标识（artifactId）';
COMMENT ON COLUMN chart_artifacts.user_id IS '属主用户 id，产物为用户私有';
COMMENT ON COLUMN chart_artifacts.kind IS '产物类别：INDICATOR | STRATEGY（来自编译请求的 studyKind）';
COMMENT ON COLUMN chart_artifacts.name IS '产物名称，来自 META.name';
COMMENT ON COLUMN chart_artifacts.language IS '来源语言：PYTHON（Pine 编译器接入后扩展）';
COMMENT ON COLUMN chart_artifacts.source_text IS '通过校验的图表源码原文，不可变';
COMMENT ON COLUMN chart_artifacts.source_digest IS '源码 SHA-256 十六进制（64 字符），编译缓存键的一部分';
COMMENT ON COLUMN chart_artifacts.overlay IS 'true=主图叠加（共享价格轴），false=副图独立窗格，来自 META.overlay';
COMMENT ON COLUMN chart_artifacts.warmup IS '计算预热 bar 数，来自 META.warmup';
COMMENT ON COLUMN chart_artifacts.meta IS '校验输出的 META（schemaVersion/kind/params/series/fills/events/requiredCapabilities），挂载会话时的能力与参数依据';
COMMENT ON COLUMN chart_artifacts.created_at IS '编译时间';

CREATE INDEX idx_chart_artifacts_user ON chart_artifacts (user_id, created_at DESC);
