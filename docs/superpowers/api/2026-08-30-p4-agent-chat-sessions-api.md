# P4 Agent 聊天会话（API）

**日期**：2026-08-30  
**Slug**：`p4-agent-chat-sessions`  
**对齐**：[design](../specs/2026-08-30-p4-agent-chat-sessions-design.md)

全局约定见 P0 API。

## Sessions

| Method | Path | 说明 |
| --- | --- | --- |
| GET | `/api/v1/agent/sessions` | 当前用户会话列表（`updatedAt` 倒序） |
| POST | `/api/v1/agent/sessions` | 创建；body 可选 `{ "title": "…" }`，默认「新对话」 |
| DELETE | `/api/v1/agent/sessions/{publicId}` | 删除会话及消息 |

**Session 项**：`{ publicId, title, createdAt, updatedAt }`

## Messages

| Method | Path | 说明 |
| --- | --- | --- |
| GET | `/api/v1/agent/sessions/{publicId}/messages` | 按时间升序 |
| POST | `/api/v1/agent/sessions/{publicId}/messages` | `{ "role":"user"|"assistant", "content":"…" }` |

**Message 项**：`{ publicId, role, content, createdAt }`

## Chat

`POST /api/v1/agent/chat/completions` 请求增加可选 `sessionPublicId`。若提供且属主匹配：写入本轮 user（取 last user content）与 assistant 回复；若会话标题仍为默认「新对话」，用用户首句截断更新标题（≤64）。

响应增加可选 `sessionPublicId`（回显）。
