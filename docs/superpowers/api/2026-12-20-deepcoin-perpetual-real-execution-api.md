# Deepcoin USDT 永续真实执行 API 契约

> 日期：2026-12-20（第 20 轮，PIR `2026-12-13-001-crypto-trade-lifecycle`）
> 状态：R20 统一契约。J-A（基础）已落地连接校验响应扩展、交易保存/视图的 REAL 路由字段、迁移 V67/V68、`DeepcoinSigner`/`DeepcoinClient`；J-B 已落地资格接口、内部准入接口、提交意图列表接口、统一准入服务、enable/disable REAL 语义、订单落库钩子、信号计划轮询器与只读 `listPendingOrders`。以下字段与实现逐项对齐。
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
| `verified` | boolean | 本次校验/当前连接是否通过验证；网络不可达、缺凭据、业务拒绝均为 `false`，不得把失败表示为成功 |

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

- `closePositions=false`：REAL 交易 `PENDING` 意图本地取消（`CANCELED`，零外写）；`OPEN/PARTIAL` 仅在部署开关开启且路由可用时置 `CANCEL_PENDING`（由 Python 发一次撤单），否则保持原状并记日志「真实撤单未开启，挂单仍在交易所」；`SENDING/UNKNOWN/BOOKING_HELD` 不动，交由对账恢复。
- `closePositions=true`：先完成全部校验再变更；若本交易存在 `OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING` 意图，返回 409（`code=CONFLICT`、`message=RESTING_ORDER_PENDING`），`messageZh` 为「本交易仍有 N 笔挂单或撤单处理中的真实执行订单，请先停用（不勾平仓）并等待撤单确认后再平仓（RESTING_ORDER_PENDING）」，任务保持开启且不新增平仓单/意图；若存在 `SENDING/UNKNOWN/BOOKING_HELD` 意图返回 409 `UNKNOWN_ORDER_PENDING`；本地 REAL 持仓与交易所持仓方向/张数不能完全证明一致返回 409 `VENUE_POSITION_MISMATCH`；全部通过后为本交易每个持仓份额行创建市价平仓单 + `PENDING` 意图，由 Python 执行。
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
- 响应 `200`：

```json
{"allowed": true, "checks": [{"code": "REAL_SUBMIT_DISARMED", "passed": true, "messageZh": "…"}], "snapshot": {
  "instId": "BTC-USDT-SWAP", "ctVal": "0.001", "ctValCcy": "BTC", "lotSz": "1", "minSz": "1",
  "tickSz": "0.1", "maxMktSz": "200000", "maxLmtSz": "100000", "contracts": "3", "leverage": 5,
  "refPrice": "100000", "initialMargin": "60", "feeBuffer": "0.3", "safety": "3", "required": "63.3"
}}
```

- `snapshot` 为 `AdmissionSnapshot{instId, ctVal, ctValCcy, lotSz, minSz, tickSz, maxMktSz, maxLmtSz, contracts, leverage, refPrice, initialMargin, feeBuffer, safety, required}`；在尚未完成规格/价格/保证金计算即失败的检查（如 `REAL_SUBMIT_DISARMED`、路由、风险、规格、杠杆）中为 `null`；进入金额计算后的失败（如 `MARGIN_INSUFFICIENT`、`BUCKET_BUDGET_EXCEEDED`、D3/持仓/未成交单校验）仍返回已计算的 `snapshot`。非 REAL 订单响应 422 不进入准入，不返回 snapshot。
- 请求体 `orderId` 缺失或非正整数返回 **400**；订单不存在：**404**；非 REAL 订单（交易非 REAL、订单 mode≠LIVE、venue≠DEEPCOIN 或 connection_id 为空）：**422**，`code=VALIDATION_ERROR`，`message=ORDER_NOT_REAL`。
- 200 响应 `allowed` / `checks`（`[{code,passed,messageZh}]`）/ `snapshot` 与订单口径准入一致；本接口只读，零交易所写请求。
- Python 调用失败/超时/非 200/不可解析一律按不允许（fail-closed，`ADMISSION_UNAVAILABLE`），零外部写请求。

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
| `state` | string | `PENDING/SENDING/UNKNOWN/OPEN/PARTIAL/FILLED/CANCELED/REJECTED/CANCEL_PENDING/CANCEL_SENDING/BOOKING_HELD` |
| `lastReason` | string \| null | 最近原因码 |
| `lastDetail` | string \| null | 最近明细 |
| `createdAt` / `updatedAt` | Instant | 时间 |

状态展示必须诚实：`SENDING`/`UNKNOWN` →「待核对」；`BOOKING_HELD` →「入账暂停，待人工处理」；`CANCEL_PENDING`/`CANCEL_SENDING` →「撤单处理中」。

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
| 9 | `UNKNOWN_ORDER_PENDING` | 仅开仓：本交易存在 SENDING/UNKNOWN/BOOKING_HELD 意图 |
| 9 | `VENUE_POSITION_UNATTRIBUTED` | 交易所该合约持仓无法逐笔证明完全等于本交易本地归属持仓 |
| 9 | `VENUE_ORDER_UNATTRIBUTED` | 交易所未成交单存在不属于本账户连接下本地意图的 `clOrdId` |
| 10 | `POSITION_NOT_OWNED` | 平仓：本地无本交易持仓行 |
| 10 | `VENUE_POSITION_INSUFFICIENT` | 平仓：交易所对应 `instId/posSide` 持仓张数不足 |

停用并平仓（`POST /api/v1/trade-tasks/{publicId}/disable` 且 `closePositions=true`）的 409 拒绝码：`RESTING_ORDER_PENDING`（存在 OPEN/PARTIAL/CANCEL_PENDING/CANCEL_SENDING 挂单或撤单处理中意图，先于其它校验）、`UNKNOWN_ORDER_PENDING`（存在 SENDING/UNKNOWN/BOOKING_HELD 意图）、`VENUE_POSITION_MISMATCH`（交易所持仓无法逐笔证明与本交易本地持仓完全一致）。

### 6.1 界面原因码展示

界面将未知原因码回退显示原码；Web 侧需维护 `REAL_ADMISSION_REASON_LABELS` 覆盖上表全部码。

### 6.2 订单落库准入失败与 REAL 路径说明

实现位置：`PaperService#doCreateOrder` 钩子与 `PaperService#createRealSubmitIntent`。REAL 交易的订单由钩子强制 `mode=LIVE`、`connection_id=execution_connection_id`、`venue=DEEPCOIN`，绕过旧版 LIVE 现货限制（`requireLiveSpotInstrument`、`requireLiveConnection`、legacy `enforceRiskLimits`、LIVE 限价/做空/杠杆拒绝、LIVE 地址/订单现货语义）与旧公共闸门（`orderOpeningGate`、保证金预检、`orderRiskGate.evaluate`），改由统一订单口径准入裁决；非 REAL 订单路径不变。

订单一侧准入失败返回 422：`ErrorCode.VALIDATION_ERROR`，`message="REAL_ADMISSION_FAILED: <code>"`，`messageZh` 为该检查的 `messageZh`；订单与意图均不落库，零交易所写请求。通过后同事务创建 `PENDING` 意图（`client_order_id` 匹配 `^TP[A-Z0-9]{18}$`，`ref_price` 取最新收盘价、`est_margin=contracts×ctVal×ref_price/leverage`、`spec_json` 含 11 个原始规格键）。

## 7. 配置与环境变量

| 配置 | 默认 | 说明 |
| --- | --- | --- |
| `tradepulse.deepcoin.base-url` / `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 只读客户端基址；部署级 |
| `tradepulse.deepcoin.real-submit-armed` / `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | `false` | 真实提交总开关，默认关闭，只能部署环境变量打开；测试仅在显式开启 + 回环基址时允许 |
| `tradepulse.deepcoin.read-timeout-ms` | `5000` | 读写超时（毫秒，测试可用短超时） |
| Python `TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED` | 空/false | 执行引擎真实发送开关 |
| Python `TRADEPULSE_DEEPCOIN_BASE_URL` | `https://api.deepcoin.com` | 执行引擎基址；真实写仅在开关开且（回环 或 显式 `TRADEPULSE_ALLOW_MAINNET`）时允许，否则 `DEEPCOIN_SUBMIT_DISABLED` 零外写 |
| Python 调 Java 准入 | — | 复用 `TRADEPULSE_RISK_API_BASE_URL`、`TRADEPULSE_INTERNAL_TOKEN`、`TRADEPULSE_RISK_API_TIMEOUT_SEC` |

## 8. 官方接口事实摘要

完整表格、来源 URL 与未核实项见设计文档 §3（来源：`https://www.deepcoin.com/docs/<slug>` 与 `https://www.deepcoin.com/docs/zh/<slug>`；官方 SDK `github.com/deepcoinapi/openapi_python_example`、`openapi_java_example`、`openapi_golang_example`；官方 CLI `github.com/deepcoinapi/agent-cli`）。

- 生产基址 `https://api.deepcoin.com`；没有已核实测试网。
- 头：`DC-ACCESS-KEY`、`DC-ACCESS-SIGN`、`DC-ACCESS-TIMESTAMP`、`DC-ACCESS-PASSPHRASE`；POST 加 `Content-Type: application/json`。
- 签名：`Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath + rawBody))`；时间戳 `yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`（UTC）。
- 查询串：参数名按字节序升序、`k=v` 用 `&` 连接、不转义；值只允许 `^[A-Za-z0-9._~-]*$`，否则 `UNSUPPORTED_QUERY_VALUE`。
- 响应信封 `{"code":"0","msg":"","data":...}`；`code` 字符串或数字，≠`"0"` 失败；Java 侧 `DeepcoinException(code,msg,httpStatus)`，网络/超时/5xx/非 JSON 为 `DeepcoinUnavailableException`。
- 未核实项（fail-closed）：查单只用 SDK 口径 `orderByID`（不支持 `clOrdId`）；平仓不带 `reduceOnly`；`sz` 按张数（整数）；手续费仅 `feeCcy="USDT"`；只认四种订单状态；不用私有 WebSocket。

## 9. 本轮未实施 / 未验证

- 保护性止损、条件单两腿互斥、裸仓兜底未实施；
- 非 USDT 手续费场景进入 `BOOKING_HELD`，不静默换算；
- 真实提交开关保持关闭；不向真实 Deepcoin 账户开通真实提交；
- AC-7 未验证：无真实网络写请求、无真实成交、无真实资金结果；
- 真实凭据不进入仓库/测试/日志/文档；所有契约验证使用测试凭据与回环替身。
