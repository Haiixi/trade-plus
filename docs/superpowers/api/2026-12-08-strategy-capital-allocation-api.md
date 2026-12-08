# 策略资金桶 API（2026-12-08）

> 对齐设计：`specs/2026-12-08-strategy-capital-allocation-design.md`

## 1. 列表与汇总

```
GET /api/v1/strategy-allocations?accountPublicId={uuid}
```

响应：

```json
{
  "accountPublicId": "ed39f911-…",
  "accountCash": "10000.00",
  "totalAllocated": "6000.00",
  "unallocated": "4000.00",
  "items": [
    {
      "publicId": "…",
      "strategyPublicId": "…",
      "strategyName": "超级趋势",
      "allocatedAmount": "4000.00",
      "usedAmount": "1685.37",
      "availableAmount": "2314.63",
      "realizedPnl": "0.00",
      "status": "ACTIVE",
      "origin": "MANUAL"
    }
  ]
}
```

## 2. 创建

```
POST /api/v1/strategy-allocations
{ "accountPublicId": "...", "strategyPublicId": "...", "allocatedAmount": "4000", "riskPct": "1.0" }
```

校验：

- 账户/策略属于当前用户；策略资产类别与账户一致；
- `allocatedAmount > 0`；`Σ已分配 + 本次 ≤ 账户现金`；
- `(account, strategy)` 唯一，重复 → 409 `ALLOCATION_EXISTS`；
- `riskPct` 可空；不为空时必须 `0 < riskPct ≤ 10`。

## 3. 调整 / 停用

```
PUT /api/v1/strategy-allocations/{publicId}
{ "allocatedAmount": "5000", "riskPct": "2.0", "status": "ACTIVE" }
```

- 新分配额需满足账户总额约束；
- `status=PAUSED`：该桶不再接受新开仓，平仓放行；
- `status=CLOSED`：仅当桶内无持仓、无 DRAFT/APPROVED 计划时允许（否则 409）。

## 4. 删除

```
DELETE /api/v1/strategy-allocations/{publicId}
```

无持仓/在途计划时物理删除；否则 409 `ALLOCATION_IN_USE`。

## 5. 统计

```
GET /api/v1/strategy-allocations/{publicId}/stats
```

```json
{
  "publicId": "…",
  "allocatedAmount": "4000.00",
  "equity": "4120.50",
  "realizedPnl": "120.50",
  "unrealizedPnl": "0.00",
  "fees": "3.20",
  "closedTrades": 4,
  "winCount": 3,
  "winRate": "0.75",
  "maxDrawdown": "0.00",
  "ordersCount": 6
}
```

## 6. 订阅绑定桶

`PUT /api/v1/strategy-subscriptions/{publicId}/execution`

```json
{ "mode": "PAPER", "allocationPublicId": "…", "qty": "1" }
```

- `allocationPublicId` 必须与订阅的 `strategy_id` 一致，且属于同一账户；
- 兼容旧字段 `accountPublicId`：两者都给时必须一致，否则 400 `ALLOCATION_ACCOUNT_MISMATCH`；
- 两者都不给且 `mode != OFF` → 400 `EXECUTION_BINDING_REQUIRED`（P1 起强制；P0 保留回退到账户）。

## 7. 计划/订单/持仓

- `position_plans.allocation_id`、`orders.allocation_id` 由执行链路写入；
- `GET /api/v1/paper/accounts/{accountPublicId}` 的持仓按 `allocationPublicId` 分组返回（P1）；
- 旧记录 `allocation_id` 为空时按默认桶展示。

## 8. 错误码

| 码 | HTTP | 含义 |
| --- | --- | --- |
| `ALLOCATION_EXISTS` | 409 | 同账户同策略已有桶 |
| `ALLOCATION_OVER_BUDGET` | 400 | 分配总额超过账户现金 |
| `ALLOCATION_IN_USE` | 409 | 有持仓/在途计划，不能删 |
| `ALLOCATION_ACCOUNT_MISMATCH` | 400 | 桶与账户/策略不匹配 |
| `EXECUTION_BINDING_REQUIRED` | 400 | 非 OFF 模式必须绑定账户或桶 |
