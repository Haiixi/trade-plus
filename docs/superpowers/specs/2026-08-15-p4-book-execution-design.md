# TradePulse：融合信号下单（Book 执行订阅）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [fusion PRIORITY](2026-08-15-p4-strategy-book-fusion-design.md)、[paper](2026-08-09-p3-paper-design.md)  
**API：** [2026-08-15-p4-book-execution-api](../api/2026-08-15-p4-book-execution-api.md)

## Goals

- `strategy_books` 增加执行订阅字段：`execution_enabled BOOLEAN DEFAULT FALSE`、`account_id`（可空 FK accounts）、可选 `execution_mode` PAPER|LIVE、`connection_id` 可空。
- Java：PATCH book 可开关执行与绑定账户（属主校验；LIVE 需 ACTIVE connection）。
- Python `drain_signals`（或并行 `drain_book_signals`）：认领 `book_id IS NOT NULL AND strategy_id IS NULL` 且尚未消费的融合信号，若 book.execution_enabled 且 account 有效 → 插入 NEW order（沿用 signal_flow 纸/实规则）。
- 幂等：同一 signal 不重复下单（沿用现有 signal→order 去重机制，扩展支持 book 信号）。

## Non-goals

- 前端大屏；WEIGHT 等其他融合；取消在途单

## Acceptance

- [ ] V17 列 + PATCH API + 测
- [ ] drain book signals → PAPER NEW order 单测
- [ ] execution_enabled=false 不下单
