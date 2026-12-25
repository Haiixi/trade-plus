-- 策略角色与多周期绑定（B34/B35）
ALTER TABLE strategies ADD COLUMN strategy_role VARCHAR(24);
ALTER TABLE strategies ADD COLUMN strategy_group VARCHAR(64);
ALTER TABLE strategies ADD COLUMN timeframe_role VARCHAR(16);

ALTER TABLE strategies ADD CONSTRAINT ck_strategies_role
    CHECK (strategy_role IS NULL OR strategy_role IN ('TREND', 'STRUCTURE', 'TREND_STRUCTURE'));
ALTER TABLE strategies ADD CONSTRAINT ck_strategies_timeframe_role
    CHECK (timeframe_role IS NULL OR timeframe_role IN ('EXECUTION', 'MTF', 'HTF'));

CREATE INDEX idx_strategies_group ON strategies (strategy_group);

COMMENT ON COLUMN strategies.strategy_role IS '策略角色：TREND（纯趋势）/ STRUCTURE（纯结构 SMC）/ TREND_STRUCTURE（融合）';
COMMENT ON COLUMN strategies.strategy_group IS '多周期策略组；同组可挂执行/MTF/HTF 三个周期';
COMMENT ON COLUMN strategies.timeframe_role IS '该策略在组内的周期角色：EXECUTION / MTF / HTF';
