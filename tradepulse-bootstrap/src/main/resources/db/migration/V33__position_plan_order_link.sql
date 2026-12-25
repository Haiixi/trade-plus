-- M1 收尾：计划执行后记录实际订单（V30 已建 position_plans）

ALTER TABLE position_plans ADD COLUMN IF NOT EXISTS order_public_id UUID;

COMMENT ON COLUMN position_plans.order_public_id IS '执行后生成的订单 publicId（PAPER/LIVE 一致）';

CREATE INDEX IF NOT EXISTS idx_position_plans_order ON position_plans (order_public_id);
