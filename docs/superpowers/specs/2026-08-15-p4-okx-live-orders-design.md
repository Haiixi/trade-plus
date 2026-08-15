# TradePulse：OKX DEMO/TESTNET 市价单

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [okx verify](2026-08-15-p4-okx-verify-design.md)、[binance live](2026-08-14-p4-live-binance-testnet-design.md)  
**API：** [2026-08-15-p4-okx-live-orders-api](../api/2026-08-15-p4-okx-live-orders-api.md)

## Goals

- execution engine：`venue=OKX` / `OKX_DEMO` 且 `TRADEPULSE_LIVE_TRADING=1` 时，对 Spot **市价单**走 OKX REST `POST /api/v5/trade/order`。
- DEMO / TESTNET：请求头 `x-simulated-trading: 1`；base URL 默认 `https://www.okx.com`（模拟盘同域靠 header）。
- MAINNET：仅当 `TRADEPULSE_ALLOW_MAINNET=1` 且非 DEMO venue。
- 解密 `passphrase_enc`（与 verify 同源）；签名同 Java `OkxSigner`。
- 成交解析：`data[0].ordId` + `avgPx` / `accFillSz`（或等价字段）→ 现有 `MarketFill` / 簿记。
- `query_order` / reconcile：OKX `GET /api/v5/trade/order` 支持 SUBMITTED 对账。
- instrument：`OKX:SPOT:BTC-USDT` 风格 → `instId=BTC-USDT`；若仅有 BINANCE 风格 instrument 绑 OKX 连接 → `UNSUPPORTED_INSTRUMENT` REJECTED。

## Non-goals

- 合约、限价、WS 私有频道、统一账户复杂模式切换

## Acceptance

- [x] place + query OKX DEMO 路径；无 passphrase → REJECTED
- [x] 闸门关闭不触网；MAINNET 未允许不触网
- [x] pytest mock httpx；旧 `OKX_BROKER_NOT_ENABLED` 测试改为成功/闸门用例
- [x] Java 侧若 LIVE 建单已允许 OKX connection，保持；否则放宽与 Binance 对等的 CRYPTO+ACTIVE 校验
