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

请求体可省略；现有字段 `price`、`quantity` 都可省略（缺省为现价 / 全部持仓），新增两个可选字段：

```json
{
  "price": "60000",
  "quantity": "1",
  "direction": "SHORT",
  "allocationPublicId": "d1f0c0a2-…"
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

> 2026-12-19 起（V66 / D3）本条已修订：持仓定位改为按候选（账户、标的、方向、数量 > 0，可选资金桶）解析，多候选 409 中文提示「该标的该方向存在多笔持仓（分属不同交易或归属未定），请指定持仓 positionId」，可用请求体的 `positionId` 精确指定目标份额；平仓单落库即带目标份额的 `allocation_id` 与 `trade_task_id`。完整规则与字段见 [2026-12-19 持仓按交易归属 API](./2026-12-19-trade-position-ownership-api.md)。

原（已废弃）按「账户、标的、方向、资金桶」定位持仓行（`PaperPositionService.requirePosition`）：

1. 先按 `direction` 过滤（缺省 `LONG`），并在结果里只保留数量 > 0 的行；
2. 传了 `allocationPublicId` 时再按桶过滤（桶不存在或不属于该账户：404「资金桶不存在」）；
3. 只命中一条：使用该行；
4. 没有命中：404「该账户没有这个标的的持仓」；
5. 命中多条：409「该标的该方向存在多条持仓，请指定资金桶」。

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

`POST /api/v1/paper/accounts` 返回的账户详情持仓为空数组。

### 4.2 新增字段

每条持仓在现有字段之后追加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `leverage` | number | 持仓杠杆，1 到 10；存量回填为 1 |
| `margin` | string | 当前占用保证金，接口原样返回列值（旧引擎建的存量行可能为 0） |
| `liquidationPrice` | string \| null | 强平价；1 倍多头为 `null`（引擎列里仍写值，接口不展示） |
| `marginReturnPct` | string \| null | 按保证金计算的浮动收益率（百分数数值，如 `12.5` 表示 12.5%）；有效保证金为 0 时为 `null` |
| `allocationPublicId` | string \| null | 持仓所属资金桶；账户级持仓（无桶）为 `null` |

`side` 字段保留，取值仍为 `LONG` / `SHORT`，但改为取自持仓的 `direction` 字段，不再用数量正负推断。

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
| `fills` | `direction` | `VARCHAR(8)` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |
| `fills` | `position_effect` | `VARCHAR(8)` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |
| `fills` | `leverage` | `INTEGER` | 是 | **无 CHECK 约束**（可空）；历史成交为 `NULL` |

### 7.2 回填

| 表 | 回填 |
| --- | --- |
| `orders` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`order_source` 默认 `'MANUAL'`，其中 `auto_executed = TRUE` 的历史自动执行单改为 `'PLAN'`；`position_effect` 与 `margin` **保持 `NULL`**，由引擎按「买入开多、卖出平多」推断，不回填（人工确认执行的历史计划单会是 `MANUAL`，只有新订单才由执行链路显式写 `PLAN`） |
| `positions` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`margin = GREATEST(quantity, 0) × avg_price`（V59 唯一的回填语句）；`liquidation_price` 保持 `NULL`，等引擎下次写入 |
| `fills` | **不回填**，`direction` / `position_effect` / `leverage` 保持 `NULL`，表示迁移前写入的历史成交 |

### 7.3 索引

**本批不新增任何索引。** V58 / V59 只有 `ALTER TABLE … ADD COLUMN`、回填与检查约束，没有 `CREATE INDEX` / `CREATE UNIQUE INDEX`。逻辑唯一性仍由执行引擎单线程认领订单（`FOR UPDATE SKIP LOCKED`）并按「先查后写」保证；V49 已移除的 `positions (account_id, instrument_id)` 唯一约束本批不恢复。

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

- 同一标的多行时，持仓行的 key 与 `data-testid` 带方向后缀：行是 `live-position-{instrumentId}-{LONG|SHORT}`，操作按钮是 `position-close-{instrumentId}-{LONG|SHORT}` 与 `position-force-delete-{instrumentId}-{LONG|SHORT}`（`positionRowKey` 产出 `{instrumentId}-{LONG|SHORT}`）；下单表单控件是 `paper-direction`、`paper-leverage`、`paper-margin-estimate`、`paper-order-submit`；
- 平仓弹窗把该行的 `direction` 与 `allocationPublicId` 传给平仓接口；旧后端（持仓没有 `side`）不传方向，保持请求体与改动前一致；
- 保存通知规则时会提交 `POSITION_LIQUIDATED` 与 `MARGIN_WARNING` 两类新事件类型；后端对事件类型没有白名单校验。

## 9. 实施结果与原计划的差异

以下清单只保留实施后仍然成立的事实（原「与现有代码的差异」是实施前的核对结论，已过时）：

1. **持仓没有独立端点。** 持仓对象落在账户详情（`GET` / `PATCH /api/v1/paper/accounts/{publicId}`、`PUT …/test-account`）的 `positions[]` 与 `GET /api/v1/trade-tasks/{publicId}/positions` 的分页 `items[]`，共用同一个 `PositionResponse`；没有 `GET /api/v1/paper/accounts/{publicId}/positions` 这类端点。
2. **默认杠杆有两个口径。** 下单请求缺省 1（兼容旧调用方），前端手工下单默认 1、档位 1/2/3/5/10；仓位计算与策略计划的 `SizingInput.Builder` 与 `PositionPlanService.planLeverage` 默认 2（A 股强制 1）。两者不要混用。
3. **迁移现状。** `V58__orders_direction_margin.sql`（orders + fills）与 `V59__positions_margin.sql`（positions）随 `features/261211-track-b-platform` 提交；合并分支同时包含 `V55`（`instruments.tick_size`，Track A）与 `V56`–`V62`，编号连续。V58 / V59 在 Testcontainers 上用 Flyway 从空库迁到最新验证（`PaperMarginEngineContractTest`）；在其它环境上的执行记录见 `docs/references/requirements/progress-track-b.md`。
4. **平仓返回值。** 平仓接口返回 HTTP 201 与 `OrderResponse`，没有单独的平仓结果结构；`ClosePositionRequest` 是 `price` / `quantity` / `direction` / `allocationPublicId` 四个字段的 record，控制器用 `@RequestBody(required = false)` 接收，请求体可整体省略。
5. **`CreateOrderRequest` 是 13 个字段的 record**：除原有 10 个字段外，末尾追加 `direction` / `positionEffect` / `leverage`；保留了 10 参数兼容构造，`AgentToolService` 等旧调用方不传新字段时行为不变。
6. **`OrderResponse` 在 `signal` 之后追加 5 个新字段**（`direction`、`positionEffect`、`leverage`、`margin`、`orderSource`）；record 构造器与 `withSignal` 已同步。
7. **`PositionResponse.side` 改读持仓 `direction` 列**（为空按 `LONG`），不再用数量正负推断；末尾追加 `leverage`、`margin`、`liquidationPrice`、`marginReturnPct`、`allocationPublicId`。
8. **强制删除持仓端点已扩展**：`DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}` 支持可选查询参数 `direction`（缺省 `LONG`）与 `allocationPublicId`，定位规则与平仓一致（0 行 404、多行 409）。
9. **账户详情末尾追加 `marginTrading`**：布尔，`mode = PAPER` 且 `assetClass = CRYPTO` 时为 true；前端只在它为 true 且下单环境为模拟时显示方向与杠杆控件，旧后端没有该字段时保持买入 / 卖出表单。
10. **提醒的生产者状态**：`MARGIN_WARNING` 已由 `PositionRiskMonitor` 发出并有 `PositionRiskMonitorTest` 覆盖；`POSITION_LIQUIDATED` 的 `OrderAlertPoller` 分支已实现（强平订单只发这一条、不再发 `ORDER_FILLED`），对应的 `OrderAlertPollerTest`（4 个用例）覆盖，已验收。
