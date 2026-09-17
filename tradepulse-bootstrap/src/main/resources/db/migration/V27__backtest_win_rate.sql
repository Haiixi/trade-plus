-- 回测胜率：全仓翻转模型下每笔 SELL 平掉上一笔 BUY，平仓价高于开仓价记一次盈利
ALTER TABLE backtest_results
    ADD COLUMN IF NOT EXISTS win_count integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS closed_trades integer NOT NULL DEFAULT 0;
