# P4 MCP Server 实现计划

> 连续交付。本刀只做同进程 Streamable HTTP MCP Server + JWT，工具委托 `AgentToolService`。

**Goal:** 外部 MCP 客户端可用 Bearer JWT 连 `/mcp`，列出并调用 6 个只读工具；Agent HTTP/chat 不变。

**相关：** [design](../specs/2026-08-19-p4-mcp-server-design.md) · [api](../api/2026-08-19-p4-mcp-server-api.md)

## 范围

1. 文档：本 design / api / plan；README 纠正 MCP 表述并挂入口。
2. 依赖：`io.modelcontextprotocol.sdk:mcp`（不用 Spring AI）。
3. `com.tradepulse.mcp`：Streamable HTTP `/mcp` + HTTP+SSE `GET /sse` + `POST /message`；`McpToolBridge` 委托 `AgentToolService`。
4. `SecurityConfig`：`/mcp/**`、`/sse/**`、`/message/**` 必须 authenticated。
5. 测试：Streamable + SSE 双路径；无 token 401；connections 无 secret。

## 非范围

- Agent MCP Client、stdio、写工具、扩工具面、Anthropic 端点。

## 任务

- [x] 依赖 + `McpServerConfig` / servlet `/mcp`
- [x] `McpToolBridge` + 六工具 schema
- [x] Security `/mcp` authenticated
- [x] `McpServerApiTest` + README
- [x] `mvn test` 相关用例绿
- [x] 前端 AI 工作台 MCP SSE 客户端 + Vite 代理 `/sse` `/message`
