# TradePulse：LIVE SUBMITTED 对账（起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [live binance testnet](2026-08-14-p4-live-binance-testnet-design.md)  
**API：** 无新 HTTP（引擎内部）

## Goals

- execution worker 周期性扫描 `mode=LIVE AND status=SUBMITTED AND venue_order_id IS NOT NULL` 的订单。
- 调 Binance Spot `GET /api/v3/order`（TESTNET/MAINNET 按连接 base URL + 既有 MAINNET 闸门）查询状态。
- 若交易所已成交 → 与现有 `parse_fill` / 簿记路径对齐写 FILLED + fill；若 `CANCELED`/`EXPIRED`/`REJECTED` → 本地 `REJECTED` 并写 reason。
- 间隔默认 60s（`LIVE_RECONCILE_SEC`）。

## Non-goals

- WS 私有频道、OKX、部分成交增量、限价单生命周期完整机

## Acceptance

- [ ] reconcile 循环接入 `execution_engine.main`
- [ ] 单测：mock 查询 payload → FILLED / REJECTED 分支
- [ ] 未开 `TRADEPULSE_LIVE_TRADING` 时跳过触网
