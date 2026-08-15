# TradePulse：指标重算取消 API

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p1-recompute-cancel-design.md)

| 方法 | 路径 | 成功 |
| --- | --- | --- |
| POST | `/api/v1/marketdata/indicators/recompute/{jobId}/cancel` | **200** `RecomputeJobResponse`（status=`CANCELLED`） |

- 他人 job → **403**；不存在 → **404**
- 已是 `SUCCEEDED`/`FAILED`/`CANCELLED` → **409**（或与回测一致的错误码）
- `PENDING`：直接 CANCELLED，worker claim 失败即退出
- `RUNNING`：标 CANCELLED；worker 下一轮间隙退出，不调用 `markSucceeded`
