# TradePulse：任务中心 MVP API

**Status:** Approved（2026-08-14）  
**Related:** [design](../specs/2026-08-14-task-center-mvp-design.md)、[p1 indicators](2026-08-03-p1-marketdata-watchlist-api.md)、[p3-backtest-api](2026-08-08-p3-backtest-api.md)

回测端点不变。本文件仅 **recompute 列表增量** 与归属规则。

---

## GET `/api/v1/marketdata/indicators/recompute`

| | |
| --- | --- |
| 鉴权 | Access |
| 成功 | **200** `{ "items": [ RecomputeJob, … ] }` |

- 仅返回 `requested_by = 当前用户` 的任务，按 `createdAt` 降序，最多 **50**。
- `RecomputeJob` 字段同既有 `GET .../recompute/{jobId}`：`jobId, status, progressDone, progressTotal, errorMessage, createdAt, startedAt, finishedAt`。

---

## GET `/api/v1/marketdata/indicators/recompute/{jobId}`（收紧）

- 不存在 → **404**
- 存在但非本人 → **403** `FORBIDDEN`（本刀补齐）

---

## 本刀不做

- `POST .../cancel` for recompute
- 统一 `/api/v1/tasks`
