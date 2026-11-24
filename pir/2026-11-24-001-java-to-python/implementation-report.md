# 实施报告 — 2026-11-24-001-java-to-python 第 1 轮

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**（方案第 1–2 步交付；第 3–7 步未开始） |
| 任务 ID | `2026-11-24-001-java-to-python` |
| 相对批次 | `pir/2026-11-24-001-java-to-python/` |
| 本地根 | `C:/Users/13673/Documents/WorkSpace/dilco/haiixi/trade-pulse` |
| 分支 | `codex/java-to-python-migration` |
| 原始/当前提交 | `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（`origin/master`，未提交） |
| 原有改动 | 无；开工时仅规划的 3 个 PIR 文件未跟踪 |
| 本轮新增/修改 | 见第 2 节；`git diff --check` 退出 0（`evidence/git-checks.txt`） |

规划来源为 PIR，无 ACP 输入。未创建分支、未提交、未推送；未读写任何敏感配置。

## 2. 本轮文件与设计

### 新增：公共入口（`runtime/python/tradepulse_runtime/public_api/`）

| 文件 | 内容 |
| --- | --- |
| `config.py` | 环境映射：`PG_DSN`/`DATABASE_URL` 优先，其次把 Java 的 `SPRING_DATASOURCE_URL`（`jdbc:postgresql://…`，`ssl=false→sslmode=disable`）翻译为 libpq DSN；JWT 密钥要求 ≥32 字节（Nimbus HS256 限制）；CORS 默认 5173 两个来源；TTL 15m/30d |
| `errors.py` | `code/message` 错误体（对齐 `ErrorResponse`）；400/404/500 的路由级失败输出 Spring 默认错误结构 |
| `security.py` | BCrypt（`$2a$`，强度 10，72 字节截断）、HS256 JWT（`sub/email/role/ver/iat/exp`）、32 字节 URL-safe 刷新令牌 + SHA-256 十六进制哈希 |
| `models.py`、`store.py` | 用户/刷新会话模型；`AuthStore` 边界 + psycopg SQL 实现（每请求显式事务，行工厂 `dict_row`） |
| `auth_service.py` | 注册、登录、刷新轮换、登出、全登出、改密、me；错误码与文案逐条对照 Java |
| `middleware.py` | 复刻 SecurityConfig 的公开路径、`Bearer` 解析、过期/禁用/版本不匹配/无效令牌分支；`OPTIONS` 放行给 CORS |
| `router_auth.py`、`router_health.py` | 7 个 `/api/v1/auth/*`；`/actuator/health`（探测数据库，失败 503 `DOWN`）、`/actuator/info`（`{}`） |
| `main.py`、`__init__.py` | `create_app(settings, store_factory)` 便于测试注入；`tradepulse_runtime.public_api.main:app` 为 8080 入口 |

### 新增：测试（`runtime/python/tests/`）

`conftest.py`（内存 `AuthStore`）、`test_public_api_security.py`、`test_public_api_auth.py`、`test_public_api_health.py`，以及 `test_public_api_pg.py`（`PG_DSN` 缺省时跳过）。

### 修改

- `runtime/python/pyproject.toml`：新增 `bcrypt>=4.1,<6`、`PyJWT>=2.8,<3`。
- `runtime/python/Dockerfile`：`EXPOSE 8080 8091`（默认 CMD 仍为策略 runner）。
- `docker-compose.yml`：新增 `db-migrate`（`flyway/flyway:12.4.0`，profile `migrate`，只读挂载 V1–V28）与 `public-api`（uvicorn 8080，复用 `SPRING_DATASOURCE_*`、`TRADEPULSE_JWT_SECRET`）。
- `deploy/tradepulse-public-api.service`：8080 systemd 单元；与 Java 单元互斥。
- `docs/operations/python-public-api.md`、`README.md`：启动、迁移、验证与回切说明。

### 关键选择与偏离

- 本轮只覆盖方案第 1–2 步（契约清单 + 新入口/数据库/鉴权）；行情、策略、PAPER、Agent/MCP/WS 等未实现，这是 PARTIAL 的直接原因，不是隐藏完成。
- 数据库访问采用同步 psycopg + 每请求连接/事务，匹配 Java 阻塞模型；尚未引入连接池或异步连接。
- 未新增业务表或修改 V1–V28；Flyway 历史与 Java 共用一份。
- Flyway 镜像标签取自本机 Maven 解析结果（`~/.m2/.../flyway-core/12.4.0`），未实际拉取验证。
- 无效输入的非字符串标量按 Jackson 的 String 强转处理；对象/数组输入返回 400 默认错误体，未逐字复刻 Jackson 文案。路由级 500/404 的 `timestamp` 使用 `+00:00` 偏移，Jackson 通常输出 `Z`。

## 3. 验收对照

| AC | 结果 | 命令/目录/夹具 | 证据 |
| --- | --- | --- | --- |
| AC-1 HTTP 和前端兼容 | **FAIL（部分）** | 静态清单：`py -3 pir/.../evidence/collect_api_contract.py`，exit 0，100 项（96 + 4）；实现 7/100 + health/info；真实进程 8089 冒烟；Java 差分与 React 流程未跑 | `evidence/api-contract-inventory.{json,md}`、`evidence/smoke-8089.txt`、`evidence/java-baseline-attempt.txt`；Java 端 ENV_BLOCKED（仅 JDK 21，pom 要求 25） |
| AC-2 历史身份与密文互通 | **PARTIAL** | `pytest tests/test_public_api_security.py tests/test_public_api_auth.py tests/test_public_api_health.py`：30 passed；覆盖 V2 种子 `$2a$` 哈希登录、独立 HMAC HS256 验签、刷新轮换/撤销、`tokenVersion`、禁用用户、改密失效；真实 SQL 仓储未跑（无 PG）；AES-GCM 复用既有 `test_secrets_crypto.py`（全量套件通过） | `evidence/pytest-public-api.txt`、`evidence/pytest-full.txt`；Python→Java 方向 ENV_BLOCKED |
| AC-3 数据库和工作进程兼容 | **ENV_BLOCKED** | 已交付 `docker compose run --rm db-migrate migrate/validate` 接口；`docker compose config` 无法执行（无 Docker）；空库/历史库/V28 重跑未验证 | `evidence/env-check.txt` |
| AC-4 行情和重算可重放 | SKIPPED | 未实现行情、ingest、重算 | — |
| AC-5 交易与计算闭环 | SKIPPED | 未实现策略/PAPER/Book/回测 | — |
| AC-6 实时协议与 Agent 工具兼容 | SKIPPED | 未实现 WS/SSE/MCP；`/mcp`、`/sse`、`/message` 已按需鉴权，但无处理器 | — |
| AC-7 独立启动与回切 | SKIPPED | 单元/文档已提供；未演练切换 | `docs/operations/python-public-api.md` |

全量 Python 套件：`273 passed, 4 skipped, 2 failed`（exit 1）。两个失败均为既有问题，与本次文件无关：OKX 错误文案断言漂移、Windows 符号链接权限。详见 `evidence/baseline-test-failures.txt` 与 `evidence/pytest-full.txt`。

Java 基线尝试：`mvn -o -pl tradepulse-bootstrap -am test -DskipTests` → `不支持发行版本 25`，exit 1（`evidence/java-baseline-attempt.txt`）。

## 4. 剩余风险与下一步

- **风险**：SQL 仓储未对真实 schema 运行；中间件与路由各开一次连接，高频下需复用/池化；刷新轮换未加行锁（与 JPA 读改写语义接近）；Flyway 镜像标签与时间格式差异。
- **阻塞**：JDK 25、Docker/Testcontainers、本地或隔离 PostgreSQL 均不可用；解除后应优先跑 `test_public_api_pg.py`、`docker compose config` 与 Java 契约样本。
- **建议复核路径**：`runtime/python/tradepulse_runtime/public_api/middleware.py`、`auth_service.py`、`store.py`、`config.py`；`runtime/python/tests/test_public_api_*.py`；`docker-compose.yml` 的 `db-migrate`/`public-api`。
- **下一轮**：继续方案第 3 步（行情查询、分类、自选、CSV/同步、两套 ingest、checkpoint、WS），并对齐 Java 样本；同时补齐真实库集成证据。