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
| `POST` | `/position-plans/{publicId}/execute` | `APPROVED → EXECUTED`；需 `orderToken`；返回 `orderPublicId`；执行时带计划的 stop / leverage / period 再评估一次（source = PLAN）。**计划已过期**（`expiresAt` 早于当前时间）→ 先置 EXPIRED 再返回 **409 `CONFLICT`**（见下）。**2026-12-15 起**：带 `trade_task_id` 的计划在开新仓前核验交易状态与信号时效，交易已关闭 / 已暂停 / 信号早于交易本次生效时间 → 409 `CONFLICT`（先写 `executionNote`，状态不变）；`clientOrderId` 幂等返回的既有订单已 CANCELLED / REJECTED → 409 `CONFLICT` 且计划置为终态 REJECTED（见下） |
| `POST` | `/position-plans/{publicId}/reject` | `DRAFT → REJECTED`，需 `reason` |
| `DELETE` | `/position-plans/{publicId}` | 仅 `DRAFT/REJECTED/EXPIRED` 可删 |
| `POST` | `/position-plans/{publicId}/auto-execute` | **已实现，原契约未写**。按当前执行模式自动执行：模式为 `MANUAL` → 422 `AUTO_NOT_ALLOWED`；周期档为 `POSITION` → 422 `AUTO_NOT_ALLOWED_FOR_PERIOD`；额度（`AUTO_LIMITED` 上限）或内部预检不通过 → 422 `RISK_LIMIT_BREACH`；计划为 DRAFT 时先升 APPROVED，同样记录审批人与 `expiresAt`；计划已过期同样 409 `CONFLICT`。**2026-12-15 起**：开新仓前同样受交易状态 / 信号时效守卫约束，交易已关闭 / 已暂停 / 信号早于交易本次生效时间 → 409 `CONFLICT`（先写 `executionNote`，不计入连拒降级计数）。**2026-12-05 批次 D（连拒降级）**：模式检查通过后凡 `RISK_LIMIT_BREACH` 拒绝（额度超限、预检不通过、执行时熔断 / 冷静期拦截）按「账户 + 标的」记一次连续拒绝（进程内计数，24 小时过期、重启清零，成功自动下单清零；「计划结论不允许」发生在模式检查之前不计数；`AUTO_NOT_ALLOWED`、令牌无效、409 过期等不计），连续 ≥ `tradepulse.execution.auto-max-consecutive-rejections`（默认 3）次时该执行模式被**强制改为 MANUAL**（优先「账户 + 标的」行、否则账户默认行）并发 WARN 告警，**响应仍是原 422 `RISK_LIMIT_BREACH`**；已降为 MANUAL 后再调用返回 422 `AUTO_NOT_ALLOWED`。自动执行成功的订单带 `autoExecuted=true`（见 §5.1 订单响应新增字段） |

执行请求（实际字段只有 `orderToken`；原契约的 `mode`、`clientRequestId` 未实现）：

```json
{"orderToken": "ot_..."}
```

**令牌绑定与执行复核（2026-12-04）**：预检签发的 `orderToken` 绑定标的、方向、数量、入场价；执行时逐项核对，不一致返回 400 `ORDER_TOKEN_INVALID`。令牌 5 分钟有效、原子消费、一次有效。执行时重新读取风控状态：熔断或冷静期内返回 422 `RISK_LIMIT_BREACH`；计划保存的结论 `allowed` 不为 true 时执行/自动执行返回 422 `RISK_LIMIT_BREACH`。

**审批有效期与过期（2026-12-05 批次 B，迁移 V39）**：`approve` / `auto-execute` 把 DRAFT 升为 APPROVED 时写 `expiresAt = 审批时间 + tradepulse.position.plan-ttl-hours`（默认 24 小时）；存量计划 `expiresAt` 为空视为不过期。`execute` 遇到已过期的 APPROVED 计划：状态先以独立事务置为 `EXPIRED`（409 回滚也不丢），再返回 409 `CONFLICT`；响应体形如：

```json
{"code": "CONFLICT", "message": "计划已过期（审批后 24 小时内有效），请重新计算并审批"}
```

（message 中的小时数随配置 `tradepulse.position.plan-ttl-hours` 变化。）后台配套两个定时任务：过期扫描把已过期的 APPROVED 置为 EXPIRED（`tradepulse.position.plan-expire-scan-millis` 默认 300000，每批 200）；订单回退核对（`tradepulse.position.plan-order-reconcile-millis` 默认 30000）扫最近 7 天的 EXECUTED 计划，订单 REJECTED → 写 `executionNote`「订单被拒：<原因>；已回退为待执行，需重新预检」并把状态回退为 APPROVED（已过期则 EXPIRED）；订单 CANCELLED（含存量 APPROVED 计划指向 CANCELLED 订单的清理由同一任务第二趟完成）→ 写 `executionNote`「订单已撤销：<取消原因或 订单已取消>；计划不再执行，不会补单」并置为终态 REJECTED（已过期则 EXPIRED），两趟均键集分页、幂等。

**开仓守卫与撤单终态（2026-12-15，F-07 / F-08）**：`execute` / `auto-execute` 对带 `trade_task_id` 的计划在建立开仓单前核验交易状态与信号时效，被拦截时先以独立事务把原因写入 `executionNote`（`execute` 拦截保持计划 APPROVED，`auto-execute` 预检拦截保持 DRAFT 计划为 DRAFT），返回 409 `CONFLICT`：交易不存在「关联交易不存在，未执行计划」；交易已关闭「交易已关闭，未执行计划：关闭前的信号计划不再开仓」；交易已暂停「交易已暂停（原因 <reason>），未执行计划：请先恢复交易，恢复前的信号计划不再开仓」（`ACCOUNT_FROZEN` 时为「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓」）；信号 bar 收盘早于交易本次生效时间（最近一次 ENABLED / RESUMED 日志，缺省回退交易创建时间）「信号早于交易本次生效时间（<effectiveAt>），未执行计划：请等待新的信号计划」。无 `trade_task_id` 的手动计划与反向只平仓分支不受该守卫影响；`approve` 不校验交易状态。事务顺序：执行事务在守卫处锁定交易行（悲观行锁，保持到执行事务结束）；关闭、开启、编辑（patch）、删除（delete）与账户冻结先锁定同一交易行（冻结锁该账户全部开启中的交易，按 id 升序）再改状态或撤单，锁顺序统一为「交易行优先」。因此关闭 / 冻结先提交时执行返回 409，执行先建单时等待中的关闭 / 冻结会看到并撤销该订单。**账户级串行（2026-12-16，F-10）**：账户冻结与交易开启 / 恢复（含按原因批量恢复）按账户串行，两路径在事务首部先取同一 PostgreSQL 事务级咨询锁（`AccountMembershipLock`）再按「交易行优先」加锁；冻结先提交则等待中的开启 / 恢复在取锁后刷新账户并返回 422 `ACCOUNT_FROZEN`，开启 / 恢复先提交则冻结的暂停名单包含该交易并联动暂停。冻结按取锁并锁定交易行后的最新 `enabled` 状态确定暂停名单与审计暂停数（已关闭交易不写 `ACCOUNT_FROZEN`，已删除交易行跳过）。采用咨询锁而非 `accounts` 行锁，是因为撮合引擎同事务先更新 `orders` 再更新 `accounts`，避免反向行锁顺序引入死锁。`clientOrderId` 幂等返回的既有订单为 CANCELLED / REJECTED 时不标记 EXECUTED：写 `executionNote`「原订单已<撤销|被拒>，未重复下单；计划不再执行」并以独立事务把计划置为终态 REJECTED，返回 409 `CONFLICT`「原订单已<撤销|被拒>，未重复下单：请等待新的信号计划或重新计算」。**入口与候选语义（2026-12-16，第 10 轮）**：`GET /api/v1/trade-tasks` 触发存量懒迁移导入，导入交易直接为开启状态，与同账户的冻结、开启、恢复按账户咨询锁串行；账户冻结期间首次导入的交易为暂停（`enabled=true`、`pauseReason=ACCOUNT_FROZEN`，日志 `IMPORTED` 后追加 `SUSPENDED`），解冻后仍需显式恢复；列表请求可能短暂等待同账户进行中的冻结、开启或恢复事务完成。`POST /api/v1/trade-tasks/resume-by-reason` 的 `resumed` 只统计真正恢复成功的交易：候选清单选取后已被关闭、已恢复或已删除的交易直接跳过，既不出现在 `resumed` 也不出现在 `failed`，不产生 `ENABLED` / `RESUMED` 等日志；冻结仍生效时恢复该交易仍返回失败项 `ACCOUNT_FROZEN` 并计入 `failed`。冻结与删除并发时，若冻结选取的交易已被删除，冻结正常提交并跳过该交易，新事务读回账户为 `FROZEN`，其余开启交易照常暂停、撤单与计入审计「暂停交易 N 个」。

**冻结时纳入存量订阅（2026-12-16，第 11 轮）**：`POST /api/v1/accounts/{publicId}/freeze` 在提交冻结的同一事务内，把绑定到该账户、尚未进入交易列表的存量运行订阅（订阅 `ACTIVE`、`execution_json.mode ∈ {PAPER, LIVE}`、`accountPublicId` 指向该账户，且没有交易行）导入为 `origin=IMPORTED`、`enabled=true`、`suspendedReason=ACCOUNT_FROZEN` 的交易并写 `IMPORTED`、`SUSPENDED` 两条日志；导入异常时整笔冻结回滚；并发为同一订阅创建交易撞唯一键时返回 409 `CONFLICT`「交易正在被并发创建，请刷新后重试冻结」并整笔回滚。冻结审计的暂停交易总数包含冻结时导入的存量订阅（total = 冻结前已存在的开启交易暂停数 + 本次冻结导入数 M）：total > 0 时输出「；暂停交易 {total} 个（解冻后不自动恢复）」，M > 0 时再追加「；其中冻结时导入存量订阅 {M} 个」；任何情况下不再出现「暂停交易 0 个」，M = 0 时与第 10 轮文案完全一致。此后 `GET /api/v1/trade-tasks` 列表展示这些交易为 `PAUSED`、`pauseReason=ACCOUNT_FROZEN`（来源 `IMPORTED`、`enabled=true`），重复查询与并发首次查询幂等、不产生重复交易或日志，冻结后解冻仍保持暂停直到显式 `resume-by-reason` 恢复。旧订阅入口在写入后为运行态（`status=ACTIVE` 且 `execution_json.mode ∈ {PAPER, LIVE}` 且带 `accountPublicId`）时对目标账户取账户咨询锁并刷新：账户 `FROZEN` 时 `PATCH /api/v1/strategy-subscriptions/{publicId}` 与 `PUT /api/v1/strategy-subscriptions/{publicId}/execution` 返回 HTTP 422，响应体为：

```json
{"code":"VALIDATION_ERROR","message":"ACCOUNT_FROZEN","messageZh":"账户已冻结，暂不能开启自动交易，请先解冻账户"}
```

`mode=OFF`、`status=PAUSED` 等非运行态写入以及绑定到未冻结账户仍返回 200；解冻后原请求恢复 200。

**无交易归因的存量信号计划（2026-12-17，第 12 轮）**：冻结前生成、`trade_task_id` 为空但带 `subscription_id` 的信号计划，开仓前会按订阅认领同用户同账户的当前交易，与自带归因的计划适用相同检查。`POST /api/v1/position-plans/{publicId}/auto-execute`：交易已关闭返回 409 `CONFLICT`「交易已关闭，未执行计划：关闭前的信号计划不再开仓」；交易已暂停返回 409「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：请先解冻账户并恢复交易，恢复前的信号计划不再开仓」（其它暂停原因替换为通用「交易已暂停（原因 X），未执行计划：请先恢复交易，恢复前的信号计划不再开仓」）；运行中但信号 bar 收盘早于最近一次 `ENABLED` / `RESUMED` 日志时返回 409「信号早于交易本次生效时间（…），未执行计划：请等待新的信号计划」；被拦截时先以独立事务把原因写入计划的 `executionNote`，计划保持 `DRAFT` 且不建单。自动路径（轮询器新建计划与补派发）：若计划自带交易 ID 或按订阅认领到的当前交易不存在 / 未开启 / 已暂停，不调用自动执行，计划保持 `DRAFT`、`executionNote` 写「交易未开启或已暂停，未自动执行」，并记 `MANUAL` 影子订单（`reasonDetail` 同文案，`tradeTaskId` 为认领到的交易）；交易运行中（含已恢复）进入自动执行，被守卫 409 拦截时 `executionNote` 写「自动执行被拒：<文案>」、记 `AUTO_REJECTED` 影子（`reasonDetail` 为守卫文案）、发布标题「自动执行被拒」的 `ORDER_REJECTED` 告警。人工路径 `POST /api/v1/position-plans/{publicId}/execute`（审批 → `/api/v1/risk/precheck` 取令牌 → 执行）直接返回上述 409 与 `message`，`executionNote` 同步写入，计划保持 `APPROVED`，订单 0。行为边界：从未冻结、从未导入交易的存量订阅照常开仓（订单 `tradeTaskId` 为空）；独立手动计划（无信号 / 无订阅 / 无交易）、其他账户的订阅与已正确归因的计划不受影响；订阅改绑到另一账户后，原账户计划不认领另一账户下的交易；懒导入后从未重新开启的运行中交易不按交易创建时间拦截导入前收盘的计划。

**交易运行诊断的运行态口径（2026-12-17，第 13 轮）**：`GET /api/v1/trade-tasks/{publicId}/diagnosis` 响应结构不变，读取口径扩展为可解释三种运行态：行情停更、策略收盘处理报错（含指标引用失效）、信号陈旧未执行 / 策略运行器尚未处理最新 K 线。事实来源是业务表与按策略评估事实表 `strategy_evaluations`（见第 15 轮补充）。`CANDLE` 取该标的该周期最新一根 K 线（`open_time` 最大）：没有 K 线保持原 WARN；「陈旧」= `now - 最近一根开盘时间 >= 2 × 周期时长`（固定周期 1m/5m/15m/30m/1h/4h/1d/1w，`1M`/`1y` 及未知周期不做新旧判断）时 WARN 「K 线数据陈旧，策略在等待行情：最近一根 K 线 <openTime>，之后已 <分钟数> 分钟没有新 K 线」，hint「行情恢复后只评估新收盘的 K 线；停更期间的旧 K 线不会补单」，at 为最近一根开盘时间；否则 OK「K 线数据正常：最近一根 K 线 <openTime>」。`RUNNER`（仅当交易已开启、有 K 线、最近一根已收盘、周期时长可判断时评估）读 `execution_task_cursors` 的 `strategy_runner:<instrumentId>:<barInterval>` 进度行（`last_id` = 最近一根已有结论 K 线的开盘 epoch 秒，`updated_at` = 得出结论的时刻）：进度存在且 `last_id < 最新开盘 epoch 秒` → WARN「最新已收盘 K 线 <openTime> 尚未被策略处理（策略运行器中断、启动中或写入失败后待重试）」，hint「恢复后只处理仍在新鲜窗口内的 K 线；停机期间的旧 K 线不补单」，at 为进度行 `updated_at`；进度已到位但 `updated_at` 晚于「该 K 线收盘时间 + `tradepulse.execution.signal-plan-max-age-seconds`（默认 300）」且该 K 线没有信号 → WARN「K 线 <openTime> 在处理时已过新鲜窗口（策略运行器停机、行情停更或补发期间收盘），已按陈旧 K 线处理：不补单」，hint「等待下一根新收盘的 K 线；这根 K 线不会补开订单」，at 为开盘时间；其余不加 `RUNNER`。`SIGNAL` 按序只产出一条：没有任何已收盘 K 线且无信号保持原 WARN「还没有产生信号，交易自然不会下单」；「尚未被策略处理」→ INFO「最新 K 线尚未处理完成，暂无新信号」；K 线陈旧 → INFO「行情停更，策略在等待新 K 线收盘后评估」；最近一根已收盘 K 线有信号 → INFO「最新 K 线 <openTime> 已触发信号（<side>）」，at 为该信号 `createdAt`；进度到位且非按陈旧处理 → 策略 ACTIVE 且 `error_count > 0`、`last_error` 非空时 INFO「最新 K 线 <openTime> 已处理：策略报错，未产生信号」，否则 INFO「行情正常：最新 K 线 <openTime> 已评估，未触发信号（无触发）」；其余（进度未知、最近一根未收盘等）保持原行为（有信号 INFO「最近一次信号已产生」；无信号 WARN）。新增 `STALE_SIGNAL`：按 `created_at` 倒序的最近一条信号既无计划（`existsBySignalId` 为 false）也无影子（`findBySignalId` 为空），且其 K 线收盘时间早于 `now - signal-plan-max-age-seconds` → WARN「最近一次信号未自动执行：其 K 线 <barTime> 的收盘时间早于交易本次生效时间 / 已超出新鲜窗口（<maxAgeSeconds> 秒）；停更、中断或暂停期间的旧信号不补单」，hint「等待恢复后的新信号；复投同一根 K 线不会补单」，at 为收盘时间。`STRATEGY`：非 ACTIVE 保持 BLOCK 并在 message 追加（`last_error` 非空时）「：<last_error 截断 160 字>」；ACTIVE 且 `error_count > 0`、`last_error` 非空时 `STRATEGY` 仍为 OK「策略运行中」，另增 `STRATEGY_ERROR` WARN「策略在最近一次 K 线收盘处理时报错（连续 <errorCount> 次）：<last_error 截断 200 字>」，hint「按报错内容处理策略或它引用的指标；连续 5 次报错后策略会自动暂停」，at 为策略 `updated_at`。其余检查项与 `recentFlow` 不变；诊断服务只读、不写任何表。 runner 的冷启动跳过对正式进程默认开启（300 秒；`RUNNER_COLD_START_MAX_AGE_SEC` 可覆盖，0 为关闭、恢复全量回放）；指标引用失效时 `strategies.last_error` 形如「策略引用的指标「<名称>」不存在（已删除或已改名）」或「…状态为 ERROR，不可用」，并带「（K 线 <开盘时间> 的 <周期> 收盘事件，标的 <instrumentId>）」。（2026-12-18，第 14 轮补充）策略不存在或非 ACTIVE 时（`strategyMissing = strategy == null`，`strategyNotRunning = strategyMissing || !"ACTIVE".equals(strategy.getStatus())`，`strategyDownReason` 为「交易关联的策略不存在」或「策略未在运行（状态 <status>）」），`CANDLE` 陈旧分支为 WARN「K 线数据陈旧：最近一根 K 线 <openTime>，之后已 <N> 分钟没有新 K 线」（hint 不变），`RUNNER` 的 `runnerPending` 分支为 WARN「最新已收盘 K 线 <openTime> 未被处理：<strategyDownReason>，策略运行器不会评估它」（hint 与 at 不变，`runnerSkippedStale` 分支不变），`SIGNAL` 在「未收盘且无信号」原 WARN 之后、`runnerPending` 分支之前新增 WARN：message 为「<strategyDownReason>，不会评估新的 K 线」，后接「；最新已收盘 K 线 <openTime> 未被评估」（`runnerPending`）或「；最新 K 线 <openTime> 在策略停止前已触发信号（<side>）」（已收盘且有信号）或「；最新 K 线 <openTime> 未产生信号」（已收盘且无信号），hint 为「重新创建交易并选择有效策略」（策略不存在）或「处理原因并重新启用策略后，才会评估新收盘的 K 线」，at 为 `openTime`；上述文案不含「已评估」「无触发」。策略 ACTIVE 时 `SIGNAL` / `RUNNER` / `CANDLE` 各分支文案与第 13 轮一致，`STRATEGY` 不变。runner 的进度行按标的记录：该标的没有 ACTIVE 策略、或策略在当根 K 线报错时，收盘事件处理完同样推进进度，所以进度到位不代表该策略评估过这根 K 线；`SIGNAL` 的「已评估」结论只在策略 ACTIVE 时依据进度给出。（2026-12-18，第 15 轮补充）新增按策略评估事实表 `strategy_evaluations`（字段 `strategy_id BIGINT NOT NULL REFERENCES strategies(id) ON DELETE CASCADE`、`instrument_id VARCHAR(64) NOT NULL`、`interval VARCHAR(16) NOT NULL`、`last_bar_open_time TIMESTAMPTZ NOT NULL`、`last_evaluated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()`，主键 `(strategy_id, instrument_id, interval)`，策略删除时级联清理），仅由 `strategy_runner` 写入：runner 对 ACTIVE 策略每次真正处理一根 K 线后按 `(strategy, instrument, interval)` 以 `GREATEST` 单调写入 `last_bar_open_time` / `last_evaluated_at`：`on_bar` 成功（含 FLAT）记结果 `SUCCESS`，`on_bar` 报错记结果 `ERROR`（结果列见第 16 轮补充），非 ACTIVE 期间不写。`GET /api/v1/trade-tasks/{publicId}/diagnosis` 在 `runnerInPlace` 且非按陈旧处理时按第 16 轮行为表判定（事实含最近一次评估结果，见第 16 轮补充）；第 15 轮「事实到位即已评估」的旧口径已被第 16 轮补充取代，同时第 14 轮末尾「`SIGNAL` 的『已评估』结论只在策略 ACTIVE 时依据进度给出」的表述已被第 15 轮补充取代。诊断仍只读（`@Transactional(readOnly = true)`）、不写任何表，其他分支与文案不变。（2026-12-18，第 16 轮补充）按策略评估事实表经新增迁移 `V65__strategy_evaluation_result.sql` 增加 `last_result VARCHAR(16) NOT NULL DEFAULT 'UNKNOWN'`（`CHECK (last_result IN ('UNKNOWN', 'SUCCESS', 'ERROR'))`；升级前既有行按 `UNKNOWN` 结果未知处理，走过渡期文案，最长一个周期后由 runner 自然更新）。runner 仍仅在策略 ACTIVE 且真正执行 `on_bar` 后写入：成功（含 FLAT）写 `SUCCESS`，报错写 `ERROR`；`GREATEST` 保持 `last_bar_open_time` 单调，`last_result` 仅在 `EXCLUDED.last_bar_open_time >= strategy_evaluations.last_bar_open_time` 时覆盖（更新 K 线写新结果，同一根重放取最近一次结果，乱序旧 K 线不回写结果）；非 ACTIVE 不写；写入失败仍为 best-effort，不影响评估 / 信号 / 错误计数 / 资金主路径。诊断保持只读，`SIGNAL` 在 `runnerInPlace && !runnerSkippedStale` 分支按「策略运行中（`STRATEGY OK`）、最新已收盘 K 线 T、T 上无信号」的四行行为表判定：① 无事实，或事实落后于 T，或结果未知（`UNKNOWN`）→ INFO「最新 K 线 `<openTime>` 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单」（hint「等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单」，at 为 `openTime`）；② 事实到 T 且结果 `SUCCESS` → INFO「行情正常：最新 K 线 `<openTime>` 已评估，未触发信号（无触发）」（at 为 `openTime`）；③ 事实到 T 且结果 `ERROR`，策略仍 ACTIVE、`error_count > 0`、`last_error` 非空（未做恢复动作）→ INFO「最新 K 线 `<openTime>` 已处理：策略报错，未产生信号」+ `STRATEGY_ERROR WARN`（at 为 `openTime`，保持第 14 轮口径）；④ 事实到 T 且结果 `ERROR`，报错状态已被恢复动作清除（`resume` 后 ACTIVE / `error_count=0` / `last_error` 为空；或 `addVersion` 转译成功清空 `last_error` 后 `error_count` 任意，含 ERROR→ACTIVE 清零）→ INFO「最新 K 线 `<openTime>` 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单」（hint「无需重复恢复策略；旧 K 线不会补开订单」，at 为 `openTime`；整体 `HEALTHY`、与 `STRATEGY OK` 自洽、不误报「策略未在运行」）。T 上已有信号时仍优先「最新 K 线 `<openTime>` 已触发信号（`<side>`）」；`STRATEGY_ERROR`、`RUNNER`、`CANDLE`、`STALE_SIGNAL`、`LAST_REJECTION`、`TODAY_ORDERS` 及非 ACTIVE（ERROR / PAUSED / DISABLED / 策略不存在）的 `SIGNAL WARN` 与 `STRATEGY BLOCK` 文案不变；诊断不改评估、信号生成、开仓校验或资金路径，不补开陈旧订单。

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

不通过返回 422 `RISK_LIMIT_BREACH`，message 为各失败项「检查中文名 + detail」用「; 」连接
（2026-12-08 起，需求 §16.0：不向用户暴露英文检查码；`OrderRiskEvaluation.checkNameZh` 覆盖
`KILL_SWITCH` 熔断状态、`COOLDOWN` 冷静期、`RISK_LIMIT_BREACH` 单笔风险、`EXPOSURE_LIMIT`
单笔敞口、`INSTRUMENT_EXPOSURE_LIMIT` 标的敞口、`TOTAL_EXPOSURE_LIMIT` 总敞口、
`POSITION_CAP` 分仓额度、`ORDERS_PER_DAY` 每日下单次数、`DAILY_LOSS_LIMIT` 日亏损上限、
`DRAWDOWN_LIMIT` 最大回撤上限、`CONSECUTIVE_LOSSES` 连亏上限、`LIQUIDITY_GATE` 流动性闸门与
五个 `LADDER_*` 策略额度检查；未知的码只输出 detail）。实测样例：

```
单笔敞口 250 倍 > 上限 1 倍（中风险）; 标的敞口 250 倍 > 上限 1 倍（中风险）; 总敞口 250 倍 > 上限 2 倍（中风险）; 分仓额度 分仓硬顶拦截：ABSOLUTE_CAP_EXCEEDED（已用 0.0 / 上限 8000.0）
```

同一口径覆盖三处拼接点：直接下单被拒消息（`PaperService`）、计划自动执行预检被拒消息
（`PositionPlanService.autoExecute`）、信号订单被拦告警正文（`SignalBlockAlertService`，
正文 = blockedMessage + 固定后缀；payload 的 `failedChecks` 仍带原码供内部追溯）。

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
| `SL_TP_TRIGGERED` | WARN | `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（`STOP_LOSS` / `TAKE_PROFIT`） | `accountId`、`instrumentId`、`interval`（SCALP→5m、INTRADAY→1h、SWING→4h、POSITION→1d，取不到按 1h）、`planPublicId`、`kind` | 持仓中监控发现标记价越过最近一次 EXECUTED 计划的止损 / 止盈价；**只告警不自动平仓**；事件级去重：按持仓行隔离，条件持续期间同持仓同类型只报一次（同计划多持仓不合并） |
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

**执行模式上限清除语义（2026-12-24，R36-3 / F-105）**：`PUT /api/v1/execution-modes` 的 `maxNotionalPerOrder` 区分「未提供」（请求体缺该 key，保持旧值）与「显式 null/空串」（清空该行旧上限）；交易开启或开启中编辑同步执行模式行时，若任务 `maxNotionalPerOrder` 为空则显式清空共享行旧值。计划阶段收敛与自动执行期 `AUTO_LIMITED` 检查统一取生效执行模式行与任务上限的较小者。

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
| `CONFLICT` | 409 | 使用中（非审批状态执行、结论不允许时审批、**计划已过期**——2026-12-05 起 `execute` / `auto-execute` 遇过期 APPROVED 计划先置 EXPIRED 再返回；2026-12-15 起含交易已关闭 / 已暂停 / 信号早于交易本次生效时间，以及既有订单已 CANCELLED / REJECTED 的重执，见 §1.2） |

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

## 13. 模拟盘持仓实时视图与清理（2026-12-07 新增，需求 §16.4 / §16.6）

持仓数据仍由 Python 执行引擎在成交时写入 `positions` 表（现货口径：卖出须有持仓、数量回零删行）；
本节在其上提供只读的实时持仓视图（现价 / 市值 / 浮动盈亏 / 止损止盈 / 成交来源）、
以「减仓卖单」实现的平仓，以及仅限测试账户的强制删除入口，全部动作写审计。

### 13.0 迁移 V45 与测试账户回填

`V45__paper_positions_live_and_cleanup.sql`：

- `accounts` 新增 `test_account BOOLEAN NOT NULL DEFAULT FALSE`。为 TRUE 的模拟账户允许
  「强制删除持仓」「连同持仓删除账户」（需求 §16.6；系统没有管理员角色，故用显式标记代替）。
- **存量回填（有意为之，让 8 月接口测试遗留的测试账户能在界面上直接清理）**：`mode='PAPER'`
  且名称命中测试前缀（`^(e2e-|chart-ref-|test|smoke-|pytest-)`，忽略大小写）/ 含「测试」/
  名为 `agent-paper` / 空串的账户置 `test_account = TRUE`；真实账户不受影响。
- 新表 `paper_audits(user_id, account_public_id, account_name, action, detail, created_at)`，
  两个索引 `(user_id, created_at DESC)`、`(account_public_id)`。**不用 `execution_audits`**：
  它对账户 `ON DELETE CASCADE`，账户删除后无法回溯；本表以 public_id 快照引用账户、无外键，
  账户删除后行保留。

### 13.1 持仓增强（`GET` / `PATCH /api/v1/paper/accounts/{publicId}` 的 `positions[]`，字段只增不改）

```json
{
  "instrumentId": "CN:SPOT:000019.SZ",
  "quantity": "1400",
  "avgPrice": "6.357142857142857143",
  "instrumentName": "深粮控股",
  "side": "LONG",
  "markPrice": "6.35",
  "markPriceSource": "CANDLE",
  "marketValue": "8890",
  "unrealizedPnl": "-10.0000000000000002",
  "unrealizedPnlPct": "-0.1124",
  "currency": "CNY",
  "stopPrice": null,
  "targetPrice": null,
  "sourceFillCount": 7,
  "firstFillAt": "2026-09-23T08:11:06Z",
  "lastFillAt": "2026-11-05T08:12:04Z",
  "source": "FILLS"
}
```

- `markPrice`：**最新价口径**（2026-12-08 起，需求 §16.4 随行情刷新）——在该标的的
  5m / 15m / 1h / 4h / 1d 五个周期里取 **open_time 最新**的一根 K 线收盘价（open_time 相同取
  周期更细的）。查询实现为「每个周期各取最新一根（各自走
  `(instrument_id, interval, open_time DESC)` 索引），再在返回的几行里取其中最新」——
  不能写成跨周期 `IN + ORDER BY open_time DESC`：那会丢弃索引有序性、把命中周期的全部
  K 线取出来排序（生产实测单标的 8517 行 / 119 ms；改写后 0.315 ms）。持仓接口前端每
  3 秒轮询一次。盘中新 K 线到来即刷新，
  不再是「有日线取日线」的旧口径。取不到「最新价」时回退**估值口径** markPrice
  （1d → 1h，供权益 / 风控 / 仓位上限，两口径分离），再取不到回退 `avgPrice` 且
  `markPriceSource = "AVG_PRICE"`（有 K 线时为 `"CANDLE"`，来源标记不新增枚举值，
  两种口径的差异由前端在悬停说明里解释）。
- `marketValue = quantity × markPrice`；`unrealizedPnl = (markPrice − avgPrice) × quantity`；
  `unrealizedPnlPct = unrealizedPnl × 100 ÷ (avgPrice × quantity)`，保留 4 位小数（HALF_UP），
  除数为 0 时为 `"0"`。金额 / 价格沿用 `stripTrailingZeros` 的字符串口径。
- `instrumentName`：标的库名称，标的不存在时 null；`side`：`LONG`（数量 ≥ 0）/ `SHORT`；
  `currency`：账户币种。
- `stopPrice` / `targetPrice`：同账户同标的**最近一次 EXECUTED 计划** `input` 的 `stop` / `target`
  （与持仓中监控同源）；没有计划或字段缺失为 null。
- `sourceFillCount` / `firstFillAt` / `lastFillAt`：该账户该标的的成交统计（fills 经 orders 关联）；
  无成交记录为 `0` / null / null，且 `source = "LEGACY"`（历史或导入数据）；有成交为 `"FILLS"`。
- 增强只作用于账户详情类接口（`GET` / `PATCH` 账户、`PUT` test-account）；
  **`GET /accounts`（列表）不做增强**（行情图账户下拉频繁调用），但同样新增 `testAccount` 字段。
- `AccountSummaryResponse` 与 `AccountDetailResponse` 均新增 `testAccount: boolean`。

### 13.2 标记测试账户

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `PUT` | `/api/v1/paper/accounts/{publicId}/test-account` | 请求体 `{"testAccount": true}`（`@NotNull`），返回 200 与 `AccountDetailResponse` |

- 非本人账户 → **403** `messageZh「无权访问该账户」`；账户不存在 → **404**；body 缺字段 → 400。
- 写审计 `TEST_ACCOUNT_MARK` / `TEST_ACCOUNT_UNMARK`。

### 13.3 平仓（创建减仓卖单）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close` | 请求体 `{"price": "6.35", "quantity": "1400"}`（两字段都可省略），返回 **201** 与 `OrderResponse` |

- `quantity` 缺省为全部持仓；`price` 缺省为现价（与持仓现价同一「最新价」口径，见 §13.1；
  取不到再退估值口径 1d → 1h），仍取不到则 **400**
  `messageZh「无法获取现价，请指定平仓价格」`。
- 行为：走既有 `POST /api/v1/paper/orders` 流程创建一笔 `SELL` 订单（`mode=PAPER`、
  `orderType=MARKET`、`autoExecuted=false`），由执行引擎撮合成交后持仓自动消失（模拟盘市价单
  按订单自带价格成交，故必须带 price）。熔断 / 冷静期与限额矩阵对减仓（SELL 且有持仓）放行，
  平仓不受账户熔断影响。
- 错误（错误体含 `messageZh`）：
  - 非本人账户 → **403**「无权访问该账户」；账户 / 持仓不存在 → **404**「该账户没有这个标的的持仓」；
  - 数量超过持仓 → **400**「平仓数量不能超过持仓数量」；
  - A 股（CN_STOCK）数量不是 100 的整数倍 → **400**「A 股平仓数量必须是 100 股的整数倍」；
  - 价格非正数 → **400**（如「price 必须 > 0」）；
  - 同标的已有一笔 NEW 状态的平仓单 → **409**「已有一笔平仓单在等待成交，请稍候」。
- 校验顺序：账户 → 持仓 → 数量上限 → A 股手数 → 价格 → 重复平仓 → 下单。
- `instrumentId` 含冒号（如 `CN:SPOT:000019.SZ`），前端做 URL 编码，后端 `@PathVariable` 接收。

### 13.4 强制删除持仓（仅测试账户）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `DELETE` | `/api/v1/paper/accounts/{publicId}/positions/{instrumentId}` | 成功返回 **204** |

- 非测试账户 → **403** `messageZh「只有测试账户可以强制删除持仓。请先把账户标记为测试账户，或改用「平仓」」`；
  持仓不存在 → **404**「该账户没有这个标的的持仓」；非本人 → **403**「无权访问该账户」。
- 直接删除 `positions` 行，**不调整 cash**（不结算盈亏）；写审计 `POSITION_FORCE_DELETE`
  （detail 含标的、数量、均价、删除前现金）。

### 13.5 删除账户（含 force）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `DELETE` | `/api/v1/paper/accounts/{publicId}?force=true` | `force` 缺省或 false 时行为同既有删除；`force=true` 连同持仓删除账户，**仅测试账户** |

- 既有行为不变的 409 文案更新：仍有持仓时
  `messageZh「账户仍有持仓（N 条）：请在持仓列表逐个「平仓」后再删除；测试账户可以勾选「连同持仓一起删除」」`；
  NEW 订单 409 文案不变。
- `force=true`：非测试账户 → **403**
  `messageZh「只有测试账户可以连同持仓一起删除账户。请先把账户标记为测试账户，或先逐个「平仓」」`；
  测试账户 → 204，对每条持仓写审计 `POSITION_FORCE_DELETE`，再写一条 `ACCOUNT_FORCE_DELETE`
  （detail 含账户名、现金、持仓条数、订单条数），然后走既有删除流程（组合 / 订阅 / 遗留策略软引用
  清理、订单与成交删除、账户删除）。**跳过「仍有持仓」检查，不跳过 NEW 订单检查**；不结算现金。

### 13.6 审计查询

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/v1/paper/audits?accountPublicId=&page=0&size=20` | 返回 `{items, page, size, total}` |

- 只返回当前用户自己的审计（系统无管理员角色），按 `created_at` 倒序（`id` 为稳定次序）；
  `accountPublicId` 可省略（返回该用户全部）；`size` 缺省 20、上限 100、下限 1；`page` 从 0 起。
- `items[]` 字段：`id`、`accountPublicId`、`accountName`（操作时的账户名快照）、`action`
  （`TEST_ACCOUNT_MARK` / `TEST_ACCOUNT_UNMARK` / `POSITION_FORCE_DELETE` / `ACCOUNT_FORCE_DELETE`）、
  `detail`、`createdAt`。

### 13.7 后端实现落点（2026-12-07）

- `paper/service/PaperPositionViewService`：持仓增强视图（现价 / 盈亏 / 止损止盈 / 成交来源）；
- `paper/service/PaperPositionService`：平仓与强制删除持仓；
- `paper/service/PaperAuditService` + `paper/domain/PaperAudit` + `paper/repo/PaperAuditRepository`：
  审计写入与分页查询；
- `paper/service/PaperService`：`getAccount` / `updateAccount` 产出增强持仓、
  `deleteAccount(principal, publicId, force)`、`markTestAccount`；
- 既有公共方法签名不变（`deleteAccount` 两参重载保留转发）。

## 14. 提醒事件筛选、分面与理由详情（2026-12-07 新增，需求 §16.7）

### 14.1 列表接口 `GET /api/v1/alert-events`

既有端点扩展查询参数（全部可选、可任意组合；既有 `unread` / `level` / `page` / `size` 语义不变）：

| 参数 | 说明 |
| --- | --- |
| `unread` | boolean，缺省 false；为 true 时只返回未读 |
| `level` | `INFO` / `WARN` / `CRITICAL`；非法 → **400**（messageZh「提醒级别不合法：…，只支持 INFO / WARN / CRITICAL」） |
| `eventType` | 事件类型码，精确匹配（如 `SIGNAL_CREATED`） |
| `market` | 资产类别 `CN_STOCK` / `CRYPTO`；非法 → **400**（messageZh「市场类型不合法：…，只支持 CN_STOCK / CRYPTO」） |
| `instrumentId` | 标的代码，精确匹配（如 `CN:SPOT:000019.SZ`，注意 URL 编码冒号） |
| `from` / `to` | ISO-8601 时间点（如 `2026-12-01T00:00:00Z`）；`from` 含、`to` 不含（`created_at >= from AND created_at < to`）；非法 → **400**（messageZh「时间格式不合法：…，请使用 ISO-8601 格式」） |
| `q` | 搜索词，对 `title` / `body` 不区分大小写模糊匹配；去首尾空白后为空视为不过滤；超过 100 字符截断到 100 |
| `page` | 缺省 0；负数 → **400** |
| `size` | 缺省 20、上限 200；负数 → **400** |

参数非法一律 400 `VALIDATION_ERROR`，错误体含中文 `messageZh`。

响应：

```json
{
  "items": [ { "publicId": "…", "eventType": "ORDER_FILLED", "level": "INFO",
               "title": "已成交 买入 000019.SZ", "body": "数量 200 @ 6.17",
               "status": "SENT", "attempts": 0, "deliveryNote": null, "aggregatedCount": 1,
               "readAt": null, "createdAt": "2026-12-07T03:20:11Z",
               "instrumentId": "CN:SPOT:000019.SZ", "assetClass": "CN_STOCK",
               "detail": { "trigger": "订单全部成交",
                           "facts": [ { "label": "成交数量", "value": "200", "time": null },
                                      { "label": "成交价", "value": "6.17 CNY", "time": null },
                                      { "label": "信号时间", "value": null, "time": "2026-12-06T08:30:00Z" } ],
                           "source": "账户「主账户」· A 股模拟",
                           "suggestedAction": "到模拟盘查看持仓",
                           "links": [ { "kind": "paper", "label": "查看持仓", "accountPublicId": "…" } ] } } ],
  "page": 0, "size": 20, "total": 57, "unreadCount": 12,
  "facets": {
    "levels":      [ { "value": "INFO", "count": 10 } ],
    "eventTypes":  [ { "value": "SIGNAL_CREATED", "count": 40 } ],
    "markets":     [ { "value": "CRYPTO", "count": 30 } ],
    "instruments": [ { "value": "CN:SPOT:000019.SZ", "label": "深粮控股", "count": 12 } ]
  }
}
```

- `Event` 视图在既有字段基础上**追加** `instrumentId`、`assetClass`（可为 null）、
  `detail`（可为 null）；既有字段与含义不变（历史事件两列可为 null）。
- `title` 读取时按已知的历史格式改写为中文（标题是落库文本，历史行不改；见 §14.4）。
- `total` = 与列表分页**完全同口径**（全部筛选条件、**含 `unread`**、不含分页）下的条数
  ——`unread=true` 时 `total` 即未读条数，前端按它算总页数；`unreadCount` = 除 `unread`
  外其它筛选条件都生效时的未读条数（不受 `unread` 参数影响）。
- `facets` 分面语义（标准分面）：每个维度的计数 = **除该维度自身的筛选外**、其余筛选条件
  都生效时的分组计数。例如带 `level=CRITICAL` 查询时，`levels` 分面仍给出全部级别的计数
  （供筛选器显示每个级别各多少条），而 `eventTypes` / `markets` / `instruments` 只统计
  CRITICAL 事件。`instruments` 按计数倒序取前 50，`label` 取 `instruments.name`
  （查不到用代码本身）；某维度没有数据时给空数组。分面计数与 `total` / `unreadCount`
  一并先按当前用户过滤，越权不可见。

### 14.2 `detail` 理由详情

读取列表时按 payload + 关联实体（订单 / 账户 / 信号 / 策略 / 标的）现算，**不落库、不改历史事件**；
页内对同一 id 的关联实体查询做缓存。结构：

| 字段 | 说明 |
| --- | --- |
| `trigger` | 触发条件，一句人话 |
| `facts` | 关键数值数组 `{label, value, time}`；`label` 中文、`value` 已格式化（数字去尾零：`200.000000000000000000` → `200`；金额带币种；倍数用「倍」不用 `x`），`time` 为 ISO-8601 时刻字符串（可空）——有 `time` 的条目 `value` 为 null，前端按浏览器本地时区格式化（目前只有「信号时间」） |
| `source` | 来源：策略 / 规则 / 账户 / 订单；兜底为事件类型的中文名（11 种事件的叫法与前端 `ALERT_EVENT_TYPE_LABELS` 的 zh 一致），未知类型「系统提醒」，不输出事件码 |
| `suggestedAction` | 建议动作，一句 |
| `links` | 语义化深链数组；**后端不拼前端路由**，元素 `{kind: "market" \| "paper" \| "position" \| "strategy", label, instrumentId?, interval?, accountPublicId?, strategyPublicId?}`，前端自行拼路由 |

各类型组装规则：

- **`SIGNAL_CREATED`**（payload `{signalId, instrumentId, interval}`）：查信号得到策略名与方向。
  trigger「策略在 K 线收盘后给出交易信号」；facts：策略、标的、周期、方向（买入 / 卖出）、
  信号时间（`time` 字段，前端本地时区格式化）；source「策略「X」」；suggestedAction「到行情图
  查看信号位置，或用「策略仓位」按它生成方案」；links：`market`（instrumentId + interval）。
  信号 / 策略查不到走兜底（source 显示事件中文名「信号创建」，不输出 `signalId` 等内部 ID）。
- **`ORDER_FILLED` / `ORDER_REJECTED`**（payload `{orderId}`）：查订单与账户。
  trigger「订单全部成交」/「订单被拒绝」；facts：账户、标的、方向、成交数量、成交价（FILLED）/
  委托价（REJECTED）、金额（数量 × 价格，带币种）、是否自动执行（是 / 否）、
  拒绝原因（仅 REJECTED；已知英文原因映射中文：`insufficient cash` → 现金不足、
  `insufficient position` → 持仓不足、`quantity must be positive` → 数量必须为正数、
  `CN_STOCK quantity must be a positive multiple of 100` → A 股数量必须是 100 股的整数倍、
  `RISK_MAX_ORDER_VALUE` → 单笔订单金额超限、`RISK_MAX_ORDERS_PER_MINUTE` → 每分钟下单次数超限、
  `RISK_MAX_POSITION_VALUE_PER_INSTRUMENT` → 单标的持仓金额超限、
  `RISK_MAX_TOTAL_POSITION_VALUE` → 总持仓金额超限；未知值原样返回）；
  source「账户「X」· A 股模拟 / 加密货币模拟」；suggestedAction「到模拟盘查看持仓」/
  「检查现金与持仓后重试；仍失败请查看账户限额」；links：`paper`（accountPublicId）。
  订单查不到走兜底。
- **风控类**（`RISK_LIMIT_BREACH` / `DRAWDOWN_ALERT` / `RISK_LEVEL_CHANGED` / `SL_TP_TRIGGERED` /
  `LIQUIDITY_GATE_TRIGGERED` / `LADDER_PROMOTED` / `LADDER_DEMOTED` / `DAILY_REPORT`）：
  payload 的键用一张「键 → 中文标签」字典渲染 facts；未知键直接跳过（不把英文字段名输出给用户）；
  `planPublicId` / `signalId` 这类对用户无意义的内部 ID 也不输出（账户入口由 `accountId` 的
  深链提供）。字典收录（按各产生点实际 payload）：`accountId` → 账户（解析出账户名）、
  `instrumentId` → 标的、`interval` → 周期、`strategyId` → 策略（解析出策略名）、
  `side` → 方向、`qty` → 数量、`price` → 价格、`ruleCode` → 触发规则、`failedChecks` → 触发规则、
  `checks` → 触发规则、`usagePct` → 保证金占用、`exposure` → 敞口（单位「倍」）、`riskPct` → 单笔风险、
  `drawdownPct` → 回撤、`lossPct` → 日亏损、`consecutiveRejections` → 连续被拒次数、
  `consecutiveLosses` → 连续亏损笔数、`lastReason` → 最近原因（已知英文映射中文）、
  `fromLevel` → 变化前等级、`toLevel` → 变化后等级（`LOW/MEDIUM/HIGH` → 低 / 中 / 高）、
  `kind` → 类型（`STOP_LOSS` → 止损 / `TAKE_PROFIT` → 止盈）、`date` → 日期、
  `closedTrades` → 平仓笔数、`wins` → 盈利笔数、`realizedPnl` → 已实现盈亏、
  `orderCount` → 订单数、`openPositions` → 持仓数。
  `failedChecks` / `checks` 的 detail 句子里残留的原始记号一并人话化（规则与前端
  `humanizeDetail` 一致）：`LOW/MEDIUM/HIGH` → 低风险 / 中风险 / 高风险、
  `SCALP/INTRADAY/SWING/POSITION` → 剥头皮 / 短线 / 波段 / 长线、`R:R` → 盈亏比、
  `1.5x` → `1.5 倍`。
  trigger 取事件标题，读取时与列表标题同一套人话化（先按已知历史格式改写、再把残留记号
  `MEDIUM` / `1.5x` / `R:R` 转中文，2026-12-08 起——落库文本不改，与列表口径一致）；
  suggestedAction 按类型：
  限额触发 →「检查持仓与限额，必要时减仓」；日亏损 / 回撤 →「当日交易已被暂停，请评估是否继续」；
  止损止盈 →「价格已触及止损 / 止盈位，请确认持仓」；流动性闸门 →「该标的当前流动性不足或不在
  交易时段，信号未执行」；阶梯 →「到策略页查看额度变化」；日报 →「查看当日交易汇总」。
  links：`position`（有 accountId 时，label「查看持仓」）。
- **其它 / 兜底**（类型未知或关联数据查不到）：trigger = 事件标题（读取时同样人话化）；
  facts 用同一张字典渲染
  payload；source = 事件类型中文名（未知类型「系统提醒」，不输出事件码）；
  suggestedAction「查看相关页面了解详情」；links 空。

### 14.3 迁移 V46 与回填规则

`V46__alert_events_filters.sql`（幂等，可重复执行）：

- `alert_events` 新增 `instrument_id VARCHAR(64)`、`asset_class VARCHAR(32)`；
- 回填（对非法 JSON 安全，不做无保护的 `::jsonb` 强转，用正则从文本取值）：
  1. `instrument_id` ← payload 里的 `"instrumentId":"…"`；
  2. 订单类事件 `instrument_id` ← `orders.instrument_id`（payload 里 `"orderId"` 为数字或字符串；
     提取串先校验 `^[0-9]{1,18}$` 再经 CASE 转 bigint——超长纯数字串 / 非数字串安全跳过，
     不会让启动迁移报错）；
  3. `asset_class` ← `instruments.asset_class`（按 `instrument_id` 关联；关联不到且 payload 有
     `accountId` 时经 `accounts.asset_class` 补，同样带 1–18 位数字校验的 CASE 防护）；
- 索引：`(user_id, instrument_id, created_at DESC)`、`(user_id, event_type, created_at DESC)`。

### 14.4 事件写入补全与文案

- 事件落库的唯一公共入口 `AlertEventService.publish` 统一补全 `instrument_id` / `asset_class`
  （payload 带 `instrumentId` 直接取；只有 `orderId` 查订单取标的；`asset_class` 优先按标的查
  `instruments`，取不到经 payload `accountId` 取 `accounts.asset_class`；解析失败不影响写入）。
- **新事件标题全中文**（需求 §16.7）：`OrderAlertPoller` →「已成交 买入 000019.SZ」/
  「订单被拒 卖出 ETH-USDT」；`SignalAlertPoller` →「买入 · 000768.SZ 1d」。方向用中文、
  标的用**短码**（按冒号分段 ≥ 3 段时取最后一段，如 `CN:SPOT:000019.SZ` → `000019.SZ`；
  其余原样）；信号正文策略名为空时兜底「未命名策略」；正文数字去尾零（不再出现 36 位小数）、
  拒绝原因映射中文。既有历史行（标题是落库文本）不改。
- **历史标题读取时改写**：`title` 在读取侧按两种已知的历史格式改写，其余原样——
  `BUY · CN:SPOT:000768.SZ 1d` → `买入 · 000768.SZ 1d`（方向不分大小写，标的取短码）；
  `订单被拒 BUY CN:SPOT:000019.SZ` → `订单被拒 买入 000019.SZ`。新格式的中文标题不匹配
  这两种格式，原样返回。

## 15. 仓位计算：结构化调整建议与校验口径（2026-12-07 新增，需求 §16.0 / §16.3 / §16.5）

`POST /api/v1/position-plans/calculate` 的 `verdict` 在既有 `allowed` / `checks` / `suggestions`
之外**追加** `adjustments`（可选调整建议）；既有键与含义不变，计划落库的 verdict JSON 同样追加
`adjustments` 键（`POST /position-plans` 保存的快照）。

### 15.1 `verdict.adjustments` 结构与「每条检查二选一」约定

```json
{"kind": "LEVERAGE", "check": "LIQ_BUFFER", "value": "9"}
```

- `kind`：`LEVERAGE` / `STOP` / `TARGET`。`LEVERAGE` 的 `value` 是 1–10 的整数字符串（前端直接
  替换杠杆输入）；`STOP` / `TARGET` 的 `value` 是价格字符串，按 8 位小数输出（前端直接替换
  止损 / 止盈输入框）。
- `check`：产生该建议的检查码（如 `LIQ_BUFFER` / `RISK_TIER_MATCH` / `RR_MIN` / `CASH_SUFFICIENT`）。
- **每种 kind 至多一条**（前端只取第一条）：多条检查产出同一种 kind 时，按「套回建议后剩余
  阻断条数最少、其次与当前值差最小」保留一条。
- **每条未通过的阻断检查二选一**：要么有一条结构化建议（其 `check` 即该检查码），要么在
  `suggestions` 里有一条文字建议——同一条检查不会两者都给；全部通过时 `adjustments` 为空表。
- 每个候选都经过**模拟验证**：把修改后的参数套回整条计算链（止损推导 → 仓位 → 全部检查项），
  只有当「未通过的阻断检查条数」比原来**严格减少**时才输出；候选参数导致计算抛异常的直接丢弃。
  没有可行候选时不给结构化建议，由 `suggestions` 的文字兜底。

### 15.2 各检查的取值规则

| 检查码 | kind | 取值规则 |
| --- | --- | --- |
| `LIQ_BUFFER` | `LEVERAGE` | 在 1–10 里穷举（不含当前值），取「使本检查通过」且按 15.1 择优的一个；没有则不给 |
| `LIQ_BUFFER` | `STOP` | 仅限非区域止损模式（区域止损的止损价由区域边界推导，前端没有可直接替换的输入）：`新止损幅度 = 强平缓冲上限 × 0.98`，按当前杠杆换算成价格并向入场价方向取整到 8 位小数；模拟不过依次用 0.95、0.90 重试，仍不过不给 |
| `RISK_TIER_MATCH` | `LEVERAGE` | 只有「敞口超过等级上限」这一半失败时给（穷举规则同上，目标本检查通过）；「单笔风险超过上限」的一半不给结构化建议，只给文字（降杠杆救不了止损距离） |
| `RR_MIN` | `TARGET` | `入场价 ± \|入场价 − 实际止损\| × 周期最小盈亏比`（做多向上、做空向下——远离入场价的方向取整到 8 位小数）；实际止损对区域止损模式取推导出的止损价 |
| `CASH_SUFFICIENT` | `LEVERAGE` | 在当前杠杆 +1 到 10 里穷举，规则同上 |
| `MIN_QTY` / `MIN_NOTIONAL` | — | 只给文字建议（最小下单量 / 最小名义卡点无法用杠杆或换价解开）。`MIN_QTY` 不通过时说明句为「算出来的数量 X，取整后 Y，小于最小下单量 Z」——把理论数量与整手取整后的数量都摆出来（A 股默认整手会把不足一手的数量——如 67.62 股——向下取整成 0，只显示「数量 0 < 最小下单量 100」用户无法理解卡点，2026-12-08 起按 §16.3「每个数字可解释」展开）；通过时保持「数量 X ≥ 最小下单量 Y」。说明句里的数量按显示格式输出（`Decimals.qtyText`，2026-12-08 起）：最多 4 位小数、去尾零、整数不带 `.0`——如「算出来的数量 54.5455，取整后 0，小于最小下单量 100」；接口 `computed` 的 `qty` / `theoreticalQty` 仍是 8 位程序格式，不受影响 |

文字建议（`suggestions`）全部说人话：不出现枚举原码（`LOW/MEDIUM/HIGH`、`SCALP/…`）、
不出现 `x` 与 `R:R` 记号（倍数写「倍」，`R:R` 写「盈亏比」）。

### 15.3 盈亏比按 4 位小数显示精度比较（口径调整）

后端返回的盈亏比本来就是 4 位小数（`computed.rr` 走 `Decimals.multiple`），但校验此前用
全精度比较——界面把入场 / 止损 / 止盈取整到 10 位有效数字显示后，出现「显示 2.5 与 2.5 一致
却被按 2.49999995 < 2.5 拦截」的走查实测问题。2026-12-07 起：盈亏比**四舍五入到 4 位小数
（HALF_UP）后 ≥ 周期下限（同样取 4 位小数）**即通过，`checks` 的说明句显示的就是这两个取整值，
不会出现「X < X」。与前端本地判断同一口径（`apps/web/src/features/markets/positionZone.ts`
的 `meetsMinRr`）。

### 15.4 A 股默认整手与最小下单量

执行引擎对 A 股要求数量是 100 股的正整数倍。计算接口此前只有请求显式传 `qtyStep` / `minQty`
才按手取整与检查最小数量，前端仓位区与信号计划都不传，算出的 67.62 股、140 股会通过全部校验、
下单时才被引擎拒绝。2026-12-07 起：请求**未显式传 `qtyStep` / `minQty`** 且计划所属账户是
A 股账户（`assetClass = CN_STOCK`，按请求的 `accountPublicId` 查账户）时，默认
`qtyStep = 100`、`minQty = 100`——67.62 股被 `MIN_QTY` 拦下、167.62 股被取整成 100 股。
显式传了就以请求为准；账户查不到（含 `accountPublicId` 缺省 / 非法 / 不存在）不抛异常、
不套默认值，保持计算接口原有宽松行为。信号计划走同一入口，自动受益。

### 15.5 信号计划的止盈取整方向

信号计划轮询器（§1.3）的止损 / 止盈推导调整口径：先把入场价、止损价各自取整到 8 位小数，
再从**取整后的**两者推止盈；推导出的止盈按**远离入场价**的方向取整（做多向上 `UP`、
做空向下 `DOWN`，8 位小数），保证取整后「盈利距离 ÷ 止损距离 ≥ 周期最小盈亏比」恒成立。
此前推导用未取整的止损距离算止盈、再各自四舍五入到 8 位，取整后的盈亏比有一半概率略低于
周期下限，计划被 `RR_MIN` 拦截记成影子单（端到端自动下单时灵时不灵）。payload 自带且在盈利
一侧的止盈保持现状（四舍五入到 8 位）——它低于下限是信号本身的问题，照旧由 `RR_MIN` 拦截。
`LIVE` 影子单的推导随之变成「取整后的值」（与计划链路同一函数，规则不漂移）。

### 15.6 校验文案口径（需求 §16.0）

`checks[].detail` 与 `suggestions[]` 面向普通用户：风险等级与周期档一律中文标签
（低风险 / 中风险 / 高风险；剥头皮 / 短线 / 波段 / 长线，与前端 `RISK_LEVEL_LABELS` /
`PERIOD_TIER_LABELS` 一致），倍数统一写「倍」，`R:R` 写「盈亏比」，`MIN_QTY` 说明句见 §15.2
（不通过时「算出来的数量 X，取整后 Y，小于最小下单量 Z」，2026-12-08 起），`MARGIN_CAP`
收敛说明句统一用「数量」不说「手」（如「理论数量 X 需 …% 占用，已按上限收敛到 Y」）。
风控预检 / 下单风控（§5）、加仓检查与持仓监控产生的提醒（等级变化标题 / 正文用
`RiskTier.labelZh()` 与「倍」；强平缓冲正文「杠杆 N 倍」）同批改齐。
历史事件落库文本不改：提醒列表 / 详情读取时对标题与正文再套一层记号人话化——标题先
`humanizeTitle`（两种已知历史格式）再 `humanizeCodes`，正文直接 `humanizeCodes`，理由详情的
「触发条件」取人话化后的标题（与列表标题同一口径，2026-12-08 起，§14.2）——历史行里
残留的 `MEDIUM` / `1.5x` / `R:R` 按同一套规则转中文；`eventKey` 等结构化键保留原码。
