# TradePulse：OKX LIVE 市价单（引擎）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-okx-live-orders-design.md)

无强制新 HTTP。若 `POST /api/v1/paper/orders` 的 LIVE+connection 曾拒绝非 Binance，本刀改为接受 ACTIVE `OKX`/`OKX_DEMO`（CRYPTO）。

| 变量 | 含义 |
| --- | --- |
| `TRADEPULSE_LIVE_TRADING` | 开闸才下单/查询 |
| `TRADEPULSE_ALLOW_MAINNET` | 允许 OKX 非模拟真盘 |
| `TRADEPULSE_OKX_BASE_URL` | 可选覆盖 base（测 Mock） |
