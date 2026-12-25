-- 第 17 轮（AC-4 / D3「仅本交易」）：PAPER 持仓按交易任务归属。
--
-- 口径：
--   每个持仓行归属于形成它的成交订单上的 trade_task_id；执行引擎按
--   (account_id, instrument_id, allocation_id, direction, trade_task_id) 定位持仓份额，
--   同一资金桶、同一标的、同一方向允许多个交易各持一行。
--
-- NULL 含义：
--   trade_task_id 为 NULL 表示「归属未定」——升级前已存在的存量行，或由没有交易归属的
--   订单（旧信号路由、人工单）形成的行。不得按资金桶、策略、订阅或历史订单回填。
--
-- 约束口径：沿用 V49「引擎先查后写、单线程 claim」的约定，不加唯一约束，
-- 只加索引保证按交易归属查询的效率。

ALTER TABLE positions
    ADD COLUMN IF NOT EXISTS trade_task_id BIGINT REFERENCES trade_tasks (id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS ix_positions_trade_task ON positions (trade_task_id);

COMMENT ON COLUMN positions.trade_task_id IS '归属交易 id；NULL = 归属未定（升级前存量行，或由无交易归属的订单形成），不得按桶/策略/订阅/历史订单回填';
