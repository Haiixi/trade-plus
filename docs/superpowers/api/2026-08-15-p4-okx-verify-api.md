# TradePulse：OKX verify API 说明

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-okx-verify-design.md)、[exchange api](2026-08-14-p4-exchange-connections-api.md)

沿用既有路径（实际为 `/api/v1/exchange/connections`）：

- `POST /api/v1/exchange/connections` — `venue` 允许 `BINANCE` / `OKX` / `OKX_DEMO`；`network` 仍为 `TESTNET` \| `MAINNET`。OKX / OKX_DEMO **必须** `passphrase`，否则 **400**。
- `POST /api/v1/exchange/connections/{publicId}/verify` — OKX 签名 `GET /api/v5/account/balance`（只读）。

无新路径。创建校验失败仍 **400** 与既有错误体；verify 探测失败仍 **200** + `status=INVALID`（与 Binance 一致）。

### OKX 签名探测

| 项 | |
| --- | --- |
| Headers | `OK-ACCESS-KEY` / `OK-ACCESS-SIGN` / `OK-ACCESS-TIMESTAMP` / `OK-ACCESS-PASSPHRASE` |
| Demo | `venue=OKX_DEMO` 或 `venue=OKX` + `network=TESTNET` → 另加 `x-simulated-trading: 1`；base `tradepulse.exchange.okx.demo-base-url`（默认 `https://www.okx.com`） |
| Prod | `venue=OKX` + `network=MAINNET` → `tradepulse.exchange.okx.base-url` |
| 成功 | 响应 `code=0` → `ACTIVE` + `lastVerifiedAt` |
| 失败 | `INVALID` + `lastError`（不回显密钥） |

LIVE 下单不走 OKX 交易 API；engine 对 `OKX*` 直接 `REJECTED` `OKX_BROKER_NOT_ENABLED`。
