-- 孤儿数据一致性检查（需求 D11 全量：删除后孤儿数据的定期巡检）。
--
-- 用途：删除类接口对无外键的软引用列做显式解绑/清理，本脚本只读地核对「软引用是否仍指向
-- 已删除的行」。供定期任务（cron / systemd timer）或人工巡检执行：
--   psql "$DATABASE_URL" -f tradepulse-bootstrap/scripts/check_orphans.sql
-- 也可经 JDBC 以单条语句执行（纯 SQL，无 psql 元命令）。
--
-- 语义：只读、可重复执行、不做任何删除。orphan_count > 0 表示存在孤儿引用，
-- 应通过对应的删除接口或人工处理修复，本脚本不代为清理。
-- 口径：有外键约束的列由数据库保证（含 ON DELETE CASCADE / SET NULL），不在此检查；
-- instruments.instrument_id 为自然键引用（instruments 只标记退市、不删行），亦不检查。

SELECT
    'orders.strategy_id' AS check_name,
    (SELECT COUNT(*) FROM orders o
     WHERE o.strategy_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.id = o.strategy_id)) AS orphan_count,
    COALESCE((SELECT 'orders.id=' || o.id || ' client_order_id=' || o.client_order_id
                     || ' strategy_id=' || o.strategy_id
              FROM orders o
              WHERE o.strategy_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.id = o.strategy_id)
              ORDER BY o.id LIMIT 1), '') AS sample

UNION ALL

SELECT
    'orders.book_id',
    (SELECT COUNT(*) FROM orders o
     WHERE o.book_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM strategy_books b WHERE b.id = o.book_id)),
    COALESCE((SELECT 'orders.id=' || o.id || ' client_order_id=' || o.client_order_id
                     || ' book_id=' || o.book_id
              FROM orders o
              WHERE o.book_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM strategy_books b WHERE b.id = o.book_id)
              ORDER BY o.id LIMIT 1), '')

UNION ALL

SELECT
    'positions.strategy_id',
    (SELECT COUNT(*) FROM positions p
     WHERE p.strategy_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.id = p.strategy_id)),
    COALESCE((SELECT 'positions.id=' || p.id || ' account_id=' || p.account_id
                     || ' strategy_id=' || p.strategy_id
              FROM positions p
              WHERE p.strategy_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM strategies s WHERE s.id = p.strategy_id)
              ORDER BY p.id LIMIT 1), '')

UNION ALL

SELECT
    'risk_snapshots.order_id',
    (SELECT COUNT(*) FROM risk_snapshots r
     WHERE r.order_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.id = r.order_id)),
    COALESCE((SELECT 'risk_snapshots.id=' || r.id || ' order_id=' || r.order_id
              FROM risk_snapshots r
              WHERE r.order_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.id = r.order_id)
              ORDER BY r.id LIMIT 1), '')

UNION ALL

SELECT
    'risk_snapshots.position_id',
    (SELECT COUNT(*) FROM risk_snapshots r
     WHERE r.position_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.id = r.position_id)),
    COALESCE((SELECT 'risk_snapshots.id=' || r.id || ' position_id=' || r.position_id
              FROM risk_snapshots r
              WHERE r.position_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM positions p WHERE p.id = r.position_id)
              ORDER BY r.id LIMIT 1), '')

UNION ALL

SELECT
    'execution_audits.plan_id',
    (SELECT COUNT(*) FROM execution_audits a
     WHERE a.plan_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM position_plans pp WHERE pp.id = a.plan_id)),
    COALESCE((SELECT 'execution_audits.id=' || a.id || ' plan_id=' || a.plan_id
              FROM execution_audits a
              WHERE a.plan_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM position_plans pp WHERE pp.id = a.plan_id)
              ORDER BY a.id LIMIT 1), '')

UNION ALL

SELECT
    'position_plans.order_public_id',
    (SELECT COUNT(*) FROM position_plans pp
     WHERE pp.order_public_id IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.public_id = pp.order_public_id)),
    COALESCE((SELECT 'position_plans.id=' || pp.id || ' order_public_id=' || pp.order_public_id
              FROM position_plans pp
              WHERE pp.order_public_id IS NOT NULL
                AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.public_id = pp.order_public_id)
              ORDER BY pp.id LIMIT 1), '')

UNION ALL

SELECT
    'strategy_subscriptions.execution_json.connectionPublicId',
    (SELECT COUNT(*) FROM strategy_subscriptions sub
     WHERE jsonb_exists(execution_json, 'connectionPublicId')
       AND COALESCE(sub.execution_json ->> 'connectionPublicId', '') <> ''
       AND NOT EXISTS (SELECT 1 FROM exchange_connections c
                       WHERE c.public_id::text = sub.execution_json ->> 'connectionPublicId')),
    COALESCE((SELECT 'strategy_subscriptions.id=' || sub.id
                     || ' connectionPublicId=' || (sub.execution_json ->> 'connectionPublicId')
              FROM strategy_subscriptions sub
              WHERE jsonb_exists(execution_json, 'connectionPublicId')
                AND COALESCE(sub.execution_json ->> 'connectionPublicId', '') <> ''
                AND NOT EXISTS (SELECT 1 FROM exchange_connections c
                                WHERE c.public_id::text = sub.execution_json ->> 'connectionPublicId')
              ORDER BY sub.id LIMIT 1), '')

UNION ALL

SELECT
    'strategy_subscriptions.execution_json.accountPublicId',
    (SELECT COUNT(*) FROM strategy_subscriptions sub
     WHERE jsonb_exists(execution_json, 'accountPublicId')
       AND COALESCE(sub.execution_json ->> 'accountPublicId', '') <> ''
       AND NOT EXISTS (SELECT 1 FROM accounts a
                       WHERE a.public_id::text = sub.execution_json ->> 'accountPublicId')),
    COALESCE((SELECT 'strategy_subscriptions.id=' || sub.id
                     || ' accountPublicId=' || (sub.execution_json ->> 'accountPublicId')
              FROM strategy_subscriptions sub
              WHERE jsonb_exists(execution_json, 'accountPublicId')
                AND COALESCE(sub.execution_json ->> 'accountPublicId', '') <> ''
                AND NOT EXISTS (SELECT 1 FROM accounts a
                                WHERE a.public_id::text = sub.execution_json ->> 'accountPublicId')
              ORDER BY sub.id LIMIT 1), '')

UNION ALL

SELECT
    'strategies.execution_json.connectionPublicId',
    (SELECT COUNT(*) FROM strategies s
     WHERE jsonb_exists(execution_json, 'connectionPublicId')
       AND COALESCE(s.execution_json ->> 'connectionPublicId', '') <> ''
       AND NOT EXISTS (SELECT 1 FROM exchange_connections c
                       WHERE c.public_id::text = s.execution_json ->> 'connectionPublicId')),
    COALESCE((SELECT 'strategies.id=' || s.id
                     || ' connectionPublicId=' || (s.execution_json ->> 'connectionPublicId')
              FROM strategies s
              WHERE jsonb_exists(execution_json, 'connectionPublicId')
                AND COALESCE(s.execution_json ->> 'connectionPublicId', '') <> ''
                AND NOT EXISTS (SELECT 1 FROM exchange_connections c
                                WHERE c.public_id::text = s.execution_json ->> 'connectionPublicId')
              ORDER BY s.id LIMIT 1), '')

UNION ALL

SELECT
    'strategies.execution_json.accountPublicId',
    (SELECT COUNT(*) FROM strategies s
     WHERE jsonb_exists(execution_json, 'accountPublicId')
       AND COALESCE(s.execution_json ->> 'accountPublicId', '') <> ''
       AND NOT EXISTS (SELECT 1 FROM accounts a
                       WHERE a.public_id::text = s.execution_json ->> 'accountPublicId')),
    COALESCE((SELECT 'strategies.id=' || s.id
                     || ' accountPublicId=' || (s.execution_json ->> 'accountPublicId')
              FROM strategies s
              WHERE jsonb_exists(execution_json, 'accountPublicId')
                AND COALESCE(s.execution_json ->> 'accountPublicId', '') <> ''
                AND NOT EXISTS (SELECT 1 FROM accounts a
                                WHERE a.public_id::text = s.execution_json ->> 'accountPublicId')
              ORDER BY s.id LIMIT 1), '')

ORDER BY check_name;
