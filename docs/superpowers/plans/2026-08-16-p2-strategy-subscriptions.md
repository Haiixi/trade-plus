# 策略库 + 运行订阅 实现计划

**Goal:** 策略改为可版本化基建库（创建不再绑定标的/周期）；`strategy_subscriptions` 挂载到标的+周期并配置 PAPER/LIVE 执行；runner / drain / 前端模拟盘对齐。

**Architecture:** Flyway V22 建订阅表并 backfill；Java 新包 `com.tradepulse.subscription`；策略 PUT execution 改为 400；回测 body 必须带 `instrumentId`+`interval`（或 `subscriptionPublicId`）；Python runner 按 ACTIVE 订阅调度；execution drain 读订阅 `execution_json`。

**Tech Stack:** PostgreSQL / Flyway、Spring Boot、Python runner + execution_engine、Vite React。

**相关文档：** [design](../specs/2026-08-16-p2-strategy-subscriptions-design.md)、[api](../api/2026-08-16-p2-strategy-subscriptions-api.md)

## 文件地图

| 路径 | 职责 |
| --- | --- |
| `V22__strategy_subscriptions.sql` | 表、backfill、策略列可空、signals.subscription_id |
| `com.tradepulse.subscription.*` | 订阅 CRUD + execution |
| `StrategyService` / `CreateStrategyRequest` | 创建不再要求 instrument |
| `BacktestService` / `CreateBacktestRequest` | 回测必须带标的+周期 |
| `strategy_runner/db.py` + `registry.py` | ACTIVE 订阅调度 |
| `execution_engine/signal_flow.py` | 订阅 execution + client_order_id |
| `apps/web` 策略页 / 模拟盘 / 回测 | 库与挂载分离 |

## 验收

- [x] 创建策略无需 instrument；Paper 可建/启停订阅并配执行
- [x] runner 仅跑 ACTIVE 订阅；旧策略 backfill 后行为不回退
- [x] Java/Python/FE 测与 build
