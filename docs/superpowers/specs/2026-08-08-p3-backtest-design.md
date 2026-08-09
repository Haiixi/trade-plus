# TradePulse P3：回测设计

**Status:** Approved（对话确认 2026-08-08；followLive 增量 2026-08-09）  
**Date:** 2026-08-08  
**Related:** [p2-strategy-signals-design](2026-08-05-p2-strategy-signals-design.md)、[p1-marketdata-watchlist-design](2026-08-02-p1-marketdata-watchlist-design.md)、[web-strategy-workspace-design](2026-08-08-web-strategy-workspace-design.md)  
**API：** [2026-08-08-p3-backtest-api](../api/2026-08-08-p3-backtest-api.md)  
**Plan：** [2026-08-08-p3-backtest](../plans/2026-08-08-p3-backtest.md)  
**Supersedes（回测范围）：** [2026-08-05-p3-backtest-paper-design](2026-08-05-p3-backtest-paper-design.md) 中的回测部分；PAPER 见 [p3-paper-design](2026-08-09-p3-paper-design.md)。  
**旧文档：** [2026-08-01-p3-backtest-paper-api](../api/2026-08-01-p3-backtest-paper-api.md)、[旧计划](../plans/2026-08-01-p3-backtest-paper.md) — 架构过时（逐 bar HTTP），勿再实现。

---

## 1. Goals

- 用户对**自己的**策略发起区间回测：区间、初始资金、缺数策略；worker 完成计算并写回绩效与权益曲线。
- 可选 `followLive`：历史回放后驻留 `RUNNING`，随本地库新 bar 增量刷新结果/权益；取消复用 `POST .../cancel`。
- 回测**只读本地 `candles`**，引擎无交易所客户端、设计上无出网。
- Java 只做任务创建/查询/取消与结果只读；**不实现回测计算**。
- Worker 池：`SKIP LOCKED` 认领，可多实例、可换机；心跳超时重算（含 followLive 全量重算 MVP）。

## 2. Non-goals（本刀）

- PAPER / LIVE 成交路径（另阶段）
- 断点续算（超时 reclaim → PENDING 全量重算即可）
- 多标的/组合、参数寻优、手续费/滑点配置、A 股 T+1/涨跌停
- 旧方案 Java→Python 逐 bar `POST /v1/backtest/on-bar`

---

## 3. Architecture

```text
C 端 / 脚本
    │  REST
    ▼
Java（薄门面）：BacktestController → 写 jobs / 读 results
    │
    ▼
PostgreSQL：backtest_jobs · backtest_results · backtest_equity_points
    │  SKIP LOCKED + 心跳
    ▼
Python backtest worker（可多实例）
  · SELECT candles / strategies / strategy_versions
  · 批量回放 on_bar + BacktestState
  · 写 results / equity_points；更新 job 状态
  · followLive：回放后 park RUNNING + 轮询 open_time > cursor
```

两条链路分离：

- **链路 A（P1）：** 交易所/CSV → Java marketdata → `candles`
- **链路 B（本刀）：** worker 只读 `candles`，无行情客户端

### 3.1 任务生命周期

```text
PENDING → RUNNING → SUCCEEDED | FAILED | CANCELLED
```

1. **创建（Java）：** 校验策略归属与可跑状态；插入 `PENDING`；可选 `NOTIFY backtest_job_created`。
2. **认领（worker）：** `FOR UPDATE SKIP LOCKED` → `RUNNING` + `runner_id` + 心跳（约 15s）。
3. **覆盖度检查** → 失败则 `FAILED` + 缺失清单。
4. **批量回放：** 一次（或流式）拉取区间 K 线；逐 bar `on_bar`；分段写 equity（约每 500 根）。
5. **完成：** upsert `backtest_results` → `SUCCEEDED`。
6. **取消：** Java 将 `PENDING`/`RUNNING` 置 `CANCELLED`；worker 检测到后停止。
7. **崩溃恢复：** 心跳超时 60s → 其他/同一 worker 重置为 `PENDING` 重算（结果/权益幂等覆盖；无断点续算）。

### 3.2 数据就绪检查

| 模式 | 行为 |
| --- | --- |
| **严格（默认）** | 有空洞 → `FAILED`，`error_message` 含缺失区间清单 |
| **宽松（`allowGaps=true`）** | 跳过空洞；`backtest_results.gaps` 标注 |

补齐数据走 P1 sync/CSV，引擎不参与。本刀不做「创建时自动 sync」。

空洞检测：按 `interval` 步长检查相邻 `open_time`；市场日历精细化可后续加强（CRYPTO 连续；CN_STOCK 可用简化工作日或仅相邻步长）。

### 3.3 可复现性

- 完成时写 `data_as_of = max(candles.as_of)`（或等价字段）、`bar_count`
- `params_hash`：策略版本 + 区间 + 周期 + 初始资金 + `allow_gaps` 指纹

### 3.4 DB 账号

Ops 脚本创建 `runtime_backtest`（SELECT candles/instruments/strategies/strategy_versions；UPDATE jobs；写 results/equity）。应用用户无 `CREATEROLE` 时联调可用 app DSN，权限断言 SKIP（同 P2 sandbox）。

---

## 4. Data model（Flyway **V8**）

仅三表；**不**建 PAPER 表；**不**改 `strategies.execution_json`（留给 PAPER 阶段）。

```sql
-- V8__backtest.sql（实现时带全部 COMMENT ON）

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
    cursor_time     TIMESTAMPTZ,   -- 预留 follow-live
    runner_id       VARCHAR(64),
    heartbeat_at    TIMESTAMPTZ,
    error_message   TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_backtest_jobs_pending ON backtest_jobs (id) WHERE status = 'PENDING';
CREATE INDEX idx_backtest_jobs_user ON backtest_jobs (user_id, created_at DESC);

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

CREATE TABLE backtest_equity_points (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT       NOT NULL REFERENCES backtest_jobs(id) ON DELETE CASCADE,
    ts              TIMESTAMPTZ  NOT NULL,
    equity          NUMERIC(36,18) NOT NULL,
    UNIQUE (job_id, ts)
);
```

`status`：`PENDING` \| `RUNNING` \| `SUCCEEDED` \| `FAILED` \| `CANCELLED`。

---

## 5. 回测引擎（Python）

### 5.1 `BacktestState`

纯内存记账，可单测：

- 字段：`cash`, `qty`, `avg_price`, `equity`, `pnl`, `max_drawdown`, `trade_count`, `peak_equity`
- `apply_signal(side, price)`：BUY/SELL 以 **bar 收盘价**；本刀简化为**全仓开/清仓翻转**；`strength` 不参与
- `mark(price)`：盯市更新 equity / 回撤
- fee=0、无滑点；本刀不做 A 股 100 股整数倍校验

### 5.2 策略执行

复用 P2 `on_bar(ctx)` 协议与超时（默认 2s）；`ctx.bars` 窗口默认 300。回测 worker 与在线 `strategy_runner` **分进程部署**（可同仓不同入口模块）。

### 5.3 主循环（示意）

```text
loop:
  claim PENDING (SKIP LOCKED) → RUNNING
  check coverage → maybe FAILED
  load bars; state = BacktestState(initial_cash)
  for bar in bars:
    if job cancelled: stop
    sig = run_on_bar(...); apply; mark; buffer equity point
    flush every ~500 bars; heartbeat
  finalize results → SUCCEEDED
  reclaim timed-out RUNNING → PENDING (sweep)
```

---

## 6. API 摘要

见 [p3-backtest-api](../api/2026-08-08-p3-backtest-api.md)。要点：

- `instrumentId` / `interval` 取自策略，客户端不传
- 无 PAPER 路径；无 Python 内网回测 HTTP
- 金额 JSON 字符串；身份仅 JWT

策略可跑条件（创建时）：属当前用户；建议要求 `status=ACTIVE` 且最新版本 `transpileStatus=OK`（否则 409/400，API 定稿）。

---

## 7. Testing & acceptance

### 7.1 测试

- `BacktestState`：买入后盯市权益、回撤
- 覆盖度：严格 FAILED + 清单；宽松 `gaps`
- SKIP LOCKED：双 worker 不双领；心跳超时重置
- 权益点 `(job_id, ts)` 重算幂等
- Java 无回测计算逻辑（grep）

### 7.2 验收清单

- [x] `V8` 迁移成功；三表 COMMENT 齐全
- [x] 创建 → worker 认领 → result/equity 可见；`dataAsOf`/`barCount` 合理
- [ ] 严格缺数 FAILED；宽松含 `gaps`（单测 coverage；端到端未单独造洞）
- [x] cancel 生效（API 测）；心跳超时可重跑完成（代码已实现，未压测）
- [x] PAPER 另阶段；策略工作区回测 Tab 已接 API
- [x] smoke 脚本（login → create backtest → in-process worker → result）通过
- [x] followLive：创建 → 回放后 RUNNING 驻留 → 新 bar 增量 → cancel 退出（smoke 2026-08-09）

---

## 8. Open decisions（已锁定）

| 项 | 决定 |
| --- | --- |
| 范围 | 回测 + followLive；PAPER 另阶段 |
| 数据源 | 仅本地 candles；无出网行情 |
| 驱动 | 拉模式批量 SELECT；废除逐 bar HTTP |
| 调度 | PG + SKIP LOCKED；心跳 60s |
| 缺数 | 默认严格；`allowGaps` 宽松 |
| followLive | API 暴露；worker 扩展；取消复用 cancel；UI 勾选 + 增量轮询 |
| 前端 | 策略工作区回测 Tab |
| 迁移 | **V8**（非 V7） |
| 成交 | 收盘价全仓翻转；fee=0 |
| 策略绑定 | instrument/interval 来自策略 |
