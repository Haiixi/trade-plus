# TradePulse：StrategyBook 融合（起步）API 说明

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-strategy-book-fusion-design.md)

本刀**无新 HTTP**。融合由 runtime worker 写 `signals.book_id`。

运维：

| 变量 | 默认 | 含义 |
| --- | --- | --- |
| `FUSION_POLL_SEC` | `5` | 扫描间隔 |
| `RUNNER_ID` | — | 与其他 worker 一致可复用 |

后续若暴露只读：`GET /api/v1/strategy-books/{id}/signals`（本刀不做）。
