# TradePulse：Agent list_strategy_books + 壳抛光

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [tool-calling](2026-08-15-p4-agent-tool-calling-design.md)  
**API：** [2026-08-15-p4-agent-list-books-api](../api/2026-08-15-p4-agent-list-books-api.md)

## Goals

- 新增只读工具 `list_strategy_books`：调用 `StrategyBookService.list`，最多 20 条。
- Keyword 路由：含「策略组合」「book」「融合组合」等 → 该工具。
- LLM tools schema 自动包含（经 `openaiToolDefinitions`）。
- AppShell 侧栏脚：反映 P4（Book / LIVE / Agent）而非「P1–P3 · 任务中心」。
- README：补指标重算取消一行（若缺失）。

## Non-goals

- 写 Book、改执行订阅的 agent 工具
