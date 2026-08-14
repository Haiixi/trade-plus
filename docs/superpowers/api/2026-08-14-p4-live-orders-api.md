# TradePulse：P4 LIVE 下单 API（骨架）

**Status:** Approved（2026-08-14）  
**Related:** [design](../specs/2026-08-14-p4-live-orders-design.md)、[exchange connections api](2026-08-14-p4-exchange-connections-api.md)、[p3-paper-signal-api](2026-08-10-p3-paper-signal-api.md)

## PUT `/api/v1/strategies/{id}/execution` 增量

```json
{
  "mode": "LIVE",
  "accountPublicId": "<paper-or-live-account-uuid>",
  "connectionPublicId": "<exchange-connection-uuid>",
  "qty": "0.001"
}
```

| 规则 | |
| --- | --- |
| mode | `OFF` \| `PAPER` \| `LIVE` |
| LIVE | `connectionPublicId` 必填；连接须属本人且 `status=ACTIVE`；否则 **409** |
| PAPER/OFF | `connectionPublicId` 忽略或须空 |

响应 `execution` 回显 `connectionPublicId`（LIVE 时）。

订单响应无新增密钥字段。
