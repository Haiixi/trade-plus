# TradePulse Web Shell 设计（多端前端）

**Status:** Approved (2026-08-01；2026-08-02 按 `ui/` Quant Studio 原型修订)  
**Related:** [user-auth-design](2026-08-01-user-auth-design.md)、[user-auth-api](../api/2026-08-01-user-auth-api.md)、[web-shell-api](../api/2026-08-01-web-shell-api.md)  
**UI 原型：** [`ui/`](../../../ui/)（`quant-platform-plan.md` + HTML 屏幕）  
**Plan：** [web-shell](../plans/2026-08-01-web-shell.md)

---

## 1. Goals

- 同仓前后端分包；前端产品壳品牌为 **Quant Studio**（仓库/后端产品名仍为 TradePulse）。
- **桌面 Web 研究工作台优先**；H5 保证登录与基础可读。
- P0.5：对接后端鉴权；登录 UI / App Shell 与 `ui/` 原型对齐；登录后进入行情壳占位页。
- 同一套代码后续用 Capacitor 打 iOS/Android（首期不强制出商店包）。

## 2. Non-goals（P0.5）

- 微信/其他小程序
- 原生双端独立工程（RN/Flutter 并行）
- Next.js SSR / BFF 代持会话
- 真实行情 / 自选 / 策略 / 回测 / AI / 任务业务（属 P1+；壳上可展示禁用导航）
- 强制完成 App Store / Play 上架
- 第三方登录、忘记密码（注册页与登录页同风格，可互相跳转）

---

## 3. 仓库与布局

```text
trade-pulse/
  tradepulse-bootstrap/     # Java Spring Boot
  runtime/python/           # FastAPI worker
  apps/web/                 # Vite + React + TS + Capacitor（实现）
  ui/                       # Quant Studio 静态 HTML 原型（设计真相源）
  docs/superpowers/
  README.md
```

- 前端 **不** 进入 Java Maven reactor。
- 视觉与信息架构以 `ui/` 为准；`apps/web` 实现并与后端联调。

---

## 4. 技术栈

| 项 | 选择 |
| --- | --- |
| 构建 | Vite |
| UI | React + TypeScript |
| 路由 | React Router |
| 样式 | 对齐 `ui/quant-platform.css` token（暖色研究台） |
| 数据请求 | fetch 包装（`shared/http`） |
| 多端壳 | Capacitor（Web 优先） |
| 配置 | `VITE_API_BASE_URL`（默认 `http://localhost:8080`） |

---

## 5. P0.5 产品范围

### 5.1 路由（对齐 `ui/`）

| Path | Auth | 说明 |
| --- | --- | --- |
| `/login` | 公开 | Quant Studio 登录（账号=邮箱、密码、显示密码、记住登录） |
| `/register` | 公开 | 注册页（与登录同壳）；登录页提供「注册」入口 |
| `/markets/:marketId` | 需登录 | 登录默认落地：`cn-stock`；P0.5 为壳占位（无真实行情） |
| `/account` | 需登录 | 会话操作：`me`、登出、登出全部、改密 |
| （受保护未登录） | — | 重定向 `/login`，可带 `?next=` |

P1+ 路由（壳导航可展示但禁用或占位）：`/watchlists/:groupId`、`/strategies/:id`、`/ai`、`/tasks`、`/markets/:marketId/:symbol`。

### 5.2 全局框架（App Shell）

对齐 `ui/market-overview.html`：

- **顶栏：** QS 品牌、市场切换（P0.5 仅 UI；切换更新 `marketId`）、搜索框（禁用占位）、任务入口（禁用）、用户入口 → `/account`
- **左侧导航：** 研究（行情 / 自选 / 策略 / AI）、运行（任务中心）；非 P0.5 项禁用并标注「后续阶段」
- **主区：** 当前业务页

### 5.3 登录交互（对齐 `ui/quant-login.html`）

- 字段：账号（对接后端 `email`）、密码、显示/隐藏、记住登录状态、提交中禁用
- 成功：优先 `next` 查询参数；否则 `/markets/cn-stock`
- 记住登录：勾选 → Refresh 存 `localStorage`；不勾选 → `sessionStorage`（关闭标签即失）
- 登录页提供「没有账号？注册」按钮；注册页提供返回登录

### 5.4 Token 客户端策略

- **Access：** 内存；`Authorization: Bearer`
- **Refresh：** 见「记住登录」；日后 Capacitor 换 Secure Storage
- **刷新：** 401 → `POST /api/v1/auth/refresh` 重试一次；失败清会话回登录
- 禁止 token 进 URL / 日志

### 5.5 后端协作

- CORS 允许 Vite 开发源（`http://localhost:5173`）
- 错误体解析 `code` / `message`

---

## 6. Capacitor

- 首期：配置占位；浏览器验收。
- 后续：同一 `apps/web` 打 iOS/Android。

---

## 7. 验收

1. 本地双端启动；种子账号可登录 Quant Studio 登录页  
2. 登录后进入 `/markets/cn-stock` 壳（顶栏+侧栏），非业务导航禁用  
3. 「记住登录」勾选刷新后仍可恢复；不勾选关闭标签后需重登  
4. `/account` 可查看 `me`、登出、logout-all、改密  
5. 登录 ↔ 注册可互相跳转；注册成功进入 `/markets/cn-stock`  
6. 视觉与 `ui/` 登录页 / 壳框架一致（token 与布局）

---

## 8. Decisions log

1. 产品壳品牌 **Quant Studio**；仓库名 TradePulse  
2. 桌面研究台优先；完整业务 UI 不在 P0.5  
3. Vite + React + TS + Capacitor；实现目录 `apps/web`；原型目录 `ui/`  
4. 登录成功默认进 A 股行情壳 `/markets/cn-stock`  
5. 登录页提供注册入口；注册页与登录同视觉壳  
6. 「记住登录」映射 Refresh 存储介质（local vs session）  
