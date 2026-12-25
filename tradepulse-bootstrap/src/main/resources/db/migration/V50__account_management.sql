-- 账户管理升级（需求 docs/references/requirements/2026-12-09-account-trade-management-requirements.md §2 / §4）：
-- 账户加「类别 / 模式 / 状态」维度，支持冻结、金额流水与交易所授权绑定；
-- 存量账户全部是系统内模拟账本，按定义迁移为「自有账户」，行为不变。

ALTER TABLE accounts
    ADD COLUMN category VARCHAR(16) NOT NULL DEFAULT 'OWN',
    ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    ADD COLUMN venue VARCHAR(32),
    ADD COLUMN balance_source VARCHAR(16) NOT NULL DEFAULT 'SYSTEM',
    ADD COLUMN notes VARCHAR(500),
    ADD COLUMN frozen_at TIMESTAMPTZ,
    ADD COLUMN frozen_reason VARCHAR(255),
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- 默认值是 NOW()，存量行回填为创建时间
UPDATE accounts SET updated_at = created_at;

COMMENT ON COLUMN accounts.category IS '账户类别：OWN 自有 | CRYPTO 币圈 | A_SHARE A股（暂未开放）';
COMMENT ON COLUMN accounts.status IS '账户状态：ACTIVE 正常 | FROZEN 冻结';
COMMENT ON COLUMN accounts.venue IS '交易所：BINANCE | OKX | OKX_DEMO | DEEPCOIN；仅币圈账户';
COMMENT ON COLUMN accounts.balance_source IS '余额来源：SYSTEM 系统账本 | MANUAL 手动录入 | EXCHANGE 交易所同步';
COMMENT ON COLUMN accounts.notes IS '备注（≤500 字）';
COMMENT ON COLUMN accounts.frozen_at IS '冻结时间；NULL = 未冻结';
COMMENT ON COLUMN accounts.frozen_reason IS '冻结原因（≤255 字）';
COMMENT ON COLUMN accounts.updated_at IS '最后更新时间';

ALTER TABLE accounts ADD CONSTRAINT chk_accounts_category
    CHECK (category IN ('OWN', 'CRYPTO', 'A_SHARE'));
ALTER TABLE accounts ADD CONSTRAINT chk_accounts_status
    CHECK (status IN ('ACTIVE', 'FROZEN'));
ALTER TABLE accounts ADD CONSTRAINT chk_accounts_balance_source
    CHECK (balance_source IN ('SYSTEM', 'MANUAL', 'EXCHANGE'));
-- 一致性：CRYPTO 账户必须是加密货币市场；A_SHARE 账户必须是 A 股市场；
-- 实盘账户必须是币圈账户且已选交易所
ALTER TABLE accounts ADD CONSTRAINT chk_accounts_category_consistency
    CHECK (
        (category <> 'CRYPTO' OR asset_class = 'CRYPTO')
        AND (category <> 'A_SHARE' OR asset_class = 'CN_STOCK')
        AND (mode <> 'LIVE' OR (category = 'CRYPTO' AND venue IS NOT NULL))
    );

-- 交易所连接绑定账户：一个实盘币圈账户绑定一个连接（一对一，Q-8）
ALTER TABLE exchange_connections
    ADD COLUMN account_id BIGINT REFERENCES accounts (id) ON DELETE CASCADE;

COMMENT ON COLUMN exchange_connections.account_id IS '绑定的账户 id；NULL = 未绑定（设置页用户级连接）';

CREATE UNIQUE INDEX uq_exchange_connections_account
    ON exchange_connections (account_id) WHERE account_id IS NOT NULL;

-- 账户资金流水：入金 / 出金 / 重置 / 期初，每笔记变动额与变动后余额
CREATE TABLE account_cash_ledger (
    id            BIGSERIAL PRIMARY KEY,
    account_id    BIGINT         NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    user_id       BIGINT         NOT NULL,
    type          VARCHAR(16)    NOT NULL CHECK (type IN ('OPENING', 'INITIAL', 'DEPOSIT', 'WITHDRAW', 'RESET')),
    amount        NUMERIC(36, 18) NOT NULL,
    balance_after NUMERIC(36, 18) NOT NULL,
    note          VARCHAR(255),
    created_at    TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE account_cash_ledger IS '账户资金流水；OPENING 迁移期初 / INITIAL 创建期初 / DEPOSIT 入金 / WITHDRAW 出金 / RESET 重置';
COMMENT ON COLUMN account_cash_ledger.account_id IS '账户 id，随账户级联删除';
COMMENT ON COLUMN account_cash_ledger.user_id IS '所属用户 id';
COMMENT ON COLUMN account_cash_ledger.type IS '流水类型：OPENING | INITIAL | DEPOSIT | WITHDRAW | RESET';
COMMENT ON COLUMN account_cash_ledger.amount IS '带符号的变动额；RESET 为新余额减旧余额';
COMMENT ON COLUMN account_cash_ledger.balance_after IS '变动后现金余额';
COMMENT ON COLUMN account_cash_ledger.note IS '备注（≤255 字）';
COMMENT ON COLUMN account_cash_ledger.created_at IS '流水时间';

CREATE INDEX ix_account_cash_ledger_account
    ON account_cash_ledger (account_id, created_at DESC);
CREATE INDEX ix_account_cash_ledger_user
    ON account_cash_ledger (user_id, created_at DESC);

-- 存量账户：每户插一条迁移期初（amount = balance_after = 当前现金）
INSERT INTO account_cash_ledger (account_id, user_id, type, amount, balance_after, note)
SELECT id, user_id, 'OPENING', cash, cash, '迁移期初'
FROM accounts;
