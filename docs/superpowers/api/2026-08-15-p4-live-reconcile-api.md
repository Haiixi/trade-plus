# TradePulse：LIVE reconcile（无新 HTTP API）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-live-reconcile-design.md)

引擎内部轮询；无 REST 变更。运维环境变量：

| 变量 | 默认 | 含义 |
| --- | --- | --- |
| `LIVE_RECONCILE_SEC` | `60` | 对账间隔秒 |
| `TRADEPULSE_LIVE_TRADING` | 关 | 未开则不对交易所发查询 |
