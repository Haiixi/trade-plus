# TradePulse

C 端交易与投研：A 股 + 加密货币，覆盖行情、信号、多策略融合、回测、模拟盘与加密实盘。同仓含 Java 后端与 `apps/web` 鉴权壳。

---

## 1. 范围

```text
行情 → 信号 →（可选融合）→ 回测 / 模拟盘 / 实盘
```

| 能力 | A 股 | 加密 |
| --- | --- | --- |
| 行情 | 主源待定，兜底同花顺 API | Binance / OKX（平台公共行情） |
| 信号 / 策略 / 融合 / 回测 / 模拟盘 | ✅ | ✅ |
| 实盘 | ❌（后续券商） | ✅ 现货+合约；用户自有 API Key；MAINNET+TESTNET |

---

## 2. 技术底座（定稿）

| 层 | 选型 |
| --- | --- |
| Java | JDK 25、虚拟线程、Spring Boot 4.1、Maven |
| 持久化 | PostgreSQL + Spring Data JPA + Flyway |
| 推送 | WebSocket + SSE；应用内事件；无 Redis/MQ |
| Python Runtime | 常驻 FastAPI Worker（HTTP）；事件驱动 SDK；进程隔离跑策略 |
| Java↔Python | 内网 HTTP JSON；Python 直连 PG 写回测结果 |
| 密钥 | 应用层 AES-GCM 加密存 PG |
| 交易所 | Binance/OKX REST+WS（Java Adapter）；用户 Key 仅 Java 签名 |
| A 股 | Adapter 接口 + 同花顺兜底 |
| Agent | 同进程 Streamable HTTP MCP Server（JWT）+ Agent HTTP / tool-calling |
| Python 工具链 | Python 3.12、`uv` + `pyproject.toml` |

**职责**

| 侧 | 负责 | 不负责 |
| --- | --- | --- |
| Java | 行情、交易所 Integration、风控、下单、编排、查询、Agent/MCP；信号落库 | 策略解析、回测运算、回测结果写入 |
| Python | DSL 转译、策略执行、信号/融合/回测运算、回测结果写库 | 用户交易所密钥、真实下单 |

```text
Client/Agent → Java SB4 → PostgreSQL
                 ↓ HTTP
           FastAPI Worker → PG（回测写）
                 ↓ spawn
           Strategy Process（沙箱）
```

---

## 3. 领域要点

- **Instrument** — A 股 / 加密（现货+合约）
- **Strategy** — 动态新增；`PYTHON` 或 DSL；版本含源码 + 转译 Python
- **StrategyBook** — 同资产线融合；可编排 FusionPolicy
- **Backtest** — 随行情由 Python 刷新写库；Java 只读
- **ExchangeConnection** — 用户 Binance/OKX；加密存储；禁提现
- **Order/Fill** — 归因 `strategyId` / `bookId`

DSL 顺序：`PINE_LIKE` → `TDX_LIKE` → `MAI_LIKE` → `EASYLANGUAGE_LIKE` → `THINKSCRIPT_LIKE` → `AFL_LIKE` → `TB_LIKE`

---

## 4. 仓库结构

```text
tradepulse-bootstrap/     # Spring Boot 启动模块
runtime/python/           # FastAPI Worker + Strategy SDK
apps/web/                 # Vite React + Capacitor（P0.5 起）
docker-compose.yml        # 本地 PostgreSQL
```

仓库名：`trade-pulse`。  
包边界：`auth` · `marketdata` · `strategy` · `subscription` · `backtest` · `execution` · `exchange` · `agent` · `mcp` · `api`

分支状态与冻结说明见 [docs/operations/branch-status.md](docs/operations/branch-status.md)。

---

## 5. 分期路线

| 阶段 | 目标 | 验收 |
| --- | --- | --- |
| **P0** | 工程骨架 | Java/Python health；Flyway 可跑；PG 可连 |
| **P1** | 统一行情 + 分类 + 指标 + 自选 | A 股 CSV/SQL + 加密 sync；K 线指标；自选；WS；前端隐藏注册 |
| **P2** | 策略发布 + 事件驱动信号 | 保存 Python 策略 → bar → 信号入库 |
| **P3** | 回测刷新 + 模拟盘 | 回测随 candle 更新；PAPER 成交 |
| **P4** | 用户 API + LIVE + 融合/Agent | 绑 Key 下单；Agent 只读查询 |

DSL 高兼容与同花顺 Adapter 在 P2 后按序增量，不阻塞主链路。

---

## 6. 本地启动

### 后端（Java + Postgres）

```bash
docker compose up -d
mvn -pl tradepulse-bootstrap spring-boot:run
```

可选 Python Worker：

```bash
cd runtime/python && source .venv/bin/activate && uvicorn tradepulse_runtime.main:app --host 0.0.0.0 --port 8091
```

Health：

- Java：`http://localhost:8080/actuator/health`
- Python：`http://localhost:8091/health`（期望 `contractVersion=1`）

首次 Python：`cd runtime/python && python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"`

### Runtime worker

本地/现网除 Java API 外，Python 侧有长驻或按需 worker（均在 `runtime/python` 目录、`pip install -e ".[dev]"` 后启动）：

| 进程 | 命令要点 |
| --- | --- |
| collector | `python -m tradepulse_runtime.marketdata_collector.main`（或 `tradepulse-crypto-marketdata-collector`；见 [数字货币采集器](docs/operations/binance-futures-collector.md)） |
| strategy_runner | `python -m tradepulse_runtime.strategy_runner.main` |
| backtest | `python -m tradepulse_runtime.backtest.main` |
| execution_engine | `python -m tradepulse_runtime.execution_engine.main` |
| fusion_engine | `python -m tradepulse_runtime.fusion_engine.main`（`FUSION_POLL_SEC` 默认 5；`FUSION_WEIGHT_THRESHOLD` 默认 0） |

**Compose 一键（本地）：** `docker compose --profile workers up -d`（见根目录 `docker-compose.yml`）。

**现网 systemd 模板：** `deploy/tradepulse-strategy-runner.service`、`tradepulse-backtest.service`、`tradepulse-execution-engine.service`、`tradepulse-fusion-engine.service`（需 `PG_DSN` 等写入 `/etc/tradepulse/tradepulse.env`；execution engine 需 `TRADEPULSE_INTERNAL_TOKEN`，与后端同值）。环境变量示例文件（后端与 Python 服务，含阶梯评估周期等可选项，只放占位符）：[deploy/tradepulse.env.example](deploy/tradepulse.env.example)。

**DSN 角色：** `runtime_sandbox`（runner）、`runtime_backtest`（回测）、`runtime_executor`（模拟盘 engine）。角色 SQL 见 `tradepulse-bootstrap/scripts/create_runtime_*_role.sql`；**未建角色时**可用 app DSN（`tradepulse:tradepulse@…`）冒烟，隔离权限断言会 SKIPPED。

**升级后（P3.6+）：** 若 `runtime_executor` 角色**已存在**，Flyway 应用 V11 后请**重新执行** [`create_runtime_executor_role.sql`](tradepulse-bootstrap/scripts/create_runtime_executor_role.sql)（`psql … -v executor_password='…' -f …`），为既有角色补齐 GRANT（`signals` / `strategies` SELECT、`orders` INSERT 等）。`GRANT` 语句幂等，可安全重复执行。

### 前端（Web Shell）

```bash
cd apps/web && npm install && npm run dev
```

浏览器打开 `http://localhost:5173`。默认 `VITE_API_BASE_URL=http://localhost:8080`（见 `apps/web/.env.development`）。

手机 / 窄屏：≤820px 使用底栏（行情/自选/策略/AI/模拟/账户）+ 顶栏任务入口 + 汉堡抽屉（含策略组合等）；市场切换保留在顶栏。详见 [手机壳层设计](docs/superpowers/specs/2026-08-15-web-mobile-shell-design.md)。

首期以浏览器验收。Capacitor 配置已占位；原生壳后续：`npm run build && npx cap add ios|android`。

### 鉴权（P0.5）

Flyway `V2__auth.sql` 建表并插入种子用户。

| 邮箱 | 密码 |
| --- | --- |
| `guojiawei@tradepulse.local` | `123456` |

```bash
# 登录 → 200 + accessToken / refreshToken
curl -s -X POST http://localhost:8080/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"guojiawei@tradepulse.local","password":"123456"}'

# 当前用户（Bearer accessToken）
curl -s http://localhost:8080/api/v1/auth/me \
  -H "Authorization: Bearer <accessToken>"
```

完整端点见 [Auth API](docs/superpowers/api/2026-08-01-user-auth-api.md)。P1 起前端隐藏注册；后端 `POST /api/v1/auth/register` 仍可用作运维入口。

### 本地 API 冒烟

Java 已启动后，对只读业务接口做登录探测（失败非零退出）：

```bash
# 默认 BASE_URL=http://localhost:8080，账号为种子用户
./scripts/smoke-api.sh

# 或指定账号；SMOKE_REGISTER=1 时先 POST /api/v1/auth/register
BASE_URL=http://localhost:8080 SMOKE_EMAIL='you@example.com' SMOKE_PASSWORD='secret12' SMOKE_REGISTER=1 ./scripts/smoke-api.sh
```

环境变量：`BASE_URL`、`SMOKE_EMAIL`、`SMOKE_PASSWORD`、可选 `SMOKE_REGISTER=1`。文档：[设计](docs/superpowers/specs/2026-08-15-ops-smoke-api-design.md) · [API](docs/superpowers/api/2026-08-15-ops-smoke-api-api.md)

**CORS：** 已允许 `http://localhost:5173`（及 `127.0.0.1:5173`），供 `apps/web` 本地联调。

### 统一检查脚本（`scripts/ci.sh`）

一次跑齐后端、前端、Python 三段检查（也可只跑一段）；每段在子 shell 内切到自己的目录执行，不改变调用者当前目录，任一段失败立即非零退出。

```bash
./scripts/ci.sh            # 等同 all：按 backend → frontend → python 顺序跑
./scripts/ci.sh backend    # 只跑后端
./scripts/ci.sh frontend   # 只跑前端
./scripts/ci.sh python     # 只跑 Python
./scripts/ci.sh --help     # 用法
```

| 段 | 执行内容 | 前置条件 |
| --- | --- | --- |
| `backend` | `mvn -pl tradepulse-bootstrap test`（仓库根） | Docker（Testcontainers 起 PostgreSQL）、足够内存；测试上下文缓存上限已在 `tradepulse-bootstrap/src/test/resources/spring.properties` 固化为 8，无需再传 `-DargLine`。引擎契约测试 `PaperMarginEngineContractTest` 另需装好依赖的 Python 解释器：默认取仓库内 `runtime/python/.venv`，可用环境变量 `PAPER_ENGINE_PYTHON` 指定；缺解释器时该测试跳过，不算失败 |
| `frontend` | `npm run lint`、`npm run build`、`node --experimental-strip-types --test tests/*.test.ts`（`apps/web`） | Node 22；已 `npm install` |
| `python` | `python -m pytest -q`（`runtime/python`） | Python 3.12 与 pytest；脚本优先使用仓库内的 `runtime/python/.venv`（存在时），否则用 PATH 上的 `python`，也可用环境变量 `CI_PYTHON` 指定 |

### 行情（P1）

- Flyway：`V3__marketdata` / `V4__watchlist` / `V5__indicator_recompute_jobs`；**V24** recompute 心跳列 `heartbeat_at`
- 加密：`POST /api/v1/marketdata/sync/crypto`（可选 `productType=SPOT|SWAP`；SWAP 走 Binance `fapi`；支持 `5m|15m|1h|4h|1d|1w|1M`）；A 股：`POST /api/v1/marketdata/import/csv` 或 SQL 直灌后 `POST .../indicators/recompute`
- `POST /api/v1/marketdata/indicators/recompute/{jobId}/cancel` 可取消进行中的指标重算；RUNNING 心跳超时（`TRADEPULSE_RECOMPUTE_STALE_RUNNING_TIMEOUT`，默认 10m）的任务在下次入队时自动置 FAILED，不再永久 409
- 新 K 线落库（采集器 ingest / CSV / 手动 sync）经 `pg_notify('candle_updated')` 由 `CandleNotifyListener` 转发给 `/ws/marketdata` 订阅端（`TRADEPULSE_CANDLE_NOTIFY_LISTENER_ENABLED` 可关）
- 数字货币增量：东京节点采集实例按 `venue+productType` 部署，**2026-09 精简后仅保留 Binance SWAP（BTC/ETH）一个实例**（曾为 4 实例，OKX/现货停采，历史数据清理见 [`docs/operations/crypto-instrument-trim.md`](docs/operations/crypto-instrument-trim.md)）；每 5 分钟 REST 对账并用 WebSocket 接收收盘事件；主服务聚合 `15m` 至年线，部署见 [`docs/operations/binance-futures-collector.md`](docs/operations/binance-futures-collector.md)
- A 股退市标的：`scripts/mark_delisted_cn_instruments.sql` 按「180 天无日 K」打 `DELISTED` 标记，行情列表默认过滤（不物理删除）
- A 股日线增量：盘后自动拉取 Sina 日线，通过 staging + 条件 upsert 写入；供应商 CSV 可手工回退，运行统计落 `cn_marketdata_sync_runs`，部署见 [`docs/operations/cn-marketdata-incremental.md`](docs/operations/cn-marketdata-incremental.md)
- 前端：行情总览 / K 线分析 / 自选；账户页低调 CSV 与指标重算；K 线页指标经下拉选择（主图 MA/EMA/BOLL 多选、副图 MACD/KDJ 单选；分时挂 MACD 副图并联动），OHLCV 为图内浮动 legend；指标别名中 EMA 已是独立序列（非 MA 归并）
- 文档：[设计](docs/superpowers/specs/2026-08-02-p1-marketdata-watchlist-design.md) · [API](docs/superpowers/api/2026-08-03-p1-marketdata-watchlist-api.md) · [计划](docs/superpowers/plans/2026-08-03-p1-marketdata-watchlist.md)

### 自定义指标（2026-10，Phase I）

- Flyway **V28** `custom_indicators`；`/api/v1/custom-indicators` CRUD + `POST /validate` 试跑 + `GET /{publicId}/series`（参数按 META schema 装配，走 query 参数）
- 契约：`META`（overlay/warmup/params/series）+ `compute(ctx)` Python 源码；计算走 Python Runtime 白名单沙箱（禁 import、禁 dunder 属性访问、`INDICATOR_EXEC_TIMEOUT` 默认 5s），HTTP（`TRADEPULSE_RUNTIME_TOKEN` 共享密钥）优先、子进程兜底；保存时三层校验（ast → META 结构 → 合成数据试跑），失败实体保留为 `ERROR` + `last_error`
- 前端 `/indicators` 管理页：**基础指标**（内置 6 个目录，只读，`GET /api/v1/custom-indicators/builtins`，含主/副图分类与可编辑参数规格）+ **自定义指标**（CRUD，CodeMirror 编辑器 + 「试一试」+ 新建时主/副图选择同步改写 META overlay）；**指标复制**：基础指标按改参渲染参数化 Python 模板（`GET /builtins/{key}/template`）、自定义指标克隆源码改默认参数；K 线页主图/副图选择器分组「基础/自定义」（副图含 RSI），参数面板（localStorage 记忆），通用渲染 line/histogram（主图 histogram 用独立底部轴）
- **指标转译（Pine v5）**：`POST /api/v1/custom-indicators/transpile`（AUTO/PINE_V5，不落库）——指标页「导入转译」粘贴 Pine Script v5 源码 → 规则引擎转译为自定义指标 Python 源码（元素级语义、input.* 参数化、ta./math. 子集、plot/hline 输出）→ 编辑器预览（降级提示）→ 保存走三层校验；子集外构造（if/for/var 状态/strategy/request.security）报错带行号；TDX/LLM 通道见 Phase B
- 使用说明：[docs/guides/custom-indicators-usage.md](docs/guides/custom-indicators-usage.md)
- 文档：[转译设计](docs/superpowers/specs/2026-10-14-indicator-transpile-design.md) · [转译 API](docs/superpowers/api/2026-10-14-indicator-transpile-api.md) · [指标设计](docs/superpowers/specs/2026-10-10-custom-indicators-design.md) · [指标 API](docs/superpowers/api/2026-10-10-custom-indicators-api.md) · [计划](docs/superpowers/plans/2026-10-10-custom-indicators.md)

### 策略/信号（P2）

- 策略是**基建库**（名称、资产类别、方言、源码）；**不再**在创建时绑定标的/周期。模拟盘「策略订阅」挂载到 `instrumentId`+`interval` 并配置 PAPER/LIVE 执行。
- 方言：`PYTHON`（直跑）| `PINE_SCRIPT` / `PINE_LIKE`（子集转译）| `AISCRIPT`（JSON IR 转译）；转译结果存 `strategy_versions.executable_source`（Flyway **V23**）
- Flyway：`V7__strategy`（strategies / strategy_versions / signals）；**V22** `strategy_subscriptions` + `signals.subscription_id`（既有策略 backfill 一条订阅）
- **Deploy：** V7 应用后、启动 strategy runner 前，由 CREATEROLE 角色执行 [`tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql`](tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql)（`psql ... -v sandbox_password='...' -f ...`）。**V22 后重跑** sandbox / executor 角色脚本以补 `strategy_subscriptions` SELECT。
- **Runner（长驻）：**

  ```bash
  cd runtime/python
  pip install -e ".[dev]"
  export PG_DSN='postgresql://runtime_sandbox:…@HOST:5432/tradepulse'  # 角色未建时可用 app DSN 冒烟
  export RUNNER_ID=local-1
  python -m tradepulse_runtime.strategy_runner.main
  # 或: tradepulse-strategy-runner
  ```

  环境变量：`PG_DSN`（必填）、`RUNNER_ID`、`BARS_WINDOW`（默认 300）、`EXEC_TIMEOUT`（默认 2）、`SWEEP_INTERVAL_SEC`（默认 30）。
- **冒烟：** Java 已起（`:8080`）后：

  ```bash
  cd runtime/python
  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p2_signal.py          # in-process + ERROR/resume（默认）
  # python scripts/smoke_p2_signal.py --skip-error-path    # 仅主路径 BUY + 幂等
  # python scripts/smoke_p2_signal.py --mode notify-only   # 需另开 runner LISTEN
  # pytest tests/test_strategy_runner_integration.py -m integration -v
  ```

  若 `runtime_sandbox` 角色不存在：冒烟用 app DSN，**隔离权限断言 SKIPPED**（待 DBA 执行上表 SQL）。
- 验收勾选见 [P2 design §8.2](docs/superpowers/specs/2026-08-05-p2-strategy-signals-design.md)；`POST .../versions` 见 [strategy-source-update design §6](docs/superpowers/specs/2026-08-09-strategy-source-update-design.md)（MockMvc 覆盖，未扩 smoke）

### P3 回测（首刀）

- 文档：[设计](docs/superpowers/specs/2026-08-08-p3-backtest-design.md) · [API](docs/superpowers/api/2026-08-08-p3-backtest-api.md) · [计划](docs/superpowers/plans/2026-08-08-p3-backtest.md)
- Flyway **V8** 三表；**V27** 增 `win_count` / `closed_trades`（全仓翻转模型每笔 SELL 平上一笔 BUY，平仓价高于开仓均价记胜），结果 API 回 `winRate`；Java `/api/v1/backtests/**`；Python worker：

  ```bash
  cd runtime/python
  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export RUNNER_ID=bt-1
  python -m tradepulse_runtime.backtest.main
  ```

  角色可选：`tradepulse-bootstrap/scripts/create_runtime_backtest_role.sql`（需 CREATEROLE）。
- 冒烟（Java `:8080` + 库内有 BTCUSDT 1h candles）：

  ```bash
  cd runtime/python
  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_backtest.py
  ```

### P3.5 PAPER（手动模拟盘）

- 文档：[设计](docs/superpowers/specs/2026-08-09-p3-paper-design.md) · [API](docs/superpowers/api/2026-08-09-p3-paper-api.md) · [计划](docs/superpowers/plans/2026-08-09-p3-paper.md)
- Flyway **V9**；前端 `/paper`（账户详情含胜率/已实现盈亏战绩条，`GET /api/v1/paper/accounts/{publicId}/stats` FIFO 配对现算）；execution engine：

  ```bash
  cd runtime/python
  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  python -m tradepulse_runtime.execution_engine.main
  # 或 tradepulse-execution-engine
  ```

  角色可选：[`create_runtime_executor_role.sql`](tradepulse-bootstrap/scripts/create_runtime_executor_role.sql)（CREATEROLE）。**P3.6 升级**：角色已建时重跑该脚本以补齐 signals/strategies/orders GRANT（见上文 Runtime §DSN）。
- 冒烟：

  ```bash
  cd runtime/python
  export PG_DSN=… API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_paper.py
  ```

### P3.6 信号驱动 PAPER

- 文档：[设计](docs/superpowers/specs/2026-08-10-p3-paper-signal-design.md) · [API](docs/superpowers/api/2026-08-10-p3-paper-signal-api.md) · [计划](docs/superpowers/plans/2026-08-10-p3-paper-signal.md)
- Flyway **V11** `execution_json`（策略行遗留）；**V22** 起执行配置写在 `strategy_subscriptions.execution_json`。execution_engine **短轮询 sweep** 未消费信号写单（本刀 MVP 不用 LISTEN；runner 仍 `NOTIFY signal_created` 供后续）
- **风控前置（2026-12-05）**：信号下单前经后端内部风控评估（`POST /internal/v1/risk/evaluate`），不通过或评估不可用都不下单；需要 `TRADEPULSE_INTERNAL_TOKEN`（后端与执行引擎同值，未配置时执行引擎报错并暂停信号下单），可选 `TRADEPULSE_RISK_API_BASE_URL`（默认 `http://127.0.0.1:8080`）；信号订单受限额矩阵约束（缺省口径：无止损价、归卫星层；日亏损 / 最大回撤 / 连亏超限自动熔断与冷静期），评估请求带 `clientOrderId` / `strategyId` / `mode` / `interval`，被拦信号发告警事件（60 分钟节流）；实盘（LIVE）信号单按策略额度阶梯校验（L0–L3 / HALTED，超限拦截并附限额建议），新策略默认 L0 禁止实盘，需在策略页确认风险后进入 L1；账户触发熔断时，自动执行模式会被强制改为 MANUAL（恢复后需重新开启）
- **信号计划链路（2026-12-05）**：信号下单默认改走后端「信号 → 仓位计算 → 计划 → 执行」链路（`TRADEPULSE_SIGNAL_EXECUTION_ROUTE` 默认 `plan`，引擎不再按订阅固定数量直接建单）；旧固定数量链路需设 `TRADEPULSE_SIGNAL_EXECUTION_ROUTE=legacy`（仅用于回滚，两条链路并存会对同一信号重复下单）；**Python 与后端必须一同升级**。后端侧行为与配置见 [策略提醒与仓位风控 API §1.3](docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md)
- **Ops：** 升级后重跑 [`create_runtime_executor_role.sql`](tradepulse-bootstrap/scripts/create_runtime_executor_role.sql)（见 Runtime §DSN）
- 冒烟（Java `:8080` + candles；验证旧 `legacy` 链路时先 `export TRADEPULSE_SIGNAL_EXECUTION_ROUTE=legacy`）：

  ```bash
  cd runtime/python
  export PG_DSN=… API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_paper_signal.py
  ```

### P3.7 LIMIT 订单（PAPER）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p3-limit-orders-design.md) · [API](docs/superpowers/api/2026-08-15-p3-limit-orders-api.md)
- Flyway **V18** `orders.order_type` / `orders.limit_price`；`POST /api/v1/paper/orders` 支持 `orderType=LIMIT` + `limitPrice`
- PAPER：execution engine 用最新 candle close 触发（BUY close≤limit，SELL close≥limit），成交价为 close；未触发则回 `NEW` 待下次 claim
- LIVE + LIMIT 本刀 **400** `LIMIT_LIVE_NOT_ENABLED`

### P4 交易所连接（起步）

- 文档：[设计](docs/superpowers/specs/2026-08-14-p4-exchange-connections-design.md) · [API](docs/superpowers/api/2026-08-14-p4-exchange-connections-api.md) · [计划](docs/superpowers/plans/2026-08-14-p4-exchange-connections.md)
- Flyway **V13** `exchange_connections` / `exchange_secrets`；Java `/api/v1/exchange/connections`（AES-GCM，响应无密钥）；账户页可添加/列表/校验/删除
- `tradepulse.exchange.live-verify` 默认 `false`（跳过交易所 REST ping）。本刀不做 LIVE 下单
- **Ops：** 升级后重跑 [`create_runtime_executor_role.sql`](tradepulse-bootstrap/scripts/create_runtime_executor_role.sql) 以补齐 `exchange_connections` / `exchange_secrets` SELECT

### P4 OKX 连接验证（不下真单）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-okx-verify-design.md) · [API](docs/superpowers/api/2026-08-15-p4-okx-verify-api.md) · [计划](docs/superpowers/plans/2026-08-15-p4-okx-verify.md)
- `venue=OKX` / `OKX_DEMO` 可创建（须 passphrase；密文列沿用 V13 `passphrase_enc`）
- verify：签名 `GET /api/v5/account/balance`；TESTNET / `OKX_DEMO` 加 `x-simulated-trading: 1`。成功 → `ACTIVE`
- LIVE engine：`OKX` / `OKX_DEMO` DEMO/TESTNET 市价单见下一节

### P4 OKX DEMO/TESTNET 市价单

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-okx-live-orders-design.md) · [API](docs/superpowers/api/2026-08-15-p4-okx-live-orders-api.md)
- execution engine：`venue=OKX` / `OKX_DEMO` 且 `TRADEPULSE_LIVE_TRADING=1` 时走 `POST /api/v5/trade/order` 市价单；`query_order` / reconcile 走 `GET /api/v5/trade/order`
- DEMO / TESTNET：请求头 `x-simulated-trading: 1`；base 默认 `https://www.okx.com`（可用 `TRADEPULSE_OKX_BASE_URL` 覆盖）
- MAINNET：仅 `OKX`（非 DEMO）+ `TRADEPULSE_ALLOW_MAINNET=1`；无 passphrase → `REJECTED` `OKX_PASSPHRASE_MISSING`

### P4 Agent 聊天会话

- 按登录用户持久化会话与消息；`GET/POST/DELETE /api/v1/agent/sessions`，消息 `…/messages`；`chat/completions` 可选 `sessionPublicId` 并回写本轮
- Flyway **V25** `agent_chat_sessions` / `agent_chat_messages`
- 文档：[设计](docs/superpowers/specs/2026-08-30-p4-agent-chat-sessions-design.md) · [API](docs/superpowers/api/2026-08-30-p4-agent-chat-sessions-api.md) · [计划](docs/superpowers/plans/2026-08-30-p4-agent-chat-sessions.md)

### P4 Agent 全功能工具

- Agent / MCP 共用 `AgentToolService`：策略、订阅、回测、模拟盘（**仅 PAPER**）、策略组合、行情只读、自选；**不含**交易所密钥创建与 LIVE 下单
- 文档：[设计](docs/superpowers/specs/2026-08-19-p4-agent-full-tools-design.md) · [API](docs/superpowers/api/2026-08-19-p4-agent-full-tools-api.md) · [计划](docs/superpowers/plans/2026-08-19-p4-agent-full-tools.md)

### P4 Agent 只读（起步）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-agent-readonly-design.md) · [API](docs/superpowers/api/2026-08-15-p4-agent-readonly-api.md) · [工作台入口](docs/superpowers/specs/2026-08-15-p4-agent-workspace-nav-design.md) · [账号级 LLM](docs/superpowers/specs/2026-08-16-p4-agent-user-llm-design.md) · [账号级 LLM API](docs/superpowers/api/2026-08-16-p4-agent-user-llm-api.md) · [只读 tool-calling](docs/superpowers/specs/2026-08-15-p4-agent-tool-calling-design.md) · [tool-calling API](docs/superpowers/api/2026-08-15-p4-agent-tool-calling-api.md) · [list_strategy_books](docs/superpowers/specs/2026-08-15-p4-agent-list-books-design.md) · [list-books API](docs/superpowers/api/2026-08-15-p4-agent-list-books-api.md)
- Flyway **V21** `user_agent_settings`（V19/V20 已用于 A 股增量同步）；Java `/api/v1/agent/tools`、`/tools/{name}`、`/settings`、`/prompt-presets`、`/chat/completions`（**仅 LLM**，未配置返回 400）；工具复用策略/回测/连接/模拟盘/策略组合查询，响应不含密钥
- OpenAI 兼容 LLM **按登录用户**配置（账户页「Agent LLM」或 `GET/PUT /api/v1/agent/settings`）：`baseUrl` / `apiKey`（AES 密文）/ `model` / `path` / `enabled`。仅当该用户 `enabled` 且 baseUrl、密钥可解密时 chat 可用；**已移除关键词假路由**。全局 `TRADEPULSE_AGENT_LLM_BASE_URL` / `API_KEY` **不再**为全站启用 chat
- 可选 `TRADEPULSE_AGENT_LLM_TIMEOUT`（默认 `30s`）仅作 HTTP 超时；GET settings 只回 `apiKeySet`，永不回显密钥
- LLM 启用时每轮可挂 **全量** `tools`；循环直到模型给出完整结论（非「让我再查」半截），安全上限 24 次 LLM 调用；半截答复会 nudge 继续，反复无结论则强制收尾或工具结果摘要
- 前端 `/agent`：预制指令 chip + LLM 状态；账户页 `/account#agent-llm` 保存本人配置

### P4 MCP Server（Streamable HTTP）

- 文档：[设计](docs/superpowers/specs/2026-08-19-p4-mcp-server-design.md) · [API](docs/superpowers/api/2026-08-19-p4-mcp-server-api.md) · [计划](docs/superpowers/plans/2026-08-19-p4-mcp-server.md)
- 同进程真 MCP：**Streamable HTTP** `POST/GET /mcp` + **HTTP+SSE** `GET /sse` + `POST /message`（Bearer JWT）；工具委托 `AgentToolService` 全量面；废止旧草案假 REST `/mcp/v1/tools`
- Cursor：优先 `url: …/mcp`；若客户端走 SSE，用 `url: …/sse`
- 前端 AI 工作台：仅走 `/api/v1/agent/chat/completions`（账号 LLM）；Cursor 等外部客户端仍可用 MCP `GET /sse` + `POST /message`

### P4 策略融合 Book（起步）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-design.md) · [API](docs/superpowers/api/2026-08-15-p4-strategy-book-api.md)
- Flyway **V15** `strategy_books` / `strategy_book_members`；Java `/api/v1/strategy-books` CRUD + 整表替换成员
- 成员须属本人且与 Book `assetClass` 一致；`fusionPolicy`：`WEIGHT|PRIORITY|VOTE|SAME_DIRECTION_SUM|CONFLICT_DROP`
- 前端 `/books` 列表 + 新建/成员多选；**本刀不做**融合引擎与融合信号写入

### P4 StrategyBook 融合（PRIORITY / WEIGHT / VOTE / CONFLICT_DROP / SAME_DIRECTION_SUM）

- 文档：[PRIORITY 设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-fusion-design.md) · [PRIORITY API](docs/superpowers/api/2026-08-15-p4-strategy-book-fusion-api.md) · [WEIGHT 设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-weight-design.md) · [WEIGHT API](docs/superpowers/api/2026-08-15-p4-strategy-book-weight-api.md) · [VOTE 设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-vote-design.md) · [VOTE API](docs/superpowers/api/2026-08-15-p4-strategy-book-vote-api.md)
- Flyway **V16** 为 `signals.book_id` 补 `strategy_books` FK（列与 `uq_signals_book` 已在 V7：`bar_time` 而非 `bar_ts`；XOR `strategy_id`）
- `fusion_engine`：`PRIORITY`（`sort_order` 最小的非 FLAT 成员胜出）；`WEIGHT`（BUY=+1 / SELL=-1 / 其他=0，乘 `weight` 求和，`|score| > FUSION_WEIGHT_THRESHOLD` 才写出）；`VOTE`（BUY/SELL 计票，多数胜出，平票不写）；`CONFLICT_DROP` / `SAME_DIRECTION_SUM`（仅同向写出，买卖并存不写）；未知政策跳过并打日志
- 融合行：`book_id` 有值、`strategy_id` NULL（`drain_signals` 仍只消费策略信号）；PRIORITY 胜出成员 / WEIGHT `score` / VOTE `buyVotes`+`sellVotes` 写入 payload。执行订阅见下一节

### P4 Book 执行订阅（融合信号下单）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-book-execution-design.md) · [API](docs/superpowers/api/2026-08-15-p4-book-execution-api.md)
- Flyway **V17** `strategy_books.execution_enabled` / `account_id` / `execution_mode` / `connection_id`
- PATCH `/api/v1/strategy-books/{publicId}` 开关执行并绑定本人账户；LIVE 须 ACTIVE 连接（规则对齐纸/实下单）
- `drain_book_signals`：认领已订阅 Book 的融合信号，按 Book 模式在绑定账户插入 NEW 单（`client_order_id=sig:{bookPublicId}:{barTime}` 幂等）
- 前端 `/books` 行内：执行开关、账户、PAPER|LIVE（LIVE 另选连接）

### P4 LIVE SUBMITTED 对账（起步）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-live-reconcile-design.md) · [API](docs/superpowers/api/2026-08-15-p4-live-reconcile-api.md)
- execution worker 每 `LIVE_RECONCILE_SEC`（默认 60）扫描 `LIVE` + `SUBMITTED` + `venue_order_id` 订单，HMAC `GET /api/v3/order`
- 交易所 `FILLED` → 与下单成功同一簿记；`CANCELED`/`EXPIRED`/`REJECTED` → 本地 `REJECTED`。未开 `TRADEPULSE_LIVE_TRADING` 不触网；MAINNET 仍受 `TRADEPULSE_ALLOW_MAINNET` 闸门

### P4 Binance 用户数据流（listenKey 起步）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-binance-user-stream-design.md) · [API](docs/superpowers/api/2026-08-15-p4-binance-user-stream-api.md)
- 默认关闭。同时设置 `TRADEPULSE_LIVE_TRADING=1` 与 `TRADEPULSE_BINANCE_USER_STREAM=1` 后，execution worker 对**有 SUBMITTED LIVE Binance 单**的连接：`POST /api/v3/userDataStream` 拿 listenKey，WS 收 `executionReport`，走与 reconcile 相同的 FILLED / REJECTED 簿记
- `PUT` 续期默认 `BINANCE_LISTEN_KEY_PUT_SEC=1800`；WS base 可用 `TRADEPULSE_BINANCE_WS_BASE` 覆盖。60s REST reconcile **仍运行**（WS 为加速路径）
- MAINNET 仍受 `TRADEPULSE_ALLOW_MAINNET=1`

### P4 OKX 私有 WS（订单推送起步）

- 文档：[设计](docs/superpowers/specs/2026-08-15-p4-okx-private-ws-design.md) · [API](docs/superpowers/api/2026-08-15-p4-okx-private-ws-api.md)
- 默认关闭。同时设置 `TRADEPULSE_LIVE_TRADING=1` 与 `TRADEPULSE_OKX_PRIVATE_WS=1` 后，execution worker 对**有 SUBMITTED LIVE OKX/OKX_DEMO 单**的连接：私有 WS login（`GET /users/self/verify` 签名）后订阅 `orders`（SPOT），走与 reconcile 相同的 FILLED / REJECTED 簿记
- 默认 `wss://ws.okx.com:8443/ws/v5/private`，可用 `TRADEPULSE_OKX_WS_URL` 覆盖。DEMO 用同一 URL + demo 账户密钥（REST 的 `x-simulated-trading` 不用于该 WS）。60s REST reconcile **仍运行**
- MAINNET 仅 `venue=OKX`（非 DEMO）受 `TRADEPULSE_ALLOW_MAINNET=1`

### 2026-12-05 第十轮：清理与自动下单收尾

生产站体验问题清理 + 信号计划自动执行（PAPER）落地：删除级联与孤儿巡检补齐、界面双语化（报错 `messageZh`）、企微提醒渠道下线、影子订单记录假设盈亏。详见 [需求 §15](docs/references/requirements/2026-11-29-strategy-alert-position-risk-requirements.md) 与 [策略提醒与仓位风控 API](docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md)；新增迁移 V42（停用存量企微渠道）/ V43（信号计划与影子订单表）/ V44（深币误标连接回退待校验）。本轮新增运维脚本（`tradepulse-bootstrap/scripts/`）：

- [`cleanup_test_data.sh`](tradepulse-bootstrap/scripts/cleanup_test_data.sh)（配 [`cleanup_test_data.sql`](tradepulse-bootstrap/scripts/cleanup_test_data.sql)）：按名称前缀识别并清理 E2E / 冒烟等测试数据，默认 dry-run、`--apply` 需确认，`TEST_DATA_PREFIXES` 可覆盖前缀；
- [`check_orphans.sql`](tradepulse-bootstrap/scripts/check_orphans.sql)：删除类接口的 11 项软引用孤儿只读巡检，供定期任务或人工执行；
- [`retire_wecom_alert_channels.sh`](tradepulse-bootstrap/scripts/retire_wecom_alert_channels.sh)：存量企微提醒渠道先导出 CSV 再单事务物理删除，可重复执行。

---

## 7. 规格与实现计划（Superpowers）

文档规则：[docs/superpowers/README.md](docs/superpowers/README.md)（命名：`*-design` / `*-api` / plan 同 slug）。

**规格（specs）**

- [P0 工程骨架设计](docs/superpowers/specs/2026-08-01-p0-engineering-skeleton-design.md)（已确认）
- [C 端用户与鉴权设计](docs/superpowers/specs/2026-08-01-user-auth-design.md)（已确认 / 复审）
- [Web Shell 设计](docs/superpowers/specs/2026-08-01-web-shell-design.md)（已确认）
- [Web 手机壳层适配设计](docs/superpowers/specs/2026-08-15-web-mobile-shell-design.md)（已确认）
- [P1 行情/分类/自选设计](docs/superpowers/specs/2026-08-02-p1-marketdata-watchlist-design.md)（已确认）
- [P1 指标重算可取消设计](docs/superpowers/specs/2026-08-15-p1-recompute-cancel-design.md)（已确认）
- [P2 策略/信号设计](docs/superpowers/specs/2026-08-05-p2-strategy-signals-design.md)（已确认）
- [P2 策略订阅（库与挂载）设计](docs/superpowers/specs/2026-08-16-p2-strategy-subscriptions-design.md)（已确认）
- [P2 策略方言真转译设计](docs/superpowers/specs/2026-08-19-p2-strategy-dialects-design.md)（已确认）
- [策略源码版本更新 + 选股设计](docs/superpowers/specs/2026-08-09-strategy-source-update-design.md)（已确认）
- [Web 策略工作区设计](docs/superpowers/specs/2026-08-08-web-strategy-workspace-design.md)（已确认）
- [P3 回测（首刀）设计](docs/superpowers/specs/2026-08-08-p3-backtest-design.md)（已确认）
- [P3.5 PAPER 设计](docs/superpowers/specs/2026-08-09-p3-paper-design.md)（已确认）
- [P3.6 信号驱动 PAPER 设计](docs/superpowers/specs/2026-08-10-p3-paper-signal-design.md)（已确认）
- [P3.7 LIMIT 订单（PAPER）设计](docs/superpowers/specs/2026-08-15-p3-limit-orders-design.md)（已确认）
- [P4 交易所连接（起步）设计](docs/superpowers/specs/2026-08-14-p4-exchange-connections-design.md)（已确认）
- [P4 OKX 连接验证设计](docs/superpowers/specs/2026-08-15-p4-okx-verify-design.md)（已确认）
- [P4 OKX DEMO/TESTNET 市价单设计](docs/superpowers/specs/2026-08-15-p4-okx-live-orders-design.md)（已确认）
- [P4 Agent 聊天会话设计](docs/superpowers/specs/2026-08-30-p4-agent-chat-sessions-design.md)（已确认）
- [P4 Agent 全功能工具设计](docs/superpowers/specs/2026-08-19-p4-agent-full-tools-design.md)（已确认）
- [P4 Agent 只读（起步）设计](docs/superpowers/specs/2026-08-15-p4-agent-readonly-design.md)（已确认）
- [P4 Agent 工作台入口设计](docs/superpowers/specs/2026-08-15-p4-agent-workspace-nav-design.md)（已确认）
- [P4 Agent 可选 LLM 设计](docs/superpowers/specs/2026-08-15-p4-agent-llm-design.md)（已确认；运行时已改为账号级）
- [P4 Agent 账号级 LLM 设计](docs/superpowers/specs/2026-08-16-p4-agent-user-llm-design.md)（已确认）
- [P4 Agent 只读 tool-calling 设计](docs/superpowers/specs/2026-08-15-p4-agent-tool-calling-design.md)（已确认）
- [P4 Agent list_strategy_books 设计](docs/superpowers/specs/2026-08-15-p4-agent-list-books-design.md)（已确认）
- [P4 MCP Server 设计](docs/superpowers/specs/2026-08-19-p4-mcp-server-design.md)（已确认）
- [P4 策略融合 Book（起步）设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-design.md)（已确认）
- [P4 StrategyBook 融合（PRIORITY）设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-fusion-design.md)（已确认）
- [P4 StrategyBook WEIGHT 融合设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-weight-design.md)（已确认）
- [P4 StrategyBook VOTE / CONFLICT_DROP 融合设计](docs/superpowers/specs/2026-08-15-p4-strategy-book-vote-design.md)（已确认）
- [P4 Book 执行订阅设计](docs/superpowers/specs/2026-08-15-p4-book-execution-design.md)（已确认）
- [P4 LIVE SUBMITTED 对账设计](docs/superpowers/specs/2026-08-15-p4-live-reconcile-design.md)（已确认）
- [P4 Binance 用户数据流（listenKey）设计](docs/superpowers/specs/2026-08-15-p4-binance-user-stream-design.md)（已确认）
- [P4 OKX 私有 WS 设计](docs/superpowers/specs/2026-08-15-p4-okx-private-ws-design.md)（已确认）
- [本地 API 冒烟设计](docs/superpowers/specs/2026-08-15-ops-smoke-api-design.md)（已确认）
- [指标输出契约扩展与多周期取数设计](docs/superpowers/specs/2026-11-22-indicator-output-contract-mtf-design.md)（草案 / Pine 路线决策）
- [指标与信号策略上图设计](docs/superpowers/specs/2026-11-27-indicator-strategy-chart-design.md)（定稿）
- [策略提醒与仓位风控设计](docs/superpowers/specs/2026-11-29-strategy-alert-position-risk-design.md)（2026-12-04 评审修订）
- [行情后端区域与区域面板设计](docs/superpowers/specs/2026-12-11-market-zones-chart-design.md)（第 1 轮实施稿）
- [行情信号上图设计](docs/superpowers/specs/2026-12-11-market-signals-chart-design.md)（已实现）
- [账户手续费率设计](docs/superpowers/specs/2026-12-11-account-fee-rate-design.md)（已实现）
- [加密现货下单量元数据设计](docs/superpowers/specs/2026-12-11-instrument-trading-filters-design.md)（已实现）
- [模拟盘保证金、做空与杠杆设计](docs/superpowers/specs/2026-12-11-paper-margin-short-leverage-design.md)（已实现；四项产品口径待用户确认，当前按规划假设）

**API（`docs/superpowers/api/`，`{slug}-api.md`）**

- [P0 API](docs/superpowers/api/2026-08-01-p0-engineering-skeleton-api.md)
- [策略提醒与仓位风控 API](docs/superpowers/api/2026-11-29-strategy-alert-position-risk-api.md)（2026-12-04 评审修订）
- [Auth API](docs/superpowers/api/2026-08-01-user-auth-api.md)
- [Web Shell API](docs/superpowers/api/2026-08-01-web-shell-api.md)
- [Web 手机壳层适配 API](docs/superpowers/api/2026-08-15-web-mobile-shell-api.md)
- [P1 Marketdata/Watchlist API](docs/superpowers/api/2026-08-03-p1-marketdata-watchlist-api.md)
- [P1 指标重算取消 API](docs/superpowers/api/2026-08-15-p1-recompute-cancel-api.md)
- [P2 Strategy/Signals API](docs/superpowers/api/2026-08-01-p2-strategy-signals-api.md)
- [P2 策略订阅 API](docs/superpowers/api/2026-08-16-p2-strategy-subscriptions-api.md)
- [P2 策略方言真转译 API](docs/superpowers/api/2026-08-19-p2-strategy-dialects-api.md)
- [策略源码版本更新 API](docs/superpowers/api/2026-08-09-strategy-source-update-api.md)（P2 增量）
- [Web 策略工作区 API](docs/superpowers/api/2026-08-08-web-strategy-workspace-api.md)
- [P3 Backtest API](docs/superpowers/api/2026-08-08-p3-backtest-api.md)
- [P3.5 PAPER API](docs/superpowers/api/2026-08-09-p3-paper-api.md)
- [P3.6 信号驱动 PAPER API](docs/superpowers/api/2026-08-10-p3-paper-signal-api.md)
- [P3.7 LIMIT 订单 API](docs/superpowers/api/2026-08-15-p3-limit-orders-api.md)
- [P4 交易所连接 API](docs/superpowers/api/2026-08-14-p4-exchange-connections-api.md)
- [P4 OKX 连接验证 API](docs/superpowers/api/2026-08-15-p4-okx-verify-api.md)
- [P4 OKX LIVE 市价单 API](docs/superpowers/api/2026-08-15-p4-okx-live-orders-api.md)
- [P4 Agent 聊天会话 API](docs/superpowers/api/2026-08-30-p4-agent-chat-sessions-api.md)
- [P4 Agent 全功能工具 API](docs/superpowers/api/2026-08-19-p4-agent-full-tools-api.md)
- [P4 Agent 只读 API](docs/superpowers/api/2026-08-15-p4-agent-readonly-api.md)
- [P4 Agent 工作台入口 API](docs/superpowers/api/2026-08-15-p4-agent-workspace-nav-api.md)
- [P4 Agent 可选 LLM API](docs/superpowers/api/2026-08-15-p4-agent-llm-api.md)
- [P4 Agent 账号级 LLM API](docs/superpowers/api/2026-08-16-p4-agent-user-llm-api.md)
- [P4 Agent 只读 tool-calling API](docs/superpowers/api/2026-08-15-p4-agent-tool-calling-api.md)
- [P4 Agent list_strategy_books API](docs/superpowers/api/2026-08-15-p4-agent-list-books-api.md)
- [P4 MCP Server API](docs/superpowers/api/2026-08-19-p4-mcp-server-api.md)
- [P4 策略融合 Book API](docs/superpowers/api/2026-08-15-p4-strategy-book-api.md)
- [P4 StrategyBook 融合 API](docs/superpowers/api/2026-08-15-p4-strategy-book-fusion-api.md)
- [P4 StrategyBook WEIGHT 融合 API](docs/superpowers/api/2026-08-15-p4-strategy-book-weight-api.md)
- [P4 StrategyBook VOTE / CONFLICT_DROP 融合 API](docs/superpowers/api/2026-08-15-p4-strategy-book-vote-api.md)
- [P4 Book 执行订阅 API](docs/superpowers/api/2026-08-15-p4-book-execution-api.md)
- [P4 LIVE reconcile API](docs/superpowers/api/2026-08-15-p4-live-reconcile-api.md)
- [P4 Binance 用户数据流 API](docs/superpowers/api/2026-08-15-p4-binance-user-stream-api.md)
- [P4 OKX 私有 WS API](docs/superpowers/api/2026-08-15-p4-okx-private-ws-api.md)
- [本地 API 冒烟 API](docs/superpowers/api/2026-08-15-ops-smoke-api-api.md)
- [指标输出契约扩展与多周期取数 API](docs/superpowers/api/2026-11-22-indicator-output-contract-mtf-api.md)
- [指标与信号策略图表 API 草案](docs/superpowers/api/2026-11-27-indicator-strategy-chart-api.md)
- [行情后端区域与区域面板 API](docs/superpowers/api/2026-12-11-market-zones-chart-api.md)
- [行情信号上图 API](docs/superpowers/api/2026-12-11-market-signals-chart-api.md)（已实现）
- [账户手续费率 API](docs/superpowers/api/2026-12-11-account-fee-rate-api.md)（已实现）
- [加密现货下单量元数据 API](docs/superpowers/api/2026-12-11-instrument-trading-filters-api.md)（已实现）
- [模拟盘保证金、做空与杠杆 API](docs/superpowers/api/2026-12-11-paper-margin-short-leverage-api.md)（已实现）

**计划（plans，中文优先）**

- [P0 工程骨架实现计划](docs/superpowers/plans/2026-08-01-p0-engineering-skeleton.md)（中文）
- [路线图](docs/superpowers/plans/2026-08-01-tradepulse-implementation-roadmap.md)
- [P0.5 用户鉴权](docs/superpowers/plans/2026-08-01-user-auth.md)
- [Web Shell](docs/superpowers/plans/2026-08-01-web-shell.md)
- [P1 行情/分类/自选](docs/superpowers/plans/2026-08-03-p1-marketdata-watchlist.md)
- [P2 策略/信号](docs/superpowers/plans/2026-08-07-p2-strategy-signals.md)
- [P2 策略订阅（库与挂载）](docs/superpowers/plans/2026-08-16-p2-strategy-subscriptions.md)
- [P2 策略方言真转译](docs/superpowers/plans/2026-08-19-p2-strategy-dialects.md)
- [策略源码版本更新 + 选股](docs/superpowers/plans/2026-08-09-strategy-source-update.md)
- [Web 策略工作区](docs/superpowers/plans/2026-08-08-web-strategy-workspace.md)
- [P3 回测（首刀）](docs/superpowers/plans/2026-08-08-p3-backtest.md)
- [P3.5 PAPER](docs/superpowers/plans/2026-08-09-p3-paper.md)
- [P3.6 信号驱动 PAPER](docs/superpowers/plans/2026-08-10-p3-paper-signal.md)
- [P4 交易所连接（起步）](docs/superpowers/plans/2026-08-14-p4-exchange-connections.md)
- [P4 OKX 连接验证](docs/superpowers/plans/2026-08-15-p4-okx-verify.md)
- [P4 Agent 聊天会话](docs/superpowers/plans/2026-08-30-p4-agent-chat-sessions.md)
- [P4 Agent 全功能工具](docs/superpowers/plans/2026-08-19-p4-agent-full-tools.md)
- [P4 Agent 只读 tool-calling](docs/superpowers/plans/2026-08-15-p4-agent-tool-calling.md)
- [P4 MCP Server](docs/superpowers/plans/2026-08-19-p4-mcp-server.md)
- [指标输出契约扩展与多周期取数（中文）](docs/superpowers/plans/2026-11-22-indicator-output-contract-mtf.md)
- [指标与信号策略主图实施计划](docs/superpowers/plans/2026-11-27-indicator-strategy-chart.md)
- [指标策略后续完整实施计划](docs/superpowers/plans/2026-11-28-indicator-strategy-chart.md) · [接手说明](docs/handoff/indicator-strategy-chart/handoff.md)
- [策略提醒与仓位风控实施计划](docs/superpowers/plans/2026-11-29-strategy-alert-position-risk.md)
- [行情后端区域与区域面板实施计划](docs/superpowers/plans/2026-12-11-market-zones-chart.md)
- [行情信号上图实施计划](docs/superpowers/plans/2026-12-11-market-signals-chart.md)（已实现）
- [账户手续费率实施计划](docs/superpowers/plans/2026-12-11-account-fee-rate.md)（已实现）
- [加密现货下单量元数据实施计划](docs/superpowers/plans/2026-12-11-instrument-trading-filters.md)（已实现）
- [模拟盘保证金、做空与杠杆实施计划](docs/superpowers/plans/2026-12-11-paper-margin-short-leverage.md)（已实施）

**顺序：P0 → P0.5 Auth → Web Shell → P1 → …**。前一计划验收完成前不要开始下一计划。

---

## 8. 已决策摘要

1. A 股行情兜底同花顺  
2. 加密现货+合约；MAINNET+TESTNET  
3. 密钥应用层加密  
4. SDK 事件驱动；沙箱进程隔离  
5. DSL 高兼容（序见 §3）  
6. Fusion 规则全开 + 可编排  
7. Agent HTTP/tool-calling + 同进程 Streamable HTTP MCP（JWT）  
8. WS+SSE；纯 PG + 应用内事件  
9. Java↔Python：FastAPI HTTP；持久化：JPA + Flyway  
