# TradePulse：Agent LLM 配置

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-agent-llm-design.md)、[agent api](2026-08-15-p4-agent-readonly-api.md)

HTTP 路径不变：`POST /api/v1/agent/chat/completions`。

| 配置 / 环境变量 | 含义 |
| --- | --- |
| `tradepulse.agent.llm.base-url` / `TRADEPULSE_AGENT_LLM_BASE_URL` | 例如 `https://api.openai.com`；空=禁用 |
| `tradepulse.agent.llm.api-key` / `TRADEPULSE_AGENT_LLM_API_KEY` | Bearer |
| `tradepulse.agent.llm.model` / `TRADEPULSE_AGENT_LLM_MODEL` | 默认 `gpt-4o-mini` |
| `tradepulse.agent.llm.path` / `TRADEPULSE_AGENT_LLM_PATH` | 默认 `/v1/chat/completions` |
| `tradepulse.agent.llm.timeout` / `TRADEPULSE_AGENT_LLM_TIMEOUT` | 默认 `30s`；超时 → 503 |

请求体/响应体保持现有 Agent chat DTO；`choices[0].message.content` 为助手文本。
