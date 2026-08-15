# TradePulse：P4 交易所连接 API（起步）

**Status:** Approved（2026-08-14）  
**Related:** [design](../specs/2026-08-14-p4-exchange-connections-design.md)、[P4 全量 Draft](../specs/2026-08-05-p4-exchange-live-agent-design.md)、[P0](2026-08-01-p0-engineering-skeleton-api.md)

---

## POST `/api/v1/exchange/connections`

**201** ConnectionSummary（无密钥字段）

```json
{
  "venue": "BINANCE",
  "network": "TESTNET",
  "label": "主测试网",
  "apiKey": "...",
  "apiSecret": "...",
  "passphrase": null,
  "permissions": "SPOT_READ,SPOT_TRADE"
}
```

| 规则 | |
| --- | --- |
| venue | `BINANCE` \| `OKX` \| `OKX_DEMO`（OKX 须 `passphrase`；签名 verify 见 [OKX verify API](2026-08-15-p4-okx-verify-api.md)） |
| network | `TESTNET` \| `MAINNET` |
| permissions | 非空；若含 `WITHDRAW` / `TRANSFER`（大小写不敏感子串）→ **400** |
| 落库 | `status=PENDING`；密钥 AES-GCM |

## GET `/api/v1/exchange/connections`

**200** `{ "items": [ ConnectionSummary, … ] }` 仅本人。

## GET `/api/v1/exchange/connections/{publicId}`

**200** ConnectionDetail（仍无密钥）；他人 **403**。

## DELETE `/api/v1/exchange/connections/{publicId}`

**204**；级联删 secrets。

## POST `/api/v1/exchange/connections/{publicId}/verify`

**200** 更新后 ConnectionDetail。

- 权限再检；解密失败 → **INVALID** + lastError
- 成功 → `ACTIVE`，写 `lastVerifiedAt`
- 若 `tradepulse.exchange.live-verify=true` 且 venue/network 支持：额外 REST ping；失败 → `INVALID`

### ConnectionSummary / Detail

`publicId, venue, network, label, permissions, status, lastVerifiedAt, lastError, createdAt`

**禁止**任何响应包含 `apiKey`/`apiSecret`/`passphrase` 明文或密文。
