# 策略回测 Tab 打磨 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 就地打磨策略工作区「回测」Tab：中文状态、清晰分区与空态，不改回测 API。

**Architecture:** 仅修改 `apps/web/src/features/strategies/components/BacktestPanel.tsx`（可抽出同目录纯函数辅助文件）。继续调用既有 `backtestApi`；布局为 发起 → 最近任务 → 当前结果。

**Tech Stack:** React + 现有 `apps/web` CSS（`form-grid` / `strategy-list` / `metric-strip` / `field-error`）；`EquityChart` 不动。

**相关：** [design](../specs/2026-08-14-backtest-tab-polish-design.md)、[api](../api/2026-08-14-backtest-tab-polish-api.md)、[p3-backtest-api](../api/2026-08-08-p3-backtest-api.md)

## Global Constraints

- 纯前端；禁止改 Java / Flyway / Python worker / backtest API 契约
- 不新开路由、不启用侧栏任务中心
- 文案映射与空态以 design §4 为准；`maxDrawdown` 按比例转百分比
- 仓库无 vitest：用 `npm run build` + 手工验收清单代替单测
- plans 中文；提交信息英文 concise

---

## File map

| 文件 | 职责 |
| --- | --- |
| Create: `apps/web/src/features/strategies/backtestUi.ts` | 状态中文、`formatMaxDrawdown`、短 id 等纯函数 |
| Modify: `apps/web/src/features/strategies/components/BacktestPanel.tsx` | 三区布局、中文开关、空态、错误样式、历史行、指标展示 |

---

### Task 1: 纯函数辅助

**Files:**
- Create: `apps/web/src/features/strategies/backtestUi.ts`
- Modify: （无）

**Interfaces:**
- Produces:
  - `formatJobStatus(status: string, followLive: boolean): string`
  - `formatMaxDrawdown(raw: string): string`
  - `shortPublicId(id: string): string`

- [ ] **Step 1: 新增 `backtestUi.ts`**

```ts
export function formatJobStatus(status: string, followLive: boolean): string {
  if (status === 'PENDING') return '排队中';
  if (status === 'RUNNING') return followLive ? '增量跟踪中' : '运行中';
  if (status === 'SUCCEEDED') return '已完成';
  if (status === 'FAILED') return '失败';
  if (status === 'CANCELLED') return '已取消';
  return status;
}

/** API maxDrawdown 为比例小数，如 "0.12" → "12.0%" */
export function formatMaxDrawdown(raw: string): string {
  const n = Number(raw);
  if (!Number.isFinite(n)) return raw;
  return `${(n * 100).toFixed(1)}%`;
}

export function shortPublicId(id: string): string {
  return id.slice(0, 8);
}
```

- [ ] **Step 2: Commit**

```bash
git add apps/web/src/features/strategies/backtestUi.ts
git commit -m "feat(web): add backtest tab status/drawdown format helpers"
```

---

### Task 2: 重排 `BacktestPanel` UX

**Files:**
- Modify: `apps/web/src/features/strategies/components/BacktestPanel.tsx`
- Consumes: `formatJobStatus`, `formatMaxDrawdown`, `shortPublicId` from `../backtestUi`

- [ ] **Step 1: 引入辅助函数；开关与门禁中文**

将 checkbox 文案改为「允许跳过缺 bar」「回放后继续跟新 bar」。  
非 ACTIVE：`仅 ACTIVE 可创建回测；当前：{status}`。  
错误块改用 `className="field-error"` + `role="alert"`。

- [ ] **Step 2: 三区结构**

自上而下：

1. 发起：保留现有表单字段与轮询/提交逻辑，仅改文案与分区标题（如 `h3.panel-subtitle`「发起回测」）。
2. 最近任务：无历史时显示「尚无回测，填区间后运行」；有历史时主行  
   `{formatJobStatus(h.status, h.followLive)} · {start→end 日期} · {barCount ?? '—'} bars`，副行 `shortPublicId`。
3. 当前结果：有 `job` 时展示中文状态条；`PENDING`/`RUNNING` 且无 `result` →「等待 worker…」；`FAILED` 展示 `errorMessage`；`result` 的最大回撤用 `formatMaxDrawdown(result.maxDrawdown)`；权益曲线区块保留。

逻辑（`createBacktest` / poll / `selectJob` / `cancel` / history filter ≤12）保持不变。

- [ ] **Step 3: 构建验收**

Run: `cd apps/web && npm run build`  
Expected: 成功（tsc + vite）

手工（可选）：打开 `/strategies` → 回测 Tab，确认分区、中文状态、空态、选历史切换。

- [ ] **Step 4: Commit**

```bash
git add apps/web/src/features/strategies/components/BacktestPanel.tsx
git commit -m "feat(web): polish strategy backtest tab layout and copy"
```

---

## Spec coverage

| Spec 项 | Task |
| --- | --- |
| 三块分区 | Task 2 |
| 中文状态/开关/门禁/错误 | Task 1–2 |
| 历史切换与空态 | Task 2 |
| maxDrawdown % | Task 1–2 |
| 无 API/路由/任务中心 | Global Constraints |
| npm run build | Task 2 Step 3 |

## Self-review

- 无 TBD；无后端任务；类型与 design 一致。
