# TradePulse：Binance 用户数据流（LISTEN_KEY 起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [live reconcile](2026-08-15-p4-live-reconcile-design.md)  
**API：** [2026-08-15-p4-binance-user-stream-api](../api/2026-08-15-p4-binance-user-stream-api.md)

## Goals

- execution worker 在 `TRADEPULSE_LIVE_TRADING=1` 且 `TRADEPULSE_BINANCE_USER_STREAM=1` 时，对每个有 SUBMITTED LIVE Binance 订单的 connection（或所有 ACTIVE Binance secrets——为控范围：**仅当存在 SUBMITTED Binance LIVE 单时**才维持 listenKey）：
  1. `POST /api/v3/userDataStream` 拿 listenKey
  2. WS 连 `wss://…/ws/<listenKey>`（TESTNET/MAINNET 对应 base）
  3. 处理 `executionReport`：若 `X`（status）为 FILLED/CANCELED/REJECTED/EXPIRED 且能匹配本地 `venue_order_id` → 走与 reconcile 相同的 FILLED/REJECTED 簿记
- 周期性 `PUT` 续期 listenKey（默认 30min）
- 与 60s REST reconcile **并存**（WS 为加速路径）

## Non-goals

- OKX WS、多账号连接池 UI、断线重连完美状态机（允许简单重连+日志）

## Acceptance

- [ ] 模块 + 单测（解析 executionReport → 决策）；可选 mock WS
- [ ] 默认关闭（需 `TRADEPULSE_BINANCE_USER_STREAM=1`）
- [ ] MAINNET 仍受 `TRADEPULSE_ALLOW_MAINNET`
