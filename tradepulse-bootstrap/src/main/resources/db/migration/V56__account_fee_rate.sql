-- 账户手续费率（需求 A02：按账户配置手续费率，仅用于仓位估算）：
-- 每边单一费率，NULL = 未设置，计算时回退默认 0.0005（0.05%/边）；
-- 不真实扣减现金、不回填历史成交。取值必须是 [0, 1) 的十进制，最多 8 位小数。

ALTER TABLE accounts ADD COLUMN fee_rate NUMERIC(12, 8);

COMMENT ON COLUMN accounts.fee_rate IS '账户手续费率（每边，0 ≤ fee_rate < 1）；NULL = 未设置，估算回退默认 0.0005';

ALTER TABLE accounts ADD CONSTRAINT chk_accounts_fee_rate
    CHECK (fee_rate IS NULL OR (fee_rate >= 0 AND fee_rate < 1));
