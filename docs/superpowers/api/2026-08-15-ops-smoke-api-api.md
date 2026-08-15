# TradePulse：冒烟脚本（无新 API）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-ops-smoke-api-design.md)

使用既有：

- `POST /api/v1/auth/login`（或 register）
- `GET /api/v1/strategies`
- `GET /api/v1/strategy-books`
- `GET /api/v1/agent/tools`
- `GET /api/v1/marketdata/indicators/recompute`（需 JWT）
