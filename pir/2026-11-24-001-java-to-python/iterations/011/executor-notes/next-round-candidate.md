> 说明：这是 zcode 主会话在执行第 11 轮时起草的下一轮派工，未经代理 A 采纳。它不占用派工路径，`state.yaml` 也没有指向它。是否采用、如何修改由代理 A 决定。其中的现状描述在 2026-11-26 对照过代码。

# 下一轮主题建议（执行方草案，不是派工）

你是 TradePulse 任务 `2026-11-24-001-java-to-python` 第 12 轮的实施者 B。任务根为当前 TradePulse 仓库，沿用相对批次 `pir/2026-11-24-001-java-to-python/`。

- 派工类型：计划内交付。本轮关闭此前评审遗留的缺陷，并按第 11 轮评审的建议加固复跑入口。
- 来源评审：`iterations/011/review-report.md`（第 11 轮，ROUND_ACCEPTED）。遗留缺陷最早记录在 `iterations/007/review-report.md`，本轮开始前已逐项对照当前代码确认仍未修复。

原目标不变：由 Python 接管公共 8080，维持 PostgreSQL、已有用户、Web、采集器、MCP 和独立 worker 的兼容，并演练回切。当前 HTTP 覆盖 30/100，七项发版验收均未完整通过。本轮不增加 HTTP 映射。

### 目标

本轮结束时满足以下五项，每项都有可复跑的证据：

1. Compose 迁移前的目标检查比较的是三个目标的真实连接，配置与实际目标不一致时在 Flyway 写入前失败。
2. 测试隔离守卫只创建、只清理本次运行的对象。
3. 自定义指标和回测的 UUID 路径绑定与 Java 一致。
4. 双注销并发用例在受控交错下断言确定值。
5. 复跑入口的权限、停库判定和清理完成判定按第 11 轮评审的建议收紧，原有验证全部保持。

### 已核验背景与当前状态

- **迁移目标检查**（第 7 轮 P1）。`runtime/python/tradepulse_runtime/public_api/db_guard.py` 的 `main()` 只调用 `Settings.from_env` 解析配置，随后打印 `database targets are consistent` 并返回 0；它不连接数据库，也不比较 JDBC、API、worker 三者。`docker-compose.yml` 中 `db-config-check` 运行该模块，`db-migrate`（`flyway/flyway:12.4.0`）依赖它成功结束，`public-api` 与各 worker 通过 `TRADEPULSE_JDBC_URL`、`TRADEPULSE_PUBLIC_API_DSN`、`TRADEPULSE_WORKER_DSN` 取得各自的目标。第 7 轮评审在临时库上让 JDBC 指向另一 schema，检查退出 0，Flyway 随后在该 schema 写入了 28 项迁移（`iterations/007/evidence/reviewer-pg16.txt`）。`config.py` 已有 `verify_worker_database_target`（约第 296 行）在 API 启动时比较 API 与 worker 的连接级目标，可复用其做法。
- **测试隔离守卫**（第 7 轮 P1）。`runtime/python/tests/pg_isolation.py` 的 `DisposableDatabaseGuard` 对固定名称的 `pir_test_guard` 表执行 `CREATE TABLE IF NOT EXISTS`、`DELETE`、`INSERT`；进入失败的分支（包括没有取得锁的第二个调用）执行 `DROP TABLE IF EXISTS pir_test_guard`；正常退出只解锁和关闭，标记表留在库中。`tests/test_pg_isolation.py` 现有三个用例都不连接数据库。
- **UUID 路径绑定**（第 7 轮 P2）。Java 自定义指标控制器用 `@PathVariable UUID publicId`，回测控制器用 `@PathVariable String publicId`，服务层 `UUID.fromString(raw.trim())`（`BacktestService.java` 约第 378 行）。Python 的 `spring_binding.parse_spring_uuid_param` 去掉全部空白，`backtest_service._parse_public_id` 用 `str.strip()`。第 7 轮记录的差异：指标路径 `0-1%200000-0-0-1` 在 Spring 返回 400、Python 返回 200；回测路径 `%C2%A00-10000-0-0-1%C2%A0` 同样是 Java 400、Python 200。Java 样本见 `iterations/007/evidence/java-indicator-uuid-probe.txt`。
- **双注销并发**（第 7 轮 P2）。`tests/test_public_api_pg.py` 的 `test_concurrent_logout_all_leaves_no_active_sessions` 把屏障设在发请求之前，结果接受 `[204, 204]` 或 `[204, 401]`。Python 实现先锁用户行再原子递增版本；Java `AuthService.logoutAll` 是 `@Transactional`，读取用户后 `revokeAllAndBumpVersion`，没有行锁，用户实体也没有 `@Version`。
- **复跑入口**（第 11 轮评审四条建议）。`iterations/009/evidence/run_ingest_suite.py`：`acquire_workspace()` 把工作目录设为 `0o777`，root 随后在其中写入 `sandbox_role.sql`；`stop_cluster()` 只在 `pg_ctl stop` 返回 0 时视为确认，而集群已经停止时 `stop` 返回 1、`status` 返回 3；最终删除用 `rmtree(ignore_errors=True)`，`cleanup done` 不回查目录和端口。`tests/test_pir11_suite_cleanup.py` 用 `parents[3]` 硬编码导入该脚本。
- 第 11 轮已交付并经独立评审通过的部分不要改动语义：一次 ingest 单参考时刻的收盘校验、历史纳秒样本、四组重发、实时未收盘双端 400、独立 runner 的单信号与回滚断言。

### 规划来源

- 来源：PIR 自行规划，未提供 ACP。
- 原方案 `plan.md`，首轮派工 `implementation-prompt.md`。

### 工作区与基线

- 根目录：你当前会话的任务目录（`.`）
- 任务 ID 和相对批次路径（复用现有批次）：`2026-11-24-001-java-to-python`，`pir/2026-11-24-001-java-to-python/`
- 原始基线版本：`8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支 `codex/java-to-python-migration`
- 预期当前版本：HEAD `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。第 4–11 轮改动未提交，按 `state.yaml` 的 `workspace.current_dirty_files`、Git 实际差异和各轮实施报告核对归属。接手时核对第 11 轮四个文件的 SHA-256：`crypto_ingest_service.py` `672898598bc8f5242e6a7a87d034a30fc067bc568cdee7390e988bcb5a9ad9e9`，`test_public_api_ingest.py` `0cc71fa8a279fe4735a1ecdf097e52ce94db6615876b3e217fe70e28b4b1eab7`，`test_pir11_suite_cleanup.py` `9eed46a83947013ea80407dadd64cf6b70de35759ad70368ffe6c70ed923dfad`，`run_ingest_suite.py` `f126d1c58dff05c676e680f25baf07a982cae1f1233f1dd107e1c441823f2f42`。
- 初始未提交文件及归属：原始基线干净。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 属于其他工作，不要改动。

编辑前先读取适用的项目规则（包括 `.cursor/rules/superpowers-docs.mdc`、`docs/superpowers/README.md` 及适用的 AGENTS.md）和本地批次的 `state.yaml`。核对任务 ID、相对批次、`iteration` 和 `artifacts.repair_prompt`，按该指针读取已落盘的提示词，确认与收到的内容、来源评审一致且首行是 READY 状态行。收到旧轮、错误批次或已替换的提示词时只说明当前派工。批次已送审（`READY_FOR_REVIEW`）、正在评审或已经批准（`REVIEWING`）时，返回已有报告或状态。以上情况均保留源文件、报告和状态。

计划内交付从 `READY_FOR_IMPLEMENTATION / PLANNED` 开始。同轮 `IMPLEMENTING / IMPLEMENTING` 按 `next_action` 和已保存的检查点接续。`BLOCKED` 时仅在当前有效派工明确由 B 恢复且已核实解除条件后继续；`NOT_READY` 交由 A 补全派工。动手前核对当前基线及源文件，保留已核验的前序修改。开工核验失败就停止，保留当前 phase、迭代和报告指针，仅将 status 设为 BLOCKED，填写 blocker 和 next_action。尚未开工的轮次不创建实施报告。

### 允许和排除路径

- 允许：`runtime/python/tradepulse_runtime/public_api/`，`runtime/python/tests/`，`docker-compose.yml`，`deploy/`，`docs/operations/`，`README.md`，`runtime/python/pyproject.toml`，`runtime/python/Dockerfile`，`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`（仅在隔离库证实缺权时），批次复跑入口 `pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py`，以及本批次 `pir/2026-11-24-001-java-to-python/` 下的本轮产物和 `state.yaml`。
- 排除：`tradepulse-bootstrap/src/`，所有 POM，历史迁移 SQL，`runtime/python/tradepulse_runtime/` 下 `public_api/` 以外的现有实现，`apps/web/`，`ui/`，`docs/superpowers/`，其他 PIR 批次，所有 `.env`、`*.pem`、`*.key`、kubeconfig、credentials 及其变体。
- 不提交、不推送。保留第 4–11 轮的未提交改动和既有历史报告、证据。

### 约束与本轮目标

约束：

- 原 Java、历史 SQL、8091、现有 Python worker 和 Web 作为迁移参照。Java 源码只读。
- 所有验证只用当次创建的一次性 PostgreSQL 16 实例和随机回环端口。宿主 `localhost:5432` 上的库、常驻的 8091 服务和策略 runner（PID 以实际为准）不属于本轮，不要连接或停止。
- 不接触敏感配置。证据只保留复核所需的片段，遮盖口令、令牌和 Cookie；连接串里的口令不写入报告或证据。
- 不顺手改动本轮五项之外的行为。发现其他差异时在报告中列出，不要自行扩大范围。

所需修改见下面每项的说明。

### 本轮必达结果

| 对应的批次 AC | 必达结果 | 验证入口、输入与步骤 | 预期结果 |
|---|---|---|---|
| AC-3 | **R12-1 迁移前核对真实目标。** `db_guard` 在返回 0 之前，用三个目标各自的真实连接比较数据库、业务 schema 和实例：Flyway 的 JDBC 地址与用户，公共 API 的有效 DSN（`Settings.from_env` 的结果，含旧变量与 JDBC 的优先级），worker 的 `PG_DSN`。有效 schema 取该角色连接后实际解析到的 schema（DSN 的 `options` 或 `search_path`、JDBC 的 `currentSchema`、角色级或库级 `search_path`、默认 `public`）。目标不同、连接失败或无法判断时返回非 0，输出指出哪两个目标不一致（只写主机、端口、库名、schema 和变量名）。角色可以不同，只要有效库和 schema 一致。保留现有的纯配置拒绝（只有旧变量或只有 JDBC 时退出 2）和「不同角色但目标一致时退出 0」。 | 一次性 PG16 实例。用 `docker compose --profile migrate --profile python-api --profile workers config --format json` 渲染 `db-config-check`、`db-migrate`、`public-api` 和各 worker 的环境，在宿主上以等价环境变量运行 `runtime/python/.venv/bin/python -m tradepulse_runtime.public_api.db_guard`（工作目录按现有部署测试的做法）。依次做：(a) 一致配置；(b) JDBC 指向另一 schema（`?currentSchema=<其他>` 或等价参数），API 与 worker 指向 `public`，检查之后以「检查通过才执行」的等价顺序尝试迁移；(c) API 旧变量与 JDBC 指向不同库；(d) 某个角色带 `ALTER ROLE … SET search_path` 使其有效 schema 与其他目标不同；(e) 回到一致配置后真正执行迁移。迁移入口用本机可用的 Flyway（Spring Boot jar 启动迁移，或本地 Maven 仓库中的 Flyway 12.4.0），报告中写明用的是哪个。 | (a) 退出 0。(b) 非 0，诊断指出 JDBC 与 API/worker 的 schema 不同；迁移命令没有执行，另一 schema 中没有 `flyway_schema_history`。(c)(d) 非 0，诊断指出不一致的目标。(e) 退出 0 且迁移后 `public` 有 28 条成功记录。`tests/test_public_api_deploy.py` 现有用例保持通过。 |
| AC-3 | **R12-2 测试隔离守卫只清理本次创建的对象。** `DisposableDatabaseGuard` 只在取得锁之后创建本次独有的标记对象（名称带随机后缀，或能验证归属的令牌），创建成功才登记。所有退出路径只删除本次登记的对象并确认已删除。没有取得锁或检查失败时不执行任何 DDL，包括 `DROP`。不是本次创建的对象保持不动。 | 一次性 PG16 上创建库名含 `test` 的库，以其所有者连接。新增带库用例放在 `tests/test_pg_isolation.py`，未设 `TRADEPULSE_TEST_PG_DSN` 时跳过。分别验证：(a) 正常退出；(b) 第一个调用持锁期间第二个进入，随后第一个退出；(c) 预先放置一个同名的固定名称对象（若设计改用随机名称，用等价检查证明守卫不会触碰非本次创建的对象，并在报告中说明）。 | (a) 退出后库中没有标记对象。(b) 第二个调用被拒绝，第一个调用的对象和数据没有被改变；第一个退出后其对象已清理。(c) 该对象在进入失败和正常退出之后都还在。一次性库上 `tests/test_public_api_pg.py` 的 18 个用例全部通过；库名、所有者和「不得等于 `PG_DSN`」的检查保持。 |
| AC-1 | **R12-3 UUID 路径绑定与 Java 一致。** 自定义指标路由按 Spring 对 `@PathVariable UUID` 的实际转换处理，回测路由按 `String.trim()` 加 JDK 解析处理。解析失败时的状态码和错误体与 Java 相同。 | Java 样本用项目版本 Spring 的 MockMvc 夹具或运行中的 jar 产生，Python 用实际路由。样本至少覆盖：标准形式、短写 `0-10000-0-0-1`、两端 ASCII 空格、内部空格 `0-1%200000-0-0-1`、两端不换行空格 `%C2%A00-10000-0-0-1%C2%A0`、花括号形式、32 位十六进制、多一组 `-0`。 | 每个样本在两端的状态码相同，成功样本的响应体相同。第 7 轮记录的两个差异（指标内部空格、回测两端不换行空格）在 Python 变为与 Java 相同的 400。合法短写和两端 ASCII 空格按 Java 的结果保留。回归：越权访问的状态、状态筛选、排序和字段不变；策略路由（Java 服务层直接 `UUID.fromString`）与 Java 保持一致，除非用样本证明存在差异并在报告中列出。Java 样本的脱敏输出存入 `iterations/012/evidence/`。 |
| AC-2 | **R12-4 受控交错下的双注销。** `test_concurrent_logout_all_leaves_no_active_sessions` 在可观察的边界控制交错，使两个请求都已完成鉴权、都没有提交，然后才竞争数据库锁，并断言确定值。保留 `test_logout_all_after_first_commit_rejects_the_stale_token`。 | 一次性 PG16 上运行 `tests/test_public_api_pg.py`；受控用例连续重复 20 次。 | 两个响应都是 204，活跃会话为 0，`token_version` 的增量等于成功的请求数；20 次结果一致。报告写出与 Java `AuthService.logoutAll` 的对照：在该交错下 Java 同样是两个 204，而版本号可能只增加 1 或 2。如果你认为 Python 与 Java 的差异需要处理，在报告中列出，不要放宽测试断言。 |
| AC-3、AC-4、AC-5 | **R12-5 复跑入口加固。** `run_ingest_suite.py`：(a) 工作区根目录对其他账户不可写，postgres 只获得穿越、进入 `pgdata`/`sock` 和写日志所需的权限（日志放在归 postgres 所有的子目录）；root 在工作区写入的文件以独占方式创建，不跟随已有的符号链接。(b) `stop_cluster` 先查 `pg_ctl status`，不在运行即视为已停止；只有仍在运行且停不下来才判为未确认。(c) 清理完成前核对每个登记路径已不存在、登记端口没有监听；有残留时返回非 0 并列出残留项，不再记录 `cleanup done`。(d) 清理分支单测在脚本缺失时整文件跳过而不是收集报错；保留四个分支用例，补「集群已经停止」和「删除后仍有残留」两个分支。 | 单测：`runtime/python` 下 `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pir11_suite_cleanup.py`（文件改名时用新名称）。完整入口两次：仓库根 `PIR_EVIDENCE_ROOT=<批次>/iterations/012/evidence runtime/python/.venv/bin/python pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py`，第二次加 `PIR10_FAIL_BEFORE_ROLE=1`。 | 单测全部通过。两次运行分别退出 0 和 1，各自的 6 个端口与临时目录清理完毕，`/tmp` 没有本次工作目录残留。摘要记录工作区根目录的实际权限，不含组或其他写位。第 11 轮的收盘校验、历史三样本、四组重发、实时未收盘双端 400、独立 runner 单信号与回滚断言全部保持。 |

受影响的回归：

- `runtime/python` 下 `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_public_api_deploy.py tests/test_pg_isolation.py tests/test_public_api_custom_indicators.py tests/test_public_api_backtests.py tests/test_public_api_ingest.py tests/compat`，以及本轮新增或改名的测试。
- 一次性 PG16 上带 `TRADEPULSE_TEST_PG_DSN` 的全量：`.venv/bin/python -B -m pytest -q -ra --tb=line -p no:cacheprovider`。基线是第 11 轮评审记录的 401 通过、2 跳过、1 项既有失败（`tests/test_live_okx.py::test_parse_okx_spot_symbol_keeps_hyphen`），本轮只应因新增用例而增加通过数。
- 运行环境参考：本机有 JDK 25、PG16 工具、`pg_virtualenv`、原 Java JAR 和项目虚拟环境；Docker 本地没有镜像，registry 不可达，Compose 只做 `config` 渲染。

### 其余批次待办及对应的批次 AC

- AC-1：其余 70 个 HTTP 映射。行情 13（K 线查询、内置指标、重算任务 4 项、A 股趋势与同步、CSV 导入、旧 Binance Futures 两项、加密同步与检查点），自定义指标 8，策略 6，订阅 5，Book 7，回测 4，PAPER 10，交易所连接 5，Agent 12。另含 React 客户端流程。
- AC-2：交易所与 Agent 的历史密文互通。
- AC-3：四类事务通知的完整证据，历史升级样本，Compose 与 systemd 的实际启动。
- AC-4：K 线查询、聚合、内置指标、重算的幂等、互斥、心跳、取消、过期回收和进程重启。
- AC-5：策略、回测、PAPER 与 Book 的完整闭环。
- AC-6：WS 原始帧、聊天 SSE、MCP 两种传输。
- AC-7：隔离环境的 8080 接管与回切。

### 本轮自验与送审

只有通过上述全部开工核验后，B 才设置 `IMPLEMENTING / IMPLEMENTING`。逐项执行指定验收。可修复项在同一轮继续实施并复验。`PARTIAL`、有修改的 `BLOCKED` 检查点及交接时，在本轮报告记录未提交文件的相对路径、SHA-256 或 DELETED、归属及证据，刷新 workspace.current_revision 和 workspace.current_dirty_files。仅余外部阻塞时记 IMPLEMENTING / BLOCKED、原因及恢复动作。全部本轮必达项有 PASS 证据后写 COMPLETED，并更新为 READY_FOR_REVIEW / IMPLEMENTING。送审后由 A 或另一位独立评审者核验。只更新本轮 `phase`、`status`、`next_action`、`blocker`、`workspace.current_revision`、`workspace.current_dirty_files` 和报告指针；`history`、`iteration` 与评审结论由 A 写入。

### 报告要求

按下方骨架将本轮实施报告保存到 `pir/2026-11-24-001-java-to-python/iterations/012/implementation-report.md`，更新 `state.yaml`。保留可复核的最小证据，写入报告及 `iterations/012/evidence/` 前遮盖凭据和个人敏感信息。明确区分 PASS、FAIL、SKIPPED、ENV_BLOCKED，列出没有运行的测试，不要声称运行过实际没有运行的检查。

```markdown
# 实施报告

## 状态
COMPLETED | PARTIAL | BLOCKED

## 摘要

## 工作区与基线
- 任务 ID 和相对批次路径：
- 本地任务根目录：
- 提示词基线版本：
- 当前版本：
- 已有未提交文件：
- 本任务负责的修改文件：
- 生成的 PIR 文档：

## 修改文件
| 相对路径 | 修改归属及内容 | 未提交文件 SHA-256 或 DELETED |
|---|---|---|
| `<path>` | | |

## 关键决策
-

## 本轮必达结果自验
| 本轮必达项 / 批次 AC | 验证入口、输入与命令 | 预期与实测结果 | 判定 | 证据位置 |
|---|---|---|---|---|
| | | | PASS / FAIL / SKIPPED / ENV_BLOCKED | |

补充受影响项的复验结果和外部阻塞的恢复条件。可选检查单独标明，说明其与本轮验收标准的关系。报告与附件中的证据均应脱敏。

## 相对于提示词的偏离
- 无，或逐项描述偏离及其原因。

## 未解决问题与风险
-

## 建议评审重点
-
```
