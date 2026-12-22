# 持仓保护 REST 与内部接口契约

> 日期：2026-12-22（第 28 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：R28 契约（对齐 `tradepulse-bootstrap/src/main/java/com/tradepulse/protection/` 与 Python 保护执行器实现）。**AC-7 保持 `UNVERIFIED`；真实执行开关默认关闭；真实 Deepcoin 触发单行为未在真实环境验证。**
> 关联设计：[持仓保护设计](../specs/2026-12-22-position-protection-design.md) · [AC-7 验收清单](../specs/2026-12-22-ac7-acceptance-checklist.md)
> 约束：所有示例为占位假数据（UUID、订单号、单号、金额均为伪造）；文档不包含任何真实凭据、账户信息或签名。

## 0. 通用约定

- 业务接口使用 `Authorization: Bearer <accessToken>`；未认证返回 **401**。
- 内部接口使用请求头 `X-Internal-Token`（常量时间比较 `tradepulse.internal-token`）；未配置令牌 **404**，缺失/错误 **401**。
- 错误信封沿用既有格式：

```json
{"code":"CONFLICT","message":"PROTECTION_STATE_INVALID","messageZh":"当前状态不允许 REARM：ATTACHED"}
```

`messageZh` 可空（为空时省略）。`code` 为 `ErrorCode` 枚举名（如 `VALIDATION_ERROR`、`UNAUTHORIZED`、`NOT_FOUND`、`CONFLICT`），`message` 为稳定原因码或英文/中文描述，`messageZh` 为中文说明。
- 时间：ISO-8601 UTC（如 `2026-12-22T00:00:00Z` 或带毫秒）；金额/数量：去尾零十进制字符串（如 `"1029.811"`、`"0"`）；空值 `null`。
- 所有示例中的 UUID 均为占位值。错误分支中的中文 `messageZh` 说明以代码为准，下表给出主要取值。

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
| `cancelRequestedAt` | Instant \| null | 既有平仓路径置位的撤腿请求时间 |
| `fallbackOrderPublicId` | UUID string \| null | 兜底全平单 publicId |
| `fallbackRequestedAt` | Instant \| null | 兜底请求时间 |
| `lastError` | string \| null | 最近错误码（如 `LEG_UNKNOWN_TIMEOUT`、`FALLBACK_REJECTED`、`OVERSELL_DETECTED`） |
| `lastDetail` | string \| null | 最近错误明细 |
| `allowedActions` | string[] | 允许动作列表，计算规则见 §5 |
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
| `errorCode` | string \| null | 最近错误码 |
| `lastError` | string \| null | 最近错误明细 |
| `submittedAt` / `openedAt` / `triggeredAt` / `filledAt` / `cancelledAt` | Instant \| null | 各节点时间 |

注意：`LegView` 不包含 `feeTotal`、`feeCcy`、`realizedPnl`、`side/posSide`、`raw_last_response`（这些在数据库 `protection_legs` 中保留供内部使用/对账；REST 不返回原始交易所回执）。

### 1.3 `EventView` 字段

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `eventType` | string | 事件类型（词表见设计文档 §10.6） |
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
| `reason` | string \| null | 否 | 处置原因；长度 ≤500，超长 400 |

请求示例：

```json
{"action":"REARM","reason":"人工确认交易所无残留触发单后重挂"}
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
    "allowedActions": ["FALLBACK_CLOSE", "ACCEPT_ALERT_ONLY"]
  }
}
```

（示例仅节选 `protection` 关键字段；实际返回完整 `ProtectionView`。）

## 3. 四个动作的前置条件与效果

| 动作 | 前置条件 / 拒绝条件 | 状态与字段效果 | `outcome` |
| --- | --- | --- | --- |
| `REARM` | 仅 `MANUAL_REVIEW` / `ALERT_ONLY` / `RETRY_EXHAUSTED`；否则 409 `PROTECTION_STATE_INVALID`。任务持仓须 >0；否则 409 `POSITION_EMPTY`。若 `fallback_order_id` 对应意图仍非终态（非 `FILLED/CANCELED/REJECTED`）→ 409 `FALLBACK_IN_FLIGHT` | 保护 → `ATTACHING`；`retry_count=0`；`next_retry_at=now`；清空 `last_error`/`last_detail`；写 `protection_actions(APPLIED)` 与 `manual_action_applied` 事件。Python 执行器下一轮为缺失/已取消/已拒绝腿开新代次（`attempt_no+1` 新 `client_order_id`）；旧 `UNKNOWN`/`CANCEL_UNKNOWN` 仍先只读查证 | `REARMED` |
| `FALLBACK_CLOSE` | 状态任意（终态 → `ALREADY_CLOSED`）；任务无持仓 → `NO_POSITION`；已有本任务非保护在途 `CLOSE` 订单 → `EXISTING_CLOSE`；否则锁前预检（在途意图/`verifyClosePositions`/现价/preflight）通过后在既有全平链路建单。预检失败或内层异常 → 保护转 `MANUAL_REVIEW`（非终态）、`last_error=FALLBACK_REJECTED`、动作 `FAILED`、`fallback_failed` 事件，REST 抛原始错误 | 终态：不改状态；无持仓：不改状态；已有在途平仓单：保护置 `FALLBACK_CLOSE`、回填 `fallback_order_id/fallback_requested_at`；新建成功：保护置 `FALLBACK_CLOSE`、`fallback_order_id`、`fallback_requested_at`、`cancel_requested_at`，写 `fallback_submitted`。写动作行（成功 `APPLIED`/失败 `FAILED`） | `ALREADY_CLOSED` / `NO_POSITION` / `EXISTING_CLOSE` / `CLOSE_SUBMITTED` |
| `ACCEPT_ALERT_ONLY` | 非终态且非 `FALLBACK_CLOSE`；终态 → 409 `PROTECTION_STATE_INVALID`；`FALLBACK_CLOSE` → 409 `FALLBACK_IN_FLIGHT` | `fallback_mode=ALERT_ONLY`；若当前状态 ∈ `PENDING/RETRY_WAIT/RETRY_EXHAUSTED/MANUAL_REVIEW` → 状态置 `ALERT_ONLY`；否则状态保持（如 `ATTACHED` 继续保护）；写 `protection_actions(APPLIED)` 与 `alert_only_accepted` 事件（detail 含 action/outcome/statusBefore/statusAfter/fallbackMode） | `ALERT_ONLY_ACCEPTED` |
| `MARK_RESOLVED` | 任务持仓须 =0；否则 409 `POSITION_OPEN`。终态（`CLOSED`/`VOIDED`）且持仓 0 → `ALREADY_CLOSED`（applied=true，不改状态） | 非终态且持仓 0 → 状态 `CLOSED`、`closed_at=now`、`cancel_requested_at=now`；写 `protection_actions(APPLIED)` 与 `closed` 事件（`detail.manual=true`） | `RESOLVED` / `ALREADY_CLOSED` |

补充：

- 被拒绝的动作仍会持久化 `protection_actions(REJECTED, error_code, status_before=status_after)` 与 `manual_action_rejected` 事件（actor `user:<userPublicId>`），然后 REST 返回 409。
- `REARM` 后若旧腿 `UNKNOWN`/`CANCEL_UNKNOWN` 仍未查证清楚，执行器不会重发/换号新建，会继续只读查证；查证为未创建/已撤销后才创建新代次；这是防重复触发单/WORM 约束。
- `FALLBACK_CLOSE` 的业务幂等：重复调用不会产生第二张在途平仓单（第二次返回 `EXISTING_CLOSE` 或 `ALREADY_CLOSED`/`NO_POSITION`）；但 REST 动作行没有幂等键，每次调用都会新记一行 `protection_actions` 并写事件（见 §5）。

## 4. 状态码与错误码

统一错误体：`{"code": "...", "message": "...", "messageZh": "..."}`。

| HTTP | `code` | `message`（稳定错误码/原因） | 触发条件 |
| --- | --- | --- | --- |
| 400 | `VALIDATION_ERROR` | `未知的保护动作：<action>` | `action` 缺失、空白或不在四个动作中 |
| 400 | `VALIDATION_ERROR` | `reason 长度不能超过 500` | `reason` 超长 |
| 400 | `VALIDATION_ERROR` | `malformed JSON request body` | 请求体非合法 JSON（全局处理器） |
| 400 | `VALIDATION_ERROR` | `MARK_PRICE_UNAVAILABLE: no candle price for instrument` | `FALLBACK_CLOSE` 预检无法取得最新收盘/标记价 |
| 400 | `VALIDATION_ERROR` | `未知的保护动作：...` / `action 仅支持 FALLBACK_CLOSE` / `protectionPublicId 不能为空` / `idempotencyKey 不能为空` / `idempotencyKey 长度不能超过 80` | 内部接口参数校验失败 |
| 401 | `UNAUTHORIZED` | 认证失败（既有鉴权过滤器） | 业务接口未登录/Bearer 无效 |
| 401 | `UNAUTHORIZED` | `内部令牌缺失或不匹配` | 内部接口 `X-Internal-Token` 缺失/空白/不匹配 |
| 404 | `NOT_FOUND` | `Trade task not found` / `交易不存在` | 任务不存在或不属于当前用户 |
| 404 | `NOT_FOUND` | `保护不存在` | `protectionPublicId` 非合法 UUID、保护不存在、或保护不属于该任务 |
| 404 | `NOT_FOUND` | `内部保护接口未启用` | 内部接口且 `tradepulse.internal-token` 未配置/空白 |
| 404 | `NOT_FOUND` | `保护不存在` | 内部接口 `protectionPublicId` 非合法 UUID 或不存在 |
| 409 | `CONFLICT` | `PROTECTION_STATE_INVALID` | 动作在当前保护状态不允许（如 `REARM` 在 `ATTACHED`；`ACCEPT_ALERT_ONLY` 在终态）；`messageZh` 例：`当前状态不允许 REARM：ATTACHED` |
| 409 | `CONFLICT` | `POSITION_EMPTY` | `REARM` 时任务持仓为 0（`messageZh`：`该交易持仓为空，不能重新挂保护`） |
| 409 | `CONFLICT` | `POSITION_OPEN` | `MARK_RESOLVED` 时任务持仓 >0（`messageZh`：`该交易持仓尚未归零，不能标记已解决`） |
| 409 | `CONFLICT` | `FALLBACK_IN_FLIGHT` | `REARM` 时兜底平仓意图在途；或 `ACCEPT_ALERT_ONLY` 时保护处于 `FALLBACK_CLOSE` |
| 409 | `CONFLICT` | `RESTING_ORDER_PENDING` | `FALLBACK_CLOSE` 锁前预检发现本任务存在 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图；同时保护转 `MANUAL_REVIEW`、动作 `FAILED` |
| 409 | `CONFLICT` | `UNKNOWN_ORDER_PENDING` | `FALLBACK_CLOSE` 预检发现本任务存在 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 意图；同上 |
| 409 | `CONFLICT` | `VENUE_POSITION_MISMATCH` | `FALLBACK_CLOSE` 的 `verifyClosePositions` 无法证明交易所持仓属于本任务（如合并持仓/交易所数量不符）；同上 |
| 409 | `CONFLICT` | `POSITION_CHANGED` | `FALLBACK_CLOSE` 等待资金桶门期间持仓快照变化（需重试） |
| 409 | `CONFLICT` | `ACCOUNT_OR_USER_MISSING` | `FALLBACK_CLOSE` 找不到任务所属账户或用户 |
| 409 | `CONFLICT` | `TASK_CHANGED` / `BUCKET_CHANGED` | 动作等待期间任务被删除/资金桶键集变化 |
| 409 | `CONFLICT` | 其它平仓链路 `ApiException` 的原始 message（如测试替身 `SIMULATED_CLOSE_FAILURE`） | `FALLBACK_CLOSE` 内层平仓链路抛错；保护转 `MANUAL_REVIEW`、动作 `FAILED`、`fallback_failed` 事件；`code=CONFLICT` 或按原异常枚举 |
| 422 | `VALIDATION_ERROR` | `REAL_ADMISSION_FAILED: <CHECK_CODE>` | `FALLBACK_CLOSE` 预检的 `preflightOrder` 未通过（`messageZh` 为该检查说明）；保护转 `MANUAL_REVIEW`、动作 `FAILED` |
| 422 | `VALIDATION_ERROR` | `PROTECTION_PRICE_INVALID: <原因>` | **计划执行**（非本动作接口）REAL 计划带 `stop`/`target` 但方向非法；见设计文档 §5 |
| 500 | — | 未预期异常（全局 500） | 数据库/系统异常（非预期契约） |

说明：

- 动作业务拒绝（`PROTECTION_STATE_INVALID`/`POSITION_EMPTY`/`POSITION_OPEN`/`FALLBACK_IN_FLIGHT`）的 `message` 就是上述稳定错误码本身（不拼接中文细节）；细节在 `messageZh`、`protection_actions.error_code` 与 `manual_action_rejected` 事件中。
- `FALLBACK_CLOSE` 预检/内层失败时，REST 返回的 `message` 可能是带前缀的原因码（如 `REAL_ADMISSION_FAILED: LEVERAGE_MISMATCH`）或内层原始 message（如 `VENUE_POSITION_MISMATCH`）；动作行 `error_code` 取冒号前的前缀（`ActionExecutor.errorCodeOf`）。
- `FALLBACK_CLOSE` 在预检失败或内层异常时，保护状态若原为终态（`CLOSED/VOIDED`）则不被改写；非终态置 `MANUAL_REVIEW`。

## 5. 幂等语义与 `allowedActions` 规则

### 5.1 幂等语义

- **REST 人工动作**：无 `idempotencyKey`；每次请求生成一条新的 `protection_actions` 行与事件（`action` 成功/拒绝/失败均记录）。业务结果幂等：
  - `REARM` 首次成功后状态变为 `ATTACHING`，重复调用按当前状态判定（通常 409 `PROTECTION_STATE_INVALID`）；
  - `FALLBACK_CLOSE` 通过「终态/无持仓/已有在途非保护平仓单」判断保证不产生第二张在途平仓单，重复调用返回 `ALREADY_CLOSED`/`NO_POSITION`/`EXISTING_CLOSE`（均为 HTTP 200、applied 成功）；
  - `ACCEPT_ALERT_ONLY` 重复调用效果幂等（再次置 `fallback_mode=ALERT_ONLY`，状态按 §3 规则保持/转 `ALERT_ONLY`），仍逐次记录动作/事件；
  - `MARK_RESOLVED` 首次成功后后续返回 `ALREADY_CLOSED`（applied=true，不改状态），仍逐次记录动作/事件。
- **内部接口**：唯一键 `(protection_id, action, idempotency_key)`（`protection_id` 由 `protectionPublicId` 解析）。同 key：
  - 已存在 `APPLIED` 行 → 快速路径/锁内复查直接返回其持久化 `result`（`applied/code/statusBefore/statusAfter/orderPublicId`），不建单、不重复写事件；
  - 已存在 `PENDING` 行（Python 预先插入的自动兜底动作）→ 本次执行并复用该行更新为 `APPLIED`/`FAILED`；
  - 已存在 `FAILED` 行 → 执行器当前逻辑不复用失败结果（仅 `APPLIED` 快速返回），但 `recordAction` 复用同行更新；同 key 不会产生多行。业务上兜底单仍受在途平仓单幂等保护。
  - Python 自动兜底固定使用 `idempotencyKey="auto-fallback"`，Java 不可用时保持 `PENDING` 并按退避重试，恢复后同 key 完成。

### 5.2 `allowedActions` 计算规则

服务端按保护当前状态与当前 `positionQuantity`（该任务当前持仓合计）计算，按固定顺序返回子集：

| 动作 | 加入条件 |
| --- | --- |
| `REARM` | `status ∈ {MANUAL_REVIEW, ALERT_ONLY, RETRY_EXHAUSTED}` 且 `positionQuantity > 0` |
| `FALLBACK_CLOSE` | `status ∉ {CLOSED, VOIDED}` 且 `positionQuantity > 0` |
| `ACCEPT_ALERT_ONLY` | `status ∉ {CLOSED, VOIDED}` 且 `status != FALLBACK_CLOSE` |
| `MARK_RESOLVED` | `status ∉ {CLOSED, VOIDED}` 且 `positionQuantity == 0` |

顺序固定为 `REARM` → `FALLBACK_CLOSE` → `ACCEPT_ALERT_ONLY` → `MARK_RESOLVED`。注意：`allowedActions` 不检查 `fallback_order_id` 是否在途；`REARM` 可能出现在列表里但实际调用仍可能因 `FALLBACK_IN_FLIGHT` 返回 409。客户端应以服务端 409 为准。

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
| `protectionPublicId` | string(UUID) | 是 | 保护 publicId |
| `action` | string | 是 | 仅支持 `FALLBACK_CLOSE`；其它值 400 |
| `reason` | string \| null | 否 | 长度 ≤500 |
| `idempotencyKey` | string | 是 | 幂等键，长度 ≤80；Python 固定 `"auto-fallback"` |

请求示例：

```json
{
  "protectionPublicId": "00000000-0000-4000-8000-000000000201",
  "action": "FALLBACK_CLOSE",
  "reason": "RETRY_EXHAUSTED",
  "idempotencyKey": "auto-fallback"
}
```

- 响应 `200`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `applied` | boolean | 是否应用成功（成功/已有在途/无持仓/已终态均为 `true`；业务失败为 `false`） |
| `code` | string \| null | 失败码（如 `VENUE_POSITION_MISMATCH`、`RESTING_ORDER_PENDING`、`UNKNOWN_ORDER_PENDING`、`REAL_ADMISSION_FAILED` 等）或 `NO_POSITION`；成功建单时为 `null` |
| `statusBefore` | string \| null | 动作前保护状态 |
| `statusAfter` | string \| null | 动作后保护状态（失败通常 `MANUAL_REVIEW`；无持仓不变） |
| `orderPublicId` | UUID string \| null | 创建/复用的平仓单 publicId；无则 null |

成功响应示例：

```json
{
  "applied": true,
  "code": null,
  "statusBefore": "FALLBACK_CLOSE",
  "statusAfter": "FALLBACK_CLOSE",
  "orderPublicId": "00000000-0000-4000-8000-000000000401"
}
```

无持仓/已终态响应示例：

```json
{"applied": true, "code": "NO_POSITION", "statusBefore": "ATTACHED", "statusAfter": "ATTACHED", "orderPublicId": null}
```

```json
{"applied": true, "code": null, "statusBefore": "CLOSED", "statusAfter": "CLOSED", "orderPublicId": null}
```

业务失败（如预检失败/内层链路异常）仍为 HTTP 200，`applied=false`：

```json
{"applied": false, "code": "VENUE_POSITION_MISMATCH", "statusBefore": "FALLBACK_CLOSE", "statusAfter": "MANUAL_REVIEW", "orderPublicId": null}
```

- 状态码：200（包括业务成功、无持仓/已终态，以及预检失败/内层平仓链路失败的 `applied=false` 业务结果）、400（参数/动作校验失败）、401（令牌缺失/错误）、404（令牌未配置，保护不存在/非法 UUID，或保护所属任务已不存在）、409（等待锁期间任务/资金桶变化，如 `TASK_CHANGED`/`BUCKET_CHANGED`）、500（未预期异常）。常规业务结果走 200 响应体；鉴权/参数/不存在/并发任务变化仍按统一错误信封返回。
- 幂等与状态变更：同 §5.1；动作行 `actor=SYSTEM`，失败写 `fallback_failed`，成功写 `fallback_submitted`（首次）或 `manual_action_applied`（已有在途/无持仓/已终态分支）。
- Python 调用失败语义（`admission_api.request_protection_action`）：未配置 token、网络错误/超时、HTTP 非 200、非 JSON、缺少布尔 `applied` → 返回 `unavailable`；保护保持 `FALLBACK_CLOSE`、动作保持 `PENDING` 并按退避重试；Python 不会自行创建平仓单或意图。

## 7. curl 示例（占位假数据）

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

# 人工立即全平（FALLBACK_CLOSE；无持仓返回 200 NO_POSITION）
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
  -d '{"protectionPublicId":"00000000-0000-4000-8000-000000000201","action":"FALLBACK_CLOSE","reason":"RETRY_EXHAUSTED","idempotencyKey":"auto-fallback"}' \
  "http://127.0.0.1:8080/internal/v1/execution/protections/actions"
```

以上示例仅用于本机/测试环境；不得把真实令牌、真实账户 UUID、真实订单号或真实交易所回执写入文档、脚本或证据。
