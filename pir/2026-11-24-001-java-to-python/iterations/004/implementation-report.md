# 第 4 轮实施报告 — 2026-11-24-001-java-to-python

## 1. 状态与基线

| 项目 | 值 |
| --- | --- |
| 状态 | **PARTIAL**：评审 F2/F3/F5/F6/F7 已修复并取证；F4 模板与真实 Flyway 已核验；F8 关闭真实 PG 并发、延期 COMMIT 失败、全端注销并发缺口；业务覆盖 9/100 → **15/100**，仍余 81 个 `/api/v1` + 4 个 `/internal/v1`，实时协议与整栈回切未交付 |
| 任务 / 轮次 | `2026-11-24-001-java-to-python`，iteration 4 |
| 批次 | `pir/2026-11-24-001-java-to-python/`（输入：第 3 轮评审、`iterations/004/repair-prompt.md`） |
| 根 / 分支 | `.` / `codex/java-to-python-migration` |
| 版本 | 基线 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`；本轮开始时 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba` |
| 基线说明 | 提示词预期前三轮为未提交修改。实际前三轮产物已由用户以 `5b55a52` 提交；`git diff --name-status 8e84954..HEAD` 与提示词所列文件集合逐项一致（另有本批次 PIR 文件），无额外源码或归属不明文件。工作树在本轮开始时干净；`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 为任务开始时已有的未跟踪项，未改动。 |
| 校验 | `git diff --check` 退出 0；Java 源码、POM、V1–V28 SQL、Web 相对基线无差异（`evidence/git-checks.txt`） |

## 2. 本轮改动

### 2.1 F2 金额精度（P1）

- `money_text` 不再使用 `Decimal.normalize()`（会按 28 位上下文精度四舍五入），改为按 `format(...,'f')` 仅删除小数尾零，等价 `BigDecimal.stripTrailingZeros().toPlainString()`。
- `change_pct` 在 `localcontext(prec=100)` 中完成减/乘/除，最后 `quantize(0.0001, ROUND_HALF_UP)`，覆盖完整 `NUMERIC(36,18)` 范围。
- 复现样本 `123456789012345678.123456789123456789` 保留全部有效数字；`open=1E-18, close=999999999999999999.999999999999999999` 返回 `changePct=99999999999999999999999999999999999800`，不再 500。
- 真实 PG 读路径复验相同数值（`evidence/smoke-real-db-reads.txt`）。

### 2.2 F3 pgJDBC TLS（P1）

- `?ssl`、`?ssl=`（空值）按 pgJDBC 语义映射为 `sslmode=verify-full`；仅大小写不敏感的 `true` 为真，其余为 `prefer`；显式 `sslmode` 继续优先且不透传 `ssl`。
- 单测覆盖裸 `ssl`、`ssl=`、`ssl=true/TRUE`、`ssl=yes`、`ssl&sslmode=require`。

### 2.3 F6 亚秒 Duration（P2）

- Spring Duration 解析保留亚秒：`1500ms`=1.5s、`500ms`=0.5s、`PT0.25S`；仍拒绝 0/负值。
- refresh 会话 `expires_at` 使用完整 `timedelta`；令牌响应 `expiresIn` 按 Java `Duration.toSeconds()` 截断为整秒；访问令牌 `exp` 先加完整 Duration 再序列化为整秒。
- 复跑 Java/Python 互操作夹具：普通/带空格密钥双向 JWT/AES 全通过；`60000` 两侧 60、`PT15M` 两侧 900，退出 0（`evidence/review-java-interop-rerun.txt`）。

### 2.4 F5 就绪表清单（P1）

- `REQUIRED_TABLES` 补入 `backtest_equity_points`，现覆盖 V1–V28 的全部 33 张业务表。
- 真实 PG 验证：完整 V28 库 `schema_ready=True`；克隆库删除该表后 `schema_ready=False`（`evidence/schema-readiness.txt`）。

### 2.5 F7 分页绑定（P2）

- 缺省或空串 `page=`/`size=` 使用 Spring `defaultValue`；按 Java `Integer.parseInt` 仅接受 ASCII 数字与可选符号，拒绝空白、`1.5`、`1_0`、Unicode 数字；超出 32 位范围在 SQL 前返回 400；合法下界仍按 Java 夹取。

### 2.6 F4 数据与部署（P1）

- Compose 的 `db-migrate`（`FLYWAY_URL`）与 `public-api`（`SPRING_DATASOURCE_URL`）共用 `TRADEPULSE_JDBC_URL`，账号共用 `TRADEPULSE_DB_USER/_PASSWORD`；移除迁移不可见的 `TRADEPULSE_PUBLIC_API_DSN` 透传，避免“迁移一个库、服务另一个库”。
- 自定义 JDBC 下 `docker compose config` 显示两处解析为同一 URL/账号，退出 0（`evidence/compose-config.txt`）。
- 两个 8080 systemd 入口除互设 `Conflicts=` 外互指 `After=`，启动任一入口会先停对端再绑定端口；`systemd-analyze verify` 退出 0（`evidence/systemd-verify.txt`）。

### 2.7 F8 并发与隔离证据（P1/P2）

- 集成测试新增隔离库守卫：`TRADEPULSE_TEST_PG_DSN` 不得等于 `PG_DSN`，且 `current_database()` 必须含 `test/pir/tmp/disposable/sandbox` 之一；否则测试报错而非写入。
- 慢登录用例改为 `threading.Event` 确定性交错：确认登录停在鉴权内部后发起 health，并断言 health 返回时登录仍未完成。
- 使用 PG 可延期约束触发器制造**真实 COMMIT 阶段失败**：注册返回 500、无令牌、`users`/`refresh_sessions` 均无残留。
- 新增真实 PG 双 `logout-all` 并发：两个 204、活动会话清零、旧访问令牌因 `TOKEN_VERSION_MISMATCH` 失效。

### 2.8 F1 业务推进（+6 个 Java 映射）

- `GET /api/v1/marketdata/categories`、`/categories/{categoryId}/instruments`：SYSTEM + 本人 USER 可见性、系统段在前、成员计数、分类内分页标的。
- `GET /api/v1/watchlists/groups`、`/groups/{groupId}/items`：默认分组幂等创建、本人分组排序、成员行情投影（缺失标的字段为 null、金额精度与 Java 一致）。
- `GET /api/v1/strategies`、`/strategies/{publicId}`：本人策略、最新版本摘要/详情、执行配置 JSON 解析、订阅摘要；他人访问 403、非法/不存在 404。
- `tests/compat/backlog.json` 同步删除 6 项；契约检查输出 **15/100，85 剩余（api_v1=81, internal_v1=4）**。

## 3. 验证

所有命令在仓库根或 `runtime/python` 执行；证据位于 `iterations/004/evidence/`。

| 命令 | 结果 | 证据 |
| --- | --- | --- |
| `env -u PG_DSN TRADEPULSE_TEST_PG_DSN=postgresql://pir_test:pir_test@127.0.0.1:5432/tradepulse_test python -m pytest -q -ra` | **329 passed, 2 skipped, 1 failed**，退出 1；失败为既有 `test_live_okx` 文案 `LIVE_SPOT_ONLY`（首轮基线已记录）；跳过为 2 个 worker PG 冒烟（`PG_DSN` 未设） | `pytest-full-with-pg.txt` |
| `... python -m pytest -q tests/test_public_api_pg.py`（真实 PG16 + 真实 Flyway V28） | **8 passed**，退出 0（含注册/刷新/并发注册/登录 vs 改密/全端注销/延期 COMMIT 失败/行情读写） | `pytest-pg-real.txt` |
| `python -m pytest -q <public_api 9 个测试文件> tests/compat` | **77 passed**，退出 0 | `pytest-public-api.txt` |
| `python -m pytest -q -s tests/compat` | **15/100**，backlog 85 | `contract-coverage.txt` |
| `python review-java-interop-708.py` | 退出 **0**；JWT/AES 双向、TTL 60/900 全部通过 | `review-java-interop-rerun.txt` |
| Java jar 首启（空库） | Flyway 应用 **V1–V28 共 28 个迁移**，health 200 | `flyway-migrate.txt` |
| Java jar 重启（同库） | `Current version: 28`，`Schema "public" is up to date`，health 200 | `flyway-validate.txt` |
| Jar 内 V1–V28 与仓库 SQL 逐文件 SHA-256 | **28/28 一致，无不匹配** | `migration-checksums.txt` |
| `schema_ready` 正/反例 | 完整库 **True**；缺 `backtest_equity_points` 的克隆库 **False** | `schema-readiness.txt` |
| Python API + 真实 V28 库 HTTP 冒烟 | health 200；注册、行情、分类、策略、自选全部 200 | `smoke-real-db.txt` |
| 真实库读路径（极值 NUMERIC/分类/策略/订阅） | 金额与 `changePct` 全精度；分类与策略字段/顺序符合 Java | `smoke-real-db-reads.txt` |
| 无库启动冒烟 | health 503；未鉴权行情/分类 401 | `smoke-8089.txt` |
| `docker compose config --quiet`；自定义 DB 解析 | 退出 0；`FLYWAY_URL` 与 `SPRING_DATASOURCE_URL` 同为自定义 URL | `compose-config.txt` |
| `systemd-analyze verify deploy/*.service` | 退出 0 | `systemd-verify.txt` |
| `git status`/`git diff --check`/排除范围差异 | 退出 0；无 Java/POM/SQL/Web 变更 | `git-checks.txt` |

环境准备：项目 `.venv` 原缺少 `bcrypt`/`PyJWT`，执行 `pip install -e ".[dev]"` 后运行测试（未改依赖声明）。真实库 `tradepulse_test` 与角色 `pir_test` 为一次性资源，测试行已清理，库保留以便复跑；缺少表的克隆库已删除。

## 4. 验收标准对照

| 标准 | 本轮判断 | 依据 |
| --- | --- | --- |
| AC-1 HTTP / Web | **FAIL** | 15/100；新增 6 个读接口有单机与真实库证据，但多数业务端点与 React 全流程未接续 |
| AC-2 身份与密文 | **PARTIAL（明显增强）** | 真实 PG 下注册/刷新轮换/并发/改密/全端注销/延期提交失败通过；JWT/AES 双向夹具退出 0；仍缺历史会话与 Java 同库切换 |
| AC-3 数据与 worker | **PARTIAL** | 空库 → V28、重跑零迁移、V1–V28 校验和、33 表就绪与缺表拒绝均已实跑；仍缺历史数据升级样本、受限角色全流程、四个提交后通知与回滚断言 |
| AC-4 行情 | **FAIL** | 标的/分类/自选读已真实联库；candles、聚合、ingest、重算与推送未实现 |
| AC-5 交易与计算 | **FAIL** | 未接续策略/PAPER/回测/Book/指标链路 |
| AC-6 实时协议 | **FAIL** | WS/SSE/MCP 未实现 |
| AC-7 独立启动与回切 | **FAIL** | 真实 Flyway 与 Python 独立启动已验证；真正的停 Java/切 8080/回切演练未执行 |

## 5. F1–F8 与既有 R1–R9 追踪

| 项 | 结果 | 说明 |
| --- | --- | --- |
| F1 | **PARTIAL** | 9 → 15/100；新增分类/自选/策略读；WS/SSE/MCP 与 85 个方法仍缺 |
| F2 | **PASS** | 极值精度与涨跌幅单机 + 真实 PG 双向验证 |
| F3 | **PASS（解析层）** | 裸/空 `ssl` 与显式 sslmode 单测；真实 TLS 握手未执行 |
| F4 | **PARTIAL** | Compose 同库绑定与 systemd 排序已模板级验证；Docker 镜像不可拉取，未跑容器迁移/双向切换 |
| F5 | **PASS** | 真实 V28 就绪 True、缺表 False |
| F6 | **PASS** | 亚秒 TTL 存储/展示与 Java 夹具复跑 |
| F7 | **PASS** | 空/缺省/格式/32 位边界与 Java 绑定对齐 |
| F8 | **PARTIAL** | 隔离守卫、确定性慢登录、真实延期 COMMIT 失败、全端注销并发已补齐；历史库升级与四个发布通知仍缺 |
| R1 | **PARTIAL** | 覆盖 15/100 |
| R2 | PASS（保留） | 提交前成功响应、失败回滚回归通过 |
| R3 | PASS（保留，真实库） | 登录锁内验密、刷新/改密/全端注销在真实 PG 并发通过 |
| R4 | PASS（保留） | 同步线程、UTF-16/UTF-8 边界、健康探针通过 |
| R5 | PARTIAL | 就绪清单修复；容器实际运行未验证 |
| R6 | PARTIAL | DSN 隔离守卫新增；真实 COMMIT 失败已覆盖 |
| R7 | PASS | 密钥/TTL/TLS/Compose 透传修复并复跑 |
| R8 | PASS | 缺密钥启动失败仍由单测覆盖 |
| R9 | PASS（真实库） | 并发注册/刷新冲突映射在真实 PG 通过 |

## 6. 未运行、未编写与缺口

- **未运行**：`mvn -pl tradepulse-bootstrap -am test`（本机 Docker 无缓存镜像且 registry 超时，Testcontainers 无法启动；本轮未改 Java，故未以编译替代）；真实证书 TLS 握手；Docker Compose 运行时迁移（`flyway/flyway:12.4.0` 镜像无法拉取）；systemd 实际停启与 8080 同库切换；WS/SSE/MCP（未实现）。
- **未编写用例**：含历史策略/订阅/订单的升级样本；四个领域事件的提交可见/回滚静默；受限角色跨表权限边界；Java/Python 全量 100 端点同库差分。
- **已编写但本轮跳过**：2 个 `test_strategy_runner_integration`（`PG_DSN` 未设）。上一轮的 6 个公共 PG 用例现已全部在真实库执行，不再跳过。
- **已知基线失败**：`test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`（`LIVE_SPOT_ONLY` 文案），与首轮一致，未在本轮修改。

## 7. 偏离、环境与遗留

- 复用 Java Flyway 的 jar 构建时间早于本轮，但其内嵌 V1–V28 与仓库 SQL 字节一致（28/28 SHA-256），因此迁移证据针对同一 SQL 集；Java 业务测试仍未执行。
- Java/Python 互操作脚本原件固定 Spring `7.0.10`，本机 m2 仅缓存 `7.0.8`。在 `evidence/review-java-interop-708.py` 中仅替换版本号后运行，逻辑未改，输出记录于同目录。
- 真实库为本地 PostgreSQL 16（Compose 目标为 17）；已在 PG16 验证，PG17 容器验证仍 ENV_BLOCKED。
- 未实现端点在鉴权后仍返回 404，不能切流；本报告不主张可切换。
- 遗留的 `.zcode/`、`runtime/python/tradepulse_runtime/quant/` 未跟踪目录为基线现场，未纳入本任务归属。

## 8. 下一步

代理 A 基于本报告与 `iterations/004/evidence/` 评审。若继续，优先级为：实时协议（WS/SSE/MCP）与剩余读接口 → 历史库升级/事件通知/角色权限 → Docker PG17 与真实 8080 停启回切演练。