# TradePulse：P4 Agent 只读面（起步）设计

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [p4 full draft](2026-08-05-p4-exchange-live-agent-design.md)  
**API：** [2026-08-15-p4-agent-readonly-api](../api/2026-08-15-p4-agent-readonly-api.md)

---

## 1. Goals

- Java 提供只读 Agent 工具面：策略列表、回测任务、交易所连接（脱敏）、模拟盘账户摘要、订单摘要。
- OpenAI 兼容极简 `POST /api/v1/agent/chat/completions`：确定性关键词 → 调工具 → 返回文本；**不接真 LLM**。
- 任何响应不得含 apiKey/apiSecret/passphrase 明文或密文。

## 2. Non-goals

- 真 LLM、MCP stdio 服务、写操作（下单/改配置）、融合 Book

## 3. Tools（内部）

| name | 行为 |
| --- | --- |
| `list_strategies` | 当前用户策略摘要 |
| `list_backtests` | 最近回测 ≤20 |
| `list_connections` | 交易所连接（无密钥） |
| `list_paper_accounts` | PAPER 账户摘要 |
| `list_orders` | 需 `accountPublicId`；最近订单 ≤20 |

## 4. Acceptance

- [ ] 端点可用；安全测：连接响应无 secret 子串
- [ ] chat 关键词可路由到工具
- [ ] `npm run build`（若有 FE 入口）或仅 API + Java 测
