Prompt status: READY

# 第 5 轮修复提示词 · TradePulse 公共后端迁移

你是实施者 B，任务 ID 为 `2026-11-24-001-java-to-python`，轮次 5，规划来源 PIR，无 ACP。根目录是当前会话的 TradePulse 仓库，批次相对路径为 `pir/2026-11-24-001-java-to-python/`。目标是由 Python 独立承接原 Spring Boot 的公共 8080，让 React、采集器、MCP 客户端与现有 worker 接续，保留历史 PostgreSQL 数据、身份与密文，并能同库单写切换及回切。

## 编辑前核对

阅读适用项目规则、原始 `plan.md`、`implementation-prompt.md`、第 4 轮 `iterations/004/` 下的修复提示词、实施报告、评审报告与证据。确认 `state.yaml` 指向本提示词、迭代 5、`ITERATING / CHANGES_REQUESTED`。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，分支为 `codex/java-to-python-migration`。预期当前 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`，已收录前三轮。第 4 轮尚未提交的源文件如下。另有本批次的状态、报告和证据，以及无关未跟踪目录 `.zcode/` 和 `runtime/python/tradepulse_runtime/quant/`，保持其归属。任务身份、版本或意外源文件无法与记录解释时，保留现场并记录 BLOCKED。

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
?? runtime/python/tests/pg_isolation.py
?? runtime/python/tests/test_pg_isolation.py
?? runtime/python/tests/test_public_api_categories_watchlists.py
?? runtime/python/tests/test_public_api_deploy.py
?? runtime/python/tests/test_public_api_strategies.py
?? runtime/python/tradepulse_runtime/public_api/router_strategy.py
?? runtime/python/tradepulse_runtime/public_api/router_watchlist.py
?? runtime/python/tradepulse_runtime/public_api/strategy_service.py
?? runtime/python/tradepulse_runtime/public_api/watchlist_service.py
```

## 本轮交付要求

当前从 19 个控制器的 100 个方法中已接入 15 个。7 个鉴权方法加上标的、分类、自选和策略的各 2 个读方法，health/info 另计。剩余 81 个公共和 4 个内部方法。当前通过的真实 PG16 金额极值、延期 COMMIT 失败、Java→Python 的密码/JWT/refresh、双向 JWT/AES 和慢登录期间 health 响应均应保留。第 4 轮在新建库中复跑全量得到 329 passed、2 skipped、1 个既有 OKX 失败。原始回切与协议目标尚未验收。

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

## 允许修改的路径、实施顺序与原始验收

相对任务根目录，目录项包括子目录。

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

`deploy/`、Compose 和文档限本迁移的启动、依赖、操作与回切；既有角色脚本仅在隔离库证实指标读取缺权时修改。批次内保留原始规划和提示词，写入本轮状态、报告及 `evidence/`。Java 源码/原测试、POM、V1–V28 SQL、现存 Python worker/内部运行时源码、Web/静态 UI、其他批次、未实现的 v2 规格与敏感配置文件均排除。允许在 Python 测试中新建共享契约或跨服务测试。超出范围的源码缺陷单列归属；基线不符不得重置。生产环境操作、真实交易和删除旧服务源码不在本轮。

## 从哪里开始

- Java 入口 `tradepulse-bootstrap/src/main/java/com/tradepulse/TradePulseApplication.java`，该目录下以 `auth/marketdata/watchlist/indicator/strategy/subscription/book/backtest/paper/exchange/agent/mcp/web` 分域。对照 `src/test/java`（模块内）现有 52 个测试类。Java 25、Spring Boot 4.1.0、JPA/PostgreSQL/Flyway；三份 `tradepulse-bootstrap/scripts/create_runtime_*_role.sql` 独立授权。
- `runtime/python/pyproject.toml` 已提供 FastAPI、Uvicorn、psycopg 3、httpx 和 cryptography；包声明 Python >=3.11，镜像使用 3.12。沿用同一包，沿用 `tradepulse_runtime.public_api.main:app` 在 8080 提供服务。内部 `tradepulse_runtime.main:app` 继续在 8091 承接转译和自定义指标 v1。复用既有 collector、strategy_runner、backtest、execution_engine 和 fusion_engine；保留用户源码的进程隔离与超时。
- `apps/web/vite.config.ts`、`apps/web/src/shared/http/client.ts`、`apps/web/src/features/markets/ws.ts` 及 `apps/web/src/features/agent/mcpSseClient.ts` 是黑盒客户端。以 Java 错误体 `code/message`、camelCase 字段、公开 ID、时间/币值序列化、HTTP 400 等为基准，客户端原样连通。MCP 由 `mcp/McpServerConfig.java` 注册，WS 由 `marketdata/ws` 注册。
- 根 `docker-compose.yml` 含 PostgreSQL 17 和四个可选 worker；`deploy/tradepulse-bootstrap.service` 当前运行 JAR，现有四个 worker unit 的 After 同时引用两个公共入口。A 股盘后任务已有 Python + systemd timer。`runtime/python/Dockerfile` 默认启动策略 runner，公共 API 在 Compose 中已指定独立命令。

## 按顺序实施与验证

1. **固定参照。** 为 19 个控制器逐个建立 method/path/输入/身份/正反例/输出/副作用到测试的映射。数量为 Auth 7，行情及自选 26，两套内部 ingest 4，自定义指标 10，策略/订阅/Book/回测 26，PAPER/交易所 15，Agent 12，共 100。96 项位于 `/api/v1`，4 项位于 `/internal/v1`。另列 Actuator health/info、行情 WS 和 MCP 两种传输；Agent POST SSE 已算在 100 项内。用两份相同固定样本的隔离库做 Java/Python 对照；仅对随机 ID、动态时间等做有记录的对应映射，保留业务顺序、精度与状态断言。
2. **基础服务与身份。** 用 FastAPI/Pydantic 和 psycopg 的显式事务建立独立入口，连接的生命周期不阻塞 WS/SSE。实现 CORS 与错误适配、bcrypt、JWT HS256（sub/email/role/ver/iat/exp）、refresh 哈希/轮换/撤销、禁用用户、改密和版本失效。临时材料双向测试 BCrypt、令牌及既有 `execution_engine/secrets_crypto.py` 的 AES-GCM。映射 Java 与 worker 配置键、默认值、开关、单位；证据只记录配置名。复用一次性 `db-migrate` 入口（Compose 服务），固定与当前 Maven 解析兼容的 Flyway 版本并只读挂载原 SQL。验证空库、含旧数据的升级、V28 重跑、失败重试；公共进程启动不隐式第二次迁移。
3. **行情。** 对照 `marketdata` 的查询、分类、自选、CSV/手动 A 股及加密同步、两套 ingest；分别按各入口的 HTTP 方法、`getRequestURI()` 路径（不含查询串）和原始 body 校验 HMAC，覆盖 nonce/时间窗、幂等重放、checkpoint 和完整 UTC 桶 OHLCV。初版用单进程服务以保持 nonce 防重放语义。按 Java 样本移植 MA/EMA/MACD/KDJ/RSI，核对预热、舍入、小数和边界。异步重算以数据库原子认领、独立事务持久化取消/心跳，覆盖重复提交、202/403/409、重启回收。`/ws/marketdata?access_token=…` 支持按 instrumentId/interval 订阅/退订和 candle/payload 帧。采集器 SQLite outbox 与现有 A 股 timer 按基线运行。
4. **策略与计算。** 移植策略、版本、订阅/执行配置、Book、回测任务及结果查询、自定义指标 CRUD、校验/转译/series 缓存及失效。按原边界调用内部 HTTP 或降级到隔离子进程，区分用户源码错误、超时和服务故障；V28/v1 为目标。以两端相同输入检查状态、历史兼容和回写。观察 Java 提交后发布 `candle_updated(instrumentId,interval,openTime)`、`strategy_changed(publicId,status)`、`backtest_job_created(publicId)`、`order_created(publicId)`；在另一连接观察提交/回滚。现有 runner 接收前两项并补扫，execution 接收 Python 发布的 `signal_created` 并轮询；backtest/fusion 轮询。用真实受限角色验证 runner 可按用户读取 `custom_indicators`；原授权脚本的 SELECT 清单缺此表。若复现，补必要读权限并验证敏感表仍不可读，报告基线差异。
5. **PAPER、交易所和风控。** 迁移账户、统计、风险规则、订单、撤单、连接和 verify，复用原执行引擎。检查正常成交/拒单与余额/持仓、重复 clientOrderId（本账户返回原单、跨账户 409）、LIVE LIMIT 400、历史凭证互通、越权拒绝。对交易所签名、上游错误以及 LIVE 分支用固定时钟和本地替身，实测 PAPER 闭环。HTTP 及事件中不暴露凭证。
6. **Agent 与实时客户端。** 迁移账号级 LLM 设置、会话/消息、工具列表/执行、普通聊天与 `POST /api/v1/agent/chat/completions/stream`。流事件含 session、process、answer_delta、done、error。验证订阅、流终止、取消和会话归属。选用支持当前两种 MCP transport 的 Python MCP 库并锁定经验证的兼容版本；交付 `/mcp` 及 `GET /sse` + `POST /message`。复用同一工具注册表和权限规则，逐工具对照schema/结果（Java 测试期望列表为 52 项），用本地模拟 LLM 跑工具回调。
7. **切换演练。** Compose 和 systemd 显式提供公共 Python 服务、单次迁移、8091 与 worker 的启动说明，保留可启用的旧 Java 入口。先用独立端口/独立库比对，同库回切演练时暂停新写、排空/交接在途任务，停止旧写入方，再切 8080。检测队列/心跳、重复信号/订单、余额/持仓、错误率、延迟与推送重连。一旦出现金额/权限/重复执行差异、关键契约失效即回切。回切用同一库保留已接受写入，恢复 Java 与消费进度，验证 Python 新写记录和旧会话可用。提交可复用的启动/切换说明和脱敏演练记录，生产上线另行安排。

## 验收清单

- **AC-1 HTTP 和前端兼容**　逐项覆盖基线的 100 个 HTTP 方法映射，另测 health/info。基于相同样本比较成功和适用的失败响应、状态码、媒体类型、字段名/类型、空值、分页与顺序；React 客户端在 8080 完成登录、行情、策略、PAPER 与 Agent 流程。
- **AC-2 历史身份与密文互通**　用临时测试材料验证 Java→Python 和 Python→Java 的 bcrypt、HS256 JWT、refresh 轮换/撤销、改密后的 tokenVersion、AES-GCM 交易所及 Agent 密文；两个用户交叉访问和失效令牌符合 Java 行为。
- **AC-3 数据库和工作进程兼容**　空库迁至 V28，含历史策略/订阅/订单的升级样本迁至 V28，既有 V28 重跑零项；Flyway validate、校验和、约束与查询通过。实际角色执行工作流并验证权限界限。对四个 Java 发布通道分别验证提交可见、回滚静默和载荷。
- **AC-4 行情和重算可重放**　为旧 Binance Futures 和通用 Crypto 接口分别按各自方法、URI 路径和原始请求体签名，用相同样例对照 Java/Python 响应；错误签名、过期、nonce 重用和重复批次处理符合 Java。缺 bar、跨 UTC 桶、周/月边界、重复/迟到 bar、指标预热与舍入逐条对照。重算覆盖入队幂等、互斥、心跳、取消、过期回收和进程重启。
- **AC-5 交易与计算闭环**　用现有 Python worker 和隔离库跑策略→信号、回测、信号→PAPER 订单→成交/持仓及 Book 融合，核对结果、幂等键、金额与归属；自定义指标 v1 验证、转译、计算、缓存失效与隔离降级均有样本。LIVE 分支仅以本地替身验证禁用开关、拒单与风险限制。
- **AC-6 实时协议与 Agent 工具兼容**　验证 WS 鉴权、订阅、退订、重连及K 线推送的原始帧；验证 POST SSE 的命名事件、终态、错误与断线清理；MCP 两种传输均跑 initialize、tools/list 与 tools/call，对照工具名、schema、权限、会话隔离和代表性读写结果。
- **AC-7 独立启动与回切**　隔离环境停 Java 后，由 Python 独立承接公共 8080，8091 与各 worker 正常；重放后再切回 Java，旧令牌、历史和 Python 新写记录可用。记录切换前后积压、重复订单/信号、错误率、延迟、WS/SSE 重连及未完成任务，有命令、脱敏输出和明确结果。

## 运行及证据

第 4 轮评审在独立 PG16 上运行了本地 JDK 25 的 Spring Boot 4.1.0 JAR，并在 Java 关闭后克隆同样本库给 Python。可用 `pg_virtualenv -t -v 16` 或独立容器复验。这部分的结果见 `iterations/004/evidence/review-local-pg16.txt`。完整 Maven 基线使用 JDK 25 与 Testcontainers；Compose 目标为 PG17。在一次性环境设置测试凭证、关闭 LIVE 与主网，并固定所有脚本的数据库和 API 地址。除下表外，单独记录六个 Compose 进程的有效数据库目标、测试资源归属、真实执行事务/通知的连接身份、停启端口与队列进度。

| 工作目录 | 命令 | 用途与判定 |
| --- | --- | --- |
| 根 | `mvn -pl tradepulse-bootstrap -am test` | 原始 Java 回归，保留测试计数与真实失败。需要抓样本时另起隔离配置的 `mvn -pl tradepulse-bootstrap spring-boot:run` |
| 根 | `docker compose config --quiet`；`docker compose run --rm db-migrate migrate`；`docker compose run --rm db-migrate validate` | 后两条针对本批次的 Compose 迁移服务。分别对空库、历史库、V28 执行，重复 migrate 并比对 schema history |
| `runtime/python` | `python -m pip install -e ".[dev]"`；`python -m pytest -q -ra` | 在测试虚拟环境安装，跑原有与新增测试。接入隔离 PG 和角色后单列 `python -m pytest -q -ra -m integration` 的执行、跳过数及原因 |
| `runtime/python` | `python -m uvicorn tradepulse_runtime.main:app --port 8091`；`python -m uvicorn tradepulse_runtime.public_api.main:app --port 8080` | 两个独立进程，后者为本批次的候选入口；差分运行时把候选端口改为 8081 并使用另一测试库 |
| `runtime/python` | `python -m pytest -q tests/compat` | 扩展现有清单测试。针对两种实现和同样本库参数化，输出覆盖清单、HTTP/WS/SSE/MCP 差异以及回切结果 |
| 根 | `bash scripts/smoke-api.sh` | 准备 Bash、curl、python3，显式设置测试 BASE_URL、SMOKE_EMAIL、SMOKE_PASSWORD；新账号首次注册设置 SMOKE_REGISTER=1，预建账号或重跑设 0。这组命令只覆盖少量 HTTP 接口。再用浏览器或自动化让未修改的 Web 客户端走 8080 |
| `runtime/python` | `python scripts/smoke_p2_signal.py --mode notify-only`、`python scripts/smoke_p3_backtest.py`、`python scripts/smoke_p3_paper.py`、`python scripts/smoke_p3_paper_signal.py` | 为第一条启动实际 runner；逐条核对脚本的 worker/账号/行情前置条件。显式设置隔离 API_BASE、PG_DSN、PG_DSN_APP、PG_DSN_SANDBOX 和对应测试角色，尤其 P2 脚本有远程默认回退。P3 脚本在本进程调用工作函数，与常驻消费者分开运行，以免争抢测试记录。检查实际产物和 SKIP 输出 |
| `apps/web` | `npm ci` 后 `npm run build` | 验证既有前端构建；以实际客户端流程补足 API、鉴权刷新、WS、流式聊天和 MCP 联调 |

**脚本结果的边界。** P2 的 `check_sandbox_permissions` 在一次事务内测试禁止读 `users` 和允许写 `signals`，第一次拒绝可使 PostgreSQL 事务进入失败态。若复现，记录该脚本的基线失败，在 `tests/compat/` 用独立事务或 savepoint 复验两个断言及外部 runner 链路。P3 脚本是组件冒烟；另启真实 runner、backtest、execution、fusion 进程，以 API 与行情输入驱动并观察库中终态，作为 AC-5、AC-7 的证据。

## 第 5 轮报告

在 `iterations/005/implementation-report.md` 记录 COMPLETED / PARTIAL / BLOCKED、任务与轮次、分支/原始和当前版本、原有改动及本轮归属、实施决策和偏离。对本轮问题、此前遗留与 AC-1 至 AC-7 给出实际命令、环境、测试样本、退出码、通过/失败/跳过数、SQL 观察或协议帧，并标注 PASS / FAIL / SKIPPED / ENV_BLOCKED。区分未运行、未编写和实际失败，说明剩余问题和恢复条件。脱敏证据保存到 `iterations/005/evidence/`。检查 `git status --short --untracked-files=all`、`git diff --check HEAD` 以及排除范围差异，更新本批次状态及当轮实施报告路径，交由评审者创建第 5 轮评审报告。不自动提交或推送。
