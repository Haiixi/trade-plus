CREATE TABLE exchange_connections (
    id               BIGSERIAL PRIMARY KEY,
    public_id        UUID         NOT NULL UNIQUE,
    user_id          BIGINT       NOT NULL REFERENCES users(id),
    venue            VARCHAR(32)  NOT NULL,
    network          VARCHAR(16)  NOT NULL,
    label            VARCHAR(128),
    permissions      VARCHAR(128) NOT NULL,
    status           VARCHAR(32)  NOT NULL,
    last_verified_at TIMESTAMPTZ,
    last_error       TEXT,
    created_at       TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE exchange_connections IS '用户交易所连接元数据（密钥在 exchange_secrets）';
COMMENT ON COLUMN exchange_connections.network IS 'MAINNET | TESTNET（base URL 切换）';
COMMENT ON COLUMN exchange_connections.permissions IS '声明权限，如 SPOT_READ,SPOT_TRADE；检测出提现权限一律拒绝 ACTIVE';
COMMENT ON COLUMN exchange_connections.status IS 'PENDING | ACTIVE | INVALID | REVOKED';

CREATE INDEX idx_exchange_connections_user ON exchange_connections (user_id, created_at DESC);

CREATE TABLE exchange_secrets (
    id              BIGSERIAL PRIMARY KEY,
    connection_id   BIGINT       NOT NULL UNIQUE REFERENCES exchange_connections(id) ON DELETE CASCADE,
    api_key_enc     TEXT         NOT NULL,
    api_secret_enc  TEXT         NOT NULL,
    passphrase_enc  TEXT
);

COMMENT ON TABLE exchange_secrets IS 'AES-GCM 密文（base64(iv||ciphertext||tag)）；仅 runtime_executor 与 Java 录入时可访问';
COMMENT ON COLUMN exchange_secrets.passphrase_enc IS 'OKX passphrase；Binance 为 NULL';
