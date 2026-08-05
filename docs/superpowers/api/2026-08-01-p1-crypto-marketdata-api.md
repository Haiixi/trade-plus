# TradePulse P1 加密行情 API

**Status:** Superseded（2026-08-03）→ [2026-08-03-p1-marketdata-watchlist-api](2026-08-03-p1-marketdata-watchlist-api.md)  
**Related:** [新 P1 计划](../plans/2026-08-03-p1-marketdata-watchlist.md)、[P0 API 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/marketdata/sync/binance` | Access | Query：`symbol`, `interval`, `limit`；拉取并落库 |
| POST | `/api/v1/marketdata/sync/okx` | Access | Query：`symbol`（如 `BTC-USDT`）, `bar`, `limit` |
| GET | `/api/v1/marketdata/candles` | Access | Query：`instrumentId`, `venue`, `interval`；返回最近 K 线列表 |
| WS | `/ws/marketdata` | Access（连接时带 token，具体握手方案在 P1 design 定） | 推送最新 candle 事件 |

**响应字段（candle）建议：** `instrumentId`, `venue`, `interval`, `openTime`, `open`, `high`, `low`, `close`, `volume`（金额用字符串，避免浮点误差）。

**instrumentId 格式：** `{VENUE}:{PRODUCT}:{SYMBOL}`，例：`BINANCE:SPOT:BTCUSDT`。
