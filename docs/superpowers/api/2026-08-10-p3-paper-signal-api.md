# TradePulse P3.6：信号驱动 PAPER API

**Status:** Approved（对话确认 2026-08-10）  
**Related:** [design](../specs/2026-08-10-p3-paper-signal-design.md)、[p3-paper-api](2026-08-09-p3-paper-api.md)、[P2 策略 API](2026-08-01-p2-strategy-signals-api.md)、[P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)、[web-strategy-workspace-api](2026-08-08-web-strategy-workspace-api.md)

全局：金额 JSON **字符串**、禁止客户端传 `userId`、Access Token — 见 P0。  
手动 PAPER 端点仍以 [p3-paper-api](2026-08-09-p3-paper-api.md) 为准；本文件为**增量**。

---

## 策略执行配置

| 方法 | 路径 | 鉴权 | 成功 |
| --- | --- | --- | --- |
| PUT | `/api/v1/strategies/{publicId}/execution` | Access | **200** StrategyDetail（含 `execution`） |

### Body

```json
{
  "mode": "PAPER",
  "accountPublicId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "qty": "100"
}
```

| 字段 | 规则 |
| --- | --- |
| `mode` | 必填；`OFF` \| `PAPER`（本刀不接受 `LIVE` → **400**） |
| `accountPublicId` | `mode=PAPER` 时必填；须为当前用户 PAPER 账户；assetClass 须与策略一致，否则 **400** |
| `qty` | `mode=PAPER` 时必填；十进制字符串，> 0；CN_STOCK 建议为 100 倍数（也可留给撮合 REJECTED，实现与 design 锁定一致：**保存时校验 100 倍** → 非法 **400**） |
| `mode=OFF` | 可省略账户/qty；服务端可写 `{"mode":"OFF"}` |

他人策略 → **403**；不存在 → **404**。

### StrategyDetail 增量

```json
{
  "execution": {
    "mode": "PAPER",
    "accountPublicId": "…",
    "qty": "100"
  }
}
```

`mode=OFF` 时 `accountPublicId` / `qty` 可为 `null`。  
列表 Summary 可不返回 `execution`（详情必有）。

---

## 订单响应增量（PAPER）

既有 Order JSON 增加（若尚无）：

| 字段 | 说明 |
| --- | --- |
| `strategyPublicId` | 信号单非 null；手动单 null |

列表/详情均返回。手动下单 API 不变（仍必传 `price`）。

---

## 非 HTTP

| 机制 | 说明 |
| --- | --- |
| `pg_notify('signal_created', …)` | runner 已发；engine 本刀 MVP 仅短轮询/sweep（LISTEN 可选后续） |
| 信号 → 单 | engine 写 `orders`；`price`=对应 candle close；`client_order_id` 幂等 |

**无** Java→Python 下单 HTTP。

---

## 错误码

沿用 P0：`VALIDATION_ERROR`、`NOT_FOUND`、`FORBIDDEN`、`UNAUTHORIZED`、`CONFLICT`（若有）。

| 场景 | 建议 |
| --- | --- |
| LIVE / 非法 mode | 400 |
| 账户不匹配 | 400 |
| qty 非法 | 400 |

---

## 本刀不做

- LIVE execution
- 半自动确认 API
- 改手动单 price 可选
