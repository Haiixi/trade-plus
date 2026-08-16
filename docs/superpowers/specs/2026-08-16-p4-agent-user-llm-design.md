# TradePulse：账号级 Agent LLM 配置

**Status:** Approved（2026-08-16）  
**Date:** 2026-08-16  
**Related:** [agent llm 全局](2026-08-15-p4-agent-llm-design.md)（运行时废弃为唯一来源）  
**API：** [2026-08-16-p4-agent-user-llm-api](../api/2026-08-16-p4-agent-user-llm-api.md)

## Goals

- 每个登录用户自行配置 OpenAI 兼容 LLM：`baseUrl`、`apiKey`（AES 密文）、`model`、`path`、`enabled`。
- Chat **仅**使用该用户配置；未配齐（缺 baseUrl 或 apiKey）或 `enabled=false` → **关键词路由**（不读全局 env LLM）。
- 预制指令列表可供用户点选填入（并可一键发送）；列表服务端静态返回。
- GET settings **永不**回显 apiKey 明文，仅 `apiKeySet: boolean`。

## Non-goals

- 全局 env 作为运行时回退；多厂商 SDK；流式 SSE

## Schema V21

V19/V20 已用于 A 股行情增量；本表为 **V21**。

```sql
user_agent_settings (
  user_id PK FK users,
  enabled boolean not null default false,
  base_url varchar(512),
  api_key_enc text,
  model varchar(128),
  path varchar(256) default '/v1/chat/completions',
  updated_at timestamptz
)
```

## UI

- Agent 页：预制 chip + 简短「去账户配置 LLM」入口；有配置时提示已启用。
- 账户页：LLM 配置表单（baseUrl / apiKey / model / path / enabled）。

## Acceptance

- [ ] CRUD settings + presets API 测
- [ ] 用户 A 的 key 不影响用户 B；无配置走 keyword
- [ ] FE 可保存配置并点选预制指令；`npm run build`
