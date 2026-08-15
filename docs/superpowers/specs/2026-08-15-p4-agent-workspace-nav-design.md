# TradePulse：AI 工作台入口

**Status:** Approved（连续交付 2026-08-15）  
**Date:** 2026-08-15  
**Related:** [agent readonly](2026-08-15-p4-agent-readonly-design.md)

## Goals

- 侧栏「AI 工作台」可点，路由 `/agent`。
- 复用既有只读 Agent chat（`/api/v1/agent/chat/completions`）；Account 页可保留精简入口或移除重复块（优先独立页完整 UI）。

## Non-goals

- 真实 LLM、MCP stdio、写操作工具

## Acceptance

- [ ] AppShell 启用 `/agent`
- [ ] AgentPage 可用；`npm run build` 通过
