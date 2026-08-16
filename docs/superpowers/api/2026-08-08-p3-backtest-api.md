# TradePulse P3 回测 API

**Status:** Approved（对齐 [p3-backtest-design](../specs/2026-08-08-p3-backtest-design.md)；含 followLive 增量）  
**Related:** [P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)、[P2 策略 API](2026-08-01-p2-strategy-signals-api.md)、[web-strategy-workspace-api](2026-08-08-web-strategy-workspace-api.md)  
**废弃：** [2026-08-01-p3-backtest-paper-api](2026-08-01-p3-backtest-paper-api.md) 中的逐 bar Python HTTP；PAPER 见 [p3-paper-api](2026-08-09-p3-paper-api.md)。

全局：Base URL、错误体、`publicId`、禁止客户端传 `userId`、金额 JSON **字符串**、时间 ISO-8601 — 见 P0。均需 Access Token。

---

## 回测任务

| 方法 | 路径 | 鉴权 | 成功 |
| --- | --- | --- | --- |
| POST | `/api/v1/backtests` | Access | **201** JobSummary |
| GET | `/api/v1/backtests` | Access | **200** `{ "items": [ JobSummary, … ] }` |
| GET | `/api/v1/backtests/{publicId}` | Access | **200** JobDetail |
| GET | `/api/v1/backtests/{publicId}/result` | Access | **200** BacktestResult；无结果 → **404** |
| GET | `/api/v1/backtests/{publicId}/equity` | Access | **200** `{ "items": [ { "ts", "equity" }, … ] }` |
| POST | `/api/v1/backtests/{publicId}/cancel` | Access | **200** 更新后 JobDetail |

他人任务 → **403** `FORBIDDEN`；不存在 → **404**。

### POST `/api/v1/backtests` body

```json
{
  "strategyPublicId": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "startTime": "2025-01-01T00:00:00Z",
  "endTime": "2025-06-01T00:00:00Z",
  "initialCash": "10000",
  "allowGaps": false,
  "followLive": false
}
```

| 字段 | 规则 |
| --- | --- |
| `strategyPublicId` | 必填；须属当前用户 |
| `startTime` / `endTime` | 必填；`startTime` ≤ `endTime`；`followLive=true` 时 `endTime` 为历史回放终点 |
| `initialCash` | 可选；十进制字符串；默认 `"10000"`；须 > 0 |
| `allowGaps` | 可选；默认 `false` |
| `followLive` | 可选；默认 `false`；`true` 时回放完成后保持 `RUNNING`，随本地库新 bar 增量推进 |

**变更（2026-08-16 策略订阅）：** body **必须**带 `instrumentId` + `interval`（或 `subscriptionPublicId` 二选一）；不再从策略行拷贝。见 [策略订阅 API](2026-08-16-p2-strategy-subscriptions-api.md)。  
仍禁止客户端传 `userId`。

**策略门禁：** `status=ACTIVE` 且最新版本 `transpileStatus=OK`；否则 **409** `CONFLICT`（或 `VALIDATION_ERROR`，实现锁定一种并测）。

创建后：`status=PENDING`；`params_hash` 由服务端计算（含 `followLive`）；可选 `NOTIFY backtest_job_created`。

### JobSummary / JobDetail

```json
{
  "publicId": "…",
  "strategyPublicId": "…",
  "instrumentId": "BINANCE:SPOT:BTCUSDT",
  "interval": "1h",
  "startTime": "2025-01-01T00:00:00Z",
  "endTime": "2025-06-01T00:00:00Z",
  "initialCash": "10000",
  "allowGaps": false,
  "followLive": false,
  "status": "RUNNING",
  "paramsHash": "…",
  "dataAsOf": null,
  "barCount": null,
  "errorMessage": null,
  "createdAt": "…",
  "updatedAt": "…"
}
```

`status`：`PENDING` \| `RUNNING` \| `SUCCEEDED` \| `FAILED` \| `CANCELLED`。

`followLive=true`：历史回放完成后仍为 `RUNNING`（增量中）；`/result` 与 `/equity` 可在有结果行后读取并随增量更新。停止增量：`POST .../cancel` → `CANCELLED`。

列表查询可选：`?status=SUCCEEDED`。

### BacktestResult

```json
{
  "equity": "12345.67",
  "pnl": "2345.67",
  "maxDrawdown": "0.12",
  "tradeCount": 4,
  "gaps": null,
  "updatedAt": "…"
}
```

宽松模式下 `gaps` 为缺失区间数组（字符串或 `{from,to}` 对象，实现时锁定并与 design 一致）。

### Equity 查询

| Query | 规则 |
| --- | --- |
| `limit` | 默认 1000，最大 5000 |
| `from` / `to` | 可选，按 `ts` 过滤 |
| `cursor` | 可选，实现时若需分页再定（可首版只用 limit+from） |

按 `ts` 升序。

### Cancel

仅 `PENDING` / `RUNNING` → `CANCELLED`；否则 **409**。

---

## 错误码（增量用法）

沿用 P0：`VALIDATION_ERROR`、`NOT_FOUND`、`FORBIDDEN`、`CONFLICT`、`UNAUTHORIZED`。

| 场景 | 建议 |
| --- | --- |
| 策略不可跑 | 409 |
| 非法区间 / cash | 400 |
| 结果尚未写出 | 404 on `/result` |

---

## 非 HTTP

| 机制 | 说明 |
| --- | --- |
| `pg_notify('backtest_job_created', …)` | 可选；worker 亦应短轮询 PENDING |
| Worker 心跳 | 历史回放与 follow-live 轮询期间更新 `heartbeat_at`；超时 60s 可重置为 PENDING 全量重算 |

**无** Java→Python 的 `/v1/backtest/*` HTTP。

---

## 本刀不做

- 断点续算（超时 reclaim 后全量重算）
- 手续费/滑点、多标的组合
