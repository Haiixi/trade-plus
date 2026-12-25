-- 交易占额方式（需求 §5.3，v0.3 细化）：交易分两种——
--   整桶型（shared_bucket = TRUE）：不占子额度，上限是整个资金桶，开启时不写 maxNotional；
--   子额度型（shared_bucket = FALSE）：占 amount 的子额度，开启时 maxNotional = amount。
-- V51 已经在环境里执行过，这个模型是之后才定下来的，所以单独成一步：只加列，再回填导入的交易。

ALTER TABLE trade_tasks
    ADD COLUMN shared_bucket BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN trade_tasks.shared_bucket IS '占额方式：TRUE 整桶型（不占子额度，上限=整个桶，开启时不写 maxNotional）| FALSE 子额度型（占 amount 子额度，开启时 maxNotional=amount）';

-- 回填：V51 配套的导入逻辑把每个导入交易的金额都记成了整个资金桶，同一桶下的多个订阅会重复占额，
-- 解冻后批量恢复会被「超过桶剩余额度」拒绝。按现在的导入规则重算一次，不改动订阅的执行配置：
--   订阅带名义上限 → 子额度型，金额取该上限；没有上限 → 整桶型。
UPDATE trade_tasks t
   SET amount = (s.execution_json ->> 'maxNotional')::numeric
  FROM strategy_subscriptions s
 WHERE s.id = t.subscription_id
   AND t.origin = 'IMPORTED'
   AND btrim(coalesce(s.execution_json ->> 'maxNotional', '')) ~ '^[0-9]+(\.[0-9]+)?$'
   AND (s.execution_json ->> 'maxNotional')::numeric > 0
   AND t.amount <> (s.execution_json ->> 'maxNotional')::numeric;

UPDATE trade_tasks t
   SET shared_bucket = TRUE
  FROM strategy_subscriptions s
 WHERE s.id = t.subscription_id
   AND t.origin = 'IMPORTED'
   AND btrim(coalesce(s.execution_json ->> 'maxNotional', '')) = '';
