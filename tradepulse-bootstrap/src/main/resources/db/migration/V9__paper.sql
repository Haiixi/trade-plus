CREATE TABLE accounts (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    mode            VARCHAR(16)  NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    currency        VARCHAR(16)  NOT NULL DEFAULT 'USDT',
    cash            NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE accounts IS '交易账户；本阶段仅 mode=PAPER';
COMMENT ON COLUMN accounts.mode IS 'PAPER | LIVE（P4）';
COMMENT ON COLUMN accounts.asset_class IS 'CN_STOCK | CRYPTO';
COMMENT ON COLUMN accounts.currency IS 'CN_STOCK→CNY；CRYPTO→USDT';
COMMENT ON COLUMN accounts.cash IS '可用现金';

CREATE INDEX idx_accounts_user ON accounts (user_id, created_at DESC);

CREATE TABLE positions (
    id              BIGSERIAL PRIMARY KEY,
    account_id      BIGINT       NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    instrument_id   VARCHAR(64)  NOT NULL,
    quantity        NUMERIC(36,18) NOT NULL DEFAULT 0,
    avg_price       NUMERIC(36,18) NOT NULL DEFAULT 0,
    strategy_id     BIGINT,
    UNIQUE (account_id, instrument_id)
);

COMMENT ON TABLE positions IS '持仓；本阶段手动单 strategy_id 恒 NULL；唯一按账户+标的';
COMMENT ON COLUMN positions.strategy_id IS '信号归因预留；手动单 NULL';

CREATE TABLE orders (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    account_id      BIGINT       NOT NULL REFERENCES accounts(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    side            VARCHAR(16)  NOT NULL,
    quantity        NUMERIC(36,18) NOT NULL,
    price           NUMERIC(36,18) NOT NULL,
    status          VARCHAR(32)  NOT NULL,
    mode            VARCHAR(16)  NOT NULL,
    strategy_id     BIGINT,
    book_id         BIGINT,
    client_order_id VARCHAR(64)  NOT NULL UNIQUE,
    venue           VARCHAR(32),
    reject_reason   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE orders IS '订单；NEW 由 Java 创建，execution engine 认领撮合';
COMMENT ON COLUMN orders.status IS 'NEW | FILLED | REJECTED | CANCELLED';
COMMENT ON COLUMN orders.price IS '手动单指定成交价（必填）';
COMMENT ON COLUMN orders.client_order_id IS '幂等键';
COMMENT ON COLUMN orders.mode IS 'PAPER | LIVE';

CREATE INDEX idx_orders_new ON orders (id) WHERE status = 'NEW';
CREATE INDEX idx_orders_account ON orders (account_id, created_at DESC);

CREATE TABLE fills (
    id              BIGSERIAL PRIMARY KEY,
    order_id        BIGINT       NOT NULL REFERENCES orders(id),
    quantity        NUMERIC(36,18) NOT NULL,
    price           NUMERIC(36,18) NOT NULL,
    fee             NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE fills IS '成交记录；PAPER 每单一笔立即全成';
