# P4 Agent 只读 LLM tool-calling 实现计划

> 连续交付。本刀只给已启用的 LLM chat 挂只读 function calling，不改客户端协议，不做写操作 tool。

**Goal:** LLM 启用时，`chat/completions` 向模型提供 5 个只读 tools；最多 1 轮 `tool_calls` → 本地 `AgentToolService.invoke` → 再请求一次最终文本。

**相关：** [design](../specs/2026-08-15-p4-agent-tool-calling-design.md) · [api](../api/2026-08-15-p4-agent-tool-calling-api.md)

## 范围

1. `AgentLlmClient`：`completeWithTools(messages, tools)` 解析 `content` / `tool_calls`；`complete(String)` 仍可用。
2. `AgentChatService`：启用 LLM 时首轮带 tools；执行只读 invoke；次轮不带 tools；未知 tool 以 tool error 回传，不打断会话。
3. 无 LLM 时 keyword 路径不变。
4. 测试：MockWebServer 两轮请求；`AgentApiTest` / `AgentLlmClientTest` 仍绿。
