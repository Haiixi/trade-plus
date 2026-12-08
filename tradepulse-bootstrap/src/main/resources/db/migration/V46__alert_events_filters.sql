-- 提醒事件筛选与分面（需求 §16.7）：标的 / 资产类别落列 + 查询索引
-- 回填必须幂等、对非法 JSON 安全：不做无保护的 ::jsonb 强转，用正则从 payload 文本取值

ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS instrument_id VARCHAR(64);
ALTER TABLE alert_events ADD COLUMN IF NOT EXISTS asset_class VARCHAR(32);

COMMENT ON COLUMN alert_events.instrument_id IS '事件关联的标的（payload 的 instrumentId，或订单类事件经 orders 关联）';
COMMENT ON COLUMN alert_events.asset_class IS '资产类别：CN_STOCK | CRYPTO（优先按标的关联 instruments，关联不到经 accounts 补）';

-- 回填 1：instrument_id ← payload 里的 "instrumentId":"…"
UPDATE alert_events
SET instrument_id = substring(payload FROM '"instrumentId"[[:space:]]*:[[:space:]]*"([^"]+)"')
WHERE instrument_id IS NULL
  AND payload IS NOT NULL
  AND payload LIKE '%"instrumentId"%'
  AND char_length(substring(payload FROM '"instrumentId"[[:space:]]*:[[:space:]]*"([^"]+)"')) <= 64;

-- 回填 2：订单类事件 instrument_id ← orders.instrument_id（payload 里 "orderId" 为数字或字符串）
-- 提取串先校验 1–18 位纯数字再转 bigint（CASE 保证求值顺序），超长 / 非数字安全跳过
UPDATE alert_events e
SET instrument_id = o.instrument_id
FROM orders o
WHERE e.instrument_id IS NULL
  AND e.payload IS NOT NULL
  AND e.payload LIKE '%"orderId"%'
  AND o.id = CASE
      WHEN substring(e.payload FROM '"orderId"[[:space:]]*:[[:space:]]*"?([0-9]+)"?') ~ '^[0-9]{1,18}$'
      THEN substring(e.payload FROM '"orderId"[[:space:]]*:[[:space:]]*"?([0-9]+)"?')::bigint
  END
  AND char_length(o.instrument_id) <= 64;

-- 回填 3a：asset_class ← instruments.asset_class（按 instrument_id 关联）
UPDATE alert_events e
SET asset_class = i.asset_class
FROM instruments i
WHERE e.asset_class IS NULL
  AND e.instrument_id IS NOT NULL
  AND i.instrument_id = e.instrument_id
  AND char_length(i.asset_class) <= 32;

-- 回填 3b：payload 有 accountId 可经 accounts.asset_class 补
-- 提取串先校验 1–18 位纯数字再转 bigint（CASE 保证求值顺序），超长 / 非数字安全跳过
UPDATE alert_events e
SET asset_class = a.asset_class
FROM accounts a
WHERE e.asset_class IS NULL
  AND e.payload IS NOT NULL
  AND e.payload LIKE '%"accountId"%'
  AND a.id = CASE
      WHEN substring(e.payload FROM '"accountId"[[:space:]]*:[[:space:]]*"?([0-9]+)"?') ~ '^[0-9]{1,18}$'
      THEN substring(e.payload FROM '"accountId"[[:space:]]*:[[:space:]]*"?([0-9]+)"?')::bigint
  END
  AND char_length(a.asset_class) <= 32;

CREATE INDEX IF NOT EXISTS idx_alert_events_user_instrument ON alert_events (user_id, instrument_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alert_events_user_type ON alert_events (user_id, event_type, created_at DESC);
