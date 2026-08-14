# TradePulse：策略回测 Tab 打磨 API

**Status:** Approved（对话确认 2026-08-14）  
**Related:** [design](../specs/2026-08-14-backtest-tab-polish-design.md)、[p3-backtest-api](2026-08-08-p3-backtest-api.md)

本刀为 **纯前端 UX**；**无**新增或变更 HTTP 端点。

回测创建 / 列表 / 详情 / 取消 / result / equity 仍以 [p3-backtest-api](2026-08-08-p3-backtest-api.md) 为准。

## 本刀不做

- 新 query（如按 `strategyPublicId` 服务端过滤）— 前端继续拉列表后过滤
- Job / Result 字段增删
