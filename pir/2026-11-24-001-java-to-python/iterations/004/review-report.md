# TradePulse 公共后端迁移 · 第 4 轮评审

**CHANGES_REQUESTED**。候选服务新增分类、自选和策略的 6 个读接口，已注册 15/100 个 Java HTTP 方法，剩余 81 个公共方法和全部 4 个内部方法。自定义数据库部署会将 API 与四个 worker 分到不同数据库。当前交付不能接替公共 8080。

## 评审对象与归属

任务 `2026-11-24-001-java-to-python`，批次 `pir/2026-11-24-001-java-to-python/`，来源 PIR。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。分支 `codex/java-to-python-migration` 当前为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。已核对两提交间的源码路径与上轮交接清单，前三轮已入库。HEAD 之后的第 4 轮源码、测试、部署和运维文档均在授权范围内。Java、POM、迁移 SQL 及 Web 相对原基线无差异。`.zcode/` 与 `runtime/python/tradepulse_runtime/quant/` 是实施报告单列的现场未跟踪目录，Git 无法独立证明其创建时间，本评审不将它们计入交付。评审写入仅限本批次。[原方案](../../plan.md) · [首轮实施提示词](../../implementation-prompt.md) · [第 1 轮评审](../../review-report.md) · [第 2 轮评审](../002/review-report.md) · [第 3 轮评审](../003/review-report.md) · [本轮修复提示词](repair-prompt.md) · [实施报告](implementation-report.md)

## 必须处理的问题

行号对应本轮工作树。下表中 Python 业务文件位于 `runtime/python/tradepulse_runtime/public_api/`。

| 严重性 | 位置与影响 | 修复及验证 |
| --- | --- | --- |
| P1 | `main.py:54`、`runtime/python/tests/compat/backlog.json`。85 个方法缺实现，涵盖 ingest、指标、策略写入、交易和 Agent。WS、聊天 SSE、两种 MCP 传输缺相应处理器。现有清单测试能识别已注册的方法，无法证明行为等价。 | 按 Java 控制器补齐实现，对照同样本响应、持久化、副作用及帧，再用原 Web、采集器和 worker 走通七项验收。 |
| P1 | `docker-compose.yml:48`、`:81`、`:95`、`:109`、`:126`。覆盖 JDBC 地址后 Flyway/API 连新库，策略、回测、执行、融合四个 worker 仍连默认库。只设置此前文档支持的 `TRADEPULSE_PUBLIC_API_DSN` 时，API 和 Flyway 均静默选择默认库。新任务可能无人消费，旧部署可能读写另一套数据。 | 保持所有进程的实际主机、端口、库名一致，保留各角色权限。兼容旧配置或在升级冲突时明确拒绝启动。验证默认、自定义、旧变量及冲突配置，并在隔离库中从 API 入队到 worker 消费。 |
| P1 | `runtime/python/tests/pg_isolation.py:19`、`runtime/python/tests/test_public_api_pg.py:379`。守卫仅比较原始 DSN 串和库名词段。同一个 `tradepulse_test` 仅显式写出默认端口就能通过模拟检查。随后测试会在 `users` 上创建触发器、替换和删除固定名函数。 | 使用由测试运行创建或可核验归属的一次性数据库，识别同库连接别名。DDL 只创建、清理当次运行拥有的对象。覆盖同库两种写法及两个测试运行并行的情形。 |
| P2 | `router_marketdata.py:32`、`:39` 和 `runtime/python/tests/test_public_api_marketdata.py:263`。真 Java 服务接受带空白的整数、全角数字和十六进制分页值；Python 返回 400，并把部分结果固化为预期。重复参数、枚举空白的绑定也有差异。 | 以实际 Spring MVC 为参照对两条分页路由验证状态码和解析值，覆盖空值、重复、非法和溢出。修正与 Java 冲突的断言。 |
| P2 | `watchlist_service.py:61`、`strategy_service.py:46`。同一组 10，Python 会接受 Java 拒绝的 `1_0`。同一策略 ID，无连字符和分组缩写两种 UUID 表示在两端的接受范围相反。 | 分别按 JDK 的 `Long.parseLong`、`UUID.fromString` 对照本人、他人和缺失对象，保持原有响应与归属检查。 |
| P2 | `watchlist_service.py:53`。成员列表无分页，当前每条自选顺序执行一次 `find_instrument`。Java 在 `WatchlistService.java:129` 对全组一次批量查询标的。 | 批量读取标的，在保留成员排序及缺失字段 null 的前提下，验证数据库查询次数不随成员数增长。 |
| P2 | `store.py:65`、`:266`、`:272`、`:281`。V28 表清单已齐，但只有 1–27 加「28.1」也通过版本判断。只取成功历史会隐去额外失败行，表检查固定 public，业务查询使用连接的 search_path。 | 按实际目标 schema 核对完整必需迁移和失败记录，在正确、缺 V28、含失败项、缺表及不同有效 schema 的隔离样本上验证启动与 health。 |
| P2 | `config.py:118`、`:159`。原报告的裸/空 ssl 和 500ms 样本已修复。驱动对照中，带空白的 ssl 布尔值或不同大小写的属性名仍与 pgJDBC 不同。Spring 接受的正持续时间 `+500ms` 和 `PT0,5S` 会使 Python 拒绝启动。 | 遵循实际 pgJDBC 属性和值的解析规则，并用隔离证书验证连接。对照 Spring Duration 解析及两端实际过期边界。 |
| P2 | `runtime/python/tests/test_public_api_pg.py:347`、`:361`。两个全端注销请求在发送前同步，却固定要求两个 204。若首个提交后第二个才验证旧令牌，合法结果含 401。登录与改密的屏障也仅对齐发送时间。 | 控制鉴权通过、用户锁竞争和提交的相对顺序。分别验证旧令牌失效时返回 401、都已鉴权时的结果，从独立连接核对 token_version 和有效会话数。 |
| P2 | `deploy/tradepulse-public-api.service:8`、`deploy/tradepulse-bootstrap.service:5`、`runtime/python/tests/test_public_api_deploy.py:25`。两个入口互设 After，测试还要求两条相反的排序边。本轮提示词要求单向排序。运维文档第 115、117 行仍称缺少本轮已使用的 JDK/PG 且真实库验证未跑。 | 保留互斥和一条排序依赖。以双向停启、端口所有者和 worker 状态验证切换，更新测试及运维说明，注明已测环境和未演练项。 |

上轮要求核对的分类归属仍缺设计记录。分类列表与分类成员查询限制 USER 分类属于本人。两端的标的详情和分类筛选均未按当前用户过滤分类绑定，这与分类列表采用的可见性规则不同。用两位合成用户标出各入口的实际可见范围并记录兼容决定。源码位置为 `store.py:323`、`:509` 及 Java 的 `CategoryService`、`InstrumentService`。

## 七项验收

| 标准 | 结果 | 已确认与缺口 |
| --- | --- | --- |
| AC-1 HTTP 与 Web | FAIL | 路由清单与 OpenAPI 匹配 15/100，health/info 另计。部分已接入方法存在绑定差异，React 的行情、策略、PAPER、Agent 完整流程尚缺。 |
| AC-2 历史身份与密文 | UNVERIFIED | 已证实 Java 注册的密码、JWT、refresh 可由 Python 接续。普通/带空格密钥的双向 JWT/AES 夹具通过。仍缺 Python 新写会话交回 Java 后撤销、改密和历史密文的应用级双向验证。 |
| AC-3 数据库与 worker | FAIL | 实际 PG16 空库迁至 V28，JAR 与仓库 28 份 SQL 字节相同，同版本重启零迁移。缺历史业务数据升级、受限角色、四种领域通知的提交/回滚证明，就绪检查及自定义库消费仍有缺陷。 |
| AC-4 行情与重算 | FAIL | 确认合法 NUMERIC(36,18) 的极值涨跌幅、价格与成交量得到保留。两套 ingest、聚合、重算与推送链路待交付。 |
| AC-5 交易与计算 | FAIL | 新增本人策略列表和详情。公共写入至策略信号、回测、PAPER 成交/持仓、Book 及指标的闭环待交付。 |
| AC-6 实时协议与 Agent | FAIL | 缺 WS、聊天 SSE、Streamable HTTP 与旧 SSE MCP 传输的可用端点和消费端验收。 |
| AC-7 独立接管与回切 | FAIL | 已实测 Java 与克隆库上的 Python 读写。真实 8080 单写切换、消费交接、Python 新写数据回到 Java、故障回切均待验证。 |

## 可复查的验证

- 评审独立使用 `pg_virtualenv -t -v 16` 创建临时实例，JDK 25 启动本地 Spring Boot 4.1.0 JAR，Java 首启校验并应用 28 个迁移。Java 注册合成用户后停止进程，用其库克隆运行 Python ASGI。Java JWT 访问 Python 的 me 返回 200，同一密码登录返回 200，Java refresh 在 Python 首次轮换 200，重放 401。对同一账号和数据，Java 对分页空串、空白包裹的 1、内部空白的 12、全角 2、0x10 分别返回 0、1、12、2、16。Python 仅对空串返回 0，其余四项返回 400。两端均拒绝 32 位溢出。[评审运行输出](evidence/review-local-pg16.txt)
- 在该临时库的克隆中，以项目 Python 3.12 环境运行 `python -B -m pytest -q -ra --tb=line -p no:cacheprovider`，显式指定公共 API 测试库、取消 worker 的 PG_DSN。结果 **329 passed、2 skipped、1 failed**，退出 1。失败为首轮即存在的 OKX 文案断言，两项跳过均为 worker PG 冒烟。实施方的 PG 专项为 8 passed，其中包含真实延期 COMMIT 失败后无写入残留。慢登录测试现已验证登录挂起期间 health 能返回。[PG 专项](evidence/pytest-pg-real.txt) · [全量实施日志](evidence/pytest-full-with-pg.txt)
- 独立运行 `pytest -q -s tests/compat` 得到 2 passed，15/100。复跑双向 JWT/AES 及 60/900 秒 TTL 夹具退出 0。核对 jar 内全部 28 份 SQL 与仓库同名文件字节一致。实施方的重启日志记录零个待迁移项。Flyway 容器独立 validate、PG17 整栈、完整 Maven/Testcontainers 和 TLS 握手未在本次评审复跑。[互操作夹具](evidence/review-java-interop-708.py) · [重启结果](evidence/flyway-validate.txt) · [缺表反例](evidence/schema-readiness.txt)
- 独立用 `docker compose --env-file /dev/null --profile migrate --profile python-api --profile workers config --format json` 渲染两种覆盖。仅设 JDBC 指向 `example.invalid:5544/demo` 时 Flyway/API 指向该地址，四个 worker 均为 `postgres:5432/tradepulse`。只设旧 DSN 指向同一测试地址时，六项均为默认库。此项只做配置解析。`systemd-analyze verify deploy/*.service` 与 `git diff --check HEAD` 退出 0。

**前轮追踪。** F1 仍余 85 项。F2 原极值缺陷已修复。F3/F6 所报常用配置通过，配置边缘仍待修复。F4 模板已绑定 Flyway 与 API，跨进程目标与停启待修。F5 已补回测净值表，历史与 schema 检查仍有缺口。F7 空值和数值越界已对齐，合法输入仍有差异。F8 延期提交失败、慢登录并行有证据，隔离与锁时序仍待修。R1 对应覆盖缺口，R2/R4/R8/R9 的回归保留，R3/R6 继续验证真实交错与隔离，R5/R7 的剩余工作对应部署与配置差异。

同一批次已分配第 5 轮，当前为 `ITERATING / CHANGES_REQUESTED`。[第 5 轮修复提示词](../005/repair-prompt.md)
