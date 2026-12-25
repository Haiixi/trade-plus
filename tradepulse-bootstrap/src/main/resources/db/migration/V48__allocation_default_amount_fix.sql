-- 修正懒迁移默认桶的金额：账户现金 + 该桶已用名义（等价历史权益），
-- 避免「分配额 < 已用」导致可用为负。
UPDATE strategy_allocations sa
SET allocated_amount = a.cash + COALESCE((
        SELECT SUM(p.quantity * p.avg_price)
        FROM positions p
        WHERE p.allocation_id = sa.id
    ), 0),
    updated_at = now()
FROM accounts a
WHERE sa.account_id = a.id
  AND sa.origin = 'DEFAULT';
