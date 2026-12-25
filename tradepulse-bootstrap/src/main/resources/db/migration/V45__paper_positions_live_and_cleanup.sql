-- V45: 模拟盘持仓实时视图与清理（需求 §16.4 / §16.6，2026-12-07）
-- 1) accounts.test_account：测试账户标记，为 TRUE 的模拟账户允许强制删除持仓、连同持仓删除账户；
-- 2) paper_audits：模拟盘清理审计（独立表——execution_audits 随账户级联删除，无法在账户删除后回溯）。

ALTER TABLE accounts ADD COLUMN IF NOT EXISTS test_account BOOLEAN NOT NULL DEFAULT FALSE;
COMMENT ON COLUMN accounts.test_account IS '测试账户标记（需求 §16.6）：为 TRUE 的模拟账户允许强制删除持仓、连同持仓删除账户';

-- 既有模拟账户回填：名称命中测试前缀 / 含「测试」/ 名为 agent-paper / 未命名。
-- 回填是有意为之：让 8 月接口测试遗留的测试账户能在界面上直接清理（真实账户不受影响）。
UPDATE accounts
   SET test_account = TRUE
 WHERE mode = 'PAPER'
   AND (name ~* '^(e2e-|chart-ref-|test|smoke-|pytest-)'
        OR name LIKE '%测试%'
        OR name = 'agent-paper'
        OR name = '');

CREATE TABLE paper_audits (
    id                BIGSERIAL PRIMARY KEY,
    user_id           BIGINT       NOT NULL,
    account_public_id UUID         NOT NULL,
    account_name      VARCHAR(64),
    action            VARCHAR(32)  NOT NULL,
    detail            VARCHAR(1000),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE paper_audits IS '模拟盘清理审计（需求 §16.6）：测试账户标记 / 平仓前置校验外的强制删除留痕；用 public_id 而非外键引用账户，账户删除后仍可回溯';
COMMENT ON COLUMN paper_audits.user_id IS '所属用户（无外键：审计独立于用户与账户存活）';
COMMENT ON COLUMN paper_audits.account_public_id IS '账户 public_id（账户删除后行保留，供回溯）';
COMMENT ON COLUMN paper_audits.account_name IS '操作时的账户名快照';
COMMENT ON COLUMN paper_audits.action IS 'TEST_ACCOUNT_MARK | TEST_ACCOUNT_UNMARK | POSITION_FORCE_DELETE | ACCOUNT_FORCE_DELETE';
COMMENT ON COLUMN paper_audits.detail IS '人工可读明细：标的 / 数量 / 均价 / 现金等快照';

CREATE INDEX idx_paper_audits_user_created ON paper_audits (user_id, created_at DESC);
CREATE INDEX idx_paper_audits_account ON paper_audits (account_public_id);
