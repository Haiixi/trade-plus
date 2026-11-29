# Python 公共 API（8080）

`tradepulse_runtime.public_api.main:app` 是 Spring Boot bootstrap 模块的 Python 承接入口。当前仍处于迁移中，**不能替代 Java 对外提供服务**。

| 范围 | 状态 |
| --- | --- |
| `/api/v1/auth/*`（7 个端点） | 已实现，行为对照 Java `AuthIntegrationTest` |
| `/api/v1/marketdata/instruments`、`/instruments/{id}`（2 个端点） | 已实现列表/详情、分页、过滤、最新日线与分类摘要 |
| `/api/v1/marketdata/categories`、`/categories/{id}/instruments`（2 个端点） | 已实现 SYSTEM + 本人 USER 分类、成员计数与分类内标的列表 |
| 分类写操作（5 个端点） | 创建/改名排序/删除分类、增删成员；slug 冲突 409、用户分类归属校验、资产类别校验 |
| `/api/v1/watchlists/groups`、`/groups/{groupId}/items`（2 个端点） | 已实现默认分组创建与成员行情投影 |
| 自选分组写操作（5 个端点） | 创建/改名排序/删除分组、增删成员；默认分组禁改删、重名 409 |
| `/api/v1/strategies`、`/strategies/{publicId}`（2 个端点） | 已实现本人策略列表/详情、最新版本、执行配置与订阅摘要 |
| `/api/v1/backtests`、`/backtests/{publicId}`（2 个端点） | 已实现本人回测任务列表（状态过滤）与详情；非法 ID 400、他人/缺失 404 |
| `POST /internal/v1/marketdata/crypto/candles` | 已实现 HMAC 签名校验、nonce 防重放、5m 校验、标的自动建立、幂等 upsert、提交后 `candle_updated` 与 5m→15m→1h→4h→1d/1w/1M/1y 聚合 |
| `/api/v1/custom-indicators`、`/{publicId}`（2 个端点） | 已实现本人指标列表/详情（META、状态、源码）；他人按 404 |
| `/actuator/health`、`/actuator/info` | 已实现；health 检查数据库、Flyway V1–V28 与关键表就绪状态 |
| 其余 67 个 `/api/v1` 与 3 个 `/internal/v1` 映射 | 未实现；受保护路径先鉴权再返回 404 |
| 行情 WS、MCP、SSE、指标重算 | 未实现 |

未实现路径不会静默返回成功；对 `/api/v1/**` 无有效令牌时与 Java 一样先返回 401。

## 环境变量

与 Java 服务共用同一组变量，但数据库连接有明确优先级：

1. `TRADEPULSE_PUBLIC_API_DSN`（旧配置；若同时设置 Spring 连接且两者目标库不同，进程拒绝启动）
2. `SPRING_DATASOURCE_URL` / `_USERNAME` / `_PASSWORD`（应用连接）
3. `DATABASE_URL`
4. `PG_DSN`（worker 连接，仅作兜底）

设置 `TRADEPULSE_WORKER_DSN` 时，公共 API 先在启动阶段实际连接 API 与 worker 两个目标，比较数据库名、当前 schema、服务器地址/端口与实例启动时间；字符串不同但实际同库（hostaddr、socket/localhost）允许，同名同端口但落在不同实例或不同 schema 时**拒绝启动**。字符串预检仍会归一化 localhost/127.0.0.1、Unix socket、缺省端口与缺省库名；不同角色连接同一库允许通过。Compose 另提供 `db-config-check` 一次性服务，在 Flyway 迁移前执行同样的字符串冲突检查；旧的 `TRADEPULSE_PUBLIC_API_DSN` 只用于该检查。

JDBC TLS 语义按 pgJDBC 42.7.11：属性名区分大小写，只识别小写 `ssl`/`sslmode`；裸 `?ssl`/`?ssl=` 与 `ssl=true`（大小写不敏感、不裁剪空白）→ `sslmode=verify-full`，其余值（含 `ssl= true `）→ `sslmode=prefer`；显式 `sslmode` 优先并转为小写（`REQUIRE` 可用），大小写变体属性名视为未知并丢弃。JDBC `currentSchema` 映射为 libpq `options=-c search_path=...`。

时长按完整 Spring `Duration` 解析并保留亚秒精度（`1500ms`=1.5s、`500ms`、`+500ms`、`PT0,5S`、带符号分量的 `PT1M-30S`=30s 合法；`P1DT` 无效）；令牌响应中的 `expiresIn` 与 Java `Duration.toSeconds()` 一样截断为整秒，而 refresh 会话的 `expires_at` 保留完整精度。

| 变量 | 说明 |
| --- | --- |
| `TRADEPULSE_JWT_SECRET` | 与 Java 相同的 HS256 密钥，按**原始 UTF-8 字节**使用（保留首尾空格），长度必须 ≥32。缺失或全空白时进程启动失败 |
| `TRADEPULSE_ALLOW_DEV_DEFAULTS` | 仅本地开发设为 `1` 时允许回落到仓库内的开发密钥 |
| `TRADEPULSE_JWT_ACCESS_TTL` / `_REFRESH_TTL` | 可选，Spring DurationStyle：无单位按毫秒（`60000`=60s），支持 `15m`、`30d`、`PT15M`、`1500ms`；默认 15m/30d，亚秒值合法 |
| `TRADEPULSE_CORS_ALLOWED_ORIGINS` | 逗号分隔，默认 `http://localhost:5173,http://127.0.0.1:5173` |
| `TRADEPULSE_STARTUP_SCHEMA_CHECK` | 配置数据库时默认启用；未迁移到 V28 时拒绝启动。设为 `0` 可关闭 |
| `TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET`（兼容 `TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET`） | 采集器写行情入口的 HMAC 密钥；新变量为空时回落到旧变量，二者均空时入口一律 401 |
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
docker compose --profile migrate run --rm db-migrate migrate
docker compose --profile migrate run --rm db-migrate validate
TRADEPULSE_JWT_SECRET='<32+ byte secret>' \
  docker compose --profile python-api up -d --build public-api
```

空库上先执行 `validate` 会因存在待应用迁移而失败，属于预期；先 `migrate` 再 `validate`。候选服务不再内置开发密钥：未提供 `TRADEPULSE_JWT_SECRET` 时会启动失败；仅本地可显式 `TRADEPULSE_ALLOW_DEV_DEFAULTS=1`。默认 `docker compose up -d` 不受影响。

Compose 中 `db-migrate` 与 `public-api` **共用** `TRADEPULSE_JDBC_URL`（默认本地 `jdbc:postgresql://postgres:5432/tradepulse`）以及 `TRADEPULSE_DB_USER` / `TRADEPULSE_DB_PASSWORD`；四个 worker 共用 `TRADEPULSE_WORKER_DSN`（默认同一本地库）。自定义数据库时需同时设置两者；若 JDBC 与 worker DSN 指向不同库，公共 API 启动时拒绝，避免“API 入队、worker 消费另一套库”。旧变量 `TRADEPULSE_PUBLIC_API_DSN` 与 Spring 连接冲突时同样拒绝启动。Compose 不再透传旧变量。

```bash
TRADEPULSE_JDBC_URL='jdbc:postgresql://db.example:5432/tradepulse' \
TRADEPULSE_DB_USER='tradepulse' TRADEPULSE_DB_PASSWORD='<secret>' \
TRADEPULSE_WORKER_DSN='postgresql://tradepulse:<secret>@db.example:5432/tradepulse' \
  docker compose --profile migrate run --rm db-migrate migrate
```

`db-migrate` 依赖一次性 `db-config-check`（与 API 同镜像构建），后者在迁移前拒绝旧 DSN/JDBC/worker 目标冲突；API 启动时还会做实际连接校验。`db-migrate` 使用 `flyway/flyway:12.4.0`（与当前 Maven 解析到的 `flyway-core` 版本一致），只读挂载 `tradepulse-bootstrap/src/main/resources/db/migration`。公共进程启动时**不会**自动迁移；`TRADEPULSE_STARTUP_SCHEMA_CHECK=1` 时，未完成 V28 会启动失败，Compose healthcheck 也保持不健康。镜像已安装 `libpq5` 供 psycopg 使用。

systemd：`deploy/tradepulse-public-api.service`，强制读取 `/etc/tradepulse/tradepulse.env`（缺失即失败），并设置 `TRADEPULSE_STARTUP_SCHEMA_CHECK=1`。两个入口单元互设 `Conflicts=`；Python 入口额外 `After=tradepulse-bootstrap.service`，保证迁移方向先停 Java 再占用 8080。反向由运维显式 `systemctl start` 完成，不设置互指 `After` 以免形成排序环。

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
python -m pytest -q tests/compat      # Java 清单与覆盖清单对照（当前 30/100，70 项在 backlog.json）
TRADEPULSE_TEST_PG_DSN=postgresql://tradepulse:tradepulse@localhost:5432/tradepulse_test \
  python -m pytest -q -m integration tests/test_public_api_pg.py
```

数据库集成测试**只**读取 `TRADEPULSE_TEST_PG_DSN`；守卫会归一化连接别名（默认端口、localhost/127.0.0.1）、要求当前角色拥有该库，并持有会话级 advisory lock 以拒绝并行测试运行。请指向可丢弃且已迁移 V1–V28 的库。

## 分类可见性（与 Java 基线一致）

- 分类列表与分类成员查询：SYSTEM 分类对所有用户可见；USER 分类仅本人可见，他人分类按不存在处理（404）。
- 标的详情与标的列表的 `categoryId` 筛选沿用 Java `InstrumentService` 行为：**不按所属用户过滤**分类绑定，因此知道他人 USER 分类 ID 时仍能看到该分类下的标的及详情中的分类摘要。
- 该差异已由双用户测试固化；若后续产品要求列表/详情也隐藏他人分类，需要同时修改 Java 与 Python 并单列验收，不在迁移轮次内改变基线语义。

## 回切（步骤，尚未在当前环境演练）

当前机器已具备 JDK 25、PostgreSQL 16 与仓库 JAR；已实测空库 Flyway V1–V28、同库重跑零迁移、Java/Python 同库读写与注册/登录/刷新互通。以下切换步骤仍需在独占 8080 的隔离环境演练：

1. 停止 `tradepulse-public-api.service`（或 `docker compose --profile python-api stop public-api`）。
2. 启动原 `tradepulse-bootstrap.service`，数据库与 Flyway 历史保持不变，无需降库。
3. 预期 Python 写入的 `users` / `refresh_sessions` 可被 Java 读取（邮箱唯一键、`token_version`、刷新令牌哈希格式一致），需实测确认。
4. 预期旧 Java 访问令牌与 Python 未失效刷新令牌可继续使用，需实测确认。

## 已知限制

- 除鉴权外，其余业务端点在迁移完成前不应切流；`/api/v1` 未知路径返回 404，而不是 Java 的具体业务响应。
- 鉴权写入已改为“用例提交成功后才发 2xx”，但真实 PG 的提交失败与并发语义仍需在隔离库验证。
- 未配置数据库时进程仍可启动，`/actuator/health` 返回 503；鉴权请求返回 500 并记录日志。
- Java/Python 全量 HTTP 差分、8080 同库停启切换与回切、Docker PG17 运行时迁移未执行；`flyway/flyway:12.4.0` 镜像在本机无法拉取，容器迁移未复跑。