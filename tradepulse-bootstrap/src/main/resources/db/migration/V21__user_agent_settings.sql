CREATE TABLE user_agent_settings (
    user_id      BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    enabled      BOOLEAN NOT NULL DEFAULT FALSE,
    base_url     VARCHAR(512),
    api_key_enc  TEXT,
    model        VARCHAR(128),
    path         VARCHAR(256) DEFAULT '/v1/chat/completions',
    updated_at   TIMESTAMPTZ
);

COMMENT ON TABLE user_agent_settings IS '账号级 Agent LLM；api_key_enc 为 AES-GCM 密文，API 永不回显明文';
COMMENT ON COLUMN user_agent_settings.enabled IS 'false 或缺 baseUrl/密钥时 chat 走关键词路由';
COMMENT ON COLUMN user_agent_settings.path IS 'OpenAI 兼容补全路径，默认 /v1/chat/completions';
