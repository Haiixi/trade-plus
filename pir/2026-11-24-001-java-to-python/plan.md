# TradePulse 后端从 Java 迁至 Python

目标是让现有 Web、采集器和 MCP 客户端继续访问相同地址，让已有 PostgreSQL 数据、登录会话和 Python 工作进程可以直接接续。完成标志是停掉 Spring Boot 后整条业务链仍可用，并能在同一份兼容数据上演练回切。**本轮交付是规划和实施交接。**

## 工作区与基线

| 项目 | 已核验结果 |
| --- | --- |
| 任务 | 2026-11-24-001-java-to-python，目录 `pir/2026-11-24-001-java-to-python/`，第 1 轮 |
| 来源 | PIR 自行规划，用户未提供 ACP 方案 |
| Git | 任务根目录 `.` 为 `trade-pulse` 仓库。`git pull --ff-only origin master` 返回已是最新，从 `master` 创建并切换到 `codex/java-to-python-migration` |
| 版本 | `HEAD`、`origin/master`、`FETCH_HEAD` 均为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb` |
| 文件归属 | 拉取与建分支时工作区干净。本轮生成 `plan.md`、`implementation-prompt.md`、`state.yaml`，均在本批次下。业务源码改动为零 |
| 核验范围 | 静态核对源码、Git、SQL、前端调用、测试和部署入口。现有 Java 有 52 个 `*Test.java`，Python 有 28 个 `test_*.py`。本轮没有运行服务、业务测试或数据库联调 |

## 当前系统实际如何运行

| 边界 | 代码和消费者 | 迁移时要保住的行为 |
| --- | --- | --- |
| 公共服务 | 根 `pom.xml` 的 JDK 25、Spring Boot 4.1.0；`tradepulse-bootstrap` 是唯一 Maven 子模块。`apps/web/vite.config.ts` 将客户端请求代理到 8080 | 19 个控制器、100 个方法映射，其中 96 个在 `/api/v1`、4 个在 `/internal/v1`；另有 `/actuator/health`、`/actuator/info` 和非 Controller 协议 |
| 账户和交易 | Java 的 `auth`、`exchange`、`paper`、`backtest`、`book`、`strategy`、`subscription`；Python 的 `execution_engine`、`fusion_engine`、`backtest`、`strategy_runner` | Java 承接用户授权、管理与入队，现有 worker 消费数据库状态。API 写入格式决定历史会话、风险规则、回测、下单及回切能否工作 |
| 行情与指标 | `marketdata/ingest`、`marketdata/job`、`marketdata/ws`、`indicator/service/IndicatorRuntimeClient.java`；外部采集器 `marketdata_collector` 和 A 股盘后 Python 脚本 | 两套采集协议、CSV/手工同步、检查点、OHLCV 聚合、内置指标、异步重算、LISTEN → WS；采集端有 SQLite outbox。A 股实际定时导入由 systemd timer 触发，`CnPostMarketJob` 目前只记日志 |
| 内部计算 | `runtime/python/tradepulse_runtime/main.py` 的 8091 FastAPI，独立转译/指标接口；`strategy_runner` 有独立执行边界 | 运行时契约版本为字符串 `"1"`；服务不可用时按现有客户端语义降级到子进程。用户源码仍在受限执行环境运行 |
| Agent / MCP | `agent/api/AgentController.java`、`agent/service/AgentToolService.java`、`mcp/McpServerConfig.java`，由 Web 和 MCP 客户端使用 | 会话/消息、账号级模型设置、工具调用、POST 流式回答；`/mcp` Streamable HTTP 和 `/sse` + `/message`。`AgentApiTest` 的工具数断言为 52，逐项核对工具 schema 和授权 |
| 存储与部署 | `tradepulse-bootstrap/src/main/resources/db/migration/` 中 V1–V28，Spring 启动时执行 Flyway；三个 `create_runtime_*_role.sql` 在迁移链之外。根 Compose 是 PG17 加四个可选 worker；Java 由 `deploy/tradepulse-bootstrap.service` 启动 | Java 的集成测试使用 PG16 Testcontainers。验证覆盖历史库、角色和相同事务边界。四份 worker unit 当前引用 bootstrap，现有 Python 镜像默认运行策略 runner |

100 个映射按迁移工作量分布如下。Agent 的聊天 SSE 已计入 12 个 Agent 映射，WS、MCP 和 Actuator 另计。

| 控制器组 | 方法数 |
| --- | ---: |
| Auth | 7 |
| Instrument 2、Candle 1、Category 7、CnTrend 1、Sync 2、Import 1、Indicator 5、Watchlist 7 | 26 |
| 旧 Binance Futures ingest 2、通用 Crypto ingest 2 | 4 |
| CustomIndicator | 10 |
| Strategy 8、Subscription 5、StrategyBook 7、Backtest 6 | 26 |
| Paper 10、ExchangeConnection 5 | 15 |
| Agent | 12 |

## 目标结构与取舍

- **复用 Python 包，分开两个服务入口。** 在 `runtime/python/tradepulse_runtime/public_api/` 建公共 FastAPI 应用，选用镜像已经使用的 Python 3.12、FastAPI/Pydantic、psycopg 3；延用包发现规则 `tradepulse_runtime*`。内部 8091 及长驻 worker 各自运行。合并进内部应用虽然少部署一个进程，却会把内部计算接口、权限和失败范围带到公共端口。
- **迁移数据库访问，保留数据库。** 用参数化 SQL、显式事务和 `Decimal` 对照当前 JPA/原生 SQL，按用例加薄的数据访问层。在部署中用一次性 Flyway 运行器读取原 V1–V28，版本按 Maven 解析结果固定。公共 API 和 worker 可在无 JDK 的环境运行；Flyway 工具自身可能包含 JVM。改用 Alembic 需要处理历史校验和与双迁移所有权，本次选择沿用已执行的迁移链。
- **分模块开发，在一个入口切写流量。** 并行验证使用不同端口、相同种子的独立数据库；初期公共 API 用单进程，匹配现有 nonce 与任务协调模型。重算用持久化状态和数据库原子认领，异步执行使用独立事务。影子比对只放行无副作用读操作，同一采集批次、任务或订单始终只有一个写入方。
- **范围假设。** 前端保留 React/Vite，部署交付包含 Python 公共服务和回切说明；Java 源码和历史 SQL 保留作行为参照。指标 MTF、markers/bands/levels、contractVersion 2 和 V29 是最新提交中的设计草案，当前运行基线为 V28/v1。生产切流、物理删除 Java、全面取消一次性迁移工具的 JVM 依赖属于独立决定。

## 实施顺序与逐步验证

| 顺序 | 可交付内容 | 退出条件 |
| --- | --- | --- |
| 1　冻结基线 | 从 19 个 Controller、SecurityConfig、异常映射、WS/MCP 配置和前端调用形成可执行的契约清单。建立两套隔离 PG 的最小固定样本，包含两个用户、历史会话、策略/订阅、K 线、密文、订单与回测。固定时钟/行情/LLM/交易所替身 | 100 个映射都能追溯到源方法、输入、预期和测试；Java 先产出可回放的 HTTP、帧、事件和 SQL 观测结果。动态 ID 建映射，时间/随机值只归一化非业务部分 |
| 2　新入口、数据库和鉴权 | 创建 `public_api.main:app`、配置、生命周期、连接管理、错误处理、CORS、健康端点和鉴权。映射现有环境变量名及时间单位；实现 bcrypt、HS256、refresh、版本撤销、用户范围和 AES-GCM 读取。添加独立迁移运行器和启动顺序 | 两端 health/info 与 8091 health 可测；空库、含旧数据的升级库和现有 V28 通过校验；双向签发/解密及并发 refresh 重用通过。用 `AuthIntegrationTest`、`JwtAuthenticationFilterTest`、`SecretCryptoTest` 交叉检查 |
| 3　行情到推送 | 移植行情查询、分类、自选、CSV、A 股/加密同步、两套 ingest、checkpoint、聚合、内置指标、任务与 WS。按各入口的方法、`getRequestURI()` 路径（不含查询串）和原始 body 校验 HMAC。UTC 聚合、价格精度、错误状态及重算取消按 Java 样本固定 | 回放重复/迟到/缺段数据，核对 candles、indicators、checkpoint、任务状态、`candle_updated` 和 WS 帧；进程重启后任务和订阅可恢复到基线约定状态。对照 `CandleAggregatorTest`、各计算器、`RecomputeApiTest`、`CandleNotifyListenerApiTest` |
| 4　策略、订阅、指标与计算 | 迁移策略源码/版本、订阅的执行配置、自定义指标 CRUD/校验/转译/series 缓存、Book 与回测生产/查询。复用 8091 和既有 worker，对照实际 HTTP 与子进程的错误分类及超时 | `strategy_changed` 与 `backtest_job_created` 按约在提交后可见；同一固定行情得到一致的策略信号、融合决议、回测结果；测有/无 8091、错误源码和多用户同名指标。旧策略执行配置入口的 400 引导保留 |
| 5　资金、风控与外部连接 | 迁移 PAPER 账户/统计/风险规则、订单/撤单、交易所连接及校验。以原 worker 验证成交、余额、持仓、幂等与归属，复用兼容的 `execution_engine/secrets_crypto.py` | `clientOrderId` 同账户重试返回原单，跨账户重复 409；金额 JSON 类型及去尾零与 Java 一致；LIVE LIMIT 400、禁用开关、凭证脱敏及交易所失败路径用本地替身核对 |
| 6　Agent、SSE、MCP | 迁移账号级设置、LLM 调用、会话、消息、工具及两种 MCP 传输。REST 和 MCP 共用工具实现和当前用户上下文。用可控上游回放流式片段、工具回调及错误 | 两种 MCP 客户端完成握手、列工具和有授权的调用；SSE 解析命名事件 `session/process/answer_delta/done/error`、终态和断连；跨用户会话读写与工具权限对照 Java |
| 7　交付和演练 | 为 Compose 显式指定 API 进程和迁移任务，提供 systemd 入口与四份 worker 的兼容依赖，更新启动/回切文档。保留旧制品、配置映射、数据库历史和采集 outbox | 在隔离环境跑完整回归、实测一次 Java→Python→Java，核对回切后新旧数据。每项验收附命令、差异、计数和证据 |

**事件对照。** Java 提交后发布 `candle_updated(instrumentId, interval, openTime)`、`strategy_changed(publicId, status)`、`backtest_job_created(publicId)`、`order_created(publicId)`。策略 runner 监听前两项并补扫，执行引擎监听 Python 发布的 `signal_created` 并轮询；回测和融合实际走轮询。用独立数据库连接捕获事件，并用真实 worker 验证结果，涵盖回滚、重复投递及重启。

## 验收与回切

- [ ] **AC-1 HTTP 和前端兼容**　逐项覆盖基线的 100 个 HTTP 方法映射，另测 health/info。基于相同样本比较成功和适用的失败响应、状态码、媒体类型、字段名/类型、空值、分页与顺序；React 客户端在 8080 完成登录、行情、策略、PAPER 与 Agent 流程。
- [ ] **AC-2 历史身份与密文互通**　用临时测试材料验证 Java→Python 和 Python→Java 的 bcrypt、HS256 JWT、refresh 轮换/撤销、改密后的 tokenVersion、AES-GCM 交易所及 Agent 密文；两个用户交叉访问和失效令牌符合 Java 行为。
- [ ] **AC-3 数据库和工作进程兼容**　空库迁至 V28，含历史策略/订阅/订单的升级样本迁至 V28，既有 V28 重跑零项；Flyway validate、校验和、约束与查询通过。实际角色执行工作流并验证权限界限。对四个 Java 发布通道分别验证提交可见、回滚静默和载荷。
- [ ] **AC-4 行情和重算可重放**　为旧 Binance Futures 和通用 Crypto 接口分别按各自方法、URI 路径和原始请求体签名，用相同样例对照 Java/Python 响应；错误签名、过期、nonce 重用和重复批次处理符合 Java。缺 bar、跨 UTC 桶、周/月边界、重复/迟到 bar、指标预热与舍入逐条对照。重算覆盖入队幂等、互斥、心跳、取消、过期回收和进程重启。
- [ ] **AC-5 交易与计算闭环**　用现有 Python worker 和隔离库跑策略→信号、回测、信号→PAPER 订单→成交/持仓及 Book 融合，核对结果、幂等键、金额与归属；自定义指标 v1 验证、转译、计算、缓存失效与隔离降级均有样本。LIVE 分支仅以本地替身验证禁用开关、拒单与风险限制。
- [ ] **AC-6 实时协议与 Agent 工具兼容**　验证 WS 鉴权、订阅、退订、重连及K 线推送的原始帧；验证 POST SSE 的命名事件、终态、错误与断线清理；MCP 两种传输均跑 initialize、tools/list 与 tools/call，对照工具名、schema、权限、会话隔离和代表性读写结果。
- [ ] **AC-7 独立启动与回切**　隔离环境停 Java 后，由 Python 独立承接公共 8080，8091 与各 worker 正常；重放后再切回 Java，旧令牌、历史和 Python 新写记录可用。记录切换前后积压、重复订单/信号、错误率、延迟、WS/SSE 重连及未完成任务，有命令、脱敏输出和明确结果。

演练使用相同种子的两份数据库做差分；回切演练单独使用同一份可丢弃的库。先记录队列水位、最后已确认的采集检查点及订单状态，暂停新写入并等待在途事务/重算可交接，再移交 8080 和消费所有权。切换后核对健康、鉴权、事件滞后、金额与持仓、错误/延迟相对基线；出现越权、重复下单、金额或状态差异、关键协议不可用即停止放量。回切时排空 Python 写入、接回 Java、重连长连接、从原检查点恢复，核对在途任务可见且可继续。保留数据库写入及 Flyway 历史，不执行降库。生产阈值和窗口由上线时按实测基线确定。

## 证据、依赖与实施边界

- 实施前没有待用户拍板的设计问题。基线测试需要 JDK 25、可用的 Docker/Testcontainers、PG 与 Python 项目依赖。本机当前 PATH 指向 JDK 21，未找到 Docker CLI；可用的内置 Python 3.12 缺少 pytest、psycopg、FastAPI。实施时可在满足条件的环境生成基线并随批次交接。没有证据的项目标明 `ENV_BLOCKED` 或 `SKIPPED`。
- **已知基线差异。** `strategy_runner/db.py` 按用户读取 `custom_indicators`，而 `tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql` 的 SELECT 清单未含该表。现场授权未知。先在隔离库用原始角色复现；确需补权时只为该查询开放必要的读权限，复核敏感表仍不可读。保留修复前的基线及修复后的验证，单独注明差异。
- 现有 P3 冒烟脚本会在自身进程内调用回测或成交函数，回测缺 K 线时还可能跳过。先用固定数据跑组件冒烟，再独立启动真实 worker 验证进程间闭环。P2 的角色断言共用一次事务；若预期的拒绝令后续语句失败，应另用独立事务核实权限并记录脚本基线。
- 实施可写 `public_api/`、Python 测试和打包配置、部署模板、README、`docs/operations/`、上述角色脚本（仅在实证需要时）及本 PIR 批次。现有 Java 源码、SQL 迁移文件、worker 算法、Web 客户端与 v2 设计均作为参照。完整路径和命令见同批次 [实施提示词](implementation-prompt.md)。
- 本阶段原始证据可从仓库复查：[Java 启动模块](../../tradepulse-bootstrap/pom.xml)、[现有 Python 包](../../runtime/python/pyproject.toml)、[V28 数据库脚本](../../tradepulse-bootstrap/src/main/resources/db/migration/V28__custom_indicators.sql)、[Vite 代理](../../apps/web/vite.config.ts)、[部署入口](../../deploy/tradepulse-bootstrap.service)、[指标 v2 草案](../../docs/superpowers/specs/2026-11-22-indicator-output-contract-mtf-design.md)。
