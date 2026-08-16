# TradePulse：策略订阅 API

**Status:** Approved（2026-08-16）  
**Related:** [design](../specs/2026-08-16-p2-strategy-subscriptions-design.md)

### 策略创建（变更）

`POST /api/v1/strategies` body：**不再要求** `instrumentId` / `interval`（若传入则忽略或仅作兼容写库，推荐忽略）。

仍要：`name`, `assetClass`, `dialect`, `sourceText`。

### 订阅

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/strategy-subscriptions` | 创建；校验策略属主、instrument 存在且 assetClass 一致 |
| GET | `/api/v1/strategy-subscriptions` | 当前用户；可选 `?strategyPublicId=` |
| PATCH | `/api/v1/strategy-subscriptions/{publicId}` | status ACTIVE\|PAUSED；或更新 execution |
| DELETE | `/api/v1/strategy-subscriptions/{publicId}` | 删除 |
| PUT | `/api/v1/strategy-subscriptions/{publicId}/execution` | 同原策略 execution 规则 |

### POST body

```json
{
  "strategyPublicId": "…",
  "instrumentId": "SSE:STOCK:600519",
  "interval": "1d"
}
```

冲突同一策略+标的+周期 → **409**。

### 回测

`POST /api/v1/strategies/{id}/backtests`：body **必须**带 `instrumentId` + `interval`（或 `subscriptionPublicId` 二选一）；不再从策略行拷贝。

### 废弃

`PUT /api/v1/strategies/{id}/execution`：若仍存在，代理到「该策略唯一订阅」仅当恰好一条时，否则 **400** 提示改用订阅 API（或直接移除并改 FE）。
