-- 模拟盘做空与杠杆（需求 A12 第 1 轮）的持仓保证金模型。
--
-- 口径（按设计文档的规划假设，尚未经用户确认）：
--   逐仓，每个持仓单独占用保证金；同一资金桶、同一标的允许多头与空头各一行、互不抵消；
--   仅加密货币账户可开空和使用杠杆（1..10 倍）；PAPER 费用为 0。
--
-- NULL 含义：
--   liquidation_price 为 NULL 表示尚未计算强平价（历史持仓，或未经保证金路径写入的行）。
--
-- 回填口径：存量持仓全部是 1 倍多头，保证金等于持仓成本，即
--   margin = GREATEST(quantity, 0) * avg_price。

ALTER TABLE positions
    ADD COLUMN direction         VARCHAR(8)     NOT NULL DEFAULT 'LONG',
    ADD COLUMN leverage          INTEGER        NOT NULL DEFAULT 1,
    ADD COLUMN margin            NUMERIC(36, 18) NOT NULL DEFAULT 0,
    ADD COLUMN liquidation_price NUMERIC(36, 18);

UPDATE positions SET margin = GREATEST(quantity, 0) * avg_price;

ALTER TABLE positions
    ADD CONSTRAINT ck_positions_direction CHECK (direction IN ('LONG', 'SHORT')),
    ADD CONSTRAINT ck_positions_leverage CHECK (leverage BETWEEN 1 AND 10),
    ADD CONSTRAINT ck_positions_margin CHECK (margin >= 0);

COMMENT ON COLUMN positions.direction IS '方向：LONG 做多 | SHORT 做空；旧持仓回填 LONG';
COMMENT ON COLUMN positions.leverage IS '杠杆倍数 1..10；旧持仓回填 1';
COMMENT ON COLUMN positions.margin IS '该持仓占用的保证金；旧持仓回填数量×均价';
COMMENT ON COLUMN positions.liquidation_price IS '强平价（名义价格）；NULL = 尚未计算';
