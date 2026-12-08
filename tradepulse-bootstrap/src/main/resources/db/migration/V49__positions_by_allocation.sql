-- 持仓按资金桶隔离：同一标的允许不同桶各持一行。
-- 唯一性交给执行引擎的「先查后写」（单线程 claim），改用索引保证查询效率。
ALTER TABLE positions DROP CONSTRAINT IF EXISTS positions_account_id_instrument_id_key;

CREATE INDEX IF NOT EXISTS ix_positions_allocation_instrument
    ON positions (allocation_id, instrument_id);

CREATE INDEX IF NOT EXISTS ix_positions_account_instrument
    ON positions (account_id, instrument_id);
