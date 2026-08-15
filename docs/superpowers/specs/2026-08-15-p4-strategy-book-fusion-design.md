# TradePulse：StrategyBook 融合引擎（PRIORITY 起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [strategy book CRUD](2026-08-15-p4-strategy-book-design.md)  
**API：** [2026-08-15-p4-strategy-book-fusion-api](../api/2026-08-15-p4-strategy-book-fusion-api.md)

## Goals

- Python worker（可挂在 signal/execution 侧或独立 `fusion_engine`）按 book 扫描成员策略的最新 OPEN signals。
- **仅实现 `fusionPolicy=PRIORITY`**：按 `sort_order` 升序取第一条有效方向信号，写出 `signals` 行（strategy_id 可用 book 的「合成」策略或单独 `book_id` 字段）。
- 本刀最小：在 `signals` 增加可空 `book_id`（V16），融合信号 `source=FUSION` 或 meta JSON 标注 bookPublicId；避免伪造用户策略 id。
- 幂等：同一 book + instrument + bar_ts 不重复插入。

## Non-goals

- WEIGHT/VOTE/SAME_DIRECTION_SUM/CONFLICT_DROP 真计算
- 自动下单（仍由现有 signal→order 路径消费融合信号，若需订阅另开刀）
- 前端融合监控大屏

## Schema V16

```sql
ALTER TABLE signals ADD COLUMN book_id BIGINT NULL REFERENCES strategy_books(id);
CREATE UNIQUE INDEX ... ON signals(book_id, instrument_id, bar_ts) WHERE book_id IS NOT NULL;
```

（若现有 unique 约束冲突，按仓库实际调整为部分唯一索引。）

## Acceptance

- [x] V16 + fusion PRIORITY 写出信号
- [x] 单测：两成员不同方向 → 取 sort_order 更小者
- [x] 其他 policy 跳过并打日志
