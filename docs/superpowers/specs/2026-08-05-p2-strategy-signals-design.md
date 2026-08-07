# TradePulse P2：策略发布 + 事件驱动信号 设计（修订版）

**Status:** Approved（2026-08-07）  
**Date:** 2026-08-05；批准修订 2026-08-07（Flyway **V7**；废弃 Java 每 bar HTTP 写 signals）  
**Related:** [p1-marketdata-watchlist-design](2026-08-02-p1-marketdata-watchlist-design.md)、[p3-backtest-paper-design](2026-08-05-p3-backtest-paper-design.md)、[p4-exchange-live-agent-design](2026-08-05-p4-exchange-live-agent-design.md)  
**API：** [2026-08-01-p2-strategy-signals-api](../api/2026-08-01-p2-strategy-signals-api.md)（与本文同 slug，已按 Approved 重写）  
**Plan：** [2026-08-07-p2-strategy-signals](../plans/2026-08-07-p2-strategy-signals.md)  
**Supersedes:** [2026-08-01-p2-strategy-signals（旧计划）](../plans/2026-08-01-p2-strategy-signals.md)

---

## 0. 修订说明（与旧方案的核心差异）

旧方案（2026-08-01 计划）采用「Java 编排 + 每 bar 一次 HTTP + 每 bar spawn 一个 subprocess」的链路：

```text
新 bar 落库 → Java 事件 → 每个 ACTIVE 策略 1 次 HTTP → FastAPI → spawn 子进程跑 on_bar → JSON 返回 → Java 写 signals
```

评审结论：该链路存在四个结构性问题，本修订版整体替换：

| 旧方案问题 | 本修订版对策 |
| --- | --- |
| 每 bar × 每策略一次进程冷启动（50–200ms），规模稍大即被打爆 | **长驻 worker 池**：策略代码预加载、进程复用、批量处理 |
| 回测/信号数据本就在 PG，Java 做中间人多一跳 | **PG 为唯一事实源**：沙箱直接读写 PG，Java 退出执行链路 |
| 「一次性子进程」≠ 沙箱：同机同 OS 用户、继承 env、可出网、可读文件 | **环境隔离三原则**：无密钥、无出网、DB 账号最小权限——沙箱里「无宝可盗」 |
| Java↔Python 每 bar 一次 HTTP，延迟与故障点叠加 | **PG LISTEN/NOTIFY 触发** + 轮询兜底，毫秒级且少一层网络 |

**本修订推翻 README 中与信号执行相关的既定表述**（已同步）：

1. ~~「信号落库由 Java 负责」~~ → `signals` 由 **strategy runner（沙箱）直接写入 PG**；Java 只读。
2. 「用户 Key 仅 Java 签名」→ **P4** 再改为 execution engine 持 Key（见 P4 设计）；**P2 不涉及密钥/下单**。

---

## 1. Goals

- 用户保存 Python 策略脚本，审核通过（语法校验）后置为 ACTIVE，随新 K 线自动产出信号。
- 策略代码视为**不可信代码**，在隔离的 strategy runner 沙箱中执行；沙箱不持有任何密钥、无出网能力。
- `signals` 落 PG 成为下游（回测、模拟盘、实盘、Agent 查询）的统一事实源。
- Java 只负责：策略元数据 CRUD、版本管理、查询 API；不参与信号生成。
- 触发延迟目标：bar 落库 → 信号写入，P95 < 2s（不含策略自身耗时）。

## 2. Non-goals（P2）

- DSL 高兼容转译（`PINE_LIKE` 等仅显式报错占位；转译服务后续单独立项）
- 回测、模拟盘、实盘下单（P3 / P4）
- 策略融合 StrategyBook（P4）
- 分钟以下周期、逐笔驱动的策略
- 策略之间的资源配额计费、多租户 QoS 精细治理
- 前端策略编辑器（P2 仅保证 API 可用；前端页面随后续 Web 阶段落地）

---

## 3. Architecture

### 3.1 总体架构（P2 范围内组件）

```text
                          ┌─────────────────────────────┐
        apps/web ──HTTP──►│  Java（薄门面）               │
                          │  StrategyController          │
                          │  策略 CRUD / 版本 / 信号查询   │
                          └──────────────┬───────────────┘
                                         │ 读写元数据；只读 signals
                                         ▼
   行情接入（P1 已有）        ┌────────────── PostgreSQL ──────────────┐
   Binance/OKX/CSV ──upsert─►│ candles │ strategies │ strategy_versions│
           │                 │ signals                                │
           │                 └──▲──────────────────────▲───────────────┘
           │ pg_notify          │ SELECT candles/versions│ INSERT signals
           │ ('candle_updated') │                      │
           ▼                 ┌──┴──────────────────────┴──────────┐
   ┌────────────────┐        │  strategy runner（沙箱，长驻进程池）  │
   │ Java CandleService│      │  · LISTEN candle_updated           │
   │ 落库后 NOTIFY   │        │  · 预加载 ACTIVE 策略代码            │
   └────────────────┘        │  · on_bar(ctx) 逐策略执行            │
                             │  · 批量 INSERT signals               │
                             │  环境：无密钥 / 无出网 / DB 最小权限    │
                             └─────────────────────────────────────┘
                               部署：独立物理机/容器（可与 Java 同机起步）
```

**关键形态变化**：沙箱从「每 bar spawn 的一次性子进程」变为「长驻 worker 池」。隔离不再依赖「用完就杀」，而依赖「这台机器上根本没有它不能碰的东西」。

### 3.2 隔离三原则（安全设计核心）

| 原则 | 具体措施 | 防住什么 |
| --- | --- | --- |
| **无密钥** | 沙箱 PG 账号（`runtime_sandbox`）对 `exchange_secrets`、`orders`、`fills`、`accounts` 等表**无任何权限**（P3/P4 建表时同步 GRANT 收口）；沙箱环境变量不含任何敏感配置 | 恶意策略窃取交易所 Key、篡改订单 |
| **无出网** | 容器/主机网络策略：仅允许到 PG 的 5432；其余出站全拒 | 策略外传数据、自行访问交易所绕过风控 |
| **DB 最小权限** | `runtime_sandbox`：`SELECT` candles/instruments/strategies/versions；`INSERT` signals；`UPDATE` strategies（仅异常治理字段） | 越权读写、伪造持仓/订单 |

补充护栏（应用层，不替代上述硬隔离）：

- 每个策略的 `on_bar` 执行包裹 `try/except` + 超时（默认 2s）；单策略异常不拖垮 worker。
- 同一策略**连续异常 ≥ 5 次** → 自动置 `ERROR` 并停止调度（写 `last_error`，前端可查）。
- 容器层 cgroup 限制 CPU/内存（建议 1C/1G 起步）。

### 3.3 触发链路：LISTEN/NOTIFY + 轮询兜底

```text
Java CandleService / CsvImportService / CryptoSyncService
   │  candles upsert 事务提交后
   ▼
SELECT pg_notify('candle_updated',
                 '{"instrumentId":"BINANCE:SPOT:BTCUSDT","interval":"1h","openTime":"..."}')
   │
   ▼
strategy runner：psycopg LISTEN candle_updated
   │  解析 payload → 定位 (instrument_id, interval)
   ▼
对该 (instrument, interval) 下的全部 ACTIVE 策略：
   1. 刷新该标的的 bar 窗口（SELECT 最近 N 根，见 §5）
   2. 逐策略调用 on_bar(ctx)
   3. 收集返回值，side != FLAT 的写入 signals（单事务批量 INSERT，ON CONFLICT DO NOTHING）
   4. 事务提交后 pg_notify('signal_created', ...)，供下游执行器订阅（P3/P4 消费）
```

**为什么需要轮询兜底**：PG `NOTIFY` 在事务提交后投递、但不持久化——runner 断连期间的通知会丢。因此 runner 额外每 30s 扫描一次各 ACTIVE 标的的 `max(open_time)`，发现落后于 candles 最新值则补跑（幂等：按 `(strategy_id, instrument_id, interval, bar_time)` 部分唯一索引去重）。

**NOTIFY 由谁发**：Java 侧在 candles 写路径统一发送（`CandleService` upsert 后）。SQL 直灌场景由运维手动 `NOTIFY` 或等 30s 兜底扫描，文档化说明。

### 3.4 Java 侧职责（薄）

- `StrategyController` / `StrategyService`：策略 CRUD、版本管理、状态流转、信号查询。
- **方言处理（P2 简化决策）**：`dialect=PYTHON` 无需转译服务，语法校验（`ast.parse` 由 Java 调 Python 一次性校验，或 Java 侧仅做非空/长度校验 + 由 runner 首次加载时编译校验）通过即 ACTIVE；`dialect=PINE_LIKE` 及其他 → 直接保存版本并标记 `transpile_status=FAILED`、`status=ERROR`，错误信息「PINE_LIKE not implemented」。
- 用户身份：**一律从 JWT principal 解析**（对齐 P1 watchlist 的做法）；**禁止**客户端在 body/query 传 `userId`（修正旧计划的越权隐患）。

### 3.5 与旧方案的写权限对照

| 表 | 旧方案写入方 | 本修订写入方 |
| --- | --- | --- |
| `strategies` / `strategy_versions` | Java | Java（不变） |
| `signals` | Java（HTTP 回来后落库） | **strategy runner 直写**；Java 只读 |

`signals` 允许沙箱直写的安全性论证：信号不是资产动作，最坏情况是伪造信号刷屏——下游执行器（P3/P4）有风控与去重；且 `signals.runner_id` 记录来源 worker，可审计可清理。

---

## 4. Data model & Flyway SQL

迁移版本：仓库已占用 V1–V6（含 `V6__candles_lookup_by_instrument_interval`），本阶段使用 **`V7__strategy.sql`**。

用户关联统一为 `user_id BIGINT REFERENCES users(id)`（对齐 P1 `categories.owner_user_id`；修正旧计划的 `VARCHAR(64)`）；对外 API 暴露 `public_id UUID`。

### 4.1 `V7__strategy.sql`

```sql
CREATE TABLE strategies (
    id              BIGSERIAL PRIMARY KEY,
    public_id       UUID         NOT NULL UNIQUE,
    user_id         BIGINT       NOT NULL REFERENCES users(id),
    name            VARCHAR(128) NOT NULL,
    asset_class     VARCHAR(32)  NOT NULL,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    status          VARCHAR(32)  NOT NULL DEFAULT 'DRAFT',
    error_count     INT          NOT NULL DEFAULT 0,
    last_error      TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

COMMENT ON TABLE strategies IS '用户策略主档；一个策略绑定单一标的+周期（P2 简化，组合/多标的由 P4 Book 承担）';
COMMENT ON COLUMN strategies.public_id IS '对外稳定 ID（UUID）';
COMMENT ON COLUMN strategies.user_id IS '归属用户内部 id（来自 JWT principal，禁止客户端指定）';
COMMENT ON COLUMN strategies.asset_class IS 'CN_STOCK | CRYPTO；须与 instrument 一致';
COMMENT ON COLUMN strategies.instrument_id IS '驱动标的，对应 instruments.instrument_id';
COMMENT ON COLUMN strategies.interval IS '驱动周期：该标的该周期每根新 bar 触发一次 on_bar';
COMMENT ON COLUMN strategies.status IS 'DRAFT | ACTIVE | PAUSED | ERROR';
COMMENT ON COLUMN strategies.error_count IS '连续执行异常计数；≥5 自动置 ERROR';
COMMENT ON COLUMN strategies.last_error IS '最近一次异常摘要（截断存储）';

CREATE INDEX idx_strategies_active_lookup
    ON strategies (instrument_id, interval) WHERE status = 'ACTIVE';

CREATE TABLE strategy_versions (
    id                 BIGSERIAL PRIMARY KEY,
    strategy_id        BIGINT       NOT NULL REFERENCES strategies(id) ON DELETE CASCADE,
    version_no         INT          NOT NULL,
    dialect            VARCHAR(32)  NOT NULL,
    source_text        TEXT         NOT NULL,
    transpile_status   VARCHAR(32)  NOT NULL DEFAULT 'PENDING',
    transpile_error    TEXT,
    created_at         TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (strategy_id, version_no)
);

COMMENT ON TABLE strategy_versions IS '策略版本；P2 每次保存生成新版本，执行始终用最新版本';
COMMENT ON COLUMN strategy_versions.dialect IS 'PYTHON | PINE_LIKE | …（P2 仅 PYTHON 可激活）';
COMMENT ON COLUMN strategy_versions.source_text IS '用户源码（PYTHON 方言即最终执行码）';
COMMENT ON COLUMN strategy_versions.transpile_status IS 'PENDING | OK | FAILED；PYTHON 方言语法校验通过即 OK';
COMMENT ON COLUMN strategy_versions.transpile_error IS '校验/转译失败原因';

CREATE TABLE signals (
    id              BIGSERIAL PRIMARY KEY,
    strategy_id     BIGINT       REFERENCES strategies(id),
    book_id         BIGINT,
    instrument_id   VARCHAR(64)  NOT NULL,
    interval        VARCHAR(16)  NOT NULL,
    side            VARCHAR(16)  NOT NULL,
    strength        NUMERIC(18, 8),
    bar_time        TIMESTAMPTZ  NOT NULL,
    payload         JSONB,
    runner_id       VARCHAR(64),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_signals_source CHECK (
        (strategy_id IS NOT NULL AND book_id IS NULL)
        OR (strategy_id IS NULL AND book_id IS NOT NULL)
    )
);

COMMENT ON TABLE signals IS '信号事实表；策略信号由 strategy runner 直写，融合信号（P4）由融合引擎写入；Java/执行器只读';
COMMENT ON COLUMN signals.strategy_id IS '产生信号的策略；P4 融合信号为 NULL（与 book_id 二选一，CHECK 保证）';
COMMENT ON COLUMN signals.book_id IS 'P4 融合信号所属 Book；策略信号恒为 NULL';
COMMENT ON COLUMN signals.side IS 'BUY | SELL（FLAT 不落库）';

CREATE UNIQUE INDEX uq_signals_strategy
    ON signals (strategy_id, instrument_id, interval, bar_time) WHERE strategy_id IS NOT NULL;
CREATE UNIQUE INDEX uq_signals_book
    ON signals (book_id, instrument_id, interval, bar_time) WHERE book_id IS NOT NULL;
COMMENT ON COLUMN signals.strength IS '信号强度 0..1，策略自定义语义';
COMMENT ON COLUMN signals.bar_time IS '触发信号的 bar open_time；与策略 interval 对齐';
COMMENT ON COLUMN signals.payload IS '策略返回的扩展信息，如 {"reason":"up-bar"}';
COMMENT ON COLUMN signals.runner_id IS '写入该信号的 worker 实例标识，供审计';
COMMENT ON COLUMN signals.created_at IS '写入本库时间';

CREATE INDEX idx_signals_instrument_time ON signals (instrument_id, bar_time DESC);
```

### 4.2 沙箱数据库账号（P2 首次建立，P3/P4 沿用并扩展）

**不**随 Flyway 执行（应用账号通常无 CREATEROLE）。由 DBA 在 V7 迁移后执行 [`create_runtime_sandbox_role.sql`](../../../tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql)（见 README §策略/信号）：

```sql
-- 沙箱专用账号：只读行情与策略、只写信号
CREATE ROLE runtime_sandbox LOGIN PASSWORD :sandbox_password;
GRANT CONNECT ON DATABASE tradepulse TO runtime_sandbox;
GRANT USAGE ON SCHEMA public TO runtime_sandbox;
GRANT SELECT ON candles, instruments, strategies, strategy_versions TO runtime_sandbox;
GRANT UPDATE ON strategies TO runtime_sandbox; -- 仅用于 error_count / status=ERROR / last_error / updated_at
GRANT INSERT ON signals TO runtime_sandbox;
GRANT USAGE, SELECT ON SEQUENCE signals_id_seq TO runtime_sandbox;
-- 显式不授予：users / refresh_sessions / watchlist_* / exchange_* 等；
-- P3/P4 的 accounts/orders/fills 建表时默认对 runtime_sandbox 零权限。
-- 应用层约定：runner 不得改 strategies 的 name/instrument_id/user_id 等业务字段。
```

---

## 5. 策略 SDK 协议（`on_bar` 契约）

用户脚本必须定义：

```python
def on_bar(ctx):
    """
    ctx: dict，由 runner 构造：
      instrument_id, interval,
      bar:   {open_time, open, high, low, close, volume}   # 当前 bar（字符串十进制）
      bars:  [bar, ...]                                    # 含当前 bar 的历史窗口，旧→新，默认最近 300 根
      params: {...}                                        # 版本上携带的用户参数（P2 预留，可为空）
    return: None 或 dict：
      {"side": "BUY"|"SELL"|"FLAT", "strength": "0.5", "reason": "..."}
      缺省/None 视为 FLAT（不落库）
    """
```

示例（阳线做多）：

```python
def on_bar(ctx):
    bar = ctx["bar"]
    if float(bar["close"]) > float(bar["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT", "strength": "0", "reason": "flat"}
```

**协议要点**：

- 金额为字符串十进制（与 Java 端 JSON 约定一致），策略内自行 `Decimal`/`float`。
- `bars` 窗口是长驻进程才能提供的热状态——这是旧「每 bar spawn」方案做不到的，策略可在模块级缓存指标中间态（自行管理，runner 不保证跨版本保留）。
- runner 对返回值宽容解析：非 dict / 缺 `side` / 非法 side → 视为 FLAT 并记 debug 日志；`strength` 越界截断到 `[0,1]`。

---

## 6. Runner 内部设计

### 6.1 进程模型

```text
strategy_runner（单进程，asyncio）
 ├─ Listener 协程：psycopg LISTEN candle_updated；断线自动重连
 ├─ Sweep 协程：每 30s 兜底扫描 max(open_time) 落后补跑
 ├─ Executor 协程池（默认 4）：消费触发事件，逐策略执行 on_bar（线程池内同步执行用户代码，便于超时强控）
 └─ Registry：ACTIVE 策略缓存，60s 定时刷新 + LISTEN strategy_changed（Java 在策略状态变更时 NOTIFY）
```

- **超时强控**：用户代码在 `ThreadPoolExecutor` 中跑，`future.result(timeout=2)`；超时计一次异常（线程泄露风险接受，容器内存上限兜底）。
- **批量写**：同一触发事件产生的多条信号单事务 INSERT；唯一键冲突（重复触发）`ON CONFLICT DO NOTHING` 保证幂等。
- **优雅停机**：SIGTERM → 停 LISTEN → 等在飞任务（≤5s）→ 退出。

### 6.2 部署拓扑

| 项 | 起步（P2 验收） | 扩展 |
| --- | --- | --- |
| 部署单元 | 1 个容器/进程（可与 Java 同机） | 多实例按标的分片（后续按 `instrument_id` hash 派片） |
| 网络 | 出站仅 PG 5432 | 不变 |
| 资源 | 1C / 1G，cgroup 限额 | 按策略数横向加实例 |
| 配置 | `PG_DSN(runtime_sandbox)`、`RUNNER_ID`、`BARS_WINDOW=300`、`EXEC_TIMEOUT=2s` | — |

---

## 7. API

均需 Access Token；错误体沿用 `code`/`message`；金额 JSON 字符串。用户身份从 JWT 解析。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/v1/strategies` | 创建：`name`, `assetClass`, `instrumentId`, `interval`, `dialect`, `sourceText`；PYTHON 校验通过 → `status=ACTIVE`；PINE_LIKE → `status=ERROR` + `transpileStatus=FAILED` |
| GET | `/api/v1/strategies` | 当前用户策略列表（含最新版本状态） |
| GET | `/api/v1/strategies/{publicId}` | 详情 + 最新版本 `sourceText` / `transpileStatus` / `lastError` |
| POST | `/api/v1/strategies/{publicId}/pause` | ACTIVE → PAUSED（停止调度） |
| POST | `/api/v1/strategies/{publicId}/resume` | PAUSED/ERROR → ACTIVE（`errorCount` 清零） |
| GET | `/api/v1/strategies/{publicId}/signals` | 该策略最近信号（`limit` 默认 100，倒序） |

越权访问他人策略 → `403` + `FORBIDDEN`（对齐既有约定）。字段级形状见 [p2-strategy-signals-api](../api/2026-08-01-p2-strategy-signals-api.md)。

---

## 8. Testing & acceptance

### 8.1 测试

- Flyway V7 可重复应用；`runtime_sandbox` 账号权限断言（对 `signals` 可 INSERT、对 `users` 不可 SELECT）。
- runner 单测：mock 策略源 → 阳线策略产出 BUY；非法返回值视为 FLAT；超时策略计异常；连续 5 次异常 → ERROR。
- 幂等：同一 `(strategy, instrument, interval, bar_time)` 重复触发不产生重复行。
- 兜底扫描：停 LISTEN 状态下补 bar，30s 内被 sweep 补跑。
- API：越权 403；PINE_LIKE 创建后 `transpileStatus=FAILED`。

### 8.2 验收清单

- [x] PYTHON 策略保存即 ACTIVE，语法错误则 ERROR 且带原因（`StrategyApiTest`）
- [x] PINE_LIKE 保存显式 FAILED（不静默）（`StrategyApiTest`）
- [x] 加密 sync 新 bar → 2s 内 signals 出现对应行（bar 收涨策略）（`smoke_p2_signal.py` in-process / notify）
- [ ] 停 runner → 补几根 bar → 重启/兜底扫描后信号补齐、无重复（需 live runner + 30s sweep 手工验收）
- [ ] 沙箱进程 env 无任何密钥；容器出网仅 PG（`curl` 外网失败）— **待 DBA/运维** 容器 network policy
- [ ] `runtime_sandbox` 对非授权表访问被拒（PG 层报错）— **待 DBA** 执行 `create_runtime_sandbox_role.sql` 后断言
- [x] Java 代码库中无任何 `signals` 写路径（grep 验证）
- [x] 策略连续异常自动 ERROR，resume 后恢复（runner 单测 + `smoke_p2_signal.py` + `StrategyApiTest#resume_fromError`）

---

## 9. Out of scope reminders

DSL 转译服务、融合 Book、回测、下单、前端编辑器、策略 marketplace —— 均属后续。P2 只交付「保存 Python 策略 → 新 bar 自动产信号 → 可查询」的完整闭环与隔离底座。

---

## 10. Open decisions（已锁定，备查）

| 项 | 决定 |
| --- | --- |
| 执行架构 | 长驻 worker 池替代每 bar subprocess |
| 触发 | PG LISTEN/NOTIFY + 30s 轮询兜底（幂等去重） |
| 沙箱隔离 | 无密钥 + 无出网 + DB 最小权限（环境隔离优先于进程隔离） |
| signals 写入方 | strategy runner 直写；Java 只读 |
| 策略绑定 | 单标的 + 单周期（多标的/组合归 P4 Book） |
| DSL | 仅 PYTHON 可激活；PINE_LIKE 显式 FAILED |
| 用户身份 | JWT principal，禁止客户端传 userId |
| 迁移版本 | **V7**（V1–V6 已占用）；user_id BIGINT FK users |
| 转译服务 | P2 不建 HTTP 转译链路，PYTHON 本地校验 |
| 异常治理 | 单策略超时 2s；连续 5 次异常自动 ERROR |
