-- 模拟盘做空与杠杆（需求 A12 第 1 轮）的订单与成交模型。
--
-- 口径（按设计文档的规划假设，尚未经用户确认）：
--   逐仓；同一资金桶、同一标的允许 LONG 与 SHORT 各一行持仓；仅加密货币账户可开空和使用杠杆
--   （1..10 倍）；PAPER 的手续费、资金费率、借币费均为 0。A 股保持现货（只能做多、1 倍）。
--
-- NULL 含义：
--   orders.position_effect 为 NULL 表示旧订单 / 调用方未传开平语义，执行引擎按
--     「买入=开多、卖出=平多」推断，不会隐式开空；
--   orders.margin 为 NULL 表示尚未成交（或该订单是平仓单，平仓不改写该列）；
--   fills.direction / position_effect / leverage 为 NULL 表示未迁移前写入的历史成交。
--
-- 回填口径：存量订单全部是多头现货；direction / leverage / order_source 由默认值覆盖，
--   auto_executed = TRUE 的历史自动执行订单标记为 PLAN 来源。

ALTER TABLE orders
    ADD COLUMN direction       VARCHAR(8)  NOT NULL DEFAULT 'LONG',
    ADD COLUMN position_effect VARCHAR(8),
    ADD COLUMN leverage        INTEGER     NOT NULL DEFAULT 1,
    ADD COLUMN margin          NUMERIC(36, 18),
    ADD COLUMN order_source    VARCHAR(16) NOT NULL DEFAULT 'MANUAL';

ALTER TABLE fills
    ADD COLUMN direction       VARCHAR(8),
    ADD COLUMN position_effect VARCHAR(8),
    ADD COLUMN leverage        INTEGER;

UPDATE orders SET order_source = 'PLAN' WHERE auto_executed = TRUE;

ALTER TABLE orders
    ADD CONSTRAINT ck_orders_direction CHECK (direction IN ('LONG', 'SHORT')),
    ADD CONSTRAINT ck_orders_position_effect
        CHECK (position_effect IS NULL OR position_effect IN ('OPEN', 'CLOSE')),
    ADD CONSTRAINT ck_orders_leverage CHECK (leverage BETWEEN 1 AND 10),
    ADD CONSTRAINT ck_orders_margin CHECK (margin IS NULL OR margin >= 0),
    ADD CONSTRAINT ck_orders_order_source
        CHECK (order_source IN ('MANUAL', 'PLAN', 'LIQUIDATION'));

COMMENT ON COLUMN orders.direction IS '方向：LONG 做多 | SHORT 做空；旧订单回填 LONG';
COMMENT ON COLUMN orders.position_effect IS '开平：OPEN 开仓 | CLOSE 平仓；NULL = 旧订单/未传，引擎按买入开多、卖出平多推断';
COMMENT ON COLUMN orders.leverage IS '杠杆倍数 1..10；旧订单回填 1';
COMMENT ON COLUMN orders.margin IS '开仓成交占用的保证金（名义÷杠杆）；NULL = 未成交或平仓单';
COMMENT ON COLUMN orders.order_source IS '订单来源：MANUAL 手动 | PLAN 计划自动执行 | LIQUIDATION 强平；旧自动执行单回填 PLAN';

COMMENT ON COLUMN fills.direction IS '成交方向 LONG | SHORT；历史成交为 NULL';
COMMENT ON COLUMN fills.position_effect IS '成交开平 OPEN | CLOSE；历史成交为 NULL';
COMMENT ON COLUMN fills.leverage IS '成交杠杆 1..10；历史成交为 NULL';
