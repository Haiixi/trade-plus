-- A 股退市标的打标（打标过滤，不物理删除）
-- 用法：
--   psql <dsn> -v stale_days=180 -f mark_delisted_cn_instruments.sql
-- 判据：
--   - ACTIVE 且最近 stale_days 天内没有任何 1d K 线（含从未有过 K 线的导入行）
--   - 用「长期无日 K」而非「涨幅 0%」，避免停牌/涨停误伤
--   - 只动 ACTIVE；人工置 HIDDEN 的标的不受影响
-- 幂等：
--   - 重跑安全；若误标后标的恢复有新 K 线（重新上市/恢复同步），自动回到 ACTIVE

\set ON_ERROR_STOP on

\echo '=== 预检：将被标记的退市候选数 ==='
SELECT count(*) AS to_delist
FROM instruments i
WHERE i.asset_class = 'CN_STOCK' AND i.status = 'ACTIVE'
  AND NOT EXISTS (
    SELECT 1 FROM candles c
    WHERE c.instrument_id = i.instrument_id AND c.interval = '1d'
      AND c.open_time > now() - make_interval(days => :'stale_days')
  );

\echo '=== 预检：将被复活（新数据到来）的标的数 ==='
SELECT count(*) AS to_relist
FROM instruments i
WHERE i.asset_class = 'CN_STOCK' AND i.status = 'DELISTED'
  AND EXISTS (
    SELECT 1 FROM candles c
    WHERE c.instrument_id = i.instrument_id AND c.interval = '1d'
      AND c.open_time > now() - make_interval(days => :'stale_days')
  );

BEGIN;

UPDATE instruments i
SET status = 'DELISTED', updated_at = now()
WHERE i.asset_class = 'CN_STOCK' AND i.status = 'ACTIVE'
  AND NOT EXISTS (
    SELECT 1 FROM candles c
    WHERE c.instrument_id = i.instrument_id AND c.interval = '1d'
      AND c.open_time > now() - make_interval(days => :'stale_days')
  );

UPDATE instruments i
SET status = 'ACTIVE', updated_at = now()
WHERE i.asset_class = 'CN_STOCK' AND i.status = 'DELISTED'
  AND EXISTS (
    SELECT 1 FROM candles c
    WHERE c.instrument_id = i.instrument_id AND c.interval = '1d'
      AND c.open_time > now() - make_interval(days => :'stale_days')
  );

COMMIT;

\echo '=== 验证：打标后的状态分布 ==='
SELECT asset_class, status, count(*) AS instruments
FROM instruments
WHERE asset_class = 'CN_STOCK'
GROUP BY 1, 2 ORDER BY 2;

\echo '说明：行情列表接口已默认过滤 DELISTED；自选组内既有条目保留（用户自行删除）。'
