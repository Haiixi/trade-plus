# 第 2 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**（R2、R4、R6、R8、R9 已修复；R3、R5、R7 代码完成、真实库/容器验证 ENV_BLOCKED；R1 仍缺 93 个端点与实时协议） |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 2 |
| 相对批次 | `pir/2026-11-24-001-java-to-python/` |
| 本地根 | `C:/Users/13673/Documents/WorkSpace/dilco/haiixi/trade-pulse` |
| 分支 / SHA | `codex/java-to-python-migration` / `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`（未提交） |
| 输入 | 第 1 轮未提交实现与测试（保留未重置）、`review-report.md` R1–R9、`iterations/002/repair-prompt.md` |
| 校验 | `git diff --check` 退出 0；Java 源码、POM、V1–V28 无差异（`evidence/git-checks.txt`） |

## 2. 本轮改动

### 事务与并发（R2/R3/R4）

- `router_auth.py`：移除 request-scope 的 yield 依赖；每个用例在 `run_in_threadpool` 中打开 store、完成业务并**提交后才返回**，再构造 2xx。提交失败只产生 500，不泄露令牌。同步 psycopg/bcrypt 全部离开事件循环。
- `store.py`：新增 `find_user_by_id_for_update`、`find_refresh_by_hash_for_update`（`SELECT … FOR UPDATE`）、`update_password`（只更新密码列）、`bump_token_version`（`token_version + 1 … RETURNING`）；统一“用户行 → 刷新会话行”锁序；邮箱唯一约束 `users_email_key` 映射为 `DuplicateEmail`；新增 `schema_ready()`（检查 `flyway_schema_history` ≥ V28，缺失表用 `to_regclass` 避免事务失败）。
- `auth_service.py`：刷新先锁用户、再在锁内重读并消费会话，保证唯一后继；登出/全端退出/改密先锁用户；全端退出与改密改用字段级更新，不再用旧快照回写 `password_hash`；`DuplicateEmail` → 409 `EMAIL_TAKEN`。
- `security.py`：新口令编码对 >72 个 UTF-8 字节抛错（Spring Security 7.1 `encode` 行为），历史哈希校验截断到 72 字节（`matches` 行为）。

### 启动、配置与隔离（R5–R9）

- `config.py`：数据库优先级 `TRADEPULSE_PUBLIC_API_DSN` → `SPRING_DATASOURCE_*` → `DATABASE_URL` → `PG_DSN`；缺少 `TRADEPULSE_JWT_SECRET` 时启动失败，开发默认值需显式 `TRADEPULSE_ALLOW_DEV_DEFAULTS=1`；支持 `TRADEPULSE_JWT_ACCESS_TTL`/`_REFRESH_TTL`（`15m`、`30d`、`900s`）；配置数据库时默认启用启动 schema 检查。
- `main.py` / `router_health.py`：lifespan 在未迁移 V28 时拒绝启动；health 同时检查连接与 schema，未就绪返回 503。
- `docker-compose.yml`：`public-api` 改为 `python-api` profile（默认 `up -d` 仍为 Java 流程），设置 `TRADEPULSE_STARTUP_SCHEMA_CHECK=true`，新增 healthcheck；`db-migrate` 保持 `migrate` profile。
- `Dockerfile`：安装 `libpq5`，避免 slim 镜像缺少 psycopg 运行时依赖。
- `deploy/tradepulse-public-api.service`：`EnvironmentFile` 改为必需，显式开启 schema 检查；四个 worker 单元的 `After=` 同时引用 Java 与 Python 入口。
- `tests/test_public_api_pg.py`：改用 `TRADEPULSE_TEST_PG_DSN`，不再因共享 `PG_DSN` 写真实库；清理种子登录与测试用户/会话；新增注册可见性、并发刷新唯一后继、并发注册 409 用例（无库时跳过）。
- `tests/compat/test_contract_coverage.py`：Java 100 项清单与 Python OpenAPI 的可执行对照，明确断言当前 7 项已实现、93 项缺失（89 `/api/v1` + 4 `/internal/v1`）。
- 文档：修正剩余接口数量、候选入口/默认入口、密钥要求、DSN 优先级、迁移就绪、PG 测试隔离；回切步骤标记为**尚未演练**。

## 3. R1–R9 对照

| 编号 | 结果 | 证据 |
| --- | --- | --- |
| R1 补 93 个方法/WS/SSE/MCP | **FAIL（未完成）** | 已新增可执行契约对照（7/100，缺 93）；功能实现未开始，留待后续轮次。`iterations/002/evidence/pytest-public-api.txt` |
| R2 提交后才发 2xx | **PASS（内存与事件序）** | `test_commit_happens_before_success_response`（commit < `http.response.start`）、`test_commit_failure_returns_only_a_failure_response_and_rolls_back`；真实 PG 提交失败与独立连接可见性在 PG 用例中，**SKIPPED**（无库） |
| R3 原子刷新/锁序/字段更新 | **PARTIAL** | 代码已按用户行锁 + 会话行锁重写，字段级更新；单机顺序用例通过；并发唯一后继、改密/登出并发需 PG，**SKIPPED** |
| R4 同步操作移出事件循环；72 字节语义 | **PASS（单机）** | `test_slow_login_does_not_block_health`（1.5s 慢登录期间 health <1s）、72/多字节边界测试、73 字节注册 500 |
| R5 默认入口/迁移就绪/镜像依赖 | **PARTIAL** | profile、healthcheck、schema 检查、libpq、worker 顺序已改；`docker compose config`/镜像构建**ENV_BLOCKED**（无 Docker），`evidence/compose-check.txt` |
| R6 PG 测试隔离 | **PASS（代码）** | 仅读 `TRADEPULSE_TEST_PG_DSN`，清理种子/测试会话；缺配置时 4 个用例跳过，全量不触碰真实库 |
| R7 systemd/worker/文档 | **PARTIAL** | 单元互斥、必需 env、worker `After`、数量与回切状态已改；Java 密钥字节/TTL 双向互认与回切演练**ENV_BLOCKED** |
| R8 密钥缺失启动失败 | **PASS** | 实测 import 即抛 `ConfigError`（`iterations/002/evidence/smoke-8089.txt`）；配置缺失时单元测试覆盖 |
| R9 邮箱唯一冲突 409 | **PASS（单机）** | store 映射 `users_email_key` → `DuplicateEmail` → 409；并发注册 PG 用例 **SKIPPED** |

## 4. 验收对照

| AC | 结果 | 说明 |
| --- | --- | --- |
| AC-1 HTTP/Web | FAIL | 7/100 实现；契约对照可执行；Java 差分与 React 流程 ENV_BLOCKED |
| AC-2 身份/密文 | PARTIAL | bcrypt/JWT/刷新/版本/禁用/改密单机通过；真实 Nimbus 双向、AES-GCM 同库互操作 UNVERIFIED |
| AC-3 数据库/worker | FAIL | 迁移模板与 schema 就绪存在；Flyway、空库/旧库、角色与通知未验证 |
| AC-4 行情/重算 | FAIL | 未实现 |
| AC-5 交易/计算 | FAIL | 未实现 |
| AC-6 WS/SSE/MCP | FAIL | 未实现 |
| AC-7 启动/回切 | FAIL | 默认端口回归已修复；8080 独立运行与回切未演练 |

## 5. 测试与环境

- 专项：`python -m pytest -q tests/test_public_api_auth.py tests/test_public_api_security.py tests/test_public_api_health.py tests/test_public_api_config.py tests/test_public_api_transactions.py tests/compat` → **49 passed**，退出 0（`iterations/002/evidence/pytest-public-api.txt`）。
- 全量：清空 `PG_DSN`/`TRADEPULSE_TEST_PG_DSN` 后 **292 passed, 6 skipped, 2 failed**，退出 1；两个失败仍为既有 OKX 文案与 Windows 符号链接权限问题（`iterations/002/evidence/pytest-full.txt`，首轮基线对照见 `evidence/baseline-test-failures.txt`）。
- 进程冒烟：缺密钥启动失败；`TRADEPULSE_ALLOW_DEV_DEFAULTS=1` 时 health 503（无库）、info 200、未鉴权 `/auth/me` 401、73 字节口令注册 500（`iterations/002/evidence/smoke-8089.txt`）。
- 环境限制：仅 JDK 21、无 Docker、无本地 PostgreSQL；因此 PG 并发/事务、Flyway、镜像构建、Java 差分、回切均保持未验证。

## 6. 剩余风险与建议

- 并发正确性依赖 PostgreSQL 行锁语义，尚无真实库证据；恢复环境后优先执行 `TRADEPULSE_TEST_PG_DSN=… pytest -m integration tests/test_public_api_pg.py`。
- `schema_ready` 只读取 Flyway 历史最高版本；若未来出现分支版本号需再收紧。
- 中间件与用例各建一次连接；行情/WS 迁移前应引入连接池。
- 下一轮边界：继续方案第 3 步（行情查询、分类、自选、同步、ingest、重算、WS），同步扩充 `tests/compat` 的已实现集合并取得 Java 样本。