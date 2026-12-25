-- 需求 §6.1 第 4 条：AUTO 的所有订单必须带 autoExecuted=true 标记与预检快照，便于事后追责与复盘

ALTER TABLE orders ADD COLUMN auto_executed BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN orders.auto_executed IS 'TRUE = 由 auto-execute（AUTO / AUTO_LIMITED）自动下单；人工确认执行与直接下单为 FALSE';
