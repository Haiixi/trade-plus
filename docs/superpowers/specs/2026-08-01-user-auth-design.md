# TradePulse C 端用户与鉴权设计

**Status:** Approved (2026-08-01，复审确认)  
**Stack:** Spring Boot 4 + Spring Security FilterChain + Nimbus JWT + PG Refresh  
**API:** [user-auth-api](../api/2026-08-01-user-auth-api.md)  
**Frontend:** [web-shell-design](2026-08-01-web-shell-design.md)（产品壳品牌 Quant Studio；登录「账号」字段对接本 API 的 `email`）  
**UI 原型：** [`ui/`](../../../ui/)  
**Plan：** [user-auth](../plans/2026-08-01-user-auth.md)

---

## 1. Goals

- C 端用户以 **邮箱 + 密码** 注册/登录。
- 登录态为 **JWT Access（15 分钟）+ opaque Refresh（30 天，仅存哈希）**。
- **及时失效：** `logout-all` / 改密 / 用户禁用后，未过期 Access 经 `token_version` 立刻失效。
- 允许多端同时登录；业务 API（含后续行情）**全部需要登录**。
- 首期单角色 `USER`；不做邮箱验证、不做忘记密码邮件。

## 2. Non-goals

- 手机号/第三方登录
- 邮箱验证、忘记密码发信
- ADMIN / 管理后台
- Redis 会话 / 全局 Access denylist（首期直读 PG）
- Spring Authorization Server / OAuth2 授权服务器
- 匿名访问任何业务 API

---

## 3. 实现路径（复审锁定）

**选用：** Spring Security `SecurityFilterChain` + 自研 `JwtAuthenticationFilter` + Nimbus JOSE（HS256）+ BCrypt + JPA。

**包结构（`tradepulse-bootstrap` 内）：**

```text
com.tradepulse.auth
  api/              AuthController（仅控制器；统一返回 ResponseEntity）
  dto/request/      请求体
  dto/response/     响应体
  domain/           User, RefreshSession
  repo/
  service/          AuthService
  security/         SecurityConfig, JwtService, JwtAuthFilter, AuthUserPrincipal
com.tradepulse.web  公共 Web：ApiException、ErrorCode、ErrorResponse、GlobalExceptionHandler
```

**配置：**

- `tradepulse.jwt.secret`：本地可有开发默认值；生产由环境变量覆盖（如 `TRADEPULSE_JWT_SECRET`）
- `tradepulse.jwt.access-ttl`：15m；`refresh-ttl`：30d
- CORS：允许同仓前端本地源（如 `http://localhost:5173`），供 `apps/web` 联调

**迁移：** Flyway `V2__auth.sql` — 建 `users` / `refresh_sessions`，并 **幂等插入** 种子用户（SQL 内预计算 BCrypt 哈希，不用 ApplicationRunner）。

---

## 4. User model

### 4.1 Table `users`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | BIGSERIAL PK | Internal FK |
| `public_id` | UUID UNIQUE | JWT `sub`；对外标识 |
| `email` | VARCHAR UNIQUE | 含 `@`；小写存储 |
| `password_hash` | VARCHAR | BCrypt |
| `role` | VARCHAR | 本阶段恒为 `USER` |
| `status` | VARCHAR | `ACTIVE` \| `DISABLED` |
| `token_version` | INT NOT NULL DEFAULT 0 | 抬升即作废全部 Access |
| `created_at` / `updated_at` | TIMESTAMPTZ | |

### 4.2 Rules

- 开放自助注册；密码最短 **6**；无邮箱验证。
- 登录态改密需旧密码；忘记密码邮件延后。

### 4.3 Seed user（Flyway）

| Field | Value |
| --- | --- |
| email | `guojiawei@tradepulse.local` |
| password | `123456`（预计算 BCrypt 写入 SQL） |
| role | `USER` |
| status | `ACTIVE` |

---

## 5. Session / token

### 5.1 Access（JWT）

- Header：`Authorization: Bearer <access>`
- TTL：**15 minutes**
- Claims：`sub`=public_id，`email`，`role`，`ver`=token_version，`iat`，`exp`
- 校验：验签与 `exp` → 按 `sub` 载用户 → `ACTIVE` → `ver` 匹配，否则 `TOKEN_VERSION_MISMATCH`

### 5.2 Refresh（opaque）

- TTL：**30 days**；服务端只存哈希（如 SHA-256）
- 表 `refresh_sessions`：`user_id`，`token_hash` UNIQUE，`expires_at`，`revoked_at`，`created_at`，可选 `user_agent`/`ip`
- 多端多条未吊销 refresh；刷新时 **rotate**

### 5.3 Invalidation matrix

| Action | Refresh | Access（未过期） |
| --- | --- | --- |
| Logout 当前设备 | 仅吊销当前 refresh | 不 bump；≤15m 内自然过期 |
| Logout-all | 吊销全部 | `token_version++` → 立刻 401 |
| Change password | 吊销全部 | `token_version++` |
| User DISABLED | 吊销全部 | `token_version++` |

---

## 6. HTTP API

清单与示例以 [user-auth-api](../api/2026-08-01-user-auth-api.md) 为准；本阶段端点：

| Method | Path | Auth |
| --- | --- | --- |
| POST | `/api/v1/auth/register` | Public |
| POST | `/api/v1/auth/login` | Public |
| POST | `/api/v1/auth/refresh` | Public（body: refreshToken） |
| POST | `/api/v1/auth/logout` | Access 和/或 refresh |
| POST | `/api/v1/auth/logout-all` | Access |
| POST | `/api/v1/auth/change-password` | Access |
| GET | `/api/v1/auth/me` | Access |

错误码：`VALIDATION_ERROR`，`EMAIL_TAKEN`，`UNAUTHORIZED`，`TOKEN_VERSION_MISMATCH`，`REFRESH_REVOKED` / `REFRESH_EXPIRED`，`USER_DISABLED`。

---

## 7. Spring Security boundaries

**Public：** `register` / `login` / `refresh`；Actuator `health` / `info`。

**Authenticated：** 其余 `/api/v1/**`；日后 Agent/MCP/OpenAI/Anthropic 业务入口同 JWT。

Python Runtime 仍为内网可信服务，**不验用户 JWT**；身份在 Java 边强制。

---

## 8. Domain ownership

后续业务资源归属当前登录用户；**禁止**客户端传 `userId` 指定归属；从 `Authentication` / `AuthUserPrincipal` 取 `users.id` / `public_id`。

---

## 9. Delivery

| Order | Item | Notes |
| --- | --- | --- |
| 1 | P0 工程骨架 | 已完成 |
| 2 | **P0.5 Auth（本 spec）+ Web Shell** | 后端鉴权 + `apps/web` 登录联调 |
| 3+ | P1… | 全部需登录 |

实现计划文件：`docs/superpowers/plans/2026-08-01-user-auth.md`（中文）。

---

## 10. Testing（写入 plan）

- 注册 / 登录成功；重复邮箱 → 409
- Refresh 轮换使旧 refresh 失效
- 单设备 logout **不** bump `token_version`
- logout-all / 改密 → 旧 Access → `TOKEN_VERSION_MISMATCH`
- 无 token 访问 `/api/v1/auth/me` → 401
- 种子账号可登录

---

## 11. Decisions log（复审）

1. 邮箱+密码；邮箱含 `@`
2. 种子：`guojiawei@tradepulse.local` / `123456`；**Flyway 预置 BCrypt**
3. JWT Access 15m + Refresh 30d + `token_version`
4. 单设备 logout 只吊销 refresh，不 bump version
5. 多端并发会话
6. 开放注册；无邮箱验证
7. 仅改密；无忘记密码邮件
8. 单角色 `USER`
9. 密码最短 6
10. **Spring Security FilterChain + Nimbus JWT + PG refresh**（不用 SAS）
11. 业务 API 全需登录
12. JWT 密钥：`application.yml` 开发默认 + 环境变量覆盖
13. CORS 面向同仓 `apps/web` 本地源
