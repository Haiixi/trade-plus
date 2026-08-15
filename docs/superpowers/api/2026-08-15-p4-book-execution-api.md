# TradePulse：Book 执行订阅 API

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-book-execution-design.md)

### PATCH `/api/v1/strategy-books/{publicId}`

扩展已有 PATCH body（均可选）：

```json
{
  "name": "…",
  "fusionPolicy": "PRIORITY",
  "executionEnabled": true,
  "accountPublicId": "…",
  "executionMode": "PAPER",
  "connectionPublicId": null
}
```

规则：
- `executionEnabled=true` 时必须有本人 `accountPublicId`。
- `executionMode=LIVE` 时必须有 ACTIVE `connectionPublicId`（CRYPTO），且遵循既有 MAINNET/LIVE 闸门（下单仍由引擎 + env 控制）。
- 关闭执行：`executionEnabled=false`（可清空 connection）。

响应 BookDetail 增加：`executionEnabled`, `accountPublicId`, `executionMode`, `connectionPublicId`。
