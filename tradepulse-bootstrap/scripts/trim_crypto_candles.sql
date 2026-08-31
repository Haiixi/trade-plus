-- 加密货币行情数据清理：删旧 CSV 导入、统一裁剪到时间窗口、清指标缓存、删孤儿标的
-- 用法：
--   psql <dsn> -v cutoff_days=365 -f trim_crypto_candles.sql
-- 说明：
--   - 只动 venue IN ('BINANCE','OKX') 的数据，A 股（venue='CN'）零影响
--   - 步骤 1-4 在一个事务内完成，任一步失败整体回滚
--   - 窗口扩展：调大 cutoff_days 后重跑即可（重复执行幂等）

\set ON_ERROR_STOP on

\echo '=== 预检：清理前各来源行数 ==='
SELECT venue, source, interval, count(*) AS rows,
       min(open_time)::date AS min_day, max(open_time)::date AS max_day
FROM candles
WHERE venue IN ('BINANCE','OKX')
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

\echo '=== 预检：窗口外行数（将被裁剪）==='
SELECT venue, count(*) AS rows_to_trim
FROM candles
WHERE venue IN ('BINANCE','OKX') AND open_time < now() - make_interval(days => :'cutoff_days')
GROUP BY 1;

BEGIN;

\echo '=== 步骤 1/4：删除旧 CSV 导入（source=BINANCE_CSV）==='
DELETE FROM candles WHERE source = 'BINANCE_CSV';

\echo '=== 步骤 2/4：裁剪窗口外自采数据 ==='
DELETE FROM candles
WHERE venue IN ('BINANCE','OKX')
  AND open_time < now() - make_interval(days => :'cutoff_days');

\echo '=== 步骤 3/4：清理加密标的指标缓存（后续由 recompute 重建）==='
DELETE FROM indicator_series
WHERE instrument_id IN (SELECT instrument_id FROM instruments WHERE venue IN ('BINANCE','OKX'));

\echo '=== 步骤 4/4：删除孤儿标的（无 K 线且业务表零引用）==='
WITH dead AS (
  SELECT i.instrument_id
  FROM instruments i
  WHERE i.venue IN ('BINANCE','OKX')
    AND NOT EXISTS (SELECT 1 FROM candles c WHERE c.instrument_id = i.instrument_id)
    -- 引用守卫：任何一张业务表还有引用就保留，打印出来人工决定
    AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM watchlist_items w WHERE w.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = i.instrument_id)
)
DELETE FROM instrument_categories WHERE instrument_id IN (SELECT instrument_id FROM dead);

WITH dead AS (
  SELECT i.id
  FROM instruments i
  WHERE i.venue IN ('BINANCE','OKX')
    AND NOT EXISTS (SELECT 1 FROM candles c WHERE c.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM watchlist_items w WHERE w.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = i.instrument_id)
)
DELETE FROM instruments WHERE id IN (SELECT id FROM dead);

COMMIT;

\echo '=== 收尾：回收空间与统计信息 ==='
VACUUM ANALYZE candles;
VACUUM ANALYZE indicator_series;
ANALYZE instruments;

\echo '=== 验证：清理后各来源行数 ==='
SELECT venue, source, interval, count(*) AS rows,
       min(open_time)::date AS min_day, max(open_time)::date AS max_day
FROM candles
WHERE venue IN ('BINANCE','OKX')
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

\echo '=== 验证：剩余 BINANCE_CSV 残留（应为 0）==='
SELECT count(*) AS csv_left FROM candles WHERE source = 'BINANCE_CSV';

\echo '=== 验证：无 K 线但因被引用而保留的标的（如有，人工决定是否处理）==='
SELECT i.instrument_id
FROM instruments i
WHERE i.venue IN ('BINANCE','OKX')
  AND NOT EXISTS (SELECT 1 FROM candles c WHERE c.instrument_id = i.instrument_id);
