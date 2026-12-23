# 持仓保护 REST 与内部接口契约

> 日期：2026-12-23（第 30 轮返修，PIR `2026-12-13-001-crypto-trade-lifecycle`；初稿 2026-12-22 第 28 轮）
> 状态：第 30 轮返修后的契约（对齐 `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/` 与 Python 保护执行器实现）。**AC-7 保持 `UNVERIFIED`；真实执行开关默认关闭；触发单创建字段为 CCXT 字段 + `clOrdId`（真实交易所是否接受未验证）；真实 Deepcoin 触发单行为未在真实环境验证。**
> 关联设计：[持仓保护设计](../specs/2026-12-22-position-protection-design.md) · [AC-7 验收清单](../specs/2026-12-22-ac7-acceptance-checklist.md)
> 约束：所有示例为占位假数据（UUID、订单号、单号、金额均为伪造）；文档不包含任何真实凭据、账户信息或签名。

## 0. 通用约定

- 业务接口使用 `Authorization: Bearer <accessToken>`；未认证返回 **401**。
- 内部接口使用请求头 `X-Internal-Token`（常量时间比较 `tradepulse.internal-token`）；未配置令牌 **404**，缺失/空白/错误 **401**（没有 403 分支）。
- 错误信封沿用既有格式：

```json
{"code":"CONFLICT","message":"PROTECTION_STATE_INVALID","messageZh":"当前状态不允许 REARM：ATTACHED"}
```

`messageZh` 可空（为空时省略）。`code` 为 `ErrorCode` 枚举名（如 `VALIDATION_ERROR`、`UNAUTHORIZED`、`NOT_FOUND`、`CONFLICT`），`message` 为稳定原因码或英文/中文描述，`messageZh` 为中文说明。
- 时间：ISO-8601 UTC（如 `2026-12-22T00:00:00Z` 或带毫秒）；金额/数量：去尾零十进制字符串（如 `"1029.811"`、`"0"`）；空值 `null`。
- 所有示例中的 UUID 均为占位值。错误分支中的中文 `messageZh` 说明以代码为准，下表给出主要取值。
- 可重试冲突的处理因入口而异：REST 人工动作返回 **409** 并在独立事务落一条 `REJECTED` 审计行（`result` 含 `applied=false, retryable=true`）与 `manual_action_rejected` 事件，不改保护状态、不建单、不写 `fallback_failed`；内部接口返回 **200 `applied=false, retryable=true` 且零持久化**（Python 预插的 `PENDING` 行保持 `PENDING`）。
- 删除保护记录相关接口：存在保护记录时，`DELETE /api/v1/paper/accounts/{publicId}`（含 `force`）、`DELETE /api/v1/exchange/connections/{publicId}`、`DELETE /api/v1/trade-tasks/{publicId}`、`DELETE /api/v1/strategies/{publicId}` 一律返回 **409 `PROTECTION_HISTORY_PRESENT`**（`messageZh="存在真实交易的保护与审计记录，只能归档不能删除"`），不删除任何行（策略删除按策略下订阅/任务的保护行、或策略入场订单的保护行统计，R30 F-76）。计划执行（非本动作接口）的校验错误见 §4 的 `PROTECTION_SIDE_INVALID`/`PROTECTION_PRICE_INVALID`。
- 保护扫描与真实发送前提：只有 `TRADEPULSE_PROTECTION_SCAN_ARMED=true` 且 `real_execution.send_allowed()=true` 同时成立时执行器才扫描；只开保护开关返回 `skipped_not_armed=1`，不进入只观察模式（详见设计文档 §3.2）。

## 1. 读取交易保护列表

`GET /api/v1/trade-tasks/{taskPublicId}/protections`

- 鉴权与归属：登录用户；`TradeTaskQueryService.requireOwned` 校验任务属于当前用户。未认证 401；任务不存在或非本人 **404**（`message="Trade task not found"`，`messageZh="交易不存在"`）。
- 只读，无任何外部写请求；返回该任务全部保护，按保护 `id` 倒序（最新在前）。
- 响应 `200`：`{"items": [ProtectionView, ...]}`；无保护时 `{"items": []}`。

### 1.1 `ProtectionView` 字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `publicId` | UUID string | 保护 publicId |
| `status` | string | `PENDING/ATTACHING/ATTACHED/TRIGGERED/RETRY_WAIT/RETRY_EXHAUSTED/FALLBACK_CLOSE/MANUAL_REVIEW/ALERT_ONLY/CLOSED/VOIDED` |
| `fallbackMode` | string | `FULL_CLOSE` / `ALERT_ONLY` |
| `entryOrderPublicId` | UUID string \| null | 入场订单 publicId |
| `instrumentId` | string | 行情标的（如 `BINANCE:SWAP:BTC-USDT`） |
| `instId` | string | Deepcoin 合约（如 `BTC-USDT-SWAP`） |
| `direction` | string | `LONG` / `SHORT` |
| `entryPrice` | string | 入场价（计划 input.entry） |
| `stopPrice` | string \| null | 止损触发价 |
| `takeProfitPrice` | string \| null | 止盈触发价 |
| `plannedQuantity` | string | 入场订单数量（基础数量） |
| `positionQuantity` | string | 该保护所属任务当前持仓数量合计（`account_id + instrument_id + trade_task_id`，仅 `quantity > 0` 行；Decimal 字符串） |
| `contracts` | string \| null | 执行器按当前持仓换算并持久化的张数（整数） |
| `leverage` | int | 入场杠杆 |
| `retryCount` | int | 已用重试次数 |
| `maxRetries` | int | 最大重试次数（新登记来自 `tradepulse.protection.max-retries`，默认 3） |
| `nextRetryAt` | Instant \| null | 下次重试时间（`RETRY_WAIT`） |
| `nakedSince` | Instant \| null | 裸仓开始时间 |
| `lastNakedAlertAt` | Instant \| null | 最近裸仓告警时间 |
| `cancelRequestedAt` | Instant \| null | 撤腿闩锁时间：既有平仓路径仅在本次平仓将使该任务该标的真实持仓全部归零时置位（部分平仓不置位）；执行器有在途平仓单时据此撤腿等待，无在途平仓单时自愈清除并写 `cancel_latch_cleared` |
| `fallbackOrderPublicId` | UUID string \| null | 兜底全平单 publicId |
| `fallbackRequestedAt` | Instant \| null | 兜底请求时间 |
| `lastError` | string \| null | 最近错误码（如 `LEG_UNKNOWN_TIMEOUT`、`FALLBACK_REJECTED`、`FALLBACK_RETRY_LIMIT`、`FALLBACK_FILLED_ON_ZERO`、`CLOSED_WITH_OPEN_POSITION`、`OVERSELL_DETECTED`、`RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED`） |
| `lastDetail` | string \| null | 最近错误明细 |
| `allowedActions` | string[] | 允许动作列表（静态前置），计算规则见 §5.2 |
| `requiresUnknownLegAcknowledgement` | boolean | 是否存在 `SUBMITTING`/`UNKNOWN`/`CANCEL_UNKNOWN` 腿（R30 F-74）；为 `true` 时 `REARM`/`MARK_RESOLVED` 需带 `acknowledgeUnknownLegs=true` + 非空 `reason`，且 `allowedActions` 不下发这两个动作 |
| `createdAt` / `updatedAt` | Instant | 时间戳 |
| `closedAt` | Instant \| null | 终态时间（`CLOSED`/`VOIDED`） |
| `legs` | LegView[] | 该保护全部代次腿，按腿 `id` 升序 |
| `events` | EventView[] | 最近 20 条审计事件，按事件 `id` 倒序 |

### 1.2 `LegView` 字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `legType` | string | `STOP_LOSS` / `TAKE_PROFIT` |
| `attemptNo` | int | 代次（从 1 递增） |
| `clientOrderId` | string | 14 字符代次客户单号 `TPP`+base36(protectionId,7)+`S`/`T`+base36(attemptNo,3) |
| `orderPublicId` | UUID string \| null | 本地保护腿订单 publicId（被拒/未受理时可为 null） |
| `venueOrderId` | string \| null | 交易所触发单 `ordId` |
| `status` | string | `PENDING/SUBMITTING/OPEN/TRIGGERED/FILLED/CANCEL_PENDING/CANCELLED/REJECTED/UNKNOWN/CANCEL_UNKNOWN` |
| `triggerPrice` | string | 触发价 |
| `contracts` | string | 本腿张数（整数） |
| `baseQuantity` | string | 本腿基础数量（`contracts × ctVal`） |
| `filledContracts` | string | 已成交张数 |
| `avgFillPx` | string \| null | 成交均价 |
| `errorCode` | string \| null | 最近错误码（含人工确认码 `MANUAL_CONFIRMED_NOT_CREATED`/`MANUAL_CONFIRMED_CANCELLED`、`PROVEN_NOT_CREATED`、`RESIDUAL_CANCELLED` 等） |
| `lastError` | string \| null | 最近错误明细 |
| `submittedAt` / `openedAt` / `triggeredAt` / `filledAt` / `cancelledAt` | Instant \| null | 各节点时间 |

注意：`LegView` 不包含 `feeTotal`、`feeCcy`、`realizedPnl`、`side/posSide`、`raw_last_response`（这些在数据库 `protection_legs` 中保留供内部使用/对账；REST 不返回原始交易所回执）。

### 1.3 `EventView` 字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `eventType` | string | 事件类型（归属与词表见 §7） |
| `detail` | object \| null | 事件明细 JSON |
| `actor` | string | `SYSTEM` 或 `user:<userPublicId>` |
| `reason` | string \| null | 原因/错误码（≤500） |
| `createdAt` | Instant | 事件时间 |

### 1.4 响应示例（占位假数据）

```json
{
  "items": [
    {
      "publicId": "00000000-0000-4000-8000-000000000201",
      "status": "ATTACHED",
      "fallbackMode": "FULL_CLOSE",
      "entryOrderPublicId": "00000000-0000-4000-8000-000000000101",
      "instrumentId": "BINANCE:SWAP:BTC-USDT",
      "instId": "BTC-USDT-SWAP",
      "direction": "LONG",
      "entryPrice": "100000",
      "stopPrice": "90000",
      "takeProfitPrice": "110000",
      "plannedQuantity": "0.003",
      "positionQuantity": "0.003",
      "contracts": "3",
      "leverage": 5,
      "retryCount": 0,
      "maxRetries": 3,
      "nextRetryAt": null,
      "nakedSince": null,
      "lastNakedAlertAt": null,
      "cancelRequestedAt": null,
      "fallbackOrderPublicId": null,
      "fallbackRequestedAt": null,
      "lastError": null,
      "lastDetail": null,
      "allowedActions": ["FALLBACK_CLOSE", "ACCEPT_ALERT_ONLY"],
      "requiresUnknownLegAcknowledgement": false,
      "createdAt": "2026-12-22T00:00:00Z",
      "updatedAt": "2026-12-22T00:00:05Z",
      "closedAt": null,
      "legs": [
        {
          "legType": "STOP_LOSS",
          "attemptNo": 1,
          "clientOrderId": "TPP0000001S001",
          "orderPublicId": "00000000-0000-4000-8000-000000000102",
          "venueOrderId": "DEMO-ORD-SL-0001",
          "status": "OPEN",
          "triggerPrice": "90000",
          "contracts": "3",
          "baseQuantity": "0.003",
          "filledContracts": "0",
          "avgFillPx": null,
          "errorCode": null,
          "lastError": null,
          "submittedAt": "2026-12-22T00:00:05Z",
          "openedAt": "2026-12-22T00:00:05Z",
          "triggeredAt": null,
          "filledAt": null,
          "cancelledAt": null
        },
        {
          "legType": "TAKE_PROFIT",
          "attemptNo": 1,
          "clientOrderId": "TPP0000001T001",
          "orderPublicId": "00000000-0000-4000-8000-000000000103",
          "venueOrderId": "DEMO-ORD-TP-0001",
          "status": "OPEN",
          "triggerPrice": "110000",
          "contracts": "3",
          "baseQuantity": "0.003",
          "filledContracts": "0",
          "avgFillPx": null,
          "errorCode": null,
          "lastError": null,
          "submittedAt": "2026-12-22T00:00:05Z",
          "openedAt": "2026-12-22T00:00:05Z",
          "triggeredAt": null,
          "filledAt": null,
          "cancelledAt": null
        }
      ],
      "events": [
        {
          "eventType": "attached",
          "detail": {"contracts": "3"},
          "actor": "SYSTEM",
          "reason": null,
          "createdAt": "2026-12-22T00:00:05Z"
        },
        {
          "eventType": "registered",
          "detail": {
            "planPublicId": "00000000-0000-4000-8000-000000000301",
            "entryOrderId": 101,
            "entryOrderPublicId": "00000000-0000-4000-8000-000000000101",
            "direction": "LONG",
            "entryPrice": "100000",
            "stop": "90000",
            "target": "110000",
            "plannedQuantity": "0.003",
            "fallbackMode": "FULL_CLOSE",
            "maxRetries": 3
          },
          "actor": "SYSTEM",
          "reason": null,
          "createdAt": "2026-12-22T00:00:00Z"
        }
      ]
    }
  ]
}
```

## 2. 人工处置动作

`POST /api/v1/trade-tasks/{taskPublicId}/protections/{protectionPublicId}/actions`

- 鉴权与归属：登录用户；任务非本人/不存在 404；`protectionPublicId` 非合法 UUID、保护不存在或不属于该任务 404（`messageZh="保护不存在"`）。
- 请求体（`Content-Type: application/json`，可缺省 body → `action=null` 按未知动作 400）：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `action` | string | 是 | `REARM` / `FALLBACK_CLOSE` / `ACCEPT_ALERT_ONLY` / `MARK_RESOLVED`；其他值 400 |
| `reason` | string \| null | 否（`acknowledgeUnknownLegs=true` 时必填） | 处置原因/人工核对依据；长度 ≤500，超长 400；`acknowledgeUnknownLegs=true` 时为空/空白 400 |
| `acknowledgeUnknownLegs` | boolean | 否 | 默认 `false`。仅 `REARM` 与 `MARK_RESOLVED` 使用：人工已在交易所侧核对并确认处理该保护当前处于 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 的腿；为 `true` 时必须同时给出非空 `reason` |

请求示例（普通 REARM）：

```json
{"action":"REARM","reason":"人工确认交易所无残留触发单后重挂"}
```

请求示例（确认 UNKNOWN 类腿后 REARM）：

```json
{"action":"REARM","reason":"已在交易所核对：旧 STOP_LOSS 单未创建、旧 TAKE_PROFIT 单已撤销","acknowledgeUnknownLegs":true}
```

- 响应 `200`（应用成功、`ALREADY_CLOSED`、`NO_POSITION`、`EXISTING_CLOSE` 等均返回 200；不返回 201/202）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `action` | string | 本次动作 |
| `outcome` | string | `REARMED` / `CLOSE_SUBMITTED` / `EXISTING_CLOSE` / `NO_POSITION` / `ALREADY_CLOSED` / `ALERT_ONLY_ACCEPTED` / `RESOLVED` |
| `statusBefore` | string | 动作前保护状态 |
| `statusAfter` | string | 动作后保护状态 |
| `orderPublicId` | UUID string \| null | 相关平仓单 publicId（`FALLBACK_CLOSE` 成功/`EXISTING_CLOSE` 时非空；其他为 null） |
| `protection` | ProtectionView | 动作完成后的保护只读视图（字段见 §1.1） |

说明：`NO_POSITION`/`ALREADY_CLOSED` 的响应仍是 200，但对应 `protection_actions` 行状态为 `REJECTED`、`result.applied=false`，保护状态不变，事件为 `fallback_no_position`/`fallback_already_closed`（见 §3）。响应体本身不包含 `applied`/`retryable` 字段；内部接口的结果矩阵见 §6。

响应示例（`REARM` 成功）：

```json
{
  "action": "REARM",
  "outcome": "REARMED",
  "statusBefore": "MANUAL_REVIEW",
  "statusAfter": "ATTACHING",
  "orderPublicId": null,
  "protection": {
    "publicId": "00000000-0000-4000-8000-000000000201",
    "status": "ATTACHING",
    "fallbackMode": "FULL_CLOSE",
    "retryCount": 0,
    "nextRetryAt": "2026-12-22T00:10:00Z",
    "lastError": null,
    "lastDetail": null,
    "allowedActions": ["FALLBACK_CLOSE", "ACCEPT_ALERT_ONLY"],
    "requiresUnknownLegAcknowledgement": false
  }
}
```

（示例仅节选 `protection` 关键字段；实际返回完整 `ProtectionView`。）

## 3. 四个动作的前置条件与效果

| 动作 | 前置条件 / 拒绝条件 | 状态与字段效果 | `outcome` |
| --- | --- | --- | --- |
| `REARM` | 仅 `MANUAL_REVIEW` / `ALERT_ONLY` / `RETRY_EXHAUSTED`；否则 409 `PROTECTION_STATE_INVALID`。任务持仓须 >0；否则 409 `POSITION_EMPTY`。`fallback_order_id` 对应意图仍非终态 → 409 `FALLBACK_IN_FLIGHT`。任务存在在途非保护平仓单 → 409 `CLOSE_IN_FLIGHT`。存在 `SUBMITTING`/`UNKNOWN`/`CANCEL_UNKNOWN` 腿且未带 `acknowledgeUnknownLegs=true` → 409 `LEG_UNKNOWN_PENDING`（带确认但 `reason` 空 → 400） | 若有 `acknowledgeUnknownLegs=true`，先按 §3.1 映射并写 `leg_manual_resolved`；保护 → `ATTACHING`；`retry_count=0`；`next_retry_at=now`；清空 `cancel_requested_at`、`fallback_order_id`、`fallback_requested_at`、`last_error`、`last_detail`；写 `protection_actions(APPLIED)` 与 `manual_action_applied` 事件（ack 时 result/事件含 `acknowledgeUnknownLegs: true` 与 `resolvedLegIds`）。Python 执行器下一轮为缺失/已取消/已拒绝腿开新代次（`attempt_no+1` 新 `client_order_id`）；旧腿保留审计、不重发 | `REARMED` |
| `FALLBACK_CLOSE` | 状态任意：终态 → 200 `ALREADY_CLOSED`；任务无持仓 → 200 `NO_POSITION`；存在本任务非保护在途 `CLOSE` 订单时：eligible 候选（排除意图 `CANCEL_PENDING`/`CANCEL_SENDING` 及平台订单已 `FILLED/CANCELLED/CANCELED/REJECTED/EXPIRED`）的未成交数量（`quantity − filledContracts × contractValue`，下限 0）**合计** `≥` 任务当前该标的真实持仓合计 → `EXISTING_CLOSE`，否则若 eligible 集合为空 → 409 `CLOSE_CANCEL_IN_FLIGHT`，否则 409 `PARTIAL_CLOSE_IN_FLIGHT`；无在途平仓单时锁前预检（`RESTING_ORDER_PENDING`/`UNKNOWN_ORDER_PENDING`/`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED` 为可重试冲突；`MARK_PRICE_UNAVAILABLE`/`REAL_ADMISSION_FAILED`/`ACCOUNT_OR_USER_MISSING`/内层异常为明确失败）通过后在既有全平链路建单 | 终态：不改状态，动作 `REJECTED`，事件 `fallback_already_closed`；无持仓：不改状态，动作 `REJECTED`，事件 `fallback_no_position`；`EXISTING_CLOSE`：保护置 `FALLBACK_CLOSE`、回填 `fallback_order_id`（id 最小的第一张 eligible 单）/`fallback_requested_at/cancel_requested_at`（仅空时），动作 `APPLIED`，事件 `fallback_existing_close`；新建成功：保护置 `FALLBACK_CLOSE`、`fallback_order_id`（多行份额时绑第一张单）、`fallback_requested_at`、`cancel_requested_at`（仅空时），动作 `APPLIED`，事件 `fallback_submitted`；七类可重试冲突（含 `CLOSE_CANCEL_IN_FLIGHT`）：REST 409 + 独立事务 `REJECTED` 审计行（result `applied=false, retryable=true`）+ `manual_action_rejected` 事件，不改状态/不建单/不写 `fallback_failed`；明确失败：保护置 `MANUAL_REVIEW`（非终态）、`last_error=FALLBACK_REJECTED`、动作 `FAILED`、事件 `fallback_failed`，REST 抛原始错误 | `ALREADY_CLOSED` / `NO_POSITION` / `EXISTING_CLOSE` / `CLOSE_SUBMITTED` |
| `ACCEPT_ALERT_ONLY` | 非终态且非 `FALLBACK_CLOSE`；终态 → 409 `PROTECTION_STATE_INVALID`；`FALLBACK_CLOSE` → 409 `FALLBACK_IN_FLIGHT` | `fallback_mode=ALERT_ONLY`；若当前状态 ∈ `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` → 状态置 `ALERT_ONLY`；否则状态保持（如 `ATTACHED` 继续保护）；写 `protection_actions(APPLIED)` 与 `alert_only_accepted` 事件（detail 含 action/outcome/statusBefore/statusAfter/fallbackMode） | `ALERT_ONLY_ACCEPTED` |
| `MARK_RESOLVED` | 任务持仓 >0 → 409 `POSITION_OPEN`（先于终态检查）；终态（`CLOSED`/`VOIDED`）且持仓 0 → 200 `ALREADY_CLOSED`（动作 `APPLIED`，不改状态，事件 `manual_action_applied`）；存在 `PENDING`/`OPEN`/`TRIGGERED`/`CANCEL_PENDING` 阻塞腿 → 409 `LEG_IN_FLIGHT`（不可人工确认）；存在 `SUBMITTING`/`UNKNOWN`/`CANCEL_UNKNOWN` 腿且未带 `acknowledgeUnknownLegs=true` → 409 `LEG_UNKNOWN_PENDING` | 若有 `acknowledgeUnknownLegs=true`，先按 §3.1 映射并写 `leg_manual_resolved`；非终态且持仓 0 → 状态 `CLOSED`、`closed_at=now`、`cancel_requested_at=now`；写 `protection_actions(APPLIED)` 与 `closed` 事件（`detail.manual=true`，ack 时含 `acknowledgeUnknownLegs/resolvedLegIds`） | `RESOLVED` / `ALREADY_CLOSED` |

### 3.1 人工确认 UNKNOWN 类腿

- 触发范围：仅 `REARM`、`MARK_RESOLVED`，且存在 `SUBMITTING`/`UNKNOWN`/`CANCEL_UNKNOWN` 腿；`acknowledgeUnknownLegs` 默认 `false`；为 `true` 而 `reason` 为空/空白 → 400 `VALIDATION_ERROR`（`messageZh="acknowledgeUnknownLegs=true 时必须填写 reason"`）。
- 映射：`SUBMITTING`/`UNKNOWN` → `REJECTED`（`error_code=MANUAL_CONFIRMED_NOT_CREATED`）；`CANCEL_UNKNOWN` → `CANCELLED`（`error_code=MANUAL_CONFIRMED_CANCELLED`，写 `cancelled_at`）。
- 每腿一条 `leg_manual_resolved` 事件：`detail` 含 `legId`、`legType`、`clientOrderId`、`before`、`after`、`actor`、`errorCode`，事件 `leg_id` 指向该腿；动作行 `result` 记 `acknowledgeUnknownLegs: true` 与 `resolvedLegIds`（成功动作事件 detail 同样记录）。
- 含义：人工已在交易所侧核对；执行器随后可开**新代次** `client_order_id`，旧腿保留审计、不重发。`LEG_IN_FLIGHT` 的 `PENDING/OPEN/TRIGGERED/CANCEL_PENDING` 腿不可通过该确认跳过。

### 3.2 拒绝、可重试冲突与审计

- 业务拒绝（`PROTECTION_STATE_INVALID` / `POSITION_EMPTY` / `POSITION_OPEN` / `FALLBACK_IN_FLIGHT` / `CLOSE_IN_FLIGHT` / `LEG_IN_FLIGHT` / `LEG_UNKNOWN_PENDING`）写 `protection_actions(REJECTED)` 与 `manual_action_rejected` 事件（actor `user:<userPublicId>` 或 `SYSTEM`），随后 REST 返回 409。
- 七类可重试冲突（`PARTIAL_CLOSE_IN_FLIGHT` / `CLOSE_CANCEL_IN_FLIGHT` / `RESTING_ORDER_PENDING` / `UNKNOWN_ORDER_PENDING` / `VENUE_POSITION_MISMATCH` / `POSITION_CHANGED` / `BUCKET_CHANGED`）：REST 返回 409 原错误；门面以独立事务（`REQUIRES_NEW`）写一条 `REJECTED` 动作行（`result` 含 `applied=false, retryable=true`）与 `manual_action_rejected` 事件（detail 含 `errorCode`、`messageZh`、`retryable=true`）；不改保护状态、不建单、不写 `fallback_failed`。内部接口对同样七类**零持久化**（返回 200 `applied=false, retryable=true`）。其中冲突型码为 `VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`，等待型码为 `PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`（Python 连续冲突型达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT` 默认 10 时升级 `MANUAL_REVIEW/FALLBACK_RETRY_LIMIT`，等待型不计入）。
- 明确失败（`FALLBACK_CLOSE` 预检不可重试失败或内层链路异常）：写 `protection_actions(FAILED)` 与 `fallback_failed` 事件；非终态保护置 `MANUAL_REVIEW`、`last_error=FALLBACK_REJECTED`、`last_detail` 为失败摘要；REST 返回原始错误（见 §4）；内部接口返回 200 `applied=false, retryable=false`。内层 `closePositionShare*` 抛 `ApiException` 时用 `FallbackCloseFailedException` 让外层事务整体回滚，门面再调 `recordFallbackFailure`（独立事务、同锁序）落审计，避免 `UnexpectedRollbackException` 丢失审计。
- `NO_POSITION`/`ALREADY_CLOSED`：动作 `REJECTED`（result `applied=false`）、保护状态不变、事件 `fallback_no_position`/`fallback_already_closed`；REST 仍返回 200。
- 成功：动作 `APPLIED`（写 `applied_at`）与对应事件（`manual_action_applied`/`alert_only_accepted`/`closed`/`fallback_submitted`/`fallback_existing_close`）；`REJECTED`/`FAILED` 不写 `applied_at`。

## 4. 状态码与错误码

统一错误体：`{"code": "...", "message": "...", "messageZh": "..."}`。

| HTTP | `code` | `message`（稳定错误码/原因） | 触发条件 |
| --- | --- | --- | --- |
| 400 | `VALIDATION_ERROR` | `未知的保护动作：<action>` | `action` 缺失、空白或不在四个动作中 |
| 400 | `VALIDATION_ERROR` | `reason 长度不能超过 500` | `reason` 超长 |
| 400 | `VALIDATION_ERROR` | `acknowledgeUnknownLegs=true 时必须填写 reason` | 带确认但未给非空 `reason` |
| 400 | `VALIDATION_ERROR` | `malformed JSON request body` | 请求体非合法 JSON（全局处理器） |
| 400 | `VALIDATION_ERROR` | `MARK_PRICE_UNAVAILABLE: no candle price for instrument` | `FALLBACK_CLOSE` 预检无法取得最新收盘/标记价（明确失败：动作 `FAILED`、保护 `MANUAL_REVIEW` + `last_error=FALLBACK_REJECTED`、事件 `fallback_failed`） |
| 400 | `VALIDATION_ERROR` | `protectionPublicId 不能为空` / `action 仅支持 FALLBACK_CLOSE` / `idempotencyKey 不能为空` / `idempotencyKey 长度不能超过 80` / `reason 长度不能超过 500` | 内部接口参数校验失败 |
| 401 | `UNAUTHORIZED` | 认证失败（既有鉴权过滤器） | 业务接口未登录/Bearer 无效 |
| 401 | `UNAUTHORIZED` | `内部令牌缺失或不匹配` | 内部接口 `X-Internal-Token` 缺失/空白/不匹配 |
| 404 | `NOT_FOUND` | `Trade task not found` / `交易不存在` | 任务不存在或不属于当前用户 |
| 404 | `NOT_FOUND` | `保护不存在` | `protectionPublicId` 非合法 UUID、保护不存在、或保护不属于该任务；内部接口合法 UUID 但不存在/所属任务不存在同样 404 |
| 404 | `NOT_FOUND` | `内部保护接口未启用` | 内部接口且 `tradepulse.internal-token` 未配置/空白 |
| 409 | `CONFLICT` | `PROTECTION_STATE_INVALID` | 动作在当前保护状态不允许（如 `REARM` 在 `ATTACHED`；`ACCEPT_ALERT_ONLY` 在终态）；`messageZh` 例：`当前状态不允许 REARM：ATTACHED` |
| 409 | `CONFLICT` | `POSITION_EMPTY` | `REARM` 时任务持仓为 0（`messageZh`：`该交易持仓为空，不能重新挂保护`） |
| 409 | `CONFLICT` | `POSITION_OPEN` | `MARK_RESOLVED` 时任务持仓 >0（`messageZh`：`该交易持仓尚未归零，不能标记已解决`） |
| 409 | `CONFLICT` | `FALLBACK_IN_FLIGHT` | `REARM` 时兜底平仓意图在途；或 `ACCEPT_ALERT_ONLY` 时保护处于 `FALLBACK_CLOSE` |
| 409 | `CONFLICT` | `CLOSE_IN_FLIGHT` | `REARM` 时任务存在在途非保护平仓单 |
| 409 | `CONFLICT` | `LEG_UNKNOWN_PENDING` | `REARM`/`MARK_RESOLVED` 存在 `SUBMITTING`/`UNKNOWN`/`CANCEL_UNKNOWN` 腿且未带 `acknowledgeUnknownLegs=true` |
| 409 | `CONFLICT` | `LEG_IN_FLIGHT` | `MARK_RESOLVED` 存在 `PENDING`/`OPEN`/`TRIGGERED`/`CANCEL_PENDING` 腿（不可人工确认） |
| 409 | `CONFLICT` | `PARTIAL_CLOSE_IN_FLIGHT` | 可重试冲突（等待型）：`FALLBACK_CLOSE` 时存在 eligible 在途平仓单但其未成交合计未覆盖剩余全部持仓 |
| 409 | `CONFLICT` | `CLOSE_CANCEL_IN_FLIGHT` | 可重试冲突（等待型，R30 F-73）：`FALLBACK_CLOSE` 时存在在途平仓单但全部处于撤单流程（意图 `CANCEL_PENDING`/`CANCEL_SENDING`）或平台订单已终态（`FILLED/CANCELLED/CANCELED/REJECTED/EXPIRED`） |
| 409 | `CONFLICT` | `RESTING_ORDER_PENDING` | 可重试冲突：`FALLBACK_CLOSE` 预检发现本任务存在 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图 |
| 409 | `CONFLICT` | `UNKNOWN_ORDER_PENDING` | 可重试冲突：`FALLBACK_CLOSE` 预检发现本任务存在 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 意图 |
| 409 | `CONFLICT` | `VENUE_POSITION_MISMATCH` | 可重试冲突：`FALLBACK_CLOSE` 的 `verifyClosePositions` 无法证明交易所持仓属于本任务（如合并持仓/交易所数量不符） |
| 409 | `CONFLICT` | `POSITION_CHANGED` | 可重试冲突：`FALLBACK_CLOSE` 等待资金桶门期间持仓快照变化（需重试） |
| 409 | `CONFLICT` | `BUCKET_CHANGED` | 可重试冲突：等待门期间任务资金桶键集变化（需重试）；内部接口返回 200 `applied=false, retryable=true` 而非 409 |
| 409 | `CONFLICT` | `TASK_CHANGED` | 动作等待期间任务被删除/已变化（内部接口同样 409 错误信封） |
| 409 | `CONFLICT` | `ACCOUNT_OR_USER_MISSING` | `FALLBACK_CLOSE` 找不到任务所属账户或用户（明确失败：动作 `FAILED`、保护 `MANUAL_REVIEW` + `FALLBACK_REJECTED`、`fallback_failed`） |
| 409 | `CONFLICT` | 其它平仓链路 `ApiException` 的原始 message（如测试替身 `SIMULATED_CLOSE_FAILURE`） | `FALLBACK_CLOSE` 内层平仓链路抛错（明确失败：保护转 `MANUAL_REVIEW`、动作 `FAILED`、`fallback_failed` 事件；`code=CONFLICT` 或按原异常枚举） |
| 409 | `CONFLICT` | `PROTECTION_HISTORY_PRESENT` | 删除账户（`DELETE /api/v1/paper/accounts/{publicId}`，含 `force`）、删除交易连接（`DELETE /api/v1/exchange/connections/{publicId}`）、删除交易任务（`DELETE /api/v1/trade-tasks/{publicId}`）、删除策略（`DELETE /api/v1/strategies/{publicId}`）时存在保护记录（按账户/连接/任务/策略订阅与策略持仓或策略入场订单关联查询）；`messageZh="存在真实交易的保护与审计记录，只能归档不能删除"`，不删任何行 |
| 422 | `VALIDATION_ERROR` | `REAL_ADMISSION_FAILED: <CHECK_CODE>` | `FALLBACK_CLOSE` 预检的 `preflightOrder` 未通过（明确失败：保护转 `MANUAL_REVIEW`、动作 `FAILED`、`fallback_failed`） |
| 422 | `VALIDATION_ERROR` | `PROTECTION_PRICE_INVALID: <原因>` | **计划执行**（非本动作接口）REAL 计划带 `stop`/`target` 但价格方向非法；真实开仓被拒、零残留；见设计文档 §5 |
| 422 | `VALIDATION_ERROR` | `PROTECTION_SIDE_INVALID` | **计划执行**（非本动作接口）计划 `input.side` 去空白/大小写后不是严格 `LONG` 或 `SHORT`（不隐式映射 BUY/SELL/null）；真实开仓被拒、零残留；见设计文档 §5 |
| 500 | — | 未预期异常（全局 500） | 数据库/系统异常（非预期契约） |

说明：

- 动作业务拒绝（`PROTECTION_STATE_INVALID`/`POSITION_EMPTY`/`POSITION_OPEN`/`FALLBACK_IN_FLIGHT`/`CLOSE_IN_FLIGHT`/`LEG_IN_FLIGHT`/`LEG_UNKNOWN_PENDING`）的 `message` 就是上述稳定错误码本身（不拼接中文细节）；细节在 `messageZh`、`protection_actions.error_code` 与 `manual_action_rejected` 事件中。
- 七类可重试冲突（`PARTIAL_CLOSE_IN_FLIGHT`、`CLOSE_CANCEL_IN_FLIGHT`、`RESTING_ORDER_PENDING`、`UNKNOWN_ORDER_PENDING`、`VENUE_POSITION_MISMATCH`、`POSITION_CHANGED`、`BUCKET_CHANGED`）在 REST 返回 409 并落独立审计行（见 §3.2），在内部接口返回 200 `applied=false, retryable=true` 且零持久化（见 §6）。
- `FALLBACK_CLOSE` 明确失败时，REST 返回的 `message` 可能是带前缀的原因码（如 `REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH`）或内层原始 message（如测试替身 `SIMULATED_CLOSE_FAILURE`）；可重试冲突 `VENUE_POSITION_MISMATCH` 不进入明确失败分支。动作行 `error_code` 取冒号前的前缀（`errorCodeOf`）。
- `FALLBACK_CLOSE` 明确失败时，保护状态若原为终态（`CLOSED`/`VOIDED`）则不被改写；非终态置 `MANUAL_REVIEW`。

## 5. 幂等语义与 `allowedActions` 规则

### 5.1 幂等语义

- **REST 人工动作**：无 `idempotencyKey`；每次请求生成一条新的 `protection_actions` 行与事件（`action` 成功/业务拒绝/可重试冲突/失败均记录；唯一例外是内部接口可重试冲突零持久化）。业务结果幂等：
  - `REARM` 首次成功后状态变为 `ATTACHING`，重复调用按当前状态判定（通常 409 `PROTECTION_STATE_INVALID`）；带 `acknowledgeUnknownLegs` 成功时旧未知腿被映射为终态，旧腿保留审计；
  - `FALLBACK_CLOSE` 通过「终态/无持仓/覆盖剩余全部持仓的在途平仓单」判断保证同状态下不产生第二张在途平仓单：重复调用返回 `ALREADY_CLOSED`/`NO_POSITION`/`EXISTING_CLOSE`（均为 HTTP 200，动作行 `REJECTED` 对于前两者、`APPLIED` 对于后者）；在途单覆盖不足返回 409 `PARTIAL_CLOSE_IN_FLIGHT`，待其终态后再次调用为剩余持仓新建全平单；重复调用命中覆盖中的兜底自身平仓单返回 `EXISTING_CLOSE`；
  - `ACCEPT_ALERT_ONLY` 重复调用效果幂等（再次置 `fallback_mode=ALERT_ONLY`，状态按 §3 规则保持/转 `ALERT_ONLY`），仍逐次记录动作/事件；
  - `MARK_RESOLVED` 首次成功后后续返回 `ALREADY_CLOSED`（动作 `APPLIED`，不改状态，事件 `manual_action_applied`），仍逐次记录动作/事件。
- **内部接口**：唯一键 `(protection_id, action, idempotency_key)`（`protection_id` 由 `protectionPublicId` 解析）。同 key：
  - 已存在 `APPLIED` 行 → 快速路径/锁内复查直接返回其持久化 `result`（`applied/code/statusBefore/statusAfter/orderPublicId`，`retryable` 恒为 `false`），不建单、不重复写事件；
  - 已存在 `PENDING` 行（Python 预先插入的自动兜底动作）→ 本次执行并复用该行更新为 `APPLIED`/`FAILED`/`REJECTED`；
  - 已存在 `FAILED`/`REJECTED` 行 → 不快速回放，但 `recordAction` 复用同行更新；同 key 不会产生多行。业务上兜底单仍受在途平仓单/覆盖判断幂等保护；
  - Python 自动兜底按周期使用 `idempotencyKey="auto-fallback-<n>"`（`n` = 该保护已有 `actor=SYSTEM, action=FALLBACK_CLOSE` 行数 + 1）。REARM 后再次耗尽产生新周期新键、可再次派发；同周期重复调用不产生第二张全平单。

### 5.2 `allowedActions` 计算规则

服务端按保护当前状态、当前 `positionQuantity`（该任务当前持仓合计）与静态查询结果计算，按固定顺序返回子集。GET 与 POST 共用 `PositionProtectionRules`；GET 只覆盖**静态前置**，运行时前置（`VENUE_POSITION_MISMATCH`、`POSITION_CHANGED`、`BUCKET_CHANGED`、`MARK_PRICE_UNAVAILABLE`、`REAL_ADMISSION_FAILED` 等）仍需 POST 判定并可能失败。

| 动作 | 加入条件 |
| --- | --- |
| `REARM` | `status ∈ {MANUAL_REVIEW, ALERT_ONLY, RETRY_EXHAUSTED}` ∧ `positionQuantity > 0` ∧ 任务无在途非保护平仓单 ∧ 无在途兜底（`fallback_order_id` 对应意图非终态）∧ 无 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿（R30 F-74）。存在未知类腿时 `allowedActions` 不下发 `REARM`；`requiresUnknownLegAcknowledgement=true`，POST 需带 `acknowledgeUnknownLegs=true` + `reason`，否则 409 `LEG_UNKNOWN_PENDING` |
| `FALLBACK_CLOSE` | `status ∉ {CLOSED, VOIDED}` ∧ `positionQuantity > 0` ∧ 若任务有在途非保护平仓单则 eligible 候选的未成交合计覆盖剩余全部持仓，否则不列出；若任务无在途平仓单则无 `RESTING`（`OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING`）或 `UNKNOWN`（`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`）类真实执行意图，否则不列出。存在覆盖剩余全部持仓的在途平仓单时仍列出（POST 返回 `EXISTING_CLOSE`） |
| `ACCEPT_ALERT_ONLY` | `status ∉ {CLOSED, VOIDED}` ∧ `status != FALLBACK_CLOSE` |
| `MARK_RESOLVED` | `status ∉ {CLOSED, VOIDED}` ∧ `positionQuantity == 0` ∧ 无 `PENDING/OPEN/TRIGGERED/CANCEL_PENDING` 腿 ∧ 无 `SUBMITTING/UNKNOWN/CANCEL_UNKNOWN` 腿（R30 F-74）。存在未知类腿时 `allowedActions` 不下发 `MARK_RESOLVED`；`requiresUnknownLegAcknowledgement=true`，POST 需带 `acknowledgeUnknownLegs=true` + `reason`，否则 409 `LEG_UNKNOWN_PENDING` |

顺序固定为 `REARM` → `FALLBACK_CLOSE` → `ACCEPT_ALERT_ONLY` → `MARK_RESOLVED`。`allowedActions` 不包含终态保护；若 GET 列出的动作在 POST 时因状态变化或运行时前置失败，仍以 POST 的 409/400/422 为准。

## 6. 内部接口（供 Python 自动兜底）

`POST /internal/v1/execution/protections/actions`

- 控制器：`InternalProtectionController`；`SecurityConfig` 对路径 permitAll，由控制器用常量时间比较校验 `X-Internal-Token` 与 `tradepulse.internal-token`（`TRADEPULSE_INTERNAL_TOKEN`）。
- 请求头：

| 头 | 必填 | 说明 |
| --- | --- | --- |
| `X-Internal-Token` | 是 | 与 Java `tradepulse.internal-token` 一致；未配置 token → 404；缺失/空白/不匹配 → 401 |
| `Content-Type` | 是 | `application/json` |

- 请求体：

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `protectionPublicId` | string(UUID) | 是 | 保护 publicId；非合法 UUID 或不存在 → 404 |
| `action` | string | 是 | 仅支持 `FALLBACK_CLOSE`；其它值 400 |
| `reason` | string \| null | 否 | 长度 ≤500 |
| `idempotencyKey` | string | 是 | 幂等键，长度 ≤80；Python 自动兜底为 `auto-fallback-<n>` |

请求示例：

```json
{
  "protectionPublicId": "00000000-0000-4000-8000-000000000201",
  "action": "FALLBACK_CLOSE",
  "reason": "RETRY_EXHAUSTED",
  "idempotencyKey": "auto-fallback-1"
}
```

- 响应 `200`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `applied` | boolean | 是否应用成功：`CLOSE_SUBMITTED`/`EXISTING_CLOSE` 为 `true`；`NO_POSITION`/`ALREADY_CLOSED`、可重试冲突、明确失败均为 `false` |
| `code` | string \| null | 结果码：`CLOSE_SUBMITTED` / `EXISTING_CLOSE` / `NO_POSITION` / `ALREADY_CLOSED` / 可重试冲突码 / 明确失败码（冒号前前缀） |
| `retryable` | boolean | 仅可重试冲突为 `true`；其余（含 `APPLIED` 行回放）为 `false` |
| `statusBefore` | string \| null | 动作前保护状态 |
| `statusAfter` | string \| null | 动作后保护状态（`NO_POSITION`/`ALREADY_CLOSED`/可重试冲突保持原状态；明确失败通常 `MANUAL_REVIEW`） |
| `orderPublicId` | UUID string \| null | 创建/复用的平仓单 publicId；无则 null |

成功响应示例（新建全平单）：

```json
{
  "applied": true,
  "code": "CLOSE_SUBMITTED",
  "retryable": false,
  "statusBefore": "FALLBACK_CLOSE",
  "statusAfter": "FALLBACK_CLOSE",
  "orderPublicId": "00000000-0000-4000-8000-000000000401"
}
```

复用覆盖全部持仓的在途平仓单：

```json
{
  "applied": true,
  "code": "EXISTING_CLOSE",
  "retryable": false,
  "statusBefore": "FALLBACK_CLOSE",
  "statusAfter": "FALLBACK_CLOSE",
  "orderPublicId": "00000000-0000-4000-8000-000000000402"
}
```

无持仓/已终态（`applied=false`，动作行 `REJECTED`，保护状态不变）：

```json
{"applied": false, "code": "NO_POSITION", "retryable": false, "statusBefore": "ATTACHED", "statusAfter": "ATTACHED", "orderPublicId": null}
```

```json
{"applied": false, "code": "ALREADY_CLOSED", "retryable": false, "statusBefore": "CLOSED", "statusAfter": "CLOSED", "orderPublicId": null}
```

可重试冲突（Java 零持久化，HTTP 200）：

```json
{"applied": false, "code": "PARTIAL_CLOSE_IN_FLIGHT", "retryable": true, "statusBefore": "FALLBACK_CLOSE", "statusAfter": "FALLBACK_CLOSE", "orderPublicId": null}
```

明确失败（如 `MARK_PRICE_UNAVAILABLE` / `REAL_ADMISSION_FAILED` / 内层异常；Java 已落 `FAILED` + `MANUAL_REVIEW`）：

```json
{"applied": false, "code": "MARK_PRICE_UNAVAILABLE", "retryable": false, "statusBefore": "FALLBACK_CLOSE", "statusAfter": "MANUAL_REVIEW", "orderPublicId": null}
```

- 状态码：200（常规业务结果，含 `applied=false` 的可重试冲突/明确失败/`NO_POSITION`/`ALREADY_CLOSED`）、400（参数/动作校验失败）、401（令牌缺失/不匹配）、404（令牌未配置、保护不存在/非法 UUID/所属任务不存在）、409（等待锁期间任务已变化 `TASK_CHANGED` 等，按统一错误信封）、500（未预期异常）。`BUCKET_CHANGED` 不走 409，按可重试冲突返回 200 `applied=false, retryable=true`。
- 幂等与审计：同 §5.1；动作行 `actor=SYSTEM`；`EXISTING_CLOSE` 写 `fallback_existing_close`，新建写 `fallback_submitted`，`NO_POSITION`/`ALREADY_CLOSED` 写 `fallback_no_position`/`fallback_already_closed`，明确失败写 `fallback_failed`；七类可重试冲突不写任何行/事件。
- Java 侧结果矩阵（`FALLBACK_CLOSE`）：

| 场景 | HTTP | applied | retryable | 动作行 | 保护状态 | 事件 |
| --- | --- | --- | --- | --- | --- | --- |
| 新建全平单成功 | 200 | true | false | `APPLIED` | `FALLBACK_CLOSE` + `fallback_order_id/fallback_requested_at/cancel_requested_at` | `fallback_submitted` |
| 复用覆盖全部持仓的在途平仓单 | 200 | true | false | `APPLIED` | `FALLBACK_CLOSE` + 回填 `fallback_order_id` 等 | `fallback_existing_close` |
| 无持仓 | 200 | false | false | `REJECTED` | 不变 | `fallback_no_position` |
| 已终态 | 200 | false | false | `REJECTED` | 不变 | `fallback_already_closed` |
| 七类可重试冲突（含 `CLOSE_CANCEL_IN_FLIGHT`） | 200 | false | true | 不写/不改（零持久化） | 不变 | 无 |
| 明确失败 | 200 | false | false | `FAILED` | `MANUAL_REVIEW` + `last_error=FALLBACK_REJECTED` | `fallback_failed` |
| 同 key 已有 `APPLIED` 行 | 200 | 按持久化 | false | 不重复写 | 不变 | 不重复写 |

- Python 处理矩阵（`protection.py` `_dispatch_fallback_action`、`admission_api.request_protection_action`）：

| Python 侧收到 | 动作行/保护 | 事件/告警 |
| --- | --- | --- |
| 网络错误/超时/连接中断等传输类异常、HTTP 5xx/408/425/429（`unavailable`，含可选 `Retry-After`）或 200 `retryable=true` | 动作保持 `PENDING`，`result.attempts/nextRetryAt/consecutiveConflicts` 每次更新（有 `Retry-After` 时按该延迟，否则按退避）；保护保持 `FALLBACK_CLOSE`。冲突型码（`VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`）连续达 `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT`（默认 10）时：动作 `FAILED`（`error_code=RETRYABLE_CONFLICT_LIMIT`，不写 `applied_at`）、保护 `MANUAL_REVIEW/FALLBACK_RETRY_LIMIT`；等待型码（`PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`）清零连续计数且不计入阈值 | `fallback_retry_scheduled`（按首次、`code`/不可用原因变化、或距上一条超过 `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC` 节流）；达阈值写 `fallback_retry_exhausted` + `naked_alert(FALLBACK_RETRY_LIMIT)`；不建单 |
| 200 `applied=true, retryable=false`（`CLOSE_SUBMITTED`/`EXISTING_CLOSE`） | 动作 `APPLIED` 并写 `applied_at`；按 `orderPublicId` 回填 `fallback_order_id` | `fallback_dispatch_outcome{applied:true, code}`（不重复写 `fallback_submitted`） |
| 200 `applied=false, code=NO_POSITION/ALREADY_CLOSED` | 不记 `APPLIED`、不发 `fallback_filled`；动作行同步/保持 `REJECTED`（不写 `applied_at`）；本地持仓 ≤0 走正常归零收敛；本地持仓 >0 → `MANUAL_REVIEW/POSITION_VIEW_MISMATCH` | `fallback_dispatch_outcome{applied:false, code, localPosition}` |
| 200 `applied=false, retryable=false`（明确失败，Java 已持久化 FAILED + MANUAL_REVIEW） | 幂等确保动作 `FAILED`、保护 `MANUAL_REVIEW/FALLBACK_REJECTED` | 仅 `fallback_dispatch_outcome{applied:false, code, statusBefore/After}`（不重复 `fallback_dispatch_failed`） |
| HTTP 4xx（408/425/429 除外）、其它非 200 非 5xx 状态、200 非 JSON/缺布尔 `applied` 或 `retryable`、未配置 `TRADEPULSE_INTERNAL_TOKEN`、配置类异常（非法 URL/scheme、证书错误，`code=CONFIG_ERROR`） | 永久失败：动作 `FAILED`（不写 `applied_at`）、保护 `MANUAL_REVIEW/FALLBACK_REJECTED`，不再重试 | `fallback_dispatch_failed` + `naked_alert`；异常诊断格式 `TRANSPORT_<类别>: <异常类名>: <脱敏摘要>`（配置类 `CONFIG_*`），不含令牌/凭据 |
| 兜底平仓意图监控（`_monitor_fallback`） | 意图 `REJECTED/CANCELED` → `MANUAL_REVIEW/FALLBACK_REJECTED`；意图 `UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` → `MANUAL_REVIEW/FALLBACK_UNKNOWN`；超过 `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` 仅节流告警并保持 `FALLBACK_CLOSE` | `fallback_close_failed` / `fallback_unknown` / `naked_alert(reason=FALLBACK_TIMEOUT)` |
| 持仓经其它路径归零而自动兜底动作仍 `PENDING`（`_handle_zero_position`，零持仓且无未收敛腿） | 不调用 Java；最新一条 `SYSTEM/FALLBACK_CLOSE` 动作本地终结为 `REJECTED`、`error_code=POSITION_ZERO`、`result` 合并 `applied=false, code=POSITION_ZERO, cancelledAt`（不写 `applied_at`）；`APPLIED/FAILED/REJECTED` 行不改写 | `fallback_close_cancelled{actionId, idempotencyKey, reason=POSITION_ZERO}` |
| 零持仓 + 当前周期 `APPLIED` 兜底动作绑定订单/意图在途（非 `FILLED/CANCELED/REJECTED` 或订单/意图缺失，R30 F-68） | 不 `CLOSED`、不发 `fallback_filled`，保护保持 `FALLBACK_CLOSE`；后续意图 `CANCELED/REJECTED` → `MANUAL_REVIEW/FALLBACK_REJECTED`；`FILLED` 且 `filled_contracts>0`（且曾观测零持仓）→ `MANUAL_REVIEW/FALLBACK_FILLED_ON_ZERO` | `naked_alert(FALLBACK_IN_FLIGHT_ON_ZERO)`（按 `NAKED_ALERT_SEC` 节流，首次必写）；后续 `fallback_close_failed` / `fallback_filled_on_zero` + `naked_alert(FALLBACK_FILLED_ON_ZERO)` |

`fallback_dispatch_outcome` 只描述对 Java 的那次调用；同一动作不会出现 `applied` 由 true 反转为 false。兜底平仓单后续在交易所被拒/撤销由 `fallback_close_failed` 记录。

## 7. 审计事件归属

事件写入归属以 Java `ProtectionEvent` 常量与 Python `protection.py` 实现为准（详见设计文档 §10.6）：

| 归属 | 事件 |
| --- | --- |
| 仅 Java | `registered`、`fallback_submitted`、`fallback_existing_close`、`fallback_failed`、`fallback_no_position`、`fallback_already_closed`、`leg_manual_resolved`、`manual_action_applied`、`manual_action_rejected`（`manual_action_failed` 为常量预留，当前未使用） |
| Java 与 Python 均写 | `closed`（Java：人工 `MARK_RESOLVED`，detail `manual=true`；Python：正常/兜底归零且全部腿终态）；`alert_only_accepted`（Java：人工 `ACCEPT_ALERT_ONLY`；Python：`RETRY_EXHAUSTED` 且 `fallback_mode=ALERT_ONLY` 的系统迁移，detail `source=SYSTEM`） |
| 仅 Python | `attach_started`、`attached`、`leg_created`、`leg_submitted`、`leg_accepted`、`leg_rejected`、`leg_unknown`、`leg_triggered`、`leg_reconciled`、`leg_cancel_requested`、`leg_cancelled`、`leg_cancelled_externally`、`leg_cancel_unknown`、`leg_residual_cancelled`、`sibling_cancelled`、`fill_booked`、`voided`、`retry_scheduled`、`retry_exhausted`、`naked_detected`、`naked_alert`、`fallback_requested`、`fallback_dispatch_outcome`、`fallback_retry_scheduled`、`fallback_retry_exhausted`、`fallback_dispatch_failed`、`fallback_close_failed`、`fallback_close_cancelled`、`fallback_unknown`、`fallback_filled`、`fallback_filled_on_zero`、`fallback_disabled`、`cancel_latch_cleared`、`resize_started`、`oversell_detected`、`manual_review_skipped_state_changed` |

## 8. 开关与环境变量（默认值）

### 8.1 Java 配置（`application.yml` 默认值）

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `tradepulse.protection.default-fallback-mode` | `FULL_CLOSE` | 新登记保护兜底模式；仅 `FULL_CLOSE`/`ALERT_ONLY`，其它值登记时抛错（回滚） |
| `tradepulse.protection.max-retries` | `3` | 新登记保护可重试次数上限；`<0` 登记时抛错 |
| `tradepulse.deepcoin.real-submit-armed` / `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | `false` | 真实提交总开关；默认关闭 |
| `tradepulse.deepcoin.base-url` / `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | Deepcoin 基址 |
| `tradepulse.internal-token` / `TRADEPULSE_INTERNAL_TOKEN` | 空 | 内部接口令牌；空时内部保护接口 404 |
| `tradepulse.alerts.outbound-enabled` / `TRADEPULSE_ALERTS_OUTBOUND_ENABLED` | 生产 `true`（测试配置 `false`） | 告警外发总开关（R30 F-72）；关闭时告警只入站内（`INBOX_ONLY`）、不重试不外发 |
| `tradepulse.exchange.allow-mainnet` / `TRADEPULSE_EXCHANGE_ALLOW_MAINNET` | `false` | 既有主网写允许开关；AC-7 预检计入 disarm 检查（Spring 宽松绑定大小写不敏感） |
| `tradepulse.ladder.allow-book-live` / `TRADEPULSE_LADDER_ALLOW_BOOK_LIVE` | `false` | 既有多信号组合实盘下单允许开关；AC-7 预检计入 disarm 检查 |

### 8.2 Python 环境变量

| 环境变量 | 默认 | 说明 |
| --- | --- | --- |
| `PROTECTION_SCAN_SEC` | `5.0` | `main.py` 保护扫描节拍（秒）；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_SCAN_ARMED` | `false` | 保护扫描总开关；关闭时整轮跳过（`skipped_scan_disabled=1`），不访问数据库/交易所 |
| `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` | `false` | 自动 `FULL_CLOSE` 兜底开关；关闭时重试耗尽转 `MANUAL_REVIEW` + `RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED` + `fallback_disabled`/`naked_alert` |
| `TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC` | `5,15,60` | 退避序列（秒），末值重复；空/非法/负数回退默认 |
| `TRADEPULSE_PROTECTION_MAX_RETRIES` | `3` | 保护行 `max_retries` 为空时的缺省 |
| `TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` | `300` | `UNKNOWN`/`CANCEL_UNKNOWN` 超期转 `MANUAL_REVIEW`（`LEG_UNKNOWN_TIMEOUT`）阈值 |
| `TRADEPULSE_PROTECTION_NAKED_ALERT_SEC` | `300` | 裸仓重复告警间隔；也用于 `fallback_retry_scheduled` 节流 |
| `TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC` | `120` | 兜底在途超时发 `naked_alert(FALLBACK_TIMEOUT)` 的阈值（秒） |
| `TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC` | `30` | `SUBMITTING` 超过该秒数转 `UNKNOWN`（不重发） |
| `TRADEPULSE_PROTECTION_SCAN_LIMIT` | `50` | 单轮最多处理的保护数 |
| `TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC` | `10.0` | 单轮扫描时间预算（秒） |
| `TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT` | `10` | 连续冲突型兜底重试上限（R30 F-77）；非法/`< 1` 回退默认。冲突型 `VENUE_POSITION_MISMATCH`/`POSITION_CHANGED`/`BUCKET_CHANGED`/`UNKNOWN_ORDER_PENDING`；等待型 `PARTIAL_CLOSE_IN_FLIGHT`/`CLOSE_CANCEL_IN_FLIGHT`/`RESTING_ORDER_PENDING`（不计入） |
| `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | 空/false | 真实发送武装开关；`send_allowed()` 前提之一 |
| `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 执行引擎 Deepcoin 基址 |
| `TRADEPULSE_ALLOW_MAINNET` | 空/false | 仅 `1/true/TRUE` 视为允许非回环基址；AC-7 预检未设置/非法值即 FAIL |
| `TRADEPULSE_LIVE_TRADING` | 空/false | 既有 `live_broker` 实盘开关，仅精确 `1/true/TRUE` 为真；AC-7 预检计入 disarm 检查 |
| `TRADEPULSE_INTERNAL_TOKEN` | 空 | Java 内部接口 `X-Internal-Token` |
| `TRADEPULSE_RISK_API_BASE_URL` | `http://127.0.0.1:8080`（`risk_api` 缺省） | Python 调 Java 内部接口基址 |
| `TRADEPULSE_RISK_API_TIMEOUT_SEC` | `3.0` | Python 调内部接口超时（秒） |
| `PG_DSN` | 无（必填） | Python 直连 PostgreSQL DSN |

扫描与写发送条件：`TRADEPULSE_PROTECTION_SCAN_ARMED` 为真且 `real_execution.send_allowed()` 为真（`TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` 为真，且基址为回环 `127.0.0.1`/`localhost`/`::1` 或 `TRADEPULSE_ALLOW_MAINNET` 为真）才扫描；只开保护开关返回 `skipped_not_armed=1`，不进入只观察模式。自动 `FULL_CLOSE` 另要求 `TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED` 为真。`main.py` 启动日志打印 `protection_scan_armed`、`protection_auto_fallback_armed` 与 `real_execution_send_allowed` 的布尔状态。

`scripts/e2e/ac7_acceptance_check.py --preflight`：`network.none` 来自脚本自身源码的静态 import 分析；`write_path.disarmed_by_design` / `write_path.send_allowed` 来自实际环境变量与 `application.yml` 默认值（`tradepulse.deepcoin.real-submit-armed`、`tradepulse.protection.*`、`tradepulse.exchange.allow-mainnet`、`tradepulse.ladder.allow-book-live`）；新增 `config.allow_mainnet_valid`、`config.switch_values`、`config.application_yml.readable`、`protection.switch_requires_main_switch` 与外层 `preflight.fail_closed`；只输出布尔与名称，不输出秘密值；必需环境变量缺失时失败（未配置的机器上退出码 1 属预期）。

## 9. curl 示例（占位假数据）

```bash
# 读取某交易的持仓保护（Bearer 与 UUID 均为占位）
curl -sS \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections"

# 人工重挂（REARM）
curl -sS -X POST \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"REARM","reason":"人工确认旧触发单已撤销"}' \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections/00000000-0000-4000-8000-000000000201/actions"

# 人工确认 UNKNOWN 类腿后 REARM（acknowledgeUnknownLegs 必须带非空 reason）
curl -sS -X POST \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"REARM","reason":"已在交易所核对：旧 STOP_LOSS 未创建、旧 TAKE_PROFIT 已撤销","acknowledgeUnknownLegs":true}' \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections/00000000-0000-4000-8000-000000000201/actions"

# 人工立即全平（FALLBACK_CLOSE；无持仓返回 200 NO_POSITION，动作行 REJECTED）
curl -sS -X POST \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"FALLBACK_CLOSE","reason":"人工兜底"}' \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections/00000000-0000-4000-8000-000000000201/actions"

# 仅告警（ACCEPT_ALERT_ONLY）
curl -sS -X POST \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"ACCEPT_ALERT_ONLY","reason":"人工接管处置"}' \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections/00000000-0000-4000-8000-000000000201/actions"

# 持仓归零后确认关闭（MARK_RESOLVED）
curl -sS -X POST \
  -H "Authorization: Bearer PLACEHOLDER_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"action":"MARK_RESOLVED","reason":"已核对交易所无残留挂单与持仓"}' \
  "http://127.0.0.1:8080/api/v1/trade-tasks/00000000-0000-4000-8000-000000000002/protections/00000000-0000-4000-8000-000000000201/actions"

# 内部自动兜底动作（仅 Python 执行器/受控运维使用；令牌为占位）
curl -sS -X POST \
  -H "X-Internal-Token: PLACEHOLDER_INTERNAL_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"protectionPublicId":"00000000-0000-4000-8000-000000000201","action":"FALLBACK_CLOSE","reason":"RETRY_EXHAUSTED","idempotencyKey":"auto-fallback-1"}' \
  "http://127.0.0.1:8080/internal/v1/execution/protections/actions"
```

以上示例仅用于本机/测试环境；不得把真实令牌、真实账户 UUID、真实订单号或真实交易所回执写入文档、脚本或证据。
