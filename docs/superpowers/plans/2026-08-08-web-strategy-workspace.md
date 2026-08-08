# Web 策略工作区 实现计划

> **给执行代理：** 使用 `superpowers:executing-plans` 或本会话内联实现；步骤用 `- [ ]` 跟踪。

**目标：** 按 [设计](../specs/2026-08-08-web-strategy-workspace-design.md) 与 [前端 API 约定](../api/2026-08-08-web-strategy-workspace-api.md) 在 `apps/web` 落地 `/strategies`：列表、新建、说明（pause/resume）、代码（CodeMirror）、信号只读；回测/选股占位。

**架构：** 复用 `AppShell` + `shared/http`；新模块 `features/strategies`；后端仅调 P2 已有 REST；编辑器锁定 **CodeMirror 6**（Vite 友好、体积小于 Monaco）。

**技术栈：** Vite + React 19 + TS；`@codemirror/lang-python` + `@uiw/react-codemirror`（或等价 thin wrapper）；react-router-dom。

**相关文档：**
- [设计](../specs/2026-08-08-web-strategy-workspace-design.md)
- [前端 API](../api/2026-08-08-web-strategy-workspace-api.md)
- [P2 后端 API](../api/2026-08-01-p2-strategy-signals-api.md)

## 全局约束

- 路由：`/strategies`（可选 `?id=`）；需登录
- 不实现策略 update；已存源码只读；「以此新建」= 再 `POST`
- `instrumentId` MVP 手填；金额/强度字符串展示
- 回测/选股 Tab 禁用占位，不调后端
- 不新增后端接口 / Flyway
- 视觉复用 `.strategy-layout` / `.strategy-item`；勿引入紫系主题

---

## 文件结构

| 路径 | 职责 |
| --- | --- |
| `apps/web/src/features/strategies/types.ts` | StrategySummary/Detail、Signal、CreateBody |
| `apps/web/src/features/strategies/api.ts` | list/get/create/pause/resume/signals |
| `apps/web/src/features/strategies/sampleSource.ts` | 默认阳线 `on_bar` 示例 |
| `apps/web/src/features/strategies/components/StrategyEditor.tsx` | CodeMirror Python |
| `apps/web/src/features/strategies/pages/StrategiesPage.tsx` | 单页编排 |
| `apps/web/src/features/shell/AppShell.tsx` | 启用策略导航；`activeNav` 含 `strategy` |
| `apps/web/src/app/App.tsx` | 注册路由 |
| `apps/web/package.json` | CodeMirror 依赖 |
| `docs/.../web-strategy-workspace-design.md` | 编辑器锁定 CodeMirror |

---

### Task 1: 依赖 + 类型 + API 客户端

**涉及文件：**
- 修改：`apps/web/package.json`
- 创建：`apps/web/src/features/strategies/types.ts`
- 创建：`apps/web/src/features/strategies/api.ts`
- 创建：`apps/web/src/features/strategies/sampleSource.ts`
- 修改：`docs/superpowers/specs/2026-08-08-web-strategy-workspace-design.md`（锁定 CodeMirror）

- [x] **步骤 1：安装 CodeMirror**

```bash
cd apps/web && npm install @uiw/react-codemirror @codemirror/lang-python @codemirror/theme-one-dark
```

说明：主题可自定 CSS 变量覆盖；若 one-dark 过暗，用 light 基础 + Quant Studio 背景色。

- [x] **步骤 2：types + sample + api**

`types.ts` 字段对齐 P2 API：`publicId`、`name`、`assetClass`、`instrumentId`、`interval`、`status`、`errorCount`、`lastError`、`latestVersion`（含可选 `sourceText`）、`Signal`（`side`/`strength`/`barTime`/`payload`）。

`api.ts`：

```ts
export async function fetchStrategies(): Promise<StrategySummary[]>
export async function fetchStrategy(publicId: string): Promise<StrategyDetail>
export async function createStrategy(body: CreateStrategyBody): Promise<StrategyDetail>
export async function pauseStrategy(publicId: string): Promise<StrategyDetail>
export async function resumeStrategy(publicId: string): Promise<StrategyDetail>
export async function fetchSignals(publicId: string, limit?: number): Promise<Signal[]>
```

`sampleSource.ts` 导出阳线示例（含 `def on_bar(ctx):`）。

- [x] **步骤 3：校验 TypeScript 可编译类型文件**

```bash
cd apps/web && npx tsc -b --pretty false 2>&1 | head -40
```

期望：无 strategies 相关错误（路由未接前可有未使用文件警告则忽略）。

---

### Task 2: StrategiesPage + Editor + 壳/路由

**涉及文件：**
- 创建：`apps/web/src/features/strategies/components/StrategyEditor.tsx`
- 创建：`apps/web/src/features/strategies/pages/StrategiesPage.tsx`
- 修改：`apps/web/src/features/shell/AppShell.tsx`
- 修改：`apps/web/src/app/App.tsx`
- 修改：`README.md`（plans 入口补链）

**页面行为摘要：**

1. 挂载：`GET /strategies`；若 URL `?id=` 匹配则选中，否则第一项。
2. 选中：`GET /strategies/{id}` 拉详情（含 sourceText）。
3. 左栏：列表 + 「新建」切换到 create 模式（不选中已有项）。
4. 新建表单：name / assetClass / instrumentId / interval / dialect / StrategyEditor(可编)。
5. 提交 create → 刷新列表、选中新 id、写 `?id=`。
6. Tab：说明（meta + pause/resume）/ 代码（只读 +「以此新建」）/ 信号（表格）/ 回测·选股（`disabled` + 文案）。
7. pause：仅 `ACTIVE` 可点；resume：`PAUSED`\|`ERROR` 可点；409 展示 `ApiError.message`。
8. `AppShell`：`activeNav` 增加 `'strategy'`；策略 `NavLink` → `/strategies`；脚注「P1 行情 / 自选 · P2 策略」。

- [x] **步骤 1：实现页面与编辑器**
- [x] **步骤 2：接路由与导航**
- [x] **步骤 3：build**

```bash
cd apps/web && npm run build
```

期望：成功退出码 0。

- [x] **步骤 4：联调验收（2026-08-08）**

API 链（本地 `:8080`）：未授权 401、login、list、create ACTIVE、detail+sourceText、pause/resume、resume→409、signals、坏语法→ERROR；`npm run build` 通过；路由/侧栏代码检查通过（13/13）。浏览器 UI 点选未单独自动化。

---

## Spec 覆盖自检

| 设计要求 | Task |
| --- | --- |
| `/strategies` + 侧栏启用 | 2 |
| 列表/新建/pause/resume/signals | 1–2 |
| 代码只读 + 以此新建 | 2 |
| CodeMirror | 1–2 |
| 回测/选股占位 | 2 |
| `npm run build` | 2 |
