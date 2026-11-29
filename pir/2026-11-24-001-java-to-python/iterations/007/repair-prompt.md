Prompt status: READY

# 第 7 轮修复提示词 · TradePulse 公共后端迁移

你是任务 `2026-11-24-001-java-to-python` 第 7 轮的实施者。规划来源 PIR，无 ACP。根目录为当前 TradePulse 仓库，批次相对路径为 `pir/2026-11-24-001-java-to-python/`。目标是在公共 8080 由 Python 接替 Spring Boot，使用现有 Web、采集器、Agent/MCP、数据库、令牌及 Python worker，并能在隔离环境完成同库单写接管和回切。

## 工作区与交接

编辑前阅读适用项目规则、原始 plan.md 与 implementation-prompt.md，以及批次内 iterations/006/ 的修复提示词、实施报告、评审报告和证据。核对 state.yaml 指向本提示词且阶段/状态为 ITERATING / CHANGES_REQUESTED、迭代为 7。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前分支 `codex/java-to-python-migration`、预期 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。前三轮已入库，下列是第 4–6 轮累积工作树相对 HEAD 的路径。本批次的报告、提示词和证据另外保留，现场未跟踪的 .zcode/、runtime/python/tradepulse_runtime/quant/ 不归本批次。如果身份、基线或意外源文件无法与交接核对，保留现场并记录 BLOCKED。

```text
M README.md
M deploy/tradepulse-bootstrap.service
M deploy/tradepulse-public-api.service
M docker-compose.yml
M docs/operations/python-public-api.md
M runtime/python/tests/compat/backlog.json
M runtime/python/tests/compat/test_contract_coverage.py
M runtime/python/tests/conftest.py
M runtime/python/tests/test_public_api_auth.py
M runtime/python/tests/test_public_api_config.py
M runtime/python/tests/test_public_api_health.py
M runtime/python/tests/test_public_api_marketdata.py
M runtime/python/tests/test_public_api_pg.py
M runtime/python/tests/test_public_api_transactions.py
M runtime/python/tradepulse_runtime/public_api/auth_service.py
M runtime/python/tradepulse_runtime/public_api/config.py
M runtime/python/tradepulse_runtime/public_api/main.py
M runtime/python/tradepulse_runtime/public_api/marketdata_service.py
M runtime/python/tradepulse_runtime/public_api/router_marketdata.py
M runtime/python/tradepulse_runtime/public_api/security.py
M runtime/python/tradepulse_runtime/public_api/store.py
M tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql
?? runtime/python/tests/pg_isolation.py
?? runtime/python/tests/test_pg_isolation.py
?? runtime/python/tests/test_public_api_categories_watchlists.py
?? runtime/python/tests/test_public_api_custom_indicators.py
?? runtime/python/tests/test_public_api_deploy.py
?? runtime/python/tests/test_public_api_strategies.py
?? runtime/python/tests/test_spring_binding.py
?? runtime/python/tradepulse_runtime/public_api/custom_indicator_service.py
?? runtime/python/tradepulse_runtime/public_api/router_custom_indicator.py
?? runtime/python/tradepulse_runtime/public_api/router_strategy.py
?? runtime/python/tradepulse_runtime/public_api/router_watchlist.py
?? runtime/python/tradepulse_runtime/public_api/spring_binding.py
?? runtime/python/tradepulse_runtime/public_api/strategy_service.py
?? runtime/python/tradepulse_runtime/public_api/watchlist_service.py
```

## 范围

- `runtime/python/tradepulse_runtime/public_api/`
- `runtime/python/tests/`
- `runtime/python/pyproject.toml`
- `runtime/python/Dockerfile`
- `docker-compose.yml`
- `deploy/`
- `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`
- `README.md`
- `docs/operations/`
- `pir/2026-11-24-001-java-to-python/`

部署和文档仅涉及本迁移。角色脚本已在隔离 PG16 复现自定义库授权失败及信号表过宽读取，修改限 runner 的必要权限。排除 Java 源码、原测试/POM、V1–V28 SQL、现有 8091 与各 worker 源码、Web 与静态 UI、其他批次、v2 设计草案及敏感配置。差分使用两份等价种子库，切换使用一次性单写库。使用临时凭证与本地外部系统替身，关闭真实交易和主网。不提交或推送。

## 已有交付与待修复项

现有 27/100 个 Java HTTP 方法，包括 7 个鉴权、2 个标的、7 个分类、7 个自选、2 个策略读、2 个自定义指标读。另有 health/info。余项为 69 个公共方法和全部 4 个内部方法。第 6 轮确认五个分类写方法的常规请求、重复提交和混合批次回滚与 Java 相符。第 5 轮已经核验 V22 历史样本升级，Java 与 Python 能接续账号、令牌及已写入的数据。第 6 轮确认默认库的真实受限 runner 能生成信号、失败 Flyway 历史能阻止就绪、显式大写 REQUIRE 能握手。全量基线为 380 通过、2 个 worker 冒烟跳过、1 个既有 OKX 错误码文案失败。

以下 Python 服务文件位于 `runtime/python/tradepulse_runtime/public_api/`，`tests/` 相对 `runtime/python/` 解析。

| 等级 | 位置、复核结果及影响 | 修复与验证 |
| --- | --- | --- |
| P1 | `main.py`、`tests/compat/backlog.json`。73 个 Java 方法仍在待办清单，采集、重算、交易、Agent 与实时客户端不能接续。四类事务通知及回切期间在途订单、信号和任务的恢复尚无端到端交付。 | 补齐清单和协议。先形成可由公共 API 驱动、由独立 worker 消费的业务链，观察持久化结果、事务提交/回滚与重试，再完成七项整体验收。 |
| P1 | `config.py:189`、`docker-compose.yml:25`、`docs/operations/python-public-api.md:64`。两个 schema 各自完整迁至 V28，API 在 review_api 报就绪并读到 0 条信号，worker 在 public 已写入 2 条。同名主机、端口、库名但不同 libpq 实际地址也能通过检查，两个连接实测落在不同 PG 实例。仅设旧 DSN 时，API 已拒绝启动，但按文档先执行的独立 Flyway 作业仍解析为默认库。 | 在执行迁移及启动相关进程的实际入口核对数据库目标与业务表所属 schema，覆盖不同角色、hostaddr、search_path、旧变量冲突。用隔离库验证错误目标在首次写入前被拒，正确配置下 API 与独立 worker 互见同一任务。同步运维文档对旧变量透传的表述。 |
| P1 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:28`。在仅有自定义业务库、没有名为 tradepulse 的库的实例上，对目标库执行发布脚本，psql 以退出码 3 停在固定库名的 CONNECT 授权，后续授权未执行。固定库名来自原始脚本，默认库下 runner 已能生成信号。 | 依据实际连接的目标库安全授予 CONNECT。在自定义库和默认库分别以实际角色跑策略，并核对信号与敏感表权限。 |
| P1 | `tests/pg_isolation.py:42`、`:62`、`:79`。非所有者超级用户、常见 socket/localhost 别名及并行测试现已被拒。守卫仍只检查名称、所有者和协作锁，无法证明目标可供本次测试清理，解析出的身份还遗漏实际 hostaddr。两个不同表示可指向同一共享数据库却通过预检查。该路径后续执行 DDL 与清理。 | 用本次创建的一次性数据库或可核验的专属目标运行写测试。在专属实例中覆盖实际同库的连接别名、非专属 owner 连接和并行运行，失败发生在业务写入前。 |
| P2 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:35`。新增 signals 整表 SELECT 使该角色也能读取所有信号载荷。评审在 PG16 仅授予四个冲突键列的读取权，实际 runner 仍可重复处理同一根 bar 并只保留一条信号，读取 payload 返回 42501。 | 按实际 INSERT/ON CONFLICT 收窄新增权限，并验证对已应用旧授权的角色同样生效。分别测试策略信号、重复消费和敏感列拒绝。 |
| P2 | `router_marketdata.py:148`、`:177`、`:241`、`router_watchlist.py:29`。真实服务对照中，分类 sortOrder 为空串或 scope 为带外空白的 USER 时，Java 创建成功，Python 返回 400。scope 为 null 时，Java 返回字段级 VALIDATION_ERROR，Python 返回通用 400。另经控制器对照，部分非 application 类型的 +json 被 Python 接受，过大 JSON 数值可能触发 Python 500。 | 对分类、自选写入按 Java 的媒体类型、Jackson 字段转换及校验错误体实现。覆盖空可选整数、枚举空白/null、列表元素、数值越界、application 厂商 +json 和不支持的媒体类型。通过独立读请求核对失败后的数据。 |
| P2 | `spring_binding.py:103`、`router_custom_indicator.py:41`。常见短写及分组掩码样本已修正。JDK 拒绝的总长超过 36 的 UUID 仍可能被 Python 解析到现有记录。指标详情使用 Spring UUID 参数绑定，合法短写前后的空白在 Java 会被裁剪，Python 返回 400。 | 分别按 Spring 控制器参数和直接调用 JDK 的服务路径处理，验证总长、分组和裁剪结果。比较返回的实际记录与 400/404。 |
| P2 | `tests/test_public_api_pg.py:360`、`:377`、`:381`。已有顺序回归和独立连接的版本读取。两次 204 与最终版本仅增加一次仍能通过并发测试，因为响应和版本各自用独立的允许集合断言。请求发出前的屏障也未确定两次鉴权和锁的先后。 | 确定性安排两次鉴权完成再竞争锁、首个事务提交后再鉴权等交错。按实际成功次数关联断言精确版本、会话状态和失效原因，同时保留登录与改密回归。 |
| P2 | `config.py:30`。已验证上轮的显式 REQUIRE、有效 schema 连接以及带符号 Duration 样本修复。剩余配置边界包括 Java 接受的 PT1.S（1 秒）使 Python 拒绝启动，Python 接受 Spring 拒绝的十位小数秒。 | 用 Spring Boot 4.1.0 对照持续时间边界，校验启动结果及实际存储的过期时间。 |

复核样本保存在批次的 `iterations/006/evidence/review-category-pg16.txt` 与 `iterations/006/evidence/review-database-checks.txt`。

## 实施顺序与验收

1. 在部署和数据库测试入口完成上述实例、schema、权限和专属测试库修复。先在一次性环境重放失败，再记录修复后的迁移目标、角色、表归属及写入/消费结果。不要让某个组件的启动检查晚于同一次部署的首笔目标库写入。
2. 以当前 Java Controller、Web/采集器调用和 `runtime/python/tests/compat/backlog.json` 为依据，交付剩余 HTTP 与协议。先完成行情 ingest、查询、聚合、重算及 WS，然后接入策略/指标/订阅、回测、PAPER/Book、Agent/SSE/MCP。每组保留可复跑的双端正反例、SQL 结果和原始帧，覆盖当前评审指出的写入绑定与失败事务。
3. 使用实际受限角色、常驻消费者和两份等价输入验证链路，保留 candle_updated、strategy_changed、backtest_job_created、order_created 四类事件的载荷、提交可见与回滚静默。对已执行写入检查信号/订单幂等、指标归属、历史会话及密文互通。合成 LIVE/LLM 上游只调用本地替身。
4. 在隔离环境停旧写入方、交接在途任务并切入公共 8080，接回 8091 和 worker，再切回 Java。记录前后队列、重复执行、余额/持仓、错误率、延迟、重连、历史数据和 Python 写入可读性。

- **AC-1 HTTP 和前端兼容。** 逐项覆盖基线的 100 个 HTTP 方法映射，另测 health/info。基于相同样本比较成功和适用的失败响应、状态码、媒体类型、字段名/类型、空值、分页与顺序；React 客户端在 8080 完成登录、行情、策略、PAPER 与 Agent 流程。
- **AC-2 历史身份与密文互通。** 用临时测试材料验证 Java→Python 和 Python→Java 的 bcrypt、HS256 JWT、refresh 轮换/撤销、改密后的 tokenVersion、AES-GCM 交易所及 Agent 密文；两个用户交叉访问和失效令牌符合 Java 行为。
- **AC-3 数据库和工作进程兼容。** 空库迁至 V28，含历史策略/订阅/订单的升级样本迁至 V28，既有 V28 重跑零项；Flyway validate、校验和、约束与查询通过。实际角色执行工作流并验证权限界限。对四个 Java 发布通道分别验证提交可见、回滚静默和载荷。
- **AC-4 行情和重算可重放。** 为旧 Binance Futures 和通用 Crypto 接口分别按各自方法、URI 路径和原始请求体签名，用相同样例对照 Java/Python 响应；错误签名、过期、nonce 重用和重复批次处理符合 Java。缺 bar、跨 UTC 桶、周/月边界、重复/迟到 bar、指标预热与舍入逐条对照。重算覆盖入队幂等、互斥、心跳、取消、过期回收和进程重启。
- **AC-5 交易与计算闭环。** 用现有 Python worker 和隔离库跑策略→信号、回测、信号→PAPER 订单→成交/持仓及 Book 融合，核对结果、幂等键、金额与归属；自定义指标 v1 验证、转译、计算、缓存失效与隔离降级均有样本。LIVE 分支仅以本地替身验证禁用开关、拒单与风险限制。
- **AC-6 实时协议与 Agent 工具兼容。** 验证 WS 鉴权、订阅、退订、重连及K 线推送的原始帧；验证 POST SSE 的命名事件、终态、错误与断线清理；MCP 两种传输均跑 initialize、tools/list 与 tools/call，对照工具名、schema、权限、会话隔离和代表性读写结果。
- **AC-7 独立启动与回切。** 隔离环境停 Java 后，由 Python 独立承接公共 8080，8091 与各 worker 正常；重放后再切回 Java，旧令牌、历史和 Python 新写记录可用。记录切换前后积压、重复订单/信号、错误率、延迟、WS/SSE 重连及未完成任务，有命令、脱敏输出和明确结果。

## 验证与证据

- 仓库根核对 `git status --short --untracked-files=all`、`git diff --check HEAD`、排除范围差异。按 JDK 25 在具备 Testcontainers 条件下跑 `mvn -pl tradepulse-bootstrap -am test`。
- 在隔离环境渲染 `docker compose --profile migrate --profile python-api --profile workers config --format json`（证据只保留脱敏目标）。检查默认、旧变量、自定义库名、不同角色与 schema、同名不同实例。用 `docker compose run --rm db-migrate migrate` 和 `validate` 运行实际 PG17 迁移与重复迁移，观察 API 和四个消费者。以真实角色在不同事务中验证允许/拒绝权限。
- 在 runtime/python 的项目虚拟环境运行 `python -m pytest -q -ra`、`python -m pytest -q -ra -m integration`、`python -m pytest -q -s tests/compat`，测试资源只指向本轮专属实例。复跑 Java/Python JWT、AES、bcrypt 与登录状态切换，补历史 Agent/交易所业务入口。隔离 PG16 可用 pg_virtualenv；PG17 容器结果单列。
- 用测试 BASE_URL 与合成账户运行 `bash scripts/smoke-api.sh`。运行 8091、公共 8080 及独立策略/回测/执行/融合 worker，显式指定测试 API 与角色 DSN，执行 runtime/python/scripts 中的 `smoke_p2_signal.py --mode notify-only`、`smoke_p3_backtest.py`、`smoke_p3_paper.py` 和 `smoke_p3_paper_signal.py`。P3 本进程调用工作函数，和常驻消费者错开。对禁止读取后的允许操作使用独立事务或 savepoint。
- 在 apps/web 构建并运行现有客户端验收，核对请求响应、行情 WS、POST SSE、两种 MCP 传输、重连与切回。

## 第 7 轮报告

将 `iterations/007/implementation-report.md` 及脱敏的 `iterations/007/evidence/` 保存在本批次。报告含 COMPLETED / PARTIAL / BLOCKED、版本/分支、原有与新改动归属、决策及偏离。对每个问题和 AC-1 至 AC-7 列命令、目录、环境版本、输入、输出、退出码、通过/失败/跳过数与相对证据路径。按 PASS / FAIL / SKIPPED / ENV_BLOCKED 标实跑项目，另列未编写、未运行及恢复条件。说明历史证据与本轮新证据的边界。核对全部新增文件并更新原 state.yaml 的 implementation_report 与状态，交由评审者出具本轮评审报告。
