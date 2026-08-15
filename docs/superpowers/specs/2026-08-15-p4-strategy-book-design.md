# TradePulse：策略融合 Book（起步）设计

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [p4 full](2026-08-05-p4-exchange-live-agent-design.md)  
**API：** [2026-08-15-p4-strategy-book-api](../api/2026-08-15-p4-strategy-book-api.md)

---

## 1. Goals

- 用户可创建 StrategyBook：名称、assetClass、fusionPolicy、成员策略（有序）。
- CRUD + 成员管理；**本刀不做**融合引擎跑批（不写融合 signals）。
- 为后续 fusion worker 铺表与 API。

## 2. Non-goals

- 实时融合、执行订阅 LIVE/PAPER、VOTE 权重计算落地

## 3. Schema V15

```sql
strategy_books (id, public_id, user_id, name, asset_class, fusion_policy, created_at, updated_at)
strategy_book_members (book_id, strategy_id, sort_order, weight, UNIQUE(book_id, strategy_id))
```

policies 枚举字符串：`WEIGHT|PRIORITY|VOTE|SAME_DIRECTION_SUM|CONFLICT_DROP`（存库校验）。

## 4. Acceptance

- [x] V15 + Java CRUD API + 测
- [x] 前端策略页或简单 Book 列表（最小）
