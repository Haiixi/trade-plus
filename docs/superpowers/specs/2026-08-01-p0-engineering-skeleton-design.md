# TradePulse P0 工程骨架设计

**Status:** Approved (2026-08-01)  
**Implementation plan:** [P0 Engineering Skeleton Plan](../plans/2026-08-01-p0-engineering-skeleton.md)  
**Related:** [README.md](../../../README.md), [User & Auth design](2026-08-01-user-auth-design.md) (P0.5)

---

## 1. Goals

P0 只解决「能跑起来的双进程空壳」，为后续 Auth / 行情 / 策略提供统一底座：

1. Java：Spring Boot 4 应用可启动，连上 PostgreSQL，Flyway 可迁移，Actuator health 可用。
2. Python：FastAPI Worker 常驻，暴露 `/health`，带 `contractVersion`。
3. 本地：`docker compose` 仅提供 PostgreSQL。
4. 约定 Java ↔ Python 的内网 HTTP 基址与契约版本字段（业务 API 不在本阶段）。

## 2. Non-goals

- 用户注册/登录/鉴权（**P0.5**，见 user-auth design）
- 任何业务表（instruments/candles/strategies… 从 P1 / P0.5 起）
- Redis / MQ / 微服务拆分
- 交易所对接、策略执行、回测
- 对外暴露 Python 给 C 端（Python 仅内网被 Java 调用）
- Java 侧聚合 `runtime-health` 接口（本阶段不做）

---

## 3. Process topology

```text
┌─────────────────────────┐     HTTP      ┌──────────────────────────┐
│  tradepulse-bootstrap   │ - - - - - - -▶│  runtime/python FastAPI  │
│  Spring Boot 4 :8080    │  (内网约定)    │  :8091                   │
└───────────┬─────────────┘               └──────────────────────────┘
            │ JDBC
            ▼
     PostgreSQL :5432
     (docker compose)
```

P0 不强制 Java 进程调用 Python；只约定 base-url 与契约版本，联调靠两侧 health。

| Process | Port | Responsibility in P0 |
| --- | --- | --- |
| `tradepulse-bootstrap` | 8080 | HTTP 宿主（仅 actuator）；JPA/Flyway 配置就绪 |
| `tradepulse_runtime` | 8091 | FastAPI；仅 `/health` |
| `postgres` | 5432 | 空库 + Flyway baseline |

---

## 4. Repository layout (P0 creates)

```text
pom.xml
tradepulse-bootstrap/
  pom.xml
  src/main/java/com/tradepulse/
    TradePulseApplication.java
    config/TradePulseProperties.java
  src/main/resources/
    application.yml
    db/migration/V1__baseline.sql
runtime/python/
  pyproject.toml
  tradepulse_runtime/
    __init__.py
    main.py
  tests/test_health.py
docker-compose.yml
.gitignore
```

---

## 5. Technology choices (locked)

| Item | Choice |
| --- | --- |
| JDK | 25，`spring.threads.virtual.enabled=true` |
| Framework | Spring Boot **4.1.0**（若 Central 有更新 patch，可用 4.1.x 最新 patch） |
| Build | Maven，parent + 单模块 `tradepulse-bootstrap` |
| DB | PostgreSQL 17（`postgres:17`） |
| ORM | 引入 Spring Data JPA；P0 **无实体**，`ddl-auto: validate` |
| Migrations | Flyway；`V1__baseline.sql` 占位 |
| Python | 3.12 优先（≥3.11 可接受）；FastAPI + uvicorn；**venv + pip**（无 uv 亦可） |
| Contract | `tradepulse.contract-version: "1"` ↔ Python `contractVersion` |
| PG 本地账号 | `tradepulse` / `tradepulse` |

---

## 6. Configuration

### Java `application.yml`

- `server.port: 8080`
- Datasource → `jdbc:postgresql://localhost:5432/tradepulse`
- Flyway `classpath:db/migration`
- Actuator: `health`, `info`
- `tradepulse.contract-version: "1"`
- `tradepulse.python-runtime.base-url: http://localhost:8091`

### Python

- `uvicorn ... --host 0.0.0.0 --port 8091`
- P0 不连数据库

---

## 7. Endpoints

API 清单见 [P0 API](../api/2026-08-01-p0-engineering-skeleton-api.md)；本阶段以本节为准。

| Side | Method | Path | Auth | Response |
| --- | --- | --- | --- | --- |
| Java | GET | `/actuator/health` | 公开 | `status=UP`（需 PG 已启动） |
| Python | GET | `/health` | 公开（内网） | `{"status":"UP","contractVersion":"1"}` |

**本阶段无业务 API。**

---

## 8. Flyway baseline

`V1__baseline.sql`：无业务表；可用 `SELECT 1;` 占位；迁移后版本为 `1`。

后续：

- P0.5 → `users` / `refresh_sessions`
- P1 → `instruments` / `candles`

---

## 9. Acceptance

1. `docker compose up -d` → Postgres healthy  
2. `curl localhost:8080/actuator/health` → UP  
3. `curl localhost:8091/health` → UP + `contractVersion=1`  
4. `pytest runtime/python/tests/test_health.py` 通过  
5. Flyway version = 1；无业务表  

---

## 10. Relationship to P0.5

- P0 **不加** Spring Security。
- P0.5 增加鉴权后，业务 API 需登录；actuator health 保持公开。
