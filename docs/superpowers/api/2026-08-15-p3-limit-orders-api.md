# TradePulse：LIMIT 订单 API

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p3-limit-orders-design.md)

### POST `/api/v1/paper/orders`

扩展字段：

```json
{
  "accountPublicId": "…",
  "instrumentId": "…",
  "side": "BUY",
  "quantity": "1",
  "orderType": "LIMIT",
  "limitPrice": "65000",
  "mode": "PAPER"
}
```

- `orderType` 默认 `MARKET`。
- `LIMIT` 时 `limitPrice` 必填且 > 0；`MARKET` 时忽略 `limitPrice`。
- `mode=LIVE` + `LIMIT` → **400**（本刀）。
