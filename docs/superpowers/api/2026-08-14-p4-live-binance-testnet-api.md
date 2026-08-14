# TradePulse：P4 LIVE Binance TESTNET API

**Status:** Approved（2026-08-14）  
**Related:** [design](../specs/2026-08-14-p4-live-binance-testnet-design.md)、[paper-api](2026-08-09-p3-paper-api.md)

## POST `/api/v1/paper/orders` 增量

```json
{
  "accountPublicId": "…",
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "side": "BUY",
  "quantity": "0.001",
  "price": "1",
  "mode": "LIVE",
  "connectionPublicId": "…"
}
```

| 字段 | 规则 |
| --- | --- |
| `mode` | 可选；默认 `PAPER`；`LIVE` 须 `connectionPublicId` |
| LIVE | 账户 assetClass=CRYPTO；连接本人+ACTIVE+BINANCE+TESTNET（MAINNET 仅当服务端允许）；`price` 仍必填作簿记参考，成交以交易所回报为准 |
| 响应 | 增加 `venueOrderId`（可 null）、`connectionPublicId`（可 null） |

OrderResponse 既有字段保持；无密钥。
