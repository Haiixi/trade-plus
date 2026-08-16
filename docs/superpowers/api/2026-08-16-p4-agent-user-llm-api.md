# TradePulse：账号级 Agent LLM API

**Status:** Approved（2026-08-16）  
**Related:** [design](../specs/2026-08-16-p4-agent-user-llm-design.md)

### GET `/api/v1/agent/settings`

**200**

```json
{
  "enabled": false,
  "baseUrl": "",
  "model": "gpt-4o-mini",
  "path": "/v1/chat/completions",
  "apiKeySet": false
}
```

无行时返回上述默认（不建行）。

### PUT `/api/v1/agent/settings`

```json
{
  "enabled": true,
  "baseUrl": "https://api.openai.com",
  "apiKey": "sk-…",
  "model": "gpt-4o-mini",
  "path": "/v1/chat/completions"
}
```

- `apiKey` 省略或空串：保留原密文（若尚无密钥且 `enabled=true` → **400**）。
- `enabled=true` 时须有非空 `baseUrl`，且最终有密钥。
- **200** 同 GET（仍不回显 key）。

### GET `/api/v1/agent/prompt-presets`

**200** `{ "items": [ { "id": "list_strategies", "label": "列出我的策略", "prompt": "列出我的策略" }, … ] }`

### Chat

`POST /api/v1/agent/chat/completions` 行为不变；是否走 LLM 取决于**当前用户** settings，与全局 `tradepulse.agent.llm.*` 无关（该配置仅可保留作 HTTP timeout 等非密钥默认，可不读 key/url）。
