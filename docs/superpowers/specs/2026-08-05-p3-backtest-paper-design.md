# TradePulse P3：回测刷新 + 模拟盘 设计（修订版）

**Status:** Draft（待评审）  
**Date:** 2026-08-05  
**Related:** [p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[p4-exchange-live-agent-design](2026-08-05-p4-exchange-live-agent-design.md)、[p1-marketdata-watchlist-design](2026-08-02-p1-marketdata-watchlist-design.md)  
**Supersedes:** [2026-08-01-p3-backtest-paper（旧计划）](../plans/2026-08-01-p3-backtest-paper.md) 的架构部分；[2026-08-01-p3-backtest-paper-api](../api/2026-08-01-p3-backtest-paper-api.md)（Draft，需按本文档重写）

---

## 0. 修订说明（与旧方案的核心差异）

| 旧方案（2026-08-01） | 本修订版 | 原因 |
| --- | --- | --- |
| Java 逐 bar HTTP 推送回放（`/v1/backtest/on-bar` 每根一次调用） | **拉模式**：worker 自己 `SELECT candles` 批量拉取，本地跑完整回测 | 回放 500 根 = 500 次 HTTP 是纯开销；数据本就在 PG |
| 回测任务态存 Python 内存 dict，重启即丢 | **任务与进度落 PG**，worker 无状态、可重入 | 故障可恢复、可换机执行 |
| Java 建 job 并逐 bar 驱动 | Java 只建 job；**worker 池 `SKIP LOCKED` 认领**，部署在哪台物理机哪台算 | 「指定物理机执行回测」的直接落地，水平扩展 = 加机器 |
| PaperBroker 在 Java 进程内 | **execution engine（Python 受信服务）的 PAPER 模式**；Java 只写意向单、读结果 | 交易链路统一收口到执行器，P4 LIVE 复用同一组件 |
| 回测隐含可读任意数据 | **显式设计原则：回测引擎无交易所客户端、无出网能力，唯一数据源为本地 `candles` 表** | 结果可复现、可审计；引擎不可伪造行情 |

与 P2 共享底座：PG 唯一事实源、NOTIFY 触发、DB 账号最小权限（P2 §4.2 定义的 runtime 账号体系在 §4.3 扩展）。

---

## 1. Goals

- 用户对某个 ACTIVE 策略发起回测：指定标的、周期、**回测区间**、初始资金；worker 在指定物理机上完成计算并写回绩效与权益曲线。
- 回测**只读本地数据库**，绝不访问交易所；数据缺失时按明确策略拒绝或降级。
- 可选 **follow-live**：回测任务保持 RUNNING，随本地库新 bar 增量刷新结果。
- 模拟盘（PAPER）：账户/持仓/订单/成交四表；手动下单与信号驱动下单统一经 execution engine 撮合。
- Java 提供任务创建/查询与账户/订单 API；**不实现任何回测计算与撮合逻辑**。

## 2. Non-goals（P3）

- LIVE 实盘下单（P4）
- 多标的/组合回测、参数寻优、walk-forward（后续迭代）
- 手续费/滑点模型配置化（P3 固定 fee=0、无滑点；字段预留）
- A 股 T+1、涨跌停撮合规则（仅保留 100 股整数倍校验；完整规则插件后续）
- 回测前端页面（随后续 Web 阶段；P3 保证 API 可用）

---

## 3. Architecture

### 3.1 组件与数据流

```text
 ┌──────────────┐   创建任务/查询    ┌─────────────────────────────┐
 │  apps/web    │ ────────────────► │ Java（薄门面）                │
 └──────────────┘                   │ BacktestController           │
                                    │ PaperController              │
                                    └───────┬─────────────┬───────┘
                                            │ 写 jobs/orders意向     │ 只读结果
                                            ▼             ▼
   ┌─────────────────── PostgreSQL ────────────────────────────────────┐
   │ candles │ backtest_jobs │ backtest_results │ backtest_equity_points│
   │ accounts │ positions │ orders │ fills                              │
   └───▲────────────▲────────────────────▲────────────▲─────────────────┘
       │SELECT      │认领/心跳/写结果      │LISTEN/轮询   │写账户/持仓/订单/成交
       │批量拉取     │                    │新 bar/新订单   │
┌──────┴───────────┐│           ┌────────┴──────────────┴─┐
│ backtest worker 池 ││           │ execution engine         │
│ （指定物理机，可多实例）│           │ （受信 Python 服务，PAPER）│
│                  ││           │  · PAPER 撮合：立即 FILLED  │
│ 无交易所客户端     ││           │  · 信号→意向单→成交        │
│ 无出网           ││           │  · 手动单→成交             │
│ 只读 candles     ││           │  · A股100股整数倍校验        │
└──────────────────┘│           └───────────────────────────┘
   认领：SELECT ... FOR UPDATE SKIP LOCKED
```

两条链路严格分离（与「只读本地库」原则对应）：

- **链路 A（行情采集，P1 已有）**：交易所/CSV → Java marketdata → `candles`。回测不在场。
- **链路 B（回测消费）**：worker 只读 `candles`。引擎代码中没有 ccxt/行情客户端，容器不给出网。

### 3.2 回测任务生命周期

```text
PENDING → RUNNING → SUCCEEDED | FAILED | CANCELLED
                ↘（follow_live=true 时长期驻留 RUNNING，随新 bar 增量刷新）
```

1. **创建**（Java）：校验策略 ACTIVE、标的存在；插入 `backtest_jobs(status=PENDING)`；`pg_notify('backtest_job_created')`。
2. **认领**（worker）：`SELECT ... WHERE status='PENDING' ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1` → 置 RUNNING、写 `runner_id`、心跳（每 15s 更新 `heartbeat_at`）。
3. **数据就绪检查**（§3.3）→ 不通过则 FAILED + 缺失区间清单。
4. **批量回放**：一次 `SELECT candles WHERE instrument_id=? AND interval=? AND open_time BETWEEN ? AND ? ORDER BY open_time` 载入内存；逐 bar 调策略 `on_bar`，`BacktestState` 记账；**分段批量**写 equity points（每 500 根一事务）。
5. **完成**：写 `backtest_results` 终值 → SUCCEEDED；或 follow-live 驻留（§3.5）。
6. **崩溃恢复**：worker 死亡 → 心跳超时（60s）→ 其他 worker 将任务重置 PENDING 重新认领（从头重算，结果表幂等覆盖；P3 不做断点续算）。

### 3.3 数据就绪检查（只读本地库的直接推论）

worker 认领后第一步做覆盖度检查：

```text
预期 bar 数 = f(start_time, end_time, interval, 市场日历)
实际 bar 数 = SELECT count(*) FROM candles WHERE ...
缺失区间   = 对 open_time 序列做空洞检测（相邻差值 > 周期步长）
```

| 模式 | 行为 | 适用 |
| --- | --- | --- |
| **严格（默认）** | 有空洞 → 任务 FAILED，`error_message` 带缺失区间清单（如 `["2026-03-01T00:00/2026-03-02T00:00"]`），提示先补数据 | 一切绩效依据场景 |
| 宽松（`allow_gaps=true`） | 跳过空洞继续跑；结果 `gaps` 字段如实标注 | 探索性试跑 |

**缺数据补齐路径**（回测引擎不参与）：加密 → `POST /api/v1/marketdata/sync/crypto`（P1 已有，可按区间扩展）；A 股 → CSV/SQL 导入。补齐后重新发起回测。便利项（可选实现）：Java 创建任务时预检覆盖度，缺失则自动触发行情补齐 job 并在就绪后置 PENDING。

### 3.4 可复现性（数据快照）

- 任务完成时记录 `data_as_of = max(candles.as_of)` 与 `bar_count`。
- 同一任务重放（重新创建同参任务）在数据未变时结果一致；数据被重新导入修正后，两次任务的 `data_as_of` 差异可解释结果差异。
- `backtest_jobs` 存 `params_hash`（策略版本+区间+周期+初始资金指纹），便于去重与对比。

### 3.5 follow-live 增量刷新

`follow_live=true` 的任务在回放完成后驻留 RUNNING：

```text
新 bar 落库（链路 A）→ pg_notify('candle_updated')（P2 已有机制）
  → worker 匹配到驻留任务（instrument_id + interval）
  → SELECT 该任务 cursor 之后的新 bar（通常 1 根）
  → on_bar 推进 BacktestState → upsert results + insert equity point
```

断连兜底：复用 30s sweep 扫描 cursor 落后检测（与 P2 runner 同构）。

### 3.6 模拟盘（PAPER）与 execution engine

**execution engine 在 P3 首次登场，仅启用 PAPER 模式**（LIVE 通道 P4 打开）。它是受信 Python 长驻服务，与策略沙箱**不同部署单元**。

```text
两条下单入口，统一收口：
① 手动：Java POST /api/v1/paper/orders → INSERT orders(status=NEW, mode=PAPER)
         → pg_notify('order_created')
② 信号驱动（策略 `execution_json.mode=PAPER` 时开启，配置字段见 §4 V7 末尾）：
         signals INSERT → pg_notify('signal_created')
         → engine 生成意向单 INSERT orders(NEW, PAPER, strategy_id=...)

engine 认领 NEW 订单（SKIP LOCKED）→ 校验 → 撮合：
  · 成交假设：以信号 bar 收盘价（信号单）或指定 price（手动单）立即 FILLED
  · 校验：cash 充足；CN_STOCK 数量须为 100 整数倍（否则 REJECTED + 原因）
  · 加密：无 T+1；fee=0
  · 事务内：UPDATE accounts.cash / upsert positions / UPDATE orders FILLED / INSERT fills
```

订单幂等：`client_order_id`（手动单由 Java 生成 UUID；信号单 = `strategy_id + bar_time` 哈希）唯一约束，重复触发不产生重复单。

### 3.7 DB 账号扩展

```sql
-- 回测 worker：读行情与策略、写回测三表、读写 jobs
CREATE ROLE runtime_backtest LOGIN PASSWORD :backtest_password;
GRANT CONNECT ON DATABASE tradepulse TO runtime_backtest;
GRANT USAGE ON SCHEMA public TO runtime_backtest;
GRANT SELECT ON candles, instruments, strategies, strategy_versions TO runtime_backtest;
GRANT SELECT, UPDATE ON backtest_jobs TO runtime_backtest;
GRANT SELECT, INSERT, UPDATE ON backtest_results TO runtime_backtest;
GRANT SELECT, INSERT ON backtest_equity_points TO runtime_backtest;
-- 对应 sequence USAGE, SELECT 略

-- 执行器：读信号/账户/持仓、读写订单/成交；P4 追加 exchange_* 读权限
CREATE ROLE runtime_executor LOGIN PASSWORD :executor_password;
GRANT CONNECT ON DATABASE tradepulse TO runtime_executor;
GRANT USAGE ON SCHEMA public TO runtime_executor;
GRANT SELECT ON signals, strategies, instruments, candles TO runtime_executor;
GRANT SELECT, INSERT, UPDATE ON accounts, positions, orders TO runtime_executor;
GRANT SELECT, INSERT ON fills TO runtime_executor;
-- 显式不授予 users/refresh 等表；exchange_* 授权见 P4 V8
```

---

## 4. Data model & Flyway SQL

迁移版本：**`V7__backtest_paper.sql`**（修正旧计划 V4 编号冲突）。

```sql
CREATE TABLE backtest_jobs (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    strategy_id     BIGINT       NOT NULL REFERENCES strategies(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    start_time      TIMESTAMPTZ  NOT NULL,
    end_time        TIMESTAMPTZ  NOT NULL,
    initial_cash    NUMERIC(36,18) NOT NULL DEFAULT 10000,
    allow_gaps      BOOLEAN      NOT NULL DEFAULT FALSE,
    follow_live     BOOLEAN      NOT NULL DEFAULT FALSE,
    status          VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    params_hash     VARCHAR(64)  NOT NULL,
    data_as_of      TIMESTAMPTZ,
    bar_count       INT,
    cursor_time     TIMESTAMPTZ,
    runner_id       VARCHAR(64),
    heartbeat_at    TIMESTAMPTZ,
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE backtest_jobs IS '回测任务；worker 池 SKIP LOCKED 认领，进度与心跳落库保证可恢复';
COMMENT ON COLUMN backtest_jobs.start_time IS '回测区间起（含）';
COMMENT ON COLUMN backtest_jobs.end_time IS '回测区间止（含）；follow_live 任务表示回放终点，之后增量推进';
COMMENT ON COLUMN backtest_jobs.allow_gaps IS 'TRUE=空洞跳过并标注；FALSE（默认）=有空洞即 FAILED';
COMMENT ON COLUMN backtest_jobs.follow_live IS 'TRUE=回放完成后驻留 RUNNING，随本地库新 bar 增量刷新';
COMMENT ON COLUMN backtest_jobs.status IS 'PENDING | RUNNING | SUCCEEDED | FAILED | CANCELLED';
COMMENT ON COLUMN backtest_jobs.params_hash IS '策略版本+区间+周期+初始资金指纹，用于去重对比';
COMMENT ON COLUMN backtest_jobs.data_as_of IS '所用 candles 的最大 as_of（数据快照标识，支撑可复现性）';
COMMENT ON COLUMN backtest_jobs.cursor_time IS '已推进到的 bar open_time（follow-live 增量游标）';
COMMENT ON COLUMN backtest_jobs.heartbeat_at IS 'worker 心跳；超时 60s 任务可被重置认领';

CREATE INDEX idx_backtest_jobs_pending ON backtest_jobs (id) WHERE status = 'PENDING';

CREATE TABLE backtest_results (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT       NOT NULL UNIQUE REFERENCES backtest_jobs(id),
    equity          NUMERIC(36,18) NOT NULL DEFAULT 0,
    pnl             NUMERIC(36,18) NOT NULL DEFAULT 0,
    max_drawdown    NUMERIC(36,18) NOT NULL DEFAULT 0,
    trade_count     INT          NOT NULL DEFAULT 0,
    gaps            JSONB,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE backtest_results IS '回测绩效快照（每任务一行，upsert）；仅回测 worker 写，Java 只读';
COMMENT ON COLUMN backtest_results.gaps IS '宽松模式下跳过的空洞区间清单';

CREATE TABLE backtest_equity_points (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT       NOT NULL REFERENCES backtest_jobs(id) ON DELETE CASCADE,
    ts              TIMESTAMPTZ  NOT NULL,
    equity          NUMERIC(36,18) NOT NULL,
    UNIQUE (job_id, ts)
);

COMMENT ON TABLE backtest_equity_points IS '权益曲线（按 bar 追加点）；仅回测 worker 写';

CREATE TABLE accounts (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    mode            VARCHAR(16)  NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    currency        VARCHAR(16)  NOT NULL DEFAULT 'USDT',
    cash            NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE accounts IS '交易账户；P3 仅 mode=PAPER';
COMMENT ON COLUMN accounts.mode IS 'PAPER | LIVE（P4）';
COMMENT ON COLUMN accounts.currency IS 'CN_STOCK→CNY；CRYPTO→USDT';

CREATE TABLE positions (
    id              BIGSERIAL PRIMARY KEY,
    account_id      BIGINT       NOT NULL REFERENCES accounts(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    quantity        NUMERIC(36,18) NOT NULL DEFAULT 0,
    avg_price       NUMERIC(36,18) NOT NULL DEFAULT 0,
    strategy_id     BIGINT,
    UNIQUE (account_id, instrument_id, strategy_id)
);

COMMENT ON TABLE positions IS '持仓；strategy_id 维度归因（手动单为 NULL）';

CREATE TABLE orders (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    account_id      BIGINT       NOT NULL REFERENCES accounts(id),
    instrument_id   VARCHAR(64)  NOT NULL,
    side            VARCHAR(16)  NOT NULL,
    quantity        NUMERIC(36,18) NOT NULL,
    price           NUMERIC(36,18),
    status          VARCHAR(32)  NOT NULL,
    mode            VARCHAR(16)  NOT NULL,
    strategy_id     BIGINT,
    book_id         BIGINT,
    client_order_id VARCHAR(64)  NOT NULL UNIQUE,
    venue           VARCHAR(32),
    reject_reason   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE orders IS '订单；NEW 由写入方创建，execution engine 认领撮合';
COMMENT ON COLUMN orders.status IS 'NEW | FILLED | REJECTED | CANCELLED（P3 PAPER 无中间态）';
COMMENT ON COLUMN orders.client_order_id IS '幂等键：手动单=UUID；信号单=hash(strategy_id, bar_time)';
COMMENT ON COLUMN orders.price IS '手动单指定价；信号驱动单为 NULL（按信号 bar 收盘价成交）';

CREATE TABLE fills (
    id              BIGSERIAL PRIMARY KEY,
    order_id        BIGINT       NOT NULL REFERENCES orders(id),
    quantity        NUMERIC(36,18) NOT NULL,
    price           NUMERIC(36,18) NOT NULL,
    fee             NUMERIC(36,18) NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE fills IS '成交记录；P3 每单一笔成交（立即全成）';

-- 策略执行订阅配置（P3 启用 OFF/PAPER；P4 扩展 LIVE 语义与 Book 配置）
ALTER TABLE strategies ADD COLUMN execution_json JSONB NOT NULL DEFAULT '{"mode":"OFF"}';
COMMENT ON COLUMN strategies.execution_json IS '{"mode":"OFF|PAPER","accountId":..,"qty":"0.001"}；engine 据此为信号生成意向单；P4 放开 LIVE';
```

---

## 5. 回测引擎（Python）

### 5.1 `BacktestState`（纯内存记账，可单测不依赖 DB）

```python
class BacktestState:
    cash: Decimal; qty: Decimal; avg_price: Decimal
    equity: Decimal; pnl: Decimal; max_drawdown: Decimal
    trade_count: int; peak_equity: Decimal

    def apply_signal(self, side: str, qty: Decimal, price: Decimal) -> None: ...
    def mark(self, price: Decimal) -> None: ...   # 逐 bar 盯市，更新 equity/回撤
```

成交假设（P3 简化）：BUY/SELL 以**信号 bar 收盘价**全仓/清仓翻转（strength 暂不参与仓位计算，预留）；无手续费无滑点。

### 5.2 worker 主循环

```python
while True:
    job = claim_one_pending()          # SKIP LOCKED
    if job is None: sleep(2); continue
    try:
        coverage = check_coverage(job)  # §3.3
        bars = load_bars(job)           # 批量 SELECT
        state = BacktestState(cash=job.initial_cash)
        for bar in bars:
            sig = run_strategy_on_bar(strategy_source, ctx(job, bar, window))
            apply(state, sig, bar); persist_point(job, bar, state)  # 分段事务
        finalize(job, state)            # SUCCEEDED 或驻留 follow-live
    except DataGapError as e: fail(job, e)
    except Exception as e: fail(job, e)  # FAILED + error_message
```

策略执行复用 P2 SDK 协议（`on_bar(ctx)`，`ctx.bars` 窗口默认 300）；用户代码同样 try/except + 2s 超时，但**回测 worker 属于计算组件，与在线沙箱分开部署**（回测机可以性能更高、无实时性要求）。

---

## 6. API

均需 Access Token；用户身份从 JWT 解析；金额 JSON 字符串。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/backtests` | Body：`strategyPublicId`, `startTime`, `endTime`, `initialCash?`, `allowGaps?`, `followLive?`（instrument/interval 取自策略绑定）；返回 `publicId` |
| GET | `/api/v1/backtests` | 当前用户任务列表（状态过滤） |
| GET | `/api/v1/backtests/{publicId}` | 任务状态 + `dataAsOf`/`barCount`/`errorMessage` |
| GET | `/api/v1/backtests/{publicId}/result` | 绩效快照：`equity`,`pnl`,`maxDrawdown`,`tradeCount`,`gaps`,`updatedAt` |
| GET | `/api/v1/backtests/{publicId}/equity` | 权益曲线点列（分页/`from`/`to`） |
| POST | `/api/v1/backtests/{publicId}/cancel` | PENDING/RUNNING → CANCELLED（worker 让出） |
| POST | `/api/v1/paper/accounts` | Body：`assetClass`, `cash`（currency 默认 CNY/USDT 随资产线） |
| GET | `/api/v1/paper/accounts/{publicId}` | 现金 + 持仓列表 |
| POST | `/api/v1/paper/orders` | Body：`accountPublicId`, `instrumentId`, `side`, `quantity`, `price`；返回订单（初始 NEW，撮合异步完成） |
| GET | `/api/v1/paper/orders` | 当前用户订单列表（`accountPublicId` 过滤） |

校验：A 股账户对 `quantity` 非 100 整数倍 → 订单 REJECTED（`rejectReason` 可见）；重复 `clientOrderId` → 返回原单（幂等）。

---

## 7. Testing & acceptance

### 7.1 测试

- `BacktestState` 单测：买入后盯市权益正确；回撤计算正确。
- 覆盖度检查：造空洞数据 → 严格模式 FAILED + 缺失区间；宽松模式结果含 `gaps`。
- SKIP LOCKED：两个 worker 并发认领不重复；心跳超时任务被重置。
- 幂等：重复 NOTIFY / 重复认领不产生重复 equity 点、重复订单。
- PAPER：买入扣款开持仓；CN_STOCK qty=50 → REJECTED；`client_order_id` 重复返回原单。
- 权限：`runtime_backtest` 不可写 `orders`；`runtime_executor` 不可读 `strategy_versions`。

### 7.2 验收清单

- [ ] 回测 worker 容器出网全拒（仅 PG）；代码无交易所客户端依赖（import 检查）
- [ ] 创建回测 → worker 认领 → 结果与权益曲线可见；`dataAsOf`/`barCount` 正确
- [ ] 缺数区间任务 FAILED 且提示补齐路径；补齐（sync/CSV）后重跑成功
- [ ] follow-live 任务随 sync 新 bar 增量刷新（`updatedAt` 变化）
- [ ] worker 宕机后任务被另一实例接管完成
- [ ] PAPER 手动单 NEW→FILLED，现金/持仓正确；信号驱动单（`execution_json.mode=PAPER` 的策略）归因 `strategyId`
- [ ] Java 代码库无回测计算/撮合逻辑（grep 验证）；`backtest_results` 仅 worker 写

---

## 8. Out of scope reminders

LIVE、手续费/滑点模型、T+1/涨跌停、组合回测、参数寻优、断点续算、回测前端 —— 后续阶段。P3 的 execution engine 仅 PAPER；LIVE 通道与密钥体系在 P4 设计中定义。

---

## 9. Open decisions（已锁定，备查）

| 项 | 决定 |
| --- | --- |
| 回测数据源 | **仅本地 candles 表**；引擎无交易所客户端、无出网（显式设计原则） |
| 数据驱动方式 | 拉模式（worker 批量 SELECT）；废除逐 bar HTTP 推送 |
| 任务调度 | PG 队列表 + SKIP LOCKED；worker 无状态可换机；心跳 60s 超时重置 |
| 缺数策略 | 严格模式默认 FAILED + 缺失清单；`allowGaps` 宽松模式标注跳过；补齐走行情服务 |
| 可复现性 | `data_as_of` + `params_hash` 快照；重算幂等覆盖 |
| 增量刷新 | `followLive` 驻留任务复用 NOTIFY + 30s sweep |
| 撮合 | execution engine（Python 受信服务）PAPER 模式；立即 FILLED；fee=0 |
| A 股规则 | 仅 100 股整数倍校验（P3） |
| 下单入口 | 手动（Java 写意向单）+ 信号驱动（`execution_json.mode=PAPER`），统一 PG 队列收口 |
| 迁移版本 | V7；全部用户关联 BIGINT FK users |
