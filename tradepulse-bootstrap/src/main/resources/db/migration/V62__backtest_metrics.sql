-- 回测验收指标（B41）：信号数、拒单率、平均 R、期望值、总 R、利润因子
ALTER TABLE backtest_results ADD COLUMN signal_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE backtest_results ADD COLUMN skipped_signals INTEGER NOT NULL DEFAULT 0;
ALTER TABLE backtest_results ADD COLUMN rejection_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE backtest_results ADD COLUMN rejection_rate NUMERIC(9, 6);
ALTER TABLE backtest_results ADD COLUMN average_r NUMERIC(18, 8);
ALTER TABLE backtest_results ADD COLUMN expectancy NUMERIC(18, 8);
ALTER TABLE backtest_results ADD COLUMN total_r NUMERIC(18, 8);
ALTER TABLE backtest_results ADD COLUMN profit_factor NUMERIC(18, 8);
ALTER TABLE backtest_results ADD COLUMN closed_pnls JSONB;

COMMENT ON COLUMN backtest_results.signal_count IS '回测期间产生的信号数';
COMMENT ON COLUMN backtest_results.skipped_signals IS '被跳过的信号数（数据缺口 / 冷却 / 权限等）';
COMMENT ON COLUMN backtest_results.rejection_count IS '被拒计划数';
COMMENT ON COLUMN backtest_results.rejection_rate IS '拒单率 0..1';
COMMENT ON COLUMN backtest_results.average_r IS '平均 R 倍数';
COMMENT ON COLUMN backtest_results.expectancy IS '期望值（R）';
COMMENT ON COLUMN backtest_results.total_r IS '总 R 倍数';
COMMENT ON COLUMN backtest_results.profit_factor IS '利润因子（总盈利 / 总亏损）';
COMMENT ON COLUMN backtest_results.closed_pnls IS '已平仓盈亏序列（可选，用于分布分析）';
