CREATE TABLE agent_chat_sessions (
    id         BIGSERIAL PRIMARY KEY,
    public_id  UUID NOT NULL UNIQUE,
    user_id    BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      VARCHAR(128) NOT NULL DEFAULT '新对话',
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_agent_chat_sessions_user_updated
    ON agent_chat_sessions (user_id, updated_at DESC);

CREATE TABLE agent_chat_messages (
    id         BIGSERIAL PRIMARY KEY,
    public_id  UUID NOT NULL UNIQUE,
    session_id BIGINT NOT NULL REFERENCES agent_chat_sessions(id) ON DELETE CASCADE,
    role       VARCHAR(16) NOT NULL,
    content    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_agent_chat_messages_session_created
    ON agent_chat_messages (session_id, created_at ASC);

COMMENT ON TABLE agent_chat_sessions IS 'Agent 工作台会话；属主隔离';
COMMENT ON TABLE agent_chat_messages IS 'Agent 会话消息 user|assistant';
COMMENT ON COLUMN agent_chat_messages.role IS 'user 或 assistant';
