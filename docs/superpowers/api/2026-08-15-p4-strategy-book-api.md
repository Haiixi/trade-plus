# TradePulse：StrategyBook API（起步）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-strategy-book-design.md)

| 方法 | 路径 | 成功 |
| --- | --- | --- |
| POST | `/api/v1/strategy-books` | **201** BookDetail |
| GET | `/api/v1/strategy-books` | **200** `{ items }` |
| GET | `/api/v1/strategy-books/{publicId}` | **200** BookDetail |
| PATCH | `/api/v1/strategy-books/{publicId}` | **200** BookDetail |
| DELETE | `/api/v1/strategy-books/{publicId}` | **204** |
| PUT | `/api/v1/strategy-books/{publicId}/members` | **200** BookDetail |

### POST body

```json
{
  "name": "BTC 多策略",
  "assetClass": "CRYPTO",
  "fusionPolicy": "PRIORITY",
  "members": [
    { "strategyPublicId": "…", "sortOrder": 0, "weight": "1" }
  ]
}
```

成员策略须属本人且 assetClass 一致。他人 Book → **403**。
