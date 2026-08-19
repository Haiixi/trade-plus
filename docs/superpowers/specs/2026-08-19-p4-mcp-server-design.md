# TradePulse：P4 MCP Server（Streamable HTTP）设计

**Status:** Approved（连续交付 2026-08-19）  
**Date:** 2026-08-19  
**Related:** [Agent 只读](2026-08-15-p4-agent-readonly-design.md)、[tool-calling](2026-08-15-p4-agent-tool-calling-design.md)  
**API：** [2026-08-19-p4-mcp-server-api](../api/2026-08-19-p4-mcp-server-api.md)

---

## 1. Goals

- 同进程 Spring Boot 暴露 **真 MCP**：
  - **Streamable HTTP**：`/mcp`
  - **HTTP + SSE**（兼容）：`GET /sse` + `POST /message`
- 外部客户端（Cursor / Claude Desktop 等）用 **Bearer JWT** 连接后，可 `tools/list` / `tools/call`。
- **Web AI 工作台**默认用浏览器 MCP **SSE** 客户端（`GET /sse` + `POST /message`）调只读工具。
- 工具实现 **零分叉**：全部委托现有 `AgentToolService` 六件套。
- 废止旧 P4 文档中的假 REST「`GET/POST /mcp/v1/tools`」表述；该路径 **不实现**。

## 2. Non-goals

- 站内 Agent 把 LLM 改造成 MCP Client 中转（本刀 LLM 仍走 `/api/v1/agent/chat/completions`）
- stdio 独立进程 / 侧车
- 写操作工具、扩行情/signals/subscriptions
- Anthropic Messages 兼容端点
- Spring AI 整包依赖（避免与 Boot 4.1 纠缠）

## 3. Architecture

```
Cursor/Claude --Streamable HTTP + JWT--> /mcp
Cursor(SSE)   --GET /sse + POST /message--> SSE transport
Web AgentPage --GET /sse + POST /message--> SSE transport
                      |                              |
                      +-------------+-----------------+
                                   v
                             McpToolBridge
                                   |
                                   v
                            AgentToolService
```

- `/api/v1/agent/tools*` 与 `/api/v1/agent/chat/completions` **保持不变**（HTTP 直调旁路）。
- MCP 会话内工具调用从 `SecurityContextHolder` 取 `AuthUserPrincipal`；无认证禁止 call。

## 4. Tools（与 Agent 一致）

| name | 参数 | 行为 |
| --- | --- | --- |
| `list_strategies` | — | 当前用户策略摘要 |
| `list_backtests` | — | 最近回测 ≤20 |
| `list_connections` | — | 交易所连接（无密钥） |
| `list_paper_accounts` | — | PAPER 账户摘要 |
| `list_orders` | `accountPublicId`（必填） | 最近订单 ≤20 |
| `list_strategy_books` | — | Book 摘要 ≤20 |

## 5. Security

- `/mcp`、`/sse`、`/message` 及其子路径必须 **authenticated**（与 `/api/v1/**` 同级）。
- 任何 MCP 工具结果不得含 apiKey / apiSecret / passphrase 明文或密文（复用现有 redacted 列表）。

## 6. Acceptance

- [ ] 带 JWT：`initialize`、`tools/list`、`tools/call`（至少 `list_strategies`）成功
- [ ] 无 JWT：`/mcp` → 401
- [ ] `list_connections` 响应无 secret 子串
- [ ] Agent chat 行为不变；README 不再宣称假 MCP / Anthropic
