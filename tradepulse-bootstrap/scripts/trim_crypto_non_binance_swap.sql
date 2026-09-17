-- 加密标的精简：只保留币安 USDT 本位永续 BTC-USDT / ETH-USDT
-- 用法：
--   psql <dsn> -f trim_crypto_non_binance_swap.sql
-- ⚠️ 前置条件：先停掉东京节点多余采集实例（binance-spot / okx-swap / okx-spot），
--    否则它们每 5 分钟对账会把 OKX/现货标的与 K 线重新灌回。
-- 删除范围：
--   - venue <> 'BINANCE'（OKX 全部）
--   - product_type <> 'SWAP'（现货全部）
--   - SWAP 但 symbol 不在保留清单
--   注意：币安 SWAP 的 symbol 是连字符格式 'BTC-USDT' / 'ETH-USDT'（instrument_id 为
--   BINANCE:SWAP:BTC-USDT），现货才是 'BTCUSDT'。要扩展保留标的先改下面的 keep CTE。
-- 保护：
--   - 被 signals / orders / positions / backtest_jobs / strategy_subscriptions 引用的标的跳过并打印，
--     需人工先下线对应订阅/策略后再重跑（幂等）
-- 关联清理：
--   - candles / indicator_series / instrument_categories / watchlist_items 随标的一并删除

\set ON_ERROR_STOP on

WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
)
SELECT 'keep' AS bucket, count(*) AS instruments FROM instruments i
WHERE i.asset_class = 'CRYPTO' AND i.venue = 'BINANCE' AND i.product_type = 'SWAP'
  AND i.symbol IN (SELECT symbol FROM keep)
UNION ALL
SELECT 'doomed', count(*) FROM instruments i
WHERE i.asset_class = 'CRYPTO'
  AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep));

BEGIN;

WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
), doomed AS (
  SELECT i.instrument_id
  FROM instruments i
  WHERE i.asset_class = 'CRYPTO'
    AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep))
), deletable AS (
  SELECT d.instrument_id
  FROM doomed d
  WHERE NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = d.instrument_id)
)
DELETE FROM candles WHERE instrument_id IN (SELECT instrument_id FROM deletable);

WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
), doomed AS (
  SELECT i.instrument_id
  FROM instruments i
  WHERE i.asset_class = 'CRYPTO'
    AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep))
), deletable AS (
  SELECT d.instrument_id
  FROM doomed d
  WHERE NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = d.instrument_id)
)
DELETE FROM indicator_series WHERE instrument_id IN (SELECT instrument_id FROM deletable);

WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
), doomed AS (
  SELECT i.instrument_id
  FROM instruments i
  WHERE i.asset_class = 'CRYPTO'
    AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep))
), deletable AS (
  SELECT d.instrument_id
  FROM doomed d
  WHERE NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = d.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = d.instrument_id)
)
DELETE FROM instrument_categories WHERE instrument_id IN (SELECT instrument_id FROM deletable);

-- 自选条目直接清理（用户侧已决策剔除冗余加密标的）
WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
), doomed AS (
  SELECT i.instrument_id
  FROM instruments i
  WHERE i.asset_class = 'CRYPTO'
    AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep))
)
DELETE FROM watchlist_items WHERE instrument_id IN (SELECT instrument_id FROM doomed);

WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
), doomed AS (
  SELECT i.id
  FROM instruments i
  WHERE i.asset_class = 'CRYPTO'
    AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep))
    AND NOT EXISTS (SELECT 1 FROM signals s WHERE s.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM backtest_jobs b WHERE b.instrument_id = i.instrument_id)
    AND NOT EXISTS (SELECT 1 FROM strategy_subscriptions ss WHERE ss.instrument_id = i.instrument_id)
)
DELETE FROM instruments WHERE id IN (SELECT id FROM doomed);

COMMIT;

\echo '=== 验证：剩余加密标的（应只有 BINANCE SWAP 的 BTC-USDT/ETH-USDT）==='
SELECT venue, product_type, symbol, status
FROM instruments
WHERE asset_class = 'CRYPTO'
ORDER BY venue, product_type, symbol;

\echo '=== 验证：因被业务表引用而跳过删除的标的（如有，人工处理订阅/回测后重跑）==='
WITH keep AS (
  SELECT 'BTC-USDT' AS symbol
  UNION ALL SELECT 'ETH-USDT'
)
SELECT i.instrument_id, i.venue, i.product_type
FROM instruments i
WHERE i.asset_class = 'CRYPTO'
  AND NOT (i.venue = 'BINANCE' AND i.product_type = 'SWAP' AND i.symbol IN (SELECT symbol FROM keep));

VACUUM ANALYZE candles;
VACUUM ANALYZE indicator_series;
ANALYZE instruments;
