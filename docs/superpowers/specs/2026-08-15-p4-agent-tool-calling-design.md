# TradePulse：Agent 只读 tool-calling

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [agent llm](2026-08-15-p4-agent-llm-design.md)、[agent readonly](2026-08-15-p4-agent-readonly-design.md)  
**API：** [2026-08-15-p4-agent-tool-calling-api](../api/2026-08-15-p4-agent-tool-calling-api.md)

## Goals

- LLM 已启用时：`chat/completions` 向模型提供 OpenAI `tools`（仅现有只读工具：`list_strategies` / `list_backtests` / `list_connections` / `list_paper_accounts` / `list_orders`）。
- 若响应含 `tool_calls`：服务端按属主执行 `AgentToolService.invoke`，把 JSON 结果作为 `role=tool` 消息再请求一次 LLM，返回最终文本。
- 最多 **1** 轮 tool → 再 1 次最终补全（防环）。第二次若仍 tool_calls → 忽略并拼本地 format 文本或简短错误提示。
- 无 LLM 时 keyword 路径不变。
- **禁止**任何写操作 tool。

## Non-goals

- 流式、多轮会话存储、MCP、客户端传任意 tool 名执行

## Acceptance

- [ ] MockWebServer：首轮 tool_calls → 本地 invoke → 次轮 content
- [ ] 无 LLM / 旧测仍绿
- [ ] 未知 tool_call name 不执行写库，返回 tool error 字符串给模型或跳过
