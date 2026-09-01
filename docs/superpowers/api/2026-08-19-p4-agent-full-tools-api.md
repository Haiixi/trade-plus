# P4 Agent / MCP 全功能工具（API）

**日期**：2026-08-19  
**Slug**：`p4-agent-full-tools`  
**对齐**：[design](../specs/2026-08-19-p4-agent-full-tools-design.md)

全局约定见 P0 API（Base URL、错误体、`publicId`、禁止客户端传 `userId`）。

## 不变端点

| Method | Path | 说明 |
| --- | --- | --- |
| GET | `/api/v1/agent/tools` | 工具清单（name + description + JSON Schema properties/required） |
| POST | `/api/v1/agent/tools/{name}` | 调用工具；body 为参数对象 |
| POST | `/api/v1/agent/chat/completions` | 无 LLM：关键词 → list；有 LLM：全量 tools |
| MCP | `/mcp`、`/sse`+`/message` | `tools/list` / `tools/call` 委托同一服务 |

## 工具名（摘要）

### 读

`list_strategies` · `get_strategy` · `list_strategy_signals` · `list_strategy_books` · `get_strategy_book` · `list_subscriptions` · `list_backtests` · `get_backtest` · `get_backtest_result` · `list_backtest_equity` · `list_connections` · `get_connection` · `list_paper_accounts` · `get_paper_account` · `list_orders` · `list_instruments` · `get_instrument` · `list_candles` · `get_indicators` · `list_categories` · `list_watchlist_groups` · `list_watchlist_items` · `web_search` · `web_fetch`

#### `web_search`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `query` | string | required；搜索词 |
| `limit` | integer | optional；1–10，默认配置 `tradepulse.agent.web.max-results` |

返回：`{ query, provider, abstract?, abstractUrl?, hits:[{title,url,snippet}] }`（DuckDuckGo，无需 API key）。

#### `web_fetch`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `url` | string | required；仅 `http`/`https`；拒绝 localhost / 私网解析 |
| `maxChars` | integer | optional；正文截断上限 |

返回：`{ url, title?, text, chars, truncated }`。

### 写

`create_strategy` · `create_strategy_version` · `pause_strategy` · `resume_strategy` · `create_subscription` · `patch_subscription` · `delete_subscription` · `update_subscription_execution` · `create_backtest` · `cancel_backtest` · `create_paper_account` · `update_paper_account` · `delete_paper_account` · `create_paper_order` · `cancel_order` · `create_strategy_book` · `update_strategy_book` · `replace_book_members` · `delete_strategy_book` · `create_watchlist_group` · `add_watchlist_item` · `remove_watchlist_item` · `delete_watchlist_group`

参数字段与对应 REST DTO 同名（camelCase）。时间用 ISO-8601。`create_paper_order` 忽略客户端 `mode`，固定 PAPER。

## 错误

未知工具 → `NOT_FOUND`；缺参 → `VALIDATION_ERROR`；业务错误透传域服务 `ApiException`。
