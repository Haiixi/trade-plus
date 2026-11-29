Prompt status: READY

# 第 6 轮修复提示词 · TradePulse 公共后端迁移

任务 ID 为 `2026-11-24-001-java-to-python`，轮次 6，来源 PIR，无 ACP。你是实施者 B，任务根目录为当前 TradePulse 仓库，批次位于 `pir/2026-11-24-001-java-to-python/`。目标是用 Python 承接公共 8080，兼容原 Java HTTP、实时传输、React、采集器、历史数据、身份与密文以及现有 worker，支持隔离环境的同库单写接管和回切。

## 编辑前核对

阅读本地适用项目规则、原始 `plan.md` 和 `implementation-prompt.md` 及 `iterations/005/` 下的第 5 轮修复提示词、实施报告、评审报告与证据。确认 `state.yaml` 的任务 ID、轮次 6、`ITERATING / CHANGES_REQUESTED` 和本修复提示词路径。原始干净基线为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`，当前分支 `codex/java-to-python-migration`，预期 HEAD 为 `5b55a52d94e4196ab6a0e2b4eeef5d395458dbba`。前三轮已提交，第 4、5 轮的预期源码工作树相对 HEAD 如下。另有本批次的状态、报告和证据，以及与本次交付无关的未跟踪目录 `.zcode/`、`runtime/python/tradepulse_runtime/quant/`。若身份、版本或意外文件的归属无法与交接记录核对，保留现场并报告 BLOCKED。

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

## 现有交付及优先修复项

当前已接入 22/100 个 Java HTTP 方法，health/info 另计。包括 7 个鉴权、标的/分类/策略各 2 个读方法、7 个自选方法、2 个自定义指标读方法。剩余 74 个公共和 4 个内部入口列于 `runtime/python/tests/compat/backlog.json`。空库 V1–V28、含历史策略/订阅/PAPER 订单的 V22 升级、V28 零迁移、校验和负例经过 PG16 实测。Java 账号、JWT、refresh 可在 Python 接续；Python 改密、新写分组与新旧令牌在同一个克隆库交回 Java 的样例也已通过。systemd 已有单条排序边，自选成员已批量读取。第五轮全量 370 通过、2 个未设置 worker PG_DSN 的跳过、1 个既有 OKX 文案断言失败。保留这些回归，补原始两端及客户端证据。

下表的 Python 业务文件位于 `runtime/python/tradepulse_runtime/public_api/`，表内 `tests/` 相对于 `runtime/python/`。各项均对照当前候选工作树。

| 等级 | 位置与实际影响 | 修复及验收 |
| --- | --- | --- |
| P1 | `main.py` 与 `tests/compat/backlog.json`。已接入的方法可从 OpenAPI 核对，78 个未实现。采集入库、重算、策略写入、PAPER 与 Agent 无法跑完。WS、聊天 SSE、两种 MCP 传输待交付。 | 完成剩余方法，逐个对照响应、持久化与通知，运行现有 React、采集器和常驻 worker。验收包含原始协议帧和回切观测。 |
| P1 | `docker-compose.yml:46`、`tests/test_public_api_deploy.py:19`、`config.py:158`。真实 Compose 渲染会丢弃旧的 `TRADEPULSE_PUBLIC_API_DSN`。只指定旧库地址时，API 配置检查成功，Flyway 和 API 均选择默认库。直接给 Settings 传旧变量的用例绕过了这个入口。配置比较还遗漏 libpq 的实际地址和省略库名时的用户默认值，也会拒绝部分同库别名。 | 在迁移或启动前兼容旧目标，或明确拒绝有冲突的配置。从 Compose 输出驱动测试，分别验证默认、仅旧变量、仅 JDBC、一致/冲突配置与不同角色，再由独立消费者确认收到 API 创建的任务。 |
| P1 | `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql:30`、`runtime/python/tradepulse_runtime/strategy_runner/engine.py:171`。在真实 PG16 用授权脚本创建的 runtime_sandbox 可读订阅，但查 custom_indicators 返回 SQLSTATE 42501。runner 会在执行有属主的活动策略前查询该表，即使策略未引用指标，也会在计算信号前中断。 | 在原方案允许的角色脚本中补足该查询所需的最小读取权限。以该角色运行同样本策略，确认生成信号，并用独立事务复核 users 等敏感表仍不可读。 |
| P1 | `tests/pg_isolation.py:47`、`:71`。随机 DDL 名及排他锁已实现。但非库所有者的超级用户仍可通过。Unix socket 和 TCP 访问同一 PostgreSQL 时，守卫可能给出不同身份。库名与 advisory lock 无法证明被选中的库确属本次测试。 | 使用测试夹具创建或能核验专属归属的临时库，按实际目标识别连接别名。覆盖非所有者、共享目标及两个并行测试运行，只清理本轮创建的对象。 |
| P2 | `router_watchlist.py:29`、`:50`、`:66`。在已鉴权的新建分组请求中，携带 JSON 的 `text/plain` 在 Java 返回 415，在 Python 返回 201 并持久化。JSON 排序值 `"8"`、`5.75` 在 Java 被接受为 8、5，在 Python 均为 400。布尔名称也被序列化成不同的字符串。 | 对创建、更新和添加成员按 Java 的消息转换器、校验与错误体对照媒体类型和标量转换。断言状态、响应字段及失败后的库状态。 |
| P2 | `custom_indicator_service.py:30`、`tests/test_public_api_custom_indicators.py:99`、`spring_binding.py:65`、`:78`。指标详情的 Java 控制器直接绑定 UUID，无效标识为 400，Python 返回 404。组号全角 １０ 在 JDK 对应 10，Python 拒绝。非标准 UUID 的分组溢出在两端可能解析为不同记录，例如 `0-10000-0-0-1`。 | 区分 Spring 参数绑定失败和业务查无记录，按 JDK 输入长度、各分组位宽和字符规则转换。对本人、他人、缺失和非法输入比较响应及实际选中的 ID。 |
| P2 | `router_marketdata.py:72`。整数分页的已报告样本对齐。对重复的字符串过滤条件，Spring 把 q 或 categoryId 的多个值用逗号连接，Python 只取第一个值，可返回不同的标的。 | 按目标参数类型处理多值，保留分页取首个值的规则，使用会改变结果集的样本对照两端查询。 |
| P2 | `store.py:289`。完整 V1–V28、缺表、版本 28.1 及带版本的失败记录均可辨别。加入 version 为 NULL 的失败迁移后，PG16 上 `schema_ready()` 仍返回 True。该 SQL 在检查 success 前排除了这类历史行。 | 对目标 schema 的全部失败记录做检查，单独从有效成功记录核对必需版本。添加无版本失败记录与成功重复迁移的回归。 |
| P2 | `config.py:123`、`:179`。隔离证书握手中，显式 `sslmode=REQUIRE` 在 pgJDBC 成功，在 Python 被 libpq 拒绝。合法 JDBC `currentSchema` 也不能原样交给 libpq。Spring 接受正总时长 `PT1M-30S`，Python 拒绝；Python 接受 Spring 拒绝的 `P1DT`。 | 对照实际驱动处理模式值和 schema 选择，验证生效的连接与就绪结果。按 Spring Duration 的合法及非法输入校准配置，保留常用亚秒值的修复。 |
| P2 | `tests/test_public_api_pg.py:297`、`:352`。已验证首个注销提交后旧令牌返回 401。发送请求前的屏障仍不能确定两次鉴权和锁的先后。最终会话计数已断言，版本计数仍缺独立连接验证。 | 控制鉴权完成、锁竞争与提交的顺序，分别验证登录与改密、刷新、全端注销的两种合法交错，并核对失效原因、有效会话与最终 token_version。 |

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

`deploy/`、Compose 和文档限本迁移的启动、依赖、操作与回切；第 5 轮已在隔离 PG16 证实指标读取缺权，允许在现有角色脚本做本次查询所需的最小授权。批次内保留原始规划和提示词，写入本轮状态、报告及 `evidence/`。Java 源码/原测试、POM、V1–V28 SQL、现存 Python worker/内部运行时源码、Web/静态 UI、其他批次、未实现的 v2 规格与敏感配置文件均排除。允许在 Python 测试中新建共享契约或跨服务测试。超出范围的源码缺陷单列归属；基线不符不得重置。生产环境操作、真实交易和删除旧服务源码不在本轮。

## 从哪里开始

- Java 入口 `tradepulse-bootstrap/src/main/java/com/tradepulse/TradePulseApplication.java`，该目录下以 `auth/marketdata/watchlist/indicator/strategy/subscription/book/backtest/paper/exchange/agent/mcp/web` 分域。对照 `src/test/java`（模块内）现有 52 个测试类。Java 25、Spring Boot 4.1.0、JPA/PostgreSQL/Flyway；三份 `tradepulse-bootstrap/scripts/create_runtime_*_role.sql` 独立授权。
- `runtime/python/pyproject.toml` 已提供 FastAPI、Uvicorn、psycopg 3、httpx 和 cryptography；包声明 Python >=3.11，镜像使用 3.12。沿用同一包的 `tradepulse_runtime.public_api.main:app` 在 8080 提供服务。内部 `tradepulse_runtime.main:app` 继续在 8091 承接转译和自定义指标 v1。复用既有 collector、strategy_runner、backtest、execution_engine 和 fusion_engine；保留用户源码的进程隔离与超时。
- `apps/web/vite.config.ts`、`apps/web/src/shared/http/client.ts`、`apps/web/src/features/markets/ws.ts` 及 `apps/web/src/features/agent/mcpSseClient.ts` 是黑盒客户端。以 Java 错误体 `code/message`、camelCase 字段、公开 ID、时间/币值序列化、HTTP 400 等为基准，客户端原样连通。MCP 由 `mcp/McpServerConfig.java` 注册，WS 由 `marketdata/ws` 注册。
- 根 `docker-compose.yml` 含 PostgreSQL 17 和四个可选 worker；`deploy/tradepulse-bootstrap.service` 当前运行 JAR，现有四个 worker unit 的 After 同时引用两个公共入口。A 股盘后任务已有 Python + systemd timer。`runtime/python/Dockerfile` 默认启动策略 runner，公共 API 在 Compose 中已指定独立命令。

## 按顺序实施与验证

1. **固定参照。** 为 19 个控制器逐个建立 method/path/输入/身份/正反例/输出/副作用到测试的映射。数量为 Auth 7，行情及自选 26，两套内部 ingest 4，自定义指标 10，策略/订阅/Book/回测 26，PAPER/交易所 15，Agent 12，共 100。96 项位于 `/api/v1`，4 项位于 `/internal/v1`。另列 Actuator health/info、行情 WS 和 MCP 两种传输；Agent POST SSE 已算在 100 项内。用两份相同固定样本的隔离库做 Java/Python 对照；仅对随机 ID、动态时间等做有记录的对应映射，保留业务顺序、精度与状态断言。
2. **基础服务与身份。** 用 FastAPI/Pydantic 和 psycopg 的显式事务建立独立入口，连接的生命周期不阻塞 WS/SSE。实现 CORS 与错误适配、bcrypt、JWT HS256（sub/email/role/ver/iat/exp）、refresh 哈希/轮换/撤销、禁用用户、改密和版本失效。临时材料双向测试 BCrypt、令牌及既有 `execution_engine/secrets_crypto.py` 的 AES-GCM。映射 Java 与 worker 配置键、默认值、开关、单位；证据只记录配置名。复用一次性 `db-migrate` 入口（Compose 服务），固定与当前 Maven 解析兼容的 Flyway 版本并只读挂载原 SQL。验证空库、含旧数据的升级、V28 重跑、失败重试；公共进程启动不隐式第二次迁移。
3. **行情。** 对照 `marketdata` 的查询、分类、自选、CSV/手动 A 股及加密同步、两套 ingest；分别按各入口的 HTTP 方法、`getRequestURI()` 路径（不含查询串）和原始 body 校验 HMAC，覆盖 nonce/时间窗、幂等重放、checkpoint 和完整 UTC 桶 OHLCV。初版用单进程服务以保持 nonce 防重放语义。按 Java 样本移植 MA/EMA/MACD/KDJ/RSI，核对预热、舍入、小数和边界。异步重算以数据库原子认领、独立事务持久化取消/心跳，覆盖重复提交、202/403/409、重启回收。`/ws/marketdata?access_token=…` 支持按 instrumentId/interval 订阅/退订和 candle/payload 帧。采集器 SQLite outbox 与现有 A 股 timer 按基线运行。
4. **策略与计算。** 移植策略、版本、订阅/执行配置、Book、回测任务及结果查询、自定义指标 CRUD、校验/转译/series 缓存及失效。按原边界调用内部 HTTP 或降级到隔离子进程，区分用户源码错误、超时和服务故障；V28/v1 为目标。以两端相同输入检查状态、历史兼容和回写。观察 Java 提交后发布 `candle_updated(instrumentId,interval,openTime)`、`strategy_changed(publicId,status)`、`backtest_job_created(publicId)`、`order_created(publicId)`；在另一连接观察提交/回滚。现有 runner 接收前两项并补扫，execution 接收 Python 发布的 `signal_created` 并轮询；backtest/fusion 轮询。用真实受限角色验证 runner 可按用户读取 `custom_indicators`；原授权脚本的 SELECT 清单缺此表。第 5 轮已以脚本创建的角色实证 42501，补必要读权限并验证敏感表仍不可读，报告修复前后差异。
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

## 复验命令及样本

从仓库根出发，在本轮专属隔离资源运行下表命令。Java 参照使用 JDK 25，PG16 用于差分，Compose 目标为 PG17。先用旧 DSN 单独存在与新变量的组合做真实 Compose 渲染，逐进程确认目标，再验证角色、应用入队和独立消费；全程使用临时测试凭证并关闭真实交易。保留第 5 轮成功的 TLS 主机名与失败的不匹配证书样本，以及大写 REQUIRE 的差异，用不同有效 schema 检查连接与实际查询。Java 与 Python 各使用固定输入的独立测试库，同库切换另用可丢弃的单写库。保留真实权限拒绝码与修复后的实际策略输出。对 78 个遗漏方法、独立协议和切换指标按原始验收逐项取证。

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

## 第 6 轮实施报告

把 `implementation-report.md` 写入 `iterations/006/`，证据保存到 `iterations/006/evidence/`。注明 COMPLETED / PARTIAL / BLOCKED、任务、轮次、分支与基线、工作区现状、原有和新修改归属、修复内容及偏离。对上表问题与 AC-1 至 AC-7 逐项记录实际样本、组件版本、工作目录、命令与退出码、通过/失败/跳过数、SQL 或协议输出和相对证据路径。按 PASS / FAIL / SKIPPED / ENV_BLOCKED 记录执行情况，将未编写用例、未运行检查与环境故障分开说明。核对 git 状态、排除范围和所有新增文件，更新本批次状态与实施报告路径，交由评审者生成第 6 轮评审报告。不自动提交或推送。
