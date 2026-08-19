# P4 Agent / MCP 全功能工具（实现计划）

**相关文档**

- [设计](../specs/2026-08-19-p4-agent-full-tools-design.md)
- [API](../api/2026-08-19-p4-agent-full-tools-api.md)

## 任务

1. 扩展 `ToolDescriptor`（properties / required）；重写 `AgentToolService` 注册与 invoke。
2. `McpToolBridge` 用 descriptor schema，不再写死 `list_orders`。
3. 更新 `AgentChatService` / `AgentLlmClient.SYSTEM_PROMPT` / presets / 前端 `mcpRoute`。
4. README 入口；API 测（tools 数量、create_paper_order 强制 PAPER、未知工具）。

- [x] 扩展 `ToolDescriptor` + `AgentToolService` 全量读写
- [x] `McpToolBridge` 用 descriptor schema
- [x] Chat / SYSTEM_PROMPT / presets / 前端 `mcpRoute`
- [x] README + `AgentFullToolsApiTest` 绿
