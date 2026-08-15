# TradePulse：LIMIT 订单（PAPER 起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [paper](2026-08-09-p3-paper-design.md)  
**API：** [2026-08-15-p3-limit-orders-api](../api/2026-08-15-p3-limit-orders-api.md)

## Goals

- `POST /api/v1/paper/orders` 支持 `orderType=LIMIT` + 必填 `limitPrice`（`MARKET` 为默认，行为不变）。
- PAPER：execution engine 认领 NEW LIMIT 单后，用最新 candle close（或 mid）与 limit 比较：BUY 要求 close≤limit，SELL 要求 close≥limit；满足则按 close 成交，否则保持 NEW（或 SUBMITTED 语义——本刀 PAPER 保持 `NEW` 待下次 claim 再试）。
- claim 策略：LIMIT 可被反复 claim 尝试，或单独 `try_fill_limits` 扫描；优先扩展现有 claim 使 LIMIT 未成交时释放回 NEW（不清 claim 锁字段）——看现有 `mark_submitted`/claim 实现选最小改动。
- LIVE LIMIT：本刀 **REJECTED** `LIMIT_LIVE_NOT_ENABLED`（先只做 PAPER）。
- 前端模拟盘下单表单：类型选择 + 限价输入。

## Non-goals

- 交易所原生 LIMIT LIVE、IOC/FOK、订单簿

## Acceptance

- [ ] API + PaperApiTest LIMIT 路径
- [ ] pytest：价格触达成交 / 未触达仍 NEW
- [ ] FE 可下 LIMIT
