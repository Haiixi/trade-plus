# TradePulse：策略回测 Tab 打磨 设计

**Status:** Approved（对话确认 2026-08-14）  
**Date:** 2026-08-14  
**Related:** [p3-backtest-design](2026-08-08-p3-backtest-design.md)、[web-strategy-workspace-design](2026-08-08-web-strategy-workspace-design.md)  
**API：** [2026-08-14-backtest-tab-polish-api](../api/2026-08-14-backtest-tab-polish-api.md)（本刀无接口变更）  
**对话锁定：** 就地打磨 `BacktestPanel`；文案/状态 + 布局/历史；纯前端。

---

## 1. Goals

- 让策略工作区「回测」Tab 可读、可操作：分区清晰、中文状态、明确空态与错误。
- 保留现有回测能力（创建、取消、轮询、followLive、结果与权益曲线、本策略最近任务）。
- 不改回测 API / worker 语义。

## 2. Non-goals

- 后端、Flyway、backtest worker 变更
- 侧栏「任务中心」或新路由（属后续 B）
- 回测对比、参数寻优、手续费/滑点、成交明细表
- 拆分子组件大重构；替换 `EquityChart` / lightweight-charts

---

## 3. Architecture

```text
StrategiesPage tab=backtest
  └── BacktestPanel（就地重排，单文件为主）
        · 发起表单
        · 最近任务（filter 本策略，≤12）
        · 当前结果（状态 / 指标 / 权益曲线）
        → 既有 backtestApi（p3-backtest-api）
```

轮询间隔、创建/取消/followLive 行为与现实现一致。

---

## 4. UI

### 4.1 信息架构（自上而下）

1. **发起** — 标的/周期只读说明；非 ACTIVE 门禁；区间、初始资金、缺 bar、增量跟踪；运行 / 取消  
2. **最近任务** — 本策略最近 ≤12 条；空态；点击切换；选中高亮  
3. **当前结果** — 中文状态条 + 关键指标 + 权益曲线；排队/运行中无结果空态；失败展示 `errorMessage`

### 4.2 文案与状态映射

| 源 | 展示 |
| --- | --- |
| `PENDING` | 排队中 |
| `RUNNING`（非 followLive） | 运行中 |
| `RUNNING` + followLive | 增量跟踪中 |
| `SUCCEEDED` / `FAILED` / `CANCELLED` | 已完成 / 失败 / 已取消 |
| `allowGaps` | 「允许跳过缺 bar」 |
| `followLive` | 「回放后继续跟新 bar」 |

- 错误：`field-error` + `role="alert"`；保留 `CODE: message`。
- 门禁：非 ACTIVE → 「仅 ACTIVE 可创建回测；当前：{status}」。
- 空态：无历史 → 「尚无回测，填区间后运行」；`PENDING`/`RUNNING` 尚无 result → 「等待 worker…」；`FAILED` 优先 `errorMessage`。
- 历史主行：`{中文状态} · {区间} · {N bars|—}`；副行 `publicId` 前 8 位。
- `maxDrawdown`：按小数比例格式化为百分比（如 `0.12` → `12.0%`）；其余指标保持 API 字符串。

---

## 5. Acceptance

- [ ] 三块分区清晰：发起 / 最近任务 / 当前结果
- [ ] 状态与开关中文；门禁与错误可读
- [ ] 历史可选中切换；空态覆盖无历史 / 排队 / 失败
- [ ] `maxDrawdown` 百分比展示；`npm run build` 通过

---

## 6. Locked decisions

| 项 | 决定 |
| --- | --- |
| 范围 | 打磨现有回测 Tab（文案 + 布局/历史） |
| 实现 | 就地改 `BacktestPanel`，不新开路由 |
| API | 无变更，沿用 p3-backtest-api |
| 后续 | 任务中心（B）、P4 LIVE（C）另开阶段 |
