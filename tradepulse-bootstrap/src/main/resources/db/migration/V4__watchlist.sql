CREATE TABLE watchlist_groups (
    id              BIGSERIAL PRIMARY KEY,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(64)  NOT NULL,
    sort_order      INT          NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, name)
);

COMMENT ON TABLE watchlist_groups IS '用户自选分组';
COMMENT ON COLUMN watchlist_groups.user_id IS '归属用户内部 id（来自 JWT principal，禁止客户端指定他人）';
COMMENT ON COLUMN watchlist_groups.name IS '分组名；每用户含系统创建的「默认」';
COMMENT ON COLUMN watchlist_groups.sort_order IS '侧栏/页内排序，越小越靠前';
COMMENT ON COLUMN watchlist_groups.created_at IS '创建时间';
COMMENT ON COLUMN watchlist_groups.updated_at IS '最后更新时间';

CREATE TABLE watchlist_items (
    id              BIGSERIAL PRIMARY KEY,
    group_id        BIGINT       NOT NULL REFERENCES watchlist_groups(id) ON DELETE CASCADE,
    instrument_id   VARCHAR(64)  NOT NULL,
    added_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (group_id, instrument_id)
);

COMMENT ON TABLE watchlist_items IS '自选分组成员';
COMMENT ON COLUMN watchlist_items.group_id IS '所属分组';
COMMENT ON COLUMN watchlist_items.instrument_id IS '标的对外 ID，应存在于 instruments';
COMMENT ON COLUMN watchlist_items.added_at IS '加入分组时间';

CREATE INDEX idx_watchlist_items_instrument ON watchlist_items (instrument_id);
