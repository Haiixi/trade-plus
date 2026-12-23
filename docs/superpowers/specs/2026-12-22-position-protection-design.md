# 持仓保护（保护性止损/止盈触发单、两腿互斥、裸仓兜底与异常处置）设计

> 日期：2026-12-23（第 30 轮返修，PIR `2026-12-13-001-crypto-trade-lifecycle`；初稿 2026-12-22 第 28 轮）
> 状态：第 30 轮返修后的契约与设计稿（对齐当前实现）。R28-1..R28-4、第 29 轮（F-44..F-65）与第 30 轮（F-66..F-89）缺陷返修已按本文件落地，待 A 独立评审。**AC-7 保持 `UNVERIFIED`；真实执行开关默认关闭，本轮不授权真实使用，不构成可上线。**
> 关联文档：[保护 API](./2026-12-22-position-protection-api.md) · [Deepcoin 真实执行设计](./2026-12-20-deepcoin-perpetual-real-execution-design.md) · [持仓按交易归属设计](./2026-12-19-trade-position-ownership-design.md) · [AC-7 验收清单](./2026-12-22-ac7-acceptance-checklist.md)
> 触发单证据：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/evidence/r28-0-ccxt-trigger-order-source.txt`（CCXT `js/src/deepcoin.js`，提交 `e6fea73192069540770c977f4e4e883d51feda39`，2026-12-15）。**触发单创建字段统一表述为「CCXT 字段 + clOrdId（真实交易所是否接受未验证）」；所有真实 Deepcoin 触发单行为在 AC-7 真实环境验证前不视为已验证。**

## 1. 背景与决策

第 27 轮结束时 AC-1..AC-6 通过、AC-7 未验证；`plan.md` 的 P1 范围裁决要求真实启用前补齐保护性止损、两腿互斥、裸仓兜底与异常处置。2026-12-22 用户选择 **C：先补齐 AC-7 的前置能力再准备 AC-7 验收**；第 29 轮与第 30 轮针对 A 独立评审的 CHANGES_REQUESTED 做缺陷返修。**不解锁真实交易授权，不改变 AC-7 的 `UNVERIFIED` 状态**。

核心决定：

- 保护只覆盖 **REAL 交易经计划开仓且计划 input 带 `stop`/`target`** 的路径；反向信号只平仓、手动下单、PAPER/SHADOW 不登记。
- Java 在真实开仓订单所在**同一数据库事务**登记保护需求；Python 保护执行器随真实执行运行时按节拍扫描，负责挂触发单、追踪腿、两腿互斥、成交入账、裸仓告警、重试与兜底请求。
- 保护腿**不进入 `order_submit_intents`**、本地 `orders` 行永不为 `NEW`，避免污染停用/平仓/对账的 RESTING/UNKNOWN 在途判定；保护腿使用自己的 `client_order_id` 代次与状态机。
- 自动兜底**复用既有真实全平链路**（`PaperPositionService#closePositionShareWithPreflight` 创建市价平仓单 + `PENDING` 意图），由 Python 调 Java 内部接口发起；Python 绝不自行创建平仓 `orders`/`order_submit_intents`。自动兜底动作按周期幂等键 `auto-fallback-<n>` 持久化；重试耗尽后先撤全部活腿并确认终态再派发，且受默认关闭的 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 控制。
- 严格 D3「仅本交易」：保护、成交入账、兜底只作用于该保护所属 `trade_task_id` 的真实持仓；不凭同账户/同标的/同策略/同桶推定其他持仓归属。
- **两个独立开关（不提供只观察模式）**：保护扫描必须同时满足 `TRADEPULSE_PROTECTION_SCAN_ARMED`（默认 false）与 `real_execution.send_allowed()`（真实发送武装 + 回环基址或显式 `TRADEPULSE_ALLOW_MAINNET`）。保护开关关闭时 `skipped_scan_disabled=1`；只开保护开关而主开关未武装时 `skipped_not_armed=1`；两种情况均整轮跳过（不访问数据库/交易所、不请求内部接口），**只开保护开关不会进入只观察模式**。自动 FULL_CLOSE 另受 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED`（默认 false）控制；关闭时重试耗尽转 `MANUAL_REVIEW` 并告警（「只观察不自动兜底」）。
- **告警外发总开关**：`tradepulse.alerts.outbound-enabled`（环境变量 `TRADEPULSE_ALERTS_OUTBOUND_ENABLED`，生产 `application.yml` 默认 `true`；测试配置 `application.properties` 关闭为 `false`）。关闭时告警只入站内（`INBOX_ONLY`）、不重试、不外发、不解密渠道配置。
- 审计留存：`V72__position_protection_retention.sql` 将保护/腿/事件/动作随业务父行级联删除的外键改为 `ON DELETE RESTRICT`；存在保护记录的账户、交易连接、交易任务以及策略删除一律 409 `PROTECTION_HISTORY_PRESENT`，不删任何行；执行器角色对事件表 append-only（仅 SELECT/INSERT）、保护行仅 SELECT/UPDATE（REVOKE INSERT）、腿/动作仅 SELECT/INSERT/UPDATE、四表无 DELETE。
- 真实 Deepcoin 触发单行为未在真实环境验证；**触发单创建字段统一表述为「CCXT 字段 + clOrdId（真实交易所是否接受未验证）」**；真实执行开关默认关闭。

## 2. 范围与非目标

范围内：

- 迁移 `V71__position_protection.sql`（四表 `position_protections` / `protection_legs` / `protection_events` / `protection_actions`，扩展 `orders.order_source` CHECK 含 `PROTECTION`）与 `V72__position_protection_retention.sql`（五个保护关联外键收紧为 `ON DELETE RESTRICT`；不修改 V71）。
- Java：`PositionProtectionRegistrar` 登记、价格方向校验、`side` 严格白名单与 `contracts`/`contract_value` fail-closed 校验；`PositionProtectionRules` 与 `PositionProtectionQueryService` 共用 `allowedActions` 静态前置（存在 UNKNOWN 类腿时不下发 `REARM`/`MARK_RESOLVED`），`ProtectionView` 暴露 `requiresUnknownLegAcknowledgement`；`ProtectionController` REST（含 `acknowledgeUnknownLegs`）；`PositionProtectionActionExecutor`/`PositionProtectionService`/`PositionProtectionCloseSupport` 四人工动作与内部兜底动作、七类可重试冲突（REST 落审计行、内部接口零持久化）、`leg_manual_resolved` 人工确认；`PositionProtectionCloseSupport.markProtectionCancelRequestedIfCovered` 统一覆盖式全平置位（`/positions/{id}/close`、`POST /api/v1/paper/orders` 的 CLOSE、`TradeTaskService.disable(closePositions=true)` 三入口），`PaperService.createRealOrder` 用任务行锁串行化「建单+置位」；兜底覆盖判定按 eligible 候选集合合计（`findEligibleInFlightCloseOrders`，排除撤单中意图与平台已终态订单，新增 `CLOSE_CANCEL_IN_FLIGHT`）；`PaperService`/`ExchangeConnectionService`/`TradeTaskService`/`StrategyService` 删除前 `PROTECTION_HISTORY_PRESENT` 守卫；`SecurityConfig` 放通内部保护动作路径（控制器自行校验令牌）；`create_runtime_executor_role.sql` 最小权限（`position_protections` 仅 SELECT, UPDATE，事件 append-only，无 DELETE）；告警外发总开关 `tradepulse.alerts.outbound-enabled`。
- Python：`execution_engine/deepcoin.py` 触发单适配；`execution_engine/protection.py` 执行器（扫描/自动兜底开关与门控、可重试冲突上限与冲突型/等待型分类、兜底 eligible 覆盖与 `CLOSE_CANCEL_IN_FLIGHT`、零持仓在途兜底与 `FALLBACK_IN_FLIGHT_ON_ZERO`/`FALLBACK_FILLED_ON_ZERO`、历史 `CLOSED` 重开、撤单被拒复核、当前兜底周期定义、`_set_manual_review` 事故键/状态守卫、UNKNOWN 超时事件、闩锁自愈、UNKNOWN 证据口径、advisory try-lock、resize/异常态超大活腿撤单、触发腿残余撤单、整笔超卖不入账、周期幂等键）；`execution_engine/main.py` 注册扫描节拍与启动开关日志（含 `real_execution_send_allowed` 与门控说明）；`execution_engine/db.py` `apply_protection_fill` 与共用账务内核；`execution_engine/admission_api.py` 内部动作客户端、错误分类与响应合约；`scripts/e2e/deepcoin_fake_server.py` 触发单替身与控制 API；单测/集成测试。
- 跨语言契约测试：JUnit `ProtectionCrossLanguageContractTest`（真实 Spring `RANDOM_PORT` + 显式 Testcontainers PostgreSQL + 替身子进程）与 pytest `test_protection_cross_language.py`（真实 Python 模块经 HTTP 调用真实内部接口，输出真实端口与响应体）；覆盖全仓成功、全仓在途 `EXISTING_CLOSE`、部分在途→可重试→成交后再派发、`NO_POSITION`、明确失败、接口不可达、令牌错误，以及第 30 轮传输超时/断开、429/Retry-After、配置类永久失败、`NO_POSITION` 本地仓不一致、真实 REST REARM 新代次 `clOrdId` 挂单等缝场景。
- AC-7 准备：`scripts/e2e/ac7_acceptance_check.py`（纯标准库、离线；`network.none` 基于脚本源码静态 import 分析，`write_path.*` 基于实际环境变量与 `application.yml` 默认值；含 `config.allow_mainnet_valid`、`config.switch_values`、`config.application_yml.readable`、`protection.switch_requires_main_switch`、外层 `preflight.fail_closed` 与三个 disarm 开关校验）、脱敏样例、验收清单。

非目标（列入后续轮）：

- Web 保护面板（保护状态展示、处置按钮，以及人工确认 UNKNOWN 腿的 Web 入口）；本轮以 REST + 离线证据验收。
- 在真实 Testnet/Demo 环境执行 AC-7（依赖用户准备环境、测试资产与另行书面授权）。
- 新增真实网络能力或更改真实提交总开关默认值。
- 修改既有永续账务公式、D3 归属裁决、停用并平仓/对账语义。
- 真实 Deepcoin 触发单协议验证与 `clOrdId` 接受/回显确认。

## 3. 配置开关与环境变量

### 3.1 Java 配置

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `tradepulse.protection.default-fallback-mode` | `FULL_CLOSE` | 新登记保护的兜底模式；只接受 `FULL_CLOSE` / `ALERT_ONLY`，其它值登记时抛错（事务回滚） |
| `tradepulse.protection.max-retries` | `3` | 新登记保护的可重试次数上限（写入 `position_protections.max_retries`）；`<0` 登记时抛错 |
| `tradepulse.deepcoin.real-submit-armed` / `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | `false` | 真实提交总开关；默认关闭，只能部署环境变量打开 |
| `tradepulse.deepcoin.base-url` / `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | Deepcoin 基址 |
| `tradepulse.internal-token` / `TRADEPULSE_INTERNAL_TOKEN` | 空 | 内部接口令牌；空时内部保护接口返回 404 |
| `tradepulse.alerts.outbound-enabled` / `TRADEPULSE_ALERTS_OUTBOUND_ENABLED` | 生产 `true`（测试配置 `application.properties` 为 `false`） | 告警外发总开关（R30 F-72）。关闭时 `AlertDispatcher.dispatch` 直接返回 `INBOX_ONLY`（`attempts=0`、`note` 说明已禁用），不进入渠道循环、不重试、不 sleep、不解密渠道配置；`FeishuWebhookClient.sendText`/`FeishuAppClient.sendCard·uploadImage·token` 有防御性校验，返回/抛出「告警外发已禁用」且不构造请求 |
| `tradepulse.exchange.allow-mainnet` / `TRADEPULSE_EXCHANGE_ALLOW_MAINNET` | `false` | 既有主网写允许开关（`application.yml` 默认关闭）；AC-7 `--preflight` 将其计入 disarm 检查（合法布尔为 Spring 宽松绑定大小写不敏感 `1/true/yes/on` 与 `0/false/no/off`） |
| `tradepulse.ladder.allow-book-live` / `TRADEPULSE_LADDER_ALLOW_BOOK_LIVE` | `false` | 既有多信号组合实盘下单允许开关（代码默认 `false`）；AC-7 `--preflight` 将其计入 disarm 检查（同上取值口径） |

`application.yml` 中 `tradepulse.protection.*` 为固定默认值；可由 Spring Boot 属性/环境变量 relaxed binding（如 `TRADEPULSE_PROTECTION_DEFAULT_FALLBACK_MODE`、`TRADEPULSE_PROTECTION_MAX_RETRIES`）覆盖，部署时须与 Python 侧配置口径一致。`tradepulse.alerts.outbound-enabled` 默认值由 `${TRADEPULSE_ALERTS_OUTBOUND_ENABLED:true}` 提供，生产默认开启；测试环境在 `src/test/resources/application.properties` 固定为 `false`，保证测试零外网（`AlertOutboundDisabledInTestsTest`）。

### 3.2 Python 环境变量

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `PROTECTION_SCAN_SEC` | `5.0` | `main.py` 保护扫描节拍（秒）；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_SCAN_ARMED` | `false` | 保护扫描总开关；关闭时 `run_protection_scan` 整轮跳过（`skipped_scan_disabled=1`），不访问数据库/交易所、不请求内部接口 |
| `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` | `false` | 自动 `FULL_CLOSE` 兜底开关；关闭时重试耗尽转 `MANUAL_REVIEW` + `last_error=RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED` + 事件 `fallback_disabled` 与 `naked_alert`（只观察不自动兜底） |
| `TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC` | `5,15,60` | 逗号分隔退避序列（秒），序列末值重复；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_MAX_RETRIES` | `3` | 仅当保护行 `max_retries` 为空时的缺省；正常以 Java 登记写入的行值为准 |
| `TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` | `300` | `UNKNOWN`/`CANCEL_UNKNOWN` 腿超过该秒数仍无法查证 → 保护 `MANUAL_REVIEW`（`LEG_UNKNOWN_TIMEOUT`，与真实执行意图的 3600 秒不同） |
| `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC` | `300` | 裸仓重复告警间隔（秒）；也用于 `fallback_retry_scheduled` 事件节流 |
| `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` | `120` | 兜底平仓在途超时后发 `naked_alert(FALLBACK_TIMEOUT)` 的阈值（秒） |
| `TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC` | `30` | `SUBMITTING` 腿超过该秒数视为中断 → `UNKNOWN`（不重发） |
| `TRADEPULSE_PROTECTION_SCAN_LIMIT` | `50` | 单轮最多处理的保护数（轮转游标据此分页） |
| `TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC` | `10.0` | 单轮扫描时间预算（秒）；开始下一个保护前检查 |
| `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT` | `10` | 连续冲突型兜底重试上限（R30 F-77）；解析失败或 `< 1` 用默认；仅 `conflict` 型计入、`wait` 型归零 |
| `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | 空/false | 真实发送武装开关；`send_allowed()` 唯一前提之一 |
| `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 执行引擎 Deepcoin 基址 |
| `TRADEPULSE_ALLOW_MAINNET` | 空/false | 仅 `1/true/TRUE` 视为允许非回环基址；与武装开关同时满足才允许写请求 |
| `TRADEPULSE_LIVE_TRADING` | 空/false | 既有 Python `live_broker` 实盘开关，仅精确 `1/true/TRUE` 视为真；AC-7 `--preflight` 将其计入 disarm 检查 |
| `TRADEPULSE_INTERNAL_TOKEN` | 空 | Java 内部接口 `X-Internal-Token` |
| `TRADEPULSE_RISK_API_BASE_URL` | `http://127.0.0.1:8080`（`risk_api` 缺省） | Python 调 Java 内部接口基址 |
| `TRADEPULSE_RISK_API_TIMEOUT_SEC` | `3.0` | Python 调内部接口超时（秒） |
| `PG_DSN` | 无（必填） | Python 直连 PostgreSQL DSN |

**扫描与写发送条件**：

- 扫描入口先检查 `TRADEPULSE_PROTECTION_SCAN_ARMED`：默认 false 时 `run_protection_scan` 直接返回 `skipped_scan_disabled=1`，**不查询/不修改数据库，不创建交易所客户端，不发起任何交易所读写或内部接口调用**。
- 其次检查 `real_execution.send_allowed()`：`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` 为真，且（`TRADEPULSE_DEEPCOIN_BASE_URL` 主机为回环地址 `127.0.0.1`/`localhost`/`::1` 或 `TRADEPULSE_ALLOW_MAINNET` 为真）。为假时 `run_protection_scan` 返回 `skipped_not_armed=1`，同样不查询/不修改数据库、不发起任何交易所读写。**只看保护开关不等于只观察模式**：保护挂单是真实订单，必须同时受真实执行主开关约束；本轮不提供只观察模式。
- 两个条件都满足才扫描；低层创建/撤销/撤残余触发单函数亦有同一 `send_allowed()` 守卫（不满足时 `writes_blocked` 计数）。
- 自动 `FULL_CLOSE` 兜底另要求 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 为真；否则重试耗尽后只转 `MANUAL_REVIEW` 并告警，不派发兜底动作。
- `main.py` 启动日志打印 `protection_scan_armed`、`protection_auto_fallback_armed` 与 `real_execution_send_allowed` 的布尔状态，并输出门控说明（`TRADEPULSE_PROTECTION_SCAN_ARMED=true` 且 `real_execution.send_allowed()=true` 才扫描；只开保护开关时 `skipped_not_armed=1`）。

## 4. 数据模型（迁移 V71 + V72）

迁移文件：`tradepulse-bootstrap/src/main/resources/db/migration/V71__position_protection.sql` 与 `V72__position_protection_retention.sql`。不修改 V71，无历史数据回填。V72 只收紧外键的删除行为（见 §4.2–§4.5 与 §4.7）。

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
| `trade_task_id` | `BIGINT NOT NULL REFERENCES trade_tasks(id) ON DELETE RESTRICT`（V72） | D3 归属边界；禁止随交易任务硬删级联 |
| `allocation_id` | `BIGINT REFERENCES strategy_allocations(id) ON DELETE SET NULL` | 资金桶归属（可空，取入场订单的 allocation）；V72 保持 SET NULL |
| `entry_order_id` | `BIGINT NOT NULL UNIQUE REFERENCES orders(id) ON DELETE RESTRICT`（V72） | 入场订单；唯一保证一入场单至多一条保护；禁止随订单硬删级联 |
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
| `cancel_requested_at` | `TIMESTAMPTZ` | 撤腿闩锁（R30 F-66/F-67 覆盖式置位，见 §6.2 说明）：Java 统一入口 `PositionProtectionCloseSupport.markProtectionCancelRequestedIfCovered` 在 eligible 在途平仓单未成交合计 ≥ 同任务同标的同方向持仓合计时置位；部分平仓/减仓不置位。执行器在确有在途平仓单时撤活腿等待，无在途平仓单时自愈清除并写 `cancel_latch_cleared` |
| `fallback_order_id` | `BIGINT REFERENCES orders(id) ON DELETE SET NULL`（V72 保持） | 兜底全平单（订单行若被删除则置空；事件 detail 仍保留 `orderPublicId`） |
| `fallback_requested_at` | `TIMESTAMPTZ` | 兜底请求时间（超时告警基准） |
| `closed_at` | `TIMESTAMPTZ` | 终态时间（包括 `VOIDED`） |
| `last_error` / `last_detail` | `VARCHAR(64)` / `TEXT` | 最近错误码与明细 |
| `created_at` / `updated_at` | `TIMESTAMPTZ NOT NULL DEFAULT NOW()` | 时间戳 |

CHECK 约束：`ck_pp_direction`、`ck_pp_prices`（`stop_price IS NOT NULL OR take_profit_price IS NOT NULL`）、`ck_pp_stop_positive`、`ck_pp_tp_positive`、`ck_pp_leverage`、`ck_pp_status`、`ck_pp_fallback_mode`、`ck_pp_retries`、`ck_pp_contracts`。索引：`ix_pp_trade_task_status(trade_task_id,status)`、`ix_pp_status_retry(status,next_retry_at)`、`ix_pp_account_status(account_id,status)`。

### 4.3 `protection_legs`

| 列 | 类型/约束 | 说明 |
| --- | --- | --- |
| `id` | `BIGSERIAL PK` | 腿 id |
| `protection_id` | `BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE RESTRICT`（V72） | 所属保护；禁止级联硬删 |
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

`id BIGSERIAL PK`、`protection_id BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE RESTRICT`（V72）、`leg_id BIGINT REFERENCES protection_legs(id) ON DELETE SET NULL`、`event_type VARCHAR(48) NOT NULL`、`detail JSONB NOT NULL DEFAULT '{}'`、`actor VARCHAR(64) NOT NULL DEFAULT 'SYSTEM'`、`reason VARCHAR(500)`、`created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`。索引：`ix_pe_protection(protection_id,id)`、`ix_pe_type(protection_id,event_type,created_at)`。事件表为 append-only 审计（执行器角色仅 SELECT/INSERT；Python 正常路径不 UPDATE/DELETE 事件）。

### 4.5 `protection_actions`

`id BIGSERIAL PK`、`public_id UUID NOT NULL UNIQUE`、`protection_id BIGINT NOT NULL REFERENCES position_protections(id) ON DELETE RESTRICT`（V72）、`action VARCHAR(24) NOT NULL` CHECK `REARM/FALLBACK_CLOSE/ACCEPT_ALERT_ONLY/MARK_RESOLVED`、`actor VARCHAR(64) NOT NULL`（`SYSTEM` 或 `user:<userPublicId>`）、`reason VARCHAR(500)`、`idempotency_key VARCHAR(80)`、`status VARCHAR(16) NOT NULL` CHECK `PENDING/APPLIED/REJECTED/FAILED`、`status_before/status_after VARCHAR(24)`、`error_code VARCHAR(64)`、`result JSONB`、`created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`、`applied_at TIMESTAMPTZ`（仅 `APPLIED` 写；`REJECTED`/`FAILED` 不写）。约束 `uq_pa_idempotency UNIQUE (protection_id, action, idempotency_key)`（PostgreSQL 允许多个 NULL，故 REST 无幂等键动作可逐次记录）；索引 `ix_pa_protection_status(protection_id,status)`。`result` 记录动作结果（含 `applied`、`code`、`retryable`、`statusBefore/statusAfter`、`orderPublicId`、`outcome`、`action`；人工确认 UNKNOWN 腿时另含 `acknowledgeUnknownLegs: true` 与 `resolvedLegIds`）。

### 4.6 执行器数据库角色

`tradepulse-bootstrap/scripts/create_runtime_executor_role.sql` 增补（V72/最小权限，R30 F-75）：事件表 append-only（仅 SELECT, INSERT）；**保护行只由 Java 登记，执行器对 `position_protections` 仅 SELECT, UPDATE（并显式 REVOKE INSERT）**；腿/动作仅 SELECT, INSERT, UPDATE；撤销旧部署遗留的四表 DELETE 与事件 UPDATE，脚本可重复执行：

```sql
GRANT SELECT, INSERT ON TABLE protection_events TO runtime_executor;
GRANT SELECT, UPDATE ON TABLE position_protections TO runtime_executor;
GRANT SELECT, INSERT, UPDATE ON TABLE protection_legs, protection_actions TO runtime_executor;
REVOKE INSERT ON TABLE position_protections FROM runtime_executor;
REVOKE UPDATE ON TABLE protection_events FROM runtime_executor;
REVOKE DELETE ON TABLE position_protections, protection_legs, protection_events, protection_actions FROM runtime_executor;
GRANT USAGE, SELECT ON SEQUENCE position_protections_id_seq, protection_legs_id_seq, protection_events_id_seq, protection_actions_id_seq TO runtime_executor;
```

既有最小权限保持不变（`strategy_allocations` 仍仅 `SELECT`，`risk_limits`/`execution_modes` 无权限）。Python 执行器正常路径只 INSERT 事件、不 UPDATE/DELETE 事件，不 INSERT `position_protections`、不 DELETE 保护/腿/动作行。

### 4.7 审计留存取舍（V72 选 RESTRICT 而非软删）

- 选择 `ON DELETE RESTRICT` 而非软删：保护/腿/事件/动作是真实交易的处置与审计链，不能随 `trade_tasks`、`orders` 或 `position_protections` 的硬删级联消失；软删需要新增列、改写所有查询/索引并处理历史数据，本阶段收益低且风险大。V72 仅收紧外键删除行为，不改表结构与查询口径，旧数据无需回填。
- 五个外键收紧为 RESTRICT：`position_protections.trade_task_id`、`position_protections.entry_order_id`、`protection_legs.protection_id`、`protection_events.protection_id`、`protection_actions.protection_id`。
- 保持 SET NULL（防御性，避免订单/资金桶/腿被删时阻断或损坏其它流程）：`position_protections.allocation_id`、`position_protections.fallback_order_id`、`protection_legs.order_id`、`protection_events.leg_id`。其中 `fallback_order_id` 与 `protection_legs.order_id` 置空时，事件 detail 仍保留 `orderPublicId`；订单行无其它删除路径，此路径仅作防御性保留。
- 应用层删除守卫：`PaperService.deleteAccount`、`ExchangeConnectionService.delete`/`deleteConnection`、`TradeTaskService.delete` 在存在保护记录（分别按 `account_id`、`connection_id`、`trade_task_id` 查询）时返回 409 `PROTECTION_HISTORY_PRESENT`（`messageZh=存在真实交易的保护与审计记录，只能归档不能删除`），不删除任何行；`deleteAccount` 对 `force` 同样拒绝。`StrategyService.delete`（R30 F-76）在 `PositionProtectionRepository.countHistoryByStrategyId(strategyId) > 0`（策略下订阅/任务的保护行，或策略条目入场订单的保护行）时同样返回 409 `PROTECTION_HISTORY_PRESENT`，事务回滚、不删除任何行。

## 5. 登记规则（Java，R28-1 / R29 F-60）

实现位置：`PositionProtectionRegistrar`；`PositionPlanService` 在执行路径调用 `validatePlanProtection`（取得资金桶门与开仓守卫之后、订单落库之前）与 `registerRealEntry`（订单与提交意图落库后、计划置 `EXECUTED` 之前）。

- **仅 REAL 任务**：`task.execution_channel == REAL`；PAPER/SHADOW、反向信号只平仓分支、手动下单不校验也不登记。
- **校验时机（零写入 fail-closed）**：`validatePlanProtection` 若 `input.stop` 与 `input.target` 均为空/空白：直接返回，不登记、不校验，保持既有 REAL 行为（既有 AC-5/AC-6 测试计划的 input 不含 stop/target）。
- **`side` 严格白名单（R29 F-60）**：至少一个 stop/target 非空时，`side` 去空白后大小写不敏感地只接受 `LONG` 或 `SHORT`；其它值（含 `BUY`/`SELL`/null/空白/未知字符串）不隐式映射，直接抛 `ApiException(VALIDATION_ERROR, 422)`，`message="PROTECTION_SIDE_INVALID"`，`messageZh="保护方向非法：<raw>（仅支持 LONG/SHORT）"`，零订单/零意图/零保护残留（测试 `d2_invalidSide_rejectedWith422ProtectionSideInvalid_andZeroResidue` 覆盖）。
- **至少一个非空时的严格价格方向校验**（严格不等号；只校验非空的那一个）：
  - `entry` 必须存在且 `> 0`；`stop`/`target` 若存在必须 `> 0`；
  - LONG：`stop < entry` 且 `target > entry`；SHORT：`stop > entry` 且 `target < entry`；
  - 非法时抛 `ApiException(VALIDATION_ERROR, 422)`，`message = "PROTECTION_PRICE_INVALID: <原因>"`，`messageZh = "保护价格方向非法：<原因>"`。原因包括入场价缺失/非正、价格非合法十进制、止损/止盈非正、方向不满足上述严格关系（如 LONG 止损不低于入场、LONG 止盈不高于入场、SHORT 相反）。真实开仓被拒、零订单/零意图/零保护残留（测试 `d_invalidDirection_rejectedWith422_and_zeroResidue` 覆盖）。
- **登记时机（同事务原子性）**：在订单与 `order_submit_intents` 已落库、计划置 `EXECUTED` 之前调用 `registerRealEntry`；不开启新事务（REQUIRED）。开仓被拒、准入失败、后续异常或事务回滚时保护记录与 `registered` 事件一并回滚（测试 `d_admissionFailure_leavesNoProtectionResidue`）。
- **字段来源与 fail-closed 校验（R29 F-60）**：`account_id`/`allocation_id`/`instrument_id`/`connection_id` 取入场订单（connection 缺失回退 `task.execution_connection_id`）；`inst_id`/`contracts`/`contract_value` 取入场意图。`inst_id` 为空、`contract_value` 为空/非正、或 `contracts` 缺失/非正/非整数时抛 `IllegalStateException`，使整笔 REAL 开仓同事务回滚（不残留保护）；`direction` 由 `input.side` 严格白名单归一为 `LONG`/`SHORT`；`entry_price/stop/target` 取 `input.entry/stop/target`；`planned_quantity = entryOrder.quantity`；`leverage = entryOrder.leverage`（缺省 1）；`venue` 取订单 venue（缺省 `DEEPCOIN`）；`status=PENDING`；`fallback_mode` 取 `tradepulse.protection.default-fallback-mode`；`retry_count=0`；`max_retries` 取 `tradepulse.protection.max-retries`。
- **幂等**：按唯一 `entry_order_id` 查询；已存在则直接返回，不重复写事件（测试 `e_repeatedPlanExecutionWithIdempotentOrder_keepsSingleProtection`：同一 `clientOrderId` 幂等返回既有入场订单时仍只有一条保护、一条 `registered` 事件）。
- **审计事件**：`protection_events` 插入 `registered`（`actor=SYSTEM`），`detail` 含 `planPublicId, entryOrderId, entryOrderPublicId, direction, entryPrice, stop, target, plannedQuantity, fallbackMode, maxRetries`。

## 6. 状态机

### 6.1 保护状态（`position_protections.status`）

| 状态 | 含义 | 终态 |
| --- | --- | --- |
| `PENDING` | Java 已登记，等待 Python 首次处理 | 否 |
| `ATTACHING` | Python 正在挂腿 / 重挂新代次 / resize 后重挂 | 否 |
| `ATTACHED` | 所有必需的腿均为 `OPEN` 且张数等于当前持仓换算张数 | 否 |
| `TRIGGERED` | 至少一腿已触发，正在撤另一腿与触发腿残余并入账 / 等待成交 | 否 |
| `RETRY_WAIT` | 可重试失败后等待 `next_retry_at` | 否 |
| `RETRY_EXHAUSTED` | 重试耗尽（或不可重试失败）；按 `fallback_mode` 与自动兜底开关进入 `ALERT_ONLY`/`MANUAL_REVIEW`/`FALLBACK_CLOSE` | 否 |
| `FALLBACK_CLOSE` | 已创建系统兜底动作，等待/执行 Java 全平链路与入账 | 否 |
| `ALERT_ONLY` | 仅告警模式，不自动全平 | 否 |
| `MANUAL_REVIEW` | 异常待人工处置（UNKNOWN 未决超时、兜底失败/未知、超卖、resize/撤单/超大活腿撤单未知、自动兜底关闭等） | 否 |
| `CLOSED` | 保护正常收敛结束（持仓归零且全部腿终态，或人工 `MARK_RESOLVED`） | 是 |
| `VOIDED` | 入场终态未成交（从未有持仓），保护作废 | 是 |

### 6.2 保护状态迁移表

| 源状态 | 目标状态 | 触发条件 | 执行方 | 主要事件 |
| --- | --- | --- | --- | --- |
| （新登记） | `PENDING` | REAL 计划开仓且 input 至少一个 stop/target，同事务登记 | Java | `registered` |
| `PENDING`/`ATTACHING` | `VOIDED` | 持仓 ≤0 且无腿、入场状态为 `NEVER_FILLED`（意图 REJECTED/CANCELED 或订单终态未成交） | Python | `voided` |
| `PENDING` | `ATTACHING` | 持仓 >0、合约规格/张数换算成功 | Python | `attach_started(retry=false)` |
| `ATTACHING` | `ATTACHED` | 所有必需腿最新代次均 `OPEN` 且 `contracts == desired_contracts` | Python | `attached` |
| `ATTACHING`/`ATTACHED`/`RETRY_WAIT` | `RETRY_WAIT` | 腿被拒且可重试且 `retry_count < max_retries`；或 `ATTACHING/ATTACHED/RETRY_WAIT` 下腿被外部撤销 | Python | `leg_rejected`/`leg_cancelled_externally` + `retry_scheduled` |
| `ATTACHING`/`ATTACHED`/`RETRY_WAIT` | `RETRY_EXHAUSTED` | 创建失败且（不可重试 或 `retry_count >= max_retries`）；同上外部撤销耗尽 | Python | `leg_rejected`/`leg_cancelled_externally` + `retry_exhausted` |
| `RETRY_WAIT` | `ATTACHING` | 到达 `next_retry_at`（`now >= next_retry_at`） | Python | `attach_started(retry=true)` |
| `ATTACHING`/`ATTACHED`/`RETRY_WAIT`/`RETRY_EXHAUSTED`/`ALERT_ONLY`/`PENDING` | `TRIGGERED` | 任一腿触发（成交/挂单消失+历史/查单） | Python | `leg_triggered`（reconcile 时另有 `leg_reconciled`） |
| `RETRY_EXHAUSTED` | `ALERT_ONLY` | `fallback_mode=ALERT_ONLY` | Python | `alert_only_accepted(source=SYSTEM)` |
| `RETRY_EXHAUSTED` | `MANUAL_REVIEW` | `fallback_mode=FULL_CLOSE` 且 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 关闭：`last_error=RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED`，只观察不自动兜底 | Python | `fallback_disabled` + `naked_alert` |
| `RETRY_EXHAUSTED` | `FALLBACK_CLOSE` | `fallback_mode=FULL_CLOSE` 且自动兜底开关开启：先撤全部活腿并确认终态（期间保持 `RETRY_EXHAUSTED` 并持续裸仓告警；`UNKNOWN`/`CANCEL_UNKNOWN` 超期仍无法证实 → `MANUAL_REVIEW/LEG_UNKNOWN_TIMEOUT`，不派发）；随后在锁定事务内重查仍为 `RETRY_EXHAUSTED` 且全部腿终态，统计已有 `actor=SYSTEM, action=FALLBACK_CLOSE` 行数 `n-1` 插入 `idempotency_key=auto-fallback-<n>` 的 `PENDING` 动作行（`status_before=RETRY_EXHAUSTED, status_after=FALLBACK_CLOSE`）并置状态、`fallback_requested_at` | Python | `fallback_requested`（detail `actionId/idempotencyKey/reason/actor`） |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | Java 内部动作返回明确失败（`applied=false, retryable=false`：`MARK_PRICE_UNAVAILABLE`、`REAL_ADMISSION_FAILED: <检查项>`、`ACCOUNT_OR_USER_MISSING`、内层链路异常等）：动作 `FAILED`；保护 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED` | Java（Python 幂等确保） | `fallback_failed`（Java）+ `fallback_dispatch_outcome{applied:false}`（Python） |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | Python 调用永久失败（HTTP 4xx 但 408/425/429 除外、非 200 且非 5xx、200 响应体缺布尔 `applied`/`retryable`、未配置 `TRADEPULSE_INTERNAL_TOKEN`、配置类异常（非法 URL/scheme、证书错误，`code=CONFIG_ERROR`））：动作 `FAILED`；保护 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`；不再重试 | Python | `fallback_dispatch_failed` + `naked_alert` |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | 兜底平仓意图 `REJECTED/CANCELED`（`FALLBACK_REJECTED`）或 `UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`（`FALLBACK_UNKNOWN`） | Python | `fallback_close_failed` / `fallback_unknown` |
| `FALLBACK_CLOSE` | `FALLBACK_CLOSE` | 七类可重试冲突（冲突型 `VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`；等待型 `PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`）或接口不可用（网络/超时/5xx/408/425/429）：动作保持 `PENDING`、按退避（或 `Retry-After`）更新 `result.attempts/nextRetryAt`（Python 绝不自行建单）；冲突型连续达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT`（默认 10）→ 动作 `FAILED`（`error_code=RETRYABLE_CONFLICT_LIMIT`、不写 `applied_at`）、保护 `MANUAL_REVIEW`（`last_error=FALLBACK_RETRY_LIMIT`），写 `fallback_retry_exhausted` + `naked_alert(reason=FALLBACK_RETRY_LIMIT)` 且此后不再派发；等待型不计入阈值并清零连续计数 | Python | `fallback_retry_scheduled`（按首次/错误码变化/`NAKED_ALERT_SEC` 节流） |
| `FALLBACK_CLOSE` | `FALLBACK_CLOSE`（状态不变） | Java 返回 `NO_POSITION`/`ALREADY_CLOSED`：`applied=false, retryable=false`，动作行 `REJECTED`，保护状态不变；Python 本地持仓 ≤0 走正常归零收敛，>0 → `MANUAL_REVIEW/POSITION_VIEW_MISMATCH` | Java/Python | `fallback_no_position` / `fallback_already_closed`（Java）+ `fallback_dispatch_outcome{applied:false}`（Python） |
| `FALLBACK_CLOSE` | `CLOSED` | 持仓归零且全部腿终态（既有提交器发全平单并成交入账） | Python | `closed`（detail `positionClosedBy=FALLBACK_FILLED`）；仅当**当前周期**兜底单确有成交入账（意图 `FILLED` 且 `filled_contracts > 0`）时先写一次 `fallback_filled`，否则只写通用 `closed`（detail `positionClosedBy=OTHER`） |
| `FALLBACK_CLOSE` | `FALLBACK_CLOSE`（保持） | 零持仓且无阻塞腿、但当前周期 `APPLIED` 兜底动作绑定的订单/意图仍在途（非 `FILLED/CANCELED/REJECTED`，或订单/意图缺失）：不得 `CLOSED`/发 `fallback_filled`，保持 `FALLBACK_CLOSE` 并按 `NAKED_ALERT_SEC` 节流写 `naked_alert(reason=FALLBACK_IN_FLIGHT_ON_ZERO)`，待后续轮次按意图状态收敛（`CANCELED`/`REJECTED` → `MANUAL_REVIEW/FALLBACK_REJECTED`；`FILLED` 且 `filled_contracts > 0` → `MANUAL_REVIEW/FALLBACK_FILLED_ON_ZERO` + `fallback_filled_on_zero`） | Python | `naked_alert(FALLBACK_IN_FLIGHT_ON_ZERO)`；后续 `fallback_close_failed` 或 `fallback_filled_on_zero` |
| `FALLBACK_CLOSE` | `MANUAL_REVIEW` | 持仓已归零、兜底单随后才 `FILLED` 且 `filled_contracts > 0`（且该兜底动作曾在订单未终态时被观测到零持仓）：`last_error=FALLBACK_FILLED_ON_ZERO`、不写 `fallback_filled`、不写 `closed`，写 `fallback_filled_on_zero` + 强制 `naked_alert(reason=FALLBACK_FILLED_ON_ZERO)` | Python | `fallback_filled_on_zero` + `naked_alert` |
| 任意非终态 | `MANUAL_REVIEW` | 持仓方向与保护方向不符/合约价值缺失/持仓张数非整数；UNKNOWN/CANCEL_UNKNOWN 超期（`LEG_UNKNOWN_TIMEOUT`）；UNKNOWN 查证为已撤销/未创建且自该腿未决后无已应用 `REARM`（`UNKNOWN_RESOLVED_CANCELLED`/`PROVEN_NOT_CREATED`）；resize 撤单 UNKNOWN（`RESIZE_CANCEL_UNKNOWN`）；异常态超大活腿撤单 UNKNOWN（`OVERSIZED_CANCEL_UNKNOWN`）；成交入账失败（`FILL_BOOKING_FAILED`/`FILL_CONFLICT`）；超卖（`OVERSELL_DETECTED`）；自动兜底关闭（`RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED`）；兜底视图不一致（`POSITION_VIEW_MISMATCH`） | Python | `leg_reconciled`/`oversell_detected`/`fallback_disabled`/`leg_cancel_unknown` 等（`last_error` 记码） |
| 任意非终态 | `MANUAL_REVIEW` | REST/内部 `FALLBACK_CLOSE` 明确失败（预检不可重试失败、内层链路异常） | Java | `fallback_failed` |
| `CLOSED`/`VOIDED`（历史终态残留非终态腿或仍有正持仓） | `MANUAL_REVIEW` | Python `_handle_terminal_protection` 对进入时持仓 >0 的历史 `CLOSED`/`VOIDED`：先 `_monitor_legs` 做成交查询/残余撤单/入账，再 ① 仍有非终态腿 → `closed_at=NULL`、`last_error=TERMINAL_LEGS_UNRESOLVED`；② 腿全终态且持仓仍 >0、且同任务同标的同方向**无其它非终态保护行** → `closed_at=NULL`、`last_error=CLOSED_WITH_OPEN_POSITION`；存在其它非终态保护行时保持 `CLOSED` 不误报；③ 监控期间成交使持仓归零且腿全终态 → 清裸仓字段正常收敛。显式重开写 `leg_reconciled(outcome=terminal_legs_unresolved`/`closed_with_open_position`，detail `previousStatus/reopenedFrom/closedAt/legIds/blockers/fillsBooked/positionQuantity`）+ `naked_alert`；不静默撤活腿、不清裸仓告警字段 | Python | `leg_reconciled` + `naked_alert` |
| `TRIGGERED`/`ATTACHED`/`ALERT_ONLY`/`RETRY_EXHAUSTED`/`PENDING` 等非终态 | `CLOSED` | 该任务持仓归零且全部腿终态（`FILLED/CANCELLED/REJECTED`）；或 `MANUAL_REVIEW` 下人工 `MARK_RESOLVED`。存在阻塞腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/CANCEL_PENDING/UNKNOWN/CANCEL_UNKNOWN`）时先转 `MANUAL_REVIEW/LEGS_UNRESOLVED_ON_ZERO` 并告警 | Python/Java | `closed`（人工时 `detail.manual=true`） |
| `MANUAL_REVIEW` | `MANUAL_REVIEW` 保持 | 持仓归零时若状态为 `MANUAL_REVIEW`，Python 清除裸仓字段但不自动转 `CLOSED`，等待人工 `MARK_RESOLVED` | Python | — |

说明：

- `MANUAL_REVIEW` 下持仓归零保持 `MANUAL_REVIEW`（不自动关闭），防止未核实的 UNKNOWN 腿在无人确认下消失；人工 `MARK_RESOLVED` 才置 `CLOSED`。零持仓但仍有阻塞腿的非终态保护转 `MANUAL_REVIEW/LEGS_UNRESOLVED_ON_ZERO` 并按 `NAKED_ALERT_SEC` 节流写 `naked_alert(reason=LEGS_UNRESOLVED_ON_ZERO)`。
- `cancel_requested_at`（R29 F-44/F-45，R30 F-66/F-67/F-73/F-78 统一为覆盖式判定）：
  - Java 统一入口 `PositionProtectionCloseSupport.markProtectionCancelRequestedIfCovered(taskId, instrumentId, direction)`：计算该任务该账户该标的该方向 `quantity>0` 持仓合计 `total`，以及同任务同方向非 `PROTECTION` 来源、`position_effect=CLOSE` 的 **eligible** 在途平仓单未成交数量合计 `openClose`（eligible 排除意图 `CANCEL_PENDING`/`CANCEL_SENDING`，以及平台订单已 `FILLED/CANCELLED/CANCELED/REJECTED/EXPIRED` 而意图尚未终态的单）；仅当 `total > 0` 且 `openClose >= total` 时，条件 UPDATE 同任务同标的同方向非终态保护行的 `cancel_requested_at`（`cancel_requested_at IS NULL AND status NOT IN ('CLOSED','VOIDED')`，幂等）。部分平仓（`openClose < total`）绝不置位。
  - 三个调用入口：`POST /api/v1/paper/accounts/{accountId}/positions/{instrumentId}/close`（`PaperPositionService.executeClose` 落单后）、`POST /api/v1/paper/orders` 的 REAL `CLOSE`（`PaperService.createRealOrder` 订单与意图落库后）、`TradeTaskService.disable(closePositions=true)`（同事务多行全平循环结束后按方向集合统一置位一次）。`PaperService.createRealOrder` 对 `CLOSE` 意图在建单前额外获取 `tradeTaskLock`（锁序：桶门 → 任务行锁 → 业务行），把「建单 + 置位」串行化，使后到事务能读到先到事务已提交的在途平仓单；并发两线程各下一张全平单的场景由 `PositionProtectionCancelLatchConcurrencyIntegrationTest` 覆盖。
  - 已知局限（R30）：公开 `POST /api/v1/paper/orders` 平 REAL 持仓仅当方向为多头且杠杆=1 时才可能到达 `createRealOrder`（做空或杠杆>1 会被 `PaperService.resolveOrderIntent` 既有的 `MODE_LIVE && !realOrder` 校验以 400 `LIVE orders do not support shorting or leverage yet` 拦住）；是否放开旧 LIVE 校验待裁决，本轮不改既有校验。
  - Python 闩锁非空且任务确有在途平仓单（非 `order_source=PROTECTION`、`position_effect=CLOSE`、`status=NEW` 或其意图非 `FILLED/REJECTED/CANCELED`）→ 撤全部 `PENDING/OPEN` 活腿（`CANCEL_REQUESTED`）并等待，不重挂/resize；**闩锁不静默裸仓告警**：在途平仓单未成交前若持仓仍 >0，裸仓检测照常写 `naked_detected`/`naked_alert`。
  - 闩锁非空但已无在途平仓单 → 自愈清除 `cancel_requested_at` 并写事件 `cancel_latch_cleared`（detail `reason=NO_IN_FLIGHT_CLOSE_ORDER`），随后按当前持仓恢复保护（resize/新代次重挂/裸仓检测）。
  - `CANCEL_REQUESTED` 撤单动作本身不改变保护状态；持仓归零后按零持仓路径收敛（`MANUAL_REVIEW` 保持）。
- `ATTACHED` 下外部撤掉一腿：立即进入 `RETRY_WAIT` 并递增 `retry_count`，下一轮到点后新代次重挂；若耗尽按 `RETRY_EXHAUSTED` 走仅告警/兜底。
- 任一腿出现任意成交（含部分）或已触发后：执行器先撤兄弟腿，再撤该触发腿自身残余委托（确认撤销且非全成 → 腿 `CANCELLED`、`error_code=RESIDUAL_CANCELLED`，写 `leg_residual_cancelled`）。单笔成交数量超过当前任务可平合约数时**整笔不入账**（保持账本成交原子性），写 `oversell_detected`（detail 含 `fillQty/positionRemaining/excess/bookable` 等）并置 `MANUAL_REVIEW/OVERSELL_DETECTED`，持仓不会为负。
- 两腿都成交且总平仓量不超过持仓量时：两腿均 `FILLED`、保护保持 `TRIGGERED`，入账两笔后若仍有余仓则进入裸仓告警（见 §8.4）；余仓归零且全部腿终态后 `CLOSED`。合计超出持仓时后到的一笔触发 `oversell_detected` 并转 `MANUAL_REVIEW`，不写入超量成交、不静默。

### 6.3 腿状态机与 UNKNOWN/CANCEL_UNKNOWN 收敛

`protection_legs.status` 取值：

`PENDING → SUBMITTING → OPEN → TRIGGERED → FILLED`
`OPEN → CANCEL_PENDING → CANCELLED`
`PENDING/SUBMITTING → REJECTED`
`SUBMITTING → UNKNOWN`（不重发）
`CANCEL_PENDING → CANCEL_UNKNOWN`（不重复撤）

| 迁移 | 条件/行为 |
| --- | --- |
| 新代次 `PENDING` | `_attach_missing_legs` 在锁定事务内先确认该保护该腿类型无任何非终态腿后创建并写 `leg_created`；`attempt_no` 取 `max+1`（首次为 1），锁内重算避免并发重复代次 |
| `PENDING → SUBMITTING` | 发送前同事务写状态并提交，记 `leg_submitted`（两阶段：先持久化再 HTTP） |
| `SUBMITTING → OPEN` | 交易所受理（`Accepted`，拿到 `venue_order_id`）；创建/绑定本地 `orders` 行；写 `leg_accepted` |
| `SUBMITTING → REJECTED` | 明确拒绝（`Rejected.code/msg` 原样保存）；写 `leg_rejected`，进入重试/耗尽判定 |
| `SUBMITTING → UNKNOWN` | 超时/断连/响应不可解析/缺 `ordId`；写 `leg_unknown`；**绝不重发同 `clientOrderId`，也不换号新建** |
| `SUBMITTING → UNKNOWN`（恢复） | 扫描开始时 `SUBMITTING` 超过 `TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC`（30s，基准 `updated_at` 或 `submitted_at`）→ `UNKNOWN`，`last_error=SUBMITTING_INTERRUPTED`，写 `leg_unknown` |
| `OPEN → TRIGGERED` | 触发发现：撤单验证回报 `TRIGGERED`、挂单缺失且有成交、历史非撤单行、或查单 `filled/partially_filled`；若此时无本地订单行则补建；写 `leg_triggered` |
| `TRIGGERED → FILLED` | `apply_protection_fill` 累计 `filled_contracts >= contracts`；写 `fill_booked`；订单行同事务置 `FILLED` |
| `TRIGGERED` 部分成交 | 保持 `TRIGGERED`，累加 `filled_contracts`、均价、手续费、已实现盈亏；订单行保持 `SUBMITTED`（价格更新为均价） |
| `TRIGGERED → CANCELLED`（残余撤单） | 触发后已成交张数小于腿张数且残余委托确认撤销：`error_code` 保留已有值或写 `RESIDUAL_CANCELLED`，写 `leg_residual_cancelled`，已入账成交保留 |
| `PENDING → CANCELLED` | 未提交的本地取消（`POSITION_ZERO`/`SIBLING_TRIGGERED`/`CANCEL_REQUESTED`/`FALLBACK_PREP`/`TERMINAL_CLEANUP`）；写 `leg_cancelled`（必要时 `sibling_cancelled`，`neverSubmitted=true`） |
| `OPEN → CANCEL_PENDING → CANCELLED` | 主动撤单：先持久化 `CANCEL_PENDING` + `leg_cancel_requested`，再 HTTP；受理后 `CANCELLED` + 订单行 `CANCELLED` + `leg_cancelled`（sibling 时 `sibling_cancelled`；`OVERSIZED` 时 detail 含 `legId/legContracts/desiredContracts`） |
| 撤单被拒 `CANCEL_PENDING` | 调用 `_verify_after_cancel_reject` 复核（R30 F-70）：挂单匹配或查单 `live` → `OPEN`（恢复，不重复撤/不重下）；查单 `filled/partially_filled`、成交或历史非撤销 → `TRIGGERED`（`leg_reconciled(outcome=triggered_after_cancel_rejected)` + 必要时 `sibling_cancelled`）；历史行 `clOrdId` 回显匹配且 `triggerTime=0`、查单 `canceled`、或完整否定证据 `PROVEN_NOT_CREATED`/`FOUND_CANCELLED` → `CANCELLED`（`leg_cancelled`）；**无明确证据（空列表、无 `clOrdId` 回显、分页/窗口未尽、查询失败）→ 保持/转 `CANCEL_UNKNOWN`**（写 `leg_cancel_unknown`，`reason=CANCEL_REJECTED_UNVERIFIED`），不落终态、不恢复 `OPEN`；确认触发的成交由 `_monitor_legs`/`_book_collected_fills` 入账 |
| `OPEN → CANCELLED`（外部撤） | 历史 `triggerTime==0` 或查单 `canceled`；`error_code=CANCELLED_EXTERNALLY`，写 `leg_cancelled_externally`；保护在 `ATTACHING/ATTACHED/RETRY_WAIT` 时调度重试 |
| `CANCEL_PENDING → CANCEL_UNKNOWN` | 撤单超时/断连/不可解析；写 `leg_cancel_unknown`；保持 `CANCEL_UNKNOWN` 交由证据口径/超期处理，**不直接置保护 `MANUAL_REVIEW`** |
| `CANCEL_PENDING → CANCEL_UNKNOWN`（恢复） | 扫描开始发现 `CANCEL_PENDING` → `CANCEL_UNKNOWN`（`last_error=CANCEL_PENDING_INTERRUPTED`），写 `leg_cancel_unknown`；同样由证据口径/超期处理 |
| `UNKNOWN → OPEN` | 查证：挂单匹配到该腿（优先 `venue_order_id == ordId`，若响应同时回显 `clOrdId` 须一致；无 `venue_order_id` 时仅当响应回显 `clOrdId` 且等于 `client_order_id`）或查单状态为 `live`；写 `leg_reconciled(outcome=open)`，补建/绑定订单行 |
| `UNKNOWN → CANCELLED` | 历史行 `triggerTime==0` 或查单确认 `canceled`；`error_code=UNKNOWN_RESOLVED_CANCELLED`，写 `leg_reconciled(outcome=cancelled)`；若自该腿进入未决后无已应用 `REARM` 且保护非终态/非 `MANUAL_REVIEW` → `MANUAL_REVIEW`（`last_error=UNKNOWN_RESOLVED_CANCELLED`） |
| `UNKNOWN → REJECTED` | 仅在否定证据 `PROVEN_NOT_CREATED` 时成立：挂单与历史均完整分页且可读、非空、每行都回显 `clOrdId`、最小 `cTime <= 腿 submitted_at` 且仍无匹配；`error_code=PROVEN_NOT_CREATED`，写 `leg_reconciled(outcome=proven_not_created, errorCode=PROVEN_NOT_CREATED)`；无已应用 `REARM` 时保护 → `MANUAL_REVIEW`（`last_error=PROVEN_NOT_CREATED`）。**空列表、无回显、分页/时间窗未尽、查询失败/超时、无匹配均保持 `UNKNOWN`，绝不推断未创建**；创建时拿到明确业务拒绝则直接落 `REJECTED`，不进入 `UNKNOWN` |
| `UNKNOWN → TRIGGERED` | 历史非撤单行、查单 `filled/partially_filled` 或已知 `venue_order_id` 查成交有结果；`_mark_leg_triggered`（source=`reconcile_unknown_evidence`）写 `leg_triggered` + `leg_reconciled(outcome=triggered)`，成交由后续/同轮入账 |
| `CANCEL_UNKNOWN → CANCELLED` | 证据为 `FOUND_CANCELLED` 或 `PROVEN_NOT_CREATED`（挂单无该腿、历史 `triggerTime==0`/查单 `canceled`/完整否定证据等）；写 `leg_reconciled(outcome=cancelled, source=cancel_unknown_reconcile)`，订单行 `CANCELLED` |
| `CANCEL_UNKNOWN → TRIGGERED` | 证据 `FOUND_FILLED`（成交/历史非撤单/查单已成交）；写 `leg_triggered`（source=`reconcile_cancel_unknown_evidence`）并进入成交入账 |
| `CANCEL_UNKNOWN` 仍挂/不明 | 证据为 `FOUND_OPEN` 或 `INCONCLUSIVE`：不重复撤、不重下；超期（`TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`）→ `leg_reconciled(unresolved=true)` + 保护 `MANUAL_REVIEW(LEG_UNKNOWN_TIMEOUT)`，随后裸仓检测告警 |
| `UNKNOWN/CANCEL_UNKNOWN` 超期 | 以腿 `updated_at → submitted_at → created_at` 为基准；`now - base >= 阈值`（默认 300s）→ `leg_reconciled(unresolved=true, legId, status, kind, elapsedSec, afterSec)` + 保护 `MANUAL_REVIEW`（`last_error=LEG_UNKNOWN_TIMEOUT`）。**R30 F-79**：只在状态迁移或 `last_error` 变化时写事件/更新行，已升级且错码未变时不再每轮刷写；原始错误保存在事件 detail 的 `previousError`（必要时 `legPreviousError`） |

**UNKNOWN 严格不重发**：`plan_leg_attachment` 对 `UNKNOWN/CANCEL_UNKNOWN/SUBMITTING/TRIGGERED/FILLED` 返回 `STOP`；仅 `CANCELLED/REJECTED`（或缺失）才允许 `CREATE_NEW` 新代次。锁内创建新腿前还会检查该腿型是否已有任何非终态腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/UNKNOWN/CANCEL_PENDING/CANCEL_UNKNOWN`），存在则不创建新代次。查证明确为未创建/已撤销后，因保护进入 `MANUAL_REVIEW`，必须经人工 `REARM`（或带 `acknowledgeUnknownLegs` 确认）才恢复 `ATTACHING` 并由执行器开新代次（`attempt_no+1`，新 `client_order_id`）；旧腿保留审计、不重发。`_rearm_applied_since` 以 `protection_actions(REARM, APPLIED, applied_at >= leg.updated_at/created_at)` 防止 REARM 后同轮结清又被自身判回 `MANUAL_REVIEW`。

### 6.4 人工动作（REST）状态效果

动作明细、请求/响应字段、错误码见 [API 文档](./2026-12-22-position-protection-api.md)。状态效果摘要：

| 动作 | 合法前置 | 状态/字段效果 | outcome |
| --- | --- | --- | --- |
| `REARM` | 状态 ∈ `MANUAL_REVIEW/ALERT_ONLY/RETRY_EXHAUSTED`，否则 409 `PROTECTION_STATE_INVALID`；任务持仓 >0，否则 409 `POSITION_EMPTY`；无在途兜底平仓意图（`fallback_order_id` 对应意图非终态），否则 409 `FALLBACK_IN_FLIGHT`；任务无在途非保护平仓单，否则 409 `CLOSE_IN_FLIGHT`；存在 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿时须带 `acknowledgeUnknownLegs=true` 且 `reason` 非空，否则 409 `LEG_UNKNOWN_PENDING`（该动作不会出现在 `allowedActions` 中） | 确认未知腿（映射见下）后 → `ATTACHING`，`retry_count=0`，`next_retry_at=now`，清空 `cancel_requested_at/fallback_order_id/fallback_requested_at/last_error/last_detail`；执行器后续对缺失/已取消/已拒绝腿开新代次；人工确认后的旧腿保留审计、不重发 | `REARMED` |
| `FALLBACK_CLOSE` | 状态任意（终态 → `ALREADY_CLOSED`）；无持仓 → `NO_POSITION`；有在途非保护 `CLOSE` 订单时：存在覆盖剩余全部持仓的 eligible 在途单（覆盖判定见 §10.3 集合覆盖）→ `EXISTING_CLOSE`，否则若无任何 eligible 在途单 → 可重试冲突 `CLOSE_CANCEL_IN_FLIGHT`，否则 `PARTIAL_CLOSE_IN_FLIGHT`；无在途平仓单时锁前预检（RESTING/UNKNOWN 意图、`verifyClosePositions`、现价、`preflightOrder`）通过后建单 | 终态/无持仓：不改状态，动作行 `REJECTED`，事件 `fallback_already_closed`/`fallback_no_position`；`EXISTING_CLOSE`：保护 `FALLBACK_CLOSE`、回填 `fallback_order_id/fallback_requested_at/cancel_requested_at`（仅空时），动作 `APPLIED`，事件 `fallback_existing_close`；`CLOSE_SUBMITTED`：保护 `FALLBACK_CLOSE`、`fallback_order_id`（多行份额时绑第一张单）、`fallback_requested_at`、`cancel_requested_at`，动作 `APPLIED`，事件 `fallback_submitted`；七类可重试冲突 REST 409 且独立事务写 `REJECTED` 审计行（result `applied=false, retryable=true`）+ `manual_action_rejected`，不改状态/不建单/不写 `fallback_failed`；明确失败 → 保护 `MANUAL_REVIEW`（非终态）+ `last_error=FALLBACK_REJECTED` + 动作 `FAILED` + `fallback_failed`，REST 抛原始错误 | `ALREADY_CLOSED` / `NO_POSITION` / `EXISTING_CLOSE` / `CLOSE_SUBMITTED` |
| `ACCEPT_ALERT_ONLY` | 非终态且非 `FALLBACK_CLOSE`；终态 → 409 `PROTECTION_STATE_INVALID`；`FALLBACK_CLOSE` → 409 `FALLBACK_IN_FLIGHT` | `fallback_mode=ALERT_ONLY`；状态若 ∈ `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` → `ALERT_ONLY`，否则保持原状态（如 `ATTACHED` 继续保护） | `ALERT_ONLY_ACCEPTED` |
| `MARK_RESOLVED` | 任务持仓 >0 → 409 `POSITION_OPEN`；终态（`CLOSED`/`VOIDED`）且持仓 0 → `ALREADY_CLOSED`（动作 `APPLIED`，不改状态，事件 `manual_action_applied`）；走 `PENDING/OPEN/TRIGGERED/CANCEL_PENDING` 阻塞腿 → 409 `LEG_IN_FLIGHT`（不可人工确认）；存在 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿时须带 `acknowledgeUnknownLegs=true` 且 `reason` 非空，否则 409 `LEG_UNKNOWN_PENDING` | 确认未知腿（映射见下）后 → `CLOSED`，`closed_at=now`，`cancel_requested_at=now`，写 `closed` 事件（detail `manual=true`，ack 时含 `acknowledgeUnknownLegs/resolvedLegIds`） | `RESOLVED` / `ALREADY_CLOSED` |

**人工确认 UNKNOWN 类腿（`acknowledgeUnknownLegs=true`）**：

- 仅在 `REARM` 或 `MARK_RESOLVED` 且存在 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿时生效；`acknowledgeUnknownLegs=true` 而 `reason` 为空/空白 → 400 `VALIDATION_ERROR`（`acknowledgeUnknownLegs=true 时必须填写 reason`）；请求未带时默认 `false`。
- 映射：`SUBMITTING`/`UNKNOWN` → `REJECTED`（`error_code=MANUAL_CONFIRMED_NOT_CREATED`）；`CANCEL_UNKNOWN` → `CANCELLED`（`error_code=MANUAL_CONFIRMED_CANCELLED`，写 `cancelled_at`）。每腿写一条 `leg_manual_resolved` 事件（`detail` 含 `legId/legType/clientOrderId/before/after/actor/errorCode`，`leg_id` 指向该腿）；动作行 `result` 记 `acknowledgeUnknownLegs: true` 与 `resolvedLegIds`（成功动作事件 detail 同样记录）。
- 含义：人工已在交易所侧核对；执行器随后可开**新代次** `client_order_id`，旧腿保留审计、不重发。`LEG_IN_FLIGHT` 类在途腿不可通过该确认跳过。

拒绝/失败/可重试冲突审计：

- 业务拒绝（`PROTECTION_STATE_INVALID`/`POSITION_EMPTY`/`POSITION_OPEN`/`FALLBACK_IN_FLIGHT`/`CLOSE_IN_FLIGHT`/`LEG_IN_FLIGHT`/`LEG_UNKNOWN_PENDING`）写 `protection_actions(REJECTED)` 与 `manual_action_rejected` 事件（actor `user:<userPublicId>` 或 `SYSTEM`）。
- REST 的七类可重试冲突（`PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`）在独立事务写一条 `REJECTED` 动作行（`result` 含 `applied=false, retryable=true`）与 `manual_action_rejected` 事件（detail 含 `errorCode/messageZh/retryable=true`），不改保护状态、不建单、不写 `fallback_failed`，REST 返回 409 原错误；内部接口对应七类**零持久化**（返回 200 `applied=false, retryable=true`，Python 预插 PENDING 动作行保持 PENDING）。
- 兜底明确失败：动作 `FAILED`、事件 `fallback_failed`；非终态保护置 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`。内层平仓链路 `ApiException` 用 `FallbackCloseFailedException` 让外层事务整体回滚，再由门面在回滚后的独立事务调用 `recordFallbackFailure`（同锁序）落 `FAILED` 动作/事件与 `MANUAL_REVIEW`，避免 `UnexpectedRollbackException` 丢失审计。
- `NO_POSITION`/`ALREADY_CLOSED`：动作行 `REJECTED`（result `applied=false`）、保护状态不变、事件 `fallback_no_position`/`fallback_already_closed`；REST 仍返回 200。
- 成功：动作 `APPLIED`（写 `applied_at`）与对应事件（`manual_action_applied`/`alert_only_accepted`/`closed`/`fallback_submitted`/`fallback_existing_close`）。

## 7. 触发单适配与证据级别（R28-2）

实现位置：`runtime/python/tradepulse_runtime/execution_engine/deepcoin.py`（`build_trigger_order_payload`、`trigger_hit`、`classify_rejection`、`validate_trigger_client_order_id`、`place_trigger_order`、`cancel_trigger_order`、`list_trigger_pending`、`list_trigger_history`、`trigger_pending_page`、`trigger_history_page`）。

### 7.1 证据来源与级别

- 证据文件：`pir/2026-12-13-001-crypto-trade-lifecycle/iterations/028/evidence/r28-0-ccxt-trigger-order-source.txt`。
- 来源：CCXT `js/src/deepcoin.js`，提交 `e6fea73192069540770c977f4e4e883d51feda39`（2026-12-15），sha256 `777cfc44645a039537a8cc5ca455070a798c1ffddf191742854affafd52a8865`。
- **证据级别：CCXT 源码推断，不是 Deepcoin 官方文档确认，也未在真实环境验证。** 以下路径、字段、响应样例、触发语义均来自该源码与注释；**触发单创建字段集合为 CCXT 字段 + clOrdId（真实交易所是否接受未验证）**。真实交易所是否回显 `clOrdId`、触发后的普通单与成交查询语义、挂单分页 `index` 参数均未验证。文档中的请求/响应样例为替身与源码推断，不是真实回执。

### 7.2 路径与请求/响应契约

| 操作 | 方法与路径 | 请求 | 说明 |
| --- | --- | --- | --- |
| 创建触发单 | `POST /deepcoin/trade/trigger-order` | 见下 | 返回 `{code,msg,data:{ordId,clOrdId?,sCode,sMsg}}`；`code=="0"` 且 `sCode=="0"` 且 `ordId` 非空才视为受理 |
| 查询触发挂单 | `GET /deepcoin/trade/trigger-orders-pending` | `instId, instType=SWAP, index=<从1开始>, limit=100` | 分页直到页长 <100 或空页；超页数上限 `PAGINATION_INCOMPLETE`（读失败） |
| 查询触发历史 | `GET /deepcoin/trade/trigger-orders-history` | `instId, instType=SWAP, limit=100, after=<上一页最后 ordId>` | 按 `ordId` 倒序，`after` 游标；页去重、无进展/超页数 → `PAGINATION_INCOMPLETE` |
| 撤销触发单 | `POST /deepcoin/trade/cancel-trigger-order` | `{"instId": "...", "ordId": "..."}` | 返回 `{ordId,clOrdId?,sCode,sMsg}`；`code=="0"` 且 `sCode=="0"` 视为受理 |

创建请求体字段为 **CCXT 字段 + `clOrdId`**（由 `build_trigger_order_payload` 构造，不发送 `instType`/`triggerPxType`/`price`/`reduceOnly`；真实交易所是否接受 `clOrdId` 未验证）：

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

## 8. 执行器流程与两腿互斥/竞态（R28-3 / R29）

实现位置：`runtime/python/tradepulse_runtime/execution_engine/protection.py`（`run_protection_scan`、`_process_protection`、`_attach_missing_legs`、`_maybe_resize`、`_cancel_oversized_legs_in_review`、`_monitor_legs`、`_book_collected_fills`、`_cancel_leg`、`_resolve_*` 等）。`main.py` 在每个主循环按 `PROTECTION_SCAN_SEC` 节拍调用 `run_protection_scan(conn)`；单保护异常只记日志并回滚，不退出 worker。

### 8.1 扫描、轮转游标、开关与并发锁

- 扫描对象：`p.status NOT IN ('CLOSED','VOIDED')` 或仍存在活动腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/CANCEL_PENDING/UNKNOWN/CANCEL_UNKNOWN`）的保护，按 `id` 升序。
- **轮转游标**：模块级 `_protection_scan_cursor_id`（思路同 `real_execution._reconcile_cursor_id`）。每轮先取 `id > cursor` 的下一批（最多 `SCAN_LIMIT`），不足一批时从头部 `id <= cursor` 回绕补足；处理完把游标更新为最后处理的保护 id（时间预算提前停止时停在最后处理的 id），无保护时归零。避免时间预算下 id 靠后的保护被永久饿死。
- **时间预算**：处理下一个保护前检查 `time.monotonic() - started >= SCAN_TIME_BUDGET_SEC` 则停止本轮。
- **扫描开关**：`TRADEPULSE_PROTECTION_SCAN_ARMED` 默认 false；关闭时 `run_protection_scan` 直接返回 `{"skipped_scan_disabled": 1, ...}`，不访问数据库/交易所、不请求内部接口。开启后再检查 `real_execution.send_allowed()`；为 False 直接返回 `{"skipped_not_armed": 1, ...}`，不连交易所、不查询/修改保护/腿/事件、不请求 Java 内部接口。**保护开关打开不等于只观察**：保护挂单是真实订单，必须同时开启真实执行主开关才扫描；本轮不提供只观察模式（`test_run_protection_scan_gate_requires_scan_switch_and_real_send_allowed` 覆盖）。低层 `_submit_leg`/`_cancel_leg`/`_attach_missing_legs`/`_handle_zero_position`/`_attempt_cancel_triggered_residual` 也有 `send_allowed()` 写守卫（`writes_blocked`）。
- **会话级 advisory try-lock（F-47）**：`_process_protection` 开始时对 `hashtextextended('tradepulse:protection-scan:v1:<protectionId>', 0)` 取 `pg_try_advisory_lock`；拿不到本轮直接跳过并计数 `skipped_locked`，处理结束在 `finally` 释放。锁覆盖该保护的整个处理过程，跨其中的短事务保持；数据库门锁/行锁事务仍按 §13.2 在每次写时单独获取并提交。
- 单保护处理顺序（概括）：终态且持仓 >0（`CLOSED`/`VOIDED`）走 `_handle_terminal_protection`（先监控入账，再按结果重开 `MANUAL_REVIEW` 或保持/收敛）→ 扫描开始处理 `SUBMITTING`/`CANCEL_PENDING` 中断与 `UNKNOWN`/`CANCEL_UNKNOWN` 查证 → 读取该任务持仓 → 持仓 ≤0 走零持仓收敛 → 闩锁处理（有在途平仓单撤全部活腿等待；无在途平仓单自愈清除并写 `cancel_latch_cleared`）→ 再读持仓 → 解析规格并换算张数（`desired_contracts`）并持久化 `contracts/contract_value` → `PENDING→ATTACHING` → 监控现有腿（触发/外部撤/残余撤单/入账）→ `RETRY_EXHAUSTED` 处理 → `MANUAL_REVIEW`/`ALERT_ONLY` 撤销超大活腿 → `ATTACHED` 缺腿回 `ATTACHING` → resize/`RETRY_WAIT` 到点/挂腿 → `FALLBACK_CLOSE` 派发/监控 → 零持仓收敛或裸仓更新。

### 8.2 挂腿顺序与形态

- 持仓数量口径：`SELECT ... FROM positions WHERE trade_task_id = <protection.trade_task_id> AND instrument_id = <protection.instrument_id> AND quantity > 0`，求和（D3 仅本交易、本标的；不读其他任务/无归属持仓）。`desired_contracts = 持仓基础数量 / contract_value`，必须为正整数，否则 `MANUAL_REVIEW`（`QTY_NOT_INTEGRAL`）；持仓方向必须与保护 `direction` 一致，否则 `MANUAL_REVIEW`（`POSITION_DIRECTION_MISMATCH`）。`contract_value` 优先取保护已存值/入场意图 `spec_json.ctVal`，缺失时只读 `get_instruments` 补齐；仍缺 → `MANUAL_REVIEW(CONTRACT_VALUE_UNAVAILABLE)`。规格变化时持久化 `contracts/contract_value`。
- 必需腿：保护有非空 `stop_price` → `STOP_LOSS`；有非空 `take_profit_price` → `TAKE_PROFIT`。按 **先 STOP_LOSS 再 TAKE_PROFIT** 顺序循环；若某腿动作返回 `STOP`（如 `UNKNOWN`）则停止后续腿；若提交结果不是 `OPEN` 则停止后续腿。
- 每腿动作（`plan_leg_attachment`）：无腿或最新腿 `CANCELLED/REJECTED` → `CREATE_NEW`；最新腿 `PENDING` → `SUBMIT_PENDING`；最新腿 `OPEN` 且张数等于 `desired_contracts` → `SKIP_OPEN`；最新腿 `OPEN` 但张数不同 → `STOP`（由 resize 处理）；`UNKNOWN/CANCEL_UNKNOWN/SUBMITTING/TRIGGERED/FILLED` → `STOP`（绝不重发/换号新建）。
- **锁内去重（F-47）**：创建新代次前在锁定事务内检查该保护该腿类型是否已有任何非终态腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/UNKNOWN/CANCEL_PENDING/CANCEL_UNKNOWN`），存在则直接返回不创建；并重算 `max(attempt_no)`，若并发推进则 `attempt_no = max+1` 并重算 `client_order_id`。目标：同一保护同一时刻每腿至多 1 张活触发单、至多 1 条在途腿记录、`clOrdId` 不重复。
- 全部必需腿最新代次 `OPEN` 且张数相等 → 保护 `ATTACHED`，写 `attached`（detail 含 contracts 与各 OPEN 腿摘要），清空 `naked_*`/`last_error`/`last_detail`/`next_retry_at`。

### 8.3 部分成交/resize 与异常态超大活腿

- 入场部分成交后保护按当前任务持仓换算张数挂腿（测试：入场 2 张计划先成交 1 张 → 只挂 1 张的腿）。
- 后续入场成交导致持仓变化、已有 `OPEN` 腿张数与 `desired_contracts` 不一致：`_maybe_resize` 在保护状态 `ATTACHING/ATTACHED/RETRY_WAIT`、非（`cancel_requested_at` 非空且存在在途平仓单）、无 `TRIGGERED/FILLED` 腿时触发；写 `resize_started`（detail 含 `newContracts/oldContracts/legIds`），逐腿撤旧代次（`reason=RESIZE`）；若撤单 `CANCEL_UNKNOWN` → `MANUAL_REVIEW(RESIZE_CANCEL_UNKNOWN)`；撤单结果为 `TRIGGERED/OPEN/None` 或仍有未决腿 → 本轮停止；全部旧腿终态且无 `CANCEL_UNKNOWN/UNKNOWN/SUBMITTING/CANCEL_PENDING` 腿后置回 `ATTACHING`（`next_retry_at=NULL`），由挂腿流程创建新代次（新 `client_order_id`、`attempt_no+1`）并挂上新张数。
- **`MANUAL_REVIEW`/`ALERT_ONLY` 下只撤超大活腿（R29 返工 3）**：当 `desired_contracts` 已知且无闩锁时，`_cancel_oversized_legs_in_review` 对所有 `OPEN` 且 `contracts > 当前所需` 的腿按 `reason=OVERSIZED` 撤单；`leg_cancelled` 事件 detail 含 `legId/legContracts/desiredContracts`。不自动重挂/新建腿；`contracts <= 当前所需` 的腿不动。撤单结果未知 → 保护 `MANUAL_REVIEW`（`last_error=OVERSIZED_CANCEL_UNKNOWN`）并写 `leg_reconciled(outcome=oversized_cancel_unknown)`，不新建腿。
- **已知局限**：部分平仓在途期间（尤其是部分成交尚未触发下一轮扫描时）活腿仍是原数量，执行器在下一次扫描才 resize；触发单在交易所端的实际数量只能靠撤单重挂（新代次）调整，不能原地改单。
- **公开 `/orders` 平 REAL 持仓的入口限制**：`CreateOrderRequest` 无 `targetPositionId`/`tradeTaskId` 字段，`POST /api/v1/paper/orders` 只有在自动定位到的目标持仓方向为 LONG 且杠杆 = 1（或未解析到 REAL 任务、由 `realOrder` 标志补判前）时才不会触发 `PaperService.resolveOrderIntent` 的旧 LIVE 校验 `MODE_LIVE && !realOrder && (SHORT || leverage > 1)` → 400 `LIVE orders do not support shorting or leverage yet`。即做空或杠杆>1 的真实持仓无法经该公开入口直接平仓（仍可经 `/positions/{id}/close`、`disable+close` 或保护兜底路径）；是否放开旧 LIVE 校验待裁决。

### 8.4 触发发现、两腿互斥、残余撤单与超卖

- 监控腿范围：`status IN ('OPEN','TRIGGERED')`。对 `OPEN` 腿读取一次共享的挂单与历史快照（`_ExchangeReads`，读失败不改变状态）并逐腿判断：
  1. 挂单中存在匹配行 → 仍在挂，继续。
  2. 按 `ordId` 查成交（`list_fills`）有成交 → 标 `TRIGGERED`（source=fills）。
  3. 历史存在匹配行：`triggerTime==0` → 外部撤销（`CANCELLED_EXTERNALLY`）；否则标 `TRIGGERED`（source=history）。
  4. 查单 `get_order` 返回 `filled/partially_filled` → `TRIGGERED`；`canceled` → 外部撤销；读失败/未确认 → 保持 `OPEN` 不误判。
- 命中任一触发腿后（`triggered_ids` 非空）：
  1. **先撤另一腿**：其他腿若 `PENDING` → 本地取消（`SIBLING_TRIGGERED`，`neverSubmitted=true`，写 `leg_cancelled`+`sibling_cancelled`）；若 `OPEN` → `_cancel_leg(reason=SIBLING_TRIGGERED, sibling=True)`。若撤单被拒且复核发现另一腿也已触发 → 追加该腿到 `triggered_ids`（两腿都成交）并继续；若撤单结果未知 → 该腿落 `CANCEL_UNKNOWN`，不重复撤/不重下，按 UNKNOWN 证据口径或超期转 `MANUAL_REVIEW`。
  2. **再撤触发腿残余委托**：对每个已触发腿刷新成交列表（`_fetch_fills`）；若已知成交张数小于腿张数且已拿到成交快照，尝试撤销该触发腿自身残余委托（`cancel_order` 同 `ordId`，事件/状态由确认结果驱动）；成交查询失败/超时不撤残余，保持 `TRIGGERED` 待证据。确认残余撤销后刷新成交并按需 `_finalize_residual_cancelled`（腿 `CANCELLED`、`error_code=RESIDUAL_CANCELLED`，写 `leg_residual_cancelled`，detail 含 `legId/legType/ordId/outcome/reason/filledContracts/contracts`）。
  3. **再入账**：按腿 id 升序、逐笔成交调 `db.apply_protection_fill`；进入内核前先按 `tradeId` 检查 `fills` 去重（已存在计入 `fills_duplicate` 跳过），并按「剩余可平张数 = 当前任务持仓基础数量 / contract_value」计算 `bookable_fill_qty(fill_qty, remaining_contracts)`：
     - 若 `excess > 0`：**整笔不入账**（保持账本成交原子性），写 `oversell_detected` 事件（detail 含 `legId/tradeId/ordId/fillQty/positionRemaining/excess/bookable`）并置 `MANUAL_REVIEW/OVERSELL_DETECTED`，停止后续入账；
     - 否则调用 `db.apply_protection_fill`：`APPLIED` 累加；`DUPLICATE` 计入重复（`tradeId` 全局唯一去重）；`HELD` 且腿 `error_code` 为 `OVERCLOSE/POSITION_MISSING/OVERFILL` → `MANUAL_REVIEW/OVERSELL_DETECTED` + `oversell_detected` 事件（detail 含 `legId/tradeId/code/fillQty/positionRemaining/excess/detail`），停止后续入账；其他 `HELD`/冲突 → `MANUAL_REVIEW(FILL_BOOKING_FAILED/FILL_CONFLICT)` + `leg_reconciled` 事件。持仓不会为负。
- **两腿都成交（不超卖）**：两笔成交合计基础数量不超过该任务持仓时，两笔都如实入账，两腿各自 `filled_contracts`/`FILLED` 按其张数推进；保护保持 `TRIGGERED`，若持仓仍有剩余且无 `OPEN` 腿，下一轮裸仓检测会写 `naked_detected` 告警（残余无保护），等待后续成交/人工处理，绝不静默。合计超出持仓 → 后到的一笔触发上述 `oversell_detected`（或 `apply_protection_fill` 因 `OVERCLOSE` 返回 `HELD` 再按超卖记事件），保护转 `MANUAL_REVIEW(OVERSELL_DETECTED)`，不写入超量成交，不静默。
- **两腿互斥**：正常路径任一腿成交后另一腿被撤销（`CANCELLED` 或本地未提交取消）；撤单 `CANCEL_UNKNOWN` 不重下/不重复平仓，按证据口径或超期处理；`CANCEL_PENDING` 状态不会被重复请求（`_cancel_leg` 要求当前 `OPEN`）。

### 8.5 幂等、恢复与竞态

- 腿唯一键 `(protection_id, leg_type, attempt_no)` 与 `client_order_id` 唯一；`_attach_missing_legs` 在锁内确认该腿型无非终态腿并重算 `max(attempt_no)`，并发推进时 `attempt_no` 取更大值并重算 `client_order_id`；每个保护处理整体持有会话级 advisory try-lock，避免同保护并发扫描。
- 重复扫描：`OPEN` 腿被挂单匹配则跳过；`UNKNOWN` 腿不重发；自动兜底动作行按周期唯一：`idempotency_key='auto-fallback-<n>'`（`n` 为该保护已有 `actor=SYSTEM, action=FALLBACK_CLOSE` 行数 + 1），REARM 后再次耗尽产生新周期新键、可再次派发；同周期重复扫描/调用不产生第二张全平单（Java 侧按在途平仓单幂等与覆盖判断）；成交按 `(venue, venue_trade_id)` 全局唯一 + 腿状态/订单行事务保护。
- 执行器重启：状态全部持久化（腿/保护/动作/事件），`SUBMITTING` 超时转 `UNKNOWN`、`CANCEL_PENDING` 转 `CANCEL_UNKNOWN` 并在后续轮只读查证；不丢在途动作（`protection_actions` 持久化）。
- 与真实提交器/对账共存：保护腿无 `order_submit_intents`、订单行状态永不 `NEW`，不会被真实提交器认领，也不会被 `real_execution.reconcile_real_intents` 当作意图处理；兜底全平单与普通 REAL 平仓单共用真实提交/对账链路，受同账户/桶门约束（集成测试 `test_protection_coexists_with_reconcile_real_intents_repeatedly`）。
- 执行器内部 HTTP 调用（触发单创建/撤单/查询、调 Java 内部动作接口）均在持有门/行锁的数据库事务之外执行；每次外部写前先持久化 `SUBMITTING`/`CANCEL_PENDING` 并提交，收到结果后在新的锁事务中落库（两阶段）；崩溃窗口由 `SUBMITTING_STALE_SEC` 与 `CANCEL_UNKNOWN` 收敛，绝不重发。

### 8.6 跨语言契约测试（R29 F-54）

- 测试由 JUnit `ProtectionCrossLanguageContractTest` 与 pytest `test_protection_cross_language.py` 组成：JUnit 启动真实 Spring Boot（`RANDOM_PORT`）、显式 Testcontainers PostgreSQL 与替身 Deepcoin 服务子进程（`deepcoin_fake_server.py --control-api`）；pytest 在子进程内驱动真实 Python 执行引擎模块（含 `real_execution`/`protection`/`admission_api`），经真实 HTTP 调用真实内部接口并记录真实端口、状态码与响应体原文（不打印令牌或密钥）。
- 覆盖场景：全仓成功（`CLOSE_SUBMITTED`）、全仓在途复用（`EXISTING_CLOSE`）、部分在途可重试后成交/终态再派发、`NO_POSITION`、明确失败、内部接口不可达、令牌错误；JUnit 同时独立核对数据库终态与事件归属。
- 该测试只证明本地真实 Spring/PostgreSQL/替身环境下的跨语言契约；不访问真实交易所，不构成 AC-7 证据，AC-7 仍为 `UNVERIFIED`。

## 9. 成交入账字段与口径

实现位置：`runtime/python/tradepulse_runtime/execution_engine/db.py#apply_protection_fill` 与共用内核 `_book_perp_fill_locked`（与 `apply_perp_fill` 共用 `perp_ledger.parse_fill` / `compute_perp_fill`）。全部 Decimal（`NUMERIC(36,18)`），除法超过 18 位小数向下截断。

### 9.1 入账前置校验

- 腿必须存在且状态为 `TRIGGERED`（`FILLED` 再次入账返回 `HELD_CONFLICT`）；`order_id` 与 `venue_order_id` 必须存在；`tradeId` 非空且全局未入账（`fills(venue='DEEPCOIN', venue_trade_id)` 已存在 → `DUPLICATE`）；`ordId == leg.venue_order_id`；`clOrdId` 若存在必须等于腿 `client_order_id`（若响应缺失 `clOrdId`，内核前按腿的 `client_order_id` 规范化补齐）；`instId` 若存在必须与保护 `inst_id` 一致；`side/posSide` 必须等于平仓方向组合（LONG→`sell/long`；SHORT→`buy/short`）；`fillSz` 为正整数且不超过 `leg.contracts - leg.filled_contracts`，且 `base = fillSz × contract_value` 不超过本地持仓数量（否则 `OVERCLOSE`）；`fillPx > 0`；`fee >= 0`；`feeCcy == "USDT"`。任一校验失败：把 `error_code/last_error` 写回腿并返回 `HELD`（不写账本，事务回滚/提交按路径），由执行器转 `MANUAL_REVIEW`。执行器在调用本内核前还会以「当前任务剩余可平张数」预检成交数量：单笔成交超过可平张数时整笔不入账并写 `oversell_detected`（见 §8.4），本内核的 `OVERCLOSE` 校验为第二道防线。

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

无裸仓原因即保护完整。`_update_naked` 与清除逻辑：

- 保护终态、持仓 ≤0、或无裸仓原因 → 清除 `naked_since/last_naked_alert_at`（`_clear_naked`，不告警）；
- **闩锁不静默裸仓告警**：`cancel_requested_at` 非空不会抑制裸仓检测；只要持仓 >0 且仍有缺失/失效腿（例如在途平仓单未成交、保护腿已被 `CANCEL_REQUESTED` 撤掉），照常写 `naked_detected`/`naked_alert`；
- 首次发现裸仓：写 `naked_since=now`、`last_naked_alert_at=now`，事件 `naked_detected`（detail 含 `reasons, contracts, positionQuantity, status`）；
- 若已有 `naked_since`：每隔 `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC`（默认 300s，`now - last_alert >= alert_sec` 且 `now > last_alert`）写 `naked_alert`（detail 含 `reasons, contracts, positionQuantity, status, nakedSince`）；
- 无持仓不算裸仓；入场未成交/在途且无持仓时不挂腿也不告警；入场终态未成交（`NEVER_FILLED`）→ `VOIDED`；
- 零持仓但仍有阻塞腿（`PENDING/SUBMITTING/OPEN/TRIGGERED/CANCEL_PENDING/UNKNOWN/CANCEL_UNKNOWN`）时保护转 `MANUAL_REVIEW/LEGS_UNRESOLVED_ON_ZERO`，并由 `_emit_unresolved_on_zero_alert` 按 `NAKED_ALERT_SEC` 节流写 `naked_alert(reason=LEGS_UNRESOLVED_ON_ZERO, blockers, legIds)`。

### 10.2 自动重试与退避

- 触发重试的失败：可重试拒绝（`classify_rejection` 仅 31/36 为 true）、外部撤销腿（`CANCELLED_EXTERNALLY`）、resize/重挂过程中的可重试失败。不可重试拒绝（其它明确业务码）直接耗尽。
- `plan_retry`：`retry_count` 初始 0；若 `retryable && retry_count < max_retries` → `RETRY_WAIT`，`retry_count+1`，`next_retry_at = now + backoff[min(retry_count, len-1)]`（默认 `5,15,60s`，末值重复），写 `retry_scheduled`；否则 `RETRY_EXHAUSTED`（不递增），写 `retry_exhausted`。
- `max_retries=3` 表示首次尝试外最多再重试 3 次（总尝试 4 次）；第 3 次重试成功时停在 `ATTACHED`、`retry_count=3`、不进兜底（集成测试）。每次新代次 `attempt_no+1`、新 `client_order_id`，且仅对 `CANCELLED/REJECTED/缺失` 的旧腿开新代次；`UNKNOWN` 不重发（先只读查证，仍不明转 `MANUAL_REVIEW`）。
- `RETRY_WAIT` 到点（`next_retry_at <= now`）→ `ATTACHING`（`attach_started(retry=true)`）；`next_retry_at` 未到则本轮不挂腿。`ATTACHING/CANCELLED/REJECTED` 新代次逻辑见 §8.2。

### 10.3 重试耗尽与兜底

`_handle_retry_exhausted`（保护状态为 `RETRY_EXHAUSTED`）：

- `fallback_mode=ALERT_ONLY` → 保护 `ALERT_ONLY`，写 `alert_only_accepted(source=SYSTEM)`；不建兜底动作、不自动平仓，后续持续裸仓告警事件，仍可人工 `FALLBACK_CLOSE`/`REARM`/`ACCEPT_ALERT_ONLY`。
- `fallback_mode=FULL_CLOSE` 且 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 关闭 → 锁定事务内重查仍为 `RETRY_EXHAUSTED` 后保护转 `MANUAL_REVIEW`、`last_error=RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED`、`last_naked_alert_at=now`，写 `fallback_disabled`（detail `reason/switch/armed=false`）与 `naked_alert`（reason `RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED`）；不建动作、不自动平仓（「只观察不自动兜底」——这里的「只观察」指保护扫描仍在运行、继续告警，但不自动全平；不是指保护扫描开关可单独开启），需人工处置/`REARM`。
- `fallback_mode=FULL_CLOSE` 且自动兜底开关开启 → 先执行 `_prepare_legs_for_fallback`：撤全部活腿并确认终态（`PENDING` 本地取消、`OPEN` 撤单 reason=`FALLBACK_PREP`、`TRIGGERED` 撤残余委托、`UNKNOWN/CANCEL_UNKNOWN` 做超时检查）；准备期间保持 `RETRY_EXHAUSTED` 并继续裸仓告警；若 `UNKNOWN/CANCEL_UNKNOWN` 超过期限仍无法证实 → 转 `MANUAL_REVIEW/LEG_UNKNOWN_TIMEOUT`，本轮不派发。仅当状态仍为 `RETRY_EXHAUSTED` 且全部腿终态时，在锁定事务内重查状态与腿终态，统计已有 `actor=SYSTEM, action=FALLBACK_CLOSE` 行数 `n-1`，插入新动作行 `actor=SYSTEM, action=FALLBACK_CLOSE, idempotency_key=auto-fallback-<n>, status=PENDING, status_before=RETRY_EXHAUSTED, status_after=FALLBACK_CLOSE`，置保护 `FALLBACK_CLOSE`、`fallback_requested_at=COALESCE(..., now)`，写 `fallback_requested`（detail 含 `actionId/idempotencyKey/reason/actor`）。REARM 后再次耗尽会按已有 SYSTEM 行数产生新周期新键并可再次派发；同周期重复扫描不产生第二张全平单。
- Java 侧 `FALLBACK_CLOSE` 行为（REST `/actions` 与内部接口共用）：
  - 终态 → HTTP 200，`applied=false, code=ALREADY_CLOSED`；动作行 `REJECTED`（result `applied=false`），事件 `fallback_already_closed`，保护状态不变。
  - 无持仓 → HTTP 200，`applied=false, code=NO_POSITION`；动作行 `REJECTED`，事件 `fallback_no_position`，保护状态不变。
  - 存在本任务非保护在途 `CLOSE` 订单（`order_source <> 'PROTECTION'`、`position_effect=CLOSE`、`status=NEW` 或意图非终态）：eligible 集合为排除意图 `CANCEL_PENDING`/`CANCEL_SENDING` 与平台订单已 `FILLED/CANCELLED/CANCELED/REJECTED/EXPIRED`（而意图未终态）后的在途单（`findEligibleInFlightCloseOrders`）；若 eligible 单未成交数量（`quantity − filledContracts × contractValue`，下限 0）**合计** `>= 任务当前该标的真实持仓合计` → `EXISTING_CLOSE`：保护置 `FALLBACK_CLOSE`、回填 `fallback_order_id`（**id 最小的第一张单**）/`fallback_requested_at/cancel_requested_at`（仅原值为空时），动作 `APPLIED`，事件 `fallback_existing_close`，`applied=true, code=EXISTING_CLOSE`，`orderPublicId` 为复用单；无覆盖单且存在 eligible 在途单 → 可重试冲突 `PARTIAL_CLOSE_IN_FLIGHT`；无覆盖单且不存在任何 eligible 在途单（全部处于撤单流程或平台已终态）→ 可重试冲突 `CLOSE_CANCEL_IN_FLIGHT`（R30 F-73/F-78）。七类可重试冲突均 REST 409 + 独立审计行、内部接口 200 `applied=false, retryable=true` 零持久化，不改状态、不建单、不写 `fallback_failed`。覆盖不足的在途单到达终态后再次调用 → 为剩余持仓新建一张全平单；重复调用命中覆盖在途单 → `EXISTING_CLOSE`，不建第二张。
  - 无在途平仓单：锁前只读预检 `prepareIfNeeded`（`Resting/Unknown` 意图 → `RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`；`verifyClosePositions` → `VENUE_POSITION_MISMATCH`；现价缺失 → `MARK_PRICE_UNAVAILABLE`；准入/预检 → `REAL_ADMISSION_FAILED: <检查项>`），锁内校验快照一致（不一致 `POSITION_CHANGED`）及门键（`BUCKET_CHANGED`）。七类 `PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED` 为可重试冲突；`MARK_PRICE_UNAVAILABLE`（400）、`REAL_ADMISSION_FAILED: <检查项>`（422）、`ACCOUNT_OR_USER_MISSING`（409）及内层链路异常为明确失败：动作 `FAILED`、保护 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`、事件 `fallback_failed`，不建单；内层 `ApiException` 经 `FallbackCloseFailedException` 回滚后由 `recordFallbackFailure` 独立事务落审计。
  - 成功新建全平：`PaperPositionService#closePositionShareWithPreflight` 逐任务持仓份额创建市价 `CLOSE` 订单 + `PENDING` 意图（同一门/同一事务；`trade_task_id=task.id`、份额 `allocation_id`）；多行持仓时每行仍各生成一张单，`fallback_order_id` 绑定第一张单（`firstOrderId`）；保护置 `FALLBACK_CLOSE`、`fallback_requested_at/cancel_requested_at`（仅空时），动作 `APPLIED`，事件 `fallback_submitted`，`applied=true, code=CLOSE_SUBMITTED`，`orderPublicId` 为首个订单；由既有真实提交器发单、对账入账、持仓归零。
- `_dispatch_fallback_action`（保护为 `FALLBACK_CLOSE`）：读取该保护最新 `actor=SYSTEM, action=FALLBACK_CLOSE` 动作行；仅 `PENDING` 时处理；按 `result.nextRetryAt` 退避；调用 Java `POST /internal/v1/execution/protections/actions`（`action=FALLBACK_CLOSE`, `idempotencyKey=<auto-fallback-n>`, `X-Internal-Token`）。处理矩阵：
  - 不可用（网络/超时/5xx/408/425/429）或 200 `applied=false, retryable=true`：动作保持 `PENDING`（按 `Retry-After` 或退避更新 `result.nextRetryAt` 与 `consecutiveConflicts`）；冲突型码（`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`）连续计数达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT`（默认 10）时升级：动作 `FAILED`（`error_code=RETRYABLE_CONFLICT_LIMIT`，保留最后码与 attempts，不写 `applied_at`）、保护 `MANUAL_REVIEW`（`last_error=FALLBACK_RETRY_LIMIT`），写 `fallback_retry_exhausted` 与 `naked_alert(reason=FALLBACK_RETRY_LIMIT)`，此后不再派发；等待型码（`PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`）清零连续计数且不计入阈值；其它不可用/未知码保持计数不变；写 `fallback_retry_scheduled`（按首次、`code`/不可用原因变化、或距上一条超过 `NAKED_ALERT_SEC` 节流）；保护保持 `FALLBACK_CLOSE`；**Python 不创建任何 orders/intents**。
  - 异常分类（R30 F-81/F-85）：HTTP `408/425/429` 与 `5xx` 按 `unavailable` 处理（解析 `Retry-After`，超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` 上限时按永久失败）；传输类异常（超时、连接拒绝/重置/中断、DNS、远端协议错误）按可重试 `unavailable`；配置类错误（`InvalidURL`/`UnsupportedProtocol`/TLS 证书错误/非法 scheme）→ 永久失败（`code=CONFIG_ERROR`）；诊断格式 `TRANSPORT_<类别>: <异常类名>: <脱敏摘要>`（如 `TRANSPORT_CONNECTERROR: ConnectError: ...`），脱敏令牌/URL 凭据/DSN 口令。
  - `applied=true`：动作 `APPLIED` 并写 `applied_at`；按返回 `orderPublicId` 解析本地订单 id 回填 `fallback_order_id`；写 `fallback_dispatch_outcome`（detail 含 `applied:true, code, orderPublicId, ordersId, statusBefore/After`）。
  - `NO_POSITION`/`ALREADY_CLOSED`（200 `applied=false, retryable=false`）：不记 `APPLIED`、不发 `fallback_filled`；Python 动作行置 `REJECTED`（若仍为 PENDING），写 `fallback_dispatch_outcome{applied:false, code, localPosition}`；本地持仓 ≤0 → 走正常零持仓收敛；本地持仓 >0 且保护非终态 → `MANUAL_REVIEW / POSITION_VIEW_MISMATCH`。
  - 永久失败（HTTP 4xx、非 200 且非 5xx 的状态如 3xx/204、200 但非 JSON 或缺布尔 `applied`/`retryable`、未配置 `TRADEPULSE_INTERNAL_TOKEN`）：动作 `FAILED`（不写 `applied_at`），保护 `MANUAL_REVIEW / FALLBACK_REJECTED`，写 `fallback_dispatch_failed` + `naked_alert`（reason `FALLBACK_DISPATCH_FAILED`），不再重试。
  - 200 `applied=false, retryable=false` 的明确失败合约响应（Java 已持久化 `FAILED` + `MANUAL_REVIEW`）：Python 幂等确保动作 `FAILED`、保护 `MANUAL_REVIEW / FALLBACK_REJECTED`，只写 `fallback_dispatch_outcome{applied:false, code, statusBefore/After}`（不重复写 `fallback_dispatch_failed`/`naked_alert`）。
- 兜底在途监控（`_monitor_fallback`）：按 `fallback_order_id`（缺失时尝试从最新 APPLIED 动作 result 解析）查对应意图：
  - `REJECTED`/`CANCELED` → 保护 `MANUAL_REVIEW`（`FALLBACK_REJECTED`），写 `fallback_close_failed`（detail 含 `code/intentId/intentState/fallbackOrderId` 等），不再自动重下；
  - `UNKNOWN`/`BOOKING_HELD`/`MANUAL_REVIEW` → 保护 `MANUAL_REVIEW`（`FALLBACK_UNKNOWN`），写 `fallback_unknown`；
  - 超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC`（默认 120s，自 `fallback_requested_at/updated_at/created_at`）→ 按 `NAKED_ALERT_SEC` 节流写 `naked_alert(reason=FALLBACK_TIMEOUT, fallbackOrderId, intentState, elapsedSec, timeoutSec)`，保持 `FALLBACK_CLOSE`，不重复调用动作/不重复下单；**兜底重试仅有告警，不会自动升级为终态**。
  - `fallback_dispatch_outcome` 只描述对 Java 的那次调用；兜底单后续失败/未知/超时由上述独立事件记录，同一动作不会出现 `applied` 由 true 反转为 false。
- 兜底平仓成交入账（既有 `apply_perp_fill`）使该任务持仓归零 → 下一轮 `_handle_zero_position` 对 `FALLBACK_CLOSE` 先检查**当前周期**兜底单是否确有成交入账（意图终态 `FILLED` 且 `filled_contracts > 0`）：有则写一次 `fallback_filled`（detail 含 fallbackOrderId/intentId/intentState/filledContracts、positionQuantity=0），然后仅在全部腿终态时转 `CLOSED`（`closed`，detail `positionClosedBy=FALLBACK_FILLED`）；若兜底路径未产生真实成交（如 `NO_POSITION`/`ALREADY_CLOSED`/外部平仓归零），只写通用 `closed`（detail `positionClosedBy=OTHER`），不发 `fallback_filled`。当前周期 = `id` 大于最近一条 `APPLIED` `REARM` 动作（无则全部）的动作，且要求保护行 `fallback_requested_at` 非空、动作 `created_at >= fallback_requested_at`；不满足视为无当前周期证据（不回填旧 `fallback_order_id`，见 `_current_cycle_applied_fallback_actions` / `_resolve_fallback_order_id`）。
- **零持仓 + 在途兜底单（R30 F-68/F-71）**：持仓已归零且无阻塞腿，但当前周期 `APPLIED` 兜底动作绑定的订单/意图仍在途（非 `FILLED/CANCELED/REJECTED`，或订单/意图缺失）：不得 `CLOSED`、不得发 `fallback_filled`，保持 `FALLBACK_CLOSE`，按 `NAKED_ALERT_SEC` 节流写 `naked_alert(reason=FALLBACK_IN_FLIGHT_ON_ZERO, actionId, fallbackOrderId, intentState)`（首次必写）；后续若意图变 `CANCELED/REJECTED` → `_monitor_fallback` 转 `MANUAL_REVIEW/FALLBACK_REJECTED`；若意图在持仓归零后变 `FILLED` 且 `filled_contracts > 0` → `MANUAL_REVIEW/FALLBACK_FILLED_ON_ZERO` + 事件 `fallback_filled_on_zero` + 强制 `naked_alert(reason=FALLBACK_FILLED_ON_ZERO)`（绝不发 `fallback_filled`，需该动作曾被观测到零持仓才走此分支）。
- 持仓经其它路径归零而自动兜底动作仍为 `PENDING`（如等待重试期间用户自行全平，或止盈腿成交）→ `_handle_zero_position` 在确认零持仓且无未收敛腿后、转 `CLOSED` 之前，调用 `_cancel_pending_fallback_action_on_zero` 本地终结最新一条 `SYSTEM/FALLBACK_CLOSE` 动作（不调用 Java）：`status=REJECTED`、`error_code=POSITION_ZERO`、`result` 合并 `applied=false, code=POSITION_ZERO, cancelledAt`（保留原 `attempts/nextRetryAt` 等键，不写 `applied_at`），写 `fallback_close_cancelled`（detail 含 actionId/idempotencyKey/reason）；`APPLIED/FAILED/REJECTED` 行不改写、不写该事件。
- 兜底目的严格 D3：只平 `trade_task_id = 该保护任务` 的份额；同账户/同标的其他任务或无归属持仓不被触碰（Java/Python 集成测试覆盖）。但既有 `verifyClosePositions` 要求交易所该合约总持仓与本任务本地持仓完全一致；若同账户同合约同时存在其他任务持仓（合并持仓），兜底预检会以 `VENUE_POSITION_MISMATCH` 失败并转 `MANUAL_REVIEW`，不会错误平掉合并持仓——这是已知限制（见 §16）。

### 10.4 仅告警（ALERT_ONLY）

- 保护级 `fallback_mode=ALERT_ONLY`（登记默认配置或人工 `ACCEPT_ALERT_ONLY`）时：`RETRY_EXHAUSTED` 自动转 `ALERT_ONLY`（`alert_only_accepted(source=SYSTEM)`），不自动全平；`_process_protection` 不挂新腿/resize，但继续监控活动腿、裸仓检测与告警（`naked_detected`/`naked_alert` 每 `NAKED_ALERT_SEC`），并在 `desired_contracts` 已知时只撤超大活腿（§8.3）；人工 `ACCEPT_ALERT_ONLY` 在非终态且非 `FALLBACK_CLOSE` 都可调用，状态在 `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` 时转 `ALERT_ONLY`，其它状态（如 `ATTACHED`）保持原状态仅改 `fallback_mode`；`FALLBACK_CLOSE` 期间拒绝（409 `FALLBACK_IN_FLIGHT`）。
- `ALERT_ONLY` 下仍可人工 `FALLBACK_CLOSE`（走既有全平链路）或 `REARM`（→`ATTACHING`，重挂新代次）。

### 10.5 人工处置

REST 与内部接口的字段/状态码见 [API 文档](./2026-12-22-position-protection-api.md)。语义补充：

- REST 动作鉴权：`AuthUserPrincipal` + `TradeTaskQueryService.requireOwned`（未登录 401；任务非本人/不存在 404）；保护必须属于该任务否则 404；请求体缺省/未知动作/`reason>500` → 400 `VALIDATION_ERROR`；`acknowledgeUnknownLegs=true` 而 `reason` 空/空白 → 400 `VALIDATION_ERROR`。
- `allowedActions`（GET）与 POST 共用 `PositionProtectionRules`，GET 只覆盖静态前置：`REARM` 要求状态 ∈ `{MANUAL_REVIEW, ALERT_ONLY, RETRY_EXHAUSTED}`、持仓 >0、无在途非保护平仓单、无在途兜底、**且无 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿**（R30 F-74：有未知类腿时不下发，POST 无确认 409、带确认+reason 成功）；`FALLBACK_CLOSE` 要求非终态、持仓 >0，且「有在途平仓单时至少一张 eligible 单覆盖剩余全部持仓（集合合计）」或「无在途平仓单时无 RESTING/UNKNOWN 意图」（覆盖剩余全部持仓的在途平仓单仍列出，POST 返回 `EXISTING_CLOSE`）；`ACCEPT_ALERT_ONLY` 要求非终态且非 `FALLBACK_CLOSE`；`MARK_RESOLVED` 要求非终态、持仓 =0、无 `PENDING/OPEN/TRIGGERED/CANCEL_PENDING` 腿、**且无未知类腿**。`ProtectionView.requiresUnknownLegAcknowledgement`（布尔）在存在 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿时为 `true`，提示前端需带 `acknowledgeUnknownLegs=true` + `reason` 才可 POST。`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`MARK_PRICE_UNAVAILABLE`/`REAL_ADMISSION_FAILED` 等属运行时前置，由 POST 返回。
- `REARM`：状态/持仓/兜底/平仓单/未知腿校验见 §6.4；成功 → `ATTACHING`、`retry_count=0`、`next_retry_at=now`、清空 `cancel_requested_at/fallback_order_id/fallback_requested_at/last_error/last_detail`，写 `manual_action_applied`（outcome `REARMED`，detail 含 ack 信息若有）。带 `acknowledgeUnknownLegs` 时先按 §6.4 映射旧 UNKNOWN 类腿并写 `leg_manual_resolved`；未确认的旧腿仍先只读查证，不能重发/换号。
- `FALLBACK_CLOSE`：见 §10.3/API 文档。锁前只读预检（在途意图、`verifyClosePositions`、现价/preflight）在 `PositionProtectionService#prepareIfNeeded` 完成，HTTP 不进锁；锁内按最新状态重判。终态 → 200 `ALREADY_CLOSED`（不改状态，动作 `REJECTED`，事件 `fallback_already_closed`）；无持仓 → 200 `NO_POSITION`（不改状态，动作 `REJECTED`，事件 `fallback_no_position`）；覆盖剩余全部持仓的 eligible 在途非保护 `CLOSE` 订单 → 200 `EXISTING_CLOSE`（动作 `APPLIED`，事件 `fallback_existing_close`）；有在途但覆盖不足 → 409 `PARTIAL_CLOSE_IN_FLIGHT`；有在途但全部为撤单中/平台已终态 → 409 `CLOSE_CANCEL_IN_FLIGHT`（可重试冲突，REST 落审计行，内部零持久化）；七类可重试冲突 REST 409 且独立事务记 `REJECTED` 动作行（result `applied=false, retryable=true`）与 `manual_action_rejected` 事件，不改状态/不建单/不写 `fallback_failed`；明确失败 → 保护 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`、动作 `FAILED`、`fallback_failed`，REST 返回原错误（如 400 `MARK_PRICE_UNAVAILABLE`、422 `REAL_ADMISSION_FAILED: <code>`、409 `ACCOUNT_OR_USER_MISSING`、内层链路异常）；成功 → `CLOSE_SUBMITTED`（`fallback_order_id` 绑第一张单、`fallback_requested_at`、`cancel_requested_at`）。
- `MARK_RESOLVED`：持仓 >0 → 409 `POSITION_OPEN`；终态且持仓 0 → 200 `ALREADY_CLOSED`（动作 `APPLIED`，不改状态，事件 `manual_action_applied`）；阻塞腿 `PENDING/OPEN/TRIGGERED/CANCEL_PENDING` → 409 `LEG_IN_FLIGHT`（不可人工确认）；UNKNOWN 类腿未确认 → 409 `LEG_UNKNOWN_PENDING`；确认后 → `CLOSED`、`closed_at=now`、`cancel_requested_at=now`、`closed(manual=true)` 事件（ack 时 detail 含 `acknowledgeUnknownLegs/resolvedLegIds`）。用于 `MANUAL_REVIEW` 下持仓归零后的确认关闭，也允许非终态且持仓为 0 时手动收敛。
- 每次动作（成功/业务拒绝/可重试冲突/失败）均持久化 `protection_actions` 行与 `protection_events`（actor `user:<userPublicId>` 或 `SYSTEM`）；唯一例外是内部接口的七类可重试冲突（零持久化）。

### 10.6 审计事件归属（双方词表）

以 Java `ProtectionEvent` 常量与 Python `protection.py` 模块头/实现为准；`actor` 为 `SYSTEM` 或 `user:<userPublicId>`，`reason` 存原因/错误码（≤500），`detail` 为 JSONB。REST 只读视图返回最近 20 条事件（按 id 倒序）。

| 归属 | 事件 |
| --- | --- |
| 仅 Java | `registered`、`fallback_submitted`、`fallback_existing_close`、`fallback_failed`、`fallback_no_position`、`fallback_already_closed`、`leg_manual_resolved`、`manual_action_applied`、`manual_action_rejected`（`manual_action_failed` 为常量预留，当前未使用） |
| Java 与 Python 均写 | `closed`（Java：人工 `MARK_RESOLVED`，detail `manual=true`；Python：正常/兜底归零且腿终态）；`alert_only_accepted`（Java：人工 `ACCEPT_ALERT_ONLY`；Python：`RETRY_EXHAUSTED` 且 `fallback_mode=ALERT_ONLY` 的系统迁移，detail `source=SYSTEM`） |
| 仅 Python | `attach_started`、`attached`、`leg_created`、`leg_submitted`、`leg_accepted`、`leg_rejected`、`leg_unknown`、`leg_triggered`、`leg_reconciled`、`leg_cancel_requested`、`leg_cancelled`、`leg_cancelled_externally`、`leg_cancel_unknown`、`leg_residual_cancelled`、`sibling_cancelled`、`fill_booked`、`voided`、`retry_scheduled`、`retry_exhausted`、`naked_detected`、`naked_alert`、`fallback_requested`、`fallback_dispatch_outcome`、`fallback_retry_scheduled`、`fallback_retry_exhausted`、`fallback_dispatch_failed`、`fallback_close_failed`、`fallback_close_cancelled`、`fallback_unknown`、`fallback_filled`、`fallback_filled_on_zero`、`fallback_disabled`、`cancel_latch_cleared`、`resize_started`、`oversell_detected`、`manual_review_skipped_state_changed` |

说明：`fallback_submitted`/`fallback_existing_close`/`fallback_failed`/`fallback_no_position`/`fallback_already_closed` 只由 Java 写；Python 记录兜底调用结果用 `fallback_dispatch_outcome`，重试退避用 `fallback_retry_scheduled`，冲突型重试上限用 `fallback_retry_exhausted`，永久失败用 `fallback_dispatch_failed`，监控意图失败/未知用 `fallback_close_failed`/`fallback_unknown`。`fill_booked` 由 `db.apply_protection_fill` 写入。`alert_only_accepted` 在系统自动转 `ALERT_ONLY` 时由 Python 写、人工动作时由 Java 写（两者按 `detail.source`/动作来源区分）。`manual_review_skipped_state_changed` 由 `_set_manual_review` 在并发状态变更或终态守卫跳过时按 `(observedStatus, freshStatus, error)` 节流写入。

## 11. REST 契约摘要

完整字段表、示例、错误码与 curl 见 [保护 API 文档](./2026-12-22-position-protection-api.md)。摘要：

- `GET /api/v1/trade-tasks/{taskPublicId}/protections`：登录用户、本人任务；返回 `{items: [ProtectionView]}`（按保护 id 倒序）。只读，无外部写。`allowedActions` 只按 §10.5 的静态前置计算，与 POST 共用 `PositionProtectionRules`。
- `POST /api/v1/trade-tasks/{taskPublicId}/protections/{protectionPublicId}/actions`：body `{"action": "REARM|FALLBACK_CLOSE|ACCEPT_ALERT_ONLY|MARK_RESOLVED", "reason": "...", "acknowledgeUnknownLegs": false}`（`acknowledgeUnknownLegs` 可省，默认 false；为 true 时 `reason` 必填）；返回 `200 {action, outcome, statusBefore, statusAfter, orderPublicId, protection}`；`NO_POSITION`/`ALREADY_CLOSED` 也返回 200（但动作行 `REJECTED`、保护状态不变）；业务/校验/鉴权/可重试冲突错误按统一错误信封返回。
- 只读视图字段（camelCase）：`publicId,status,fallbackMode,entryOrderPublicId,instrumentId,instId,direction,entryPrice,stopPrice,takeProfitPrice,plannedQuantity,positionQuantity,contracts,leverage,retryCount,maxRetries,nextRetryAt,nakedSince,lastNakedAlertAt,cancelRequestedAt,fallbackOrderPublicId,fallbackRequestedAt,lastError,lastDetail,allowedActions,requiresUnknownLegAcknowledgement,createdAt,updatedAt,closedAt,legs,events`；金额/数量为去尾零十进制字符串，时间为 ISO-8601。`legs` 为 `LegView`（不含手续费/已实现盈亏/原始回执）；`events` 为最近 20 条 `EventView`。

## 12. 内部接口契约

`POST /internal/v1/execution/protections/actions`（`InternalProtectionController`，`SecurityConfig` permitAll，由控制器校验令牌）：

- 头：`X-Internal-Token`。`tradepulse.internal-token` 未配置/空白 → 404 `NOT_FOUND`（`messageZh=内部保护接口未启用`）；头缺失/空白/不匹配（常量时间比较）→ 401 `UNAUTHORIZED`（`messageZh=内部令牌缺失或不匹配`）。
- 请求体：`{protectionPublicId, action, reason, idempotencyKey}`；`action` 仅支持 `FALLBACK_CLOSE`；`protectionPublicId` 与 `idempotencyKey` 必填，`idempotencyKey` 长度 ≤80；`reason` ≤500；否则 400 `VALIDATION_ERROR`（消息如 `protectionPublicId 不能为空`、`action 仅支持 FALLBACK_CLOSE`、`idempotencyKey 不能为空`、`idempotencyKey 长度不能超过 80`、`reason 长度不能超过 500`）。`protectionPublicId` 非合法 UUID、保护不存在、或保护所属任务不存在 → 404 `NOT_FOUND`（`保护不存在`）。
- 响应 200：`{applied, code, retryable, statusBefore, statusAfter, orderPublicId}`（`InternalProtectionActionResponse`）。结果矩阵：

| 场景 | `applied` | `retryable` | `code` | Java 持久化 | Python 处理 |
| --- | --- | --- | --- | --- | --- |
| 新建全平成功 | `true` | `false` | `CLOSE_SUBMITTED` | 动作 `APPLIED`，保护 `FALLBACK_CLOSE`，`fallback_order_id/fallback_requested_at/cancel_requested_at`，事件 `fallback_submitted` | 动作 `APPLIED` + `applied_at`，回填 `fallback_order_id`，`fallback_dispatch_outcome{applied:true}` |
| 复用覆盖全部持仓的在途平仓单 | `true` | `false` | `EXISTING_CLOSE` | 动作 `APPLIED`，保护 `FALLBACK_CLOSE`，回填 `fallback_order_id`，事件 `fallback_existing_close` | 同 `applied=true` 处理（动作 APPLIED + 回填 + `fallback_dispatch_outcome{applied:true}`） |
| 无持仓 | `false` | `false` | `NO_POSITION` | 动作 `REJECTED`（result `applied=false`），保护状态不变，事件 `fallback_no_position` | 动作保持/同步 `REJECTED`，不记 APPLIED、不发 `fallback_filled`；`fallback_dispatch_outcome{applied:false}`；本地持仓 ≤0 归零收敛，>0 → `MANUAL_REVIEW/POSITION_VIEW_MISMATCH` |
| 已终态 | `false` | `false` | `ALREADY_CLOSED` | 动作 `REJECTED`，保护状态不变，事件 `fallback_already_closed` | 同上（不记 APPLIED、不发 `fallback_filled`） |
| 七类可重试冲突（`PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`） | `false` | `true` | 冲突码 | **零持久化**（不改动作/保护、不写事件、不建单、不写 `fallback_failed`） | 动作保持 `PENDING`，按退避（或 `Retry-After`）重试并更新 `result.attempts/nextRetryAt/consecutiveConflicts`，写节流 `fallback_retry_scheduled`；冲突型连续达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT` → `FAILED`/`MANUAL_REVIEW/FALLBACK_RETRY_LIMIT` + `fallback_retry_exhausted` + `naked_alert` |
| 明确失败（`MARK_PRICE_UNAVAILABLE`、`REAL_ADMISSION_FAILED: <检查项>`、`ACCOUNT_OR_USER_MISSING`、内层链路异常等） | `false` | `false` | 失败码（冒号前前缀） | 动作 `FAILED`，保护 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`，事件 `fallback_failed` | 幂等确保动作 `FAILED` + 保护 `MANUAL_REVIEW/FALLBACK_REJECTED`，写 `fallback_dispatch_outcome{applied:false}` |
| 同 `(protection, FALLBACK_CLOSE, idempotencyKey)` 已有 `APPLIED` 行 | 按持久化 result（正常为 `true`） | `false` | 持久化 `code` | 不重复写动作/事件、不建单 | 按 `applied=true` 处理（同 key 回放） |

- 非 200 响应：400 参数校验失败、401 令牌缺失/错误、404 令牌未配置/保护不存在/非法 UUID、409 `TASK_CHANGED`（任务已变化/删除）与 500 未预期异常，均按统一错误信封返回。`BUCKET_CHANGED` 在动作执行器内被转换为可重试冲突（HTTP 200 `applied=false, retryable=true`），不是 409。常规业务结果以 200 响应体表达。
- 幂等：`(protection_id, action, idempotencyKey)` 唯一。入口快速路径与锁内二次检查：若已有 `APPLIED` 行，直接按持久化 `result` 返回（`retryable` 恒为 `false`，不建单、不重复事件）；`PENDING` 行（Python 预插）被执行并复用同一行更新为 `APPLIED`/`FAILED`/`REJECTED`；已有 `FAILED`/`REJECTED` 行不快速回放，但 `recordAction` 按同 key 复用同一行更新，不会产生多行；同 key 重试不会产生第二张平仓单。自动兜底使用周期键 `auto-fallback-<n>`。REST 人工动作无 `idempotencyKey`（NULL），每次调用记录一行动作，业务幂等由 `FALLBACK_CLOSE` 的在途单/终态判断保证。
- Python 客户端 `admission_api.request_protection_action`：读取 `TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_RISK_API_TIMEOUT_SEC`、`TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC`；`applied`/`retryable` 必须为布尔，缺任一即视为 200 响应体不合约。分类（R30 F-81/F-85）：HTTP `408/425/429` 与 `5xx`、网络错误/超时/连接中断等传输类异常 → `unavailable`（保持 `PENDING` 退避，解析 `Retry-After`，若超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` 上限则改判永久失败）；配置类异常（非法 URL/scheme、证书错误）→ `permanent_failure`（`code=CONFIG_ERROR`）；HTTP 4xx（408/425/429 除外）、其它非 200 非 5xx 状态（如 3xx/204）、200 非 JSON 或缺布尔字段、未配置令牌（`NOT_CONFIGURED`）→ `permanent_failure`（动作 `FAILED`、`MANUAL_REVIEW/FALLBACK_REJECTED`、`fallback_dispatch_failed` + `naked_alert`，不再重试）；200 且 `applied`/`retryable` 均为布尔 → `is_contract_response`，按上表矩阵处理。异常诊断格式 `TRANSPORT_<类别>: <异常类名>: <脱敏摘要>`（配置类 `CONFIG_*`），不含令牌/URL 凭据/DSN 口令。

## 13. 锁序与并发

### 13.1 Java（动作/兜底）

`PositionProtectionService` 门面 → `PositionProtectionActionExecutor`（`@Transactional`）：

1. 解析该任务的 `resolveDisableOrDeleteKeys` 桶键集（含任务意图/持仓显式 allocation 与任务身份回退键）；
2. **`bucketGate.lockAll(keys)`**：账户门（accountId 升序）→ 桶门（`(accountId, strategyId)` 升序），事务级 advisory 锁，临时 `lock_timeout='3s'` 后恢复，持门到事务提交/回滚；
3. flush/clear 后重新读取任务；**`tradeTaskLock.lock(task)`**（`SELECT ... FOR NO KEY UPDATE` + refresh）；校验门键集合未被扩大：`BUCKET_CHANGED` 转为可重试冲突（REST 由门面在独立事务写审计行后 409；内部接口返回 200 `applied=false, retryable=true` 零持久化），`TASK_CHANGED` 以 409 错误信封返回；
4. **保护行 `FOR UPDATE`**（`findByIdForUpdate`）；保护不存在/不属于任务 → 404；执行动作并写动作行/事件；
5. 锁内幂等复查（内部 key 已 `APPLIED` 直接 replay）；内部 `FALLBACK_CLOSE` 通过 `PaperPositionService#closePositionShareWithPreflight` 在**同一门与同一事务**内创建平仓单 + `PENDING` 意图（复用既有写入门内建单逻辑）。
6. 交易所在内的只读预检（在途平仓单与覆盖判断、`taskPositions`、`prepareClosePreflight`：在途意图校验、`verifyClosePositions`、现价、`preflightOrder`）全部在 `prepareIfNeeded` 中、进锁前完成，录制为 `ClosePreflightPrep` 快照；锁内只校验快照与最新持仓一致（不一致 `POSITION_CHANGED`，可重试冲突），**锁内不发 HTTP**。预检明确失败（不可重试）也在锁内按最新状态记录为 `FAILED` 动作并置 `MANUAL_REVIEW`。
7. 业务拒绝/可重试冲突/明确失败/成功：
   - 业务拒绝（`reject`）在事务内写 `REJECTED` 动作与 `manual_action_rejected` 事件；
   - 可重试冲突（`retryable`）在事务内零持久化，门面/控制器返回 409（REST 由 `PositionProtectionService.act` 调 `recordRetryableRejection` 以 `REQUIRES_NEW` 写 `REJECTED` 动作 result `applied=false, retryable=true` 与 `manual_action_rejected` 事件；内部接口不落任何行）；
   - 明确失败写 `FAILED` 动作与 `fallback_failed` 事件；内层 `closePositionShare*` 抛 `ApiException` 时用 `FallbackCloseFailedException` 退出事务让整体回滚，门面再调 `recordFallbackFailure`（同事务语义的新事务，同样先桶门→任务行→保护行锁）写 `FAILED`/事件/`MANUAL_REVIEW`，随后向 REST/内部接口返回原始错误；
   - 成功写 `APPLIED` 动作与对应事件。
8. 锁内不做任何交易所 HTTP；同一保护的动作与 disable/delete、计划执行、成交入账按统一门+行锁串行。

### 13.2 Python（执行器与入账）

- 统一门顺序与 `ExecutionBucketGate` 一致：`SET LOCAL lock_timeout='3s'` → 账户门（`tradepulse:execution-account:v1:<accountId>`，升序）→ 桶门（`tradepulse:execution-bucket:v1:<accountId>:<strategyId>`，升序）→ 恢复 `lock_timeout`。
- 会话级 advisory try-lock：`_process_protection` 对每个保护取 `pg_try_advisory_lock(hashtextextended('tradepulse:protection-scan:v1:<protectionId>', 0))`，拿不到本轮跳过（`skipped_locked`）；持锁覆盖整个保护处理并在 `finally` 解锁。
- `_locked_protection(conn, protection_id)`：无锁读取保护提示（`account_id/allocation_id/trade_task_id`）并解析保护相关桶键（任务 `(account_id, strategy_id)` 回退键 + 保护 `allocation_id` + 任务 `allocation_id` 对应桶，显式桶缺失/账户不一致失败关闭）→ `db.lock_execution_gates`（账户门 → 桶门）→ `SELECT * FROM position_protections ... FOR UPDATE` → 复核 `account_id` 与桶键集合未变（变了回滚抛 `BucketGateError`）→ 执行业务写/事件 → commit/rollback。异常自动回滚。锁内创建腿前还检查同腿型是否已有非终态腿，避免并发生成重复代次。
- `db.apply_protection_fill`：无锁读取腿+保护提示 → 解析账户与桶键 → 门 → `SELECT ... FROM protection_legs l JOIN position_protections p ... FOR UPDATE OF l,p` 复核账户/键未变 → 同一事务内按序 `accounts FOR UPDATE` → `orders FOR UPDATE`（腿订单）→ `positions FOR UPDATE`（仅本任务份额）→ 校验/计算/写 `fills`/账户/持仓/腿/订单/事件 → commit。重复 `tradeId` 在门前/内核内均检测；校验失败回滚并返回 `HELD`（另事务保留错误码到腿）。执行器在调用内核前按当前任务剩余可平合约数预检，超卖整笔不入账并写 `oversell_detected`。
- `protection_actions` 锁：Python 对动作行 `SELECT ... FOR UPDATE` 更新状态/结果；Java 以其保护行锁 + 幂等键保证同 key 幂等。
- **HTTP 不进锁**：`_submit_leg` 先在 `_locked_protection` 中落 `SUBMITTING` + 事件并 commit，释放锁后调用交易所 HTTP，再在新锁事务中写 `OPEN/REJECTED/UNKNOWN`；`_cancel_leg` 同理（`CANCEL_PENDING` commit → HTTP → `CANCELLED/CANCEL_UNKNOWN` 或恢复 `OPEN`）；`_dispatch_fallback_action` 调用 Java HTTP 时不持门/行锁事务，返回后在锁事务更新动作/保护/事件（会话级 advisory try-lock 仍覆盖该保护处理）。
- 两阶段/崩溃恢复：`SUBMITTING` 超过 30s → `UNKNOWN`、`CANCEL_PENDING` → `CANCEL_UNKNOWN`（扫描开始先处理）；`UNKNOWN`/`CANCEL_UNKNOWN` 只读查证不重发/不重复撤；`protection_actions` 持久化动作状态，重启不丢。
- 与既有门/行锁共存：`db.apply_protection_fill` 与 `apply_perp_fill` 共用 `_book_perp_fill_locked` 及账户→桶→业务行序；保护腿订单无意图，不参与真实提交器意图锁；兜底平仓单是既有意图，由既有提交器/对账处理。

### 13.3 与真实提交器/对账

- 保护腿订单：`orders.order_source='PROTECTION'`、`order_type='MARKET'`、`position_effect='CLOSE'`、`mode='LIVE'`、`status` 初始 `SUBMITTED`（永不为 `NEW`）、`auto_executed=false`；不建 `order_submit_intents`。真实提交器 `claim_one` 按意图/订单 `NEW` 认领，永远不会认领保护腿订单。
- 真实提交器/对账只处理 `order_submit_intents` 与普通 `orders`；保护腿的触发/成交/撤单仅由保护执行器驱动，账户/持仓/成交账本经共用内核写入。
- 既有用户订单列表/交易详情可正常读取保护腿订单（`order_source=PROTECTION` 已加入 CHECK；`g_tradeDetailOrdersAndOrderList_includeProtectionLegOrder_without500` 验证不 500）。

## 14. 与 D3、停用、平仓、对账的兼容

- **D3 仅本交易**：保护只按 `trade_task_id`（及 `instrument_id`）读取持仓与平仓；`_task_positions` 过滤 `trade_task_id`；`apply_protection_fill` 的持仓查询带 `trade_task_id IS NOT DISTINCT FROM`；Java `taskPositions` 过滤 `taskId`，兜底平仓逐份额调用既有全平；同账户/同标的的其他任务持仓、无归属持仓、其他来源订单不受影响（Java `j_fallbackClose_onlyClosesCurrentTaskPosition_otherPositionAndOrdersUntouched`、Python `test_protection_retry_exhausted_full_close_auto_fallback_only_this_task`）。保护登记只读计划 `input.stop/target`，不推定其他交易。
- **停用（不并平仓）**：`TradeTaskService.disable` 清扫 `tradeTaskId + status=NEW + mode=PAPER` 模拟单与真实意图；保护腿订单永不 `NEW` 且无意图，故不被清扫；保护保持有效，两腿继续挂单（测试 `test_protection_survives_disable_and_converges_after_existing_close_path`）。停用后不会再产生新入场（计划/信号侧已停用）；保护腿仍可触发平仓。
- **停用并平仓 / 账户人工平仓 / 反向信号平仓（R29 F-44/F-45，R30 F-66/F-67）**：`PositionProtectionCloseSupport.markProtectionCancelRequestedIfCovered` 在三个入口（`POST /positions/{id}/close`、`POST /api/v1/paper/orders` 的 REAL CLOSE、`TradeTaskService.disable(closePositions=true)`）按覆盖式判定：eligible 在途平仓单未成交合计 `>=` 同任务同标的同方向 `quantity>0` 持仓合计时，条件 UPDATE 非终态保护的 `cancel_requested_at`（`cancel_requested_at IS NULL AND status NOT IN ('CLOSED','VOIDED')`，幂等）；**部分平仓/减仓不置位**，由保护执行器下一轮按新持仓 resize。`POST /api/v1/paper/orders` 的 `createRealOrder` 在 CLOSE 意图下加 `tradeTaskLock`（锁序：桶门 → 任务行锁 → 业务行）把「建单 + 置位」串行化。执行器下一轮（≤ `PROTECTION_SCAN_SEC` 默认 5s，受扫描上限/时间预算/轮转影响）看到闩锁且确有在途平仓单时撤所有 `PENDING/OPEN` 活腿（`CANCEL_REQUESTED`），不重挂/resize，仍继续监控触发/入账，且**不静默裸仓告警**；若闩锁非空但已无在途平仓单，自愈清除闩锁并写 `cancel_latch_cleared`，随后恢复保护（resize/新代次重挂）。既有平仓单成交使持仓归零后，且全部腿终态时保护转 `CLOSED`（若状态 `MANUAL_REVIEW` 保持待人工）。`disable+close` 不因保护腿被阻塞（保护不占意图，`RESTING_ORDER_PENDING` 的意图枚举不含保护腿；`findInFlightCloseOrder` 排除 `order_source=PROTECTION`）。闩锁期间若交易所仍有活动腿而本地持仓已归零，执行器按零持仓路径撤腿并收敛；若扫描开关关闭或未武装，按 §3.2 整轮跳过（不改变状态、不发交易所请求），需开启/武装后下一轮补撤。
- **保护兜底平仓与既有在途平仓**：`FALLBACK_CLOSE` 查非 `PROTECTION` 的 `CLOSE` 在途平仓单（`status=NEW` 或意图非终态）；eligible 候选集合（排除撤单中意图与平台已终态订单）的未成交数量**合计** ≥ 当前该标的任务持仓合计 → `EXISTING_CLOSE` 不建第二张，并绑定 id 最小的第一张单；有 eligible 在途单但合计不足 → 可重试冲突 `PARTIAL_CLOSE_IN_FLIGHT`；在途单全部为撤单中/平台已终态 → 可重试冲突 `CLOSE_CANCEL_IN_FLIGHT`（REST 409 落审计行，内部接口零持久化），待其在途终态后再次调用为剩余持仓新建全平单。多行持仓新建全平时每行仍各生成一张单，`fallback_order_id` 绑第一张单。`disable+close` 创建且覆盖全部剩余持仓的平仓单同样会被 `FALLBACK_CLOSE` 复用；兜底自身创建的平仓单在其未终态且覆盖全部持仓时也会使重复调用返回 `EXISTING_CLOSE`。兜底平仓单仍走既有真实提交器/对账，语义符合 `RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH` 约束。
- **对账**：`real_execution.reconcile_real_intents` 不处理保护腿（无意图）；保护执行器每轮对 `UNKNOWN/CANCEL_UNKNOWN` 腿、`FALLBACK_CLOSE` 意图、持仓归零/裸仓做收敛，不依赖真实对账的游标；`_scan` 与 `reconcile_real_intents` 可在同进程/重复调用共存（测试 `test_protection_coexists_with_reconcile_real_intents_repeatedly`）。保护写入 `fills` 使用 `(venue, venue_trade_id)` 唯一键，重复回报不重复入账。

## 15. 部署与角色权限

- 迁移：Flyway `V71__position_protection.sql` + `V72__position_protection_retention.sql`（当前最高迁移 V72）；生产/测试库启动自动迁移；无历史回填；不修改 V71。
- 数据库角色：`runtime_executor` 需 `protection_events` 的 `SELECT, INSERT`（append-only）；`position_protections` 仅 `SELECT, UPDATE`（R30 F-75，REVOKE INSERT）；`protection_legs`/`protection_actions` 的 `SELECT, INSERT, UPDATE`；四序列 `USAGE, SELECT`；无 DELETE（脚本撤销旧授权，`create_runtime_executor_role.sql` 已更新）；既有最小权限不扩大。Java 应用角色按既有 Flyway/表读写权限运行。
- Java 部署：`tradepulse.internal-token` 与 Python `TRADEPULSE_INTERNAL_TOKEN` 必须一致；`tradepulse.deepcoin.real-submit-armed` 默认关闭；`tradepulse.protection.default-fallback-mode`/`max-retries` 按需配置；告警外发总开关 `tradepulse.alerts.outbound-enabled` 生产默认 `true`（`TRADEPULSE_ALERTS_OUTBOUND_ENABLED`），关闭时告警只入站内、不重试不外发。
- Python 运行时：执行引擎部署需注入 `PG_DSN`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_DEEPCOIN_BASE_URL`、`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED`、`TRADEPULSE_SECRETS_AES_KEY` 等；保护扫描随 `main.py` 运行，但默认被 `TRADEPULSE_PROTECTION_SCAN_ARMED=false` 关闭，且实际扫描还要求 `real_execution.send_allowed()` 为真（只开保护开关时 `skipped_not_armed=1`）；真实启用保护需显式设 `TRADEPULSE_PROTECTION_SCAN_ARMED=true`，自动 FULL_CLOSE 另需 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED=true`；任何交易所读写仍要求 `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED=true` 且基址为回环（或显式 `TRADEPULSE_ALLOW_MAINNET=true`）。本仓库未核实 Deepcoin Testnet 入口，真实测试网环境依赖用户提供。
- 运行安全：文档、日志、证据、脚本输出不得包含真实凭据/账户信息；`scripts/e2e/ac7_acceptance_check.py --preflight` 的 `network.none` 来自脚本自身源码的静态 import 分析，`write_path.disarmed_by_design`/`write_path.send_allowed` 来自实际环境变量与 `application.yml` 默认值（`real-submit-armed`、`tradepulse.protection.*`、`tradepulse.exchange.allow-mainnet`、`tradepulse.ladder.allow-book-live`），只输出布尔与名称，不输出秘密值；预检另含 `config.allow_mainnet_valid`、`config.switch_values`、`config.application_yml.readable`、`protection.switch_requires_main_switch` 与外层 `preflight.fail_closed`（任何意外异常 fail-closed，只报异常类名，不泄漏路径/取值）；必需环境变量缺失时 preflight 失败（未配置机器上退出码 1 属预期）；脚本不发起网络请求。

## 16. 未验证项与限制

1. **真实 Deepcoin 触发单行为未验证**：路径 `/deepcoin/trade/trigger-order`、`/deepcoin/trade/trigger-orders-pending`、`/deepcoin/trade/trigger-orders-history`、`/deepcoin/trade/cancel-trigger-order`、创建字段集合（**CCXT 字段 + `clOrdId`（真实交易所是否接受未验证）**：`instId, productGroup=Swap, sz, side, orderType=market, triggerPrice, isCrossMargin=1, tdMode=cross, posSide, mrgPosition=merge, clOrdId`）、触发价取整、挂单/历史响应字段、`clOrdId` 是否被接受/回显、触发后同 `ordId` 普通单与成交查询、挂单分页 `index` 参数，均为 CCXT 源码 `e6fea731` 推断，**AC-7 真实环境验证前不视为已验证**。
2. **真实交易所触发与成交语义未验证**：止损/止盈触发方向规则与 `last` 触发价类型为推断；真实触发后的成交回报字段（`clOrdId`/`feeCcy`/`tradeId`/`fillSz` 与 `ordId` 关联）可能不同；失败时 `/fills` 按触发单 `ordId` 查询可能不返回成交，需 AC-7 实测确认并可能调整适配器。
3. **AC-7 仍为 `UNVERIFIED`**：本轮所有验证为隔离 PostgreSQL + 本地假 Deepcoin 的离线/协议证据；未访问真实交易所/测试网，未使用真实凭据或真实资金；不构成可上线或真实成交。
4. **保护覆盖边界**：仅 REAL 任务经计划开仓且 input 至少一个 `stop`/`target` 登记；`stop`/`target` 都为空保持既有行为不登记（正常信号计划派生路径会带 stop/target）；PAPER/SHADOW、手动下单、反向只平仓不登记；不提供保护腿部分数量独立修改（按任务持仓整数张全量挂两腿，持仓变化触发 resize 重挂）。
5. **部分平仓的 resize 窗口**：部分平仓在途/刚成交但保护执行器尚未下一轮扫描期间，已有活触发腿仍为原数量；执行器在下一次扫描才触发 resize（撤旧腿 + 新代次重挂新张数），交易所端触发单实际数量只能靠撤单重挂调整，不能原地改单。
6. **合并持仓限制**：兜底平仓复用 `verifyClosePositions`，要求交易所该合约总持仓与本任务本地持仓完全一致；同账户同合约存在其他任务/无归属持仓的合并持仓场景会以 `VENUE_POSITION_MISMATCH` 转 `MANUAL_REVIEW`，不自动全平（D3 安全优先）。真实交易所仓位模式/合并规则仍需 AC-7 确认。
7. **未武装/开关行为**：`TRADEPULSE_PROTECTION_SCAN_ARMED` 为 false（默认）时保护扫描整轮跳过（`skipped_scan_disabled=1`），不访问数据库/交易所、不撤腿/不收敛/不告警；`real_execution.send_allowed()` 为 false 时同样整轮跳过（`skipped_not_armed=1`）——**只开保护开关不会进入只观察模式**（保护挂单是真实订单，必须受真实执行主开关约束）。若关闭状态下有历史活动腿，需在开启/武装并重新部署后由执行器恢复处理。
8. **兜底重试与冲突上限**：Java 接口不可用/超时/5xx/408/425/429 或七类可重试冲突时，Python 保持动作 `PENDING` 按退避/`Retry-After` 重试，按节流写 `fallback_retry_scheduled`/`naked_alert`；冲突型码连续达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT`（默认 10）时转为 `FAILED` + 保护 `MANUAL_REVIEW/FALLBACK_RETRY_LIMIT` + `fallback_retry_exhausted`/`naked_alert` 且不再派发，等待型码（`PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`）不计入并能清零连续计数；超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` 仅节流告警；需 Java 恢复或人工处置（`REARM`/`FALLBACK_CLOSE` 等）。
9. **`MARK_PRICE_UNAVAILABLE` 视为明确失败**：兜底预检取不到现价时，REST 返回 400 `MARK_PRICE_UNAVAILABLE: no candle price for instrument`；动作行 `FAILED`，保护转 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`，事件 `fallback_failed`；内部接口返回 200 `applied=false, retryable=false`，Python 不再重试。
10. **告警通道**：无新建推送通道；告警仅持久化 `protection_events`（`naked_detected`/`naked_alert`/`fallback_*`/`oversell_detected` 等），经 DB 或 REST 只读视图（最近 20 条事件）查询。既有告警推送受 `tradepulse.alerts.outbound-enabled`（`TRADEPULSE_ALERTS_OUTBOUND_ENABLED`，生产默认 `true`、测试固定 `false`）控制：关闭时 `AlertDispatcher` 返回 `INBOX_ONLY`、零重试零外发、不解密渠道配置，Feishu 客户端有防御性禁用校验。
11. **Web 未做**：保护状态/允许动作/事件已在 REST 视图暴露（含 `requiresUnknownLegAcknowledgement`），但 Web 面板未实现；**Web 也未提供人工确认 UNKNOWN 腿（`acknowledgeUnknownLegs` + `reason`）的入口**，当前只能经 REST API 调用。
12. **历史 CLOSED 重开与手工状态守卫**：`_handle_terminal_protection` 只处理进入时持仓 >0 的历史 `CLOSED`/`VOIDED`；`CLOSED_WITH_OPEN_POSITION` 与 `TERMINAL_LEGS_UNRESOLVED` 重开会清除 `closed_at`、不清裸仓告警字段并持续裸仓告警。`_set_manual_review` 以「调用方快照状态 == 当前状态」守卫（不用 `updated_at` 比较），终态保护除显式重开外不写；并发跳过写节流事件 `manual_review_skipped_state_changed`；每次新事故按事故键（错误码 + 排序腿 id 集合 + tradeId/intentId/attempt/orderId/clientOrderId/code/closedAt 等 detail）去重，新键必写事件。
13. **公开 `/orders` 平 REAL 持仓入口限制**：该入口当前只有多头且杠杆=1 能到达 `createRealOrder`；做空或杠杆>1 会被既有旧 LIVE 校验 400 拦住，是否放开待裁决（见 §8.3 已知局限）。

## 17. 后续轮待办

- Web 保护面板：交易详情展示保护状态、两腿状态/触发价/成交量、事件时间线、允许动作按钮（REARM/FALLBACK_CLOSE/ACCEPT_ALERT_ONLY/MARK_RESOLVED）、UNKNOWN 类腿人工确认（`acknowledgeUnknownLegs` 需填写 reason）及中文/英文标签映射；补前端测试与回归。
- 真实环境 AC-7 验收：需用户提供可用的 Testnet/Demo 环境、测试账户与测试资产，确认 Deepcoin 测试网基址与当前 `TRADEPULSE_ALLOW_MAINNET`/武装开关口径，并另行**书面授权**真实提交；按 [AC-7 验收清单](./2026-12-22-ac7-acceptance-checklist.md) 执行，核对真实触发单/成交/手续费/持仓与本地一致后由 A 独立评审，才考虑将 AC-7 由 `UNVERIFIED` 变更。
- 真实触发单行为核验后，必要时调整适配器字段/触发语义/成交关联与 AC-7 脚本证据字段。
- 合并持仓场景（同账户同合约多任务）兜底的能力增强或人工处置指引（当前 `VENUE_POSITION_MISMATCH` 转人工评审是安全边界）。

## 18. 本轮发现的既有问题（非本轮引入、未修改）

- `order_submit_intents.order_id` 与 `trade_tasks.execution_connection_id` 外键无 `ON DELETE`：删除带真实执行意图或 REAL 任务的账户时，若未先走业务删除守卫，可能先删 `exchange_connections`/`orders` 触发外键违例。R29 已通过「存在保护记录时 409 `PROTECTION_HISTORY_PRESENT`、V72 外键 RESTRICT」阻断保护/审计记录的硬删（测试 `k_deleteAccountWithProtection_rejectedWithProtectionHistoryPresent_rowsRetained`、`k_deleteConnectionAndTaskWithProtection_rejectedWithProtectionHistoryPresent_rowsRetained`、`k_deleteStrategyWithProtection_rejectedWithProtectionHistoryPresent_allRowsRetained`），但无保护记录的 REAL 任务/意图路径仍依赖既有外键与业务删除限制；该问题与保护功能无关，未在本轮修改，建议后续轮单独评估迁移与外键策略。
- `POST /api/v1/paper/orders` 的旧 LIVE 校验（`PaperService.resolveOrderIntent`：`MODE_LIVE && !realOrder && (SHORT || leverage > 1)` → 400 `LIVE orders do not support shorting or leverage yet`）使该公开入口平 REAL 持仓实际只有多头且杠杆=1 可达；本轮未改，作为已知局限记录，是否放开待主会话裁决。
