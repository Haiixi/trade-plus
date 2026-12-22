# Deepcoin USDT 永续真实执行 API 契约

> 日期：2026-12-20（第 20 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：R20 统一契约，已合入第 21/22 轮增量、第 23 轮契约变更（§12）、第 24 轮契约修正（§13，其中 §13.2 桶级写者串行化已由第 25 轮 §14 撤销并取代）、第 25 轮契约修正（§14，单一资金桶串行门 / F-40）与第 26 轮契约修正（§15，统一账户/桶串行门与 F-41/F-42/F-43 并发语义）。J-A（基础）已落地连接校验响应扩展、交易保存/视图的 REAL 路由字段、迁移 V67/V68、`DeepcoinSigner`/`DeepcoinClient`；J-B 已落地资格接口、内部准入接口、提交意图列表接口、统一准入服务、enable/disable REAL 语义、订单落库钩子、信号计划轮询器与只读 `listPendingOrders`。以下字段与实现逐项对齐；AC-7 保持 UNVERIFIED，真实提交总开关默认关闭。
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

- `closePositions=false`：REAL 交易入口先按设计 §20.1 取得规范键 `(account_id, strategy_id)` 的资金桶串行门（按 §14.1 规范解析：任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId` 对应桶键同时纳入；多键按 `(accountId, strategyId)` 固定升序、同键幂等；门必须先于首个业务行锁；取门期间临时 `SET LOCAL lock_timeout='3s'`（取得本次全部新门键后恢复事务原有设置）失败关闭），持门到提交/回滚；随后才持 `trade_tasks` 行锁，并以 `FOR UPDATE` 锁定本交易全部 `order_submit_intents` 行（F-22，与 Java consume 的 `PENDING→SENDING` CAS 串行化），门后重读归属/任务/桶与最新意图状态后复核：`PENDING` 意图本地取消（`CANCELED`，零外写）；`OPEN/PARTIAL` 仅在部署开关开启且路由可用时置 `CANCEL_PENDING`（由 Python 发一次撤单），否则保持原状并记日志「真实撤单未开启，挂单仍在交易所」；`SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 状态不动，交由对账恢复/人工处置。本交易任一意图若绑定了短期授权令牌（`admission_token` 非空），停用时先写 `admission_revoked_at=now`、`admission_revoked_reason=TASK_DISABLED`（所有状态均撤销令牌）；不触碰其它交易/来源不明订单。
- `closePositions=true`：先完成全部校验再变更；若本交易存在 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图，返回 409（`code=CONFLICT`、`message=RESTING_ORDER_PENDING`），`messageZh` 为「本交易仍有 N 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓（RESTING_ORDER_PENDING）」，任务保持开启且不新增平仓单/意图；若存在 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW` 意图返回 409 `UNKNOWN_ORDER_PENDING`；本地 REAL 持仓与交易所持仓方向/张数不能完全证明一致返回 409 `VENUE_POSITION_MISMATCH`；全部通过后为本交易每个持仓份额行创建市价平仓单 + `PENDING` 意图，由 Python 执行。若同一停用事务为多个持仓份额/多个桶生成平仓单与意图，须在首个业务行锁前按固定全序取得全部涉及桶键，并在同一门事务内完成写入；交易所持仓只读证明在取门前完成或与门内本地重读分离，不在门内发 HTTP。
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
- **短期授权（F-26，gate v2；第 22 轮已升为 gate v3，第 23 轮 executionMode 形状与锁序见 §11/§12；第 25 轮资金桶串行门见 §14.1）**：阶段 A 评估可提前拒绝；仅当准入重评 `allowed=true` 时签发。签发服务先取得规范资金桶串行门（门先于首个业务行锁，多键升序、同键幂等，持门到提交/回滚），门后从权威表重读预算输入并在事务内 `SELECT … FOR UPDATE` 锁定该订单的 `order_submit_intents` 行：意图不存在 → `allowed=false` 并追加 `INTENT_MISSING`；状态非 `PENDING` → `allowed=false` 并追加 `INTENT_NOT_PENDING`（`authorization=null`，不写意图）；缺少风控快照等上下文 → `ADMISSION_CONTEXT_MISSING`。成功时 token 为 32 位大写 hex，`expiresAt = issuedAt + 30s`（第 22 轮起 `min(issuedAt+30s, freshUntil)`，见 §11.1），gate JSON 落库到 `admission_token/admission_issued_at/admission_expires_at/admission_snapshot`（清空 `admission_consumed_at/admission_revoked_at/admission_revoked_reason`）；重复调用会替换 token，旧 token 失效。签发与决定同事务同门；门/行锁超时返回可重试 `ADMISSION_ISSUE_BUSY` 且无副作用。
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
- 200 响应 `allowed` / `checks`（`[{code,passed,messageZh}]`）/ `snapshot` / `authorization` 与订单口径准入一致；本接口不发起任何交易所写请求（阶段 A 仅只读交易所，阶段 B 门内零 HTTP），仅在本地事务内重评并签发授权。失败时 `authorization` 为 `null`；准入通过但授权签发失败时在 `checks` 末尾追加 `{code,passed:false,messageZh}`；取门/行锁超时返回可重试 `ADMISSION_ISSUE_BUSY`，事务回滚且无许可/状态写入副作用。
- Python 调用失败/超时/非 200/不可解析一律按不允许（fail-closed，`ADMISSION_UNAVAILABLE`），零外部写请求；授权缺失/过期/被撤销/快照对比失败同样不得发送。

### 4.1 消费短期授权（Java 原子复核 + CAS）

实现位置：`InternalExecutionAdmissionController#consume` 与 `RealExecutionPermitService#consume`。

`POST /internal/v1/execution/admission/consume`

- 认证头与 `/internal/v1/execution/admission` 完全一致：`X-Internal-Token`；未配置令牌 404，缺失/错误 401。请求体：`{"orderId": 123, "token": "32位大写HEX"}`；`orderId` 非正整数或 `token` 为空返回 **400**，订单不存在返回 **404**。
- 响应 `200`：成功仅 `{"allowed": true}`；拒绝为 `{"allowed": false, "code": "...", "messageZh": "..."}`。成功表示意图已由 Java 在同一事务内从 `PENDING` 置为 `SENDING`、`send_attempts+1`、`last_submitted_at=now`、`admission_consumed_at=now`；**不修改 `orders` 表**（由 Python 在成功后自行推进 `NEW→SUBMITTED` 并发送），事务内无任何交易所 HTTP 调用。
- 固定锁序（全部在 Java 应用角色事务内，毫秒级短事务）：`SET LOCAL lock_timeout = '3s'` → **资金桶串行门**（事务级 `pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:<accountId>:<strategyId>', 0))`；规范键按 §14.1（始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId` 对应桶键；有效桶与身份桶不同时按全序同时取门；显式桶行缺失/账户归属不一致失败关闭）；无桶行同样用该键不建桶；多键按 `(accountId, strategyId)` 固定升序、同键幂等；门必须先于首个业务行锁并持有到提交/回滚；详见设计 §20.1）→ `trade_tasks FOR SHARE` → **账户级执行模式共享咨询锁**（`pg_advisory_xact_lock_shared`，key = `0x545045584D4F0000 + accountId`；写者 `ExecutionModeService.upsert` / `ExecutionModeGuard.forceManualForAccount` / `forceManualForScope` 在各自事务最前面取排他锁）→ `order_submit_intents FOR UPDATE`（**本意图 + occupancy.otherActiveIntents + bucket.usedMargin 候选意图合并成一条 `SELECT … WHERE id IN (…) ORDER BY id FOR UPDATE`**；F-34 后 bucket 候选包含显式 `allocation_id = bucketId` 或 `allocation_id IS NULL` 且归属本桶的 OPEN 意图；加锁前先用普通查询取候选 id 集合，加锁后复核集合未变，变了分别按 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED` 拒绝）→ `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`（适用集合与 `risk_limit_items`）→ `strategy_allocations`（门内读取最新桶行；不再以桶行 `FOR SHARE`/`FOR UPDATE` 作为桶门，见 §14.1）→ `position_allocations` → `execution_modes`（账户全部行，按 id 升序 `FOR SHARE`）→ `positions`（本交易 localPositions 行 + occupancy 其他交易持仓行 + F-34 NULL allocation 但归属当前桶的持仓行）均 `FOR SHARE`。整体锁序为 `资金桶门 → trade_tasks → 执行模式咨询锁 → 意图/其余门禁行`。门后必须重读最新已提交的预算输入（桶 `allocated_amount`/状态、REAL 持仓 `margin`、非终态 OPEN 意图 `est_margin`、归属/任务/持仓集合），不得复用门前 `AdmissionResult.snapshot()`、旧候选集合或 JPA 缓存实体。单条按 id 升序锁定同一资金桶的两笔并发 consume，避免相互等待意图行锁形成环。**调用方在 consume 期间不得持有任何门禁表行锁**（如 `accounts`/`positions FOR UPDATE`），否则会阻塞 consume 并可能与其意图行锁形成死锁；`lock_timeout` 覆盖资金桶门与任何门禁行锁，等待超过 3 秒即失败关闭。
- 令牌与时钟校验（F-36）：取得意图行锁后先做时间无关结构校验：token 必须等于 `admission_token`（`ADMISSION_PERMIT_INVALID`）→ 未撤销（`ADMISSION_PERMIT_REVOKED`）→ 未消费（`ADMISSION_PERMIT_CONSUMED`）→ `state=PENDING`（`ADMISSION_PERMIT_INVALID`），保持既有拒绝码优先级。**所有门禁行锁（`accounts → … → execution_modes → positions`）取完后统一获取最新 `now`**，再校验未过期（`expires_at <= now` 即 `ADMISSION_PERMIT_EXPIRED`）；后续实时行情新鲜度、`ordersDayStart`、当日订单计数与 `claimPermitForSending` CAS 全部使用同一最新 `now`，不使用锁前捕获的时间。
- **锁冲突重试（`ADMISSION_CONSUME_BUSY`）**：控制器在事务代理之外捕获 `PessimisticLockingFailureException`（含 `CannotAcquireLockException`，对应 PostgreSQL 55P03 `lock_timeout` 与 40P01 `deadlock_detected`）以及 `ConcurrencyFailureException`；资金桶门取得超时/死锁与门禁行锁超时/死锁同样走此分支。此时事务已回滚，返回 HTTP 200 `{"allowed":false,"code":"ADMISSION_CONSUME_BUSY","messageZh":"门禁行锁忙，请稍后重试"}`。该码可重试，Python 不得据此拒绝或取消订单，应稍后重试 consume；拒绝时意图仍 `PENDING`、`admission_consumed_at` 为空、无许可消费、无桶写入副作用、零交易所写。其它异常保持 500，Python 按 fail-closed 处理。
- 分段比较与拒绝码（**OPEN** 全部分段，任一段不等即拒绝且不写库）：`task`→`TASK_CHANGED`（**仅 OPEN** 且 `enabled` 变化 → `TASK_DISABLED`；`archived` 变为 true → `TASK_ARCHIVED`）；`account`→`ACCOUNT_FROZEN`；`connection`→`ROUTE_INVALID`；`subscription`→`SUBSCRIPTION_MISMATCH`；`strategy`→`STRATEGY_MISMATCH`；`riskState`→`RISK_KILL_SWITCH`/`RISK_COOLDOWN`/`RISK_STATE_CHANGED`；`riskLimits`→`RISK_LIMIT_CHANGED`；`positionAllocation`→`POSITION_ALLOCATION_CHANGED`（只比较 `effective`）；`allocation`→`ALLOCATION_CHANGED`；`bucket`→`BUCKET_BUDGET_EXCEEDED`；`executionMode`→`EXECUTION_MODE_CHANGED`（第 23 轮比较整条解析 resolution：`effective` + `chain`）；`price`→`PRICE_CHANGED`（实时行情过期→`PRICE_STALE`）；`localPositions`→`LOCAL_POSITION_CHANGED`；`unknownPendingIntents`→`UNKNOWN_ORDER_PENDING`（状态集合 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`）；`ordersToday`→`ORDERS_PER_DAY_CHANGED`；`occupancy`→`D3_TRADE_OCCUPIED`；`exchange` 段不比较。
- **bucket 比较例外（预算不等式，不做 usedMargin 精确相等）**：`allocationId/allocatedAmount/status` 与快照精确相等；`usedMargin` 在门内重算后必须满足 `usedMargin + 本意图 est_margin ≤ allocatedAmount`（与准入 `checkBucket` 同口径；F-34 归属包含显式 `allocation_id = bucketId` 以及 `allocation_id IS NULL` 且 task 归属本桶的行，仅 `trade_task_id` 非空；排除终态与非 OPEN 意图、排除本意图），不满足才返回 `BUCKET_BUDGET_EXCEEDED`。签发后同桶被另一笔新意图正常占用且未超预算时，不应误拒先到的订单。F-34 归属细节见 §12.3；第 25 轮单一资金桶串行门见 §14.1（§13.2 旧方案已撤销）。
- **CLOSE 减仓豁免（按 `intent.position_effect` 区分）**：CLOSE 只比较 `task`、`account`、`connection`、`price`、`localPositions`；跳过 `subscription`、`strategy`、`riskState`、`riskLimits`、`allocation`、`bucket`、`executionMode`（含第 23 轮整条解析链）、`positionAllocation`、`unknownPendingIntents`、`ordersToday`、`occupancy`。其中 `task` 比较对 CLOSE 忽略 `enabled` 与 `suspendedReason`（停用/暂停不阻止平仓），`archived` 由 false 变 true 仍返回 `TASK_ARCHIVED`，其它任务字段变化仍返回 `TASK_CHANGED`；`account` 变化→`ACCOUNT_FROZEN`，`connection` 变化→`ROUTE_INVALID`，`price` 变化→`PRICE_CHANGED`，`localPositions` 变化→`LOCAL_POSITION_CHANGED`。因此签发后触发熔断、任务停用、桶超预算、执行模式变化或出现其它交易同标的持仓/意图均不阻止 CLOSE 发送，与准入时「平仓只减仓不受限」一致；所有拒绝路径仍零交易所写、不修改意图。
- **设计原因（角色最小权限）**：第 21 轮时点 `runtime_executor` 角色仅对 `trade_tasks`/`risk_states` 有 SELECT，对 `risk_limits`/`strategy_allocations`/`execution_modes` 无任何权限；PostgreSQL 的 `SELECT … FOR SHARE` 需要 UPDATE 权限，旧方案让 Python 对门禁表加 `FOR SHARE` 会在生产角色下 `permission denied`，导致所有真实订单被拒。现改为 Java 在自己的事务/行锁下完成原子复核与 CAS，Python 不再对门禁表加 `FOR SHARE` 锁，也不读取 `risk_limits`/`execution_modes`，只调用本接口并在 `allowed=true` 后才发送。**第 24 轮 F-34 残余方案及临时授权已撤销**：第 24 轮曾因 Python 对 `strategy_allocations` 目标桶行 `FOR UPDATE` 而临时授予 `SELECT, UPDATE`；第 25 轮 F-34 改为事务级 advisory 资金桶串行门（§14.1）后，不再依赖桶行锁，该 `UPDATE` 授权已撤销。角色脚本最终仅保留 `strategy_allocations` 的 `SELECT` 权限，用于读取显式 `allocation_id` 对应桶行的 `(account_id, strategy_id)` 规范桶键；不授予 `UPDATE`；`risk_limits`/`execution_modes` 仍不授予任何权限；不新增 Flyway 迁移。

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

**F-34 桶归属口径简述（影响 `BUCKET_BUDGET_EXCEEDED` 判定）**：意图/持仓仅 `trade_task_id IS NOT NULL` 计入；显式 `allocation_id = bucketId` 计入；`allocation_id IS NULL` 时仅当其 task 与桶同账户且（`task.allocationId == bucketId` 或（`task.allocationId IS NULL` 且 `task.strategyId == bucket.strategyId`））才计入；非本桶/非本任务/无任务不猜、不计入，含跨合约共享同一回退桶的 NULL 归属 OPEN 意图与 REAL 持仓。详见设计 §18.3 与本文档 §12.3。第 25 轮 F-34 改为单一资金桶串行门（§14.1）：所有资金桶评估/最终复核、放行/拒绝决定与桶占用写入（Java `PaperService.createOrder` 真实建单、`issue`/`consume`、`TradeTaskService.enable/disable/patch/delete`、`StrategyAllocationService.create/update/delete`、Python `db.apply_perp_fill` 及人工处置/终态/超时恢复/撤单/对账/清理等改变桶贡献或映射的路径）先按规范键 `(account_id, strategy_id)` 取得事务级 advisory 门（`pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:<accountId>:<strategyId>', 0))`），门后重读权威预算输入并持门到提交/回滚；无桶行不建桶仍用同键互斥；第 24 轮旧的写者桶行排他锁 + 目标桶行共享锁方案已撤销（§13.2 仅作历史记录），无需新迁移。

### 6.2 订单落库准入失败与 REAL 路径说明

实现位置：`PaperService#doCreateOrder` 钩子与 `PaperService#createRealSubmitIntent`。REAL 交易的订单由钩子强制 `mode=LIVE`、`connection_id=execution_connection_id`、`venue=DEEPCOIN`，绕过旧版 LIVE 现货限制（`requireLiveSpotInstrument`、`requireLiveConnection`、legacy `enforceRiskLimits`、LIVE 限价/做空/杠杆拒绝、LIVE 地址/订单现货语义）与旧公共闸门（`orderOpeningGate`、保证金预检、`orderRiskGate.evaluate`），改由统一订单口径准入裁决；非 REAL 订单路径不变。

订单一侧准入失败返回 422：`ErrorCode.VALIDATION_ERROR`，`message="REAL_ADMISSION_FAILED: <code>"`，`messageZh` 为该检查的 `messageZh`；订单与意图均不落库，零交易所写请求。真实订单入口先按 §14.1 解析规范桶键并取得资金桶串行门，门后重读任务/归属/桶/持仓/非终态 OPEN 意图等权威输入再做最终评估，订单与意图在同一事务、同一门内落库，持门到提交/回滚；不得复用门前 `AdmissionResult.snapshot()`、旧候选或缓存实体。订单一侧的 `BUCKET_BUDGET_EXCEEDED` 与签发/消费使用同一 F-34 桶归属口径（含 NULL allocation 归属回退桶的 OPEN 意图与 REAL 持仓，见 §6.1/§12.3）。通过后同事务创建 `PENDING` 意图（`client_order_id` 匹配 `^TP[A-Z0-9]{18}$`，`ref_price` 取最新收盘价、`est_margin=contracts×ctVal×ref_price/leverage`、`spec_json` 含 11 个原始规格键）。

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

- 阶段 A 评估通过后，服务先按 §14.1 取得资金桶串行门（规范键 `(account_id, strategy_id)`；多键按 `(accountId, strategyId)` 固定升序、同键幂等；门必须先于首个业务行锁；持门到提交/回滚），再在固定锁序下锁定门禁行：`trade_tasks FOR SHARE` → **账户级执行模式共享咨询锁**（第 23 轮）→ 合并意图 `FOR UPDATE`：本意图 + occupancy/bucket 候选（含 F-34 NULL allocation 归属回退桶候选项）+ 本交易非终态兄弟意图 + 阶段 A 挂单 `clOrdId` 对应意图，终态意图不锁 → `accounts` → `exchange_connections` → `strategy_subscriptions` → `strategies` → `risk_states` → `risk_limits`(+items) → `strategy_allocations`（门内读取最新桶行；不再作为桶门取 `FOR SHARE`/`FOR UPDATE`，见 §14.1）→ `position_allocations` → `execution_modes`（账户全部行）→ `positions`（含 F-34 NULL allocation 归属桶持仓），除合并意图外均 `FOR SHARE`；事务级 `lock_timeout=3s` 覆盖资金桶门与门禁行锁；第 23 轮时钟/归属更新以 §12 为准，第 25 轮门协议见 §14.1。门后重读权威预算输入，不得复用阶段 A 的 `AdmissionResult.snapshot()`/旧候选/缓存实体；并**重新执行完整评估**（交易所读取只回放阶段 A 录制，缺失按 `VENUE_READ_FAILED` fail-closed；风险评估纯模式跳过已执行的三项写副作用），只对重评通过且行情仍新鲜的结果签发。签发与决定同事务同门，持门到提交/回滚。
- 重评失败时 HTTP 仍为 200，`allowed=false`，`authorization=null`，`checks` 末尾追加 `{code, passed:false, messageZh}`（`code` 为本次重评的首个失败原因码；意图保持 `PENDING`、未写令牌）。阶段 A 与签发之间 `execution_modes` 变化返回 `EXECUTION_MODE_CHANGED`（第 23 轮比较整条解析链 `EXACT→STRATEGY→INSTRUMENT→ACCOUNT_DEFAULT→DEFAULT`，见 §12.1/§12.2）；行情在签发时已到/超过新鲜截止返回 `PRICE_STALE`。
- **签发锁冲突**：issue 的资金桶门取得超时/死锁或门禁行锁超时/死锁返回 HTTP 200（事务已回滚，无许可写入、意图保持 `PENDING`、零交易所写、无桶写入副作用）：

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

请求/响应字段不变。服务端先对账户行加排他锁（`accounts FOR UPDATE`），再读取/写入 `position_allocations`，使分仓更新与内部准入签发/消费在资金桶串行门（§14.1）之后的 `accounts FOR SHARE → … → position_allocations FOR SHARE` 按同一锁序串行；更新提交后，旧短期授权的 consume 在 OPEN 路径返回 `POSITION_ALLOCATION_CHANGED`，重新准入按新配置计算。CLOSE 许可不受分仓配置变更影响。分仓配置更新不改变桶贡献/映射，不替代资金桶门。

### 11.5 O-7 原因码语义与客户端行为（`ADMISSION_CONSUME_UNAVAILABLE` / `PERMIT_CONSUMED_NOT_SENT`）

| 原因码 | 触发与 Python 行为 | 客户端/Web 行为与重试建议 |
| --- | --- | --- |
| `ADMISSION_CONSUME_UNAVAILABLE` | Python 调用 Java consume 遇到服务暂不可用/5xx/超时/网络异常（结果不确定）。Python 先以原子拒绝 CAS 尝试把意图 `PENDING → REJECTED`（订单同步 `REJECTED`，`last_reason/reject_reason=ADMISSION_CONSUME_UNAVAILABLE`），零外部写；若拒绝 CAS 影响 0 行（意图已被推进），仅当仍为自己令牌的已消费 `SENDING`（`state=SENDING`、`admission_consumed_at` 非空、`admission_token` 等于本次令牌）时视为 Java 已消费同一令牌、同一认领继续走发送前许可有效期复核与两阶段发送唯一一次；否则回滚，不发送、不重复 | 显示「短期授权服务暂不可用」，**不误标成功**；该原因码表示本次提交失败/未确认，同一已拒绝订单不应直接重试，应重新发起准入/订单流程；若服务端实际已消费同令牌，Python 会继续同一认领发送，不产生重复 POST |
| `PERMIT_CONSUMED_NOT_SENT` | 短期授权已被消费但订单仍 `NEW` / 从未发送（如发送前复核许可过期、认领路径发现 `SENDING + 订单 NEW`、消费响应丢失后无法证明发送）。Python 同事务以 `reject_unsent_sending_intent`（仅 `state='SENDING' AND venue_order_id IS NULL`）将意图与订单原子收敛为 `REJECTED`，`last_reason/reject_reason=PERMIT_CONSUMED_NOT_SENT`，零外写，不进入 `UNKNOWN`、不自动重发 | 客户端刷新看到订单/意图「已拒绝」；本地终态，不重试该意图（需重新建单/重新准入）。Web 既有 `REAL_ADMISSION_REASON_LABELS` / `ORDER_REJECT_REASON_LABELS` 映射已覆盖并保持同步 |

- 客户端统一口径：`ADMISSION_CONSUME_BUSY`/`ADMISSION_ISSUE_BUSY` 可重试且 Python 不拒绝订单；`ADMISSION_CONSUME_UNAVAILABLE` 与 `PERMIT_CONSUMED_NOT_SENT` 均不得被展示为成功或已发送，也不得假设交易所已受理；前者按失败后重新准入，后者为本地终态拒绝、不重试该意图。Web 已将两个码纳入 `REAL_ADMISSION_REASON_LABELS` 并经 `ORDER_REJECT_REASON_LABELS` 展开（`ADMISSION_DENIED:` 前缀同样覆盖），测试见 `apps/web/tests/realExecution.test.ts`。

## 12. 第 23 轮契约变更（F-29 残余/F-34/F-35/F-36/F-37）

本节为第 23 轮对外/跨模块契约的完整增量；与 §4/§11 旧描述冲突处以本节为准；第 24 轮契约修正见 §13，第 25 轮契约修正见 §14，冲突处以 §14 为准。AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本轮证据均为 B 自验，不构成 A 独立验证，不声明可上线或真实成交。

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
- 读者共享：issue 与 consume 先取得资金桶串行门（§14.1，门先于首个业务行锁；多键按 `(accountId, strategyId)` 升序、同键幂等；持门到提交/回滚），再在取得 `trade_tasks FOR SHARE` 之后、锁定意图/其它门禁行之前取共享锁。锁序：`资金桶门 → trade_tasks FOR SHARE → 账户级执行模式咨询锁 → 合并意图 FOR UPDATE → accounts → exchange_connections → strategy_subscriptions → strategies → risk_states → risk_limits(+items) → strategy_allocations（门内读取最新桶行；不再作为桶门取 FOR SHARE/FOR UPDATE，见 §14.1）→ position_allocations → execution_modes（账户全部行，按 id 升序）→ positions FOR SHARE`。
- `execution_modes` 锁定账户全部行后重建完整解析链；阶段 A 录制、签发与消费基于同一份已提交事实。

### 12.3 F-34 回退资金桶 NULL allocation 归属

- 统一归属口径（未锁准入、签发/消费锁内、gate 构建一致）：
  - 意图/持仓行必须 `trade_task_id IS NOT NULL` 才计入（无任务归属不猜）；
  - 显式 `allocation_id = bucketId` 直接计入；
  - `allocation_id IS NULL` 时，仅当其 task 与桶同 `accountId` 且（`task.allocationId == bucketId` 或（`task.allocationId IS NULL` 且 `task.strategyId == bucket.strategyId`））才计入；非本桶/非本任务/无任务不猜、不计入，不会重复计数。
- 桶内占用 = 符合归属的 REAL 交易正数量持仓 `position.margin` 之和 + 非终态 `OPEN` 意图（排除本意图；排除终态与 CLOSE）`est_margin` 之和；NULL 归属 OPEN 意图与 REAL 持仓（含两个不同合约共享同一回退桶）计入。
- issue/consume 加锁前候选集合与 `positions FOR SHARE` 均包含 NULL 归属行（跨合约共享回退桶也锁定到），加锁后复核候选集合未变（变化返回 `D3_TRADE_OCCUPIED` / `BUCKET_BUDGET_EXCEEDED`）；`bucket` gate 形状不变（`allocationId,allocatedAmount,status,usedMargin`），consume 按 `usedMargin + 本意图 est_margin ≤ allocatedAmount` 判定。
- 影响：`BUCKET_BUDGET_EXCEEDED` 不再遗漏 NULL 归属占用，也不把非本桶/非本任务误算入；同步影响准入/签发/消费与订单落库钩子。
- 第 25 轮 F-34 单一资金桶串行门（见 §14.1；第 24 轮桶行写者锁已撤销，§13.2 仅作历史记录）：Java `PaperService.createOrder`/`createRealSubmitIntent`、`issue`/`consume`、`TradeTaskService.enable/disable/patch/delete`、`StrategyAllocationService.create/update/delete`、Python `db.apply_perp_fill` 及人工处置/终态/超时恢复/撤单/对账/清理等改变桶贡献或映射的路径，均先按规范键 `(account_id, strategy_id)` 取得事务级 advisory 门（`pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:<accountId>:<strategyId>', 0))`；无桶行同键不建桶；多键固定升序；同键幂等；取门期间临时 `lock_timeout='3s'`（取得本次全部新门键后恢复事务原有设置）失败关闭），门后重读桶 `allocated_amount`/状态、REAL 持仓 `margin`、非终态 OPEN 意图 `est_margin`、归属/任务/持仓集合，再决定与写入，持门到提交/回滚；归属规则与 `bucketUsedMarginLocked` 口径不变，无需新迁移。

### 12.4 F-36 锁后时钟

- consume 先做时间无关结构校验（令牌匹配、未撤销、未消费、状态 `PENDING`），保持既有拒绝码优先级；取得资金桶串行门（§14.1）并按固定锁序取完所有门禁行锁（`trade_tasks → 账户级咨询锁 → 合并意图 FOR UPDATE → accounts → … → execution_modes → positions`）后统一获取最新 `now`，随后 `expires_at <= now` 即 `ADMISSION_PERMIT_EXPIRED`，实时行情新鲜度、`ordersDayStart(now)`、当日订单计数与 `PENDING→SENDING` CAS 全部使用同一最新 `now`；锁/门前捕获的时间不再用于过期判定。临界到期与锁等待测试使用可注入时钟。

### 12.5 V70 迁移与提交阶段字段（F-37）

- `V70__real_execution_submit_phase_manual_review.sql`：`ck_osi_state` 增加 `MANUAL_REVIEW`；新增 `submit_prepared_at`（本地准备提交时间，尚未证明已开始外部 POST）与 `submit_started_at`（开始外部 POST 的持久标记，非空表示交易所可能已受理）。
- 兼容回填：旧 `UNKNOWN` 及订单状态非 `NEW` 的旧 `SENDING` 行，两列均回填 `COALESCE(last_submitted_at, updated_at)`（视为已开始外部提交，永不重发、只读恢复）；旧 `SENDING` 且订单仍 `NEW` 保留两列 `NULL`（F-32 可证明未发送路径）。
- 提交顺序：同事务 `orders NEW→SUBMITTED` + `submit_prepared_at` 提交 → 独立事务 CAS `SENDING（已准备）→ UNKNOWN` + `submit_started_at`（`last_reason=SUBMIT_IN_FLIGHT`）提交 → 唯一一次 POST；Accepted/Rejected/Unknown 仅在意图仍 `UNKNOWN` 时落库。prepared 后未开始 POST 满 60 秒本地收敛 `REJECTED/SUBMIT_NOT_STARTED`（订单同步 `REJECTED`）；已开始/旧 `SENDING` 满 60 秒 → `UNKNOWN/SENDING_TIMEOUT`。详见设计 §4.4。
- 结果落库 `_persist_place_result` 与对账/恢复绑定 `_bind_venue_order` 均要求 `expected_state='UNKNOWN'`；捕获 `venue_order_id` 唯一约束冲突并回滚后仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`，`last_reason=VENUE_ORDER_ID_CONFLICT`）；正常路径 `UNKNOWN` 时置 `BOOKING_HELD`/`VENUE_ORDER_ID_CONFLICT`，若并发已推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中）则回滚返回失败，不覆盖人工终态/绑定/原因（见 §13.3）。第 25 轮 F-40 将此条件 CAS 原则扩展到全部 `BOOKING_HELD` 写入，见 §14.2。

### 12.6 `MANUAL_REVIEW` 状态与人工处置 `resolve_manual_review_intent`（F-37）

- `MANUAL_REVIEW`：`UNKNOWN` 超过 `TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC`（默认 3600 秒）仍无法判定时转确定性人工终态，写 `last_reason=SUBMIT_UNCERTAIN_MANUAL_REVIEW` 与 `raw_last_response.manual_review` 证据 JSON（`reason,clOrdId,instId,submit_started_at,last_submitted_at,created_at,send_attempts,unknown_scan,exchange_match_found,next_actions`）；`orders.status` 映射 `SUBMITTED`（`mark_submitted` 条件推进，不覆盖终态）；自动对账不处理（`list_reconcile_intents` 不含，`_reconcile_one` 直接返回）；参与 D3、准入/签发/consume 的 `UNKNOWN_ORDER_PENDING`（状态集合 `SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW`）与停用并平仓 409 `UNKNOWN_ORDER_PENDING` 阻挡；提交意图列表 `state=MANUAL_REVIEW` 且不返回 `raw_last_response`。
- 人工处置为 **Python 执行器公开函数**（不是新增 REST 接口；运维/受控脚本通过 Python 调用，零外部写，bind 仅只读查单）：

```text
resolve_manual_review_intent(conn, intent_id, *, decision, venue_order_id=None, detail=None, http_client=None) -> str
```

  - 入口先解析规范桶键并取得资金桶串行门（§14.1；门先于首个业务行锁，多键升序、同键幂等、持门到提交/回滚），门内以 `FOR UPDATE` 重读意图；bind 的外部只读查单在取得门/行锁之前完成（门内零 HTTP），门内只做本地重读、身份/状态复核与 CAS 写库。
  - `decision="not_submitted"`：要求 `state=MANUAL_REVIEW`、`venue_order_id IS NULL`、`filled_contracts == 0`；门内 CAS `MANUAL_REVIEW→REJECTED`（`last_reason=MANUAL_REVIEW_NOT_SUBMITTED`）并置订单 `REJECTED`（`reject_reason=MANUAL_REVIEW_NOT_SUBMITTED`）；返回 `"REJECTED"`。
  - `decision="bind"`：要求非空 `venue_order_id`（`ValueError`）；先只读解析意图/凭据并调用 `get_order(instId, ordId)`，校验 `ordId` 回显、`instId`、`clOrdId`、`side/posSide`、`ordType`、`sz` 身份；取得门并在门内重读意图后复核状态仍为 `MANUAL_REVIEW` 且身份一致，再 CAS `MANUAL_REVIEW→OPEN` 绑定 `venue_order_id`、`raw_last_response=订单行`（清空 `last_reason/last_detail`），订单绑定 `venue_order_id`/venue 并条件推进 `NEW→SUBMITTED`；返回 `"OPEN"`，后续由对账吸收成交。
  - 错误类型：不支持 decision、意图不存在、状态非 `MANUAL_REVIEW`、绑定/未成交前置条件不满足 → 回滚并抛 `ValueError`；无可用凭据、读失败、交易所无该单、身份不匹配、并发 CAS 0 行、`venue_order_id` 唯一约束冲突、取门超时/失败 → 回滚并抛 `RuntimeError`（人工路径不触发 `_bind_venue_order` 的 `UNKNOWN→BOOKING_HELD` fallback，不覆盖人工终态/绑定/原因）；任何异常均不改状态、零外部写。

### 12.7 第 23 轮原因码与 Web 映射

- 新增原因码：`SUBMIT_IN_FLIGHT`（zh「正在确认外部提交结果」/en `Submit in flight`；`mark_submit_started` 写入意图 `lastReason`）、`SUBMIT_NOT_STARTED`（「未开始外部提交，已本地拒绝」/`Submit never started; rejected locally`）、`SUBMIT_UNCERTAIN_MANUAL_REVIEW`（「提交结果不明，转人工处置」/`Submit outcome uncertain; manual review required`）、`MANUAL_REVIEW_NOT_SUBMITTED`（「人工确认未提交」/`Manually confirmed not submitted`）；后三者按触发路径写意图 `lastReason`/订单 `rejectReason`。
- Web 同步：`apps/web/src/features/trades/types.ts` 的 `SubmitIntentState` 增加 `MANUAL_REVIEW`；`apps/web/src/shared/enumLabels.ts` 的 `SUBMIT_INTENT_STATE_LABELS` 增加 `MANUAL_REVIEW`（zh「待人工处置」/en `Manual review required`），`REAL_ADMISSION_REASON_LABELS` 增加上述 4 个新码并保留 `ADMISSION_CONSUME_UNAVAILABLE`、`PERMIT_CONSUMED_NOT_SENT` 等既有映射；`apps/web/src/features/trades/executionFormat.ts` 将 `MANUAL_REVIEW` 色调归为 `danger`（与 `BOOKING_HELD` 同为需人工处理的异常态）；`TradeDetail` 经 `ORDER_REJECT_REASON_LABELS` 展开已自动覆盖，无需改组件。

### 12.8 F-35 唯一成交计量、history 游标边界与延迟实测

- `unknown_scan.scan_version=2`：fills 阶段满页父窗只拆分、不计入 `rows_scanned`；叶子窗口（非满页）按 `tradeId` 去重累计唯一成交，缺失/空 `tradeId` 用确定性行键（整行 `json.dumps(..., sort_keys=True)`）；真实唯一成交累计超过 `MAX_FILL_ROWS`（100000，测试可缩小）仍 fail-closed（`PAGINATION_INCOMPLETE` 并退避）。
- 旧版 scan（`scan_version<2` 或缺失）读取时清零 `rows_scanned`，保留窗口栈/游标/分页/`read_failures` 并升级为 `scan_version=2`，避免旧版重复计页导致永久失败。
- history 分页契约（第 24 轮 F-38 修正，见 §13.1）：`GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。不能用页内或跨页 `cTime` 推定下一页安全/不会含目标；删除第 23 轮 `cTime` 提前停止（`HISTORY_EARLY_STOP_SKEW_MS` 等旧条件不再参与翻页决策）。满页一律沿持久化 `after` 游标继续请求下一页，直到非满页（含空页）正常结束无匹配，或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
- 延迟实测口径与数字（第 23 轮 B 自验确定性慢客户端单次测量，非生产 SLO；第 24 轮取消 cTime 提前停止后未重新测量，页预算/时间预算约束不变）：单意图慢满页单测 `0.0967s/4 请求`；真实隔离 PostgreSQL 集成 `0.0909s/4 请求`；`limit=4` 满轮（4 意图×4 页）`0.3297s/16 请求`。持续 `ReadFailed` 退避阶梯 `5/15/60/300/900/3600s`（成功一页清零、从 5s 重新起算），1 小时窗口单意图最多 6 次只读请求；`TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC` 期限检查优先于退避与扫描，到期即转 `MANUAL_REVIEW`。

### 12.9 验证边界

- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；本轮 Java/Python/Web 单测、隔离 PostgreSQL 与回环假服务证据均为 B 自验，不构成 A 独立验证；不声明可上线或真实成交；不使用真实凭据，不访问真实交易所/测试网。

## 13. 第 24 轮契约修正（F-38/F-34 残余/F-39）

本节为第 24 轮契约修正，与前述章节冲突处以本节为准；第 25 轮修正见 §14，且 §13.2 已被 §14.1 撤销（仅作历史记录）。不扩大范围；AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭。

### 13.1 F-38：UNKNOWN 只读扫描 history 分页契约修正

- `GET /deepcoin/trade/orders-history` 的 `after` 是上一页最后一条 `ordId`，接口按 **`ordId` 倒序**返回；客户端 `deepcoin.history_page(inst_id, after)` 以此游标请求并返回本页行、是否满页与末条 `ordId`（`next_after`）。页内或跨页 `cTime` 不能保证与 `ordId` 同序或未来页不含目标，不能用于推定下一页安全。
- 第 23 轮「满页且 `cTime` 有效有序、最老早于 `created_at - 300000ms` 可提前停止」的结论已证明不安全，已被取代并删除（`HISTORY_EARLY_STOP_SKEW_MS` 等旧条件不再参与翻页决策）。
- 现行行为：满页一律沿持久化 `after` 游标继续请求下一页，直到非满页（含空页）正常结束无匹配，或达到 `MAX_HISTORY_PAGES`/单轮页预算（保存 `history_after/history_pages` 续扫）；`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 读失败并退避；`cTime` 缺失/0/负数/非数字/布尔/乱序/时钟偏差均不影响翻页决策（不是停止条件）。
- F-35 其余契约不变：fills 唯一 `tradeId` 计量、`scan_version=2`、旧 scan 兼容、满页父窗不计数、`MAX_FILL_ROWS` fail-closed、退避/人工处置期限优先级（设计 §16.3、§19.1）。

### 13.2 F-34 残余：桶级写者串行化（已撤销，仅历史记录）

- 本节旧的桶级写者串行化方案（`issue`/`consume` 对 `strategy_allocations` 目标桶行共享锁 + Java/Python 写者在写入前对同一桶行排他锁）已撤销，不得作为现行契约或关闭依据：它未覆盖目标先持锁、写者先按旧快照评估再等锁的反向时序（第 24 轮评审重开 F-34 的原因）。现行方案见 §14.1（单一资金桶串行门），F-34 归属规则与 `bucketUsedMarginLocked` 口径不变（设计 §18.3）。

### 13.3 F-39：唯一冲突 fallback 条件 CAS

- `_bind_venue_order` 捕获 `UniqueViolation`（`venue_order_id` 与其它意图唯一索引冲突）并回滚后，仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`）；正常路径意图仍为 `UNKNOWN` 时置 `BOOKING_HELD`、`last_reason=VENUE_ORDER_ID_CONFLICT`；若并发已将意图推进为 `MANUAL_REVIEW`/`REJECTED`/已绑定 `OPEN` 等（0 行命中），回滚返回失败，绝不覆盖人工终态、既有绑定或原因。
- `_persist_place_result` 的 `Accepted` 唯一冲突分支沿用同一语义（`expected_state='UNKNOWN'`；0 行命中即回滚忽略）；人工处置 `resolve_manual_review_intent(decision='bind')` 的唯一约束冲突仍回滚抛 `RuntimeError`、不改状态，不触发该 fallback。第 25 轮 F-40 要求全部 `BOOKING_HELD` 写入均为明确允许来源状态的条件 CAS，见 §14.2。

### 13.4 验证边界

- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；本轮 Java/Python 测试与只读文档核对均为 B 自验，不构成 A 独立验证；不声明可上线或真实成交；不使用真实凭据，不访问真实交易所/测试网。

## 14. 第 25 轮契约修正（F-34 单一资金桶串行门 / F-40）

本节为第 25 轮契约修正，与前述章节及 §13.2（已撤销）冲突处以本节为准。**不改变任何 HTTP/JSON 契约字段、不扩大范围、不暗示已授权真实下单或 AC-7**；AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本节只定义合同，不声明测试通过或本轮完成。

> 第 26 轮说明：§14.1 的资金桶门已升级为账户+桶统一门，并新增账户级总额串行化、计划执行先门后锁与撤单条件状态机；与 §15 冲突处以 §15 为准。

### 14.1 F-34：单一资金桶串行门与内部准入/consume 语义

- **门与规范键**：有效资金桶的规范键为 `(account_id, strategy_id)`。Java `resolveKeys` 与 Python 对应解析始终同时纳入任务身份/回退键 `(task.accountId, task.strategyId)` 与全部显式 `allocationId`（`order.allocationId`/`task.allocationId`/`intent.allocation_id` 等）对应桶行的 `(account_id, strategy_id)`；有效桶与身份桶不同时按 `(accountId, strategyId)` 固定全序在同一事务同时取得全部门键；显式 allocation 桶行不存在或账户归属与任务不一致失败关闭，不猜键、不改用回退桶（关闭状态等按既有准入规则拒绝）；NULL 归属按任务 `(accountId, strategyId)`；无桶行同样用该键且不建桶。门为事务级 PostgreSQL advisory lock（排他）：
  `SELECT pg_advisory_xact_lock(hashtextextended('tradepulse:execution-bucket:v1:' || :accountId || ':' || :strategyId, 0))`
  Java/Python 使用同一门键空间、同一规范化与参数类型；多键按 `(accountId, strategyId)` 固定升序在首个业务行锁前取得，同键幂等；资金桶门只使用 `pg_advisory_xact_lock`（提交/回滚自动释放，不以会话级锁作为桶门；同事务重复取得同键幂等，不得持门/行锁后增量取未持有的新键；Python 订单认领租约使用独立命名空间的会话级 advisory lock，不属于桶门，见下）；资金桶门取得时临时 `SET LOCAL lock_timeout='3s'`，仅覆盖门获取（多键循环），成功取得本次全部新门键后恢复事务原有 `lock_timeout` 设置；`RealExecutionPermitService.issue`/`consume` 自身在事务开始设置 `SET LOCAL lock_timeout='3s'`，覆盖其门与后续门禁行锁；取门超时、死锁、失败关闭、事务回滚无副作用。
- **先门后读、门后重读**：门前只允许参数校验、只读桶键候选解析、外部只读预检/阶段 A 录制等可丢弃预检；门前不得产出最终准入/许可决定或写入订单/意图/持仓/成交/桶行。门后重新解析有效桶键/归属（与取得门时不一致则回滚失败），并从权威表重读最新已提交的预算相关事实（桶 `allocated_amount`/状态、REAL 持仓 `margin`、非终态 OPEN 意图 `est_margin`/状态/归属、任务/归属/持仓集合）；不得复用门前 `AdmissionResult.snapshot()`、旧候选集合或 JPA 缓存旧实体。最终评估/复核、放行/拒绝决定、许可签发/消费与写入均基于门后同一组事实，持门到提交/回滚。门内不得调用交易所 HTTP 等阻塞 I/O；外部只读查询在取得门之前完成（或回滚释放门后重取门并按最新状态重验）。
- **入口与锁边界**：Java `PaperService.createOrder` 真实建单（订单 + `PENDING` 意图同事务同门，门先于最终评估/保存）、`RealExecutionPermitService.issue` 与 `consume`、`TradeTaskService.enable/disable/patch/delete`、`StrategyAllocationService.create/update/delete`、Python `db.apply_perp_fill`、人工处置 `resolve_manual_review_intent`，以及 `reconcile_real_intents`/`_reconcile_one`、超时/终态/重开/撤单/清理等所有改变桶贡献或映射的路径，均须门先于首个业务行锁；不得只在内部方法补门而外层已持任务/账户/意图/订单行锁。锁序摘要：`资金桶门（可多键升序）→ trade_tasks FOR SHARE/行锁 → 账户级执行模式咨询锁（相关路径）→ 合并意图/订单等业务行 → accounts → exchange_connections → strategy_subscriptions → strategies → risk_states → risk_limits(+items) → strategy_allocations（门内读取最新桶行；不再以桶行 FOR SHARE/FOR UPDATE 作为门）→ position_allocations → execution_modes → positions`；具体行锁按入口裁剪，但门必须先于该入口第一个业务行锁，持门到提交/回滚。
- **Python worker 认领与发送锁边界**：`db.claim_one`/`claim_public_id` 已移除 `orders FOR UPDATE SKIP LOCKED`，改用独立命名空间的会话级认领租约 `tradepulse:execution-order-claim:v1:<orderId>`（`pg_try_advisory_lock`）；该租约不属于桶门，认领只读候选且不持 `orders` 行锁。`process_real_order` 的交易所快照/下单 HTTP 与 Java 准入/consume 在门外完成，写阶段 block d 在 `mark_submitted`/任何订单或意图写锁前取得事务级桶门并持到提交/回滚；`main.py` 在每次处理结束（含异常回滚）释放租约，消除“先持 `orders` 行锁再等桶门”的锁序缺陷。
- **无桶行与桶占用口径**：无桶行不凭空建桶、不以无行跳过互斥；新增/修改/删除桶行与任务映射也取同门，消除“无行评估后建桶”/“删桶后写意图”竞态。桶占用口径不变（`bucketUsedMarginLocked`）：桶内 REAL 交易正数量持仓 `margin` + 桶内非终态（排除 `FILLED/CANCELED/REJECTED`）OPEN 意图 `est_margin`；归属按 `trade_task_id` 非空与显式/NULL allocation 既有规则，D3 仅本交易；不改变预算不等式 `usedMargin + 本意图 est_margin ≤ allocatedAmount`。
- **内部准入/consume 语义**：
  - `POST /internal/v1/execution/admission`：阶段 A `evaluate` 可在门外独立事务提前拒绝（响应形状不变，`allowed=false`、`checks` 等字段不变）；阶段 A 通过不等于最终授权。阶段 B 在资金桶门内仅回放阶段 A 录制（零外部 HTTP，缺失按 `VENUE_READ_FAILED` fail-closed），重做完整评估与整条执行模式解析链，只对通过且行情新鲜的结果签发；许可签发与决定同事务同门，持门到提交/回滚。门/行锁超时/死锁或过载返回 HTTP 200 且含可重试 `ADMISSION_ISSUE_BUSY`（`allowed=false`、`authorization=null`），事务已回滚，无许可/状态/桶/交易所写入副作用。
  - `POST /internal/v1/execution/admission/consume`：先做时间无关结构校验；取得资金桶门后按固定锁序重算 gate v3、逐段复核，并做 `PENDING→SENDING` CAS；许可消费与决定同事务同门，持门到提交/回滚；不修改 `orders`、不发起交易所 HTTP。门/行锁超时/死锁或过载返回 HTTP 200 `ADMISSION_CONSUME_BUSY`（可重试），事务回滚、意图仍 `PENDING`、`admission_consumed_at` 为空、无许可消费/桶写入/交易所副作用；Python 不得据此拒绝或取消订单。其它异常保持 500，Python fail-closed。
  - 既有 `ADMISSION_CONSUME_UNAVAILABLE` 与 `PERMIT_CONSUMED_NOT_SENT` 语义、gate v3 字段/拒绝码与 HTTP/JSON 契约字段不变；上述修正仅调整门/事务边界与锁序，不新增或删除字段。
- **F-36 保持**：consume 在取得资金桶门与全部门禁行锁后统一获取最新 `now`，用于 `ADMISSION_PERMIT_EXPIRED`（`expires_at <= now`）、行情新鲜度、当日计数与 CAS；锁/门前时间不参与过期判定；许可 TTL 与 `freshUntil` 规则不变。

### 14.2 F-40：所有 BOOKING_HELD 写入条件 CAS

- 所有会写入 `BOOKING_HELD` 的分支（至少 `_mark_intent_booking_held`、`_persist_place_result` 的 Accepted 唯一冲突分支、`_bind_venue_order` 唯一冲突 fallback、`_sync_bound_intent`/`_reconcile_one` 的 `FILLS_INCOMPLETE` 分支及其它成交/对账/恢复/人工路径）必须使用**带明确允许来源状态的条件 CAS**（`expected_state`/`expected_states`），影响 0 行即回滚或返回失败：
  - 允许来源状态按分支显式列出（门/锁内读取且仍有效的普通非人工、非终态状态；并发已推进或绑定与预期不符的结果由条件 CAS 0 行拒绝；例如按分支允许 `UNKNOWN` 或 `PENDING/SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 中的相应集合），不得使用“非终态即允许”的宽泛分支。
  - 排除 `MANUAL_REVIEW`、`BOOKING_HELD`、`FILLED`、`CANCELED`、`REJECTED` 等人工终态/已绑定结果；并发已推进或绑定与预期不符时 0 行命中，不得降级为 `BOOKING_HELD`，不得覆盖其状态、绑定、原因或原始回执。
  - 唯一约束冲突回滚后不得用回滚前缓存的 `current_state` 做分支/无条件覆盖；分支判断与更新必须是同一条件 CAS（或门/行锁内重读权威状态后以其作为预期状态）；合法普通非终态仍按设计进入 `BOOKING_HELD` 并保留原始回执与审计信息。
  - 终态/人工态（`BOOKING_HELD`/`MANUAL_REVIEW`/`FILLED`/`CANCELED`/`REJECTED` 等）的审计字段更新（`last_reason`/`last_detail`/`raw_last_response` 等）也必须按权威当前状态条件 CAS，0 行不得覆盖，也不得借审计更新改终态/绑定。
- 保留 F-39：`_bind_venue_order` 仅执行 `UNKNOWN → BOOKING_HELD` 条件 CAS（`expected_state='UNKNOWN'`，`last_reason=VENUE_ORDER_ID_CONFLICT`）；`_persist_place_result` Accepted 唯一冲突分支同语义；人工 `resolve_manual_review_intent(decision='bind')` 的唯一约束冲突仍回滚抛 `RuntimeError`、不触发 fallback。
- 不自动重发、不重复入账、不丢原始回执：CAS 失败不得回退发送/重提/重复入账；`venue_trade_id` 唯一去重与 `fills` 去重语义不变；成功写入 `BOOKING_HELD` 保留本次原始回执与原因；并发后到 0 行忽略/失败但保留先到证据。写 `BOOKING_HELD` 且改变桶贡献/映射时按 §14.1 先门后写。

### 14.3 既有合同保持与文档精度

- F-29 全解析链与两阶段准入保持（阶段 A 门外录制/提前拒绝、阶段 B 门内仅回放且零 HTTP 重评签发；执行模式解析链与 gate v3 形状、许可 TTL/价格新鲜度规则不变）。
- F-35 唯一成交计量保持（`venue_trade_id` 唯一去重、`scan_version=2`、满页父窗不计数、`MAX_FILL_ROWS` fail-closed、旧 scan 兼容与退避/人工处置期限优先级）。
- F-38 history 按 `ordId` 游标翻页保持：`after` 为上一页最后一条 `ordId`，接口按 `ordId` 倒序；`cTime` 早停已撤销且不参与决策。文档精度按实现修正：`next_after` 缺失或与当前 `after` 相同（无进展）转 `PAGINATION_INCOMPLETE` 并退避。
- F-39 条件 CAS 行为保持；F-40 覆盖其余 `BOOKING_HELD` 写入。

### 14.4 验证边界

- AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；不访问真实交易所/测试网，不使用真实凭据或真实资金；本节不声明测试通过、不声明可上线或真实成交；验证结果由实施报告与独立评审记录。

## 15. 第 26 轮契约与并发语义修正（F-41/F-42/F-43）

本节为第 26 轮 API/跨模块契约修正，与 §14/§13/§12/§11 等旧描述冲突处以本节为准（特别是 §14.1 仅资金桶键/锁序，以及旧撤单/计划执行直接改状态的描述）。**不改变任何公开请求/响应字段或 DTO，不新增接口，不新增数据库迁移（当前最高仍为 V70）**；既有错误码与错误文案保持兼容，仅新增下文列明的冲突码。AC-7 保持 `UNVERIFIED`，真实提交总开关默认关闭；本节只定义契约，不声明测试通过、本轮已完成、可上线或 A 接受。

### 15.1 撤单接口（F-43）

- 接口：`POST /api/v1/paper/orders/{publicId}/cancel`，响应仍为 `OrderResponse`（字段不变）。
- 订单/账户存在性与归属授权检查保持既有 404/403 语义。
- **纸面/非真实域订单**（无 `order_submit_intent`，且无 `tradeTaskId` 或 `mode=PAPER`）：不取真实执行门，经条件 CAS 仅当数据库当前状态仍 `NEW` 时置 `CANCELLED`：
  - 仍为 `NEW` → 200，响应订单 `status=CANCELLED`；
  - 已非 `NEW` → 409 冲突（沿用既有 `Only NEW orders can be cancelled` /「只有 NEW 状态的订单可以取消」），不覆盖并发推进的状态。
- **真实域订单**（存在提交意图，或 `tradeTaskId != null` 且 `mode != PAPER`）：
  - 按订单/意图/任务及显式 `allocationId` 解析统一规范门键（缺失/账户归属不一致失败关闭），经统一账户+桶串行门；门前无锁解析，门后 `flush/clear` 重读订单、意图、账户并复核归属与门键子集。
  - 仅当最新订单仍 `NEW` 且提交意图仍 `PENDING`（或意图不存在但带任务归属的真实订单仍 `NEW`）时成功：订单 `NEW→CANCELLED`，若存在意图则 `PENDING→CANCELED`（`lastReason=USER_CANCELLED`）；订单与意图在同一事务提交，任一条件 CAS 影响 0 行整体回滚。
  - 冲突返回 HTTP 409（`code=CONFLICT`），`message` 及 `messageZh` 按以下新/既有冲突语义：
    - `ORDER_BUCKET_CHANGED`：订单/意图/任务归属缺失、账户不一致或资金桶归属在等待期间变化，无法解析/保持规范门键；
    - `ORDER_CHANGED`：订单归属字段、意图身份或任务归属在等待期间变化；
    - `INTENT_NOT_CANCELLABLE`：存在意图但已非 `PENDING`（覆盖 `SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD/MANUAL_REVIEW/FILLED/REJECTED/CANCELED`）；
    - 订单非 `NEW`：保持既有 `Only NEW orders can be cancelled` /「只有 NEW 状态的订单可以取消」。
  - 撤单不调用交易所网络/交易所撤单接口；在途或已受理订单只返回安全冲突，不会把 `SENDING/UNKNOWN/OPEN/PARTIAL/CANCEL_*/BOOKING_HELD/MANUAL_REVIEW` 或终态本地改为 `CANCELLED`。
- 成功响应返回数据库最新订单的 `OrderResponse`（`status=CANCELLED`），不新增/删除字段。

### 15.2 策略资金分配 create/update/delete（F-42）

- 接口：`POST /api/v1/strategy-allocations`、`PUT /api/v1/strategy-allocations/{publicId}`、`DELETE /api/v1/strategy-allocations/{publicId}`；请求/响应 DTO 与字段不变，无 schema/迁移变化。
- 同账户不同策略桶的并发写者通过统一账户门串行化（`lockAll` 隐式先取账户门）；门后重读最新账户现金、目标桶与全账户已分配合计，再计算/写入，不再只依赖各桶门互斥。
- 账户总额约束保持 `sumAllocatedByAccount <= account.cash`（`sumAllocatedByAccount` 排除 `CLOSED`，`PAUSED` 计入）：create 与 update 在提供金额或贡献状态变化时校验，包含 `CLOSED→ACTIVE/PAUSED` 无金额重开按原金额重新计入合计；超限保持既有 400 校验与错误文案「分配总额超出账户现金：...」（create 展示已分配/账户现金，update 展示调整后合计/账户现金）。
- 关闭/删除资金桶仍要求无持仓与在途计划（既有 `requireNoExposure` 约束与文案不变）；归属在等待期间变化返回 409（`code=CONFLICT`、`message=BUCKET_CHANGED`）；其他 400/403/404 校验与响应字段保持既有行为。

### 15.3 账户冻结/解冻/现金调整/删除（F-42/F-43）

- 接口：`POST /api/v1/accounts/{publicId}/freeze`、`POST /api/v1/accounts/{publicId}/unfreeze`、`POST /api/v1/accounts/{publicId}/cash`、`DELETE /api/v1/paper/accounts/{publicId}`；响应字段与 DTO 不变。
- 这些写者与资金分配/任务导入/启停/真实执行写者使用同一账户规范门串行：冻结在取 `AccountMembershipLock`/交易行锁前先由 `lockImportGatesForFreeze` 取得候选桶门（含账户门）或零候选 `lockAccount`，再 `flush/clear` 重读账户；解冻与现金调整先 `lockAccount` 并 `flush/clear` 重读最新账户、连接、现金与分配合计后复核；删除账户（含零桶账户）先取账户门/桶门并重读，归属变化保持既有 409 `ACCOUNT_BUCKET_CHANGED`。
- 冻结的 `cancelOpenOrders` 撤销模拟挂单改为条件 CAS，仅仍为 `NEW` 的 PAPER 订单计入 `cancelledOrders`；LIVE 订单保持不撤销并继续计入 `liveOpenOrders` 提示；响应字段形状不变。
- 既有 409/400/403 校验码与文案保持（如 `ACCOUNT_FROZEN`、`BELOW_ALLOCATED`、`AUTH_NOT_ACTIVE`、`Account is already frozen` 等）。

### 15.4 计划执行 manual/auto 接口（F-41）

- 接口：`POST /api/v1/position-plans/{publicId}/execute`、`POST /api/v1/position-plans/{publicId}/auto-execute`；请求体与响应 `PlanViews.Plan` 字段不变。
- 开仓执行现在先按规范键取得统一账户+桶门，`flush/clear` 后重读最新计划/任务/账户/风险/权限并再次解析门键，之后才调用 `openingGuard`（其 `trade_task` 行锁在门内、晚于取门）；自动执行的 DRAFT→APPROVED 审批发生在门内、守卫通过之后；门持有到执行事务提交/回滚。门前只做无锁读取/令牌消费/参数与结论校验，不写库。
- 计划执行可能返回的 409（`code=CONFLICT`）新增/既有冲突栈：`PLAN_CHANGED`（计划归属变化）、`PLAN_BUCKET_CHANGED`（门键/资金桶归属变化或无法解析）、`PLAN_POSITION_CHANGED`（反向持仓在等待期间变化）；开仓守卫既有文案保持（如「交易已关闭，未执行计划：...」「交易已暂停（原因 ACCOUNT_FROZEN），未执行计划：...」、关联交易不存在、信号早于交易生效时间等）。
- 过期判定优先于令牌校验：过期计划不消费令牌，仍返回既有 409 文案（「计划已过期（审批后 ... 小时内有效），请重新计算并审批」）并在门内落 `EXPIRED`；无效令牌/参数不匹配仅在未过期路径返回既有 400（`ORDER_TOKEN_INVALID`）。开仓路径门前只读发现已过期时先按规范键取门/清缓存重读，重读仍过期则门内 `planReconciler.expireImmediately` 后 409，门前不写库；重读不再过期或归属变化返回 409 `PLAN_CHANGED` 失败关闭；正常未过期路径仍门后重读校验过期。只平仓分支保留既有过期语义，先调用 `planReconciler.expireImmediately` 标记 `EXPIRED` 后 409 拒绝，仍不额外取门/任务锁、不调用开仓守卫。
- 反向只平仓分支（同桶同标的已有反向持仓）保持既有只平不开响应语义，不因新增门/任务锁阻塞；令牌无效/参数不匹配等既有 400（`ORDER_TOKEN_INVALID`）与 422（`RISK_LIMIT_BREACH`/`AUTO_NOT_ALLOWED` 等）保持不变，不新增请求/响应字段。

### 15.5 任务停用、内部准入/消费接口与撤单交互（F-41/F-42/F-43）

- 任务停用接口 `POST /api/v1/trade-tasks/{publicId}/disable`：请求/响应字段不变；模拟 `NEW` 订单与真实 `PENDING` 意图对应订单改为条件 CAS。若真实 `PENDING` 意图对应订单在等待期间已非 `CANCELLED`（如并发已 `SUBMITTED`/在途），停用整体回滚并返回 409（`code=CONFLICT`、`message=REAL_ORDER_STATE_CHANGED`）；订单已 `CANCELLED` 按幂等语义继续。`OPEN/PARTIAL` 意图仍按既有 `CANCEL_PENDING` 流程处理。
- 接口：`POST /internal/v1/execution/admission`、`POST /internal/v1/execution/admission/consume`；请求/响应 JSON 形状、字段与既有原因码不变（`ADMISSION_ISSUE_BUSY`、`ADMISSION_CONSUME_BUSY` 可重试语义保持；`INTENT_NOT_PENDING`、`INTENT_MISSING`、`ALLOCATION_CHANGED`、`ADMISSION_PERMIT_INVALID`、`ADMISSION_PERMIT_REVOKED`、`ADMISSION_PERMIT_CONSUMED`、`EXECUTION_MODE_CHANGED` 等保持既有含义与优先级）。
- 底层门序改为统一账户门（按 `accountId` 升序）→ 桶门（按 `(accountId, strategyId)` 升序）→ 既有门禁行锁；issue 阶段 A 仍在门外独立事务只读评估/录制（零 HTTP 进入阶段 B），阶段 B/consume 门内只做本地重读、重评、CAS 与签发/消费；取门/门禁行锁超时、死锁或过载返回既有可重试 BUSY（HTTP 200、`allowed=false`/`authorization=null`）且事务回滚无副作用；内部接口不新增字段或 HTTP 状态。
- 与撤单交互：Java `cancelOrder` 仅允许撤销仍 `PENDING` 的意图（`PENDING→CANCELED`）与仍 `NEW` 的订单；若 `consume` 已先提交 `PENDING→SENDING`，撤单返回 409 `INTENT_NOT_CANCELLABLE`；若撤单已先提交 `CANCELED`，后续 issue 对非 `PENDING` 意图按既有 `INTENT_NOT_PENDING` 失败关闭、consume 按既有非 `PENDING` 结构校验失败（`ADMISSION_PERMIT_INVALID` 等）不消费/不发送；`issue` 重复调用替换令牌/旧令牌失效与 TTL、`consume` 的过期/新鲜度/当日计数/固定门禁行锁与 BUSY 语义保持不变。门内不发起任何交易所 HTTP。

### 15.6 跨语言共享门键契约与 Web 影响

| 项目 | 契约 | Java | Python |
| --- | --- | --- | --- |
| 账户门键 | `tradepulse:execution-account:v1:<accountId>` | `ExecutionBucketGate.ACCOUNT_KEY_PREFIX` / `AccountKey` / `accountKeyString` | `db.ACCOUNT_GATE_PREFIX` / `account_gate_key` |
| 资金桶门键 | `tradepulse:execution-bucket:v1:<accountId>:<strategyId>` | `ExecutionBucketGate.KEY_PREFIX` / `BucketKey` / `keyString` | `db.BUCKET_GATE_PREFIX` / `bucket_gate_key` |
| 取门 SQL | `SELECT pg_advisory_xact_lock(hashtextextended(CAST(:key AS text), 0))` | native query + `setParameter("key", ...)` | `SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))` |
| 全局取得顺序 | 全部账户门按 `accountId` 升序 → 全部桶门按 `(accountId, strategyId)` 升序 → 业务行锁；多键排序去重；同事务子集幂等；禁止持有业务锁后增量扩键 | `lockAccount` / `lockAll` / `assertHeld`；`lockAll` 自动派生账户门，空桶 no-op | `_lock_execution_gates` / `lock_execution_buckets` / `lock_execution_accounts`；桶键自动派生账户门，空集 no-op |
| 取门超时 | 保存原 `lock_timeout` → `SET LOCAL lock_timeout='3s'` → 取得本次全部新门后 `set_config('lock_timeout', previous, true)` 恢复；超时/死锁/失败回滚失败关闭 | `CannotAcquireLockException` / `DeadlockLoserDataAccessException`；内部准入 controller 映射 BUSY | `BucketGateError`；失败 `rollback` 且不恢复 timeout |

- 该键空间与 SQL 同时约束 Java 与 Python runtime，任一方不得另起前缀/分隔符或使用会话级锁作为执行门；Python 订单认领租约 `tradepulse:execution-order-claim:v1:<orderId>` 使用独立命名空间，不属于账户/桶门。规则同样适用于 Python `execution_engine` 的 `db`/`engine`/`liquidation`/`real_execution` 路径。
- 本轮无 Web 公开字段/接口变化；Web 回归仍需运行以确认既有撤单按钮、状态/原因标签与冲突展示兼容（新增冲突码不改变既有响应结构和既有标签映射；如涉及共享文案/类型映射则以既有 Web 测试回归为准）。实际结果见第 26 轮实施报告与证据。

### 15.7 验证边界

- 本节只定义契约，不声明测试通过、不声明可上线或真实成交；AC-7 保持 `UNVERIFIED`；真实提交总开关默认关闭；不使用真实凭据/真实订单，不访问真实交易所/测试网；不新增数据库迁移（最高 V70）；不改变 D3「仅本交易」、P0 结论与既有已关闭发现证据。实际测试范围与统计（含旧 `5807a3e` 失败证据、实际运行的 Java/Python/Web 测试）见第 26 轮实施报告与 `iterations/026/evidence/`；其中新增 `F42AccountAllocationConcurrencyIntegrationTest` 直接覆盖两不同桶 `create` 80/80、`create` 与 `update` 80+20/80+21、`CLOSED` 桶无金额 reopen 与 `create`、`delete` 与 `create`、现金 `RESET`/账户 freeze 等待账户门，未直接新增关闭（close）与 `create`/`update` 并发、任务导入/删除释放桶或 Java/Python 混合写者并发用例（由既有 gate/任务测试与 Python 账户门聚焦/集成测试覆盖）。本节不宣称未运行测试类或未直接覆盖场景已通过，不构成 A 独立验证。
