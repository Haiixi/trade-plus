# P4 Agent 聊天会话（设计）

**日期**：2026-08-30  
**状态**：已确认  
**Slug**：`p4-agent-chat-sessions`

## Goals

- 登录用户可创建多个 Agent 会话，发送后消息落库，刷新/重进可回看。
- 工作台左侧会话列表 + 右侧对话流；支持新建、切换、删除。

## Non-goals

- 重命名会话（标题由首条用户消息自动生成）
- 多端实时同步 / WebSocket 推送
- 分享会话、导出、跨用户可见
- 把历史消息喂回 LLM 做多轮上下文（第一刀只存展示；多轮上下文另开）

## Data

- `agent_chat_sessions`：`public_id`, `user_id`, `title`, `created_at`, `updated_at`
- `agent_chat_messages`：`public_id`, `session_id`, `role` (`user`|`assistant`), `content`, `created_at`

## API（摘要）

- `GET/POST /api/v1/agent/sessions`
- `DELETE /api/v1/agent/sessions/{publicId}`
- `GET /api/v1/agent/sessions/{publicId}/messages`
- `POST /api/v1/agent/sessions/{publicId}/messages`（MCP 路径写入一轮）
- `POST /api/v1/agent/chat/completions` 增加可选 `sessionPublicId`，成功后写入 user+assistant

## UI

- 左侧会话列表（按 `updated_at` 倒序）；「新对话」；当前会话高亮；删除。
- 右侧沿用左右气泡；切换会话加载历史。
