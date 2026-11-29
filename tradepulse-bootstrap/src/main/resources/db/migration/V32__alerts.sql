-- 提醒：渠道、规则、事件与游标（设计 §8，M3）

CREATE TABLE alert_channels (
    id         BIGSERIAL PRIMARY KEY,
    public_id  UUID         NOT NULL UNIQUE,
    user_id    BIGINT       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind       VARCHAR(24)  NOT NULL,
    name       VARCHAR(64)  NOT NULL,
    config     TEXT         NOT NULL,
    enabled    BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_alert_channel_kind CHECK (kind IN ('FEISHU_WEBHOOK', 'WECOM_GROUP', 'EMAIL', 'SMS'))
);

COMMENT ON TABLE alert_channels IS '提醒渠道：渠道类型 + 配置（webhook 地址等，后续加密存储）';
COMMENT ON COLUMN alert_channels.config IS '渠道配置（TEXT，当前为 JSON 文本；上线前需加密）';

CREATE TABLE alert_rules (
    id                BIGSERIAL PRIMARY KEY,
    public_id         UUID         NOT NULL UNIQUE,
    user_id           BIGINT       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_type        VARCHAR(48)  NOT NULL,
    level             VARCHAR(16)  NOT NULL,
    channel_public_ids TEXT        NOT NULL DEFAULT '',
    silence_seconds   INT          NOT NULL DEFAULT 300,
    aggregate_seconds INT          NOT NULL DEFAULT 0,
    enabled           BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_alert_rule_level CHECK (level IN ('INFO', 'WARN', 'CRITICAL')),
    CONSTRAINT uq_alert_rule_event UNIQUE (user_id, event_type)
);

COMMENT ON TABLE alert_rules IS '提醒规则：事件类型 → 级别 + 渠道 + 静默/聚合窗口';

CREATE TABLE alert_events (
    id           BIGSERIAL PRIMARY KEY,
    public_id    UUID         NOT NULL UNIQUE,
    user_id      BIGINT       NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_key    VARCHAR(160) NOT NULL,
    event_type   VARCHAR(48)  NOT NULL,
    level        VARCHAR(16)  NOT NULL,
    title        VARCHAR(200) NOT NULL,
    body         TEXT         NOT NULL,
    payload      TEXT,
    status       VARCHAR(16)  NOT NULL,
    attempts     INT          NOT NULL DEFAULT 0,
    delivery_note VARCHAR(500),
    aggregated_count INT      NOT NULL DEFAULT 1,
    read_at      TIMESTAMPTZ,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_alert_event_level CHECK (level IN ('INFO', 'WARN', 'CRITICAL')),
    CONSTRAINT ck_alert_event_status CHECK (status IN ('PENDING', 'SENT', 'PARTIAL', 'FAILED', 'INBOX_ONLY', 'SILENCED'))
);

COMMENT ON TABLE alert_events IS '提醒事件（唯一事实源）：站内信与外部渠道共用，event_key 去重';

CREATE INDEX idx_alert_events_user_created ON alert_events (user_id, created_at DESC);
CREATE INDEX idx_alert_events_key ON alert_events (user_id, event_key, created_at DESC);
CREATE INDEX idx_alert_events_unread ON alert_events (user_id, read_at);

CREATE TABLE alert_cursors (
    name    VARCHAR(64) PRIMARY KEY,
    last_id BIGINT      NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE alert_cursors IS '事件源游标（如 signals/orders 的已消费最大 id），供轮询器增量扫描';
