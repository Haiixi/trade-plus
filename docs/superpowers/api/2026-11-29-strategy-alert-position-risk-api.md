# 策略提醒与仓位风控 API

**状态**：已实现部分接口，2026-12-04 评审修订；2026-12-05 同步批次 A（熔断动作、信号拦截告警、内部评估请求扩展）、批次 B（计划生命周期、监控 / 日报事件）与批次 C（策略额度阶梯，§5.4）；2026-12-05 第十轮同步（§15）：信号计划与后台调度（§1.3）、影子订单（§1.4）、报错双语 `messageZh`（§0）、企微渠道下线（§6.1）、组合成员移除（§11）、DEEPCOIN 校验修正（§12）（以实现为准；未实现项逐节标注）
**日期**：2026-12-05（2026-12-04 评审修订；原稿 2026-11-29）
**相关**：[设计](../specs/2026-11-29-strategy-alert-position-risk-design.md) · [实施计划](../plans/2026-11-29-strategy-alert-position-risk.md) · [P0 全局约定](2026-08-01-p0-engineering-skeleton-api.md)

---

## 0. 全局约定

| 项 | 约定 |
| --- | --- |
| Base URL | `http://localhost:8080`，前缀 `/api/v1` |
| 鉴权 | `Authorization: Bearer <jwt>`；用户身份从 token 取，**禁止客户端传 `userId`** |
| 对外标识 | 一律 `publicId`（UUID 字符串）。**例外（未修）**：`GET /risk/snapshots` 响应里的 `id`、`GET /positions/ledger` 行里的 `positionId` 当前暴露数据库 Long id |
| 数值 | **所有价格、数量、金额、比例均序列化为十进制字符串**（如 `"1900.0"`），避免浮点误差 |
| 错误体 | `{"code":"VALIDATION_ERROR","message":"...","messageZh":"..."}`，HTTP 状态与 `code` 同时表达语义。`messageZh` 为可选中文文案（2026-12-05 新增）：`ApiException` / `ChartApiException` 经 `withMessageZh(String)` 携带，为空时响应体**不输出该字段**（与旧行为一致）；`message` 保持英文不变，前端中文模式优先显示 `messageZh`、否则回退 `message`，不再拼 `CODE: message`。`@Valid` 校验错误的 `messageZh` 形如「参数「name」不能为空」；畸形 JSON 请求体 → 400 `VALIDATION_ERROR`「请求体不是合法的 JSON」；查询参数类型不匹配 → 400。覆盖范围：全部包已完成（`web/ExceptionMessageBilingualGuardTest` 守护，零暂缓零白名单）。仓位风控（position）与提醒（alert）包原本就是中文 message 的接口不改 `message`、暂无英文（英文模式下仍显示中文）。 |
| 分页 | `?page=0&size=50`，响应 `{items:[], page, size, total}`；默认 `size=50`，上限 200 |
| 幂等 | **通用 `Idempotency-Key` 请求头未实现**。计划执行天然幂等：`clientOrderId = plan-<publicId>`；预检签发的 `orderToken` 一次有效 |
| 时间 | 请求/响应统一 ISO-8601 UTC（`2026-11-27T04:00:00Z`） |

## 1. 仓位计划

### 1.0 止损模式与风险口径（实现状态）

| `stopMode` | 实现状态 | 行为 |
| --- | --- | --- |
| `PRICE` | ✅ 已实现 | 请求显式 `stop`；缺 `stop` 返回 400 `VALIDATION_ERROR` |
| `ZONE` | ✅ 已实现 | 必须给 `zoneTop` 与 `zoneBottom`（**不是** `zonePublicId`——该字段在请求 DTO 中存在但被忽略）；`stop = 边沿 ∓ max(0.25×ATR, 10%×高度, 2×tick)` |
| `WITH_STOP` | ⚠️ 被当作普通 `PRICE` 处理 | 接针约束（1% 风险、名义 ≤ 卫星额度/2）未实现 |
| `NO_STOP` | ❌ 返回 400 | 未实现 |

风险预算 `r` 按周期档取 `SCALP 1.0% / INTRADAY 2.0% / SWING 3.0% / POSITION 4.0%`，再与生效风险等级上限取更严（等级口径见 §5）。

### 1.1 计算（不落库）

`POST /api/v1/position-plans/calculate`

实际请求字段（2026-12-04 与实现对齐）：`accountPublicId`、`instrumentId`、`equity`、`leverage`、`side`、`stopMode`、`entry`、`stop`、`zoneTop`、`zoneBottom`、`atr`、`tickSize`、`target`、`period`、`riskLevel`、`feeRate`、`minQty`、`qtyStep`、`minNotional`、`existingInstrumentNotional`、`correlatedNotional`。

未实现的原契约字段：`zonePublicId`（DTO 中存在但忽略）、`stopTriggerMode`、`slippageBufferPct`。可选校验入参 `minQty`/`qtyStep`/`minNotional`/`existingInstrumentNotional`/`correlatedNotional` 不传时对应检查（`MIN_QTY`/`MIN_NOTIONAL`/`CONCENTRATION`/`CORRELATION`）跳过——这四项是**本计算接口**（`PositionChecks`）的检查码，预检（§5）没有这些入参、不执行它们。

示例（可跑通的 ZONE 请求，对应冒烟用例）：

```json
{
  "instrumentId": "BINANCE:SPOT:ETHUSDT",
  "equity": "10000",
  "leverage": 2,
  "side": "LONG",
  "stopMode": "ZONE",
  "zoneTop": "1900",
  "zoneBottom": "1820",
  "atr": "30",
  "tickSize": "0.01",
  "entry": "1895",
  "target": "2100",
  "period": "INTRADAY"
}
```

响应（节选）：

```json
{
  "input": { "...": "回填后的完整输入" },
  "computed": {
    "riskBudget": "200", "stopDistance": "83.0", "stopPct": "4.38",
    "qty": "2.4096", "notional": "4566.27", "margin": "2283.13",
    "marginUsagePct": "22.83", "exposureMultiple": "0.46",
    "rr": "2.47", "expectedProfit": "...", "expectedLoss": "...",
    "fees": "...", "converged": false, "convergeReason": null
  },
  "verdict": {
    "allowed": true,
    "checks": [
      {"code": "STOP_DISTANCE_DEVIATION", "pass": false, "blocking": false,
       "detail": "止损 4.38% 偏离 INTRADAY 基准 1.58–2.37%"}
    ],
    "suggestions": ["..."]
  }
}
```

（数值来自实施计划 §13 的冒烟记录；`expectedProfit`/`expectedLoss`/`fees` 未在该记录中留档，此处不臆写。`STOP_DISTANCE_DEVIATION` 的 detail 按 `PositionChecks` 实际格式与基准（INTRADAY = 1.0–1.5 × ATR / entry，此处 30/1895 → 1.58%–2.37%）计算，4.38% 在基准外故 `pass=false`、`blocking=false`（仅警告）。）

### 1.2 保存 / 查询 / 审批 / 执行 / 自动执行

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/position-plans` | 保存为 `DRAFT`（请求体同 1.1，另可带 `note`） |
| `GET` | `/position-plans?status=DRAFT&page=0&size=50` | 列表（倒序） |
| `GET` | `/position-plans/{publicId}` | 详情（含计算快照与 checks） |
| `POST` | `/position-plans/{publicId}/approve` | `DRAFT → APPROVED`；计划结论 `allowed` 不为 true 时返回 **409 `CONFLICT`**；2026-12-05 起记录审批人（`approvedBy` = 当前用户 id）、审批时间（`approvedAt`）并写 `expiresAt`（见下） |
| `POST` | `/position-plans/{publicId}/execute` | `APPROVED → EXECUTED`；需 `orderToken`；返回 `orderPublicId`；执行时带计划的 stop / leverage / period 再评估一次（source = PLAN）。**计划已过期**（`expiresAt` 早于当前时间）→ 先置 EXPIRED 再返回 **409 `CONFLICT`**（见下） |
| `POST` | `/position-plans/{publicId}/reject` | `DRAFT → REJECTED`，需 `reason` |
| `DELETE` | `/position-plans/{publicId}` | 仅 `DRAFT/REJECTED/EXPIRED` 可删 |
| `POST` | `/position-plans/{publicId}/auto-execute` | **已实现，原契约未写**。按当前执行模式自动执行：模式为 `MANUAL` → 422 `AUTO_NOT_ALLOWED`；周期档为 `POSITION` → 422 `AUTO_NOT_ALLOWED_FOR_PERIOD`；额度（`AUTO_LIMITED` 上限）或内部预检不通过 → 422 `RISK_LIMIT_BREACH`；计划为 DRAFT 时先升 APPROVED，同样记录审批人与 `expiresAt`；计划已过期同样 409 `CONFLICT`。**2026-12-05 批次 D（连拒降级）**：模式检查通过后凡 `RISK_LIMIT_BREACH` 拒绝（额度超限、预检不通过、执行时熔断 / 冷静期拦截）按「账户 + 标的」记一次连续拒绝（进程内计数，24 小时过期、重启清零，成功自动下单清零；「计划结论不允许」发生在模式检查之前不计数；`AUTO_NOT_ALLOWED`、令牌无效、409 过期等不计），连续 ≥ `tradepulse.execution.auto-max-consecutive-rejections`（默认 3）次时该执行模式被**强制改为 MANUAL**（优先「账户 + 标的」行、否则账户默认行）并发 WARN 告警，**响应仍是原 422 `RISK_LIMIT_BREACH`**；已降为 MANUAL 后再调用返回 422 `AUTO_NOT_ALLOWED`。自动执行成功的订单带 `autoExecuted=true`（见 §5.1 订单响应新增字段） |

执行请求（实际字段只有 `orderToken`；原契约的 `mode`、`clientRequestId` 未实现）：

```json
{"orderToken": "ot_..."}
```

**令牌绑定与执行复核（2026-12-04）**：预检签发的 `orderToken` 绑定标的、方向、数量、入场价；执行时逐项核对，不一致返回 400 `ORDER_TOKEN_INVALID`。令牌 5 分钟有效、原子消费、一次有效。执行时重新读取风控状态：熔断或冷静期内返回 422 `RISK_LIMIT_BREACH`；计划保存的结论 `allowed` 不为 true 时执行/自动执行返回 422 `RISK_LIMIT_BREACH`。

**审批有效期与过期（2026-12-05 批次 B，迁移 V39）**：`approve` / `auto-execute` 把 DRAFT 升为 APPROVED 时写 `expiresAt = 审批时间 + tradepulse.position.plan-ttl-hours`（默认 24 小时）；存量计划 `expiresAt` 为空视为不过期。`execute` 遇到已过期的 APPROVED 计划：状态先以独立事务置为 `EXPIRED`（409 回滚也不丢），再返回 409 `CONFLICT`；响应体形如：

```json
{"code": "CONFLICT", "message": "计划已过期（审批后 24 小时内有效），请重新计算并审批"}
```

（message 中的小时数随配置 `tradepulse.position.plan-ttl-hours` 变化。）后台配套两个定时任务：过期扫描把已过期的 APPROVED 置为 EXPIRED（`tradepulse.position.plan-expire-scan-millis` 默认 300000，每批 200）；订单回退核对（`tradepulse.position.plan-order-reconcile-millis` 默认 30000）扫最近 7 天的 EXECUTED 计划，订单 REJECTED / CANCELLED → 写 `executionNote`「订单被拒：<原因>；已回退为待执行，需重新预检」并把状态回退为 APPROVED（已过期则 EXPIRED）。

**计划响应新增字段（2026-12-05）**：`approve` / `auto-execute` / `execute` / 列表 / 详情的响应（`PlanViews.Plan`）新增 `expiresAt`、`approvedBy`、`approvedAt`、`executionNote`（均可为 null；时间字段为 ISO-8601 字符串，`approvedBy` 为用户 id 数字）。同日起在原字段之后新增三个字段（均可为 null；手动创建的计划 `origin` 为 `MANUAL`、三个字段为 null）：`origin`（`MANUAL` / `SIGNAL`，计划来源）、`executionMode`（`PAPER` / `LIVE`，计划执行环境）、`strategyId`（数字，来源策略 / 订阅的策略 id）。手动创建计划的接口与请求体不变。示例（节选）：

```json
{"publicId": "...", "status": "APPROVED",
 "expiresAt": "2026-12-06T10:30:00Z", "approvedBy": 2,
 "approvedAt": "2026-12-05T10:30:00Z", "executionNote": null,
 "origin": "SIGNAL", "executionMode": "PAPER", "strategyId": 7,
 "...": "其余字段同既有契约"}
```

前端（`/position` 计划列表）：已审批行显示「有效至」与审批人 / 审批时间，`executionNote` 非空时显示在状态下方。告警页新增事件类型中文名映射，规则配置补 `DRAWDOWN_ALERT / RISK_LEVEL_CHANGED / SL_TP_TRIGGERED / DAILY_REPORT / LIQUIDITY_GATE_TRIGGERED`（§6.3）。

`protectionStatus` / `fallback`（裸仓兜底）**未实现**（M6 范围），执行响应不含这两个字段。订单创建（状态 NEW）后计划即置 `EXECUTED`；之后被撮合拒绝 / 取消时由上述回退核对任务把计划退回待执行并记录 `executionNote`（2026-12-05 起，此前不回退）。

### 1.3 信号计划与后台调度（2026-12-05 新增）

后端轮询器 `position/service/SignalPlanPoller` 把「信号 → 仓位计算 → 计划 → 执行」链路接通（PAPER）：按 id 游标增量扫描 `signals` 表，为可执行的信号计算并保存 DRAFT 计划，再按「自动执行方式」派发。Python 执行引擎侧的信号下单路由由环境变量 `TRADEPULSE_SIGNAL_EXECUTION_ROUTE` 控制，默认 `plan`——引擎不再按订阅固定数量为信号直接建单；设为 `legacy` 恢复旧链路（仅用于回滚，两条链路并存会对同一信号重复下单）；非法值按 `plan` 处理并告警一次。Python 与后端必须一同升级。

**配置项**（`tradepulse.execution.*`）：

| 配置键 | 环境变量 | 默认 | 说明 |
| --- | --- | --- | --- |
| `signal-plan-enabled` | `TRADEPULSE_SIGNAL_PLAN_ENABLED` | `true` | 关闭后不再自动生成信号计划（影子订单与结算一并停止） |
| `signal-plan-poll-millis` | — | `5000` | 轮询间隔（毫秒） |
| `signal-plan-max-age-seconds` | — | `300` | 信号最大回看年龄（秒）；更旧的信号只推进游标、跳过不执行 |
| `signal-plan-ttl-minutes` | — | `1440` | 信号来源 DRAFT 计划保留时长（分钟）；超时未确认置为 `EXPIRED`（手动计划不受影响） |
| `shadow-max-bars` | — | `200` | 影子订单最大持有 K 线数，超过后按最后一根收盘价结算 |
| `shadow-settle-interval-millis` | — | `60000` | OPEN 影子订单按行情结算的扫描周期下限（毫秒） |

**行为规则**：

- **游标**：游标行不存在时初始化为当前最大信号 id——上线首轮**不回放历史信号**；游标持久化在 `execution_task_cursors`（迁移 V43）。超过 `signal-plan-max-age-seconds`（300 秒）的信号跳过。
- **执行上下文解析**：融合信号看策略组合（须启用执行且绑定账户）；策略信号先看 `signals.subscription_id` 对应的启用订阅，找不到再按「策略 + 标的 + 周期」找启用订阅，仍没有则回退遗留 `strategies.execution_json`。下单环境 OFF、上下文缺失、方向非 BUY-SELL → 跳过。
- **PAPER 上下文**：计算并保存 DRAFT 计划（`origin=SIGNAL`，带 `signal_id` / `strategy_id` / `subscription_id` / `book_id`；同一信号最多一份计划），然后按「自动执行方式」（`execution_modes`，账户 × 策略 × 标的 逐级回退）派发：`MANUAL` → 停在草稿等人工确认；`AUTO` / `AUTO_LIMITED` → 先落 `auto_attempted_at` 再独立事务调用自动执行，**每个计划只尝试一次**；长线档（`POSITION`）不自动执行。被拒原因写入计划 `executionNote`（「自动执行被拒：…」）。
- **LIVE 上下文**（或账户本身不是 PAPER 模式）：**不建计划、不下单，只记影子订单**（原因 `LIVE_NOT_SUPPORTED`）。实盘经计划链路自动下单未接通。
- **止损 / 止盈推导**：止损依次取信号 `payload.stop`（须在亏损侧）→ `payload.zoneTop`/`zoneBottom` 区间沿 → ATR(14) × 周期档 ATR 区间中值；止盈取 `payload.target`，缺省按「止损距离 × 周期档最小 R:R」。计划计算失败或无法确定止损 → 记影子订单 `PLAN_REJECTED`。
- **补派发**：每轮扫描**全部来源**中「DRAFT、未尝试过自动执行、最近 300 秒内创建」的计划并按自动执行方式重判——手动保存的草稿计划在 AUTO / AUTO_LIMITED 账户下也会被自动执行；历史草稿不动。
- **TTL**：信号来源的 DRAFT 计划超过 `signal-plan-ttl-minutes`（1440 分钟）未确认 → `EXPIRED`（手动计划不受影响）。

### 1.4 影子订单（2026-12-05 新增）

未接通自动执行（LIVE 上下文、计划被拒等）时的假设仓位记录与假设盈亏统计。影子订单**只做记录与统计，不写订单 / 持仓 / 账户数据**（独立表 `shadow_orders`，迁移 V43）。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/shadow-orders?status=&page=0&size=20` | 只返回当前用户的影子订单；`status` 可选 `OPEN` / `CLOSED` / `REPLACED`；`size` 上限 100 |

响应：`{ items, page, size, total, summary }`。

**`summary` 不受 `status` 过滤影响**，字段：`open`、`closed`、`wins`、`losses`、`winRate`（0–1 小数字符串或 null）、`totalPnl`、`avgReturnPct`。胜负按 `returnPct` 符号统计，`REPLACED` 不计入。

条目（`ShadowOrderItem`）字段：`publicId, signalId, planId, instrumentId, barInterval, period, side, entryPrice, stopPrice, targetPrice, quantity, notional, reason, reasonDetail, status, openedAt, closePrice, closedAt, closeReason, pnl, returnPct`（数值均为十进制字符串，id / 时间可为 null）。

枚举：

- `status`：`OPEN` / `CLOSED` / `REPLACED`；
- `reason`：`MANUAL` / `LIVE_NOT_SUPPORTED` / `AUTO_REJECTED` / `POSITION_PERIOD` / `PLAN_REJECTED`；
- `closeReason`：`STOP` / `TARGET` / `MAX_HOLDING` / `PLAN_EXECUTED`。

**结算口径**：按入场后的 K 线推进；触及止损 / 止盈按触发价结算，同一根 K 线两者都触发时保守按止损结算；持有满 `shadow-max-bars`（200）根按收盘价结算；关联计划被执行 → `REPLACED`（不再按行情结算）；计划未执行（含过期）的影子照常按行情结算。

## 2. 分仓与最大安全仓位

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/positions/allocation?accountPublicId=` | 当前各层额度、已用、剩余、是否锁仓 |
| `PUT` | `/positions/allocation` | 配置比例（`core/satellite/reserve` 之和 = 100，底仓 ≥50、卫星 ≤40）；另接受 `leverage`（1–10，默认 2）与 `riskTier`（`LOW/MEDIUM/HIGH`，默认 `MEDIUM`）——`riskTier` 是**生效等级的账户上限**（见 §5），`leverage` 参与成交后保证金占用的计算 |
| `GET` | `/positions/ledger?layer=CORE&page=` | 分仓账本（持仓 + 标签 + 盈亏归因）。**已知局限**：持仓按账户 × 标的聚合，同一标的上的底仓与卫星合并为一个持仓、一个标签；行内 `positionId` 暴露 Long id |
| `GET` | `/positions/capacity?accountPublicId=&leverage=2` | 最大安全仓位核算（`u_cap`、`X_cap`、各层名义上限） |
| `POST` | `/positions/add-on-check` | **已实现，原契约未写**。加仓规则检查（只校验、不下单）：① 浮盈 ≥ 1R；② 最多加仓 2 次；③ 本次加仓量 ≤ 前次的 1/2；④ 加仓后止损须上移至保本及以上；⑤ 加仓后名义 ≤ 2 × 权益；⑥ 不超过等级敞口上限。不满足返回 `allowed=false` 与逐条 checks |

## 3. 区域（Zones）——未实现（M5）

`POST/GET/PATCH/DELETE /zones` 与区域状态机**未实现**：`zones` 表未建、控制器不存在。相应错误码 `ZONE_NOT_FOUND` / `ZONE_STATE_INVALID` / `ZONE_NOT_EDITABLE` 已在 `ErrorCode` 中定义但无接口使用。

## 4. 入场权限——未实现（M5）

`GET /permissions/{instrumentId}` 与历史接口**未实现**：`permission_states` 表未建。

## 5. 风控

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/risk/level?accountPublicId=` | 当前风险等级与计算输入（见下） |
| `GET` | `/risk/limits?accountPublicId=` | 生效限额（账户覆盖 > 用户 > 系统默认） |
| `PUT` | `/risk/limits` | 用户级覆盖（**只能更严**，见下） |
| `POST` | `/risk/precheck` | 预检；通过返回 `orderToken`，失败返回 checks |
| `GET` | `/risk/snapshots?accountPublicId=&page=` | 历史风控快照（响应 `id` 为数据库 Long id，未修） |
| `POST` | `/risk/kill-switch` | `{"action":"TRIGGER\|RESET\|COOLDOWN","reason":"..."}`（2026-12-05 新增 `COOLDOWN`，见下） |
| `GET` | `/risk/gates?instrumentId=` | 当前时段/流动性闸门状态 |
| `PUT` | `/risk/gates/{instrumentId}` | **已实现，原契约未写**。写入标的闸门配置（UTC `HH:mm-HH:mm` 逗号列表等）；仅时段窗口有代码读取 |

**生效等级规则（2026-12-04）**：等级按「本单成交后」的账户状态计算——成交后敞口 =（已用名义 + 本单名义）/ 权益；成交后保证金占用 =（已用名义 / 账户分仓配置杠杆 + 本单保证金）/ 权益；本单风险占比（未提供 `stop` 时视为不构成约束）。生效等级 = 计算等级、请求 `riskLevel`、账户配置 `riskTier` 三者取最严，所有限额按生效等级取值。请求 `riskLevel` 可省略；给了就必须不比计算等级更宽，否则 400 `VALIDATION_ERROR`。

`GET /risk/level` 响应：

```json
{"riskTier": "LOW", "equity": "10000", "marginUsagePct": "22.83",
 "exposureMultiple": "0.46", "computedTier": "LOW"}
```

（`computedTier` 为按成交后口径计算出的等级；`riskTier` 为生效等级 = 计算等级与账户配置 `riskTier` 上限取严（示例账户上限 MEDIUM、计算等级 LOW，生效 LOW）。）

预检请求（实际字段；**无** `zonePublicId`）：

```json
{"accountPublicId": "...", "instrumentId": "ETH-USDT", "side": "LONG",
 "qty": "2.4096", "entry": "1895", "stop": "1812",
 "leverage": 2, "riskLevel": "LOW", "period": "INTRADAY"}
```

缺省行为：`riskLevel` 不传时为计算等级与账户上限取严（传了就必须不比计算等级更宽，否则 400——本例计算等级 LOW，传 `MEDIUM` 会被拒）；`period` 不传按卫星层（SATELLITE）；`stop` 不传跳过单笔风险校验；`leverage` 必须是 1–10 的整数，否则 400。预检请求新增可选字段 `period`：`POSITION` → 底仓（CORE），其余 → 卫星，未传按卫星；分层额度不足时 `POSITION_CAP` 不通过（detail 含 `LAYER_CAP_EXCEEDED`）。

预检检查码（实际全集）：`KILL_SWITCH`、`COOLDOWN`、`RISK_LIMIT_BREACH`、`EXPOSURE_LIMIT`、`INSTRUMENT_EXPOSURE_LIMIT`（2026-12-04 新增）、`TOTAL_EXPOSURE_LIMIT`（2026-12-04 新增）、`POSITION_CAP`、`ORDERS_PER_DAY`、`DAILY_LOSS_LIMIT` / `DRAWDOWN_LIMIT` / `CONSECUTIVE_LOSSES`（2026-12-05 新增，账户级三项限额，详见 §5.3）、`LIQUIDITY_GATE`。全部为阻断；**预检不执行 `MIN_QTY` / `MIN_NOTIONAL` / `CONCENTRATION` / `CORRELATION`**——这四项是计算接口（§1.1）的检查码，依赖其可选入参，预检请求没有这些入参。

**熔断接口 `/risk/kill-switch`（2026-12-05 批次 A）**：三个动作——`TRIGGER`（人工触发熔断，禁止开新仓）；`RESET`（确认恢复；除解除熔断外，同时把权益峰值、当日基线对齐当前权益、连亏起点置为当前时间，避免恢复后下一次评估立刻复触）；`COOLDOWN`（人工设置冷静期，请求体可选 `minutes`：1–10080，缺省 240，非法取值 400 `VALIDATION_ERROR`）。响应为 `{"killed": bool, "reason": "...", "triggeredAt": "...", "cooldownUntil": "..."}` 形式（时间字段可为 null）。除人工调用外，日亏损 / 最大回撤严格超上限会**自动触发熔断**（TRIGGER 语义，只允许减仓、需人工 RESET），连亏达到上限自动触发冷静期（§5.3）。**2026-12-05 批次 D 起 TRIGGER 另有执行模式副作用**：熔断「从无到有」触发（人工 TRIGGER 或日亏损 / 回撤自动触发；冷静期不触发、已熔断状态重复 TRIGGER 不重复执行）后，该账户下所有 `AUTO` / `AUTO_LIMITED` 执行模式被**强制改为 MANUAL**，每改一行写一条 `FORCE_MANUAL` 审计（action = `FORCE_MANUAL`，detail 含 reason / from / strategy / instrument）；`RESET` **不恢复**这些模式（安全方向），用户需自行重新开启（见设计 §6.7）。

预检响应：

```json
{"allowed": true, "orderToken": "ot_...", "riskTier": "LOW", "equity": "10000",
 "notional": "4566.27", "margin": "2283.13", "marginUsagePct": "22.83",
 "exposureMultiple": "0.46", "riskPct": "2.00",
 "checks": [{"code":"RISK_LIMIT_BREACH","pass":true,"blocking":true,"detail":"..."}],
 "suggestions": []}
```

`PUT /risk/limits`（2026-12-04 收紧）：覆盖只能比上级更严——USER 的上级是系统默认，ACCOUNT 的上级是「系统默认 ← 用户覆盖」合并结果；三档值都不得大于上级同档，`low ≤ medium ≤ high` 且为正数，action 必须与上级相同，未知键拒绝；违反返回 422 `RISK_LIMIT_BREACH`（message 写明键、档位、给定值、上级上限）。整体替换语义不变。

### 5.1 直接下单的风控行为（2026-12-04 新增）

`PaperService.createOrder`（覆盖 `POST /api/v1/paper/orders` 与 Agent 建单工具）的风控顺序：幂等命中先于一切风控；熔断/冷静期闸门保持原样（消息不变）；其后对**开仓单**执行完整限额评估——与预检同一检查实现（`OrderRiskEvaluator`，source = DIRECT）；**减仓单不评估、直接放行**。PAPER 与 LIVE 都适用；LIVE 原有的 legacy `risk_rules` 检查保留。

上下文缺省口径（直接下单不带计划的计算上下文）：无止损价 → 跳过单笔风险校验；杠杆取账户分仓配置；周期档缺省 → 卫星层（SATELLITE）。权益不为正（0 或负）→ 422「账户权益不为正，禁止开仓」。

不通过返回 422 `RISK_LIMIT_BREACH`，message 为各失败项 `code detail` 用「; 」连接。实测样例：

```
EXPOSURE_LIMIT 单笔敞口 250.0x > 上限 1.0x（MEDIUM）; INSTRUMENT_EXPOSURE_LIMIT 标的敞口 250.0x > 上限 1.0x（MEDIUM）; TOTAL_EXPOSURE_LIMIT 总敞口 250.0x > 上限 2.0x（MEDIUM）; POSITION_CAP 分仓硬顶拦截：ABSOLUTE_CAP_EXCEEDED（已用 0.0 / 上限 8000.0）
```

快照：只有跑了评估才写 `risk_snapshots`（减仓不写）；直接下单被拒时快照以独立事务落库（`allowed=false` 留痕在 422 之后仍在）；payload 带 `source`（PLAN / DIRECT）。

**订单响应新增字段（2026-12-05 批次 D，迁移 V41）**：订单创建响应（`OrderResponse`，`POST /api/v1/paper/orders` 及经同一 `PaperService.createOrder` 的计划执行链路）与订单列表新增 `autoExecuted`（boolean）——仅计划 auto-execute 链路（执行模式 AUTO / AUTO_LIMITED 的自动执行）为 `true`，人工确认执行与直接下单为 `false`；落库为 `orders.auto_executed`（`BOOLEAN NOT NULL DEFAULT FALSE`）。前端订单列表对自动执行的订单显示「自动执行」标记。

### 5.2 内部评估接口（2026-12-04 新增，供执行引擎用）

`POST /internal/v1/risk/evaluate`（`InternalRiskController`）：`SecurityConfig` permitAll，控制器校验请求头 `X-Internal-Token`，与配置 `tradepulse.internal-token`（环境变量 `TRADEPULSE_INTERNAL_TOKEN`）常量时间比较。服务端未配置令牌 → 404；头缺失或不符 → 401；参数非法 → 400 `VALIDATION_ERROR`；账户不存在 → 404；权益不为正 → 422。

请求体（`accountId` 为 `accounts.id` 数字；`source` 缺省 `DIRECT`，取 `SIGNAL|DIRECT|PLAN`。2026-12-05 批次 A 起新增可选扩展字段 `clientOrderId`（信号订单幂等键，≤64 字符，超出截断）、`strategyId`（数字）、`mode`、`interval`——后端已接收：`clientOrderId` 与 `interval` 用于被拦告警（下文）与告警 payload；`strategyId` 与 `mode` 自批次 C 起参与评估：仅 `source = SIGNAL` 且 `mode = LIVE` 时触发策略额度阶梯检查（五个 `LADDER_*` 检查码，§5.4），其它组合原样透传、不参与）：

```json
{"accountId": 1, "instrumentId": "ETH-USDT", "side": "BUY", "qty": "0.5",
 "price": "1895.2", "stop": null, "leverage": null, "period": null,
 "source": "SIGNAL", "clientOrderId": "sig-20261205-000123",
 "strategyId": 7, "mode": "PAPER", "interval": "1h"}
```

响应 200（字段：`allowed`、`reducing`、`riskTier`、`equity`、`notional`、`margin`、`marginUsagePct`、`exposureMultiple`、`riskPct`、`checks`、`suggestions`；数值为字符串）：

```json
{"allowed": true, "reducing": false, "riskTier": "MEDIUM", "equity": "...",
 "notional": "...", "margin": "...", "marginUsagePct": "...",
 "exposureMultiple": "...", "riskPct": null,
 "checks": [{"code": "...", "pass": true, "blocking": true, "detail": "..."}],
 "suggestions": []}
```

无止损时 `riskPct` 为 null；减仓单 `allowed=true`、`reducing=true`、`checks=[]`、指标可为 null；`source = SIGNAL` 不写快照。信号链路缺省口径同 §5.1：无止损价跳过单笔风险、归卫星层；`mode = LIVE` 时另有策略额度阶梯检查（§5.4）。

**信号订单被拦告警（2026-12-05 批次 A）**：`source = SIGNAL` 的评估被拒（存在阻断失败项）时发一条告警事件——失败项含 `LIQUIDITY_GATE` → `LIQUIDITY_GATE_TRIGGERED`（WARN），否则 `RISK_LIMIT_BREACH`（WARN）。eventKey 为 `risk-block:{accountId}:{clientOrderId；为空时 instrumentId@UTC分钟}:{失败项指纹}`（失败项 `code:detail` 拼接取 SHA-256 前 16 位十六进制），同一 eventKey 60 分钟内（进程内节流）只发一次；失败项变化（指纹不同）视为新告警。payload：`accountId`、`instrumentId`、`interval`（请求带了才有）、`side`、`qty`、`price`、`failedChecks`（`[{code, detail}]`）。直接下单 / 计划单被拒不发事件（调用方当场拿到 422）。

### 5.3 账户级三项限额（2026-12-05 批次 A）

`dailyLossPct`（2%/4%/8%）、`maxDrawdownPct`（10%/20%/30%）、`maxConsecutiveLosses`（2/3/5 笔）三行限额自 2026-12-05 起在下单评估（预检 / 直接下单 / 内部评估接口共用 `OrderRiskEvaluator.evaluateCore`，在 `ORDERS_PER_DAY` 之后）与持仓中监控（`PositionRiskMonitor`）生效，检查码分别为 `DAILY_LOSS_LIMIT`、`DRAWDOWN_LIMIT`、`CONSECUTIVE_LOSSES`：

- 日亏损 / 最大回撤**严格超过**上限（等于不触发）→ 自动熔断（只允许减仓，需人工 RESET），检查不通过 message 形如「日亏损 8.12% 超过上限 4%（MEDIUM），已触发熔断」；统一发 `DRAWDOWN_ALERT`（CRITICAL），只在熔断新触发时发一次（见 §6.3）。
- 连亏笔数 **≥** 上限（FIFO 已实现盈亏口径，`ClosedTradeCalculator`；只统计 `streak_reset_at` 之后的平仓）→ 自动触发冷静期至「最近一笔亏损时间 + `tradepulse.risk.cooldown-minutes`（默认 240）」，冷静期内开新仓被 `COOLDOWN` 检查拦截。
- 权益水位（峰值 / 当日基线 / 连亏起点）存 `risk_states`（迁移 V38），UTC 新的一天把当日基线重置为当前权益；人工 RESET 把峰值、当日基线对齐当前权益并把连亏起点置为当前时间。

### 5.4 策略额度阶梯（2026-12-05 批次 C）

**下单检查码**（内部评估接口在 `source = SIGNAL` 且 `mode = LIVE` 时追加于 `LIQUIDITY_GATE` 之后，全部 blocking；直接下单 / 计划单 / 预检 / PAPER 信号不做阶梯检查、不写阶梯状态）：

| 检查码 | 判定 | 典型不通过 detail |
| --- | --- | --- |
| `LADDER_LIVE_GATE` | 组合信号（无 `strategyId`）：`tradepulse.ladder.allow-book-live=true` 放行，默认失败；策略不存在失败；等级 L0 / HALTED 失败（HALTED 附 `note` 暂停原因）；L1–L3 通过 | 「策略阶梯 L0（纸面）：新建策略默认禁止实盘下单，请在策略页确认风险后进入 L1」 |
| `LADDER_NOTIONAL` | 本单名义 / 权益 × 100 ≤ 阶段上限（等于通过） | 「本单名义 … USDT 占权益 …% > 上限 …%（L1 孵化）」 |
| `LADDER_ORDERS_PER_DAY` | 今日（UTC）该策略 LIVE 订单数（`status <> REJECTED`）< 阶段上限 | 「今日该策略已下实盘单 3 笔，上限 3 笔（L1 孵化）」 |
| `LADDER_EXPOSURE` | 本账户内该策略 LIVE 成交订单按标的净数量（ΣBUY − ΣSELL）的绝对值 × 价格（标记价，取不到用最近成交价）汇总 / 权益 ≤ 上限；L3 直接通过（敞口按账户风险等级限额） | 「策略实盘净敞口 … USDT 占权益 …% > 上限 …%」 |
| `LADDER_DAILY_LOSS` | 该策略今日（UTC，按平仓时间）LIVE 已实现盈亏（按账户分别 FIFO 后汇总）亏损 % ≤ 上限 | 「该策略今日实盘已实现盈亏 … USDT（亏损 …% > 上限 …%）」 |

任一限额失败时响应 `suggestions` 附建议（如「策略处于 L1 孵化期：单笔名义 ≤ 1% 权益、每日 ≤ 3 笔；可在策略页查看阶梯进度」）；对 L1–L3 记评估计数（`attempts` / `blocks`，供拒绝率与「连续被拦降级」，REQUIRES_NEW、失败只记日志）。限额档位（全部按下单账户权益的百分比）：L1 单笔 ≤ 1%、日 3 笔、敞口 ≤ 1%、日亏 ≤ 1%；L2 = 5% / 10 / 5% / 2%；L3 = 20% / 20 / 按账户风险等级（不设策略级敞口上限）/ 4%。

**阶梯接口**（属主限定：非属主 / 平台内置策略 / 不存在一律 404）：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/strategies/{publicId}/ladder` | 当前阶梯状态；无状态行按 L0 惰性创建 |
| `POST` | `/strategies/{publicId}/ladder/confirm` | 人工确认进入 L1（请求体 `{"acknowledgedRisk": true}`）；成功返回与 GET 相同结构 |

GET / confirm 成功响应（`level` 为 `L0|L1|L2|L3|HALTED`；数值字段为 JSON 数字、时间字段为 ISO-8601 UTC 字符串；示例为人工确认后立即查询 L1 的真实形态）：

```json
{"level": "L1", "enteredAt": "2026-12-05T10:00:00Z",
 "attempts": 0, "blocks": 0, "consecutiveDemotions": 0,
 "confirmedBy": 2, "confirmedAt": "2026-12-05T10:00:00Z", "note": "人工确认进入 L1",
 "limits": {"orderNotionalPct": 1, "ordersPerDay": 3, "exposurePct": 1, "dailyLossPct": 1},
 "progress": {"closedTrades": 0, "requiredTrades": 60, "stageDays": 0, "requiredDays": 28,
              "meanReturnPct": 0, "tStat": 0, "sharpe": 0, "drawdownPct": null,
              "rejectionRate": 0, "consecutiveLosses": 0, "todayRealizedPnl": 0,
              "promotable": false,
              "unmet": ["实盘平仓样本 0/60 笔不足", "当前阶段 0/28 天不足",
                        "期望值需 > 0 且 t > 1.96（当前均值 0%，t=0）", "权益数据缺失，无法核实回撤"]},
 "events": [{"fromLevel": "L0", "toLevel": "L1", "reason": "人工确认进入 L1",
             "createdAt": "2026-12-05T10:00:00Z"}]}
```

字段口径：`limits.exposurePct` 为 null 表示该阶段不设策略级敞口上限（L3）；L3 的 `progress.requiredTrades` / `requiredDays` 为 null（无下一级）；L0 / HALTED 的 `requiredTrades` / `requiredDays` 按「进入 L1 后」的 L1 → L2 要求填、`promotable` 恒为 false；`drawdownPct` 可为 null（主账户缺失，无法核实回撤）；`rejectionRate` 为百分数 `blocks / attempts × 100`（无评估时 0）；`unmet` 为空列表表示自动晋级条件全部满足（与定时评估同一判据）；`events` 为最近 20 条迁移事件（id 降序），自动晋级 / 降级与人工确认都落事件。

错误：confirm 未勾选 → 400 `VALIDATION_ERROR`「进入 L1 前必须勾选风险确认（acknowledgedRisk=true）」；当前不是 L0 / HALTED → 409 `CONFLICT`「策略已在阶梯中（当前 L1）」（message 带当前等级）。连续降级计数在人工确认时**不清零**（只有自动晋升清零）。

**策略列表 / 详情**：`GET /api/v1/strategies` 与 `GET /api/v1/strategies/{publicId}` 响应新增 `ladderLevel` 字符串字段（无状态行 / 平台策略为 `"L0"`）。

## 6. 提醒

### 6.1 渠道（类型以代码为准）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-channels` | 列表（配置脱敏）；行内带 `supported` 字段（当前仅飞书两类为 `true`；存量 `WECOM_GROUP` / EMAIL / SMS 行 kind 原样、`supported=false`） |
| `POST` | `/alert-channels` | 新建；`kind` 仅支持 `FEISHU_WEBHOOK` / `FEISHU_APP`（`AlertChannelKinds` 为类型单一事实来源；无 `WECHAT_MP` 等）。`WECOM_GROUP` → 400 `VALIDATION_ERROR`，message「企业微信已下线，请改用飞书自定义机器人或飞书自建应用」；EMAIL / SMS → 400，message「渠道类型仅支持 FEISHU_WEBHOOK / FEISHU_APP（EMAIL / SMS 暂无投递实现，已停止新增；企业微信已下线）」；创建成功返回 200 |
| `PATCH` | `/alert-channels/{publicId}` | 修改配置/启停；带非空且不支持的 `kind`（`WECOM_GROUP` / EMAIL / SMS）→ 400（文案同上）；支持的 `kind` 行为不变（不修改渠道类型） |
| `DELETE` | `/alert-channels/{publicId}` | 删除 |
| `POST` | `/alert-channels/{publicId}/test` | 测试发送；已下线 / 不支持的存量类型（`WECOM_GROUP` / EMAIL / SMS）→ 400 |

**渠道类型收敛（2026-12-05 企微下线）**：`AlertChannelKinds` 是类型单一事实来源，只有 FEISHU_WEBHOOK / FEISHU_APP 有投递实现；`WecomWebhookClient` 已删除。存量 `WECOM_GROUP` 渠道投递时**安全跳过**（不记失败、不产生发送记录，提醒日志备注「已忽略已下线渠道：…」）；告警规则里引用已下线渠道的 id 被安全忽略（不清空——清空会变成「发给全部启用渠道」）。迁移 `V42__alert_wecom_retired.sql` 把存量 `WECOM_GROUP` 行置为停用（`enabled=false`，幂等）；物理删除由运维脚本 `tradepulse-bootstrap/scripts/retire_wecom_alert_channels.sh` 执行：先把 WECOM 渠道全字段导出 CSV，完整性检查通过后在单事务里删除，可重复执行。数据库 CHECK 约束保持五类不变（收窄约束时 PostgreSQL 会校验存量行，库里已有 EMAIL / SMS / WECOM_GROUP 记录会让迁移失败），停用后的历史行仍合法存在。

**配置加密（2026-12-04 修订，已完成并验收）**：渠道 `config` 入库时用 `SecretCrypto`（AES-GCM）加密，存储格式带 `enc:v1:` 前缀标记（`AlertChannelCrypto`）；只在投递与渠道客户端使用时解密；接口脱敏基于解密后内容（解密失败显示「***（配置无法解密）」）；存量明文行在应用启动后一次性幂等加密（`AlertChannelConfigMigrator`）；密钥不写日志。

创建（飞书自建应用）：

```json
{"kind": "FEISHU_APP", "name": "策略告警群",
 "config": {"appId": "cli_xxx", "appSecret": "***", "chatId": "oc_xxx"},
 "enabled": true}
```

### 6.2 规则

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-rules` | 当前规则 |
| `PUT` | `/alert-rules` | 批量替换 |

### 6.3 事件（站内信）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/alert-events?level=&unread=true&page=` | 列表 |
| `GET` | `/alert-events/unread-count` | 未读角标 |
| `POST` | `/alert-events/{publicId}/read` | 标记已读 |
| `POST` | `/alert-events/read-all` | 全部已读 |
| `GET` | `/alert-events/{publicId}` | 详情 |

事件类型（2026-12-05 与产生点对齐）：

| 已实现（有产生点） | 未实现（无产生点） |
| --- | --- |
| `SIGNAL_CREATED`、`ORDER_FILLED`、`ORDER_REJECTED`、`RISK_LIMIT_BREACH`（熔断触发时；2026-12-05 起也用于距强平缓冲）、`SL_TP_TRIGGERED`、`RISK_LEVEL_CHANGED`、`DRAWDOWN_ALERT`、`DAILY_REPORT`、`LIQUIDITY_GATE_TRIGGERED`（信号被拦时）、`LADDER_PROMOTED`、`LADDER_DEMOTED`（策略阶梯晋级 / 降级） | `ORDER_SUBMITTED`、`POSITION_CAP_REACHED`、`PERMISSION_CHANGED`、`DIRECTION_VETOED`、`REVERSAL_WATCH` |

**2026-12-05 批次 A / 批次 B / 批次 C 新增事件的级别、eventKey 与 payload**（事件层按 eventKey + 规则静默窗口去重聚合；止损止盈 / 距强平另有监控进程内的事件级去重，见产生点列。中文名映射见告警页：日亏损/回撤告警、风险等级变化、止损/止盈触发、每日报告、流动性闸门触发、策略阶梯晋级、策略阶梯降级）：

| 事件 | 级别 | eventKey | payload | 产生点 |
| --- | --- | --- | --- | --- |
| `DRAWDOWN_ALERT` | CRITICAL | `drawdown:{accountId}:{检查码}:{yyyyMMddHH}`（UTC 小时桶；检查码 `DAILY_LOSS_LIMIT` / `DRAWDOWN_LIMIT`） | `accountId` | 日亏损 / 最大回撤严格超上限且熔断**新触发**时发一次（§5.3）；熔断已存在时超限持续不重发 |
| `RISK_LEVEL_CHANGED` | 升到 HIGH 为 CRITICAL，其余 WARN | `risk-level:{accountId}:{from}:{to}:{yyyyMMdd}`（UTC） | `accountId` | 持仓中监控发现生效风险等级与上次观察值不同（首次观察不算） |
| `SL_TP_TRIGGERED` | WARN | `sl-tp:{accountId}:{instrumentId}:{kind}`（`STOP_LOSS` / `TAKE_PROFIT`） | `accountId`、`instrumentId`、`interval`（SCALP→5m、INTRADAY→1h、SWING→4h、POSITION→1d，取不到按 1h）、`planPublicId`、`kind` | 持仓中监控发现标记价越过最近一次 EXECUTED 计划的止损 / 止盈价；**只告警不自动平仓**；事件级去重：条件持续期间同计划同类型只报一次 |
| `DAILY_REPORT` | INFO | `daily-report:{accountId}:{yyyy-MM-dd}`（UTC 日期） | `accountId`、`date`、`closedTrades`、`wins`、`realizedPnl`、`orderCount`、`openPositions` | 每日 00:10 UTC（`tradepulse.position.daily-report-cron`）对昨日创建过订单的账户各发一条；无订单不发 |
| `LIQUIDITY_GATE_TRIGGERED` | WARN | `risk-block:{accountId}:{clientOrderId；为空时 instrumentId@UTC分钟}:{失败项指纹}` | `accountId`、`instrumentId`、`interval`、`side`、`qty`、`price`、`failedChecks` | 内部评估接口（source = SIGNAL）被拒且失败项含 `LIQUIDITY_GATE`（§5.2；失败项不含时发 `RISK_LIMIT_BREACH` WARN，eventKey 相同规则），60 分钟节流 |
| `RISK_LIMIT_BREACH`（距强平缓冲） | CRITICAL | `liq-buffer:{accountId}:{instrumentId}` | `accountId`、`instrumentId`、`interval`（`1h`） | 持仓中监控：仅 LIVE 且杠杆 > 1，不利变动 ≥ 80% ×（1/杠杆 − 0.5%）；事件级去重，缓冲恢复后清除 |
| `LADDER_PROMOTED` | INFO | `ladder:{strategyId}:{toLevel}:{yyyyMMdd'T'HHmm}`（UTC 分钟） | `strategyId`、`fromLevel`、`toLevel` | 阶梯定时评估满足全部晋级条件（样本 ≥ 60/120、阶段 ≥ 28 天、EV > 0 且 t > 1.96、回撤 ≤ 6%/10%、夏普 ≥ 1.0 仅 L2→L3、拒绝率 < 5%，§5.4）；发给策略属主，正文带原因与晋级后限额 |
| `LADDER_DEMOTED` | WARN（目标为 HALTED 时 CRITICAL） | `ladder:{strategyId}:{toLevel}:{yyyyMMdd'T'HHmm}`（UTC 分钟） | `strategyId`、`fromLevel`、`toLevel` | 定时评估先判降级：连亏 ≥ 3/4/5、今日亏损 % 超上限、回撤 > 6%（L2）/ > 15%（L3）、连续被拦 ≥ 3 次，任一命中降一档；连续两次降级 → HALTED 并归零计数；正文带原因与降级后限额 |

**告警快照图（路径更正）**：实际为 `GET /api/v1/chart-snapshots?instrumentId=&interval=&bars=&entry=&stop=&target=`（服务端渲染，返回 `image/png`）；原契约的 `GET /alert-events/{publicId}/snapshot.png` 不存在。

## 7. 执行模式

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/execution-modes?accountPublicId=` | 当前各维度配置 |
| `GET` | `/execution-modes/list` | **已实现，原契约未写**。账户的模式列表 |
| `PUT` | `/execution-modes` | 切换（`MANUAL/AUTO/AUTO_LIMITED`） |

```json
{"accountPublicId": "...", "strategyPublicId": null, "instrumentId": null,
 "mode": "AUTO_LIMITED", "limits": {"maxNotionalPerOrder": "500", "maxAutoOrdersPerDay": 10},
 "acknowledgedRisk": true}
```

约束（实现状态）：切到 `AUTO*` 需 `acknowledgedRisk=true` 且写审计；**长线档（`POSITION`）的限制在自动执行时生效**（`POST /position-plans/{publicId}/auto-execute` 返回 422 `AUTO_NOT_ALLOWED_FOR_PERIOD`），切换本身不拒绝。2026-12-05 批次 D 起「熔断期间强制 `MANUAL`」与「连续被拒自动降级」**已实现**（见设计 §6.7）：熔断触发（冷静期除外）把该账户所有 `AUTO*` 行强制改为 MANUAL（RESET 不恢复）；连续 ≥ `tradepulse.execution.auto-max-consecutive-rejections`（默认 3）次自动单被风控拒绝把「账户 + 标的」行（无则账户默认行）强制改为 MANUAL 并发 WARN 告警。`strategyPublicId` 维度自 2026-12-05 信号计划（§1.3）起被使用：信号计划的派发按「账户 × 策略 × 标的」逐级回退选择本表的执行模式行。

**订阅执行配置 `qty` 可选（2026-12-05）**：`PATCH /api/v1/strategy-subscriptions/{id}` 与执行配置接口里，执行配置的固定数量 `qty` 改为**可选**——不传或空白时 `execution_json` 不写 `qty` 键；传了则校验规则不变（正数、按资产类别校验等）。信号计划链路（§1.3）的手数由仓位计算按风险预算得出，不读 `qty`；显式 `qty` 只被 Python `legacy` 路由（仅回滚用）按旧语义使用，`legacy` 路由下 `qty` 缺省的订阅会跳过不下单。

## 8. 事件总线与推送

- 事件来源：**数据库轮询**（`SignalAlertPoller` / `OrderAlertPoller`，默认 30 秒一轮，游标持久化在 `alert_cursors`；`OrderAlertPoller` 每个订单只观察一次，之后的状态变化不再触发订单告警）。原设计的 `pg_notify` 内部通道**未实现**。
- 外部渠道投递：失败重试**最多 5 次**（2026-12-05 起与需求 A7 对齐，`AlertDispatcher.MAX_ATTEMPTS=5`，退避 1s/3s/9s、9s 封顶）。
- 前端轮询（30s）读 `/alert-events?unread=true`；`/ws/alerts` 未实现。
- 时延说明：30 秒轮询达不到需求 §3.5 的 P95 ≤ 5 秒。

## 9. 错误码（以 `ErrorCode.java` 为准）

| code | HTTP | 状态 |
| --- | --- | --- |
| `VALIDATION_ERROR` | 400 | 使用中（参数校验、`NO_STOP`、`riskLevel` 过宽、`leverage` 非法等；2026-12-05 起含渠道已下线类型与 EMAIL / SMS 拒绝（§6.1）、DEEPCOIN verify 拒绝（§12）、畸形 JSON 请求体「请求体不是合法的 JSON」） |
| `ZONE_NOT_FOUND` / `ZONE_STATE_INVALID` / `ZONE_NOT_EDITABLE` | — | **已定义、无接口使用**（zones 未实现） |
| `ORDER_TOKEN_INVALID` | 400 | 使用中（令牌失效/已用/过期/与计划不匹配/绑定项不一致） |
| `POSITION_CAP_REACHED` | 422 | 已定义；预检内部检查码 `POSITION_CAP` 阻断时以 `RISK_LIMIT_BREACH` 返回 |
| `ABSOLUTE_CAP_EXCEEDED` | 422 | 已定义（锁仓单测路径） |
| `RISK_LIMIT_BREACH` | 422 | 使用中（预检不通过、执行复核、限额覆盖违规） |
| `DIRECTION_VETOED` | — | **已定义、无接口使用**（权限闸门未实现） |
| `LIQUIDITY_GATE_BLOCKED` | 422 | 已定义；预检 `LIQUIDITY_GATE` 阻断实际以 `RISK_LIMIT_BREACH` 语义返回 |
| `AUTO_NOT_ALLOWED` | 422 | 使用中（`MANUAL` 模式下 auto-execute） |
| `AUTO_NOT_ALLOWED_FOR_PERIOD` | 422 | 使用中（`POSITION` 档 auto-execute） |
| `PROTECTION_FAILED` | — | **已定义、无接口使用**（裸仓兜底未实现，M6） |
| `CHANNEL_TEST_FAILED` | 502 | 使用中（渠道测试发送失败） |
| `CONFLICT` | 409 | 使用中（非审批状态执行、结论不允许时审批、**计划已过期**——2026-12-05 起 `execute` / `auto-execute` 遇过期 APPROVED 计划先置 EXPIRED 再返回，见 §1.2） |

注：`ENTRY_OUTSIDE_ZONE`、`STOP_DISTANCE_DEVIATION`、`CONCENTRATION`、`CORRELATION`、`MARGIN_CAP`、`CASH_SUFFICIENT`、`MIN_QTY`、`MIN_NOTIONAL` 是校验**检查码**（出现在 checks 里），不是错误码，不在 `ErrorCode` 枚举中。`LIMIT_LIVE_NOT_ENABLED` 在 Java 侧（`PaperService.createOrder`，LIVE 限价单）使用——以 400 `VALIDATION_ERROR` 的 message 形式返回，不是独立错误码。

## 10. 兼容与迁移

- 新增接口不改变现有 `/api/v1/signals`、`/orders`、`/paper`、`/risk-rules` 的语义；**`risk_rules` 未扩展**——旧四字段限额在 LIVE 提交阶段继续生效，与本轮限额矩阵两套并存。
- PAPER 与 LIVE 对限额矩阵走同一检查实现：2026-12-04 起计划预检、直接下单（开仓单）与信号链路（经内部评估接口，见 §5.2）共用 `OrderRiskEvaluator`；直接下单与信号链路无 `orderToken`。`risk_rules` 旧四字段限额在 LIVE 提交阶段继续生效（见上条）。
- 图表分支的 `chart-studies` 接口不变；区域自动落库（M5）未实现，`zones` 表未建。
- 数据库迁移实际为 V30–V44（V38 `risk_states` 跟踪列、V39 `position_plans` 生命周期列、V40 `strategy_ladder_states` / `strategy_ladder_events`（§5.4）、V41 `orders.auto_executed`（§5.1 订单响应新增字段）、V42 存量企微渠道停用（§6.1）、V43 `position_plans` 信号来源列 + `execution_task_cursors` / `shadow_orders` 两表（§1.3 / §1.4）、V44 深币误标 ACTIVE 连接回退 PENDING（§12），见设计 §10）。
- **运维脚本（2026-12-05，`tradepulse-bootstrap/scripts/`）**：`cleanup_test_data.sh` + `cleanup_test_data.sql`（测试数据清理：前缀识别、默认 dry-run、`--apply` 需确认、`TEST_DATA_PREFIXES` 可覆盖前缀）；`check_orphans.sql`（11 项软引用孤儿只读巡检，可定期执行）；`retire_wecom_alert_channels.sh`（存量企微渠道导出 CSV 后单事务物理删除）。
- **信号执行路由环境变量**：Python 引擎 `TRADEPULSE_SIGNAL_EXECUTION_ROUTE`（默认 `plan`，`legacy` 仅回滚，§1.3）；后端 `TRADEPULSE_SIGNAL_PLAN_ENABLED`（默认 `true`，关闭后停止生成信号计划，§1.3）。部署时后端与 Python 必须一同升级。

## 11. 策略组合成员移除（2026-12-05 新增）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `DELETE` | `/api/v1/strategy-books/{publicId}/members/{strategyPublicId}` | 从组合移除单个成员策略，成功返回 **204**；组合不存在或该策略不在组合中 → **404**；非本人组合 → **403**；UUID 非法 → **400**；允许移除到最后一个成员。既有「整表替换成员」接口（`PUT` 成员列表）不变 |

前端策略组合页成员旁提供「× 移除」按钮，删除前二次确认。

## 12. 交易所连接 DEEPCOIN 校验（2026-12-05 修正）

- `venue=DEEPCOIN` 可创建连接（`POST /api/v1/exchange/connections`），但 `POST /api/v1/exchange/connections/{publicId}/verify` 对 DEEPCOIN **直接返回 400 `VALIDATION_ERROR`**，message「深币（DEEPCOIN）暂不支持连通性校验：适配器待 M6 接入，连接保持待校验」——不发网络请求、不改连接状态。此前的通用 ping 会把 DEEPCOIN 误当 OKX 地址并误标 `ACTIVE`。
- 迁移 `V44__deepcoin_connections_unverified.sql` 把被误标的存量行（`venue='DEEPCOIN' AND status='ACTIVE'`）改回 `PENDING` 并写 `last_error`（其它 venue 不受影响）。
- 深币实盘下单适配器**未实现**（D8 / M6 范围）；前端对 DEEPCOIN 连接禁用「校验」按钮并显示说明。
