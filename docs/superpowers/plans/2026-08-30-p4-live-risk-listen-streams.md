# 半闭环：LIVE 风控 / LISTEN / User Streams — 实现计划

**Slug:** `p4-live-risk-listen-streams`  
**Related:** [design](../specs/2026-08-30-p4-live-risk-listen-streams-design.md) · [api](../api/2026-08-30-p4-live-risk-listen-streams-api.md)

## 任务

1. Flyway `V26__risk_rules` + seed + GRANT `runtime_executor`
2. Java：账户详情带 `risk`；`PUT .../risk`；LIVE `createOrder` 校验
3. Python：`check_live_risk`；`LISTEN signal_created` + poll；streams 跟随 `TRADEPULSE_LIVE_TRADING`
4. 前端：模拟页风控徽章 + 编辑表单
5. 测试：PaperApi + user stream unit；部署 bootstrap + execution worker

## 验收

- 新建账户默认 `maxOrderValue=10000`、`maxOrdersPerMinute=10`
- execution 日志出现 `LISTEN signal_created armed`
- LIVE 超限拒单 `RISK_MAX_*`
- User stream 在 LIVE=1 时可启（`=0` 强制关）
