Prompt status: READY

# TradePulse Python 迁移 · 第 3 轮修复提示词

你是代理 B，任务 `2026-11-24-001-java-to-python`，规划来源 PIR，无 ACP，轮次 3。将任务根 `.` 映射为当前 `trade-pulse` checkout。批次 `pir/2026-11-24-001-java-to-python/`，此提示词位于 `iterations/003/`。目标是在公共 8080 用 Python 承接原 Java 后端，保障外部客户端、旧数据、现有 worker 兼容，并在隔离环境完成 Java→Python→Java 单写回切。

## 输入与基线

分支 `codex/java-to-python-migration`，原始和预期当前 HEAD 均为 `8e84954aba4c6ad494aefc87c6c8448e21fc0dfb`。规划时源码干净，前两轮实现均未提交。使用 `git rev-parse HEAD`、`git status --short --branch --untracked-files=all` 和本批次 state.yaml 核验。状态应为 `ITERATING / CHANGES_REQUESTED`、迭代 3；先读适用 AGENTS.md、项目规则、相关原始 Java、测试、plan.md、implementation-prompt.md、前两轮的实施/评审报告和第 2 轮修复提示词。保留本批次全部历史产物和以下已知实现改动，发生真实基线/归属冲突时报告 BLOCKED 并留存现场。

- `M README.md`
- `M deploy/tradepulse-backtest.service`
- `M deploy/tradepulse-execution-engine.service`
- `M deploy/tradepulse-fusion-engine.service`
- `M deploy/tradepulse-strategy-runner.service`
- `M docker-compose.yml`
- `M runtime/python/Dockerfile`
- `M runtime/python/pyproject.toml`
- `?? deploy/tradepulse-public-api.service`
- `?? docs/operations/python-public-api.md`
- `?? runtime/python/tests/compat/test_contract_coverage.py`
- `?? runtime/python/tests/conftest.py`
- `?? runtime/python/tests/test_public_api_auth.py`
- `?? runtime/python/tests/test_public_api_config.py`
- `?? runtime/python/tests/test_public_api_health.py`
- `?? runtime/python/tests/test_public_api_pg.py`
- `?? runtime/python/tests/test_public_api_security.py`
- `?? runtime/python/tests/test_public_api_transactions.py`
- `?? runtime/python/tradepulse_runtime/public_api/__init__.py`
- `?? runtime/python/tradepulse_runtime/public_api/auth_service.py`
- `?? runtime/python/tradepulse_runtime/public_api/config.py`
- `?? runtime/python/tradepulse_runtime/public_api/errors.py`
- `?? runtime/python/tradepulse_runtime/public_api/main.py`
- `?? runtime/python/tradepulse_runtime/public_api/middleware.py`
- `?? runtime/python/tradepulse_runtime/public_api/models.py`
- `?? runtime/python/tradepulse_runtime/public_api/router_auth.py`
- `?? runtime/python/tradepulse_runtime/public_api/router_health.py`
- `?? runtime/python/tradepulse_runtime/public_api/security.py`
- `?? runtime/python/tradepulse_runtime/public_api/store.py`

## 优先次序与退出条件

1. **交付缺少的业务。** 当前 100 个 Java method/path 中只有鉴权的 7 个有实现，另有两个 Actuator GET。将固定要求“正好缺 93 项”的测试改造为可随实现推进的覆盖清单；最终缺项为 0。分域补全行情与实时、策略/订阅/指标、Book、回测、PAPER/交易所、Agent/SSE/MCP 等，逐项绑定客户端身份、成功/失败、状态/格式、持久化和通知。为每个阶段追加可复核的前后对照数据。功能开发可与解除整栈环境依赖并行推进。
2. **继续修复 R3。** refresh 已按用户→会话顺序持锁。登录仍用无锁读取的密码、状态及版本签发 refresh；让登录签发与改密/注销遵守同一用户级事务次序，并基于持锁后的用户状态验密。用受控同步点、独立 PG 连接验证并发结束后的密码、版本和有效会话集合。保留现有双 refresh 及重复注册测试。
3. **保持配置语义。** Java JwtService 将原始密钥转为 UTF-8；普通临时密钥双向通过，含首尾空格的合法临时密钥对照两向均失败。拒绝缺失/全空白配置，保留有效原始字节。Spring Duration 的无单位 `60000` 为 60 秒，ISO `PT15M` 为 900 秒；候选分别得到 60000 秒和配置错误。使用原 Spring 类型生成夹具，验证 access/refresh 和配置单位、边界及 /login 的 expiresIn。原 pgJDBC 42.7.11 上 `ssl=true` 为 `verify-full`、`ssl=false` 为 `prefer`；显式 `sslmode` 优先。校准 psycopg 配置并在可控证书环境验证，避免降低已有连接校验。核实候选 Compose 对文档中的 API DSN、TTL、CORS 的有效传入与 Flyway 数据库选择；按 pgJDBC 42.7.11 实测值修订旧断言。
4. **启动与回切。** 保留已修复的 opt-in profile、缺密钥拒启动、libpq5 和最小无库故障处理。公共 systemd unit 当前只有互斥注释；落实服务冲突及停启顺序，实际演练单写切换，核对在途任务和认证记录。就绪检查应覆盖所需历史和业务表；单条 baseline 版本标记不能代替迁移完成，检查失败或残缺历史不会健康。文档先执行 migrate，再独立 validate；Compose/Flyway 验证空库、已有 V28、含历史数据的升级并提供镜像启动证据。
5. **闭合测试缺口。** 限测试使用专属隔离数据库，在写入与清理前核实实际目标；修正 test_public_api_pg.py 的 finally 对未初始化 tokens/rotated 的引用。补真实提交失败、登录/改密/全端退出并发和测试失败仍可清理的用例。用同一 ASGI loop 及同步点固定慢登录/health 回归。保留 UTF-8 72 字节上限，并对照 Java @Size 的 UTF-16 长度，覆盖非 BMP 口令。跨语言检查使用临时夹具，持久记录 PASS/FAIL，不保存密钥和令牌。
6. **证据及整体验收。** 复用已有 8091 运行时及真实 worker，用固定种子、隔离库、合成上游记录 API、WS 帧、SSE、MCP、四个通道和订单/持仓结果。环境不足时逐项标明，已经修复的 R2/R4/R8 等带入回归。全套的 OKX 错误码断言及 Windows 符号链接限制在原基线已出现，分开报告。

## 写入范围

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
- `runtime/python/pyproject.toml` 已提供 FastAPI、Uvicorn、psycopg 3、httpx 和 cryptography；包声明 Python >=3.11，镜像使用 3.12。沿用同一包，新增 `tradepulse_runtime.public_api.main:app` 在 8080 提供服务。内部 `tradepulse_runtime.main:app` 继续在 8091 承接转译和自定义指标 v1。复用既有 collector、strategy_runner、backtest、execution_engine 和 fusion_engine；保留用户源码的进程隔离与超时。
- `apps/web/vite.config.ts`、`apps/web/src/shared/http/client.ts`、`apps/web/src/features/markets/ws.ts` 及 `apps/web/src/features/agent/mcpSseClient.ts` 是黑盒客户端。以 Java 错误体 `code/message`、camelCase 字段、公开 ID、时间/币值序列化、HTTP 400 等为基准，客户端原样连通。MCP 由 `mcp/McpServerConfig.java` 注册，WS 由 `marketdata/ws` 注册。
- 根 `docker-compose.yml` 含 PostgreSQL 17 和四个可选 worker；`deploy/tradepulse-bootstrap.service` 当前运行 JAR，四个 worker unit 的启动顺序依赖它。A 股盘后任务已有 Python + systemd timer。`runtime/python/Dockerfile` 默认启动策略 runner，要为公共应用指定独立命令。

## 按顺序实施与验证

1. **固定参照。** 为 19 个控制器逐个建立 method/path/输入/身份/正反例/输出/副作用到测试的映射。数量为 Auth 7，行情及自选 26，两套内部 ingest 4，自定义指标 10，策略/订阅/Book/回测 26，PAPER/交易所 15，Agent 12，共 100。96 项位于 `/api/v1`，4 项位于 `/internal/v1`。另列 Actuator health/info、行情 WS 和 MCP 两种传输；Agent POST SSE 已算在 100 项内。用两份相同固定样本的隔离库做 Java/Python 对照；仅对随机 ID、动态时间等做有记录的对应映射，保留业务顺序、精度与状态断言。
2. **基础服务与身份。** 用 FastAPI/Pydantic 和 psycopg 的显式事务建立独立入口，连接的生命周期不阻塞 WS/SSE。实现 CORS 与错误适配、bcrypt、JWT HS256（sub/email/role/ver/iat/exp）、refresh 哈希/轮换/撤销、禁用用户、改密和版本失效。临时材料双向测试 BCrypt、令牌及既有 `execution_engine/secrets_crypto.py` 的 AES-GCM。映射 Java 与 worker 配置键、默认值、开关、单位；证据只记录配置名。新建一次性 `db-migrate` 入口（Compose 服务），固定与当前 Maven 解析兼容的 Flyway 版本并只读挂载原 SQL。验证空库、含旧数据的升级、V28 重跑、失败重试；公共进程启动不隐式第二次迁移。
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

## 可复验命令

在仓库根开始。基线和验收都只指向本次准备的测试资源；需通过环境提供的值请生成测试值。Java 参照需要 JDK 25、Maven 和支持 Testcontainers 的 Docker（测试 PG16）；另在 PG17 验证 Compose。规划机 PATH 上是 JDK 21，未发现 Docker CLI，内置 Python 3.12 未装项目测试依赖。使用合适的开发/CI 环境实际运行，并记录版本与退出码。

| 工作目录 | 命令 | 用途与判定 |
| --- | --- | --- |
| 根 | `mvn -pl tradepulse-bootstrap -am test` | 原始 Java 回归，保留测试计数与真实失败。需要抓样本时另起隔离配置的 `mvn -pl tradepulse-bootstrap spring-boot:run` |
| 根 | `docker compose config --quiet`；`docker compose run --rm db-migrate migrate`；`docker compose run --rm db-migrate validate` | 后两条是待实现的 Compose 接口。分别对空库、历史库、V28 执行，重复 migrate 并比对 schema history |
| `runtime/python` | `python -m pip install -e ".[dev]"`；`python -m pytest -q -ra` | 在测试虚拟环境安装，跑原有与新增测试。接入隔离 PG 和角色后单列 `python -m pytest -q -ra -m integration` 的执行、跳过数及原因 |
| `runtime/python` | `python -m uvicorn tradepulse_runtime.main:app --port 8091`；`python -m uvicorn tradepulse_runtime.public_api.main:app --port 8080` | 两个独立进程，后者为待交付入口；差分运行时把候选端口改为 8081 并使用另一测试库 |
| `runtime/python` | `python -m pytest -q tests/compat` | 新建此契约测试目录。针对两种实现和同样本库参数化，输出覆盖清单、HTTP/WS/SSE/MCP 差异以及回切结果 |
| 根 | `bash scripts/smoke-api.sh` | 准备 Bash、curl、python3，显式设置测试 BASE_URL、SMOKE_EMAIL、SMOKE_PASSWORD；新账号首次注册设置 SMOKE_REGISTER=1，预建账号或重跑设 0。这组命令只覆盖少量 HTTP 接口。再用浏览器或自动化让未修改的 Web 客户端走 8080 |
| `runtime/python` | `python scripts/smoke_p2_signal.py --mode notify-only`、`python scripts/smoke_p3_backtest.py`、`python scripts/smoke_p3_paper.py`、`python scripts/smoke_p3_paper_signal.py` | 为第一条启动实际 runner；逐条核对脚本的 worker/账号/行情前置条件。显式设置隔离 API_BASE、PG_DSN、PG_DSN_APP、PG_DSN_SANDBOX 和对应测试角色，尤其 P2 脚本有远程默认回退。P3 脚本在本进程调用工作函数，与常驻消费者分开运行，以免争抢测试记录。检查实际产物和 SKIP 输出 |
| `apps/web` | `npm ci` 后 `npm run build` | 验证既有前端构建；以实际客户端流程补足 API、鉴权刷新、WS、流式聊天和 MCP 联调 |

**脚本结果的边界。** P2 的 `check_sandbox_permissions` 在一次事务内测试禁止读 `users` 和允许写 `signals`，第一次拒绝可使 PostgreSQL 事务进入失败态。若复现，记录该脚本的基线失败，在 `tests/compat/` 用独立事务或 savepoint 复验两个断言及外部 runner 链路。P3 脚本是组件冒烟；另启真实 runner、backtest、execution、fusion 进程，以 API 与行情输入驱动并观察库中终态，作为 AC-5、AC-7 的证据。

## 第 3 轮交付

本轮在 `iterations/003/implementation-report.md` 新写报告；将可复验、脱敏证据保存在 `iterations/003/evidence/`。注明任务 ID、轮次、根目录、原始/当前提交、分支与逐文件归属，列出关键选择、与提示词偏离、尚未运行检查及原因、风险和恢复条件。为 AC-1 至 AC-7 与 R1 至 R9 的剩余项以及本次评审发现逐项列出 PASS / FAIL / SKIPPED / ENV_BLOCKED，附命令、版本、夹具、数量、退出码、批次内相对证据和评审重点。核对完整文件清单、git diff --check 和历史文档完整性。更新同一 state.yaml 的本轮状态及报告路径，无需新增批次或增加轮次；本轮评审报告留给代理 A。
