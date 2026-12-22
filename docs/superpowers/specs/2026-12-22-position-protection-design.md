# 持仓保护（保护性止损/止盈触发单、两腿互斥、裸仓兜底与异常处置）设计

> 日期：2026-12-22（第 28 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：契约与设计稿；R28-1（保护域与 Java 登记/只读 API）、R28-2（Deepcoin 触发单适配与本地替身）、R28-3（保护执行器与成交入账）、R28-4（裸仓检测/重试/兜底/人工处置）已按本文件落地并经 B 自验，待 A 独立评审。**AC-7 保持 `UNVERIFIED`；真实执行开关默认关闭，本轮不授权真实使用，不构成可上线。**
> 关联文档：[保护 API](./2026-12-22-position-protection-api.md) · [Deepcoin 真实执行设计](./2026-12-20-deepcoin-perpetual-real-execution-design.md) · [持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md) · [AC-7 验收清单](./2026-12-22-ac7-acceptance-checklist.md)
> 触发单证据：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/evidence/r28-0-ccxt-trigger-order-source.txt`（CCXT `js/src/deepcoin.js`，提交 `e6fea73192069540770c977f4e4e883d51feda39`，2026-12-15）。**所有真实 Deepcoin 触发单行为在 AC-7 真实环境验证前不视为已验证。**

## 1. 背景与决策

第 27 轮结束时 AC-1..AC-6 通过、AC-7 未验证；`plan.md` 的 P1 范围裁决要求真实启用前补齐保护性止损、两腿互斥、裸仓兜底与异常处置。2026-12-22 用户选择 **C：先补齐 AC-7 的前置能力再准备 AC-7 验收**。本轮把四项做成有测试证明的能力，并提供 AC-7 离线准备工具；**不解锁真实交易授权，不改变 AC-7 的 `UNVERIFIED` 状态**。

核心决定：

- 保护只覆盖 **REAL 交易经计划开仓且计划 input 带 `stop`/`target`** 的路径；反向信号只平仓、手动下单、PAPER/SHADOW 不登记。
- Java 在真实开仓订单所在**同一数据库事务**登记保护需求；Python 保护执行器随真实执行运行时按节拍扫描，负责挂触发单、追踪腿、两腿互斥、成交入账、裸仓告警、重试与兜底请求。
- 保护腿**不进入 `order_submit_intents`**、本地 `orders` 行永不为 `NEW`，避免污染停用/平仓/对账的 RESTING/UNKNOWN 在途判定；保护腿使用自己的 `client_order_id` 代次与状态机。
- 自动兜底**复用既有真实全平链路**（`PaperPositionService#closePositionShareWithPreflight` 创建市价平仓单 + `PENDING` 意图），由 Python 调 Java 内部接口发起；Python 绝不自行创建平仓 `orders`/`order_submit_intents`。
- 严格 D3「仅本交易」：保护、成交入账、兜底只作用于该保护所属 `trade_task_id` 的真实持仓；不凭同账户/同标的/同策略/同桶推定其他持仓归属。
- 真实 Deepcoin 触发单行为未在真实环境验证；真实执行开关默认关闭，`real_execution.send_allowed()` 为假时保护扫描整体跳过（不发起交易所读写、不改保护/腿状态）。

## 2. 范围与非目标

范围内：

- 迁移 `V71__position_protection.sql`：四表 `position_protections` / `protection_legs` / `protection_events` / `protection_actions`，扩展 `orders.order_source` CHECK 含 `PROTECTION`。
- Java：`PositionProtectionRegistrar` 登记与价格方向校验；`PositionProtectionQueryService` 只读查询；`ProtectionController` REST；`PositionProtectionActionExecutor`/`PositionProtectionService` 四个人工动作与内部兜底动作；`PaperPositionService.markProtectionCancelRequested`；`SecurityConfig` 放通内部保护动作路径（控制器自行校验令牌）；执行器角色 SQL 增补四表权限。
- Python：`execution_engine/deepcoin.py` 触发单适配；`execution_engine/protection.py` 执行器；`execution_engine/main.py` 注册扫描节拍；`execution_engine/db.py` `apply_protection_fill` 与共用账务内核；`execution_engine/admission_api.py` 内部动作客户端；`scripts/e2e/deepcoin_fake_server.py` 触发单替身；单测/集成测试。
- AC-7 准备：`scripts/e2e/ac7_acceptance_check.py`（纯标准库、离线）、脱敏样例、验收清单。

非目标（列入后续轮）：

- Web 保护面板（保护状态展示、处置按钮）；本轮以 REST + 离线证据验收。
- 在真实 Testnet/Demo 环境执行 AC-7（依赖用户准备环境、测试资产与另行书面授权）。
- 新增真实网络能力或更改真实提交总开关默认值。
- 修改既有永续账务公式、D3 归属裁决、停用并平仓/对账语义。
- 真实 Deepcoin 触发单协议验证与 `clOrdId` 回显确认。

## 3. 配置开关与环境变量

### 3.1 Java 配置

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `tradepulse.protection.default-fallback-mode` | `FULL_CLOSE` | 新登记保护的兜底模式；只接受 `FULL_CLOSE` / `ALERT_ONLY`，其它值登记时抛错（事务回滚） |
| `tradepulse.protection.max-retries` | `3` | 新登记保护的可重试次数上限（写入 `position_protections.max_retries`）；`<0` 登记时抛错 |
| `tradepulse.deepcoin.real-submit-armed` / `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | `false` | 真实提交总开关；默认关闭，只能部署环境变量打开 |
| `tradepulse.deepcoin.base-url` / `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | Deepcoin 基址 |
| `tradepulse.internal-token` / `TRADEPULSE_INTERNAL_TOKEN` | 空 | 内部接口令牌；空时内部保护接口返回 404 |

`application.yml` 中 `tradepulse.protection.*` 为固定默认值；可由 Spring Boot 属性/环境变量 relaxed binding（如 `TRADEPULSE_PROTECTION_DEFAULT_FALLBACK_MODE`、`TRADEPULSE_PROTECTION_MAX_RETRIES`）覆盖，部署时须与 Python 侧配置口径一致。

### 3.2 Python 环境变量

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `PROTECTION_SCAN_SEC` | `5.0` | `main.py` 保护扫描节拍（秒）；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC` | `5,15,60` | 逗号分隔退避序列（秒），序列末值重复；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_MAX_RETRIES` | `3` | 仅当保护行 `max_retries` 为空时的缺省；正常以 Java 登记写入的行值为准 |
| `TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` | `300` | `UNKNOWN`/`CANCEL_UNKNOWN` 腿超过该秒数仍无法查证 → 保护 `MANUAL_REVIEW`（与真实执行意图的 3600 秒不同） |
| `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC` | `300` | 裸仓重复告警间隔（秒） |
| `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` | `120` | 兜底平仓在途超时后发 `naked_alert(FALLBACK_TIMEOUT)` 的阈值（秒） |
| `TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC` | `30` | `SUBMITTING` 腿超过该秒数视为中断 → `UNKNOWN`（不重发） |
| `TRADEPULSE_PROTECTION_SCAN_LIMIT` | `50` | 单轮最多处理的保护数（轮转游标据此分页） |
| `TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC` | `10.0` | 单轮扫描时间预算（秒）；开始下一个保护前检查 |
| `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | 空/false | 真实发送武装开关；`send_allowed()` 唯一前提之一 |
| `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 执行引擎 Deepcoin 基址 |
| `TRADEPULSE_ALLOW_MAINNET` | 空/false | 仅 `1/true/TRUE` 视为允许非回环基址；与武装开关同时满足才允许写请求 |
| `TRADEPULSE_INTERNAL_TOKEN` | 空 | Java 内部接口 `X-Internal-Token` |
| `TRADEPULSE_RISK_API_BASE_URL` | `http://127.0.0.1:8080`（`risk_api` 缺省） | Python 调 Java 内部接口基址 |
| `TRADEPULSE_RISK_API_TIMEOUT_SEC` | `3.0` | Python 调内部接口超时（秒） |
| `PG_DSN` | 无（必填） | Python 直连 PostgreSQL DSN |

**写发送条件（`real_execution.send_allowed()`）**：`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` 为真，且（`TRADEPULSE_DEEPCOIN_BASE_URL` 主机为回环地址 `127.0.0.1`/`localhost`/`::1` 或 `TRADEPULSE_ALLOW_MAINNET` 为真）。不满足时：

- `run_protection_scan` 直接返回 `skipped_not_armed=1`，**不查询/不修改数据库中的保护、腿、事件状态，不创建交易所客户端，不发起任何交易所读写**；低层创建/撤销触发单函数亦有同一守卫（`writes_blocked` 计数）。
- 因此保护执行器的自动挂腿、撤腿、兜底动作请求与状态收敛都不会在未武装时发生；这是默认关闭状态下的安全边界。

## 4. 数据模型（迁移 V71）

迁移文件：`tradepulse-bootstrap/src/main/resources/db/migration/V71__position_protection.sql`。不修改历史迁移，无历史数据回填。

### 4.1 `orders.order_source` 扩展

```sql
ALTER TABLE orders DROP CONSTRAINT ck_orders_order_source;
ALTER TABLE orders ADD CONSTRAINT ck_orders_order_source
  CHECK (order_source IN ('MANUAL', 'PLAN', 'LIQUIDATION', 'PROTECTION'));
```

### 4.2 `position_protections`

| 列 | 类型/约束 | 说明 |
| --- | --- | --- |
| `id` | `BIGSERIAL PK` | 内部 id；也用于 `client_order_id` 的 base36 编码 |
| `public_id` | `UUID NOT NULL UNIQUE` | REST/内部接口对外标识 |
| `account_id` | `BIGINT NOT NULL REFERENCES accounts(id)` | 账户归属 |
| `trade_task_id` | `BIGINT NOT NULL REFERENCES trade_tasks(id) ON DELETE CASCADE` | D3 归属边界 |
| `allocation_id` | `BIGINT REFERENCES strategy_allocations(id) ON DELETE SET NULL` | 资金桶归属（可空，取入场订单的 allocation） |
| `entry_order_id` | `BIGINT NOT NULL UNIQUE REFERENCES orders(id) ON DELETE CASCADE` | 入场订单；唯一保证一入场单至多一条保护 |
| `connection_id` | `BIGINT NOT NULL REFERENCES exchange_connections(id)` | 执行连接 |
| `instrument_id` / `inst_id` | `VARCHAR(64)` / `VARCHAR(32)` | 行情标的（如 `BINANCE:SWAP:BTC-USDT`）/ Deepcoin `instId` |
| `venue` | `VARCHAR(16) NOT NULL DEFAULT 'DEEPCOIN'` | 交易所 |
| `direction` | `VARCHAR(8) NOT NULL`，CHECK `LONG/SHORT` | 持仓方向 |
| `entry_price` | `NUMERIC(36,18) NOT NULL` | 计划 `input.entry` |
| `stop_price` | `NUMERIC(36,18)`，`>0`（可空） | 计划 `input.stop` |
| `take_profit_price` | `NUMERIC(36,18)`，`>0`（可空） | 计划 `input.target` |
| `planned_quantity` | `NUMERIC(36,18) NOT NULL` | 入场订单数量（基础数量） |
| `contracts` | `NUMERIC(36,18)`，可空，`>0` 且整数 | 执行器按当前持仓换算并更新的张数 |
| `contract_value` | `NUMERIC(36,18)` | 入场意图的 `contract_value`（`ctVal`） |
| `leverage` | `INTEGER NOT NULL`，CHECK `1..10` | 入场订单杠杆 |
| `status` | `VARCHAR(24) NOT NULL`，CHECK 11 值 | 见 §6 |
| `fallback_mode` | `VARCHAR(16) NOT NULL DEFAULT 'FULL_CLOSE'`，CHECK `FULL_CLOSE/ALERT_ONLY` | 保护级兜底模式 |
| `retry_count` / `max_retries` | `INTEGER NOT NULL DEFAULT 0/3`，均 `>=0` | 已用重试次数 / 上限 |
| `next_retry_at` | `TIMESTAMPTZ` | `RETRY_WAIT` 下次可重挂时间 |
| `naked_since` / `last_naked_alert_at` | `TIMESTAMPTZ` | 裸仓开始时间 / 最近告警时间 |
| `cancel_requested_at` | `TIMESTAMPTZ` | 既有平仓路径建单同事务置位，执行器据此撤腿且不再重挂 |
| `fallback_order_id` | `BIGINT REFERENCES orders(id) ON DELETE SET NULL` | 兜底全平单 |
| `fallback_requested_at` | `TIMESTAMPTZ` | 兜底请求时间（超时告警基准） |
| `closed_at` | `TIMESTAMPTZ` | 终态时间（包括 `VOIDED`） |
| `last_error` / `last_detail` | `VARCHAR(64)` / `TEXT` | 最近错误码与明细 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 时间戳 |

CHECK 约束：`ck_pp_direction`、`ck_pp_prices`（`stop_price IS NOT NULL OR take_profit_price IS NOT NULL`）、`ck_pp_stop_positive`、`ck_pp_tp_positive`、`ck_pp_leverage`、`ck_pp_status`、`ck_pp_fallback_mode`、`ck_pp_retries`、`ck_pp_contracts`。索引：`ix_pp_trade_task_status(trade_task_id,status)`、`ix_pp_status_retry(status,next_retry_at)`、`ix_pp_account_status(account_id,status)`。

### 4.3 `protection_legs`

| 列 | 类型/约束 | 说明 |
| --- | --- | --- |
| `id` | `BIGSERIAL PK` | 腿 id |
| `protection_id` | `BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE` | 所属保护 |
| `leg_type` | `VARCHAR(16) NOT NULL`，CHECK `STOP_LOSS/TAKE_PROFIT` | 腿类型 |
| `attempt_no` | `INTEGER NOT NULL`，CHECK `>=1` | 代次；同一保护同类型从 1 递增 |
| `client_order_id` | `VARCHAR(20) NOT NULL UNIQUE`，CHECK `^[A-Z0-9]{1,20}$` | 交易所幂等/对账键，格式见 §7.3 |
| `order_id` | `BIGINT UNIQUE REFERENCES orders(id) ON DELETE SET NULL` | 本地保护腿订单行（可空：被拒/未受理时尚未创建） |
| `venue_order_id` | `VARCHAR(64)` | 交易所触发单 `ordId`；部分唯一索引 `(venue_order_id) WHERE NOT NULL` |
| `trigger_price` | `NUMERIC(36,18) NOT NULL` | 触发价（取保护 stop/target） |
| `contracts` | `NUMERIC(36,18) NOT NULL`，CHECK `>0` 且整数 | 本次挂单张数 |
| `base_quantity` | `NUMERIC(36,18) NOT NULL` | `contracts × contract_value`（基础数量） |
| `side` / `pos_side` | `VARCHAR(8)`，CHECK `BUY/SELL` / `long/short` | 平仓方向：LONG→`side=SELL,posSide=long`；SHORT→`BUY,short` |
| `status` | `VARCHAR(16) NOT NULL`，CHECK 11 值 | 见 §6.3 |
| `filled_contracts` | `NUMERIC(36,18) NOT NULL DEFAULT 0` | 已成交张数 |
| `avg_fill_px` | `NUMERIC(36,18)` | 成交均价（按张数加权） |
| `fee_total` / `fee_ccy` | `NUMERIC(36,18) DEFAULT 0` / `VARCHAR(16)` | 手续费合计（仅 USDT）/ 币种 |
| `realized_pnl` | `NUMERIC(36,18) NOT NULL DEFAULT 0` | 已实现盈亏合计 |
| `error_code` / `last_error` / `raw_last_response` | `VARCHAR(64)` / `TEXT` / `JSONB` | 最近错误与原始回执（内部保存，不返回 REST 视图） |
| `submitted_at` / `opened_at` / `triggered_at` / `filled_at` / `cancelled_at` | `TIMESTAMPTZ` | 各阶段时间 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 时间戳 |

约束：`uq_pl_generation UNIQUE (protection_id, leg_type, attempt_no)`；`uq_pl_venue_order_id` 部分唯一；索引 `ix_pl_protection_status(protection_id,status)`。

### 4.4 `protection_events`

`id BIGSERIAL PK`、`protection_id BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE`、`leg_id BIGINT REFERENCES protection_legs(id) ON DELETE SET NULL`、`event_type VARCHAR(48) NOT NULL`、`detail JSONB NOT NULL DEFAULT '{}'`、`actor VARCHAR(64) NOT NULL DEFAULT 'SYSTEM'`、`reason VARCHAR(500)`、`created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`。索引：`ix_pe_protection(protection_id,id)`、`ix_pe_type(protection_id,event_type,created_at)`。

### 4.5 `protection_actions`

`id BIGSERIAL PK`、`public_id UUID NOT NULL UNIQUE`、`protection_id BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE CASCADE`、`action VARCHAR(24) NOT NULL` CHECK `REARM/FALLBACK_CLOSE/ACCEPT_ALERT_ONLY/MARK_RESOLVED`、`actor VARCHAR(64) NOT NULL`（`SYSTEM` 或 `user:<userPublicId>`）、`reason VARCHAR(500)`、`idempotency_key VARCHAR(80)`、`status VARCHAR(16) NOT NULL` CHECK `PENDING/APPLIED/REJECTED/FAILED`、`status_before/status_after VARCHAR(24)`、`error_code VARCHAR(64)`、`result JSONB`、`created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`、`applied_at TIMESTAMPTZ`。约束 `uq_pa_idempotency UNIQUE (protection_id, action, idempotency_key)`（PostgreSQL 允许多个 NULL，故 REST 无幂等键动作可逐次记录）；索引 `ix_pa_protection_status(protection_id,status)`。

### 4.6 执行器数据库角色

`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` 追加：

```sql
GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE position_protections, protection_legs, protection_events, protection_actions TO runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE position_protections_id_seq, protection_legs_id_seq, protection_events_id_seq, protection_actions_id_seq TO runtime_executor;
```

既有最小权限保持不变（`strategy_allocations` 仍仅 `SELECT`，`risk_limits`/`execution_modes` 无权限）。

## 5. 登记规则（Java，R28-1）

实现位置：`PositionProtectionRegistrar`，调用点 `PositionPlanService#doExecute`。

- **仅 REAL 任务**：`task.execution_channel == REAL`；PAPER/SHADOW、反向信号只平仓分支、手动下单不校验也不登记。
- **校验时机（零写入 fail-closed）**：`validatePlanProtection` 在计划执行取得资金桶门与开仓守卫之后、订单落库之前调用。若 `input.stop` 与 `input.target` 均为空/空白：直接返回，不登记、不校验，保持既有 REAL 行为（既有 AC-5/AC-6 测试计划的 input 不含 stop/target）。
- **至少一个非空时的严格方向校验**（严格不等号；只校验非空的那一个）：
  - `entry` 必须存在且 `> 0`；`stop`/`target` 若存在必须 `> 0`；
  - LONG：`stop < entry` 且 `target > entry`；SHORT：`stop > entry` 且 `target < entry`；
  - `side` 语义沿用既有计划：`SHORT` → SHORT，其余 → LONG；
  - 非法时抛 `ApiException(VALIDATION_ERROR, 422)`，`message = "PROTECTION_PRICE_INVALID: <原因>"`，`messageZh = "保护价格方向非法：<原因>"`。原因包括入场价缺失/非正、价格非合法十进制、止损/止盈非正、方向非法（如 LONG 止损不低于入场、LONG 止盈不高于入场、SHORT 相反）。真实开仓被拒、零订单/零意图/零保护残留（测试 `d_invalidDirection_rejectedWith422_and_zeroResidue` 覆盖）。
- **登记时机（同事务原子性）**：在订单与 `order_submit_intents` 已落库、计划置 `EXECUTED` 之前调用 `registerRealEntry`；不开启新事务（REQUIRED）。开仓被拒、准入失败、后续异常或事务回滚时保护记录与 `registered` 事件一并回滚（测试 `d_admissionFailure_leavesNoProtectionResidue`）。
- **字段来源**：`account_id`/`allocation_id`/`instrument_id`/`connection_id` 取入场订单（connection 缺失回退 `task.execution_connection_id`）；`inst_id`/`contracts`/`contract_value` 取入场意图（缺失或非法抛 `IllegalStateException` 使事务回滚）；`direction` 由 `input.side` 归一；`entry_price/stop/target` 取 `input.entry/stop/target`；`planned_quantity = entryOrder.quantity`；`leverage = entryOrder.leverage`（缺省 1）；`venue` 取订单 venue（缺省 `DEEPCOIN`）；`status=PENDING`；`fallback_mode` 取 `tradepulse.protection.default-fallback-mode`；`retry_count=0`；`max_retries` 取 `tradepulse.protection.max-retries`。
- **幂等**：按唯一 `entry_order_id` 查询；已存在则直接返回，不重复写事件（测试 `e_repeatedPlanExecutionWithIdempotentOrder_keepsSingleProtection`：同一 `clientOrderId` 幂等返回既有入场订单时仍只有一条保护、一条 `registered` 事件）。
- **审计事件**：`protection_events` 插入 `registered`（`actor=SYSTEM`），`detail` 含 `planPublicId, entryOrderId, entryOrderPublicId, direction, entryPrice, stop, target, plannedQuantity, fallbackMode, maxRetries`。

## 6. 状态机

### 6.1 保护状态（`position_protections.status`）

| 状态 | 含义 | 终态 |
| --- | --- | --- |
| `PENDING` | Java 已登记，等待 Python 首次处理 | 否 |
| `ATTACHING` | Python 正在挂腿 / 重挂新代次 / resize 后重挂 | 否 |
| `ATTACHED` | 所有必需的腿均为 `OPEN` 且张数等于当前持仓换算张数 | 否 |
| `TRIGGERED` | 至少一腿已触发，正在撤另一腿并入账 / 等待成交 | 否 |
| `RETRY_WAIT` | 可重试失败后等待 `next_retry_at` | 否 |
| `RETRY_EXHAUSTED` | 重试耗尽（或不可重试失败）；等待进入兜底/仅告警 | 否 |
| `FALLBACK_CLOSE` | 已创建系统兜底动作，等待/执行 Java 全平链路与入账 | 否 |
| `ALERT_ONLY` | 仅告警模式，不自动全平 | 否 |
| `MANUAL_REVIEW` | 异常待人工处置（UNKNOWN 未决超时、兜底失败/未知、超卖、resize/取消未知等） | 否 |
| `CLOSED` | 保护正常收敛结束（持仓归零或人工 `MARK_RESOLVED`） | 是 |
| `VOIDED` | 入场终态未成交（从未有持仓），保护作废 | 是 |

### 6.2 保护状态迁移表

| 源状态 | 目标状态 | 触发条件 | 执行方 | 主要事件 |
| --- | --- | --- | --- | --- |
| （新登记） | `PENDING` | REAL 计划开仓且 input 至少一个 stop/target，同事务登记 | Java | `registered` |
| `PENDING`/`ATTACHING` | `VOIDED` | 持仓 ≤0 且无腿、入场状态为 `NEVER_FILLED`（意图 REJECTED/CANCELED 或订单终态未成交） | Python | `voided` |
| `PENDING` | `ATTACHING` | 持仓 >0、合约规格/张数换算成功 | Python | `attach_started(retry=false)` |
| `ATTACHING` | `ATTACHED` | 所有必需腿最新代次均 `OPEN` 且 `contracts == desired_contracts` | Python | `attached` |
| `ATTACHING`/`ATTACHED` | `RETRY_WAIT` | 腿被拒且可重试且 `retry_count < max_retries`；或 `ATTACHED/ATTACHING/RETRY_WAIT` 下腿被外部撤销 | Python | `leg_rejected`/`leg_cancelled_externally` + `retry_scheduled` |
| `ATTACHING`/`ATTACHED` | `RETRY_EXHAUSTED` | 创建失败且（不可重试 或 `retry_count >= max_retries`）；同上外部撤销耗尽 | Python | `leg_rejected`/`leg_cancelled_externally` + `retry_exhausted` |
| `RETRY_WAIT` | `ATTACHING` | 到达 `next_retry_at`（`now >= next_retry_at`） | Python | `attach_started(retry=true)` |
| `ATTACHING`/`ATTACHED`/`RETRY_WAIT`/`RETRY_EXHAUSTED`/`ALERT_ONLY`/`PENDING` | `TRIGGERED` | 任一腿触发（成交/挂单消失+历史/查单） | Python | `leg_triggered`（reconcile 时另有 `leg_reconciled`） |
| `RETRY_EXHAUSTED` | `ALERT_ONLY` | `fallback_mode=ALERT_ONLY` | Python | `alert_only_accepted(source=SYSTEM)` |
| `RETRY_EXHAUSTED` | `FALLBACK_CLOSE` | `fallback_mode=FULL_CLOSE`：同事务插入 `protection_actions(SYSTEM,FALLBACK_CLOSE,'auto-fallback',PENDING)` + 置状态 + `fallback_requested` | Python | `fallback_requested` |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | Java 内部动作返回失败/拒绝（动作 FAILED），或兜底平仓意图 `REJECTED/CANCELED`（`FALLBACK_REJECTED`） | Java/Python | `fallback_failed` |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | 兜底平仓意图 `UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`（`FALLBACK_UNKNOWN`） | Python | `fallback_unknown`（`_set_manual_review` 事件） |
| `FALLBACK_CLOSE` | `FALLBACK_CLOSE` | Java 内部接口不可用/非 2xx/不可解析：动作保持 `PENDING`、写退避 `result`，后续按退避重试（Python 绝不自行建单） | Python | （无新事件，记录 `fallback_unavailable` 计数与元数据） |
| `FALLBACK_CLOSE` | `CLOSED` | 持仓归零（既有提交器发全平单并成交入账） | Python | `fallback_filled`（一次）+ `closed` |
| 任意非终态 | `MANUAL_REVIEW` | 持仓方向与保护方向不符/合约价值缺失/持仓张数非整数；UNKNOWN/CANCEL_UNKNOWN 超期；UNKNOWN 查证为未创建/已撤销且自 `REARM` 前未处理；`CANCEL_PENDING` 中断转 `CANCEL_UNKNOWN`；resize 撤单 UNKNOWN；成交入账失败；超卖 | Python | `leg_reconciled`/`oversell_detected`/`leg_cancel_unknown` 等（`last_error` 记码） |
| 任意非终态 | `MANUAL_REVIEW` | REST `FALLBACK_CLOSE` 预检或内层链路失败（见 §10.5/§6.4） | Java | `fallback_failed` |
| `TRIGGERED`/`ATTACHED`/`ALERT_ONLY`/`RETRY_EXHAUSTED`/`PENDING` 等非终态 | `CLOSED` | 该任务持仓归零且无阻塞腿（`OPEN/PENDING/SUBMITTING/UNKNOWN/CANCEL_UNKNOWN/CANCEL_PENDING/TRIGGERED`）；或 `MANUAL_REVIEW` 下人工 `MARK_RESOLVED` | Python/Java | `closed`（人工时 `detail.manual=true`） |
| 非终态（除 `MANUAL_REVIEW` 外） | `MANUAL_REVIEW` 保持 | 持仓归零时若状态为 `MANUAL_REVIEW`，Python 清除裸仓字段但不自动转 `CLOSED`，等待人工 `MARK_RESOLVED` | Python | — |

说明：

- `MANUAL_REVIEW` 下持仓归零保持 `MANUAL_REVIEW`（不自动关闭），防止未核实的 UNKNOWN 腿在无人确认下消失；人工 `MARK_RESOLVED` 才置 `CLOSED`。
- `cancel_requested_at` 置位时：执行器仍撤 PENDING/OPEN 腿并入账，但跳过裸仓检测/告警（不设置 `naked_since`，已有则清除），且 `_maybe_resize`/`_attach_missing_legs` 不重挂；持仓归零后按上表收敛（若状态 `MANUAL_REVIEW` 仍保持）。`CANCEL_REQUESTED` 撤单动作本身不改变状态（测试 `test_protection_cancel_requested_cancels_legs_without_reattach` 中保护停在 `ATTACHED`、双腿 `CANCELLED`）。
- `ATTACHED` 下外部撤掉一腿：立即置 `RETRY_WAIT` 并递增 `retry_count`，下一轮到点后新代次重挂；若耗尽按 `RETRY_EXHAUSTED` 走兜底/仅告警。
- 两腿都成交且总平仓量不超过持仓量时：两腿均 `FILLED`、保护 `TRIGGERED`，入账两笔后若仍有余仓则进入裸仓告警（见 §8.4）；余仓归零后 `CLOSED`。

### 6.3 腿状态机与 UNKNOWN/CANCEL_UNKNOWN 收敛

`protection_legs.status` 取值：

`PENDING → SUBMITTING → OPEN → TRIGGERED → FILLED`
`OPEN → CANCEL_PENDING → CANCELLED`
`PENDING/SUBMITTING → REJECTED`
`SUBMITTING → UNKNOWN`（不重发）
`CANCEL_PENDING → CANCEL_UNKNOWN`（不重复撤）

| 迁移 | 条件/行为 |
| --- | --- |
| 新代次 `PENDING` | `_attach_missing_legs` 创建并写 `leg_created`；`attempt_no = max+1`（首次为 1） |
| `PENDING → SUBMITTING` | 发送前同事务写状态并提交，记 `leg_submitted`（两阶段：先持久化再 HTTP） |
| `SUBMITTING → OPEN` | 交易所受理（`Accepted`，拿到 `venue_order_id`）；创建/绑定本地 `orders` 行；写 `leg_accepted` |
| `SUBMITTING → REJECTED` | 明确拒绝（`Rejected.code/msg` 原样保存）；写 `leg_rejected`，进入重试/耗尽判定 |
| `SUBMITTING → UNKNOWN` | 超时/断连/响应不可解析/缺 `ordId`；写 `leg_unknown`；**绝不重发同 `clientOrderId`，也不换号新建** |
| `SUBMITTING → UNKNOWN`（恢复） | 扫描开始时 `SUBMITTING` 超过 `TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC`（30s）→ `UNKNOWN`，`last_error=SUBMITTING_INTERRUPTED`，写 `leg_unknown` |
| `OPEN → TRIGGERED` | 触发发现：撤单验证回报 `TRIGGERED`、挂单缺失且有成交、历史非撤单行、或查单 `filled/partially_filled`；若此时无本地订单行则补建；写 `leg_triggered` |
| `TRIGGERED → FILLED` | `apply_protection_fill` 累计 `filled_contracts >= contracts`；写 `fill_booked`；订单行同事务置 `FILLED` |
| `TRIGGERED` 部分成交 | 保持 `TRIGGERED`，累加 `filled_contracts`、均价、手续费、已实现盈亏；订单行保持 `SUBMITTED`（价格更新为均价） |
| `PENDING → CANCELLED` | 未提交的本地取消（`POSITION_ZERO`/`SIBLING_TRIGGERED`/`CANCEL_REQUESTED`/`TERMINAL_CLEANUP`）；写 `leg_cancelled`（必要时 `sibling_cancelled`，`neverSubmitted=true`） |
| `OPEN → CANCEL_PENDING → CANCELLED` | 主动撤单：先持久化 `CANCEL_PENDING` + `leg_cancel_requested`，再 HTTP；受理后 `CANCELLED` + 订单行 `CANCELLED` + `leg_cancelled`（sibling 时 `sibling_cancelled`） |
| 撤单被拒 `CANCEL_PENDING` | 以挂单/历史/成交/查单复核：确认已触发 → `TRIGGERED`（`leg_reconciled` + `sibling_cancelled(outcome=TRIGGERED)`）；确认已撤 → `CANCELLED`；无法确认 → 恢复 `OPEN` 并记录（不重复撤/不重下）；确认触发的成交由 `_monitor_legs`/`_book_collected_fills` 入账 |
| `OPEN → CANCELLED`（外部撤） | 历史 `triggerTime==0` 或查单 `canceled`；`error_code=CANCELLED_EXTERNALLY`，写 `leg_cancelled_externally`；保护在 `ATTACHING/ATTACHED/RETRY_WAIT` 时调度重试 |
| `CANCEL_PENDING → CANCEL_UNKNOWN` | 撤单超时/断连/不可解析；写 `leg_cancel_unknown`；保护非终态/非 `MANUAL_REVIEW` 时置 `MANUAL_REVIEW`（`last_error=CANCEL_UNKNOWN`） |
| `CANCEL_PENDING → CANCEL_UNKNOWN`（恢复） | 扫描开始发现 `CANCEL_PENDING` → `CANCEL_UNKNOWN`（`CANCEL_PENDING_INTERRUPTED`），保护置 `MANUAL_REVIEW` |
| `UNKNOWN → OPEN` | 查证：挂单列表匹配到该腿（按 `venue_order_id`；无 `venue_order_id` 时仅当响应回显 `clOrdId`）；写 `leg_reconciled(outcome=open)`，补建/绑定订单行 |
| `UNKNOWN → CANCELLED` | 历史行 `triggerTime==0` 或查单/历史确认已撤；`error_code=UNKNOWN_RESOLVED_CANCELLED`，写 `leg_reconciled(outcome=cancelled)`；若自该腿进入未决后无已应用 `REARM`，保护非终态 → `MANUAL_REVIEW` |
| `UNKNOWN → REJECTED` | 查证明确未创建：仅在挂单/历史列表可读、且（若有行则响应回显了 `clOrdId` 字段，或列表为空）时认定；`error_code=UNKNOWN_RESOLVED_NOT_CREATED`，写 `leg_reconciled(outcome=not_created)`；无 `REARM` 时保护 → `MANUAL_REVIEW`。**响应列表不含 `clOrdId` 且无 `venue_order_id` 时判为 ambiguous，保持 `UNKNOWN` 直到超期 `MANUAL_REVIEW`，绝不推断未创建** |
| `UNKNOWN → TRIGGERED` | 历史非撤单行、或查单已成交；先转 `TRIGGERED`，成交由后续/同轮 `_monitor_legs` 入账 |
| `CANCEL_UNKNOWN → CANCELLED` | 挂单已无、成交未匹配、历史 `triggerTime==0`/查单 `canceled`/查单 `NOT_FOUND` 且历史可读；写 `leg_reconciled(outcome=cancelled, source=cancel_unknown_reconcile)` |
| `CANCEL_UNKNOWN → TRIGGERED` | 挂单已无但有成交/历史非撤单/查单已成交；写 `leg_triggered` 并进入成交入账 |
| `CANCEL_UNKNOWN` 仍挂 | 挂单仍在：不重复撤、不重下；超期（`TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`）→ `leg_reconciled(unresolved=true)` + 保护 `MANUAL_REVIEW(LEG_UNKNOWN_TIMEOUT)` |
| `UNKNOWN/CANCEL_UNKNOWN` 超期 | 以腿 `updated_at → submitted_at → created_at` 为基准；`now - base >= 阈值`（默认 300s）→ `leg_reconciled(unresolved=true)` + 保护 `MANUAL_REVIEW`，`last_error=LEG_UNKNOWN_TIMEOUT` |

**UNKNOWN 严格不重发**：`plan_leg_attachment` 对 `UNKNOWN/CANCEL_UNKNOWN/SUBMITTING/TRIGGERED/FILLED` 返回 `STOP`；仅 `CANCELLED/REJECTED`（或缺失）才允许 `CREATE_NEW` 新代次。查证明确为未创建/已撤销后，因保护进入 `MANUAL_REVIEW`，必须经人工 `REARM` 才恢复 `ATTACHING` 并由执行器开新代次（`attempt_no+1`，新 `client_order_id`）；`_rearm_applied_since` 以 `protection_actions(REARM, APPLIED, applied_at >= leg.updated_at)` 防止 REARM 后同轮结清又被自身判回 `MANUAL_REVIEW`。

### 6.4 人工动作（REST）状态效果

动作明细、请求/响应字段、错误码见 [API 文档](./2026-12-22-position-protection-api.md)。状态效果摘要：

| 动作 | 合法前置 | 状态/字段效果 | outcome |
| --- | --- | --- | --- |
| `REARM` | 状态 ∈ `MANUAL_REVIEW/ALERT_ONLY/RETRY_EXHAUSTED`；任务持仓 >0；无在途兜底平仓意图（`fallback_order_id` 对应意图非终态） | → `ATTACHING`，`retry_count=0`，`next_retry_at=now`，清空 `last_error/last_detail`；执行器后续对缺失/已取消/已拒绝腿开新代次；旧 UNKNOWN/CANCEL_UNKNOWN 仍先只读查证 | `REARMED` |
| `FALLBACK_CLOSE` | 状态任意（终态走 `ALREADY_CLOSED`）；无持仓走 `NO_POSITION`；其余经锁前预检后创建/复用全平单 | 终态不变；无持仓不变；已有在途非保护平仓单 → `FALLBACK_CLOSE`；新建平仓单成功 → `FALLBACK_CLOSE` + `fallback_order_id/fallback_requested_at/cancel_requested_at`；预检/链路失败 → `MANUAL_REVIEW`（非终态）+ `last_error=FALLBACK_REJECTED` | `ALREADY_CLOSED` / `NO_POSITION` / `EXISTING_CLOSE` / `CLOSE_SUBMITTED` |
| `ACCEPT_ALERT_ONLY` | 非终态且非 `FALLBACK_CLOSE` | `fallback_mode=ALERT_ONLY`；状态若 ∈ `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` → `ALERT_ONLY`，否则保持原状态（如 `ATTACHED` 继续保护） | `ALERT_ONLY_ACCEPTED` |
| `MARK_RESOLVED` | 任务持仓 = 0；终态走 `ALREADY_CLOSED`（applied=true 不改状态） | → `CLOSED`，`closed_at=now`，`cancel_requested_at=now` | `RESOLVED` / `ALREADY_CLOSED` |

拒绝/失败审计：业务拒绝（非法迁移/空仓/持仓未清零/兜底在途）写 `protection_actions(REJECTED)` 与 `manual_action_rejected` 事件；兜底预检失败或内层链路异常写 `protection_actions(FAILED)` 与 `fallback_failed` 事件；成功写 `APPLIED` 与对应事件（`manual_action_applied`/`alert_only_accepted`/`closed`/`fallback_submitted`）。动作失败后事务提交动作/事件记录，门面再抛出原始错误（REST 返回错误信封）；内层平仓链路抛 `ApiException` 会用 `FallbackCloseFailedException` 让外层事务整体回滚，再由门面在回滚后的独立事务调用 `recordFallbackFailure` 落 `FAILED` 动作、`fallback_failed` 事件与 `MANUAL_REVIEW`（沿用同一锁序），避免 `UnexpectedRollbackException` 丢失审计。

## 7. 触发单适配与证据级别（R28-2）

实现位置：`runtime/python/tradepulse_runtime/execution_engine/deepcoin.py`（`build_trigger_order_payload`、`trigger_hit`、`classify_rejection`、`validate_trigger_client_order_id`、`place_trigger_order`、`cancel_trigger_order`、`list_trigger_pending`、`list_trigger_history`、`trigger_pending_page`、`trigger_history_page`）。

### 7.1 证据来源与级别

- 证据文件：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/evidence/r28-0-ccxt-trigger-order-source.txt`。
- 来源：CCXT `js/src/deepcoin.js`，提交 `e6fea73192069540770c977f4e4e883d51feda39`（2026-12-15），sha256 `777cfc44645a039537a8cc5ca455070a798c1ffddf191742854affafd52a8865`。
- **证据级别：CCXT 源码推断，不是 Deepcoin 官方文档确认，也未在真实环境验证。** 以下路径、字段、响应样例、触发语义均来自该源码与注释；真实交易所是否接受 `clOrdId`、是否回显、触发后的普通单与成交查询语义、挂单分页 `index` 参数均未验证。文档中的请求/响应样例为替身与源码推断，不是真实回执。

### 7.2 路径与请求/响应契约

| 操作 | 方法与路径 | 请求 | 说明 |
| --- | --- | --- | --- |
| 创建触发单 | `POST /deepcoin/trade/trigger-order` | 见下 | 返回 `{code,msg,data:{ordId,clOrdId?,sCode,sMsg}}`；`code=="0"` 且 `sCode=="0"` 且 `ordId` 非空才视为受理 |
| 查询触发挂单 | `GET /deepcoin/trade/trigger-orders-pending` | `instId, instType=SWAP, index=<从1开始>, limit=100` | 分页直到页长 <100 或空页；超页数上限 `PAGINATION_INCOMPLETE`（读失败） |
| 查询触发历史 | `GET /deepcoin/trade/trigger-orders-history` | `instId, instType=SWAP, limit=100, after=<上一页最后 ordId>` | 按 `ordId` 倒序，`after` 游标；页去重、无进展/超页数 → `PAGINATION_INCOMPLETE` |
| 撤销触发单 | `POST /deepcoin/trade/cancel-trigger-order` | `{"instId": "...", "ordId": "..."}` | 返回 `{ordId,clOrdId?,sCode,sMsg}`；`code=="0"` 且 `sCode=="0"` 视为受理 |

创建请求体字段**恰为**（由 `build_trigger_order_payload` 构造，不发送 `instType`/`triggerPxType`/`price`/`reduceOnly`）：

```json
{
  "instId": "BTC-USDT-SWAP",
  "productGroup": "Swap",
  "sz": "3",
  "side": "sell",
  "orderType": "market",
  "triggerPrice": "90000",
  "isCrossMargin": 1,
  "tdMode": "cross",
  "posSide": "long",
  "mrgPosition": "merge",
  "clOrdId": "TPP0000001S001"
}
```

- 方向映射：LONG 平仓 → `side=sell, posSide=long`；SHORT 平仓 → `side=buy, posSide=short`。
- `orderType` 固定 `market`；`tdMode=cross`、`mrgPosition=merge`、`isCrossMargin=1`、`productGroup=Swap`；`sz` 为整数张数字符串（由持仓数量 / `contract_value` 换算为整数张，非整数或非正 → 保护 `MANUAL_REVIEW`，不猜测）。
- `triggerPrice` 沿用 `round_price` 按 `tickSz` 取整：`buy` 向下取整、`sell` 向上取整（不改善价格）；`tickSz` 缺失 → `INSTRUMENT_SPEC_UNAVAILABLE` 转 `MANUAL_REVIEW`。
- 触发判定（`trigger_hit`，替身与测试共用；真实交易所触发语义未验证）：LONG：止损 `last <= trigger`、止盈 `last >= trigger`；SHORT：止损 `last >= trigger`、止盈 `last <= trigger`。四参数调用按触发单 side 规则（sell 在 `last <= trigger`、buy 在 `last >= trigger`）。
- 响应匹配（`_match_trigger_row`）：优先 `venue_order_id == ordId`（若响应同时回显 `clOrdId` 须一致）；无 `venue_order_id` 时仅当响应回显 `clOrdId` 且等于 `client_order_id` 才认定；不得凭 `side/sz/价格` 推断为已创建。
- 挂单/历史响应样例（CCXT 注释与替身）：包含 `instType,instId,ordId,triggerPx,ordPx,sz,ordType,side,posSide,tdMode,triggerOrderType,triggerPxType,lever,triggerTime,uTime,cTime,errorCode,errorMsg` 等；**响应样例无 `clOrdId`、无 `state/accFillSz`**（真实响应是否回显 `clOrdId` 未验证；替身提供 `set_trigger_echo_client_order_id(False)` 模拟不回显）。历史行 `triggerTime=0` 视为已撤销，非 0 视为已触发（推断，未验证）。
- 成交查询复用 `GET /deepcoin/trade/fills`（`ord_id=<触发单 ordId>`，`begin=1`），发现触发后的成交按 `tradeId` 入账；**触发后成交是否可按触发单 `ordId` 查询，未在真实环境验证**。
- 写请求分类（`_classify_write`）：`code!="0"` → `Rejected(code,msg)`；`code=="0"` 但 `data.sCode!="0"` → `Rejected(sCode,sMsg)`；超时/连接错误/5xx/非 JSON/缺 `sCode`/缺 `ordId` → `Unknown`；仅 `sCode=="0"` 且 `ordId` 非空 → `Accepted(ordId)`。`classify_rejection` 仅把 CCXT 异常表中的 `31`（持仓不足）与 `36`（余额不足）归类为可重试，其它明确拒绝不可重试（`24/44/49/194/195/199/100010` 等）。
- 进程内限频：每个端点两次调用间隔 `>= 1.1s`（`MIN_INTERVAL_SEC`），测试可重置。

### 7.3 保护腿客户单号

`format_trigger_client_order_id(protection_id, leg_type, attempt_no)`：

`TPP` + base36(`protection_id`, 宽度 7 大写左补零) + `S`(`STOP_LOSS`)/`T`(`TAKE_PROFIT`) + base36(`attempt_no`, 宽度 3 大写左补零) = **14 字符**，满足 DB CHECK `^[A-Z0-9]{1,20}$` 与适配器 `^[A-Z0-9]{6,20}$`。示例（占位）：`TPP0000001S001`、`TPP0000001T001`。每次重试/重挂必须开新 `attempt_no` 并生成新 `client_order_id`；未查证清楚的旧腿禁止复用/重发。

## 8. 执行器流程与两腿互斥/竞态（R28-3）

实现位置：`runtime/python/tradepulse_runtime/execution_engine/protection.py`（`run_protection_scan`、`_process_protection`、`_attach_missing_legs`、`_maybe_resize`、`_monitor_legs`、`_book_collected_fills`、`_cancel_leg`、`_resolve_*` 等）。`main.py` 在每个主循环按 `PROTECTION_SCAN_SEC` 节拍调用 `run_protection_scan(conn)`；单保护异常只记日志并回滚，不退出 worker。

### 8.1 扫描、轮转游标与未武装行为

- 扫描对象：`p.status NOT IN ('CLOSED','VOIDED')` 或仍存在活动腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/CANCEL_PENDING/UNKNOWN/CANCEL_UNKNOWN`）的保护，按 `id` 升序。
- **轮转游标**：模块级 `_protection_scan_cursor_id`（思路同 `real_execution._reconcile_cursor_id`）。每轮先取 `id > cursor` 的下一批（最多 `SCAN_LIMIT`），不足一批时从头部 `id <= cursor` 回绕补足；处理完把游标更新为最后处理的保护 id（时间预算提前停止时停在最后处理的 id），无保护时归零。避免时间预算下 id 靠后的保护被永久饿死。
- **时间预算**：处理下一个保护前检查 `time.monotonic() - started >= SCAN_TIME_BUDGET_SEC` 则停止本轮。
- **未武装**：`run_protection_scan` 开头检查 `real_execution.send_allowed()`；为 False 直接返回 `{"skipped_not_armed": 1, ...}`，不连交易所、不查询/修改保护/腿/事件、不请求 Java 内部接口。低层 `_submit_leg`/`_cancel_leg`/`_attach_missing_legs`/`_handle_zero_position` 也有写守卫（`writes_blocked`）。
- 单保护处理顺序（概括）：终态清理残余腿 → 扫描开始处理 `SUBMITTING`/`CANCEL_PENDING` 中断与 `UNKNOWN`/`CANCEL_UNKNOWN` 查证 → 若有 `cancel_requested_at` 撤所有活动腿 → 读取该任务持仓 → 持仓 ≤0 走零持仓收敛 → 解析规格并换算张数（`desired_contracts`）→ `PENDING→ATTACHING` → 监控现有腿（触发/外部撤/入账）→ `RETRY_EXHAUSTED` 处理 → resize/重挂 → `FALLBACK_CLOSE` 派发/监控 → 零持仓收敛或裸仓更新。

### 8.2 挂腿顺序与形态

- 持仓数量口径：`SELECT ... FROM positions WHERE trade_task_id = <protection.trade_task_id> AND instrument_id = <protection.instrument_id> AND quantity > 0`，求和（D3 仅本交易、本标的；不读其他任务/无归属持仓）。`desired_contracts = 持仓基础数量 / contract_value`，必须为正整数，否则 `MANUAL_REVIEW`（`QTY_NOT_INTEGRAL`）；持仓方向必须与保护 `direction` 一致，否则 `MANUAL_REVIEW`（`POSITION_DIRECTION_MISMATCH`）。`contract_value` 优先取保护已存值/入场意图 `spec_json.ctVal`，缺失时只读 `get_instruments` 补齐；仍缺 → `MANUAL_REVIEW(CONTRACT_VALUE_UNAVAILABLE)`。规格变化时持久化 `contracts/contract_value`。
- 必需腿：保护有非空 `stop_price` → `STOP_LOSS`；有非空 `take_profit_price` → `TAKE_PROFIT`。按 **先 STOP_LOSS 再 TAKE_PROFIT** 顺序循环；若某腿动作返回 `STOP`（如 `UNKNOWN`）则停止后续腿；若提交结果不是 `OPEN` 则停止后续腿。
- 每腿动作（`plan_leg_attachment`）：无腿或最新腿 `CANCELLED/REJECTED` → `CREATE_NEW`；最新腿 `PENDING` → `SUBMIT_PENDING`；最新腿 `OPEN` 且张数等于 `desired_contracts` → `SKIP_OPEN`；最新腿 `OPEN` 但张数不同 → `STOP`（由 resize 处理）；`UNKNOWN/CANCEL_UNKNOWN/SUBMITTING/TRIGGERED/FILLED` → `STOP`（绝不重发/换号新建）。
- 全部必需腿最新代次 `OPEN` 且张数相等 → 保护 `ATTACHED`，写 `attached`（detail 含 contracts 与各 OPEN 腿摘要），清空 `naked_*`/`last_error`/`last_detail`/`next_retry_at`。

### 8.3 部分成交/resize

- 入场部分成交后保护按当前任务持仓换算张数挂腿（测试：入场 2 张计划先成交 1 张 → 只挂 1 张的腿）。
- 后续入场成交导致持仓变化、已有 `OPEN` 腿张数与 `desired_contracts` 不一致：`_maybe_resize` 在保护状态 `ATTACHING/ATTACHED/RETRY_WAIT`、非 `cancel_requested_at`、无 `TRIGGERED/FILLED` 腿时触发；写 `resize_started`，逐腿撤旧代次（`reason=RESIZE`）；若撤单 `CANCEL_UNKNOWN` → `MANUAL_REVIEW(RESIZE_CANCEL_UNKNOWN)`；撤单结果为 `TRIGGERED/OPEN/None` 或仍有未决腿 → 本轮停止；全部旧腿终态后置回 `ATTACHING`，由挂腿流程创建新代次（新 `client_order_id`、`attempt_no+1`）并挂上新张数。

### 8.4 触发发现、两腿互斥与两腿都成交

- 监控腿范围：`status IN ('OPEN','TRIGGERED')`。对 `OPEN` 腿读取一次共享的挂单与历史快照（`_ExchangeReads`，读失败不改变状态）并逐腿判断：
  1. 挂单中存在匹配行 → 仍在挂，继续。
  2. 按 `ordId` 查成交（`list_fills`）有成交 → 标 `TRIGGERED`（source=fills）。
  3. 历史存在匹配行：`triggerTime==0` → 外部撤销（`CANCELLED_EXTERNALLY`）；否则标 `TRIGGERED`（source=history）。
  4. 查单 `get_order` 返回 `filled/partially_filled` → `TRIGGERED`；`canceled` → 外部撤销；读失败/未确认 → 保持 `OPEN` 不误判。
- 命中任一触发腿后（`triggered_ids` 非空）：
  1. **先撤另一腿**：其他腿若 `PENDING` → 本地取消（`SIBLING_TRIGGERED`，`neverSubmitted=true`，写 `leg_cancelled`+`sibling_cancelled`）；若 `OPEN` → `_cancel_leg(reason=SIBLING_TRIGGERED, sibling=True)`。若撤单被拒且复核发现另一腿也已触发 → 追加该腿到 `triggered_ids`（两腿都成交）并继续；若撤单 UNKNOWN → `CANCEL_UNKNOWN` + 保护 `MANUAL_REVIEW`（不重复平仓/不重下，由对账/人工最终收敛）。
  2. **再入账**：对每个触发腿拉取成交列表（`_fetch_fills`），按腿 id 升序调 `db.apply_protection_fill`；`APPLIED` 累加；`DUPLICATE` 计入重复（`tradeId` 全局唯一去重）；`HELD` 且腿 `error_code` 为 `OVERCLOSE/POSITION_MISSING/OVERFILL` → 保护 `MANUAL_REVIEW(last_error=OVERSELL_DETECTED)` + `oversell_detected` 事件（detail 含 legId/tradeId/code/detail），停止后续入账；其他 `HELD`/冲突 → `MANUAL_REVIEW(FILL_BOOKING_FAILED/FILL_CONFLICT)` + `leg_reconciled` 事件。
- **两腿都成交（不超卖）**：两笔成交合计基础数量不超过该任务持仓时，两笔都如实入账，两腿各自 `filled_contracts`/`FILLED` 按其张数推进；保护保持 `TRIGGERED`，若持仓仍有剩余且无 `OPEN` 腿，下一轮裸仓检测会写 `naked_detected` 告警（残余无保护），等待后续成交/人工处理，绝不静默。合计超出持仓 → 第二笔入账在 `apply_protection_fill` 内因 `base > pos_qty` 被 `OVERCLOSE` 拒绝，保护转 `MANUAL_REVIEW(OVERSELL_DETECTED)`，不写入超量成交，不静默。
- **两腿互斥**：正常路径任一腿成交后另一腿被撤销（`CANCELLED` 或本地未提交取消）；撤单 UNKNOWN 走 `MANUAL_REVIEW`，不会重下/重复平仓；`CANCEL_PENDING` 状态不会被 `CANCEL_PENDING` 重复请求（`_cancel_leg` 要求当前 `OPEN`）。

### 8.5 幂等、恢复与竞态

- 腿唯一键 `(protection_id, leg_type, attempt_no)` 与 `client_order_id` 唯一；`_attach_missing_legs` 在锁内重算 `max(attempt_no)`，并发推进时 `attempt_no` 取更大值并重算 `client_order_id`。
- 重复扫描：`OPEN` 腿被挂单匹配则跳过；`UNKNOWN` 腿不重发；`FALLBACK_CLOSE` 动作行唯一 `idempotency_key='auto-fallback'` 且 Java 侧按在途平仓单幂等；成交按 `(venue, venue_trade_id)` 全局唯一 + 腿状态/订单行事务保护。
- 执行器重启：状态全部持久化（腿/保护/动作/事件），`SUBMITTING` 超时转 `UNKNOWN`、`CANCEL_PENDING` 转 `CANCEL_UNKNOWN` 并在后续轮只读查证；不丢在途动作（`protection_actions` 持久化）。
- 与真实提交器/对账共存：保护腿无 `order_submit_intents`、订单行状态永不 `NEW`，不会被真实提交器认领，也不会被 `real_execution.reconcile_real_intents` 当作意图处理；兜底全平单与普通 REAL 平仓单共用真实提交/对账链路，受同账户/桶门约束（集成测试 `test_protection_coexists_with_reconcile_real_intents_repeatedly`）。
- 执行器内部 HTTP 调用（触发单创建/撤单/查询、调 Java 内部动作接口）均在持有门/行锁的数据库事务之外执行；每次外部写前先持久化 `SUBMITTING`/`CANCEL_PENDING` 并提交，收到结果后在新的锁事务中落库（两阶段）；崩溃窗口由 `SUBMITTING_STALE_SEC` 与 `CANCEL_UNKNOWN` 收敛，绝不重发。

## 9. 成交入账字段与口径

实现位置：`runtime/python/tradepulse_runtime/execution_engine/db.py#apply_protection_fill` 与共用内核 `_book_perp_fill_locked`（与 `apply_perp_fill` 共用 `perp_ledger.parse_fill` / `compute_perp_fill`）。全部 Decimal（`NUMERIC(36,18)`），除法超过 18 位小数向下截断。

### 9.1 入账前置校验

- 腿必须存在且状态为 `TRIGGERED`（`FILLED` 再次入账返回 `HELD_CONFLICT`）；`order_id` 与 `venue_order_id` 必须存在；`tradeId` 非空且全局未入账（`fills(venue='DEEPCOIN', venue_trade_id)` 已存在 → `DUPLICATE`）；`ordId == leg.venue_order_id`；`clOrdId` 若存在必须等于腿 `client_order_id`（若响应缺失 `clOrdId`，内核前按腿的 `client_order_id` 规范化补齐）；`instId` 若存在必须与保护 `inst_id` 一致；`side/posSide` 必须等于平仓方向组合（LONG→`sell/long`；SHORT→`buy/short`）；`fillSz` 为正整数且不超过 `leg.contracts - leg.filled_contracts`，且 `base = fillSz × contract_value` 不超过本地持仓数量（否则 `OVERCLOSE`）；`fillPx > 0`；`fee >= 0`；`feeCcy == "USDT"`。任一校验失败：把 `error_code/last_error` 写回腿并返回 `HELD`（不写账本，事务回滚/提交按路径），由执行器转 `MANUAL_REVIEW`。

### 9.2 写入与公式

- `fills`：`order_id = leg.order_id`、`quantity = base = contracts × ctVal`、`price = fillPx`、`fee`、`direction = protection.direction`、`position_effect = 'CLOSE'`、`leverage = protection.leverage`、`venue='DEEPCOIN'`、`venue_trade_id = tradeId`、`fee_ccy='USDT'`、`contracts = fillSz`、`realized_pnl`。唯一约束 `(venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL`，重复入账 `ON CONFLICT DO NOTHING` → `DUPLICATE`。
- `positions`（按 `(account_id, instrument_id, allocation_id, direction, trade_task_id)` 锁定并用 `IS NOT DISTINCT FROM` 匹配；仅本保护任务份额）：`closedQty = min(base, pos_qty)`；`margin_release = pos_margin × closedQty / pos_qty`（高精度向下截断）；`LONG: pnl = (px - avg_price) × closedQty`，`SHORT: pnl = (avg_price - px) × closedQty`；`new_qty = pos_qty - closedQty`；`<=0` 删除持仓行，否则更新 `quantity/avg_price`（不变）/`direction/leverage/margin = pos_margin - margin_release`（下限 0）/`strategy_id`/`liquidation_price`。
- `accounts`：`cash = cash + margin_release + pnl - fee`（开仓时已扣保证金和开仓手续费；平仓释放保证金、加减已实现盈亏、扣平仓手续费）。
- `strategy_allocations`：保护腿订单行写入保护的 `allocation_id`（空时取入场订单的 allocation）与 `strategy_id`（取入场订单），因此 `fills` 通过订单的 `allocation_id` 归因到资金桶；既有桶列表/统计按 F-24 对 `venue=DEEPCOIN && mode=LIVE` 订单聚合 `fills.fee` / `fills.realized_pnl`，占用随 `positions.margin` 释放；`strategy_allocations` 表没有独立已实现盈亏列，不做额外写入（与既有 perp 平仓口径一致）。
- `protection_legs`：累计 `filled_contracts/avg_fill_px/fee_total/fee_ccy='USDT'/realized_pnl`（均价按张数加权）；`filled_contracts >= contracts` → `status='FILLED'`、`filled_at=COALESCE(filled_at,NOW())`；否则保持 `TRIGGERED`；清空 `error_code/last_error`。
- `orders`（保护腿行）：`status = 'FILLED'`（全部成交）或 `'SUBMITTED'`（部分成交，`price = avg_fill_px`）；保护腿行永不为 `NEW`，永不创建 `order_submit_intents`。
- `protection_events`：每次入账插入 `fill_booked`（detail 含 tradeId、ordersId、contracts、baseQty、price、fee、feeCcy、realizedPnl、filledContracts、legStatus）。
- 数值例子（占位测试值，与集成测试一致）：LONG 3 张 × ctVal 0.001 = 0.003 BTC，入场 100000（名义 300 USDT，杠杆 5，保证金 60，手续费 0.09），止盈触发 110000 平仓（手续费 0.003×110000×0.0003 = 0.099）：`realized_pnl = (110000-100000)×0.003 = 30`；现金变化 `+60 + 30 - 0.099`（平仓）+ 开仓 `-60 - 0.09` = 净 `+29.811`，现金 `1000 → 1029.811`，持仓归零；账户桶统计按 `fills` 累加 fee `0.189`、realized_pnl `30`。

## 10. 裸仓检测、重试、兜底与异常处置（R28-4）

### 10.1 裸仓判定

`compute_naked_reasons(protection, legs, desired_contracts)`：对每个必需腿（非空 stop → `STOP_LOSS`；非空 target → `TAKE_PROFIT`）：

- 该类型没有任何腿 → `<LEG_TYPE>_MISSING`；
- 最新代次腿（按 `attempt_no` 最大）状态不是 `OPEN` → `<LEG_TYPE>_<STATUS>`（如 `STOP_LOSS_REJECTED`、`STOP_LOSS_UNKNOWN`、`STOP_LOSS_TRIGGERED`）；
- 最新腿 `OPEN` 但 `contracts != desired_contracts` → `<LEG_TYPE>_CONTRACTS_MISMATCH`；
- 张数非法 → `<LEG_TYPE>_CONTRACTS_INVALID`。

无裸仓原因即保护完整。`_update_naked` 的例外：

- 保护终态、`cancel_requested_at` 非空、持仓 ≤0 → 清除 `naked_since/last_naked_alert_at`（不告警）；
- 首次发现裸仓：写 `naked_since=now`、`last_naked_alert_at=now`，事件 `naked_detected`（detail 含 `reasons, contracts, positionQuantity, status`）；
- 若已有 `naked_since`：每隔 `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC`（默认 300s，`now > last_alert`）写 `naked_alert`（detail 含 `reasons, contracts, positionQuantity, status, nakedSince`）；
- 无持仓不算裸仓；入场未成交/在途且无持仓时不挂腿也不告警；入场终态未成交（`NEVER_FILLED`）→ `VOIDED`。

### 10.2 自动重试与退避

- 触发重试的失败：可重试拒绝（`classify_rejection` 仅 31/36 为 true）、外部撤销腿（`CANCELLED_EXTERNALLY`）、resize/重挂过程中的可重试失败。不可重试拒绝（其它明确业务码）直接耗尽。
- `plan_retry`：`retry_count` 初始 0；若 `retryable && retry_count < max_retries` → `RETRY_WAIT`，`retry_count+1`，`next_retry_at = now + backoff[min(retry_count, len-1)]`（默认 `5,15,60s`，末值重复），写 `retry_scheduled`；否则 `RETRY_EXHAUSTED`（不递增），写 `retry_exhausted`。
- `max_retries=3` 表示首次尝试外最多再重试 3 次（总尝试 4 次）；第 3 次重试成功时停在 `ATTACHED`、`retry_count=3`、不进兜底（集成测试）。每次新代次 `attempt_no+1`、新 `client_order_id`，且仅对 `CANCELLED/REJECTED/缺失` 的旧腿开新代次；`UNKNOWN` 不重发（先只读查证，仍不明转 `MANUAL_REVIEW`）。
- `RETRY_WAIT` 到点（`next_retry_at <= now`）→ `ATTACHING`（`attach_started(retry=true)`）；`next_retry_at` 未到则本轮不挂腿。`ATTACHING/CANCELLED/REJECTED` 新代次逻辑见 §8.2。

### 10.3 重试耗尽与兜底

`_handle_retry_exhausted`（保护状态为 `RETRY_EXHAUSTED`）：

- `fallback_mode=ALERT_ONLY` → 保护 `ALERT_ONLY`，写 `alert_only_accepted(source=SYSTEM)`；不建兜底动作、不自动平仓，后续持续裸仓告警事件，仍可人工 `FALLBACK_CLOSE`/`REARM`/`ACCEPT_ALERT_ONLY`。
- `fallback_mode=FULL_CLOSE` → 同一事务：
  1. `INSERT protection_actions(public_id, protection_id, action='FALLBACK_CLOSE', actor='SYSTEM', reason=last_error, idempotency_key='auto-fallback', status='PENDING', status_before=RETRY_EXHAUSTED, status_after='FALLBACK_CLOSE') ON CONFLICT ... DO NOTHING`；
  2. 保护 `status='FALLBACK_CLOSE'`，`fallback_requested_at=COALESCE(..., now)`；
  3. 仅新插入动作时写 `fallback_requested`（detail 含 actionId、idempotencyKey、reason、actor）。
- `_dispatch_fallback_action`（保护为 `FALLBACK_CLOSE`）：读取 `auto-fallback` 动作行；仅 `PENDING` 时处理；按 `result.nextRetryAt` 退避；调用 Java `POST /internal/v1/execution/protections/actions`（`action=FALLBACK_CLOSE`, `idempotencyKey='auto-fallback'`, `X-Internal-Token`）。
  - 不可用（超时/非 200/连接失败/响应缺布尔 `applied`/未配置令牌）：`result={attempts+1,nextRetryAt=now+backoff,lastError,updatedAt}`，动作保持 `PENDING`，保护保持 `FALLBACK_CLOSE`；**Python 不创建任何 orders/intents**，退避后再试。
  - `applied=true`：动作 `APPLIED` + `applied_at`，写入 `fallback_order_id`（按返回 `orderPublicId` 解析本地订单 id），写 `fallback_submitted`（detail 含 actionId、orderPublicId、ordersId、code、statusBefore/After）。
  - `applied=false`：动作 `FAILED` + `applied_at`；保护 `MANUAL_REVIEW`（`last_error=FALLBACK_REJECTED`，`last_detail=code/response`）；写 `fallback_failed`。
- Java 侧行为：`FALLBACK_CLOSE` 复用既有全平链路（`PaperPositionService#closePositionShareWithPreflight`，市价、`position_effect=CLOSE`、`trade_task_id=task.id`、份额行 `allocation_id`，创建 `orders` + `PENDING order_submit_intents`），成功写 `fallback_order_id`、`fallback_requested_at`、`cancel_requested_at`，事件 `fallback_submitted`；由既有真实提交器发单、对账入账、持仓归零。
- 兜底在途监控（`_monitor_fallback`）：有 `fallback_order_id` 且对应意图状态：
  - `REJECTED`/`CANCELED` → 保护 `MANUAL_REVIEW`（`FALLBACK_REJECTED`），写 `fallback_failed`（包含 intentId/intentState/fallbackOrderId），不再自动重下；
  - `UNKNOWN`/`BOOKING_HELD`/`MANUAL_REVIEW` → 保护 `MANUAL_REVIEW`（`FALLBACK_UNKNOWN`），写 `fallback_unknown`；
  - 超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC`（默认 120s，自 `fallback_requested_at/updated_at/created_at`）→ 写一次 `naked_alert(reason=FALLBACK_TIMEOUT, fallbackOrderId, intentState, elapsedSec, timeoutSec)`，保持 `FALLBACK_CLOSE` 不重复调用动作/不重复下单。
- 兜底平仓成交入账（既有 `apply_perp_fill`）使该任务持仓归零 → 下一轮 `_handle_zero_position` 对 `FALLBACK_CLOSE` 先写一次 `fallback_filled`（detail fallbackOrderId、positionQuantity=0），再转 `CLOSED`（`closed`）。
- 兜底目的严格 D3：只平 `trade_task_id = 该保护任务` 的份额；同账户/同标的其他任务或无归属持仓不被触碰（Java/Python 集成测试覆盖）。但既有 `verifyClosePositions` 要求交易所该合约总持仓与本任务本地持仓完全一致；若同账户同合约同时存在其他任务持仓（合并持仓），兜底预检会以 `VENUE_POSITION_MISMATCH` 失败并转 `MANUAL_REVIEW`，不会错误平掉合并持仓——这是已知限制（见 §16）。

### 10.4 仅告警（ALERT_ONLY）

- 保护级 `fallback_mode=ALERT_ONLY`（登记默认配置或人工 `ACCEPT_ALERT_ONLY`）时：`RETRY_EXHAUSTED` 不自动全平，转 `ALERT_ONLY`；`_process_protection` 不再挂腿/resize，但继续监控活动腿、裸仓检测与告警（`naked_detected`/`naked_alert` 每 `NAKED_ALERT_SEC`）；人工 `ACCEPT_ALERT_ONLY` 在非终态且非 `FALLBACK_CLOSE` 都可调用，状态在 `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` 时转 `ALERT_ONLY`，其它状态（如 `ATTACHED`）保持原状态仅改 `fallback_mode`；`FALLBACK_CLOSE` 期间拒绝（409 `FALLBACK_IN_FLIGHT`）。
- `ALERT_ONLY` 下仍可人工 `FALLBACK_CLOSE`（走既有全平链路）或 `REARM`（→`ATTACHING`，重挂新代次）。

### 10.5 人工处置

REST 与内部接口的字段/状态码见 [API 文档](./2026-12-22-position-protection-api.md)。语义补充：

- REST 动作鉴权：`AuthUserPrincipal` + `TradeTaskQueryService.requireOwned`（未登录 401；任务非本人/不存在 404）；保护必须属于该任务否则 404；请求体缺省/未知动作/`reason>500` → 400 `VALIDATION_ERROR`。
- `REARM`：状态须 ∈ `{MANUAL_REVIEW, ALERT_ONLY, RETRY_EXHAUSTED}`（否则 409 `PROTECTION_STATE_INVALID`）；任务持仓须 >0（否则 409 `POSITION_EMPTY`）；`fallback_order_id` 若指向非终态意图（`FILLED/CANCELED/REJECTED` 之外）→ 409 `FALLBACK_IN_FLIGHT`；成功 → `ATTACHING`、`retry_count=0`、`next_retry_at=now`、清空 `last_error/last_detail`，写 `manual_action_applied`（outcome `REARMED`）。旧腿若为 `UNKNOWN/CANCEL_UNKNOWN`，执行器仍须先只读查证为未创建/已撤销（`_rearm_applied_since` 识别 REARM 后不再判回 MANUAL_REVIEW），才创建新代次（`attempt_no+1`）。
- `FALLBACK_CLOSE`：见 §10.3/API 文档。锁前只读预检（在途意图、`verifyClosePositions`、现价/preflight）在 `PositionProtectionService#prepareIfNeeded` 完成，HTTP 不进锁；锁内按最新状态重判。终态 → 200 `ALREADY_CLOSED`（不改状态）；已有本任务非保护在途 `CLOSE` 订单 → 200 `EXISTING_CLOSE`（不重复建单，保护置 `FALLBACK_CLOSE` 并回填 `fallback_order_id/fallback_requested_at`）；无持仓 → 200 `NO_POSITION`（`code=NO_POSITION`，不改状态）；预检失败/持仓变化 → 保护置 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`、动作 `FAILED`、`fallback_failed`，REST 返回原错误（如 409 `RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`ACCOUNT_OR_USER_MISSING`，422 `REAL_ADMISSION_FAILED: <code>`，400 `MARK_PRICE_UNAVAILABLE`）；成功 → `CLOSE_SUBMITTED`（`fallback_order_id`, `cancel_requested_at` 等）。
- `MARK_RESOLVED`：持仓 >0 → 409 `POSITION_OPEN`；终态 → 200 `ALREADY_CLOSED`（applied=true，不改状态）；否则 → `CLOSED`、`closed_at=now`、`cancel_requested_at=now`、`closed(manual=true)` 事件。用于 `MANUAL_REVIEW` 下持仓归零后的确认关闭，也允许非终态且持仓为 0 时手动收敛。
- 每次动作（成功/拒绝/失败）均持久化 `protection_actions` 行与 `protection_events`（actor `user:<userPublicId>` 或 `SYSTEM`）。

### 10.6 审计事件词表（双方共用）

Java 写入：`registered`、`manual_action_applied`、`manual_action_rejected`、`alert_only_accepted`（人工）、`closed`（人工/兜底关闭路径）、`fallback_submitted`、`fallback_failed`、`manual_action_failed`（常量预留，当前未使用）。
Python 写入：`attach_started`、`attached`、`leg_created`、`leg_submitted`、`leg_accepted`、`leg_rejected`、`leg_unknown`、`leg_triggered`、`leg_reconciled`、`leg_cancel_requested`、`leg_cancelled`、`leg_cancelled_externally`、`leg_cancel_unknown`、`sibling_cancelled`、`fill_booked`、`closed`、`voided`、`retry_scheduled`、`retry_exhausted`、`naked_detected`、`naked_alert`、`alert_only_accepted`、`fallback_requested`、`fallback_submitted`、`fallback_failed`、`fallback_unknown`、`fallback_filled`、`resize_started`、`oversell_detected`。
`detail` 为 JSONB；`actor` 为 `SYSTEM` 或 `user:<userPublicId>`；`reason` 存储原因/错误码（≤500）。REST 只读视图返回最近 20 条事件（按 id 倒序）。

## 11. REST 契约摘要

完整字段表、示例、错误码与 curl 见 [保护 API 文档](./2026-12-22-position-protection-api.md)。摘要：

- `GET /api/v1/trade-tasks/{taskPublicId}/protections`：登录用户、本人任务；返回 `{items: [ProtectionView]}`（按保护 id 倒序）。只读，无外部写。
- `POST /api/v1/trade-tasks/{taskPublicId}/protections/{protectionPublicId}/actions`：body `{"action": "REARM|FALLBACK_CLOSE|ACCEPT_ALERT_ONLY|MARK_RESOLVED", "reason": "..."}`；返回 `200 {action, outcome, statusBefore, statusAfter, orderPublicId, protection}`；业务/校验/鉴权错误按统一错误信封返回。
- 只读视图字段（camelCase）：`publicId,status,fallbackMode,entryOrderPublicId,instrumentId,instId,direction,entryPrice,stopPrice,takeProfitPrice,plannedQuantity,positionQuantity,contracts,leverage,retryCount,maxRetries,nextRetryAt,nakedSince,lastNakedAlertAt,cancelRequestedAt,fallbackOrderPublicId,fallbackRequestedAt,lastError,lastDetail,allowedActions,createdAt,updatedAt,closedAt,legs,events`；金额/数量为去尾零十进制字符串，时间为 ISO-8601。`legs` 为 `LegView`（不含手续费/已实现盈亏/原始回执）；`events` 为最近 20 条 `EventView`。

## 12. 内部接口契约

`POST /internal/v1/execution/protections/actions`（`InternalProtectionController`，`SecurityConfig` permitAll，由控制器校验令牌）：

- 头：`X-Internal-Token`。`tradepulse.internal-token` 未配置/空白 → 404 `NOT_FOUND`（`messageZh=内部保护接口未启用`）；头缺失/空白/不匹配（常量时间比较）→ 401 `UNAUTHORIZED`（`messageZh=内部令牌缺失或不匹配`）。
- 请求体：`{protectionPublicId, action, reason, idempotencyKey}`；`action` 仅支持 `FALLBACK_CLOSE`；`protectionPublicId` 与 `idempotencyKey` 必填，`idempotencyKey` 长度 ≤80；`reason` ≤500；否则 400 `VALIDATION_ERROR`；`protectionPublicId` 非合法 UUID 或不存在 → 404 `NOT_FOUND`。
- 响应 200：`{applied, code, statusBefore, statusAfter, orderPublicId}`（`InternalProtectionActionResponse`）。`applied=true` 对应业务成功（`CLOSE_SUBMITTED`/`EXISTING_CLOSE`/`NO_POSITION`/`ALREADY_CLOSED`，`code` 可为 null 或 `NO_POSITION`）；`applied=false` 对应兜底失败（预检失败、内层平仓异常等）：`code` 为失败码，`statusAfter` 通常 `MANUAL_REVIEW`，动作行 `FAILED`，事件 `fallback_failed`。常规业务结果以 200 响应体表达；鉴权/参数/不存在（400/401/404）及等待锁期间任务/资金桶变化（409 `TASK_CHANGED`/`BUCKET_CHANGED`）等异常仍按统一错误信封返回。
- 幂等：`(protection_id, action, idempotencyKey)` 唯一。入口快速路径与锁内二次检查：若已有 `APPLIED` 行，直接按持久化 `result` 返回（不建单、不重复事件）；`PENDING` 行（Python 预插）被执行并复用同一行更新为 `APPLIED`/`FAILED`；同 key 重试不会产生第二张平仓单。REST 人工动作无 `idempotencyKey`（NULL），每次调用记录一行动作，业务幂等由 `FALLBACK_CLOSE` 的在途单/终态判断保证。
- Python 客户端 `admission_api.request_protection_action`：读取 `TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_RISK_API_TIMEOUT_SEC`；令牌为空/非 200/网络异常/非 JSON/缺布尔 `applied` 一律返回 `unavailable`（不视为失败也不视为成功）；`applied` 强制按布尔解析。

## 13. 锁序与并发

### 13.1 Java（动作/兜底）

`PositionProtectionService` 门面 → `PositionProtectionActionExecutor`（`@Transactional`）：

1. 解析该任务的 `resolveDisableOrDeleteKeys` 桶键集（含任务意图/持仓显式 allocation 与任务身份回退键）；
2. **`bucketGate.lockAll(keys)`**：账户门（accountId 升序）→ 桶门（`(accountId, strategyId)` 升序），事务级 advisory 锁，临时 `lock_timeout='3s'` 后恢复，持门到事务提交/回滚；
3. flush/clear 后重新读取任务；**`tradeTaskLock.lock(task)`**（`SELECT ... FOR NO KEY UPDATE` + refresh）；校验门键集合未被扩大（否则 409 `BUCKET_CHANGED`）；
4. **保护行 `FOR UPDATE`**（`findByIdForUpdate`）；任务不存在/已变 → 409 `TASK_CHANGED`；
5. 锁内幂等复查（内部 key 已 `APPLIED` 直接 replay）；执行动作并写动作行/事件；内部 `FALLBACK_CLOSE` 通过 `PaperPositionService#closePositionShareWithPreflight` 在**同一门与同一事务**内创建平仓单 + `PENDING` 意图（复用既有写入门内建单逻辑）。
6. 交易所在内的只读预检（`findInFlightCloseOrder`、`taskPositions`、`prepareClosePreflight`：在途意图校验、`verifyClosePositions`、现价、`preflightOrder`）全部在 `prepareIfNeeded` 中、进锁前完成，录制为 `ClosePreflightPrep` 快照；锁内只校验快照与最新持仓一致（不一致 409 `POSITION_CHANGED`），**锁内不发 HTTP**。预检失败也可在锁内按最新状态记录为 FAILED 动作并置 `MANUAL_REVIEW`。
7. 业务拒绝/失败/成功都在事务内提交动作与事件；内层 `closePositionShare*` 抛 `ApiException` 时用 `FallbackCloseFailedException` 退出事务让整体回滚，门面再调 `recordFallbackFailure`（新事务，同样先桶门→任务行→保护行锁）写 FAILED/事件/MANUAL_REVIEW，随后向 REST/内部接口返回原始错误。
8. 锁内不做任何交易所 HTTP；同一保护的动作与 disable/delete、计划执行、成交入账按统一门+行锁串行。

### 13.2 Python（执行器与入账）

- 统一门顺序与 `ExecutionBucketGate` 一致：`SET LOCAL lock_timeout='3s'` → 账户门（`tradepulse:execution-account:v1:<accountId>`，升序）→ 桶门（`tradepulse:execution-bucket:v1:<accountId>:<strategyId>`，升序）→ 恢复 `lock_timeout`。
- `_locked_protection(conn, protection_id)`：无锁读取保护提示（`account_id/allocation_id/trade_task_id`）并解析保护相关桶键（任务 `(account_id, strategy_id)` 回退键 + 保护 `allocation_id` + 任务 `allocation_id` 对应桶，显式桶缺失/账户不一致失败关闭）→ `db.lock_execution_gates`（账户门 → 桶门）→ `SELECT * FROM position_protections ... FOR UPDATE` → 复核 `account_id` 与桶键集合未变（变了回滚抛 `BucketGateError`）→ 执行业务写/事件 → commit/rollback。异常自动回滚。
- `db.apply_protection_fill`：无锁读取腿+保护提示 → 解析账户与桶键 → 门 → `SELECT ... FROM protection_legs l JOIN position_protections p ... FOR UPDATE OF l,p` 复核账户/键未变 → 同一事务内按序 `accounts FOR UPDATE` → `orders FOR UPDATE`（腿订单） → `positions FOR UPDATE`（仅本任务份额）→ 校验/计算/写 `fills`/账户/持仓/腿/订单/事件 → commit。重复 `tradeId` 在门前/内核内均检测；校验失败回滚并返回 `HELD`（另事务保留错误码到腿）。
- `protection_actions` 锁：Python 对动作行 `SELECT ... FOR UPDATE` 更新状态/结果；Java 以其保护行锁 + 幂等键保证同 key 幂等。
- **HTTP 不进锁**：`_submit_leg` 先在 `_locked_protection` 中落 `SUBMITTING` + 事件并 commit，释放锁后调用交易所 HTTP，再在新锁事务中写 `OPEN/REJECTED/UNKNOWN`；`_cancel_leg` 同理（`CANCEL_PENDING` commit → HTTP → `CANCELLED/CANCEL_UNKNOWN` 或恢复 `OPEN`）；`_dispatch_fallback_action` 调用 Java HTTP 时不持锁，返回后在锁事务更新动作/保护/事件。
- 两阶段/崩溃恢复：`SUBMITTING` 超过 30s → `UNKNOWN`、`CANCEL_PENDING` → `CANCEL_UNKNOWN`（扫描开始先处理）；`UNKNOWN`/`CANCEL_UNKNOWN` 只读查证不重发/不重复撤；`protection_actions` 持久化动作状态，重启不丢。
- 与既有门/行锁共存：`db.apply_protection_fill` 与 `apply_perp_fill` 共用 `_book_perp_fill_locked` 及账户→桶→业务行序；保护腿订单无意图，不参与真实提交器意图锁；兜底平仓单是既有意图，由既有提交器/对账处理。

### 13.3 与真实提交器/对账

- 保护腿订单：`orders.order_source='PROTECTION'`、`order_type='MARKET'`、`position_effect='CLOSE'`、`mode='LIVE'`、`status` 初始 `SUBMITTED`（永不为 `NEW`）、`auto_executed=false`；不建 `order_submit_intents`。真实提交器 `claim_one` 按意图/订单 `NEW` 认领，永远不会认领保护腿订单。
- 真实提交器/对账只处理 `order_submit_intents` 与普通 `orders`；保护腿的触发/成交/撤单仅由保护执行器驱动，账户/持仓/成交账本经共用内核写入。
- 既有用户订单列表/交易详情可正常读取保护腿订单（`order_source=PROTECTION` 已加入 CHECK；`g_tradeDetailOrdersAndOrderList_includeProtectionLegOrder_without500` 验证不 500）。

## 14. 与 D3、停用、平仓、对账的兼容

- **D3 仅本交易**：保护只按 `trade_task_id`（及 `instrument_id`）读取持仓与平仓；`_task_positions` 过滤 `trade_task_id`；`apply_protection_fill` 的持仓查询带 `trade_task_id IS NOT DISTINCT FROM`；Java `taskPositions` 过滤 `taskId`，兜底平仓逐份额调用既有全平；同账户/同标的的其他任务持仓、无归属持仓、其他来源订单不受影响（Java `j_fallbackClose_onlyClosesCurrentTaskPosition_otherPositionAndOrdersUntouched`、Python `test_protection_retry_exhausted_full_close_auto_fallback_only_this_task`）。保护登记只读计划 `input.stop/target`，不推定其他交易。
- **停用（不并平仓）**：`TradeTaskService.disable` 清扫 `tradeTaskId + status=NEW + mode=PAPER` 模拟单与真实意图；保护腿订单永不 `NEW` 且无意图，故不被清扫；保护保持有效，两腿继续挂单（测试 `test_protection_survives_disable_and_converges_after_existing_close_path`）。停用后不会再产生新入场（计划/信号侧已停用）；保护腿仍可触发平仓。
- **停用并平仓 / 账户人工平仓 / 反向信号平仓**：`PaperPositionService` 创建平仓单成功的同一事务内调用 `markProtectionCancelRequested(taskId, now)`（REAL 任务、条件 UPDATE `cancel_requested_at IS NULL AND status NOT IN (CLOSED,VOIDED)`，幂等）；保护执行器下一轮（≤ `PROTECTION_SCAN_SEC` 默认 5s，受扫描上限/时间预算/轮转影响）看到 `cancel_requested_at` 后撤销所有 `PENDING/OPEN` 腿（`CANCEL_REQUESTED`），跳过重挂/resize 与裸仓告警，仍继续监控触发/入账；既有平仓单成交使持仓归零后，保护转 `CLOSED`（若状态 `MANUAL_REVIEW` 保持待人工）。`disable+close` 不因保护腿被阻塞（保护不占意图，`RESTING_ORDER_PENDING` 的意图枚举不含保护腿；`findInFlightCloseOrder` 排除 `order_source=PROTECTION`）。`cancel_requested_at` 期间若交易所仍有活动腿而本地持仓已归零，执行器按零持仓路径撤腿并收敛；若未武装，按 §3.2 整轮跳过（不改变状态、不发交易所请求），需武装后下一轮补撤。
- **保护兜底平仓与既有在途平仓**：`FALLBACK_CLOSE` 先查 `findInFlightCloseOrder`（非 `PROTECTION` 的 CLOSE 且 `status=NEW` 或意图非终态）——已有在途平仓单时直接复用（`EXISTING_CLOSE`）不建第二张；`disable+close` 创建的平仓单也会让 `FALLBACK_CLOSE` 复用。兜底平仓单仍走既有真实提交器/对账，语义务必符合 `RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH` 约束。
- **对账**：`real_execution.reconcile_real_intents` 不处理保护腿（无意图）；保护执行器每轮对 `UNKNOWN/CANCEL_UNKNOWN` 腿、`FALLBACK_CLOSE` 意图、持仓归零/裸仓做收敛，不依赖真实对账的游标；`_scan` 与 `reconcile_real_intents` 可在同进程/重复调用共存（测试 `test_protection_coexists_with_reconcile_real_intents_repeatedly`）。保护写入 `fills` 使用 `(venue, venue_trade_id)` 唯一键，重复回报不重复入账。

## 15. 部署与角色权限

- 迁移：Flyway `V71__position_protection.sql`（当前最高迁移）；生产/测试库启动自动迁移；无历史回填。
- 数据库角色：`runtime_executor` 需四表 `SELECT/INSERT/UPDATE/DELETE` 与四序列 `USAGE, SELECT`（`create_runtime_executor_role.sql` 已增补）；既有最小权限不扩大。Java 应用角色按既有 Flyway/表读写权限运行。
- Java 部署：`tradepulse.internal-token` 与 Python `TRADEPULSE_INTERNAL_TOKEN` 必须一致；`tradepulse.deepcoin.real-submit-armed` 默认关闭；`tradepulse.protection.default-fallback-mode`/`max-retries` 按需配置。
- Python 运行时：执行引擎部署需注入 `PG_DSN`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_DEEPCOIN_BASE_URL`、`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`、`TRADEPULSE_SECRETS_AES_KEY` 等；保护扫描随 `main.py` 运行，`PROTECTION_SCAN_SEC` 等保护变量可选。真实发送必须同时满足武装开关与回环基址（或显式 `TRADEPULSE_ALLOW_MAINNET`）；本仓库未核实 Deepcoin Testnet 入口，真实测试网环境依赖用户提供。
- 运行安全：文档、日志、证据、脚本输出不得包含真实凭据/账户信息；`--preflight` 只输出变量名是否设置与布尔结论，不输出值；脚本不发起网络请求。

## 16. 未验证项与限制

1. **真实 Deepcoin 触发单行为未验证**：路径 `/deepcoin/trade/trigger-order`、`/deepcoin/trade/trigger-orders-pending`、`/deepcoin/trade/trigger-orders-history`、`/deepcoin/trade/cancel-trigger-order`、创建字段集合（`instId, productGroup=Swap, sz, side, orderType=market, triggerPrice, isCrossMargin=1, tdMode=cross, posSide, mrgPosition=merge, clOrdId`）、触发价取整、挂单/历史响应字段、`clOrdId` 是否被接受/回显、触发后同 `ordId` 普通单与成交查询、挂单分页 `index` 参数，均为 CCXT 源码 `e6fea731` 推断，**AC-7 真实环境验证前不视为已验证**。
2. **真实交易所触发与成交语义未验证**：止损/止盈触发方向规则与 `last` 触发价类型为推断；真实触发后的成交回报字段（`clOrdId`/`feeCcy`/`tradeId`/`fillSz` 与 `ordId` 关联）可能不同；失败时 `/fills` 按触发单 `ordId` 查询可能不返回成交，需 AC-7 实测确认并可能调整适配器。
3. **AC-7 仍为 `UNVERIFIED`**：本轮所有验证为隔离 PostgreSQL + 本地假 Deepcoin 的离线/协议证据；未访问真实交易所/测试网，未使用真实凭据或真实资金；不构成可上线或真实成交。
4. **保护覆盖边界**：仅 REAL 任务经计划开仓且 input 至少一个 `stop`/`target` 登记；`stop`/`target` 都为空保持既有行为不登记（正常信号计划派生路径会带 stop/target）；PAPER/SHADOW、手动下单、反向只平仓不登记；不提供保护腿部分数量独立修改（按任务持仓整数张全量挂两腿，持仓变化触发 resize 重挂）。
5. **合并持仓限制**：兜底平仓复用 `verifyClosePositions`，要求交易所该合约总持仓与本任务本地持仓完全一致；同账户同合约存在其他任务/无归属持仓的合并持仓场景会以 `VENUE_POSITION_MISMATCH` 转 `MANUAL_REVIEW`，不自动全平（D3 安全优先）。真实交易所仓位模式/合并规则仍需 AC-7 确认。
6. **未武装行为**：`real_execution.send_allowed()` 为 False 时保护扫描整轮跳过，不撤腿/不收敛/不告警；若默认关闭状态下有历史活动腿，需在武装并重新部署后由执行器恢复处理（本轮不与既有真实执行提交/对账的只读恢复混用）。
7. **告警通道**：无新建推送通道；告警仅持久化 `protection_events`（`naked_detected`/`naked_alert`/`fallback_*`/`oversell_detected`），经 DB 或 REST 只读视图（最近 20 条事件）查询。
8. **Web 未做**：保护状态/允许动作/事件已在 REST 视图暴露，但 Web 面板未实现；后续轮补充。

## 17. 后续轮待办

- Web 保护面板：交易详情展示保护状态、两腿状态/触发价/成交量、事件时间线、允许动作按钮（REARM/FALLBACK_CLOSE/ACCEPT_ALERT_ONLY/MARK_RESOLVED）及中文/英文标签映射；补前端测试与回归。
- 真实环境 AC-7 验收：需用户提供可用的 Testnet/Demo 环境、测试账户与测试资产，确认 Deepcoin 测试网基址与当前 `TRADEPULSE_ALLOW_MAINNET`/武装开关口径，并另行**书面授权**真实提交；按 [AC-7 验收清单](./2026-12-22-ac7-acceptance-checklist.md) 执行，核对真实触发单/成交/手续费/持仓与本地一致后由 A 独立评审，才考虑将 AC-7 由 `UNVERIFIED` 变更。
- 真实触发单行为核验后，必要时调整适配器字段/触发语义/成交关联与 AC-7 脚本证据字段。
- 合并持仓场景（同账户同合约多任务）兜底的能力增强或人工处置指引（当前 409 转人工评审是安全边界）。

## 18. 本轮发现的既有问题（非本轮引入、未修改）

- `order_submit_intents.order_id` 与 `trade_tasks.execution_connection_id` 外键无 `ON DELETE`：删除带真实执行意图或 REAL 任务的账户时，可能先删 `exchange_connections`/`orders` 触发外键违例（本轮保护集成测试 `k_deleteAccountWithProtection_cascadesProtectionRows` 通过先解绑连接仅验证 V71 的 `entry_order_id ON DELETE CASCADE`）。该问题与第 28 轮保护功能无关，未在本轮修改，建议后续轮单独评估迁移与外键策略。
