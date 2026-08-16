# TradePulse：策略基建 + 运行订阅

**Status:** Approved（2026-08-16）  
**Date:** 2026-08-16  
**Related:** [p2 strategy](2026-08-05-p2-strategy-signals-design.md)、[paper signal](2026-08-10-p3-paper-signal-design.md)  
**API：** [2026-08-16-p2-strategy-subscriptions-api](../api/2026-08-16-p2-strategy-subscriptions-api.md)

## Goals

- **策略** = 可版本化的 `on_bar` 基建：名称、资产类别、方言、源码、ACTIVE/PAUSED/ERROR。**不再**在创建时绑定 `instrumentId`/`interval`。
- **订阅** `strategy_subscriptions` = 把策略挂到具体标的+周期，并可配置 PAPER/LIVE 执行（账户/数量/连接）。
- 模拟盘是挂载订阅的主入口；策略页是库。
- runner 按订阅的 `(instrument_id, interval)` + `sub.status=ACTIVE` + `strategy.status=ACTIVE` 调度。
- 既有策略 **backfill** 一条订阅（拷贝原 instrument/interval/execution）。

## Non-goals

- 一次改 Book 融合语义；多用户共享策略模板市场

## Schema V22

```sql
strategy_subscriptions (
  id, public_id, strategy_id, user_id,
  instrument_id, interval,
  status ACTIVE|PAUSED,
  execution_json jsonb default '{"mode":"OFF"}',
  created_at, updated_at,
  UNIQUE(strategy_id, instrument_id, interval)
);
-- backfill from strategies
ALTER strategies ALTER instrument_id DROP NOT NULL;
ALTER strategies ALTER interval DROP NOT NULL;
-- stop writing instrument/interval on new creates; keep columns for legacy display until cleaned
```

## Signal / order idempotency

- signals 仍可 `(strategy_id, instrument_id, interval, bar_time)` 唯一。
- `client_order_id` → `sig:{subscriptionPublicId}:{barTime}`（多订阅不撞车）。
- signals 可选加 `subscription_id`（本刀建议加上，便于 drain）。

## Acceptance

- [ ] 创建策略无需 instrument；Paper 可建/启停订阅并配执行
- [ ] runner 仅跑 ACTIVE 订阅；旧策略 backfill 后行为不回退
- [ ] 相关 Java/Python/FE 测与 build 通过
