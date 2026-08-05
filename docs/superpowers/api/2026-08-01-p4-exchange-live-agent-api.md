# TradePulse P4 交易所 / LIVE / 融合 / Agent API

**Status:** Draft（待对应 design 确认后同步）  
**Related:** [P4 实现计划](../plans/2026-08-01-p4-exchange-live-agent.md)、[P0 API 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

## 交易所连接

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/exchange/connections` | Access | `venue`, `network`, `label`, `apiKey`, `apiSecret`, `passphrase?`, `permissions` |
| GET | `/api/v1/exchange/connections` | Access | 列表（**永不返回 secret**） |
| POST | `/api/v1/exchange/connections/{publicId}/verify` | Access | 连通性与权限校验 |
| DELETE | `/api/v1/exchange/connections/{publicId}` | Access | 吊销/删除 |

`network`：`MAINNET` \| `TESTNET`；`venue`：`BINANCE` \| `OKX`。

## 下单

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/orders` | Access | `mode=PAPER\|LIVE`, `instrumentId`, `side`, `quantity`, …；LIVE 必须已绑有效连接 |

## 策略组合（融合）

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/strategy-books` | Access | `name`, `assetClass`, `fusionPolicy`, `config`, `members[]` |
| GET | `/api/v1/strategy-books` | Access | 列表 |
| GET | `/api/v1/strategy-books/{publicId}` | Access | 详情 |
| POST | `/api/v1/strategy-books/{publicId}/fuse` | Access | 拉取成员最新信号 → Python 融合 → 可落库融合信号 |

`fusionPolicy`：`WEIGHT` \| `PRIORITY` \| `VOTE` \| `SAME_DIRECTION_SUM` \| `CONFLICT_DROP`。

## Agent / MCP / 双协议（只读工具）

| 方法 | 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| GET | `/mcp/v1/tools` | Access | 工具列表 |
| POST | `/mcp/v1/tools/call` | Access | `{ "name", "arguments" }` |
| POST | `/openai/v1/chat/completions` | Access | OpenAI 兼容薄封装（工具路由） |
| POST | `/anthropic/v1/messages` | Access | Anthropic 兼容薄封装 |

**工具名（初版）：** `list_strategies`, `get_backtest_result`, `list_candles`, `list_exchange_connections`, `list_signals`。  
**安全：** 任何 Agent 响应不得包含 API Secret / 明文密钥。

## Python 内网（仅 Java 调用）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/v1/fusion/apply` | 融合运算 |

请求/响应带 `contractVersion`（当前 `"1"`）。
