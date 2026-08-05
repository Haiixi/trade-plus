CREATE TABLE instruments (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL UNIQUE,
    asset_class     VARCHAR(32)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    symbol          VARCHAR(64)  NOT NULL,
    name            VARCHAR(128) NOT NULL DEFAULT '',
    base_currency   VARCHAR(32),
    quote_currency  VARCHAR(32),
    product_type    VARCHAR(32)  NOT NULL DEFAULT 'SPOT',
    status          VARCHAR(32)  NOT NULL DEFAULT 'ACTIVE',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE instruments IS '可交易/可研究标的主数据（A 股与加密现货共用）';
COMMENT ON COLUMN instruments.id IS '内部自增主键；仅服务端 FK 使用';
COMMENT ON COLUMN instruments.instrument_id IS '对外稳定 ID，格式 {VENUE}:{PRODUCT}:{SYMBOL}，如 BINANCE:SPOT:BTCUSDT、CN:SPOT:600519.SH';
COMMENT ON COLUMN instruments.asset_class IS '资产类别：CN_STOCK | CRYPTO';
COMMENT ON COLUMN instruments.venue IS '数据/交易场所：BINANCE | OKX | CN 等';
COMMENT ON COLUMN instruments.symbol IS '场所内符号：BTCUSDT、600519.SH 等';
COMMENT ON COLUMN instruments.name IS '展示名称：贵州茅台、Bitcoin 等';
COMMENT ON COLUMN instruments.base_currency IS '基础币/标的侧；A 股可空或由 symbol 承担语义';
COMMENT ON COLUMN instruments.quote_currency IS '计价币：USDT、CNY 等；A 股可为 CNY';
COMMENT ON COLUMN instruments.product_type IS '产品类型；P1 固定 SPOT';
COMMENT ON COLUMN instruments.status IS 'ACTIVE | DELISTED | HIDDEN';
COMMENT ON COLUMN instruments.created_at IS '创建时间';
COMMENT ON COLUMN instruments.updated_at IS '最后更新时间';

CREATE INDEX idx_instruments_asset_class ON instruments (asset_class);
CREATE INDEX idx_instruments_symbol ON instruments (symbol);

CREATE TABLE categories (
    id              BIGSERIAL PRIMARY KEY,
    category_id     VARCHAR(64)  NOT NULL UNIQUE,
    scope           VARCHAR(16)  NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    owner_user_id   BIGINT       REFERENCES users(id),
    name            VARCHAR(64)  NOT NULL,
    slug            VARCHAR(64)  NOT NULL,
    description     VARCHAR(256) NOT NULL DEFAULT '',
    sort_order      INT          NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_categories_scope_owner CHECK (
        (scope = 'SYSTEM' AND owner_user_id IS NULL)
        OR (scope = 'USER' AND owner_user_id IS NOT NULL)
    )
);

COMMENT ON TABLE categories IS '标的分类（系统/用户）；与 instruments 多对多；每个分类绑定单一 asset_class';
COMMENT ON COLUMN categories.category_id IS '对外稳定 ID，如 SYS:CN_STOCK:baijiu、USR:{userId}:watch-theme-1';
COMMENT ON COLUMN categories.scope IS 'SYSTEM | USER';
COMMENT ON COLUMN categories.asset_class IS 'CN_STOCK | CRYPTO；成员标的必须同属该市场';
COMMENT ON COLUMN categories.owner_user_id IS 'USER 分类归属用户；SYSTEM 必须为空';
COMMENT ON COLUMN categories.name IS '展示名：白酒、半导体、DeFi 等';
COMMENT ON COLUMN categories.slug IS '同 scope+asset_class(+owner) 下唯一短名，便于 Agent/导入引用';
COMMENT ON COLUMN categories.description IS '可选说明，供 Agent/UI 展示';
COMMENT ON COLUMN categories.sort_order IS '列表排序，越小越靠前';

CREATE UNIQUE INDEX uq_categories_system_slug
    ON categories (asset_class, slug) WHERE scope = 'SYSTEM';
CREATE UNIQUE INDEX uq_categories_user_slug
    ON categories (owner_user_id, asset_class, slug) WHERE scope = 'USER';
CREATE INDEX idx_categories_asset_scope ON categories (asset_class, scope);

CREATE TABLE instrument_categories (
    id              BIGSERIAL PRIMARY KEY,
    category_id     VARCHAR(64)  NOT NULL REFERENCES categories(category_id) ON DELETE CASCADE,
    instrument_id   VARCHAR(64)  NOT NULL,
    source          VARCHAR(64)  NOT NULL DEFAULT 'MANUAL',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, instrument_id)
);

COMMENT ON TABLE instrument_categories IS '分类与标的多对多关联';
COMMENT ON COLUMN instrument_categories.category_id IS '对应 categories.category_id';
COMMENT ON COLUMN instrument_categories.instrument_id IS '对应 instruments.instrument_id；应用层校验 asset_class 一致';
COMMENT ON COLUMN instrument_categories.source IS '关联来源：MANUAL | CSV_IMPORT | SQL_IMPORT | AGENT（后期）';
COMMENT ON COLUMN instrument_categories.created_at IS '加入分类时间';

CREATE INDEX idx_instrument_categories_instrument
    ON instrument_categories (instrument_id);

CREATE TABLE candles (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL,
    venue           VARCHAR(32)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    open_time       TIMESTAMPTZ  NOT NULL,
    open            NUMERIC(36, 18) NOT NULL,
    high            NUMERIC(36, 18) NOT NULL,
    low             NUMERIC(36, 18) NOT NULL,
    close           NUMERIC(36, 18) NOT NULL,
    volume          NUMERIC(36, 18) NOT NULL,
    source          VARCHAR(64)  NOT NULL,
    as_of           TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (instrument_id, venue, interval, open_time)
);

COMMENT ON TABLE candles IS 'K 线 OHLCV；金额用 NUMERIC 避免浮点误差';
COMMENT ON COLUMN candles.instrument_id IS '对应 instruments.instrument_id';
COMMENT ON COLUMN candles.venue IS '该根 K 线来源场所（可与 instrument.venue 一致）';
COMMENT ON COLUMN candles.interval IS '周期：1d | 1w | 1M | 1y（P1 不含分钟/分时）';
COMMENT ON COLUMN candles.open_time IS 'K 线开盘时间（UTC 存储，展示按市场解释）';
COMMENT ON COLUMN candles.open IS '开盘价';
COMMENT ON COLUMN candles.high IS '最高价';
COMMENT ON COLUMN candles.low IS '最低价';
COMMENT ON COLUMN candles.close IS '收盘价';
COMMENT ON COLUMN candles.volume IS '成交量（股/张/币数量，单位随市场约定）';
COMMENT ON COLUMN candles.source IS '数据来源标识：BINANCE_REST | OKX_REST | CSV_IMPORT | …';
COMMENT ON COLUMN candles.as_of IS '该数据在源侧的生效/采集时间，供 UI「更新于」展示';
COMMENT ON COLUMN candles.created_at IS '写入本库时间';

CREATE INDEX idx_candles_lookup
    ON candles (instrument_id, venue, interval, open_time DESC);

CREATE TABLE indicator_series (
    id              BIGSERIAL PRIMARY KEY,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    indicator       VARCHAR(32)  NOT NULL,
    params_hash     VARCHAR(64)  NOT NULL,
    open_time       TIMESTAMPTZ  NOT NULL,
    values_json     JSONB        NOT NULL,
    source          VARCHAR(64)  NOT NULL DEFAULT 'COMPUTED',
    as_of           TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (instrument_id, interval, indicator, params_hash, open_time)
);

COMMENT ON TABLE indicator_series IS '后端计算的指标点位缓存（按 bar）';
COMMENT ON COLUMN indicator_series.instrument_id IS '对应 instruments.instrument_id';
COMMENT ON COLUMN indicator_series.interval IS '与 candles.interval 一致';
COMMENT ON COLUMN indicator_series.indicator IS '指标名：MA | BOLL | MACD | KDJ';
COMMENT ON COLUMN indicator_series.params_hash IS '参数指纹，如 MA_5_10_20 / MACD_12_26_9';
COMMENT ON COLUMN indicator_series.open_time IS '与对应 K 线 open_time 对齐';
COMMENT ON COLUMN indicator_series.values_json IS '该时刻指标值，如 {"ma5":..} 或 {"dif":..,"dea":..,"hist":..}';
COMMENT ON COLUMN indicator_series.source IS '固定 COMPUTED，或带算法版本前缀';
COMMENT ON COLUMN indicator_series.as_of IS '基于所用 candles 计算出的时间戳（通常取所用最后一根 as_of）';
COMMENT ON COLUMN indicator_series.created_at IS '写入本库时间';

CREATE INDEX idx_indicator_lookup
    ON indicator_series (instrument_id, interval, indicator, params_hash, open_time DESC);
