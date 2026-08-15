# TradePulse：list_strategy_books

**Status:** Approved（2026-08-15）  
**Related:** [design](../specs/2026-08-15-p4-agent-list-books-design.md)

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/agent/tools` | 列表含 `list_strategy_books` |
| POST | `/api/v1/agent/tools/list_strategy_books` | 返回 Book 列表（既有 BookList 形状） |

无新业务路径；chat completions 可经 keyword 或 LLM tool-call 触发。
