# TradePulse：OKX private WS（无新 HTTP）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-okx-private-ws-design.md)

| 变量 | 默认 | 含义 |
| --- | --- | --- |
| `TRADEPULSE_OKX_PRIVATE_WS` | 关 | 开才维持 OKX 私有 WS（还须 `TRADEPULSE_LIVE_TRADING=1`） |
| `TRADEPULSE_OKX_WS_URL` | `wss://ws.okx.com:8443/ws/v5/private` | 可测时覆盖；DEMO 默认同一 URL（demo 账户密钥，无 `x-simulated-trading`） |

无 REST API 变更。MAINNET（`venue=OKX`，非 `OKX_DEMO`）仍受 `TRADEPULSE_ALLOW_MAINNET`。
