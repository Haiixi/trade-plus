# P4 Agent 聊天会话（实现计划）

**相关文档**

- [设计](../specs/2026-08-30-p4-agent-chat-sessions-design.md)
- [API](../api/2026-08-30-p4-agent-chat-sessions-api.md)

## 任务

1. Flyway V25：`agent_chat_sessions` / `agent_chat_messages`
2. 实体 / Repo / `AgentSessionService` / Controller
3. `ChatCompletionRequest/Response` 带 `sessionPublicId`；complete 回写
4. 前端会话列表 + 加载历史；LLM/MCP 发送均落库
5. API 测 + README；commit / push / 部署

## 验收

- 刷新后仍能打开旧会话看完整气泡
- 删除会话后列表与消息不可见
- 属主隔离（他人 publicId → 404）
