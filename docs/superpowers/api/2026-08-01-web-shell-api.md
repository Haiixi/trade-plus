# TradePulse Web Shell API / 客户端约定

**Status:** Living doc（随 [web-shell-design](../specs/2026-08-01-web-shell-design.md) 演进；对齐 `ui/`）  
**HTTP 后端接口：** 见 [user-auth-api](2026-08-01-user-auth-api.md)（本文件不重复定义服务端路径）  
**UI 原型：** [`ui/`](../../../ui/)

## 环境变量

| 变量 | 说明 | 本地默认 |
| --- | --- | --- |
| `VITE_API_BASE_URL` | Java 后端根地址 | `http://localhost:8080` |

## 客户端路由（P0.5）

| Path | 鉴权 | 说明 |
| --- | --- | --- |
| `/login` | 公开 | Quant Studio 登录 |
| `/register` | 公开 | 注册（与登录同风格） |
| `/markets/:marketId` | 需登录 | 默认 `cn-stock`；P0.5 占位壳 |
| `/account` | 需登录 | `me` + 会话操作 |
| `/strategies` | 需登录 | 策略工作区（见 [web-strategy-workspace-api](2026-08-08-web-strategy-workspace-api.md)） |

## 调用的后端端点（P0.5）

| 场景 | 后端 | UI 映射 |
| --- | --- | --- |
| 登录 | `POST /api/v1/auth/login` | 账号字段 → `email` |
| 刷新 | `POST /api/v1/auth/refresh` | 静默恢复会话 |
| 登出 | `POST /api/v1/auth/logout` | 用户菜单 / 账户页 |
| 登出全部 | `POST /api/v1/auth/logout-all` | 账户页 |
| 改密 | `POST /api/v1/auth/change-password` | 账户页 |
| 当前用户 | `GET /api/v1/auth/me` | 账户页 |
| 注册 | `POST /api/v1/auth/register` | `/register`；登录页「注册」入口 |

请求头（受保护）：`Authorization: Bearer <accessToken>`。

## 客户端会话约定

| 项 | 约定 |
| --- | --- |
| Access | 内存 |
| Refresh（记住登录） | `localStorage` key `tp_refresh` |
| Refresh（不记住） | `sessionStorage` key `tp_refresh` |
| 偏好 | `tp_remember` = `1` \| `0` |
| 登录成功跳转 | `?next=` 或 `/markets/cn-stock` |
