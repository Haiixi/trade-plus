# P4 Agent Chat SSE — API

**Date:** 2026-08-30  
**Slug:** `p4-agent-chat-sse`  
**Related design:** [2026-08-30-p4-agent-chat-sse-design.md](../specs/2026-08-30-p4-agent-chat-sse-design.md)

Global conventions: see P0 API (Bearer JWT, error body). Sync chat: [2026-08-30-p4-agent-chat-sessions-api.md](./2026-08-30-p4-agent-chat-sessions-api.md).

## POST `/api/v1/agent/chat/completions/stream`

Same JSON body as sync completions (`messages`, optional `sessionPublicId`).

**Response:** `Content-Type: text/event-stream`

| Event | Data JSON | When |
| --- | --- | --- |
| `session` | `{ "sessionPublicId": "<uuid>" }` | Session resolved/created |
| `process` | `{ "text": "<line or block>" }` | Thought / tool progress (append) |
| `answer_delta` | `{ "delta": "<chunk>" }` | Final answer incremental text |
| `done` | `{ "id": "...", "sessionPublicId": "...", "content": "<full assistant incl. tp-process>" }` | Persisted; stream ends |
| `error` | `{ "message": "..." }` | Failure; stream ends |

Clients should treat `done.content` as canonical for persistence/UI finalize.

Sync `POST /api/v1/agent/chat/completions` unchanged.
