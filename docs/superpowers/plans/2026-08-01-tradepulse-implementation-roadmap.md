# TradePulse Implementation Roadmap

> **For agentic workers:** Do **not** implement from this file alone. Execute the linked plan files **one at a time**, in order, using `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans`.

**Goal:** Deliver TradePulse backend in five independently verifiable slices, matching [README.md](../../../README.md).

**Why split:** Market data, strategy runtime, backtest/paper, and exchange/agent are separate subsystems. One mega-plan mixes blast radius and blocks review. Each plan below must leave the repo in a working, testable state.

## Execution order (strict)

| Order | Plan | Delivers | Depends on |
| --- | --- | --- | --- |
| 1 | [P0 Engineering Skeleton](2026-08-01-p0-engineering-skeleton.md) | Java Boot + Python FastAPI health + PG + Flyway | — |
| 2 | **P0.5 User & Auth** (plan TBD after spec approval) — see [user-auth design](../specs/2026-08-01-user-auth-design.md) | register/login/refresh/logout/change-password; JWT+Refresh; seed user; all later APIs authenticated | P0 |
| 3 | [P1 Marketdata + Watchlist](2026-08-03-p1-marketdata-watchlist.md) | 统一行情（A 股 CSV + 加密 sync）、分类、K 线指标、自选、WS；前端隐藏注册 | P0, P0.5 |
| 4 | [P2 Strategy + Signals](2026-08-07-p2-strategy-signals.md) | strategy CRUD；runner LISTEN/NOTIFY → signals | P0–P1 |
| 5 | [P3 Backtest + Paper](2026-08-01-p3-backtest-paper.md) | Python-written backtest refresh; PaperBroker (user-scoped) | P0–P2 |
| 6 | [P4 Exchange LIVE + Fusion + Agent](2026-08-01-p4-exchange-live-agent.md) | user API keys, LIVE, StrategyBook fusion, MCP/OpenAI/Anthropic (same JWT) | P0–P3 |

**Note:** P1 已按鉴权后设计重写（2026-08-03）。P2–P4 计划体仍可能含旧假设，进入对应阶段前需对照 auth 修订。

## Locked stack (do not renegotiate in plans)

- JDK 25, Spring Boot 4, Maven, virtual threads
- PostgreSQL + Spring Data JPA + Flyway
- Python 3.12 long-running `strategy_runner` (PG LISTEN/NOTIFY + sweep); in-process `on_bar` sandbox — not per-bar FastAPI HTTP
- No Redis/MQ in these five plans
- Signals written by **Python runner** (Java read-only query); backtest results written by **Python**
- User exchange secrets encrypted in Java; never held by Python

## Out of scope until after P4

- Full high-compatibility DSL dialects (beyond PINE stub)
- 同花顺 production adapter (interface stub only if needed)
- A-share live broker
- Microservice split

## Backlog（已识别、待排期）

- **A 股盘中周期定时同步（5m/15m/1h）**：现为 UI 打开 K 线时按需拉取（Sina，各标的约 300 根窗口），无定时任务；策略订阅若挂 A 股盘中周期将拿不到新鲜 bar。需改为定时或订阅触发的增量同步。背景：2026-10-10 行情完整性核查发现（当时仅 5 只标的有数据，最新停在 2026-09-04）。启动时按仓库规则补 design/api/plan 三件套。
- **自定义指标（Python 指标代码 + AI 生成直接新建）**：当前指标为 Java 硬编码封闭体系（`IndicatorType` 枚举 6 个、参数固定、无新增入口），Python 指标代码无处安放；AI 问答对策略已有 create_strategy 写工具，但指标只有只读 get_indicators。演进路径（2026-10-10 问答分析结论）：① 新建自定义指标实体，存 Python 指标源码（如 `compute(bars) -> series`）；② 复用策略 runner 沙箱模式做计算与缓存；③ 指标查询 API 合并内置+自定义序列；④ 前端指标选择器（IndicatorPicker）加入自定义项；⑤ Agent 增加 `create_indicator` 工具，实现"问答生成指标源码 → 直接新建 → 图上可用"闭环。基建（Python runtime、转译校验、Agent 工具注册模式）均可复用。
  **进度：Phase I 已实现（2026-10-12，见 [custom-indicators plan](2026-10-10-custom-indicators.md)）——实体/校验试跑/计算沙箱/API/管理页/K 线页接入。待排期：Phase II Agent 工具与策略 ctx 引用、内存缓存；Phase III TDX_LIKE 转译、选股/预警、指标广场。**

## File map (target end state after all five plans)

```text
pom.xml
docker-compose.yml
tradepulse-bootstrap/          # Spring Boot app (packages below)
  src/main/java/com/tradepulse/
    marketdata/
    strategy/
    backtest/
    execution/
    exchange/
    agent/
    mcp/
    api/
    runtime/
    config/
  src/main/resources/db/migration/
runtime/python/
  pyproject.toml
  tradepulse_runtime/
    main.py
    transpile.py
    strategy_sdk.py
    sandbox.py
    backtest_writer.py
    fusion.py
```
