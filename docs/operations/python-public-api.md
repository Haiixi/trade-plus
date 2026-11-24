# Python 公共 API（8080）

`tradepulse_runtime.public_api.main:app` 是 Spring Boot bootstrap 模块的 Python 承接入口。当前仍处于迁移中，**不能替代 Java 对外提供服务**。

| 范围 | 状态 |
| --- | --- |
| `/api/v1/auth/*`（7 个端点） | 已实现，行为对照 Java `AuthIntegrationTest` |
| `/api/v1/marketdata/instruments`、`/instruments/{id}`（2 个端点） | 已实现列表/详情、分页、过滤、最新日线与分类摘要 |
| `/actuator/health`、`/actuator/info` | 已实现；health 检查数据库、Flyway V1–V28 与关键表就绪状态 |
| 其余 87 个 `/api/v1` 与 4 个 `/internal/v1` 映射 | 未实现；受保护路径先鉴权再返回 404 |
| 行情 WS、MCP、SSE、指标重算 | 未实现 |

未实现路径不会静默返回成功；对 `/api/v1/**` 无有效令牌时与 Java 一样先返回 401。

## 环境变量

与 Java 服务共用同一组变量，但数据库连接有明确优先级：

1. `TRADEPULSE_PUBLIC_API_DSN`（显式指定公共 API 连接）
2. `SPRING_DATASOURCE_URL` / `_USERNAME` / `_PASSWORD`（应用连接）
3. `DATABASE_URL`
4. `PG_DSN`（worker 连接，仅作兜底）

JDBC TLS 语义按 pgJDBC 42.7.11：`ssl=true` → `sslmode=verify-full`，`ssl=false` → `sslmode=prefer`；URL 中显式 `sslmode` 优先，且不会把 libpq 不识别的 `ssl` 参数传给驱动。

同时存在 worker DSN 与 Spring 配置时，公共 API 使用应用连接，不会误用 `runtime_sandbox` 等受限角色。

| 变量 | 说明 |
| --- | --- |
| `TRADEPULSE_JWT_SECRET` | 与 Java 相同的 HS256 密钥，按**原始 UTF-8 字节**使用（保留首尾空格），长度必须 ≥32。缺失或全空白时进程启动失败 |
| `TRADEPULSE_ALLOW_DEV_DEFAULTS` | 仅本地开发设为 `1` 时允许回落到仓库内的开发密钥 |
| `TRADEPULSE_JWT_ACCESS_TTL` / `_REFRESH_TTL` | 可选，Spring DurationStyle：无单位按毫秒（`60000`=60s），支持 `15m`、`30d`、`PT15M`；默认 15m/30d |
| `TRADEPULSE_CORS_ALLOWED_ORIGINS` | 逗号分隔，默认 `http://localhost:5173,http://127.0.0.1:5173` |
| `TRADEPULSE_STARTUP_SCHEMA_CHECK` | 配置数据库时默认启用；未迁移到 V28 时拒绝启动。设为 `0` 可关闭 |
| `TRADEPULSE_SECRETS_AES_KEY` | 交易所/Agent 密文密钥，复用现有 `execution_engine/secrets_crypto.py` |

密码散列为 `$2a$` BCrypt（强度 10），Java 生成的历史散列可直接登录。新口令超过 72 个 UTF-8 字节时与 Spring Security 7.1 一样编码失败；校验历史哈希时按 Spring `matches` 语义截断到 72 字节。

## 启动

本地开发（无私有密钥时显式允许开发默认值）：

```bash
cd runtime/python
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
TRADEPULSE_ALLOW_DEV_DEFAULTS=1 \
  uvicorn tradepulse_runtime.public_api.main:app --host 0.0.0.0 --port 8080
```

生产或共享环境必须提供 `TRADEPULSE_JWT_SECRET`；缺失时启动失败是预期行为。

Compose：候选服务为 `python-api` profile，默认 `docker compose up -d` 仍只启动 PostgreSQL 与原 Java 流程。先迁移，再启动候选：

```bash
docker compose run --rm db-migrate migrate
docker compose run --rm db-migrate validate
TRADEPULSE_JWT_SECRET='<32+ byte secret>' \
  docker compose --profile python-api up -d --build public-api
```

空库上先执行 `validate` 会因存在待应用迁移而失败，属于预期；先 `migrate` 再 `validate`。候选服务不再内置开发密钥：未提供 `TRADEPULSE_JWT_SECRET` 时会启动失败；仅本地可显式 `TRADEPULSE_ALLOW_DEV_DEFAULTS=1`。默认 `docker compose up -d` 不受影响。

Compose 会把 `TRADEPULSE_PUBLIC_API_DSN`、两个 TTL、CORS 与 contract version 透传给候选服务（未设置时为空并按默认处理）。

`db-migrate` 使用 `flyway/flyway:12.4.0`（与当前 Maven 解析到的 `flyway-core` 版本一致），只读挂载 `tradepulse-bootstrap/src/main/resources/db/migration`。公共进程启动时**不会**自动迁移；`TRADEPULSE_STARTUP_SCHEMA_CHECK=1` 时，未完成 V28 会启动失败，Compose healthcheck 也保持不健康。镜像已安装 `libpq5` 供 psycopg 使用。

systemd：`deploy/tradepulse-public-api.service`，强制读取 `/etc/tradepulse/tradepulse.env`（缺失即失败），并设置 `TRADEPULSE_STARTUP_SCHEMA_CHECK=1`。两个入口单元通过 `Conflicts=` 互斥：启动任一入口会停止另一个，避免同时占用 8080。四个 worker 单元的 `After=` 同时引用两者；切换步骤是先停旧入口、再启动新入口，最后确认 worker 重连。

## 验证

```bash
curl -s http://localhost:8080/actuator/health          # 迁移完成前为 503 DOWN
curl -s -X POST http://localhost:8080/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"guojiawei@tradepulse.local","password":"123456"}'
```

自动化：

```bash
cd runtime/python
python -m pytest -q tests/test_public_api_security.py tests/test_public_api_auth.py \
  tests/test_public_api_health.py tests/test_public_api_config.py tests/test_public_api_transactions.py
python -m pytest -q tests/compat      # Java 清单与覆盖清单对照（当前 9/100，91 项在 backlog.json）
TRADEPULSE_TEST_PG_DSN=postgresql://tradepulse:tradepulse@localhost:5432/tradepulse_test \
  python -m pytest -q -m integration tests/test_public_api_pg.py
```

数据库集成测试**只**读取 `TRADEPULSE_TEST_PG_DSN`，不会因存在共享 `PG_DSN` 而写入真实库；请指向可丢弃且已迁移 V1–V28 的库。

## 回切（步骤，尚未在本环境演练）

以下为计划步骤，尚未在具备 JDK 25、Docker 与 PostgreSQL 的环境实测，证据状态保持未验证：

1. 停止 `tradepulse-public-api.service`（或 `docker compose --profile python-api stop public-api`）。
2. 启动原 `tradepulse-bootstrap.service`，数据库与 Flyway 历史保持不变，无需降库。
3. 预期 Python 写入的 `users` / `refresh_sessions` 可被 Java 读取（邮箱唯一键、`token_version`、刷新令牌哈希格式一致），需实测确认。
4. 预期旧 Java 访问令牌与 Python 未失效刷新令牌可继续使用，需实测确认。

## 已知限制

- 除鉴权外，其余业务端点在迁移完成前不应切流；`/api/v1` 未知路径返回 404，而不是 Java 的具体业务响应。
- 鉴权写入已改为“用例提交成功后才发 2xx”，但真实 PG 的提交失败与并发语义仍需在隔离库验证。
- 未配置数据库时进程仍可启动，`/actuator/health` 返回 503；鉴权请求返回 500 并记录日志。
- Java 差分、Flyway 实跑、8080/Web 联调与回切均未执行（本机无 JDK 25、Docker、PostgreSQL）。