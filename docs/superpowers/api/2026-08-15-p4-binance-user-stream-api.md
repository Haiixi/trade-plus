# TradePulse：Binance user stream（无新 HTTP）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-binance-user-stream-design.md)

| 变量 | 默认 | 含义 |
| --- | --- | --- |
| `TRADEPULSE_BINANCE_USER_STREAM` | 关 | 开才维持 listenKey/WS |
| `BINANCE_LISTEN_KEY_PUT_SEC` | `1800` | 续期间隔 |
| `TRADEPULSE_BINANCE_WS_BASE` | 按网络推导 | 可测时覆盖 |

无 REST API 变更。
