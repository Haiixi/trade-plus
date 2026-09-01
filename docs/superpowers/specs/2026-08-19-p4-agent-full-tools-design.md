# P4 Agent / MCP 全功能工具（设计）

**日期**：2026-08-19  
**状态**：已确认（实现中）  
**Slug**：`p4-agent-full-tools`

## 1. Goals

- Agent HTTP（`/api/v1/agent/tools*`、chat tool-calling）与 MCP（`/mcp`、`/sse`）共用同一套 `AgentToolService`。
- 覆盖本项目主业务：策略、订阅、回测、模拟盘、策略组合、行情只读、自选。
- 写操作仅限**安全边界内**；禁止密钥与 LIVE 下单。
- Agent 可调用 `web_search` / `web_fetch` 做在线检索与公开网页阅读（SSRF 防护）。

## 2. Non-goals

- 创建/校验交易所连接（含 API Key）
- LIVE 下单 / 提现 / 改密
- CSV 导入、指标 recompute 作业、行情 ingest
- 用 LLM 做策略转译
- 付费搜索 API（默认 DuckDuckGo；可后续扩展）

## 3. Tool surface

### 读

策略详情/信号、订阅列表、回测详情/结果/权益、模拟账户详情、标的/K 线/指标/分类、自选分组与标的；保留原六列表工具；`web_search` / `web_fetch`。

### 写

策略 create/version/pause/resume；订阅 CRUD + execution；回测 create/cancel；模拟账户 CRUD；**仅 PAPER** 下单与撤单；Book CRUD/成员替换；自选分组/标的增删。

### 强制约束

- `create_paper_order`：无论入参如何，服务端强制 `mode=PAPER`。
- 不暴露连接密钥字段；不提供 `create_connection` 等写工具。

## 4. 架构

```text
Agent Chat / GET tools / POST tools/{name}
MCP Streamable + SSE
        │
        v
  AgentToolService  ←── Strategy / Subscription / Backtest /
                        Paper / Book / Instrument / Candle /
                        Indicator / Category / Watchlist /
                        ExchangeConnection(list/get only)
```

关键词路由（无 LLM）仍只映射常见 **list_***；写操作与带参读走 LLM tool-calling 或 MCP `tools/call`。

## 5. 前端

- `mcpRoute.ts` 扩展关键词（订阅 / 行情 / 自选 / 信号等）。
- HELP 文案更新；LLM SYSTEM_PROMPT 改为「可用工具见清单；写操作仅 PAPER；禁密钥/LIVE」。
