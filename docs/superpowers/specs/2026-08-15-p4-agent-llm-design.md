# TradePulse：Agent OpenAI 兼容 LLM（可选）

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [agent readonly](2026-08-15-p4-agent-readonly-design.md)  
**API：** [2026-08-15-p4-agent-llm-api](../api/2026-08-15-p4-agent-llm-api.md)

## Goals

- 当配置了 `tradepulse.agent.llm.base-url` + `api-key`（环境变量覆盖）时，`POST /api/v1/agent/chat/completions` 将用户消息转发到 OpenAI 兼容 `POST {base}/v1/chat/completions`（或可配 path）。
- System prompt 限定：**只读助手**；不得建议撤资/改密。只读 function calling 见后续 [tool-calling](2026-08-15-p4-agent-tool-calling-design.md)；本刀不引入写库 tool。
- 未配置 LLM 时保持现有 keyword 路由（零破坏）。
- 超时、非 2xx → 502/503 风格错误体（沿用全局 ErrorResponse）。
- 可选：LLM 回复后仍可在本地拼一段「可用工具」提示（简短）。

## Non-goals

- MCP stdio、多轮会话持久化、流式 SSE、密钥写入 DB

## Acceptance

- [ ] 无配置 → keyword 行为不变（现有测绿）
- [ ] MockWebServer：有配置时转发并返回模型 content
- [ ] FE 无需改（同一 chat API）
