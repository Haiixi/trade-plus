# TradePulse：任务中心 MVP 设计

**Status:** Approved（用户授权连续交付 2026-08-14；自行锁定）  
**Date:** 2026-08-14  
**Related:** [p1-marketdata](2026-08-02-p1-marketdata-watchlist-design.md)、[p3-backtest](2026-08-08-p3-backtest-design.md)、[web-shell](2026-08-01-web-shell-design.md)  
**API：** [2026-08-14-task-center-mvp-api](../api/2026-08-14-task-center-mvp-api.md)

---

## 1. Goals

- 启用侧栏/顶栏「任务中心」：统一查看当前用户的异步任务。
- 覆盖既有引擎：**回测**、**指标重算**；列表、详情摘要、回测可取消；活动任务短轮询。
- 不发明新 job 引擎 / 不建统一 `tasks` 表。

## 2. Non-goals

- Crypto sync / CSV import 入表（同步或一次性响应，非本中心）
- 重算取消（worker 无可靠 cancel；本刀只读）
- 跨类型统一后端 facade、推送 WS
- 任务中心内发起重算/回测（仍在账户页 / 策略回测 Tab）

## 3. Architecture

```text
AppShell → /tasks (TasksPage)
  · GET /api/v1/backtests
  · GET /api/v1/marketdata/indicators/recompute  （本刀新增列表）
  · 前端合并按 createdAt 降序
  · 活动任务 2s 轮询；回测取消 → 既有 POST .../cancel
```

## 4. Backend 增量

- `GET /api/v1/marketdata/indicators/recompute` → 当前用户 `requested_by` 任务列表（≤50）。
- `GET .../recompute/{jobId}`：校验归属，他人 → **403**（若现状未校验则补上）。

## 5. Frontend

- 路由 `/tasks`；AppShell 侧栏与顶栏图标启用。
- 列表行：`类型 · 中文状态 · 时间 · 摘要`；选中右侧详情。
- 回测：可跳策略（若有 strategyPublicId）、可取消非终态。
- 重算：展示 progressDone/Total、errorMessage。

## 6. Acceptance

- [x] `/tasks` 可见两侧任务类型（有数据时）
- [x] 活动任务自动刷新；回测可取消
- [x] recompute 列表 API + 归属校验；`npm run build`；相关 Java 测试

## 7. Locked

| 项 | 决定 |
| --- | --- |
| 聚合 | 前端合并，无统一 tasks 表 |
| 类型 | BACKTEST + RECOMPUTE |
| 取消 | 仅回测 |
