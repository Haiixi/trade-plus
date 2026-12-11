-- 趋势 + SMC 区域（Zone）模型与计划/信号归因（B06-B19）
CREATE TABLE zones (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID          NOT NULL UNIQUE,
    instrument_id   VARCHAR(64)   NOT NULL,
    interval        VARCHAR(16)   NOT NULL,
    zone_type       VARCHAR(24)   NOT NULL,
    direction       VARCHAR(8)    NOT NULL,
    top             NUMERIC(28, 10) NOT NULL,
    bottom          NUMERIC(28, 10) NOT NULL,
    anchor_time     TIMESTAMPTZ   NOT NULL,
    confirmed_at    TIMESTAMPTZ   NOT NULL,
    status          VARCHAR(16)   NOT NULL,
    source          VARCHAR(24)   NOT NULL DEFAULT 'SMC',
    strength        NUMERIC(10, 6),
    meta            JSONB         NOT NULL DEFAULT '{}'::jsonb,
    anchor_index    INTEGER,
    confirm_index   INTEGER,
    expires_at      TIMESTAMPTZ,
    invalidated_at  TIMESTAMPTZ,
    created_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ   NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_zones_natural
        UNIQUE (instrument_id, interval, zone_type, anchor_time, source),
    CONSTRAINT ck_zones_type
        CHECK (zone_type IN ('ORDER_BLOCK', 'FVG', 'SWING', 'STRUCTURE')),
    CONSTRAINT ck_zones_direction
        CHECK (direction IN ('BULL', 'BEAR')),
    CONSTRAINT ck_zones_status
        CHECK (status IN ('PROVISIONAL', 'ACTIVE', 'MITIGATED', 'INVALIDATED', 'EXPIRED')),
    CONSTRAINT ck_zones_prices CHECK (top > bottom AND bottom > 0)
);

CREATE INDEX idx_zones_lookup
    ON zones (instrument_id, interval, status, direction, confirmed_at DESC);
CREATE INDEX idx_zones_status ON zones (status);

COMMENT ON TABLE zones IS 'SMC 区域事实表；Python 共享纯函数计算并幂等落库，Java/前端只读';
COMMENT ON COLUMN zones.public_id IS '确定性 UUIDv5（instrument|interval|zone_type|anchor_time|source），可跨重放稳定';
COMMENT ON COLUMN zones.meta IS '形成事件/有效性等扩展信息（zoneKey、expiresIndex 等）';

ALTER TABLE signals ADD COLUMN zone_id BIGINT REFERENCES zones(id);
COMMENT ON COLUMN signals.zone_id IS '产生信号时引用的区域（payload.zone_id 为区域 public_id）';

ALTER TABLE position_plans ADD COLUMN stop_source VARCHAR(16);
COMMENT ON COLUMN position_plans.stop_source IS '止损来源：ZONE | MANUAL | ATR';
