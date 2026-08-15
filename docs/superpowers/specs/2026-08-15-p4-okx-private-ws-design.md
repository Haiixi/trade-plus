# TradePulse：OKX 私有 WS（起步）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [okx live](2026-08-15-p4-okx-live-orders-design.md)、[binance user stream](2026-08-15-p4-binance-user-stream-design.md)  
**API：** [2026-08-15-p4-okx-private-ws-api](../api/2026-08-15-p4-okx-private-ws-api.md)

## Goals

- 当 `TRADEPULSE_LIVE_TRADING=1` 且 `TRADEPULSE_OKX_PRIVATE_WS=1` 时，对存在 SUBMITTED LIVE OKX/OKX_DEMO 订单的 connection：
  - 连 OKX private WS（默认 `wss://ws.okx.com:8443/ws/v5/private`；`TRADEPULSE_OKX_WS_URL` 可覆盖）
  - login：`op=login`，签名 `timestamp + GET + /users/self/verify`（HMAC-SHA256 + Base64，与 REST `okx_sign` 相同；timestamp 为 Unix 秒字符串）
  - 订阅 `orders` channel（`instType=SPOT`）
  - 收到 filled/canceled/rejected/… → 匹配 `venue_order_id` → 复用 `apply_venue_decision`
- DEMO / `OKX_DEMO`：仍连接。OKX REST 的 `x-simulated-trading` **不用于** 该 WS；demo 用同一 `wss` + demo 账户密钥。若需 `wspap` 等独立 demo 端点，用 `TRADEPULSE_OKX_WS_URL` 覆盖。
- MAINNET：仅 `venue=OKX`（非 DEMO）受 `TRADEPULSE_ALLOW_MAINNET`。
- 与 REST reconcile 并存；默认关闭。

## Non-goals

- 完美重连状态机、多业务线全频道

## Acceptance

- [x] 解析订单推送单测；flag 默认关
- [x] MAINNET 仍受 allow_mainnet；DEMO/TESTNET 用同一 WS + demo 密钥（无 REST 模拟头）
