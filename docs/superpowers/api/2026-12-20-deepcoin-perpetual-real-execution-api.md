# Deepcoin USDT 永续真实执行 API 契约

> 日期：2026-12-20（第 20 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：R20 统一契约，已合入第 21/22 轮增量、第 23 轮契约变更（§12）与第 24 轮契约修正（§13）。J-A（基础）已落地连接校验响应扩展、交易保存/视图的 REAL 路由字段、迁移 V67/V68、`DeepcoinSigner`/`DeepcoinClient`；J-B 已落地资格接口、内部准入接口、提交意图列表接口、统一准入服务、enable/disable REAL 语义、订单落库钩子、信号计划轮询器与只读 `listPendingOrders`。以下字段与实现逐项对齐；AC-7 保持 UNVERIFIED，真实提交总开关默认关闭。
> 关联设计：[Deepcoin 永续真实执行设计](../specs/2026-12-20-deepcoin-perpetual-real-execution-design.md)
> 约束：真实提交总开关默认关闭（`tradepulse.deepcoin.real-submit-armed=false`）；本轮不产生任何真实网络写请求；凭据、签名原文、Passphrase、完整请求头不进入日志、响应、异常消息或文档示例；所有示例中的值均为占位/测试值。

## 0. 通用约定

- 鉴权：业务用户接口使用 `Authorization: Bearer <accessToken>`；内部接口使用 `X-Internal-Token`。
- 错误响应沿用既有格式：

```json
{"code":"VALIDATION_ERROR","message":"ROUTE_CONNECTION_NOT_OWNED","messageZh":"执行连接不属于当前用户（ROUTE_CONNECTION_NOT_OWNED）"}
```

- 时间：ISO-8601 UTC；金额/数量：十进制字符串或 JSON 数字按既有接口风格返回；空值用 `null`。
- `executionChannel` 仅表示真实执行意图，不等于账户模式：`LIVE` 账户 + `SHADOW`（或 `NULL`）交易仍是影子，不得被客户端或界面描述为“正在真实下单”。

## 1. 交易所连接校验响应扩展

`POST /api/v1/exchange/connections/{publicId}/verify`（登录用户，本人连接）及连接创建/列表/详情响应新增字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `status` | string | `PENDING` / `ACTIVE` / `INVALID`（DEEPCOIN 校验成功后为 `ACTIVE`） |
| `statusReason` | string \| null | 最近一次校验结果码；`ACTIVE` 时为 `null` |
| `verified` | boolean | 本次校验/当前连接是否通过验证；网络不可达、缺凭据、业务拒绝均为 `false`，不得把失败表示为成功。**读回口径（F-28）**：创建/列表/详情与校验响应统一为 `status == ACTIVE && statusReason == null && lastVerifiedAt != null`；网络不可达写 `statusReason=NETWORK_UNREACHABLE` 后 GET 读回必为 `false`，恢复重试成功后 `statusReason=null` 且 `lastVerifiedAt` 非空，读回为 `true` |

账户授权接口 `POST /api/v1/accounts/{publicId}/authorization/verify`（及账户详情等返回的 `AccountView`）同样增加 `statusReason` 与 `verified` 字段，`authStatus` 仍为 `UNCONFIGURED/PENDING/ACTIVE/INVALID`；校验失败时 `authError` 以原因码开头（如 `INVALID_API_KEY: ...`），`verified=false`。

响应示例（成功）：

```json
{"publicId":"…","venue":"DEEPCOIN","network":"MAINNET","label":"deepcoin","permissions":"SPOT_READ,SPOT_TRADE",
 "status":"ACTIVE","statusReason":null,"lastVerifiedAt":"2026-12-20T12:00:00.123Z","lastError":null,
 "createdAt":"2026-12-20T11:00:00Z","verified":true}
```

DEEPCOIN 校验失败原因码：

| `statusReason` | HTTP/业务含义 |
| --- | --- |
| `VENUE_NETWORK_UNSUPPORTED` | 连接 `network != MAINNET`（没有已核实测试网，零网络请求） |
| `CREDENTIALS_INCOMPLETE` | 缺 Key/Secret/Passphrase（含密文缺失/解密失败，零网络请求） |
| `INVALID_API_KEY` | 官方错误码 50113 |
| `INVALID_SECRET` | 官方错误码 50111 |
| `INVALID_PASSPHRASE` | 官方错误码 50105 |
| `KEY_ENV_MISMATCH` | 官方错误码 50101 |
| `PERMISSION_DENIED` | 官方错误码 50114，或连接权限声明包含 withdraw/transfer |
| `API_FROZEN` | 官方错误码 50100 |
| `TIMESTAMP_REJECTED` | 官方错误码 50102 / 50112 |
| `IP_NOT_ALLOWED` | 官方错误码 50110 |
| `VENUE_REJECTED` | 其它业务错误码（fail-closed） |
| `NETWORK_UNREACHABLE` | 超时/连接失败/5xx/非 JSON；**连接状态保持不变**（PENDING 仍 PENDING，ACTIVE 仍 ACTIVE），只写 `statusReason` 与 `lastError`，`verified=false` |

- 重新录入授权（`PUT /api/v1/accounts/{publicId}/authorization`）会把连接重置为 `PENDING` 并清空 `statusReason`/`lastError`/`lastVerifiedAt`。
- OKX/BINANCE 校验行为保持不变（响应同样带新增字段）。
- 校验请求采用签名私有只读 `GET /deepcoin/account/uid`，成功后再 `GET /deepcoin/account/balances?ccy=USDT&instType=SWAP`；不发送任何写请求。

## 2. 交易的 REAL 执行意图与执行连接

### 2.1 创建 / 编辑请求

`POST /api/v1/trade-tasks` 与 `PATCH /api/v1/trade-tasks/{publicId}` 新增字段：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `executionChannel` | string | `SHADOW`（缺省/空白归一）\| `REAL`；非法值 400 |
| `executionConnectionPublicId` | string | REAL 时必填，连接 publicId（UUID）；SHADOW/NULL 时忽略并清空连接 |

```json
{"accountPublicId":"…","strategyPublicId":"…","instrumentId":"BINANCE:SWAP:BTC-USDT",
 "interval":"1h","amount":"1000",
 "executionChannel":"REAL","executionConnectionPublicId":"…"}
```

REAL 保存时的结构校验（失败返回 **422**，`code=VALIDATION_ERROR`，`message` 为稳定原因码）：

| `message`（原因码） | 触发条件 |
| --- | --- |
| `ROUTE_CONNECTION_MISSING` | 未提供/非法 UUID/连接不存在 |
| `ROUTE_CONNECTION_NOT_OWNED` | 连接 `user_id` ≠ 交易属主 |
| `ROUTE_CONNECTION_ACCOUNT_MISMATCH` | 连接绑定的 `account_id` ≠ 交易账户（含未绑定） |
| `ROUTE_CONNECTION_VENUE` | 连接 `venue` ≠ `DEEPCOIN` |
| `ROUTE_CONNECTION_NETWORK` | 连接 `network` ≠ `MAINNET` |
| `ROUTE_CONNECTION_NOT_ACTIVE` | 连接 `status` ≠ `ACTIVE` |

- 开启中的交易修改 `executionChannel` 或更换/清空执行连接：**400**（`VALIDATION_ERROR`，`messageZh` 包含“先关闭交易再修改”）；同值提交不算变更。
- 开启中的 REAL 交易修改账户/策略/标的/周期仍走既有“先关闭”规则；保存时路由与最终账户不一致返回 422 `ROUTE_CONNECTION_ACCOUNT_MISMATCH`。
- SHADOW 或 `NULL` 时 `execution_connection_id` 清空；旧任务（字段 `NULL`）升级后保持影子。

### 2.2 交易视图扩展

`TradeTaskView`（列表/详情/创建/编辑/开启/关闭响应）新增：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `executionChannel` | string | `SHADOW`（存量 `NULL` 归一）\| `REAL` |
| `executionConnection` | object \| null | REAL 交易为连接摘要，影子为 `null` |
| `realSubmitArmed` | boolean | 部署级真实提交开关（`tradepulse.deepcoin.real-submit-armed`，默认 `false`）；只读，不受请求体影响 |

```json
"executionChannel":"REAL",
"executionConnection":{"publicId":"…","venue":"DEEPCOIN","network":"MAINNET",
  "label":"deepcoin","status":"ACTIVE","statusReason":null},
"realSubmitArmed":false
```

连接摘要不包含任何密钥、密文或鉴权头。

### 2.3 开启（enable）响应

实现位置：`TradeTaskService#doEnable`（方法调用 `RealExecutionAdmissionService#evaluateTaskEligibility(task, "LONG", true)`），响应记录 `EnableTradeTaskResponse(ok, task, noticeZh, realNoticeZh, failures)`。

- REAL 交易在既有开启校验之后追加资格/开启口径准入（最小量 `minSz×ctVal`、按 1 倍杠杆估算、不比较数值杠杆、跳过尚未满足的订阅一致性）。失败时 HTTP 422，`failures` 沿用 `EnableTradeTaskResponse.Failure{code,messageZh,hintZh}`（部署开关关闭时含 `REAL_SUBMIT_DISARMED`）。
- REAL 交易开启成功：`ok=true`、`noticeZh=null`、`realNoticeZh`「真实执行已开启：订单将发送到 Deepcoin USDT 永续（全仓/合并仓位）」（Web 读取 `noticeZh ?? realNoticeZh`），`task.realSubmitArmed` 为部署开关值；开启后状态为 `RUNNING`（`pauseReason=null`），只有影子交易在实盘账户上显示 `SHADOW`。
- 影子交易仍返回既有 `LIVE_SHADOW_NOTICE_ZH`（`realNoticeZh=null`）。

### 2.4 停用（disable）、挂单与 D3 语义

实现位置：`TradeTaskService#disable`。

- `closePositions=false`：REAL 交易在已持有 `trade_tasks` 行锁后，以 `FOR UPDATE` 锁定本交易全部 `order_submit_intents` 行（F-22，与 Java consume 的 `PENDING→SENDING` CAS 串行化）并在行锁内复核状态：`PENDING` 意图本地取消（`CANCELED`，零外写）；`OPEN/PARTIAL` 仅在部署开关开启且路由可用时置 `CANCEL_PENDING`（由 Python 发一次撤单），否则保持原状并记日志「真实撤单未开启，挂单仍在交易所」；`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 状态不动，交由对账恢复/人工处置。本交易任一意图若绑定了短期授权令牌（`admission_token` 非空），停用时先写 `admission_revoked_at=now`、`admission_revoked_reason=TASK_DISABLED`（所有状态均撤销令牌）；不触碰其它交易/来源不明订单。
- `closePositions=true`：先完成全部校验再变更；若本交易存在 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图，返回 409（`code=CONFLICT`、`message=RESTING_ORDER_PENDING`），`messageZh` 为「本交易仍有 N 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓（RESTING_ORDER_PENDING）」，任务保持开启且不新增平仓单/意图；若存在 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 意图返回 409 `UNKNOWN_ORDER_PENDING`；本地 REAL 持仓与交易所持仓方向/张数不能完全证明一致返回 409 `VENUE_POSITION_MISMATCH`；全部通过后为本交易每个持仓份额行创建市价平仓单 + `PENDING` 意图，由 Python 执行。
- D3：只处理 `trade_task_id` 归属本交易的订单/意图/持仓；不撤销其它交易或来源不明订单；停用并平仓遇到本交易仍挂着或撤单处理中的订单按 409 `RESTING_ORDER_PENDING` 拒绝，不自动全平。

## 3. 资格评估接口

实现位置：`ExecutionEligibilityController`（`GET /api/v1/execution/eligibility`）与 `ExecutionEligibilityService`（`forTask` / `forAccount`）。

`GET /api/v1/execution/eligibility`（登录用户）

查询参数（二选一）：

- `tradeTaskPublicId=<uuid>`：评估已存在交易（含 `TASK_*` 检查）；REAL 走资格口径 `evaluateTaskEligibility(task, "LONG", false)`；
- `accountPublicId=<uuid>&instrumentId=<行情标的>&connectionPublicId=<uuid 可选>`：新建交易前预估（跳过 `TASK_*`、策略/订阅检查）；未传 `connectionPublicId` 时回退账户已绑定连接；`connection` 摘要返回实际使用的连接。

响应：

```json
{
  "executionChannel": "REAL",
  "realSubmitArmed": false,
  "allowed": false,
  "connection": {
    "publicId": "…", "venue": "DEEPCOIN", "network": "MAINNET",
    "label": "…", "status": "ACTIVE", "statusReason": null
  },
  "checks": [
    {"code": "REAL_SUBMIT_DISARMED", "passed": false,
     "messageZh": "本轮未开启真实下单：部署级真实提交开关处于关闭状态"}
  ],
  "blockedCodes": ["REAL_SUBMIT_DISARMED"]
}
```

- `checks` 按统一准入固定顺序、任一失败即短路返回已执行检查（未执行的检查不列出）；`blockedCodes` 为未通过检查的 code 列表；`realSubmitArmed` 直接来自 `tradepulse.deepcoin.real-submit-armed`。
- 影子交易（`NULL`/`SHADOW`）返回 `executionChannel="SHADOW"`、`connection=null`、`checks=[]`、`blockedCodes=[]`、`allowed=false`。
- 交易/账户不存在或不属于当前用户按既有 404 口径处理；参数非法（参数二选一冲突、缺 `instrumentId`、UUID 非法、连接非本人/不存在）返回 400 或 404（连接非本人按 404）。

## 4. 内部准入接口

实现位置：`InternalExecutionAdmissionController#admission`（`SecurityConfig` 中 `/internal/v1/execution/admission` 为 `permitAll`，由控制器自行校验令牌）。

`POST /internal/v1/execution/admission`

- 认证头：`X-Internal-Token`，与 `tradepulse.internal-token`（`TRADEPULSE_INTERNAL_TOKEN`）做常量时间比较；未配置令牌时返回 **404**（沿用 `InternalRiskController` 模式）；令牌缺失或错误返回 **401**。
- 请求体：`{"orderId": 123}`（`orders.id`）。
- 响应 `200`（F-26 新增 `authorization`，失败时为 `null`）：

```json
{"allowed": true, "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": true, "messageZh": "…"}], "snapshot": {
  "instId": "BTC-USDT-SWAP", "ctVal": "0.001", "ctValCcy": "BTC", "lotSz": "1", "minSz": "1",
  "tickSz": "0.1", "maxMktSz": "200000", "maxLmtSz": "100000", "contracts": "3", "leverage": 5,
  "refPrice": "100000", "initialMargin": "60", "feeBuffer": "0.3", "safety": "3", "required": "63.3"
}, "authorization": {
  "token": "32位大写HEX（UUID 去连字符）",
  "expiresAt": "2026-12-20T12:00:30.000Z",
  "gate": {"version": 2, "taskId": 1, "userId": 1, "accountId": 1, "connectionId": 1,
    "subscriptionId": 1, "strategyId": 1, "allocationId": 1, "instrumentId": "BINANCE:SWAP:BTC-USDT",
    "interval": "1h", "amount": "60000", "issuedAtMicros": 1790000000000000, "expiresAtMicros": 1790000030000000,
    "task": {"id": 1, "userId": 1, "accountId": 1, "strategyId": 1, "subscriptionId": 1,
      "instrumentId": "BINANCE:SWAP:BTC-USDT", "interval": "1h", "amount": "60000",
      "executionMode": "AUTO", "enabled": true, "suspendedReason": null, "archived": false,
      "executionChannel": "REAL", "executionConnectionId": 1, "allocationId": 1, "origin": "MANUAL",
      "sharedBucket": true, "riskPct": null, "maxNotionalPerOrder": null, "maxAutoOrdersPerDay": null},
    "account": {"id": 1, "status": "ACTIVE", "mode": "LIVE", "assetClass": "CRYPTO"},
    "connection": {"id": 1, "userId": 1, "accountId": 1, "venue": "DEEPCOIN", "network": "MAINNET",
      "status": "ACTIVE", "statusReason": null, "lastVerifiedAtMicros": 1790000000000000},
    "subscription": {"id": 1, "status": "ACTIVE", "executionJson": {"mode": "LIVE", "accountPublicId": "…"}},
    "strategy": {"id": 1, "userId": 1, "status": "ACTIVE", "assetClass": "CRYPTO"},
    "riskState": {"killTriggeredAtMicros": null, "cooldownUntilMicros": null},
    "riskLimits": [{"scope": "USER", "ownerId": 1, "values": {
      "MAX_RISK_PCT": {"lowValue": "100", "mediumValue": "200", "highValue": "300", "action": "REJECT"}}}],
    "allocation": {"id": 1, "status": "ACTIVE", "allocatedAmount": "60000", "riskPct": null,
      "maxPositionNotional": null, "values": {"publicId": "…", "userId": 1, "accountId": 1,
        "strategyId": 1, "origin": "MANUAL"}},
    "bucket": {"allocationId": 1, "allocatedAmount": "60000", "status": "ACTIVE", "usedMargin": "0"},
    "executionMode": {"mode": "AUTO", "maxNotionalPerOrder": null, "maxAutoOrdersPerDay": 3,
      "acknowledgedRisk": true, "values": {"id": 1, "accountId": 1, "strategyId": 1,
        "instrumentId": "BINANCE:SWAP:BTC-USDT"}},
    "price": {"instrumentId": "BINANCE:SWAP:BTC-USDT", "interval": "1h", "openTimeMicros": 1790000000000000, "close": "100000"},
    "localPositions": [{"id": 10, "direction": "LONG", "quantity": "0.01"}],
    "occupancy": {"otherTradePositions": [], "otherActiveIntents": []},
    "exchange": {"equity": "100000", "available": "1000000",
      "positions": [{"instId": "BTC-USDT-SWAP", "posSide": "long", "contracts": "10", "notional": "1000"}],
      "pendingOrders": [{"instId": "BTC-USDT-SWAP", "clOrdId": "TP…", "notional": "100"}]}}
}}
```

- `snapshot` 为 `AdmissionSnapshot{instId, ctVal, ctValCcy, lotSz, minSz, tickSz, maxMktSz, maxLmtSz, contracts, leverage, refPrice, initialMargin, feeBuffer, safety, required}`；在尚未完成规格/价格/保证金计算即失败的检查（如 `REAL_SUBMIT_DISARMED`、路由、风险、规格、杠杆）中为 `null`；进入金额计算后的失败（如 `MARGIN_INSUFFICIENT`、`BUCKET_BUDGET_EXCEEDED`、D3/持仓/未成交单校验）仍返回已计算的 `snapshot`。非 REAL 订单响应 422 不进入准入，不返回 snapshot。
- **短期授权（F-26，gate v2；第 22 轮已升为 gate v3，第 23 轮 executionMode 形状与锁序见 §11/§12）**：仅当准入 `allowed=true` 时签发。服务在事务内 `SELECT … FOR UPDATE` 锁定该订单的 `order_submit_intents` 行：意图不存在 → `allowed=false` 并追加 `INTENT_MISSING`；状态非 `PENDING` → `allowed=false` 并追加 `INTENT_NOT_PENDING`（`authorization=null`，不写意图）；缺少风控快照等上下文 → `ADMISSION_CONTEXT_MISSING`。成功时 token 为 32 位大写 hex，`expiresAt = issuedAt + 30s`（第 22 轮起 `min(issuedAt+30s, freshUntil)`，见 §11.1），gate JSON 落库到 `admission_token/admission_issued_at/admission_expires_at/admission_snapshot`（清空 `admission_consumed_at/admission_revoked_at/admission_revoked_reason`）；重复调用会替换 token，旧 token 失效。
- **gate v2 分段与字段（以下为第 20/21 轮基线，全部为语义字段，不含 `updatedAtMicros`；第 22 轮升 gate v3 见 §11，第 23 轮 executionMode/状态集合更新见 §12）**：
  - `task`：`id,userId,accountId,strategyId,subscriptionId,instrumentId,interval,amount,executionMode,enabled,suspendedReason,archived,executionChannel,executionConnectionId,allocationId,origin,sharedBucket,riskPct,maxNotionalPerOrder,maxAutoOrdersPerDay`（排除 `public_id/name/notes/created_at/updated_at` 与计划时间列）；
  - `account`：`id,status,mode,assetClass`（不含本地 `cash`）；
  - `connection`：`id,userId,accountId,venue,network,status,statusReason,lastVerifiedAtMicros`；
  - `subscription`：`id,status,executionJson`；`strategy`：`id,userId,status,assetClass`；
  - `riskState`：`null` 或 `{killTriggeredAtMicros,cooldownUntilMicros}`；
  - `riskLimits`：适用集合（`SYSTEM` + `USER(owner=userId)` + `ACCOUNT(owner=accountId)`，按 id 升序），每项 `{scope,ownerId,values}`，`values` 以 `limit_key` 为键展开 `risk_limit_items` 的 `{lowValue,mediumValue,highValue,action}`（`risk_limits` 头本身只有 `scope/owner_id/updated_at`，数值在明细表，全部纳入语义比较）；
  - `allocation`：`null` 或 `{id,status,allocatedAmount,riskPct,maxPositionNotional,values:{publicId,userId,accountId,strategyId,origin}}`；
  - `bucket`：`null` 或 `{allocationId,allocatedAmount,status,usedMargin}`，`usedMargin` 为同 `allocation_id` 下非终态 `OPEN` 意图（不含本意图）的 `est_margin` 之和（第 23 轮归属口径扩展为含 NULL allocation 归属回退桶，见 §12.3）；
  - `executionMode`：`null` 或 `{mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk,values:{id,accountId,strategyId,instrumentId}}`（**第 23 轮改为 `{effective:{scope,mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk},chain:[...]}`，见 §12.1**）；
  - `price`：`{instrumentId,interval,openTimeMicros,close}`（最新 K 线）；`localPositions`：本交易 `quantity>0` 的行（id 升序，`{id,direction,quantity}`）；
  - `occupancy`：`{otherTradePositions:[{tradeTaskId,direction,quantity}], otherActiveIntents:[{id,tradeTaskId,state,direction,positionEffect}]}`；持仓取同账户+市场标的 `quantity>0` 的其他交易；意图仅取同账户+`instId`、非终态、**其他交易**的意图（本交易自己的其他意图不计入）；
  - `exchange`：来自 F-23 交易所只读快照（零仓持仓/零名义挂单行不入快照），Java consume 不重建/不比较，仅由 Python 做交易所状态容忍比较。
- 请求体 `orderId` 缺失或非正整数返回 **400**；订单不存在：**404**；非 REAL 订单（交易非 REAL、订单 mode≠LIVE、venue≠DEEPCOIN 或 connection_id 为空）：**422**，`code=VALIDATION_ERROR`，`message=ORDER_NOT_REAL`。
- 200 响应 `allowed` / `checks`（`[{code,passed,messageZh}]`）/ `snapshot` / `authorization` 与订单口径准入一致；本接口只读，零交易所写请求。失败时 `authorization` 为 `null`；准入通过但授权签发失败时在 `checks` 末尾追加 `{code,passed:false,messageZh}`。
- Python 调用失败/超时/非 200/不可解析一律按不允许（fail-closed，`ADMISSION_UNAVAILABLE`），零外部写请求；授权缺失/过期/被撤销/快照对比失败同样不得发送。

### 4.1 消费短期授权（Java 原子复核 + CAS）

实现位置：`InternalExecutionAdmissionController#consume` 与 `RealExecutionPermitService#consume`。

`POST /internal/v1/execution/admission/consume`

- 认证头与 `/internal/v1/execution/admission` 完全一致：`X-Internal-Token`；未配置令牌 404，缺失/错误 401。请求体：`{"orderId": 123, "token": "32位大写HEX"}`；`orderId` 非正整数或 `token` 为空返回 **400**，订单不存在返回 **404**。
- 响应 `200`：成功仅 `{"allowed": true}`；拒绝为 `{"allowed": false, "code": "...", "messageZh": "..."}`。成功表示意图已由 Java 在同一事务内从 `PENDING` 置为 `SENDING`、`send_attempts+1`、`last_submitted_at=now`、`admission_consumed_at=now`；**不修改 `orders` 表**（由 Python 在成功后自行推进 `NEW→SUBMITTED` 并发送），事务内无任何交易所 HTTP 调用。
- 固定锁序（全部在 Java 应用角色事务内，行锁毫秒级）：`trade_tasks FOR SHARE` → **账户级执行模式共享咨询锁**（`pg_advisory_xact_lock_shared`，key = `0x545045584D4F0000 + accountId`；写者 `ExecutionModeService.upsert` / `ExecutionModeGuard.forceManualForAccount` / `forceManualForScope` 在各自事务最前面取排他锁）→ `order_submit_intents FOR UPDATE`（**本意图 + occupancy.otherActiveIntents + bucket.usedMargin 候选意图合并成一条 `SELECT … WHERE id IN (…) ORDER BY id FOR UPDATE`**；F-34 后 bucket 候选包含显式 `allocation_id = bucketId` 或 `allocation_id IS NULL` 且归属本桶的 OPEN 意图；加锁前先用普通查询取候选 id 集合，加锁后复核集合未变，变了分别按 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED` 拒绝）→ `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（适用集合与 `risk_limit_items`）→ `strategy_allocations`（目标桶行 `FOR SHARE`；第 24 轮起写者 `createRealSubmitIntent`/`apply_perp_fill` 对同一桶行 `FOR UPDATE`，见 §13.2）→ `position_allocations` → `execution_modes`（账户全部行，按 id 升序 `FOR SHARE`）→ `positions`（本交易 localPositions 行 + occupancy 其他交易持仓行 + F-34 NULL allocation 但归属当前桶的持仓行）均 `FOR SHARE`。整体锁序为 `trade_tasks → 执行模式咨询锁 → 意图/其余门禁行`。单条按 id 升序锁定同一资金桶的两笔并发 consume，避免相互等待意图行锁形成环。**调用方在 consume 期间不得持有任何门禁表行锁**（如 `accounts`/`positions FOR UPDATE`），否则会阻塞 consume 并可能与其意图行锁形成死锁；Java consume 事务开始处执行 `SET LOCAL lock_timeout = '3s'`，任何门禁行锁等待超过 3 秒即失败。
- 令牌与时钟校验（F-36）：取得意图行锁后先做时间无关结构校验：token 必须等于 `admission_token`（`ADMISSION_PERMIT_INVALID`）→ 未撤销（`ADMISSION_PERMIT_REVOKED`）→ 未消费（`ADMISSION_PERMIT_CONSUMED`）→ `state=PENDING`（`ADMISSION_PERMIT_INVALID`），保持既有拒绝码优先级。**所有门禁行锁（`accounts → … → execution_modes → positions`）取完后统一获取最新 `now`**，再校验未过期（`expires_at <= now` 即 `ADMISSION_PERMIT_EXPIRED`）；后续实时行情新鲜度、`ordersDayStart`、当日订单计数与 `claimPermitForSending` CAS 全部使用同一最新 `now`，不使用锁前捕获的时间。
- **锁冲突重试（`ADMISSION_CONSUME_BUSY`）**：控制器在事务代理之外捕获 `PessimisticLockingFailureException`（含 `CannotAcquireLockException`，对应 PostgreSQL 55P03 `lock_timeout` 与 40P01 `deadlock_detected`）以及 `ConcurrencyFailureException`；此时事务已回滚，返回 HTTP 200 `{"allowed":false,"code":"ADMISSION_CONSUME_BUSY","messageZh":"门禁行锁忙，请稍后重试"}`。该码可重试，Python 不得据此拒绝或取消订单，应稍后重试 consume；拒绝时意图仍 `PENDING`、`admission_consumed_at` 为空、零交易所写。其它异常保持 500，Python 按 fail-closed 处理。
- 分段比较与拒绝码（**OPEN** 全部分段，任一段不等即拒绝且不写库）：`task`→`TASK_CHANGED`（**仅 OPEN** 且 `enabled` 变化 → `TASK_DISABLED`；`archived` 变为 true → `TASK_ARCHIVED`）；`account`→`ACCOUNT_FROZEN`；`connection`→`ROUTE_INVALID`；`subscription`→`SUBSCRIPTION_MISMATCH`；`strategy`→`STRATEGY_MISMATCH`；`riskState`→`RISK_KILL_SWITCH`/`RISK_COOLDOWN`/`RISK_STATE_CHANGED`；`riskLimits`→`RISK_LIMIT_CHANGED`；`positionAllocation`→`POSITION_ALLOCATION_CHANGED`（只比较 `effective`）；`allocation`→`ALLOCATION_CHANGED`；`bucket`→`BUCKET_BUDGET_EXCEEDED`；`executionMode`→`EXECUTION_MODE_CHANGED`（第 23 轮比较整条解析 resolution：`effective` + `chain`）；`price`→`PRICE_CHANGED`（实时行情过期→`PRICE_STALE`）；`localPositions`→`LOCAL_POSITION_CHANGED`；`unknownPendingIntents`→`UNKNOWN_ORDER_PENDING`（状态集合 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`）；`ordersToday`→`ORDERS_PER_DAY_CHANGED`；`occupancy`→`D3_TRADE_OCCUPIED`；`exchange` 段不比较。
- **bucket 比较例外（预算不等式，不做 usedMargin 精确相等）**：`allocationId/allocatedAmount/status` 与快照精确相等；`usedMargin` 在锁内重算后必须满足 `usedMargin + 本意图 est_margin ≤ allocatedAmount`（与准入 `checkBucket` 同口径；F-34 归属包含显式 `allocation_id = bucketId` 以及 `allocation_id IS NULL` 且 task 归属本桶的行，仅 `trade_task_id` 非空；排除终态与非 OPEN 意图、排除本意图），不满足才返回 `BUCKET_BUDGET_EXCEEDED`。签发后同桶被另一笔新意图正常占用且未超预算时，不应误拒先到的订单。F-34 归属细节见 §12.3；第 24 轮补齐桶级写者串行化，见 §13.2。
- **CLOSE 减仓豁免（按 `intent.position_effect` 区分）**：CLOSE 只比较 `task`、`account`、`connection`、`price`、`localPositions`；跳过 `subscription`、`strategy`、`riskState`、`riskLimits`、`allocation`、`bucket`、`executionMode`（含第 23 轮整条解析链）、`positionAllocation`、`unknownPendingIntents`、`ordersToday`、`occupancy`。其中 `task` 比较对 CLOSE 忽略 `enabled` 与 `suspendedReason`（停用/暂停不阻止平仓），`archived` 由 false 变 true 仍返回 `TASK_ARCHIVED`，其它任务字段变化仍返回 `TASK_CHANGED`；`account` 变化→`ACCOUNT_FROZEN`，`connection` 变化→`ROUTE_INVALID`，`price` 变化→`PRICE_CHANGED`，`localPositions` 变化→`LOCAL_POSITION_CHANGED`。因此签发后触发熔断、任务停用、桶超预算、执行模式变化或出现其它交易同标的持仓/意图均不阻止 CLOSE 发送，与准入时「平仓只减仓不受限」一致；所有拒绝路径仍零交易所写、不修改意图。
- **设计原因**：`runtime_executor` 角色遵循最小权限，仅对 `trade_tasks`/`risk_states` 有 SELECT，对 `risk_limits`/`strategy_allocations`/`execution_modes` 无任何权限；PostgreSQL 的 `SELECT … FOR SHARE` 需要 UPDATE 权限，旧方案让 Python 对门禁表加 `FOR SHARE` 会在生产角色下 `permission denied`，导致所有真实订单被拒。现改为 Java 在自己的事务/行锁下完成原子复核与 CAS，Python 不再对门禁表加锁或读取这些表，只调用本接口并在 `allowed=true` 后才发送；角色脚本与最小权限不变（第 24 轮 F-34 残余例外见下）。**第 24 轮 F-34 残余例外**：`db.apply_perp_fill` 入账前对 `strategy_allocations` 目标桶行 `FOR UPDATE`（见 §13.2），需在角色授权中为 `runtime_executor` 补齐该表 `SELECT, UPDATE`；不授予 `risk_limits`/`execution_modes` 权限，不新增 Flyway 迁移。

## 5. 提交意图列表

实现位置：`TradeTaskController#submitIntents` 与 `SubmitIntentQueryService`。

`GET /api/v1/trade-tasks/{publicId}/submit-intents`（登录用户，本人交易；交易不存在或非本人 404；未登录 401）

- 按意图 `id` 倒序返回本交易 `order_submit_intents` 列表；**不返回 `raw_last_response`**（原始交易所回执只在内部对账使用）。
- 响应为 **JSON 数组**（不是 `{items,total}` 分页对象）；每项字段如下（十进制字段统一为去尾零的字符串）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `orderPublicId` | UUID | 本地订单 publicId |
| `clientOrderId` | string | 交易所客户单号（20 位大写字母数字） |
| `venueOrderId` | string \| null | 交易所订单号 |
| `instId` | string | Deepcoin `instId` |
| `marketInstrumentId` | string | 行情标的（如 `BINANCE:SWAP:BTC-USDT`） |
| `direction` | string | `LONG` / `SHORT` |
| `positionEffect` | string | `OPEN` / `CLOSE` |
| `orderType` | string | `MARKET` / `LIMIT` |
| `contracts` | string | 张数（整数） |
| `filledContracts` | string | 已成交张数 |
| `avgFillPx` | string \| null | 成交均价 |
| `feeTotal` | string | 手续费合计 |
| `feeCcy` | string \| null | 手续费币种（仅支持 USDT；其它进入 `BOOKING_HELD`） |
| `realizedPnl` | string | 已实现盈亏（仅平仓累加） |
| `state` | string | `PENDING/SENDING/UNKNOWN/MANUAL_REVIEW/OPEN/PARTIAL/FILLED/CANCELED/REJECTED/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD` |
| `lastReason` | string \| null | 最近原因码（含第 23 轮 `SUBMIT_IN_FLIGHT`/`SUBMIT_NOT_STARTED`/`SUBMIT_UNCERTAIN_MANUAL_REVIEW`/`MANUAL_REVIEW_NOT_SUBMITTED` 与既有准入/许可/引擎码） |
| `lastDetail` | string \| null | 最近明细 |
| `createdAt` / `updatedAt` | Instant | 时间 |

状态展示必须诚实：`SENDING`/`UNKNOWN` →「待核对」；`MANUAL_REVIEW` →「待人工处置」（确定性人工终态，自动对账不再推进）；`BOOKING_HELD` →「入账暂停，待人工处理」；`CANCEL_PENDING`/`CANCEL_SENDING` →「撤单处理中」。`lastReason` 新码显示为：`SUBMIT_IN_FLIGHT`「正在确认外部提交结果」、`SUBMIT_NOT_STARTED`「未开始外部提交，已本地拒绝」、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`「提交结果不明，转人工处置」、`MANUAL_REVIEW_NOT_SUBMITTED`「人工确认未提交」；Web 映射（`SUBMIT_INTENT_STATE_LABELS`、`REAL_ADMISSION_REASON_LABELS`、`ORDER_REJECT_REASON_LABELS`）已同步，`MANUAL_REVIEW` 徽标色调为 `danger`。本接口仍**不返回 `raw_last_response`**（人工处置证据只存内部表，见设计 §4.4.4）。

## 6. 统一准入原因码全表

固定顺序、任一失败即短路；平仓不受 `TASK_DISABLED`、`RISK_KILL_SWITCH`、`RISK_COOLDOWN`、D3 限制（只减仓），实现还跳过订阅一致性、保证金与桶预算检查。

两种口径（同表同顺序）：

- **订单口径**：订单落库钩子与内部准入接口，使用订单真实方向/开平/类型/杠杆/数量/限价，校验数值杠杆。
- **资格/开启/计划口径**：`GET eligibility`、enable、轮询器计划生成前，无具体订单，方向按调用方（任务/账户资格默认 `LONG`、计划按信号方向）、开平 `OPEN`、类型 `MARKET`、`baseQty=minSz×ctVal`；不校验 `LEVERAGE_OUT_OF_RANGE` 与数值 `LEVERAGE_MISMATCH`，仅要求杠杆信息可读且回显 `cross/merge`；保证金/桶预算按最小量与 1 倍杠杆估算。账户级资格跳过 `TASK_*` 与策略/订阅；enable 跳过 `TASK_DISABLED` 与订阅一致性。

| 顺序 | 原因码 | 说明 |
| --- | --- | --- |
| 1 | `REAL_SUBMIT_DISARMED` | 部署开关关闭；`messageZh`「本轮未开启真实下单：部署级真实提交开关处于关闭状态」 |
| 2 | `TASK_NOT_REAL` | 非显式 REAL（资格展示用，不算失败拒绝） |
| 2 | `TASK_DISABLED` | 仅开仓：交易未开启或被暂停 |
| 2 | `TASK_ARCHIVED` | 交易已归档 |
| 3 | `ROUTE_CONNECTION_MISSING` | 缺少执行连接/连接不存在 |
| 3 | `ROUTE_CONNECTION_NOT_OWNED` | 连接非交易属主 |
| 3 | `ROUTE_CONNECTION_ACCOUNT_MISMATCH` | 连接绑定的账户 ≠ 交易账户 |
| 3 | `ROUTE_CONNECTION_VENUE` | 连接非 DEEPCOIN |
| 3 | `ROUTE_CONNECTION_NETWORK` | 连接非 MAINNET |
| 3 | `ROUTE_CONNECTION_NOT_ACTIVE` | 连接非 ACTIVE |
| 4 | `ACCOUNT_FROZEN` | 账户冻结 |
| 4 | `ACCOUNT_NOT_LIVE` | 账户 mode ≠ LIVE 或 asset_class ≠ CRYPTO |
| 5 | `RISK_KILL_SWITCH` | 既有熔断 |
| 5 | `RISK_COOLDOWN` | 既有冷静期（仅开仓） |
| 5 | `RISK_LIMIT_BREACH` | 现有 `OrderRiskEvaluator.evaluateCore(mode=LIVE)` 被拦 |
| 6 | `STRATEGY_MISMATCH` | 策略非 ACTIVE / 非属主 / asset_class 不一致 |
| 6 | `SUBSCRIPTION_MISMATCH` | 订阅非 ACTIVE 或执行配置账户/资金桶不一致 |
| 7 | `INSTRUMENT_NOT_MAPPED` | 行情标的无 `BINANCE:SWAP:*` → Deepcoin 映射 |
| 8 | `VENUE_READ_FAILED` | 交易所只读预检任一读失败（fail-closed） |
| 8 | `INSTRUMENT_SPEC_INVALID` | 规格缺失/非正/非 live/非 USDT 计价/非 linear |
| 8 | `LEVERAGE_OUT_OF_RANGE` | 杠杆不在 1–10 |
| 8 | `LEVERAGE_MISMATCH` | 交易所只读 `lever`/`mgnMode`/`mrgPosition` 与订单不一致（绝不调设杠杆） |
| 8 | `ORDER_COMBO_UNSUPPORTED` | 方向/开平/保证金模式组合不在固定表 |
| 8 | `SIZE_BELOW_MIN` | 张数低于 `minSz` |
| 8 | `SIZE_ABOVE_MAX` | 张数高于 `maxMktSz` / `maxLmtSz` |
| 8 | `PRICE_MISSING` | 缺少最新收盘价/限价 |
| 8 | `PRICE_STALE` | 最新收盘价超过 max(3×周期, 5 分钟) |
| 8 | `MARGIN_INSUFFICIENT` | 估算保证金 + 手续费缓冲 + 安全余量 > 交易所 `availBal(USDT)` |
| 8 | `BUCKET_BUDGET_EXCEEDED` | 本地资金桶预算不足 |
| 9 | `D3_TRADE_OCCUPIED` | 仅开仓：同账户同合约存在其它交易的非终态意图或 REAL 持仓 |
| 9 | `UNKNOWN_ORDER_PENDING` | 仅开仓：本交易存在 SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW 意图 |
| 9 | `VENUE_POSITION_UNATTRIBUTED` | 交易所该合约持仓无法逐笔证明完全等于本交易本地归属持仓 |
| 9 | `VENUE_ORDER_UNATTRIBUTED` | 交易所未成交单存在不属于本账户连接下本地意图的 `clOrdId` |
| 10 | `POSITION_NOT_OWNED` | 平仓：本地无本交易持仓行 |
| 10 | `VENUE_POSITION_INSUFFICIENT` | 平仓：交易所对应 `instId/posSide` 持仓张数不足 |

停用并平仓（`POST /api/v1/trade-tasks/{publicId}/disable` 且 `closePositions=true`）的 409 拒绝码：`RESTING_ORDER_PENDING`（存在 OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING 挂单或撤单处理中意图，先于其它校验）、`UNKNOWN_ORDER_PENDING`（存在 SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW 意图）、`VENUE_POSITION_MISMATCH`（交易所持仓无法逐笔证明与本交易本地持仓完全一致）。`closePositions=false` 停用时上述 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 意图状态不动、仅撤销令牌。

### 6.1 界面原因码展示

界面将未知原因码回退显示原码；Web 侧 `REAL_ADMISSION_REASON_LABELS` 覆盖上表全部码，并经 `ORDER_REJECT_REASON_LABELS` 展开同时覆盖意图 `lastReason`、订单 `rejectReason` 与 `ADMISSION_DENIED:` 前缀。第 23 轮已同步新增原因码 `SUBMIT_IN_FLIGHT`（正在确认外部提交结果）、`SUBMIT_NOT_STARTED`（未开始外部提交，已本地拒绝）、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`（提交结果不明，转人工处置）、`MANUAL_REVIEW_NOT_SUBMITTED`（人工确认未提交）与 `MANUAL_REVIEW` 状态标签（zh「待人工处置」/en「Manual review required」，tone=danger），以及既有 O-7 原因码 `ADMISSION_CONSUME_UNAVAILABLE`（「短期授权服务暂不可用」）、`PERMIT_CONSUMED_NOT_SENT`（「授权已消费但订单未发送」）；组件（`TradeDetail`）无需改动，只需标签表同步。

**F-34 桶归属口径简述（影响 `BUCKET_BUDGET_EXCEEDED` 判定）**：意图/持仓仅 `trade_task_id IS NOT NULL` 计入；显式 `allocation_id = bucketId` 计入；`allocation_id IS NULL` 时仅当其 task 与桶同账户且（`task.allocationId == bucketId` 或（`task.allocationId IS NULL` 且 `task.strategyId == bucket.strategyId`））才计入；非本桶/非本任务/无任务不猜、不计入，含跨合约共享同一回退桶的 NULL 归属 OPEN 意图与 REAL 持仓。详见设计 §18.3 与本文档 §12.3。第 24 轮 F-34 残余补齐桶级写者串行化：Java `PaperService.createRealSubmitIntent` 保存新意图前、Python `db.apply_perp_fill` 入账写 REAL 持仓前分别按 `order.allocationId → task.allocationId → (accountId, strategyId)` / `intent.allocationId → task.allocationId → (task.accountId, task.strategyId)` 回退桶解析目标桶并以 `FOR UPDATE` 锁同一 `strategy_allocations` 桶行（锁序 `intents→accounts→orders→strategy_allocations→positions`），与 issue/consume 目标桶行 `FOR SHARE` 互斥；覆盖 NULL allocation、显式分仓与跨合约共享回退桶，等待写者提交后重新加载候选/持仓重算，无需新迁移；详见 §13.2 与设计 §19.2。

### 6.2 订单落库准入失败与 REAL 路径说明

实现位置：`PaperService#doCreateOrder` 钩子与 `PaperService#createRealSubmitIntent`。REAL 交易的订单由钩子强制 `mode=LIVE`、`connection_id=execution_connection_id`、`venue=DEEPCOIN`，绕过旧版 LIVE 现货限制（`requireLiveSpotInstrument`、`requireLiveConnection`、legacy `enforceRiskLimits`、LIVE 限价/做空/杠杆拒绝、LIVE 地址/订单现货语义）与旧公共闸门（`orderOpeningGate`、保证金预检、`orderRiskGate.evaluate`），改由统一订单口径准入裁决；非 REAL 订单路径不变。

订单一侧准入失败返回 422：`ErrorCode.VALIDATION_ERROR`，`message="REAL_ADMISSION_FAILED: <code>"`，`messageZh` 为该检查的 `messageZh`；订单与意图均不落库，零交易所写请求。订单一侧的 `BUCKET_BUDGET_EXCEEDED` 与签发/消费使用同一 F-34 桶归属口径（含 NULL allocation 归属回退桶的 OPEN 意图与 REAL 持仓，见 §6.1/§12.3）。通过后同事务创建 `PENDING` 意图（`client_order_id` 匹配 `^TP[A-Z0-9]{18}$`，`ref_price` 取最新收盘价、`est_margin=contracts×ctVal×ref_price/leverage`、`spec_json` 含 11 个原始规格键）。

## 7. 配置与环境变量

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `tradepulse.deepcoin.base-url` / `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 只读客户端基址；部署级 |
| `tradepulse.deepcoin.real-submit-armed` / `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | `false` | 真实提交总开关，默认关闭，只能部署环境变量打开；测试仅在显式开启 + 回环基址时允许 |
| `tradepulse.deepcoin.read-timeout-ms` | `5000` | 读写超时（毫秒，测试可用短超时） |
| Python `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | 空/false | 执行引擎真实发送开关 |
| Python `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 执行引擎基址；真实写仅在开关开且（回环 或 显式 `TRADEPULSE_ALLOW_MAINNET`）时允许，否则 `DEEPCOIN_SUBMIT_DISABLED` 零外写 |
| Python 调 Java 准入 | — | 复用 `TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_TIMEOUT_SEC` |
| Python `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` | `3600` | `UNKNOWN` 超过该期限（秒）仍无法判定时转确定性人工终态 `MANUAL_REVIEW`；空/非数字/非有限/`<=0` 回退默认；基准时间 `submit_started_at→last_submitted_at→created_at`，检查先于退避与扫描（第 23 轮） |

## 8. 官方接口事实摘要

完整表格、来源 URL 与未核实项见设计文档 §3（来源：`https://www.deepcoin.com/docs/<slug>` 与 `https://www.deepcoin.com/docs/zh/<slug>`；官方 SDK `github.com/deepcoinapi/openapi_python_example`、`openapi_java_example`、`openapi_golang_example`；官方 CLI `github.com/deepcoinapi/agent-cli`）。

- 生产基址 `https://api.deepcoin.com`；没有已核实测试网。
- 头：`DC-ACCESS-KEY`、`DC-ACCESS-SIGN`、`DC-ACCESS-TIMESTAMP`、`DC-ACCESS-PASSPHRASE`；POST 加 `Content-Type: application/json`。
- 签名：`Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))`；时间戳 `yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`（UTC）。
- 查询串：参数名按字节序升序、`k=v` 用 `&` 连接、不转义；值只允许 `^[A-Za-z0-9._~-]*$`，否则 `UNSUPPORTED_QUERY_VALUE`。
- 响应信封 `{"code":"0","msg":"","data":...}`；`code` 字符串或数字，≠`"0"` 失败；Java 侧 `DeepcoinException(code,msg,httpStatus)`，网络/超时/5xx/非 JSON 为 `DeepcoinUnavailableException`。
- 未核实项（fail-closed）：查单只用 SDK 口径 `orderByID`（不支持 `clOrdId`）；平仓不带 `reduceOnly`；`sz` 按张数（整数）；手续费仅 `feeCcy="USDT"`；只认四种订单状态；不用私有 WebSocket。
- 历史订单 `GET /deepcoin/trade/orders-history`：`after` 为上一页最后一条 `ordId`，按 `ordId` 倒序返回；不能用 `cTime` 推断下一页安全/早停（第 24 轮 F-38，见 §13.1）。

## 9. 第 21 轮补缺（F-22/F-23/F-24/F-25/F-26/F-28）

- **F-23 真实风控基准**：REAL 准入的既有风控只使用交易所只读数据（平仓跳过限额检查，但成功结果同样携带交易所快照供 F-26 `gate.exchange` 使用）——`GET /deepcoin/account/balances?ccy=USDT&instType=SWAP` 必须恰好一条 `ccy=USDT`，解析 `equity>0` 与 `availBal>=0`；`GET /deepcoin/account/positions?instType=SWAP` 全量持仓名义优先 `useMargin×lever`，缺字段回退 `|pos|×ctVal×markPrice`；`GET /deepcoin/trade/v2/orders-pending` 全量未成交单名义 `sz×ctVal×(px>0?px:markPrice)`。任一字段缺失/非法/行情缺失即 `VENUE_READ_FAILED`。风控权益、分层与标的暴露均取交易所快照（全部持仓+挂单名义放 `UNCLASSIFIED`），**不再**使用本地账户 `cash`、静态 `strategy_allocations.allocated_amount` 或手工 RESET 后的本地估值作为权益；本地资金桶预算检查 `BUCKET_BUDGET_EXCEEDED` 保留。`MARGIN_INSUFFICIENT` 复用同一份交易所 `availBal`。
- **F-25 完整分页与 UNKNOWN 退避**：`DeepcoinClient.listPendingOrders(creds, instId)` 以官方 `index=1..N`、`limit=100` 翻页，页长 `<100` 停止（单页场景仅发 1 次请求），`instId` 可选；达到安全页数上限仍满页抛 `DeepcoinUnavailableException`，准入按 `VENUE_READ_FAILED` fail-closed，绝不使用截断列表。Python 对账的 `UNKNOWN` 只读恢复采用退避轮询，不自动重发订单。
- **F-24 资金桶实际成交归因**：资金桶列表/统计中，`venue=DEEPCOIN && mode=LIVE` 的 REAL 订单只按 `fills` 实际记录归因：手续费累加 `fills.fee`、已实现盈亏累加 `fills.realized_pnl`（净额 = 已实现 − 手续费）；`closedTrades` 为有成交的去重 `CLOSE` 订单数，`wins` 为该 `CLOSE` 订单 `realized_pnl` 合计 `>0`。部分成交后撤单的订单同样计入；无 fills 的 REAL 订单按 0 处理、不回退订单 `qty/price/feeRate` 估算。PAPER 订单保持原 FIFO + 账户费率估算，两类合并返回。
- **F-28 verified 读回语义**：所有连接响应（创建/列表/详情/校验）的 `verified` 统一按 `status==ACTIVE && statusReason==null && lastVerifiedAt!=null` 计算；网络不可达时 `status=ACTIVE` 可保持不变但 `statusReason=NETWORK_UNREACHABLE` 使读回为 `verified=false`，成功重试后 `statusReason=null` 且 `lastVerifiedAt` 非空，读回为 `true`。

## 10. 本轮未实施 / 未验证

- 保护性止损、条件单两腿互斥、裸仓兜底未实施；
- 非 USDT 手续费场景进入 `BOOKING_HELD`，不静默换算；
- 真实提交开关保持关闭；不向真实 Deepcoin 账户开通真实提交；
- AC-7 未验证：无真实网络写请求、无真实成交、无真实资金结果；
- 真实凭据不进入仓库/测试/日志/文档；所有契约验证使用测试凭据与回环替身。
- 第 23 轮未扩大范围：AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本轮 Java/Python/Web 单测、隔离 PostgreSQL 与回环假服务证据均为 B 自验，不构成 A 独立验证，不声明可上线或真实成交；未访问真实交易所/测试网，未使用真实凭据或真实资金。

## 11. 第 22 轮契约变更（F-29/F-30/F-31，gate v3）

### 11.1 内部准入签发改为受保护的两阶段决定

`POST /internal/v1/execution/admission` 响应形状不变（`{allowed, checks, snapshot, authorization}`），但签发语义更新：

- 阶段 A 评估通过后，服务在固定锁序下锁定门禁行（`trade_tasks FOR SHARE` → **账户级执行模式共享咨询锁**（第 23 轮）→ 合并意图 `FOR UPDATE`：本意图 + occupancy/bucket 候选（含 F-34 NULL allocation 归属回退桶候选项）+ 本交易非终态兄弟意图 + 阶段 A 挂单 `clOrdId` 对应意图，终态意图不锁 → `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`(+items) → `strategy_allocations`（目标桶行 `FOR SHARE`；写者 `FOR UPDATE` 见 §13.2）→ `position_allocations` → `execution_modes`（账户全部行）→ `positions`（含 F-34 NULL allocation 归属桶持仓），均 `FOR SHARE`；事务级 `lock_timeout=3s`；第 23 轮锁序/时钟/归属更新以 §12 为准，第 24 轮写者锁见 §13.2）并**重新执行完整评估**（交易所读取只回放阶段 A 录制，缺失按 `VENUE_READ_FAILED` fail-closed；风险评估纯模式跳过已执行的三项写副作用），只对重评通过且行情仍新鲜的结果签发。
- 重评失败时 HTTP 仍为 200，`allowed=false`，`authorization=null`，`checks` 末尾追加 `{code, passed:false, messageZh}`（`code` 为本次重评的首个失败原因码；意图保持 `PENDING`、未写令牌）。阶段 A 与签发之间 `execution_modes` 变化返回 `EXECUTION_MODE_CHANGED`（第 23 轮比较整条解析链 `EXACT→STRATEGY→INSTRUMENT→ACCOUNT_DEFAULT→DEFAULT`，见 §12.1/§12.2）；行情在签发时已到/超过新鲜截止返回 `PRICE_STALE`。
- **签发锁冲突**：issue 行锁超时/死锁返回 HTTP 200：

```json
{"allowed":false,"checks":[…,{"code":"ADMISSION_ISSUE_BUSY","passed":false,"messageZh":"短期授权签发遇到行锁冲突，请重试"}],"snapshot":{…},"authorization":null}
```

`ADMISSION_ISSUE_BUSY` 可重试，Python 不得据此拒绝或取消订单。

- 令牌有效期：`expiresAt = min(issuedAt + 30s, freshUntil)`，其中 `freshUntil = 最新K线openTime + max(3×交易周期, 5 分钟)`；`freshUntil <= issuedAt` 返回 `PRICE_STALE` 不签发。

### 11.2 gate v3 分段与字段

`authorization.gate.version = 3`；consume 只接受 `version == 3`（其它 `ADMISSION_PERMIT_INVALID`）。在 gate v2 全部字段基础上的增量：

| 分段/字段 | 内容 |
| --- | --- |
| `positionAllocation` | `{rowId, updatedAtMicros, effective:{corePct, satellitePct, reservePct, leverage, riskTier}}`；无行时 `rowId=null, updatedAtMicros=null, effective=默认 60/30/10、杠杆 2、MEDIUM`；`rowId`/`updatedAtMicros` 仅信息字段，consume 只比较 `effective` |
| `allocation.strategyBucketId` | 实际生效资金桶 id（无 `allocationId` 时回退同账户同策略桶的 id；可为 null） |
| `bucket.usedMargin` | 桶内 REAL 持仓 `position.margin` 之和 + 桶内非终态 OPEN 意图 `est_margin` 之和（排除本意图/终态/CLOSE；第 23 轮 F-34 归属含显式 `allocation_id` 与 NULL allocation 归属本桶行，见 §12.3） |
| `executionMode` | 第 23 轮改为 `{effective:{scope,mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk},chain:[{scope,present,...}]}`，替代旧平铺形状 `{mode,...,values}`；`GATE_VERSION` 仍为 3，见 §12.1 |
| `unknownPendingIntents` | 本交易除本意图外处于 `SENDING`/`UNKNOWN`/`BOOKING_HELD`/`MANUAL_REVIEW` 的意图 id 数组（按 id 升序；`MANUAL_REVIEW` 为第 23 轮加入） |
| `ordersToday` | `{dayStartMicros, count}`（与 `ORDERS_PER_DAY` 同查询的 UTC 当日订单数） |
| `price.allowedAgeMillis` / `freshUntilMicros` | 行情允许年龄（毫秒）与新鲜截止时刻（微秒时间戳） |

### 11.3 consume 新增拒绝码与 CLOSE 策略

`POST /internal/v1/execution/admission/consume` 在原有拒绝码外新增：

| 拒绝码 | 触发条件（OPEN） |
| --- | --- |
| `POSITION_ALLOCATION_CHANGED` | 账户分仓生效配置 `effective{corePct, satellitePct, reservePct, leverage, riskTier}` 在签发后变化（`rowId`/`updatedAtMicros` 不参与比较） |
| `UNKNOWN_ORDER_PENDING` | 本交易其它待核对意图（`SENDING`/`UNKNOWN`/`BOOKING_HELD`/`MANUAL_REVIEW`）实时集合非空且与签发时不一致（既有准入码；`MANUAL_REVIEW` 为第 23 轮加入） |
| `ORDERS_PER_DAY_CHANGED` | 同一 UTC 日内当日订单实时计数大于签发时计数（跨 UTC 日不比较） |
| `PRICE_STALE` | 实时最新 K 线已超过新鲜截止（OPEN/CLOSE 均校验；令牌已过期时仍先返回 `ADMISSION_PERMIT_EXPIRED`） |
| `ALLOCATION_CHANGED` | 资金桶元数据/回退桶 `strategyBucketId` 变化（原有码，覆盖回退桶复核） |

**CLOSE 策略**：CLOSE 同样校验实时行情新鲜度与令牌到期，但不再比较 K 线是否与签发时相同（新 K 线到达不误拒减仓）；CLOSE 继续跳过 `positionAllocation`、`unknownPendingIntents`、`ordersToday` 及原有订阅/策略/风控/限额/资金桶/执行模式/占用段，只比较 `task`（忽略 enabled/suspendedReason）、`account`、`connection`、`localPositions`。

### 11.4 `PUT /api/v1/positions/allocation` 加锁协议

请求/响应字段不变。服务端先对账户行加排他锁（`accounts FOR UPDATE`），再读取/写入 `position_allocations`，使分仓更新与内部准入签发/消费的 `accounts FOR SHARE → … → position_allocations FOR SHARE` 按同一锁序串行；更新提交后，旧短期授权的 consume 在 OPEN 路径返回 `POSITION_ALLOCATION_CHANGED`，重新准入按新配置计算。CLOSE 许可不受分仓配置变更影响。

### 11.5 O-7 原因码语义与客户端行为（`ADMISSION_CONSUME_UNAVAILABLE` / `PERMIT_CONSUMED_NOT_SENT`）

| 原因码 | 触发与 Python 行为 | 客户端/Web 行为与重试建议 |
| --- | --- | --- |
| `ADMISSION_CONSUME_UNAVAILABLE` | Python 调用 Java consume 遇到服务暂不可用/5xx/超时/网络异常（结果不确定）。Python 先以原子拒绝 CAS 尝试把意图 `PENDING → REJECTED`（订单同步 `REJECTED`，`last_reason/reject_reason=ADMISSION_CONSUME_UNAVAILABLE`），零外部写；若拒绝 CAS 影响 0 行（意图已被推进），仅当仍为自己令牌的已消费 `SENDING`（`state=SENDING`、`admission_consumed_at` 非空、`admission_token` 等于本次令牌）时视为 Java 已消费同一令牌、同一认领继续走发送前许可有效期复核与两阶段发送唯一一次；否则回滚，不发送、不重复 | 显示「短期授权服务暂不可用」，**不误标成功**；该原因码表示本次提交失败/未确认，同一已拒绝订单不应直接重试，应重新发起准入/订单流程；若服务端实际已消费同令牌，Python 会继续同一认领发送，不产生重复 POST |
| `PERMIT_CONSUMED_NOT_SENT` | 短期授权已被消费但订单仍 `NEW` / 从未发送（如发送前复核许可过期、认领路径发现 `SENDING + 订单 NEW`、消费响应丢失后无法证明发送）。Python 同事务以 `reject_unsent_sending_intent`（仅 `state='SENDING' AND venue_order_id IS NULL`）将意图与订单原子收敛为 `REJECTED`，`last_reason/reject_reason=PERMIT_CONSUMED_NOT_SENT`，零外写，不进入 `UNKNOWN`、不自动重发 | 客户端刷新看到订单/意图「已拒绝」；本地终态，不重试该意图（需重新建单/重新准入）。Web 既有 `REAL_ADMISSION_REASON_LABELS` / `ORDER_REJECT_REASON_LABELS` 映射已覆盖并保持同步 |

- 客户端统一口径：`ADMISSION_CONSUME_BUSY`/`ADMISSION_ISSUE_BUSY` 可重试且 Python 不拒绝订单；`ADMISSION_CONSUME_UNAVAILABLE` 与 `PERMIT_CONSUMED_NOT_SENT` 均不得被展示为成功或已发送，也不得假设交易所已受理；前者按失败后重新准入，后者为本地终态拒绝、不重试该意图。Web 已将两个码纳入 `REAL_ADMISSION_REASON_LABELS` 并经 `ORDER_REJECT_REASON_LABELS` 展开（`ADMISSION_DENIED:` 前缀同样覆盖），测试见 `apps/web/tests/realExecution.test.ts`。

## 12. 第 23 轮契约变更（F-29 残余/F-34/F-35/F-36/F-37）

本节为第 23 轮对外/跨模块契约的完整增量；与 §4/§11 旧描述冲突处以本节为准；第 24 轮契约修正见 §13，冲突处以 §13 为准。AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本轮证据均为 B 自验，不构成 A 独立验证，不声明可上线或真实成交。

### 12.1 gate v3 `executionMode` 形状（F-29 残余）

- `authorization.gate.version` 仍为 **3**（未升版本号）；`executionMode` 分段改为 `{effective, chain}`：

```json
{
  "effective": {
    "scope": "INSTRUMENT",
    "mode": "AUTO",
    "maxNotionalPerOrder": "123.45",
    "maxAutoOrdersPerDay": 3,
    "acknowledgedRisk": true
  },
  "chain": [
    {"scope": "EXACT", "present": false},
    {"scope": "STRATEGY", "present": false},
    {"scope": "INSTRUMENT", "present": true, "mode": "AUTO",
     "maxNotionalPerOrder": "123.45", "maxAutoOrdersPerDay": 3, "acknowledgedRisk": true}
  ]
}
```

- `scope` 取值 `EXACT/STRATEGY/INSTRUMENT/ACCOUNT_DEFAULT/DEFAULT`；解析优先级 `EXACT(strategy+instrument) → STRATEGY(strategy) → INSTRUMENT(instrument) → ACCOUNT_DEFAULT(account) → DEFAULT`。
- `chain` 只记录实际参与解析的层直到首个命中：未命中层 `{scope, present:false}`；命中层（或四层全缺席时末尾追加的 `DEFAULT`）为 `{scope, present:true, mode, maxNotionalPerOrder, maxAutoOrdersPerDay, acknowledgedRisk}`；更高层命中后未参与的下层不进入 `chain`，因此修改无影响层不会使旧许可失效。四层全缺席时 `DEFAULT` 取 `MANUAL / maxNotionalPerOrder=null / maxAutoOrdersPerDay=3 / acknowledgedRisk=false`。
- `maxNotionalPerOrder` 统一为去尾零 plain string（`stripTrailingZeros().toPlainString()`，如 `"123.45"`）或 `null`。
- consume 对 OPEN 比较整段 `executionMode`（`effective` 与 `chain`），任一层变化返回 `EXECUTION_MODE_CHANGED`；CLOSE 跳过 `executionMode` 比较。
- 兼容性：旧版本落库的 v3 快照仍为旧平铺形状 `{mode,maxNotionalPerOrder,maxAutoOrdersPerDay,acknowledgedRisk,values}`；新版按新形状重建比较，不一致即拒绝（`EXECUTION_MODE_CHANGED`；若 `version != 3` 或缺少分段则 `ADMISSION_PERMIT_INVALID`），意图保持 `PENDING`、零外写，须重新准入签发新许可。

### 12.2 账户级执行模式咨询锁与锁序（F-29 残余）

- 咨询锁：`ExecutionModeLock`，命名空间 key = `0x545045584D4F0000 + accountId`（64 位正数；写者 `pg_advisory_xact_lock` 排他，签发/消费 `pg_advisory_xact_lock_shared` 共享，事务结束自动释放；`accountId` 为空不加锁）。
- 写者排他：`ExecutionModeService.upsert`、`ExecutionModeGuard.forceManualForAccount`、`ExecutionModeGuard.forceManualForScope` 在各自事务最前面取排他锁。
- 读者共享：issue 与 consume 在取得 `trade_tasks FOR SHARE` 之后、锁定意图/其它门禁行之前取共享锁。锁序：`trade_tasks FOR SHARE → 账户级执行模式咨询锁 → 合并意图 FOR UPDATE → accounts → exchange_connections → strategy_subscriptions → strategies → risk_states → risk_limits(+items) → strategy_allocations（目标桶行 FOR SHARE；写者 FOR UPDATE 见 §13.2）→ position_allocations → execution_modes（账户全部行，按 id 升序）→ positions FOR SHARE`。
- `execution_modes` 锁定账户全部行后重建完整解析链；阶段 A 录制、签发与消费基于同一份已提交事实。

### 12.3 F-34 回退资金桶 NULL allocation 归属

- 统一归属口径（未锁准入、签发/消费锁内、gate 构建一致）：
  - 意图/持仓行必须 `trade_task_id IS NOT NULL` 才计入（无任务归属不猜）；
  - 显式 `allocation_id = bucketId` 直接计入；
  - `allocation_id IS NULL` 时，仅当其 task 与桶同 `accountId` 且（`task.allocationId == bucketId` 或（`task.allocationId IS NULL` 且 `task.strategyId == bucket.strategyId`））才计入；非本桶/非本任务/无任务不猜、不计入，不会重复计数。
- 桶内占用 = 符合归属的 REAL 交易正数量持仓 `position.margin` 之和 + 非终态 `OPEN` 意图（排除本意图；排除终态与 CLOSE）`est_margin` 之和；NULL 归属 OPEN 意图与 REAL 持仓（含两个不同合约共享同一回退桶）计入。
- issue/consume 加锁前候选集合与 `positions FOR SHARE` 均包含 NULL 归属行（跨合约共享回退桶也锁定到），加锁后复核候选集合未变（变化返回 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED`）；`bucket` gate 形状不变（`allocationId,allocatedAmount,status,usedMargin`），consume 按 `usedMargin + 本意图 est_margin ≤ allocatedAmount` 判定。
- 影响：`BUCKET_BUDGET_EXCEEDED` 不再遗漏 NULL 归属占用，也不把非本桶/非本任务误算入；同步影响准入/签发/消费与订单落库钩子。
- 第 24 轮 F-34 残余（桶级写者串行化，见 §13.2）：Java `PaperService.createRealSubmitIntent` 保存新意图前、Python `db.apply_perp_fill` 入账写 REAL 持仓前，分别按 `order.allocationId → task.allocationId → (accountId, strategyId)` / `intent.allocationId → task.allocationId → (task.accountId, task.strategyId)` 回退桶解析目标桶（含 NULL allocation 回退桶/显式桶/跨合约共享回退桶）并以 `FOR UPDATE` 锁定同一 `strategy_allocations` 桶行；与 issue/consume 目标桶行 `FOR SHARE` 互斥，等待写者提交后重新加载候选/持仓重算，拒绝或放行与最新快照一致；锁序 `intents→accounts→orders→strategy_allocations→positions`，无需新迁移。

### 12.4 F-36 锁后时钟

- consume 先做时间无关结构校验（令牌匹配、未撤销、未消费、状态 `PENDING`），保持既有拒绝码优先级；所有门禁行锁（`accounts → … → execution_modes → positions`）取完后统一获取最新 `now`，随后 `expires_at <= now` 即 `ADMISSION_PERMIT_EXPIRED`，实时行情新鲜度、`ordersDayStart(now)`、当日订单计数与 `PENDING→SENDING` CAS 全部使用同一最新 `now`；锁前捕获的时间不再用于过期判定。临界到期与锁等待测试使用可注入时钟。

### 12.5 V70 迁移与提交阶段字段（F-37）

- `V70__real_execution_submit_phase_manual_review.sql`：`ck_osi_state` 增加 `MANUAL_REVIEW`；新增 `submit_prepared_at`（本地准备提交时间，尚未证明已开始外部 POST）与 `submit_started_at`（开始外部 POST 的持久标记，非空表示交易所可能已受理）。
- 兼容回填：旧 `UNKNOWN` 及订单状态非 `NEW` 的旧 `SENDING` 行，两列均回填 `COALESCE(last_submitted_at, updated_at)`（视为已开始外部提交，永不重发、只读恢复）；旧 `SENDING` 且订单仍 `NEW` 保留两列 `NULL`（F-32 可证明未发送路径）。
- 提交顺序：同事务 `orders NEW→SUBMITTED` + `submit_prepared_at` 提交 → 独立事务 CAS `SENDING（已准备）→ UNKNOWN` + `submit_started_at`（`last_reason=SUBMIT_IN_FLIGHT`）提交 → 唯一一次 POST；Accepted/Rejected/Unknown 仅在意图仍 `UNKNOWN` 时落库。prepared 后未开始 POST 满 60 秒本地收敛 `REJECTED/SUBMIT_NOT_STARTED`（订单同步 `REJECTED`）；已开始/旧 `SENDING` 满 60 秒 → `UNKNOWN/SENDING_TIMEOUT`。详见设计 §4.4。
- 结果落库 `_persist_place_result` 与对账/恢复绑定 `_bind_venue_order` 均要求 `expected_state='UNKNOWN'`；捕获 `venue_order_id` 唯一约束冲突并回滚后仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`，`last_reason=VENUE_ORDER_ID_CONFLICT`）；正常路径 `UNKNOWN` 时置 `BOOKING_HELD`/`VENUE_ORDER_ID_CONFLICT`，若并发已推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中）则回滚返回失败，不覆盖人工终态/绑定/原因（见 §13.3）。

### 12.6 `MANUAL_REVIEW` 状态与人工处置 `resolve_manual_review_intent`（F-37）

- `MANUAL_REVIEW`：`UNKNOWN` 超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒）仍无法判定时转确定性人工终态，写 `last_reason=SUBMIT_UNCERTAIN_MANUAL_REVIEW` 与 `raw_last_response.manual_review` 证据 JSON（`reason,clOrdId,instId,submit_started_at,last_submitted_at,created_at,send_attempts,unknown_scan,exchange_match_found,next_actions`）；`orders.status` 映射 `SUBMITTED`（`mark_submitted` 条件推进，不覆盖终态）；自动对账不处理（`list_reconcile_intents` 不含，`_reconcile_one` 直接返回）；参与 D3、准入/签发/consume 的 `UNKNOWN_ORDER_PENDING`（状态集合 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`）与停用并平仓 409 `UNKNOWN_ORDER_PENDING` 阻挡；提交意图列表 `state=MANUAL_REVIEW` 且不返回 `raw_last_response`。
- 人工处置为 **Python 执行器公开函数**（不是新增 REST 接口；运维/受控脚本通过 Python 调用，零外部写，bind 仅只读查单）：

```text
resolve_manual_review_intent(conn, intent_id, *, decision, venue_order_id=None, detail=None, http_client=None) -> str
```

  - `decision="not_submitted"`：要求 `state=MANUAL_REVIEW`、`venue_order_id IS NULL`、`filled_contracts == 0`；CAS `MANUAL_REVIEW→REJECTED`（`last_reason=MANUAL_REVIEW_NOT_SUBMITTED`）并置订单 `REJECTED`（`reject_reason=MANUAL_REVIEW_NOT_SUBMITTED`）；返回 `"REJECTED"`。
  - `decision="bind"`：要求非空 `venue_order_id`（`ValueError`）；只读 `get_order(instId, ordId)` 并校验 `ordId` 回显、`instId`、`clOrdId`、`side/posSide`、`ordType`、`sz` 身份；通过后 CAS `MANUAL_REVIEW→OPEN` 绑定 `venue_order_id`、`raw_last_response=订单行`（清空 `last_reason/last_detail`），订单绑定 `venue_order_id`/venue 并条件推进 `NEW→SUBMITTED`；返回 `"OPEN"`，后续由对账吸收成交。
  - 错误类型：不支持 decision、意图不存在、状态非 `MANUAL_REVIEW`、绑定/未成交前置条件不满足 → 回滚并抛 `ValueError`；无可用凭据、读失败、交易所无该单、身份不匹配、并发 CAS 0 行、`venue_order_id` 唯一约束冲突 → 回滚并抛 `RuntimeError`（人工路径不触发 `_bind_venue_order` 的 `UNKNOWN→BOOKING_HELD` fallback，不覆盖人工终态/绑定/原因）；任何异常均不改状态、零外部写。

### 12.7 第 23 轮原因码与 Web 映射

- 新增原因码：`SUBMIT_IN_FLIGHT`（zh「正在确认外部提交结果」/en `Submit in flight`；`mark_submit_started` 写入意图 `lastReason`）、`SUBMIT_NOT_STARTED`（「未开始外部提交，已本地拒绝」/`Submit never started; rejected locally`）、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`（「提交结果不明，转人工处置」/`Submit outcome uncertain; manual review required`）、`MANUAL_REVIEW_NOT_SUBMITTED`（「人工确认未提交」/`Manually confirmed not submitted`）；后三者按触发路径写意图 `lastReason`/订单 `rejectReason`。
- Web 同步：`apps/web/src/features/trades/types.ts` 的 `SubmitIntentState` 增加 `MANUAL_REVIEW`；`apps/web/src/shared/enumLabels.ts` 的 `SUBMIT_INTENT_STATE_LABELS` 增加 `MANUAL_REVIEW`（zh「待人工处置」/en `Manual review required`），`REAL_ADMISSION_REASON_LABELS` 增加上述 4 个新码并保留 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 等既有映射；`apps/web/src/features/trades/executionFormat.ts` 将 `MANUAL_REVIEW` 色调归为 `danger`（与 `BOOKING_HELD` 同为需人工处理的异常态）；`TradeDetail` 经 `ORDER_REJECT_REASON_LABELS` 展开已自动覆盖，无需改组件。

### 12.8 F-35 唯一成交计量、history 游标边界与延迟实测

- `unknown_scan.scan_version=2`：fills 阶段满页父窗只拆分、不计入 `rows_scanned`；叶子窗口（非满页）按 `tradeId` 去重累计唯一成交，缺失/空 `tradeId` 用确定性行键（整行 `json.dumps(..., sort_keys=True)`）；真实唯一成交累计超过 `MAX_FILL_ROWS`（100000，测试可缩小）仍 fail-closed（`PAGINATION_INCOMPLETE` 并退避）。
- 旧版 scan（`scan_version<2` 或缺失）读取时清零 `rows_scanned`，保留窗口栈/游标/分页/`read_failures` 并升级为 `scan_version=2`，避免旧版重复计页导致永久失败。
- history 分页契约（第 24 轮 F-38 修正，见 §13.1）：`GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。不能用页内或跨页 `cTime` 推定下一页安全/不会含目标；删除第 23 轮 `cTime` 提前停止（`HISTORY_EARLY_STOP_SKEW_MS` 等旧条件不再参与翻页决策）。满页一律沿持久化 `after` 游标继续请求下一页，直到非满页（含空页）正常结束无匹配，或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同/循环转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
- 延迟实测口径与数字（第 23 轮 B 自验确定性慢客户端单次测量，非生产 SLO；第 24 轮取消 cTime 提前停止后未重新测量，页预算/时间预算约束不变）：单意图慢满页单测 `0.0967s/4 请求`；真实隔离 PostgreSQL 集成 `0.0909s/4 请求`；`limit=4` 满轮（4 意图×4 页）`0.3297s/16 请求`。持续 `ReadFailed` 退避阶梯 `5/15/60/300/900/3600s`（成功一页清零、从 5s 重新起算），1 小时窗口单意图最多 6 次只读请求；`TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` 期限检查优先于退避与扫描，到期即转 `MANUAL_REVIEW`。

### 12.9 验证边界

- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；本轮 Java/Python/Web 单测、隔离 PostgreSQL 与回环假服务证据均为 B 自验，不构成 A 独立验证；不声明可上线或真实成交；不使用真实凭据，不访问真实交易所/测试网。

## 13. 第 24 轮契约修正（F-38/F-34 残余/F-39）

本节为第 24 轮契约修正，与前述章节冲突处以本节为准。不扩大范围；AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭。

### 13.1 F-38：UNKNOWN 只读扫描 history 分页契约修正

- `GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。页内或跨页 `cTime` 不能保证与 `ordId` 同序或未来页不含目标，不能用于推定下一页安全。
- 第 23 轮「满页且 `cTime` 有效有序、最老早于 `created_at - 300000ms` 可提前停止」的结论已证明不安全，已被取代并删除（`HISTORY_EARLY_STOP_SKEW_MS` 等旧条件不再参与翻页决策）。
- 现行行为：满页一律沿持久化 `after` 游标继续请求下一页，直到非满页（含空页）正常结束无匹配，或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同/循环转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
- F-35 其余契约不变：fills 唯一 `tradeId` 计量、`scan_version=2`、旧 scan 兼容、满页父窗不计数、`MAX_FILL_ROWS` fail-closed、退避/人工处置期限优先级（设计 §16.3、§19.1）。

### 13.2 F-34 残余：桶级写者串行化

- 回退桶与显式桶的新意图/持仓写者与 `issue`/`consume` 共用目标桶行锁（既有 `strategy_allocations` 行，无需新迁移）：
  - `issue`/`consume` 对目标桶行 `FOR SHARE`；
  - Java `PaperService.createRealSubmitIntent` 在保存新意图前按 `order.allocationId → task.allocationId → (accountId, strategyId)` 回退桶解析并 `FOR UPDATE` 锁桶行；
  - Python `db.apply_perp_fill` 在入账写 REAL 持仓前按 `intent.allocationId → task.allocationId → (task.accountId, task.strategyId)` 回退桶解析并 `FOR UPDATE` 锁同一桶行；锁序 `intents→accounts→orders→strategy_allocations→positions`。
- 覆盖 NULL allocation、显式分仓与跨合约共享回退桶：目标等待写者提交后重新加载候选/持仓重算，拒绝或放行与最新快照一致；F-34 归属规则（`trade_task_id` 非空、task/account/strategy 判定）不变；详见设计 §18.3/§19.2。

### 13.3 F-39：唯一冲突 fallback 条件 CAS

- `_bind_venue_order` 捕获 `UniqueViolation`（`venue_order_id` 与其它意图唯一索引冲突）并回滚后，仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`）；正常路径意图仍为 `UNKNOWN` 时置 `BOOKING_HELD`、`last_reason=VENUE_ORDER_ID_CONFLICT`；若并发已将意图推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中），回滚返回失败，绝不覆盖人工终态、既有绑定或原因。
- `_persist_place_result` 的 `Accepted` 唯一冲突分支沿用同一语义（`expected_state='UNKNOWN'`；0 行命中即回滚忽略）；人工处置 `resolve_manual_review_intent(decision='bind')` 的唯一约束冲突仍回滚抛 `RuntimeError`、不改状态，不触发该 fallback。

### 13.4 验证边界

- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；本轮 Java/Python 测试与只读文档核对均为 B 自验，不构成 A 独立验证；不声明可上线或真实成交；不使用真实凭据，不访问真实交易所/测试网。
