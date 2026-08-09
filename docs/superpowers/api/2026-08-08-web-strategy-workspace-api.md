# TradePulse Web：策略工作区 — 客户端约定

**Status:** Living（对齐 [web-strategy-workspace-design](../specs/2026-08-08-web-strategy-workspace-design.md)）  
**HTTP 后端：** [p2-strategy-signals-api](2026-08-01-p2-strategy-signals-api.md)（本文件不重复请求/响应 schema）  
**全局约定：** [p0 / user-auth / web-shell-api](2026-08-01-web-shell-api.md)（Base URL、Bearer、错误体）

---

## 环境变量

| 变量 | 说明 | 本地默认 |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Java 后端根地址 | `http://localhost:8080` |

无本阶段新增环境变量。

---

## 客户端路由

| Path | 鉴权 | 说明 |
| --- | --- | --- |
| `/strategies` | 需登录 | 策略列表 + 工作区 |
| `/strategies?id=<publicId>` | 需登录 | 可选；加载后选中对应策略 |

---

## 调用的后端端点

| 场景 | 后端 | UI 映射 |
| --- | --- | --- |
| 列表 | `GET /api/v1/strategies` | 左栏列表 |
| 详情 | `GET /api/v1/strategies/{publicId}` | 说明 / 代码（含 sourceText） |
| 创建 | `POST /api/v1/strategies` | 新建表单 |
| 暂停 | `POST /api/v1/strategies/{publicId}/pause` | 说明 Tab |
| 恢复 | `POST /api/v1/strategies/{publicId}/resume` | 说明 Tab |
| 信号 | `GET /api/v1/strategies/{publicId}/signals?limit=` | 信号 Tab |

请求头：`Authorization: Bearer <accessToken>`。

客户端**不得**传 `userId`；`publicId` 仅用响应中的策略 id。

---

## 前端错误提示约定

| HTTP | 用户可见 |
| --- | --- |
| 400 | 表单校验 / `message` |
| 401 | 既有会话失效处理 |
| 404 | 「策略不存在或无权访问」 |
| 409 | pause/resume 状态冲突：展示 `message` |
| 5xx | 通用失败文案 |

创建成功但 `status=ERROR`：仍视为业务成功展示，并突出 `transpileError` / `lastError`。

---

## 回测 Tab（对接 P3，含 followLive）

后端契约见 [p3-backtest-api](2026-08-08-p3-backtest-api.md)。前端调用：

| 场景 | 后端 |
| --- | --- |
| 创建 | `POST /api/v1/backtests` |
| 列表（按策略过滤客户端侧） | `GET /api/v1/backtests` |
| 详情/轮询 | `GET /api/v1/backtests/{publicId}` |
| 结果 | `GET /api/v1/backtests/{publicId}/result` |
| 权益曲线 | `GET /api/v1/backtests/{publicId}/equity?limit=` |
| 取消 | `POST /api/v1/backtests/{publicId}/cancel` |

轮询间隔建议 ~2s；终态停止。`followLive=true` 且 `RUNNING` 时继续轮询并刷新 `/result`、`/equity`（UI 标「增量中」）。金额字符串展示。创建 body 可含 `followLive`。

## 与后续阶段边界

- 选股 Tab / 源码保存：见 [strategy-source-update-api](2026-08-09-strategy-source-update-api.md)（`POST .../versions` + P1 instruments）。
- PAPER：独立 `/paper` 路由（见 p3-paper）。
