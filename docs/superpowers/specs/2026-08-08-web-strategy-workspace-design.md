# TradePulse Web：策略工作区 设计

**Status:** Approved（对话确认 2026-08-08）  
**Date:** 2026-08-08  
**Related:** [p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[web-shell-design](2026-08-01-web-shell-design.md)、[p1-marketdata-watchlist-design](2026-08-02-p1-marketdata-watchlist-design.md)  
**API（前端约定）：** [2026-08-08-web-strategy-workspace-api](../api/2026-08-08-web-strategy-workspace-api.md)  
**Plan：** [2026-08-08-web-strategy-workspace](../plans/2026-08-08-web-strategy-workspace.md)  
**后端 HTTP：** [p2-strategy-signals-api](../api/2026-08-01-p2-strategy-signals-api.md)  
**UI 原型：** [`ui/strategy-workspace.html`](../../../ui/strategy-workspace.html)、[`ui/quant-platform-plan.md`](../../../ui/quant-platform-plan.md) §5.5–5.6

---

## 1. Goals

- 在 Quant Studio App Shell 中启用 **策略** 导航，交付可用的策略工作区前端。
- 对接 P2 已落地 API：创建 PYTHON 策略、列表/详情、pause/resume、信号只读。
- 布局对齐 `ui/strategy-workspace.html`：**左列表 + 右工作区** 单页体验。
- 代码编辑使用 **CodeMirror 6**（已锁定；Vite 集成轻于 Monaco）。

## 2. Non-goals

- 内置策略市场、策略分享
- 策略源码版本更新 / 选股搜标的：见 [strategy-source-update-design](2026-08-09-strategy-source-update-design.md)（本工作区文档的后续增量）
- 前端本地跑 `on_bar` 或本地算指标
- 独立回测路由页（回测在工作区 Tab；PAPER 见 `/paper`）

---

## 3. 信息架构与路由

| Path | 说明 |
| --- | --- |
| `/strategies` | 策略工作区单页（需登录） |

深链可选查询参数（非必须）：`?id=<strategyPublicId>` 打开时预选列表项。

侧栏：`AppShell` 中「策略」由禁用改为 `NavLink` → `/strategies`；去掉「后续」标签。页脚文案可改为「P1 行情 / 自选 · P2 策略」。

---

## 4. 页面结构

### 4.1 左栏（列表）

- 标题 + 「新建策略」按钮。
- 列表项展示：`name`、`status`、`instrumentId`、`interval`；选中高亮（复用 `.strategy-item`）。
- 空态：提示新建或检查后端。
- 加载/错误：与行情页一致的文案模式。

### 4.2 新建流程

表单字段（对齐 P2 API）：

| 字段 | UI |
| --- | --- |
| name | 文本 |
| assetClass | `CN_STOCK` \| `CRYPTO` |
| instrumentId | 文本（可后续接 instruments 搜索；MVP 手填） |
| interval | `1d` \| `1w` \| `1M` \| `1y` \| `1h` |
| dialect | 默认 `PYTHON`；`PINE_LIKE` 可选但预期 ERROR |
| sourceText | 编辑器；预填阳线示例 `on_bar` |

提交 → `POST /api/v1/strategies` → 刷新列表并选中新建项。  
语法错误 / PINE_LIKE：展示返回的 `status=ERROR` 与 `transpileError` / `lastError`，不阻断列表出现该项。

### 4.3 右栏工作区 Tab

| Tab | 行为 |
| --- | --- |
| 说明 | 展示元数据、`latestVersion` 摘要、`lastError`；**暂停**（ACTIVE→PAUSED）、**恢复**（PAUSED/ERROR→ACTIVE，且仅 PYTHON+OK 可成功） |
| 代码 | 编辑器展示 `sourceText`。**已保存策略：只读**（P2 无 update）；提供「以此新建」复制到新建表单。新建模式可编辑 |
| 信号 | 表格：`barTime`、`side`、`strength`、payload.reason；调用 `GET .../signals`；空态友好 |
| 回测 | 表单创建任务（区间 / initialCash / allowGaps / followLive）→ 轮询状态 → 绩效 + lightweight-charts 权益曲线；followLive 时 RUNNING 持续拉 result/equity 并标「增量中」；可取消；见 [p3-backtest-api](../api/2026-08-08-p3-backtest-api.md) |
| 选股 | 搜标的（P1 instruments）→ 预填新建；见 [strategy-source-update](2026-08-09-strategy-source-update-design.md) |

未选中策略时右栏显示引导文案。

### 4.4 编辑器

- **CodeMirror 6**（`@uiw/react-codemirror` + `@codemirror/lang-python`）。
- 语言模式：Python；行号开启；主题贴近 Quant Studio 暖色表面（勿引入默认 AI 紫系）。
- 高度：工作区主区域约 360–480px，可随视口调整。

---

## 5. 前端模块

```text
apps/web/src/features/strategies/
  api.ts          # fetchStrategies / createStrategy / pause / resume / fetchSignals
  types.ts
  pages/StrategiesPage.tsx
  components/     # StrategyList, StrategyMeta, StrategyEditor, SignalTable, NewStrategyForm
```

- HTTP 走 `shared/http`；金额/强度按字符串展示。
- 鉴权：挂在既有 `ProtectedRoute` 下。

---

## 6. 视觉与原型对齐

- 复用 `quant-platform.css` 中 `.strategy-layout` / `.strategy-list` / `.strategy-item`。
- 品牌与壳层遵循现有 Quant Studio，不新开一套主题。
- 响应式：窄屏下列表与工作区上下堆叠（既有 media query）。

---

## 7. Testing & acceptance

- 未登录访问 `/strategies` → 登录页。
- 侧栏「策略」可进入工作区。
- 新建合法 PYTHON → 列表出现 ACTIVE；非法语法 → ERROR + 错误可见。
- pause / resume 按钮状态与 API 409 有提示。
- 信号 Tab 对有信号策略能列出行；幂等重复不在本页验证。
- 回测 Tab：ACTIVE 策略可创建；轮询至终态；followLive 增量中可持续刷新；权益曲线有点可渲染；选股仍禁用。
- `npm run build` 通过。

---

## 8. Open decisions（已锁定）

| 项 | 决定 |
| --- | --- |
| 范围 | P2 API 能力 + 工作区壳；回测/选股占位 |
| 路由 | 单页 `/strategies` |
| 编辑器 | CodeMirror 6 |
| 已存代码 | 只读；另存=再创建 |
| instrumentId | MVP 手填 |
| 后端变更 | 无；不新增策略 update API |
