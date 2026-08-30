# P4 Agent Chat SSE — Design

**Date:** 2026-08-30  
**Slug:** `p4-agent-chat-sse`  
**Status:** approved (product: stream while thinking; mobile Agent polish; chart axis dates)

## Problem

`POST /api/v1/agent/chat/completions` blocks until the full multi-round tool loop finishes. The UI shows a static “请稍候” bubble; thinking/tool trace only appears in `<!--tp-process-->` after the response. Mobile Agent layout also fights topbar + tabbar height, so the page feels broken on phones.

## Goals

1. **SSE stream** while the server thinks and calls tools; final answer streams as deltas (upstream `stream` when no tools; otherwise chunked emit).
2. Keep sync `POST .../chat/completions` for compat/tests.
3. **Mobile Agent:** fixed viewport chat (compose pinned), compact header, horizontal session chips.
4. **Chart axis:** Chinese-readable `YYYY-MM` / `MM-DD` / `HH:mm` instead of mixed `Dec` / `2026` / `19`.

## Non-goals

- Token streaming of mid-round tool_call JSON (still non-stream LLM calls when tools are offered).
- Changing MCP SSE transport.

## Design

### Backend

- New `POST /api/v1/agent/chat/completions/stream` → `text/event-stream`.
- Events: `session` | `process` | `answer_delta` | `done` | `error`.
- Same session resolve / history / tool loop as sync path; emit `process` after each thought line and tool start/finish; emit `answer_delta` for the final user-visible answer; persist on `done`.
- Timeout: emitter ~10 minutes (align FE/proxy).

### Frontend

- Agent page uses stream API; live assistant bubble (process open while running; answer grows).
- Mobile CSS: height accounts for topbar + tabbar + safe-area; session rail becomes horizontal scroll.

### Chart

- `CandleChart` (+ equity if trivial): `localization.locale = 'zh-CN'`, custom `tickMarkFormatter` / `timeFormatter`.
