-- 深币（DEEPCOIN）连接回退待校验（B1 修复）：
-- verify 此前把 DEEPCOIN 误当 OKX 走通用 ping（pingUrl 对非 BINANCE 一律返回 OKX 地址），
-- ping 成功即误标 ACTIVE，而实际没有任何深币适配器。
-- 应用层已拦截：venue=DEEPCOIN 的 verify 直接 400，不再发网络请求、不改状态。
-- 本迁移只动被误标的存量 DEEPCOIN 行：ACTIVE → PENDING 并写 last_error（其它 venue 不受影响）。

UPDATE exchange_connections
SET status     = 'PENDING',
    last_error = '深币暂不支持连通性校验：适配器待 M6 接入，连接回退为待校验'
WHERE venue = 'DEEPCOIN'
  AND status = 'ACTIVE';

COMMENT ON COLUMN exchange_connections.last_error IS '最近一次校验失败 / 回退原因（DEEPCOIN 误标回退时写入说明）';
