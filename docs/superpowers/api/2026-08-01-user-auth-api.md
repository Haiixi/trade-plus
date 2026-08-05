# TradePulse 用户与鉴权 API

**Status:** Living doc（随 [用户鉴权设计](../specs/2026-08-01-user-auth-design.md) 演进）  
**Related:** [用户鉴权设计](../specs/2026-08-01-user-auth-design.md)、[P0 API](2026-08-01-p0-engineering-skeleton-api.md)

## 接口清单

| 方法 | 路径 | 鉴权 | 请求要点 | 成功响应要点 |
| --- | --- | --- | --- | --- |
| POST | `/api/v1/auth/register` | 公开 | `email`, `password`（≥6，邮箱含 `@`） | **201** + `accessToken`, `refreshToken`, `expiresIn`, `user` |
| POST | `/api/v1/auth/login` | 公开 | `email`, `password` | **200** + 同上 |
| POST | `/api/v1/auth/refresh` | 公开 | `refreshToken` | **200** + 新 token 对 |
| POST | `/api/v1/auth/logout` | Access（可同时带 refresh） | 可选 `refreshToken` | **204** |
| POST | `/api/v1/auth/logout-all` | Access | 无 body | **204**；吊销全部 refresh + `tokenVersion++` |
| POST | `/api/v1/auth/change-password` | Access | `oldPassword`, `newPassword` | **204**；等同 logout-all |
| GET | `/api/v1/auth/me` | Access | — | **200** + `publicId`, `email`, `role`, `status` |

控制器一律用 `ResponseEntity`；请求/响应 DTO 在 `auth.dto.*`，不与 `auth.api` 混放；错误体由公共包 `com.tradepulse.web` 统一处理。

## 请求/响应示例

**注册/登录/刷新成功**

```json
{
  "accessToken": "<jwt>",
  "refreshToken": "<opaque>",
  "tokenType": "Bearer",
  "expiresIn": 900,
  "user": {
    "publicId": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
    "email": "guojiawei@tradepulse.local",
    "role": "USER",
    "status": "ACTIVE"
  }
}
```

## 错误码（节选）

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | 邮箱/密码格式不合法 |
| 401 | `UNAUTHORIZED` | Access 无效 |
| 401 | `TOKEN_VERSION_MISMATCH` | 改密/logout-all 后旧 Access |
| 401 | `REFRESH_REVOKED` / `REFRESH_EXPIRED` | Refresh 不可用 |
| 401 | `USER_DISABLED` | 用户禁用 |
| 409 | `EMAIL_TAKEN` | 邮箱已注册 |

## 种子账号

- 邮箱：`guojiawei@tradepulse.local`
- 密码：`123456`

## 实现计划

- [user-auth 计划](../plans/2026-08-01-user-auth.md)
- 前端联调：[web-shell 计划](../plans/2026-08-01-web-shell.md)
- 落地前 **阻塞** P1 及之后所有业务 API
