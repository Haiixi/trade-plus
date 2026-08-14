# TradePulse：P4 LIVE Binance TESTNET 市价单

**Status:** Approved（连续交付 2026-08-14）  
**Date:** 2026-08-14  
**Related:** [live-orders skeleton](2026-08-14-p4-live-orders-design.md)、[exchange connections](2026-08-14-p4-exchange-connections-design.md)  
**API：** [2026-08-14-p4-live-binance-testnet-api](../api/2026-08-14-p4-live-binance-testnet-api.md)

---

## 1. Goals

- execution engine 认领 `mode=LIVE` 的 NEW 订单，经 **Binance Spot TESTNET** REST 下 **MARKET** 单。
- 信号路径：`execution_json.mode=LIVE` + `TRADEPULSE_LIVE_TRADING=1` → 插入 LIVE NEW 单（带 `connection_id`）。
- 手动路径：`POST /api/v1/paper/orders` 可选 `mode=LIVE` + `connectionPublicId`（仅 CRYPTO；连接 ACTIVE + Binance TESTNET）。
- 本地仍更新 cash/positions/fills（与 PAPER 同源簿记），并写 `venue_order_id`。

## 2. Non-goals

- OKX、合约、限价、WS 私有频道、60s 对账、MAINNET（除非显式 `TRADEPULSE_ALLOW_MAINNET=1`）
- Fusion / Agent / ccxt 依赖（本刀用 **httpx + HMAC**）

## 3. Schema V14

- `orders.connection_id BIGINT NULL REFERENCES exchange_connections(id)`
- `orders.venue_order_id VARCHAR(64)`
- status 注释含 `SUBMITTED`

## 4. Engine

1. `claim_one`：`NEW AND mode IN ('PAPER','LIVE')`
2. LIVE：`SUBMITTED` → 解密密钥 → Binance TESTNET `POST /api/v3/order` MARKET → FILLED（成交价取 fills 均价或 cummulativeQuote）或 REJECTED
3. AES-GCM open 与 Java `SecretCrypto` 字节兼容（`TRADEPULSE_SECRETS_AES_KEY`）

## 5. Acceptance

- [ ] V14；claim LIVE；signal/manual 可建 LIVE 单
- [ ] 无 key / 未开闸 / MAINNET 未允许 → REJECTED 或 400，不触网
- [ ] Python AES roundtrip 单测；`npm run build`；相关 Java 测
