# TradePulse P3 回测与模拟盘 API

**Status:** Deprecated  
**替代：** [2026-08-08-p3-backtest-api](2026-08-08-p3-backtest-api.md)（回测首刀；无逐 bar HTTP、无 PAPER）  
**Related:** [旧计划](../plans/2026-08-01-p3-backtest-paper.md)、[P0 API 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

## 回测

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/backtests` | Access | Body：`strategyPublicId`, `instrumentId`, `interval`；创建任务并触发 Python |
| GET | `/api/v1/backtests/{publicId}` | Access | 任务状态 |
| GET | `/api/v1/backtests/{publicId}/result` | Access | 绩效快照（**Java 只读 PG**，由 Python 写入） |

**结果字段建议：** `equity`, `pnl`, `maxDrawdown`, `tradeCount`, `updatedAt`。

## 模拟盘

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/paper/accounts` | Access | `assetClass`, `cash`（币种默认 USDT/CNY 按资产线） |
| GET | `/api/v1/paper/accounts/{publicId}` | Access | 现金 + 持仓 |
| POST | `/api/v1/paper/orders` | Access | `accountPublicId`, `instrumentId`, `side`, `quantity`, `price`, 可选 `strategyPublicId` |

**模式：** 仅 `PAPER`。A 股账户最小规则：数量须为 100 股整数倍（不合格 → `400`）。

## Python 内网（仅 Java 调用）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/v1/backtest/start` | 启动回测任务状态 |
| POST | `/v1/backtest/on-bar` | 增量 bar，写回测结果到 PG |

请求/响应带 `contractVersion`（当前 `"1"`）。
