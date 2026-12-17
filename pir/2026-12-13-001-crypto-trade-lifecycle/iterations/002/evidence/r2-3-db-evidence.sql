-- PIR 第 2 轮：隔离库内直证（以库属主只读查询，不写任何业务数据）。
-- 用法：psql -U tradepulse -d tradepulse_e2e -v task_id=<trade_tasks.id> -v strategy_id=<strategies.id> -f db-evidence.sql
\pset format unaligned
\pset tuples_only on

\echo '## A. 交易、订阅、资金桶、执行模式（AC-1 回归）'
SELECT 'trade_task: id=' || t.id || ' enabled=' || t.enabled || ' execution_mode=' || t.execution_mode
       || ' subscription_id=' || t.subscription_id || ' allocation_id=' || t.allocation_id
       || ' account_id=' || t.account_id || ' strategy_id=' || t.strategy_id
       || ' instrument=' || t.instrument_id || ' interval=' || t.bar_interval || ' amount=' || t.amount
       || ' created_at=' || t.created_at
FROM trade_tasks t WHERE t.id = :task_id;

SELECT 'subscription: id=' || s.id || ' status=' || s.status || ' strategy_id=' || s.strategy_id
       || ' instrument=' || s.instrument_id || ' interval=' || s.interval
       || ' execution_json.mode=' || (s.execution_json->>'mode')
       || ' execution_json.keys=' || (SELECT string_agg(k, ',' ORDER BY k) FROM jsonb_object_keys(s.execution_json) k)
FROM strategy_subscriptions s JOIN trade_tasks t ON t.subscription_id = s.id WHERE t.id = :task_id;

SELECT 'allocation: id=' || a.id || ' status=' || a.status || ' allocated_amount=' || a.allocated_amount
       || ' account_id=' || a.account_id || ' strategy_id=' || a.strategy_id || ' origin=' || a.origin
FROM strategy_allocations a JOIN trade_tasks t ON t.allocation_id = a.id WHERE t.id = :task_id;

SELECT 'execution_modes: mode=' || m.mode || ' max_auto_orders_per_day=' || coalesce(m.max_auto_orders_per_day::text, 'null')
       || ' acknowledged_risk=' || m.acknowledged_risk
FROM execution_modes m JOIN trade_tasks t ON t.account_id = m.account_id AND t.strategy_id = m.strategy_id
WHERE t.id = :task_id;

SELECT 'trade_task_log: ' || l.created_at || ' ' || l.event || ' ' || left(l.message, 60)
FROM trade_task_logs l WHERE l.trade_task_id = :task_id ORDER BY l.created_at;

\echo ''
\echo '## B. 本交易的信号、计划、订单、成交、持仓与资金桶归因（AC-3）'
SELECT 'signal: id=' || g.id || ' bar_time=' || g.bar_time || ' side=' || g.side || ' interval=' || g.interval
       || ' subscription_id=' || coalesce(g.subscription_id::text, 'null') || ' runner=' || g.runner_id
       || ' created_at=' || g.created_at
FROM signals g WHERE g.strategy_id = :strategy_id ORDER BY g.bar_time;

SELECT 'plan: id=' || p.id || ' status=' || p.status || ' mode=' || p.execution_mode || ' signal_id=' || p.signal_id
       || ' trade_task_id=' || coalesce(p.trade_task_id::text, 'null') || ' allocation_id=' || coalesce(p.allocation_id::text, 'null')
       || ' order_public_id=' || coalesce(p.order_public_id::text, 'null')
       || ' computed=' || p.computed
FROM position_plans p WHERE p.trade_task_id = :task_id ORDER BY p.id;

SELECT 'order: id=' || o.id || ' side=' || o.side || ' status=' || o.status || ' quantity=' || o.quantity
       || ' price=' || o.price || ' auto_executed=' || o.auto_executed || ' order_source=' || coalesce(o.order_source, 'null')
       || ' allocation_id=' || coalesce(o.allocation_id::text, 'null') || ' trade_task_id=' || coalesce(o.trade_task_id::text, 'null')
       || ' margin=' || coalesce(o.margin::text, 'null') || ' leverage=' || coalesce(o.leverage::text, 'null')
       || ' created_at=' || o.created_at
FROM orders o WHERE o.trade_task_id = :task_id ORDER BY o.id;

SELECT 'fill: order_id=' || f.order_id || ' quantity=' || f.quantity || ' price=' || f.price || ' fee=' || f.fee
       || ' leverage=' || coalesce(f.leverage::text, 'null') || ' created_at=' || f.created_at
FROM fills f JOIN orders o ON o.id = f.order_id WHERE o.trade_task_id = :task_id ORDER BY f.id;

SELECT 'position: id=' || p.id || ' instrument=' || p.instrument_id || ' direction=' || p.direction
       || ' quantity=' || p.quantity || ' avg_price=' || p.avg_price || ' margin=' || p.margin || ' leverage=' || p.leverage
       || ' allocation_id=' || coalesce(p.allocation_id::text, 'null') || ' strategy_id=' || p.strategy_id
FROM positions p JOIN trade_tasks t ON t.account_id = p.account_id AND t.strategy_id = p.strategy_id
WHERE t.id = :task_id ORDER BY p.id;

SELECT 'account: id=' || a.id || ' mode=' || a.mode || ' category=' || a.category || ' cash=' || a.cash || ' fee_rate=' || coalesce(a.fee_rate::text, 'null')
FROM accounts a JOIN trade_tasks t ON t.account_id = a.id WHERE t.id = :task_id;

SELECT 'bucket check: order.allocation_id == task.allocation_id => ' || (o.allocation_id = t.allocation_id)
       || '; plan.allocation_id == task.allocation_id => ' || (p.allocation_id = t.allocation_id)
       || '; position.allocation_id == task.allocation_id => ' || (q.allocation_id = t.allocation_id)
       || '; order.trade_task_id == task.id => ' || (o.trade_task_id = t.id)
       || '; plan.trade_task_id == task.id => ' || (p.trade_task_id = t.id)
       || '; plan.signal_id == signal of order plan => ' || (p.signal_id IS NOT NULL)
FROM trade_tasks t
JOIN LATERAL (SELECT * FROM orders o WHERE o.trade_task_id = t.id LIMIT 1) o ON true
JOIN LATERAL (SELECT * FROM position_plans p WHERE p.trade_task_id = t.id LIMIT 1) p ON true
JOIN LATERAL (SELECT * FROM positions q WHERE q.account_id = t.account_id AND q.strategy_id = t.strategy_id LIMIT 1) q ON true
WHERE t.id = :task_id;

\echo ''
\echo '## C. 按本交易统计（零单→一单→仍一单，及重启回补后不变）'
SELECT 'counts: signals(strategy ' || t.strategy_id || ')=' || (SELECT count(*) FROM signals g WHERE g.strategy_id = t.strategy_id)
       || ' plans=' || (SELECT count(*) FROM position_plans p WHERE p.trade_task_id = t.id)
       || ' orders=' || (SELECT count(*) FROM orders o WHERE o.trade_task_id = t.id)
       || ' fills=' || (SELECT count(*) FROM fills f JOIN orders o ON o.id = f.order_id WHERE o.trade_task_id = t.id)
       || ' positions=' || (SELECT count(*) FROM positions q WHERE q.account_id = t.account_id AND q.strategy_id = t.strategy_id)
       || ' shadow_orders=' || (SELECT count(*) FROM shadow_orders so WHERE so.trade_task_id = t.id)
       || ' | sum(fills.quantity)=' || (SELECT coalesce(sum(f.quantity), 0) FROM fills f JOIN orders o ON o.id = f.order_id WHERE o.trade_task_id = t.id)
       || ' sum(fills.fee)=' || (SELECT coalesce(sum(f.fee), 0) FROM fills f JOIN orders o ON o.id = f.order_id WHERE o.trade_task_id = t.id)
       || ' | cash=' || (SELECT a.cash FROM accounts a WHERE a.id = t.account_id)
FROM trade_tasks t WHERE t.id = :task_id;
