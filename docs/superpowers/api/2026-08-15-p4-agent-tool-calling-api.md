# TradePulse：Agent tool-calling（路径不变）

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-agent-tool-calling-design.md)

仍为 `POST /api/v1/agent/chat/completions`。客户端无感知 tool 协议；工具仅服务端与上游 LLM 之间使用。

`GET /api/v1/agent/tools` 描述保持；LLM `tools` JSON schema 与之对齐（`list_orders` 参数 `accountPublicId` string required）。

## 上游协议（服务端 → OpenAI 兼容 LLM）

仅当 `tradepulse.agent.llm` 已启用。客户端请求/响应体不变，见 [只读 API](2026-08-15-p4-agent-readonly-api.md) 与 [LLM API](2026-08-15-p4-agent-llm-api.md)。

1. **首轮** `POST {base}{path}`：`messages`（system + user）+ `tools`（OpenAI function 风格，仅下列 5 个只读工具）。system 声明只能使用这些 read-only tools。
2. 若助手消息含 `tool_calls`：对每个 call 执行 `AgentToolService.invoke(principal, name, args)`，结果序列化为 JSON 字符串。未知 tool 或校验失败 → `role=tool` 的 error 文本，不抛到客户端（避免打断会话）。
3. **次轮**：先前 messages + assistant `tool_calls` 消息 + `role=tool` 结果；**不传 `tools`**（或空数组），迫使模型返回文本。`choices[0].message.content` 回给客户端。
4. 最多 1 轮 tool。次轮若仍返回 `tool_calls` 或空 content：用本地 `AgentChatService` format 助手或拼接 JSON，不再请求第三次。

| name | parameters |
| --- | --- |
| `list_strategies` | `{}` |
| `list_backtests` | `{}` |
| `list_connections` | `{}` |
| `list_paper_accounts` | `{}` |
| `list_orders` | `{ "accountPublicId": string }` required |

禁止任何写操作 tool。未配置 LLM 时仍走关键词路由。
