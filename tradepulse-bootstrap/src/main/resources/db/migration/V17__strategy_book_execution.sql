-- Book execution subscription: bind a paper/live account and optionally a connection.

ALTER TABLE strategy_books
    ADD COLUMN execution_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN account_id BIGINT NULL REFERENCES accounts(id) ON DELETE SET NULL,
    ADD COLUMN execution_mode VARCHAR(16) NOT NULL DEFAULT 'PAPER',
    ADD COLUMN connection_id BIGINT NULL REFERENCES exchange_connections(id) ON DELETE SET NULL;

ALTER TABLE strategy_books
    ADD CONSTRAINT chk_strategy_books_execution_mode
        CHECK (execution_mode IN ('PAPER', 'LIVE'));

ALTER TABLE strategy_books
    ADD CONSTRAINT chk_strategy_books_execution_account
        CHECK (NOT execution_enabled OR account_id IS NOT NULL);

ALTER TABLE strategy_books
    ADD CONSTRAINT chk_strategy_books_execution_live
        CHECK (
            NOT execution_enabled
            OR execution_mode <> 'LIVE'
            OR connection_id IS NOT NULL
        );

COMMENT ON COLUMN strategy_books.execution_enabled IS 'true 时 fusion 信号由 execution_engine 下 NEW 单';
COMMENT ON COLUMN strategy_books.account_id IS '执行绑定账户；execution_enabled 时必填';
COMMENT ON COLUMN strategy_books.execution_mode IS 'PAPER | LIVE';
COMMENT ON COLUMN strategy_books.connection_id IS 'LIVE 时绑定的 ACTIVE exchange_connections';
