# TradePulse：P4 MCP Server API

**Status:** Approved（2026-08-19）  
**Related:** [design](../specs/2026-08-19-p4-mcp-server-design.md)、[P0](2026-08-01-p0-engineering-skeleton-api.md)、[Agent 只读 API](2026-08-15-p4-agent-readonly-api.md)

## 传输

| 项 | 值 |
| --- | --- |
| 协议 | MCP（JSON-RPC 2.0） |
| 传输 A | **Streamable HTTP**（推荐） |
| 端点 A | `/mcp`（POST / GET；GET 可开 SSE 流） |
| 传输 B | **HTTP + SSE**（兼容旧客户端 / Cursor SSE 路径） |
| 端点 B | `GET /sse`（事件流，下发 message endpoint）+ `POST /message?sessionId=…` |
| 鉴权 | Access Token：`Authorization: Bearer <access>`（与 `/api/v1/**` 相同） |

无 token 或无效 → **401**（Spring Security），不进入 MCP 会话。

**不实现** 旧草案 `GET/POST /mcp/v1/tools`。

旁路（仍有效）：`GET/POST /api/v1/agent/tools*`。

## 能力

Server info：`name=tradepulse`，`version=0.1.0`。  
Capabilities：`tools`（listChanged 可 false）。本刀不暴露 resources / prompts。

## 工具

与 `AgentToolService` 同名：

| name | inputSchema |
| --- | --- |
| `list_strategies` | `{}` |
| `list_backtests` | `{}` |
| `list_connections` | `{}` |
| `list_paper_accounts` | `{}` |
| `list_orders` | `{ "accountPublicId": string }` required |
| `list_strategy_books` | `{}` |

`tools/call` 结果为 JSON 文本（`CallToolResult` content），结构与 `POST /api/v1/agent/tools/{name}` 相同业务载荷。

未知工具 / 校验失败：MCP 工具错误（`isError=true`），不泄露堆栈。

## Cursor / 前端

**Cursor Streamable HTTP（推荐）**

```json
{
  "mcpServers": {
    "tradepulse": {
      "url": "http://127.0.0.1:8080/mcp",
      "headers": {
        "Authorization": "Bearer <access_token>"
      }
    }
  }
}
```

**Cursor SSE（兼容）**

```json
{
  "mcpServers": {
    "tradepulse-sse": {
      "url": "http://127.0.0.1:8080/sse",
      "headers": {
        "Authorization": "Bearer <access_token>"
      }
    }
  }
}
```

**Web AI 工作台**：`apps/web` 默认用浏览器 `fetch` 连 `GET /sse` + `POST /message`（Bearer）；未配 LLM 时关键词 → `tools/call`；Vite 代理 `/sse`、`/message`。

生产环境将主机换成部署地址；token 用登录/refresh 拿到的 access（勿提交进仓库）。

## 安全

任何工具响应不得包含 `apiKey` / `apiSecret` / `passphrase` 明文或密文子串。
