CREATE TABLE users (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID NOT NULL UNIQUE,
    email           VARCHAR(320) NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,
    role            VARCHAR(32) NOT NULL,
    status          VARCHAR(32) NOT NULL,
    token_version   INT NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE refresh_sessions (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT NOT NULL REFERENCES users(id),
    token_hash      VARCHAR(128) NOT NULL UNIQUE,
    expires_at      TIMESTAMPTZ NOT NULL,
    revoked_at      TIMESTAMPTZ NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    user_agent      VARCHAR(512) NULL,
    ip              VARCHAR(64) NULL
);

CREATE INDEX idx_refresh_sessions_user_id ON refresh_sessions(user_id);

INSERT INTO users (public_id, email, password_hash, role, status, token_version)
SELECT '11111111-1111-1111-1111-111111111111'::uuid,
       'guojiawei@tradepulse.local',
       '$2a$10$dKtVzC9uB8paEp6YvDqWX.95hQ1qVMgtKsTH4tdFDbaccP8S/er/y',
       'USER',
       'ACTIVE',
       0
WHERE NOT EXISTS (
    SELECT 1 FROM users WHERE email = 'guojiawei@tradepulse.local'
);
