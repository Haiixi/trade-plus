# TradePulse：P4 Agent 只读 API

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-agent-readonly-design.md)、[P0](2026-08-01-p0-engineering-skeleton-api.md)

均需 Access Token。

## GET `/api/v1/agent/tools`

**200** `{ "items": [ { "name", "description" }, … ] }`

## POST `/api/v1/agent/tools/{name}`

Body：可选 JSON 参数（如 `{ "accountPublicId": "…" }`）。  
**200** 工具结果 JSON（结构随工具变）。未知工具 → **404**。

## POST `/api/v1/agent/chat/completions`

OpenAI 形极简：

```json
{
  "model": "tradepulse-tools",
  "messages": [{ "role": "user", "content": "列出我的策略" }]
}
```

**200**

```json
{
  "id": "…",
  "object": "chat.completion",
  "choices": [{
    "index": 0,
    "message": { "role": "assistant", "content": "…" }
  }]
}
```

路由规则（大小写不敏感，命中第一个）：

| 关键词 | 工具 |
| --- | --- |
| 策略 / strateg | list_strategies |
| 回测 / backtest | list_backtests |
| 连接 / exchange / 密钥 | list_connections |
| 账户 / account | list_paper_accounts |
| 订单 / order | list_orders（无 accountPublicId 则提示需指定） |

未命中 → 文本说明可用指令。
