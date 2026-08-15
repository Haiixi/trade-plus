CREATE TABLE strategy_books (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(128) NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    fusion_policy   VARCHAR(32)  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE strategy_books IS '策略融合 Book；本刀仅 CRUD，不写融合 signals';
COMMENT ON COLUMN strategy_books.fusion_policy IS 'WEIGHT | PRIORITY | VOTE | SAME_DIRECTION_SUM | CONFLICT_DROP';
COMMENT ON COLUMN strategy_books.asset_class IS 'CN_STOCK | CRYPTO；成员策略须同资产线';

CREATE INDEX idx_strategy_books_user ON strategy_books (user_id, created_at DESC);

CREATE TABLE strategy_book_members (
    id              BIGSERIAL PRIMARY KEY,
    book_id         BIGINT       NOT NULL REFERENCES strategy_books(id) ON DELETE CASCADE,
    strategy_id     BIGINT       NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    sort_order      INT          NOT NULL DEFAULT 0,
    weight          NUMERIC(18,8) NOT NULL DEFAULT 1,
    UNIQUE (book_id, strategy_id)
);

COMMENT ON TABLE strategy_book_members IS 'Book 成员；weight/sort_order 供后续融合使用';

CREATE INDEX idx_strategy_book_members_book ON strategy_book_members (book_id, sort_order);
