# 模拟盘保证金、做空与杠杆 API（2026-12-11）

> 对齐设计：[2026-12-11-paper-margin-short-leverage-design.md](../specs/2026-12-11-paper-margin-short-leverage-design.md)
> 关联需求：风控需求 §6.3、§16.10；总清单 A12、B22
> 历史批次：`pir/2026-12-11-002-paper-short-leverage/`（PIR 目录仅作历史记录，不再更新；当前流程为主会话规划、子智能体实施、主会话评审）

本文记录模拟盘支持做空与杠杆后的接口契约，已按 `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/` 下的控制器、DTO 与服务实现核对（2026-12-12）。

四项产品口径（保证金模式、多空并存、强平规则、适用范围）仍是**待用户确认的规划假设**，见设计 §3；本文按设计 §3 的默认取值编写，不表示用户已确认：

| 编号 | 主题 | 规划假设（默认取值） | 备选 |
| --- | --- | --- | --- |
| P1 | 保证金模式 | 逐仓，每个持仓单独占用保证金、按持仓计算强平价 | 全仓；或两种都支持 |
| P2 | 多空并存 | 同一资金桶、同一标的允许多空两行，各自记账与强平；反向信号只平不开（B22） | 单向持仓并自动反手 |
| P3 | 强平规则 | 按强平价成交、不收强平费、剩余保证金退回现金 | 收强平费；或只告警不强平 |
| P4 | 适用范围 | 仅加密货币账户可开空与用杠杆；A 股保持做多、1 倍 | A 股也开放 |

## 1. 全局约定

沿用 [P0 API](2026-08-01-p0-engineering-skeleton-api.md)：

| 项 | 约定 |
| --- | --- |
| Base URL | `http://localhost:8080`，前缀 `/api/v1` |
| 鉴权 | `Authorization: Bearer <jwt>`；用户身份从 token 取，禁止客户端传 `userId` |
| 数值 | 价格、数量、金额、比例均序列化为十进制字符串；杠杆是 1 到 10 的整数，序列化为 JSON number |
| 错误体 | `{"code":"VALIDATION_ERROR","message":"...","messageZh":"..."}`；新增的 400 校验带中文 `messageZh` |
| 时间 | ISO-8601 UTC |

## 2. 下单

### 2.1 端点

```
POST /api/v1/paper/orders
```

请求体在现有字段基础上增加三个可选字段：

```json
{
  "accountPublicId": "8b1f8d0e-…",
  "instrumentId": "BINANCE:SWAP:BTC-USDT",
  "side": "SELL",
  "quantity": "1",
  "price": "60000",
  "orderType": "MARKET",
  "limitPrice": null,
  "clientOrderId": null,
  "mode": "PAPER",
  "connectionPublicId": null,
  "direction": "SHORT",
  "positionEffect": "OPEN",
  "leverage": 2
}
```

| 字段 | 类型 | 必填 | 取值 | 说明 |
| --- | --- | --- | --- | --- |
| `accountPublicId` | string | 是 | UUID | 模拟账户 |
| `instrumentId` | string | 是 | 标的编码 | `assetClass` 必须与账户一致 |
| `side` | string | 是 | `BUY` / `SELL` | 买卖方向，保留 |
| `quantity` | string | 是 | > 0 的十进制 | 数量 |
| `price` | string | 市价单必填 | > 0 的十进制 | 成交价；限价单可省略，省略时取 `limitPrice` |
| `orderType` | string | 否 | `MARKET` / `LIMIT` | 缺省 `MARKET` |
| `limitPrice` | string | 限价单必填 | > 0 的十进制 | 限价 |
| `clientOrderId` | string | 否 | string | 幂等键，缺省服务端生成 UUID |
| `mode` | string | 否 | `PAPER` / `LIVE` | 缺省 `PAPER` |
| `connectionPublicId` | string | 否 | UUID | 仅 LIVE 使用 |
| `direction` | string | 否 | `LONG` / `SHORT` | 持仓方向；缺省按 2.2 推断 |
| `positionEffect` | string | 否 | `OPEN` / `CLOSE` | 开仓 / 平仓；缺省按 2.2 推断 |
| `leverage` | number | 否 | 1 到 10 的整数 | 缺省 1；`CLOSE` 时以持仓杠杆为准 |

### 2.2 兼容推断

不传新字段的调用方必须保持旧行为：

| `direction` | `positionEffect` | 推断结果 |
| --- | --- | --- |
| 不传 | 不传 | `BUY` → `LONG` + `OPEN`；`SELL` → `LONG` + `CLOSE`。**不会隐式开空** |
| 传 | 不传 | `side` 是该方向的开仓方向（`LONG` + `BUY`、`SHORT` + `SELL`）时为 `OPEN`，否则为 `CLOSE` |
| 不传 | 传 | 由 `side` 与开平唯一确定：`BUY` + `OPEN` → `LONG`；`SELL` + `OPEN` → `SHORT`；`SELL` + `CLOSE` → `LONG`；`BUY` + `CLOSE` → `SHORT` |
| 传 | 传 | 必须匹配 2.3 的合法组合 |

第 2 行的「只传 `direction`」与第 3 行的「只传 `positionEffect`」由 Java 接口层（`PaperService.resolveOrderIntent`）推断后再落库，保证引擎读到的是完整三元组。

注意：执行引擎对未落库的 `position_effect` 采用防御性推断——`direction` 缺失时默认 `LONG`，`position_effect` 缺失时按 `BUY` → `OPEN`、`SELL` → `CLOSE` 推断；因此「只传 `positionEffect` 且推出 `SHORT`」的组合不能依赖引擎推断，必须由 Java 层先补齐 `direction`，否则引擎会按 `LONG` 校验并拒单。

### 2.3 合法组合

| 动作 | `direction` | `positionEffect` | `side` |
| --- | --- | --- | --- |
| 开多 | `LONG` | `OPEN` | `BUY` |
| 平多 | `LONG` | `CLOSE` | `SELL` |
| 开空 | `SHORT` | `OPEN` | `SELL` |
| 平空 | `SHORT` | `CLOSE` | `BUY` |

组合不在表内时返回 400，`messageZh` 为「方向与买卖方向不一致」。

### 2.4 新增校验（400）

以下校验在创建订单前执行（`PaperService.resolveOrderIntent`、`PaperService.requireSufficientMargin`），失败返回 HTTP 400、`code = VALIDATION_ERROR`：

| 条件 | `messageZh` |
| --- | --- |
| A 股账户收到 `SHORT`，或 `leverage > 1` | 「A 股账户不支持做空，杠杆只能为 1」 |
| 实盘模式订单收到 `SHORT`，或 `leverage > 1` | 「实盘暂不支持做空与杠杆」 |
| `direction` / `positionEffect` / `side` 的组合不在 2.3 表内 | 「方向与买卖方向不一致」 |
| `direction` 不是 `LONG` / `SHORT` | 「持仓方向必须是 LONG 或 SHORT」 |
| `positionEffect` 不是 `OPEN` / `CLOSE` | 「开平必须是 OPEN 或 CLOSE」 |
| `leverage` 不是 1 到 10 的整数 | 「杠杆必须是 1 到 10 的整数」 |
| 开仓时账户现金不足所需保证金 | 「可用保证金不足」 |

保证金预检的适用范围：

- **只对直接下单、且请求显式带了新字段（`direction` / `positionEffect` / `leverage` 任一非空）、开平为 `OPEN` 的订单**执行；
- 旧式请求（不带新字段）与计划单（`orderSource = PLAN` 链路）不做预检，沿用引擎拒单流程；
- 可用保证金口径简化为**账户现金**（`account.cash`；资金桶预算仍由限额矩阵按桶评估，不在这一预检里重复计算）；
- 本单所需保证金 = `quantity × price / leverage`，18 位小数向下取整；`leverage = 1` 时直接取名义，与引擎口径一致。

接口层预检只是提前失败并给出中文提示；撮合引擎的现金检查仍是最终把关（见设计 §6.1）。

### 2.5 响应

HTTP 201，`OrderResponse` 在现有字段之后追加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `direction` | string | `LONG` / `SHORT` |
| `positionEffect` | string | `OPEN` / `CLOSE` |
| `leverage` | number | 订单杠杆，1 到 10 |
| `margin` | string \| null | 开仓成交写入本单占用的保证金；成交前与普通平仓单为 `null`。**强平订单上这一列表示「退回的保证金」**（成交后现金 − 成交前现金） |
| `orderSource` | string | `MANUAL` / `PLAN` / `LIQUIDATION` |

现有字段保持不变：`publicId`、`accountPublicId`、`instrumentId`、`side`、`quantity`、`price`、`orderType`、`limitPrice`、`status`、`mode`、`autoExecuted`、`clientOrderId`、`rejectReason`、`strategyPublicId`、`createdAt`、`updatedAt`、`venueOrderId`、`connectionPublicId`、`signal`。

`orderSource` 与 `autoExecuted` 的区别：`orderSource` 回答「谁发起」，`autoExecuted` 继续表示是否由 AUTO / AUTO_LIMITED 自动执行；计划单人工确认时是 `orderSource = PLAN`、`autoExecuted = false`。

`GET /api/v1/paper/orders?accountPublicId=` 的每个订单项同步返回上述新字段。

## 3. 平仓

### 3.1 端点

```
POST /api/v1/paper/accounts/{publicId}/positions/{instrumentId}/close
```

请求体可省略；现有字段 `price`、`quantity` 都可省略（缺省为现价 / 全部持仓），可选字段为 `direction`、`allocationPublicId` 与 V66 起追加的 `positionId`：

```json
{
  "price": "60000",
  "quantity": "1",
  "direction": "SHORT",
  "allocationPublicId": "d1f0c0a2-…",
  "positionId": 123
}
```

| 字段 | 类型 | 必填 | 取值 | 说明 |
| --- | --- | --- | --- | --- |
| `price` | string | 否 | > 0 的十进制 | 缺省取现价（最新收盘，取不到退估值价，再取不到 400） |
| `quantity` | string | 否 | > 0 的十进制 | 缺省为全部持仓 |
| `direction` | string | 否 | `LONG` / `SHORT` | 缺省 `LONG` |
| `allocationPublicId` | string | 否 | UUID | 缺省不限资金桶；用于在多桶同标的中指定桶 |
| `positionId` | number | 否 | 正整数 | V66 起追加：目标持仓行 id；同标的同方向多份额（分属不同交易或归属未定）时显式消歧 |

### 3.2 持仓定位

> 2026-12-19 起（V66 / D3）持仓定位按候选解析（`PaperService.requireCloseTarget`，人工平仓、强制删除与通用下单 CLOSE 共用）：传了 `positionId` 时取该行并校验归属与方向 / 资金桶匹配；未传时按「账户、标的、方向、数量 > 0，可选资金桶」取候选，唯一候选才使用，多候选 409 中文提示「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」。平仓单落库即带目标份额的 `allocation_id` 与 `trade_task_id`。完整规则与字段见 [2026-12-19 持仓按交易归属 API](./2026-12-19-trade-position-ownership-api.md)。

1. 传了 `positionId`：取该行；不存在 / 不属于该账户 / 数量为 0 → 404「该账户没有这个标的的持仓」；标的、方向或（若给定）资金桶与请求不一致 → 400；
2. 未传 `positionId`：候选 = 该账户、标的、方向、数量 > 0 的行，传了 `allocationPublicId` 时再按桶过滤（桶不存在或不属于该账户：404「资金桶不存在」）；
3. 恰好一条候选：使用该行；没有候选：404「该账户没有这个标的的持仓」；多于一条候选：409「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」。

`side` 由持仓方向决定：多头平仓是 `SELL`，空头平仓是 `BUY`。

### 3.3 响应与错误

- 成功返回 HTTP 201 与 `OrderResponse`（与第 2.5 节同一结构），订单 `positionEffect = CLOSE`、`orderSource = MANUAL`；
- 数量超过持仓：400「平仓数量不能超过持仓数量」；
- A 股部分平仓数量不是 100 的整数倍：400「A 股平仓数量必须是 100 股的整数倍」（一次全平允许零股）；
- A 股请求 `direction = SHORT`：400「A 股账户不支持做空」；
- 已有同一目标份额（同账户、同标的、同方向、同桶且 `trade_task_id` NULL 安全相等）的 `NEW` 平仓单：409「已有一笔平仓单在等待成交，请稍候」。判重规则（`PaperPositionService.hasPendingCloseOrder`）按方向与开平判断：`position_effect = CLOSE` 的 `NEW` 单算平仓单；旧订单 `position_effect` 为空且 `side = SELL` 也算平多单；一笔待成交的买入开多单不会挡住空头平仓。V66 起别的交易或归属未定的待成交平仓单不挡本份额（见 [2026-12-19 持仓按交易归属 API](./2026-12-19-trade-position-ownership-api.md)）。

## 4. 持仓

### 4.1 数据来源

当前代码没有独立的持仓列表 / 详情端点，持仓对象出现在：

| 端点 | 位置 |
| --- | --- |
| `GET /api/v1/paper/accounts/{publicId}` | `positions[]` |
| `PATCH /api/v1/paper/accounts/{publicId}` | `positions[]` |
| `PUT /api/v1/paper/accounts/{publicId}/test-account` | `positions[]` |
| `GET /api/v1/trade-tasks/{publicId}/positions` | 分页 `items[]`，复用同一 `PositionResponse` |

`POST /api/v1/paper/accounts` 返回的账户详情持仓为空数组。V66 起 `GET /api/v1/trade-tasks/{publicId}/positions` 只返回 `trade_task_id` 等于该交易且标的等于该交易标的的份额行；同桶其他交易份额与归属未定（`trade_task_id` 为 `NULL`）的存量行不返回（见 [2026-12-19 持仓按交易归属 API](./2026-12-19-trade-position-ownership-api.md)）。

### 4.2 新增字段

每条持仓在现有字段之后追加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `leverage` | number | 持仓杠杆，1 到 10；存量回填为 1 |
| `margin` | string | 当前占用保证金，接口原样返回列值（旧引擎建的存量行可能为 0） |
| `liquidationPrice` | string \| null | 强平价；1 倍多头为 `null`（引擎列里仍写值，接口不展示） |
| `marginReturnPct` | string \| null | 按保证金计算的浮动收益率（百分数数值，如 `12.5` 表示 12.5%）；有效保证金为 0 时为 `null` |
| `allocationPublicId` | string \| null | 持仓所属资金桶；账户级持仓（无桶）为 `null` |
| `positionId` | number | V66 起追加：持仓行 id；人工平仓 / 强制删除消歧用 |
| `tradeTaskPublicId` | string \| null | V66 起追加：归属交易 publicId；无归属（`trade_task_id` 为 `NULL`）为 `null` |
| `tradeTaskName` | string \| null | V66 起追加：归属交易名称；无归属为 `null` |

`side` 字段保留，取值仍为 `LONG` / `SHORT`，但改为取自持仓的 `direction` 字段，不再用数量正负推断。

V66 起有归属行的 `stopPrice` / `targetPrice` 取同一交易在账户 + 标的 + 方向、优先同桶的最近一次 `EXECUTED` 计划；`sourceFillCount` / `firstFillAt` / `lastFillAt` 只统计同一交易订单的成交；归属交易名称按批解析，不按行逐次查询（见 [2026-12-19 持仓按交易归属 API](./2026-12-19-trade-position-ownership-api.md)）。

现有字段保持不变：`instrumentId`、`quantity`、`avgPrice`、`instrumentName`、`markPrice`、`markPriceSource`、`marketValue`、`unrealizedPnl`、`unrealizedPnlPct`、`currency`、`stopPrice`、`targetPrice`、`sourceFillCount`、`firstFillAt`、`lastFillAt`、`source`。

### 4.3 计算口径

| 字段 | 公式 |
| --- | --- |
| `unrealizedPnl` | 多头 `(markPrice − avgPrice) × quantity`；空头 `(avgPrice − markPrice) × quantity` |
| `unrealizedPnlPct` | `unrealizedPnl / (avgPrice × quantity) × 100`（按开仓成本计的收益率，口径不变） |
| `marginReturnPct` | `unrealizedPnl / 有效保证金 × 100`；有效保证金为 0 时为 `null` |
| `marketValue` | `markPrice × quantity`（数量恒为正，空头市值同样为正的名义值） |
| `liquidationPrice` | 多头 `avgPrice × (1 − 1/leverage + 0.005)`；空头 `avgPrice × (1 + 1/leverage − 0.005)`；`leverage = 1` 且方向为 `LONG` 时接口返回 `null` |

1 倍多头代入后 `unrealizedPnl`、`unrealizedPnlPct`、`marketValue` 与改动前完全一致。

### 4.4 账户详情的 `marginTrading`

`GET /api/v1/paper/accounts/{publicId}`（以及同样返回 `AccountDetailResponse` 的 `POST /api/v1/paper/accounts`、`PATCH /api/v1/paper/accounts/{publicId}`、`PUT /api/v1/paper/accounts/{publicId}/test-account`）在响应末尾增加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `marginTrading` | boolean | 该账户是否展示方向与杠杆控件：`mode = PAPER` 且 `assetClass = CRYPTO` 时为 `true`，A 股账户与实盘账户为 `false` |

前端只在 `marginTrading === true` 且下单环境为模拟时显示 `paper-direction` / `paper-leverage` 控件；旧后端不返回该字段时按 `false` 处理，界面保持原来的买入 / 卖出表单。验证见 `PaperOrderSemanticsApiTest.marginTradingTrueOnlyForPaperCrypto`。

## 5. 拒单原因

撮合引擎写入 `orders.reject_reason` 的值新增：

| 原因码 | 中文标签 | 触发条件 |
| --- | --- | --- |
| `insufficient margin` | 保证金不足 | 保证金路径下开仓时可用现金小于所需保证金（含 1 倍做多） |
| `position leverage mismatch` | 持仓杠杆不一致 | 同方向加仓的请求杠杆与持仓杠杆不同 |
| `short not supported` | 不支持做空 | A 股账户收到 `SHORT` 订单，或引擎侧判定该账户不允许做空 / 加杠杆 |
| `invalid leverage` | 杠杆无效 | 杠杆不是 1 到 10 的整数（非整数、越界或无法解析；引擎侧 `_coerce_leverage`） |
| `side does not match direction` | 方向与买卖方向不一致 | 买卖方向与「开平 + 方向」不一致，或方向、开平取值非法（引擎侧 `resolve_intent`） |

前三条来自保证金路径的业务拒单，后两条来自引擎对订单三元组的格式校验；Java 接口层通常在下单前已用 400 拦掉同类请求，引擎拒单是最终把关（`PaperOrderSemanticsApiTest` 与 `test_execution_margin.py` 分别覆盖两侧）。

原有 `insufficient cash`（现金不足）保留在迁移未就绪的旧现货路径与旧现货函数中；原有 `insufficient position`（持仓不足）继续用于平仓数量超过持仓。

前端 `ORDER_REJECT_REASON_LABELS` 与后端 `AlertTexts.reasonZh` 已补上这 5 条；未知原因仍原样展示，不把英文码当作解释。

## 6. 提醒事件

`GET /api/v1/alert-events` 的 `eventType` 过滤与事件列表新增两类：

| 事件类型 | 级别 | 中文 | 生产者 | 触发条件 | 去重键 |
| --- | --- | --- | --- | --- | --- |
| `POSITION_LIQUIDATED` | `CRITICAL` | 已强平 | `OrderAlertPoller` | 轮询到 `FILLED` 且 `order_source = LIQUIDATION` 的订单 | `liquidation:{orderId}`（事件 key） |
| `MARGIN_WARNING` | `WARN` | 逼近强平 | `PositionRiskMonitor` | `mode = PAPER` 的持仓（`leverage > 1` 或 `SHORT`）不利变动达到强平变动的 80% | `margin-warning:{accountId}:{instrumentId}:{direction}` |

`POSITION_LIQUIDATED` 事件：

- 标题：「已强平 {标的短码}」；
- 正文：方向、杠杆、强平价、数量、退回保证金（`OrderAlertPoller.publishLiquidation`）；
- `payload`：`orderId`、`accountId`、`instrumentId`、`direction`、`leverage`、`liquidationPrice`、`fillPrice`、`quantity`、`returnedMargin`；`liquidationPrice` 与 `fillPrice` 都取强平订单价，`returnedMargin` 取订单 `margin` 列（引擎写入的退回现金）；
- 强平订单不再额外产生 `ORDER_FILLED` 事件（轮询分支先判断 `order_source = LIQUIDATION`），避免同一笔成交两条提醒。

`MARGIN_WARNING` 事件：

- 标题：「逼近强平：{标的短码}」；
- 正文：「标的 X（做多/做空，杠杆 N 倍）现价 P，强平价 L，剩余缓冲 B%，请减仓或追加保证金」；
- `payload`：`accountId`、`instrumentId`、`direction`、`leverage`、`markPrice`、`liquidationPrice`、`adversePct`、`thresholdPct`；
- 条件持续期间只报一次；条件消失或持仓清零后重新计数；LIVE 账户不发 `MARGIN_WARNING`，仍走原有 `RISK_LIMIT_BREACH` 强平缓冲告警。

前端需要同步的位置（均已落地）：

- `ALERT_EVENT_TYPE_LABELS` 增加 `POSITION_LIQUIDATED: 已强平`、`MARGIN_WARNING: 逼近强平`；
- `apps/web/src/features/alerts/pages/AlertsPage.tsx` 的 `EVENT_TYPES` 常量追加这两项（用于筛选与规则清单）；保存通知规则时会提交这两类新事件类型，后端 `AlertConfigService` 对事件类型没有白名单校验，只要求非空；
- `AlertTexts.eventTypeZh` 增加同样两条映射。

### 6.1 止损止盈告警的份额隔离（第 18 轮）

第 17 轮 V66 把 PAPER 持仓拆成交易归属份额后，第 18 轮把计划选择与告警隔离补齐到交易作用域：

- `PositionRiskMonitor.checkStopTakeProfit`、`PositionTagReconciler`、`PaperPositionViewService.latestExecutedPlanOfDirection` 选计划时，统一经 `PositionPlanRepository.findExecutedCandidatesFor(repository, accountId, instrumentId, tradeTaskId)` 查询：持仓 `trade_task_id` 非空时走 `findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdOrderByCreatedAtDesc`，为空时走 `findByAccountIdAndInstrumentIdAndStatusAndTradeTaskIdIsNullOrderByCreatedAtDesc`，均在 SQL 内先做 NULL 安全过滤，再按 `created_at DESC` 取前 50 条（固定 `PageRequest.of(0, 50)`）；旧的全局查询 `findByAccountIdAndInstrumentIdAndStatusOrderByCreatedAtDesc` 已删除。`PositionPlanMatcher.latestFor` 另有运行时归属约束：持仓与计划的 `trade_task_id` 必须相等（NULL 安全）。有归属持仓只匹配同一交易的计划；无归属旧持仓（`trade_task_id IS NULL`）只匹配同样无交易归属的计划，不借用交易计划。代价：升级前由交易开出、升级后仍为 `NULL` 的持仓不再从该交易计划获得止损止盈告警、详情止损止盈和标签补写；`position_tags` 不记录来源计划，但归属可由持仓的 `trade_task_id` 判定（第 19 轮更正）：对 `trade_task_id` 非空的持仓按本交易计划重算 `layer` / `period` / `risk_amount` / `risk_pct`，已有标签不一致时原地更新同一行（保留 `id` 与 `created_at`，不新建第二行），无本交易 `EXECUTED` 计划时不新写也不改写；仅 `trade_task_id IS NULL` 的旧持仓保留原标签、不猜测不回填。
- 止损 / 止盈告警按持仓份额 × 计划隔离：进程内去重键 `PositionRiskMonitor.DedupKey` 为 `(accountId, instrumentId, positionId, scope, kind)`，加入持仓行 id（份额身份），「换计划重新计数」「条件消失」「平仓清理」只作用于同一持仓份额，不再按账户 × 标的整组清除；持久事件键为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（第 19 轮起含持仓行 id，无归属旧持仓共用同一 NULL 计划时不同持仓不再被 `AlertEventService` 合并成一条），最坏长度 159 字符（`sl-tp:` 6 + 账户 id 最多 19 位 + 冒号 + 标的最长 64 + 冒号 + 计划 publicId 36 + 冒号 + 持仓 id 最多 19 位 + 冒号 + `TAKE_PROFIT` 11），小于 `alert_events.event_key` 的 160；持仓行没有 id（未持久化）时拒绝发布并记 warn，不回退成不含持仓身份的旧键。payload 增加 `tradeTaskId`（取计划归属）、`positionId`，正文引用本交易计划；同持仓同计划重复触发仍受进程内去重与原有静默窗口节流，`AlertEventService` 本身不改。

### 6.2 止损止盈事件键的持仓身份与标签重算（第 19 轮）

- **标签重算范围。** `PositionTagReconciler` 对 `trade_task_id` 非空的持仓不再因已有标签跳过，按本交易作用域候选计划重算 `layer` / `period` / `risk_amount` / `risk_pct`：无标签新增，结果一致不写，不一致原地更新同一行（保留 `id` 与 `created_at`，不新增第二行）；本交易没有可匹配的 `EXECUTED` 计划时不新写也不改写。对账候选（`trade_task_id` 非空或尚无标签）按 `id` 键集分页遍历，每页 200 行，不再只取第一页。仅 `trade_task_id IS NULL` 的旧持仓无法判定归属，保留原标签、不猜测、不回填。
- **事件键格式与长度。** 止损止盈持久事件键为 `sl-tp:<accountId>:<instrumentId>:<planPublicId>:<positionId>:<kind>`（`kind` 为 `STOP_LOSS` / `TAKE_PROFIT`），最坏 159 字符（`sl-tp:` 6 + 账户 id 最多 19 位 + 冒号 + 标的最长 64 + 冒号 + 计划 publicId 36 + 冒号 + 持仓 id 最多 19 位 + 冒号 + `TAKE_PROFIT` 11），小于 `alert_events.event_key` 的 160，不截断。
- **隔离与节流。** 同一 NULL 归属计划下的不同持仓（不同 `positionId`）各自落一条 `SL_TP_TRIGGERED`，payload 的 `positionId` 与追溯信息各自保留；同持仓同计划重复触发仍由进程内去重与 `AlertEventService` 静默窗口节流/聚合（同键两次发布聚合为一条，`aggregated_count` 递增）。持仓行没有 id（未持久化）时拒绝发布并记 warn、不留去重键，不回退成不含持仓身份的旧键。

## 7. 数据迁移

### 7.1 新增列

迁移编号从 `V58` 起（`V56`、`V57` 已被账户费率与标的交易规则使用；`V55` 属于另一条线，不得先于它进入任何数据库）。

| 表 | 列 | 类型 | 空值 | 约束 |
| --- | --- | --- | --- | --- |
| `orders` | `direction` | `VARCHAR(8)` | 否，默认 `'LONG'` | `IN ('LONG','SHORT')` |
| `orders` | `position_effect` | `VARCHAR(8)` | 是 | `NULL` 或 `IN ('OPEN','CLOSE')`；`NULL` = 旧订单 / 未传，引擎推断 |
| `orders` | `leverage` | `INTEGER` | 否，默认 `1` | `BETWEEN 1 AND 10` |
| `orders` | `margin` | `NUMERIC(36,18)` | 是 | `NULL` 或 `>= 0`；`NULL` = 未成交或平仓单 |
| `orders` | `order_source` | `VARCHAR(16)` | 否，默认 `'MANUAL'` | `IN ('MANUAL','PLAN','LIQUIDATION')` |
| `positions` | `direction` | `VARCHAR(8)` | 否，默认 `'LONG'` | `IN ('LONG','SHORT')` |
| `positions` | `leverage` | `INTEGER` | 否，默认 `1` | `BETWEEN 1 AND 10` |
| `positions` | `margin` | `NUMERIC(36,18)` | 否，默认 `0` | `>= 0` |
| `positions` | `liquidation_price` | `NUMERIC(36,18)` | 是 | 无约束；引擎对所有保证金持仓写入，1 倍多头不参与扫描 |
| `positions` | `trade_task_id` | `BIGINT` | 是 | V66（第 17 轮）：`REFERENCES trade_tasks(id) ON DELETE SET NULL`；`NULL` = 归属未定，不回填 |
| `fills` | `direction` | `VARCHAR(8)` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |
| `fills` | `position_effect` | `VARCHAR(8)` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |
| `fills` | `leverage` | `INTEGER` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |

### 7.2 回填

| 表 | 回填 |
| --- | --- |
| `orders` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`order_source` 默认 `'MANUAL'`，其中 `auto_executed = TRUE` 的历史自动执行单改为 `'PLAN'`；`position_effect` 与 `margin` **保持 `NULL`**，由引擎按「买入开多、卖出平多」推断，不回填（人工确认执行的历史计划单会是 `MANUAL`，只有新订单才由执行链路显式写 `PLAN`） |
| `positions` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`margin = GREATEST(quantity, 0) × avg_price`（V59 唯一的回填语句）；`liquidation_price` 保持 `NULL`，等引擎下次写入；V66 的 `trade_task_id` 保持 `NULL`（归属未定），不回填 |
| `fills` | **不回填**，`direction` / `position_effect` / `leverage` 保持 `NULL`，表示迁移前写入的历史成交 |

### 7.3 索引

**V58 / V59 不新增任何索引；V66 仅新增普通索引 `ix_positions_trade_task (trade_task_id)`。** V58 / V59 只有 `ALTER TABLE … ADD COLUMN`、回填与检查约束，没有 `CREATE INDEX` / `CREATE UNIQUE INDEX`；V66 只有 `ALTER TABLE positions ADD COLUMN trade_task_id …`、列注释与上述索引，同样不新增唯一约束。逻辑唯一性仍由执行引擎单线程认领订单（`FOR UPDATE SKIP LOCKED`）并按五键「先查后写」保证；V49 已移除的 `positions (account_id, instrument_id)` 唯一约束本批不恢复。

### 7.4 V66 未确认可写时的成交等待（第 18 轮）

- 带非空 `trade_task_id` 的 PAPER 成交在落持仓前必须确认 V66（`positions.trade_task_id`）可写：`load_account_position` / `load_margin_position` / `apply_fill` / `apply_margin_fill` / `insert_liquidation_order` 在第一条语句之前经 `_require_trade_scope_schema` 校验，未确认（确认不存在、迁移前已缓存的 `ready=False` 假阴性、探测异常）即抛 `TradeScopeSchemaNotReady`，不写现金、持仓、成交；`engine._process_paper_order` 捕获后 `conn.rollback()`、按订单限频记一条 WARNING 并正常返回，订单保持 `NEW` 等待重试，确认可写后重试只写本交易份额。
- 读取订单归属（`load_order_trade_task_id`）：只要 `orders.trade_task_id` 列存在就读出订单真实归属；列确认不存在才返回 `None`；探测异常时抛 `TradeScopeSchemaNotReady`（宁可等待，也不把归属未知的订单当成旧式无归属订单）。
- 认领查询（`claim_one`）：仅当进程内缓存尚未确认 V66 就绪时，才绕过 60 秒 TTL 立即做一次新鲜探测（`_fresh_trade_task_schema_columns`）。探测成功且确认 `positions.trade_task_id` 不存在、而 `orders.trade_task_id` 存在时，认领 SQL 追加 `AND (o.mode <> 'PAPER' OR o.trade_task_id IS NULL)`——带归属的 PAPER 订单保持 `NEW` 等待，不带归属的 PAPER 订单与 LIVE 订单照常认领；探测本身抛异常时 `claim_one` 抛 `TradeScopeSchemaNotReady`，由主循环外层处理（记日志、等待 `CLAIM_POLL_SEC`、重连后重试），并非静默跳过；V66 已确认就绪后认领 SQL 不加任何谓词。
- 不带交易归属的旧式路径在 V66 确认不存在时保持旧四键兼容；LIVE 路径未改。强平候选查询 `list_liquidation_candidates` 在缓存未确认时做新鲜确认：确认 `positions.trade_task_id` 不存在按 NULL 归属扫描旧式持仓，探测异常抛出 `TradeScopeSchemaNotReady` 并由 `run_liquidation_scan` 既有 `except` 回滚跳过本轮。
- 后端与执行引擎应同批升级：后端未升级到 V66 时，带交易归属的 PAPER 订单会保持 `NEW` 等待，不会按旧口径成交。

## 8. 前端动作映射

下单表单的两个开仓动作提交到同一端点（平仓走第 3 节的平仓接口）：

| 界面动作 | `direction` | `positionEffect` | `side` | `leverage` |
| --- | --- | --- | --- | --- |
| 做多 | `LONG` | `OPEN` | `BUY` | 用户选择，默认 1 |
| 开空 | `SHORT` | `OPEN` | `SELL` | 用户选择，默认 1 |
| 平多（持仓行 → 平仓弹窗） | `LONG` | `CLOSE` | `SELL` | 持仓杠杆（后端以持仓为准） |
| 平空（持仓行 → 平仓弹窗） | `SHORT` | `CLOSE` | `BUY` | 持仓杠杆（后端以持仓为准） |

- 方向与杠杆控件只在账户详情返回 `marginTrading === true` 且下单环境为模拟时显示；A 股账户 `marginTrading = false`，保持原来的买入 / 卖出表单；杠杆固定 1；
- 杠杆下拉提供 **1、2、3、5、10** 五档，**默认 1 倍**（`positionMath.ts` 的 `LEVERAGE_OPTIONS` / `DEFAULT_LEVERAGE`），接口本身接受 1 到 10 的任意整数；
- 旧后端不返回新字段时按下表降级：

| 字段 | 缺失时的前端默认 |
| --- | --- |
| `direction` / `side` | `LONG` |
| `positionEffect` | `BUY` → `OPEN`，`SELL` → `CLOSE` |
| `leverage` | 1 |
| `margin` | 显示「—」 |
| `liquidationPrice` | 显示「—」 |
| `marginReturnPct` | 显示「—」 |
| `orderSource` | `MANUAL`（前端 `Order` 类型上该字段可选，订单列表当前不展示这一列） |

- 同一标的多行时，持仓行的 key 与 `data-testid` 带方向后缀，V66 起在持仓带 `positionId` 时优先用 `positionId` 消歧：`positionRowKey` 产出 `{instrumentId}-{LONG|SHORT}-pos-{positionId}`（`positionId` 缺失时回退旧键 `{instrumentId}-{LONG|SHORT}` 或 `{instrumentId}-{LONG|SHORT}-{allocationPublicId}`）；行是 `live-position-{rowKey}`，操作按钮是 `position-close-{rowKey}` 与 `position-force-delete-{rowKey}`，归属副标题是 `live-position-owner-{rowKey}`；下单表单控件是 `paper-direction`、`paper-leverage`、`paper-margin-estimate`、`paper-order-submit`；
- 持仓行显示归属交易名（无交易名为交易 publicId，无归属显示「未归属」；旧后端三个字段都没有时不显示归属行，`positionOwnerLabel`）；
- 平仓弹窗通过 `closePositionBodyFor` 把该行的 `direction`、`allocationPublicId`，以及 V66 起持仓带 `positionId` 时的一并提交给平仓接口；强制删除通过 `forceDeletePositionQuery` 同样附带 `positionId` 查询参数。旧后端（持仓没有 `side` / `positionId`）请求体与查询参数保持原样；
- 保存通知规则时会提交 `POSITION_LIQUIDATED` 与 `MARGIN_WARNING` 两类新事件类型；后端对事件类型没有白名单校验。

## 9. 实施结果与原计划的差异

以下清单只保留实施后仍然成立的事实（原「与现有代码的差异」是实施前的核对结论，已过时）：

1. **持仓没有独立端点。** 持仓对象落在账户详情（`GET` / `PATCH /api/v1/paper/accounts/{publicId}`、`PUT …/test-account`）的 `positions[]` 与 `GET /api/v1/trade-tasks/{publicId}/positions` 的分页 `items[]`，共用同一个 `PositionResponse`；没有 `GET /api/v1/paper/accounts/{publicId}/positions` 这类端点。
2. **默认杠杆有两个口径。** 下单请求缺省 1（兼容旧调用方），前端手工下单默认 1、档位 1/2/3/5/10；仓位计算与策略计划的 `SizingInput.Builder` 与 `PositionPlanService.planLeverage` 默认 2（A 股强制 1）。两者不要混用。
3. **迁移现状。** `V58__orders_direction_margin.sql`（orders + fills）与 `V59__positions_margin.sql`（positions）随 `features/261211-track-b-platform` 提交；合并分支同时包含 `V55`（`instruments.tick_size`，Track A）与 `V56`–`V62`，编号连续。V58 / V59 在 Testcontainers 上用 Flyway 从空库迁到最新验证（`PaperMarginEngineContractTest`）；在其它环境上的执行记录见 `docs/references/requirements/progress-track-b.md`。
4. **平仓返回值。** 平仓接口返回 HTTP 201 与 `OrderResponse`，没有单独的平仓结果结构；`ClosePositionRequest` 是 `price` / `quantity` / `direction` / `allocationPublicId` / `positionId` 五个字段的 record（V66 起追加 `positionId`，保留 2 参 / 4 参兼容构造），控制器用 `@RequestBody(required = false)` 接收，请求体可整体省略。
5. **`CreateOrderRequest` 是 13 个字段的 record**：除原有 10 个字段外，末尾追加 `direction` / `positionEffect` / `leverage`；保留了 10 参数兼容构造，`AgentToolService` 等旧调用方不传新字段时行为不变。
6. **`OrderResponse` 在 `signal` 之后追加 5 个新字段**（`direction`、`positionEffect`、`leverage`、`margin`、`orderSource`）；record 构造器与 `withSignal` 已同步。
7. **`PositionResponse.side` 改读持仓 `direction` 列**（为空按 `LONG`），不再用数量正负推断；末尾追加 `leverage`、`margin`、`liquidationPrice`、`marginReturnPct`、`allocationPublicId`；V66 起再追加 `positionId`、`tradeTaskPublicId`、`tradeTaskName`（无归属后两者为 `null`）。
8. **强制删除持仓端点已扩展**：`DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}` 支持可选查询参数 `direction`（缺省 `LONG`）、`allocationPublicId` 与 V66 起追加的 `positionId`，定位规则与平仓一致（指定 `positionId` 只删该行，不存在 / 非本账户 / 数量 0 为 404，标的 / 方向 / 桶不一致为 400；未指定时唯一候选可用，0 行 404、多行 409）。
9. **账户详情末尾追加 `marginTrading`**：布尔，`mode = PAPER` 且 `assetClass = CRYPTO` 时为 true；前端只在它为 true 且下单环境为模拟时显示方向与杠杆控件，旧后端没有该字段时保持买入 / 卖出表单。
10. **提醒的生产者状态**：`MARGIN_WARNING` 已由 `PositionRiskMonitor` 发出并有 `PositionRiskMonitorTest` 覆盖；`POSITION_LIQUIDATED` 的 `OrderAlertPoller` 分支已实现（强平订单只发这一条、不再发 `ORDER_FILLED`），对应的 `OrderAlertPollerTest`（4 个用例）覆盖，已验收。
