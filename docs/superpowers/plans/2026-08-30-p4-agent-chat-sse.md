# P4 Agent Chat SSE 实现计划

**目标：** SSE 流式过程+答案、手机 Agent 布局、K 线中文时间轴；做完后 commit / push / 部署。

**相关文档：** [design](../specs/2026-08-30-p4-agent-chat-sse-design.md) · [api](../api/2026-08-30-p4-agent-chat-sse-api.md)

## 文件

| 路径 | 职责 |
| --- | --- |
| `AgentChatService` | 循环内 emit process/answer；`completeStreaming` |
| `AgentLlmClient` | 无 tools 时上游 `stream:true` |
| `AgentController` | `SseEmitter` 端点 |
| `AgentChatStreamApiTest` | MockMvc async SSE |
| `apps/web/.../api.ts` + `AgentPage` | 消费 SSE、实时气泡 |
| `quant-platform.css` | 手机 Agent 视口 |
| `CandleChart.tsx` | tick/time 格式 |

## Tasks

1. 后端 SSE + 测试  
2. 前端 stream + 过程/答案 UI  
3. 手机布局  
4. 图表日期  
5. 构建验证 → commit → push → 部署 bootstrap + web
