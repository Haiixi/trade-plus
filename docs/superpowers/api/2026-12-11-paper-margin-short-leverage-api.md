# 模拟盘保证金、做空与杠杆 API（2026-12-11）

> 对齐设计：[2026-12-11-paper-margin-short-leverage-design.md](../specs/2026-12-11-paper-margin-short-leverage-design.md)
> 关联需求：风控需求 §6.3、§16.10；总清单 A12、B22
> 关联批次：`pir/2026-12-11-002-paper-short-leverage/`

本文记录模拟盘支持做空与杠杆后的接口契约。文中路径与现有字段以 `tradepulse-bootstrap/src/main/java/com/tradepulse/paper/api/PaperController.java` 及相关 DTO 的核对结果为准；新增字段为待实现形态，实施时以同批代码为准（撰写期间另有并发任务在改这些 DTO，若代码已先落地，以代码字段为准并在实现轮同步本文）。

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

第 2 行的「只传 `direction`」与第 3 行的「只传 `positionEffect`」是本文补充的推断顺序，在 Java 接口层完成推断后再落库，保证引擎读到的是完整三元组。若实现选择对「只传其一且无法唯一确定」的请求直接返回 400，也可以接受，但必须同步本文。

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

以下校验在创建订单前执行，失败返回 HTTP 400、`code = VALIDATION_ERROR`：

| 条件 | `messageZh` |
| --- | --- |
| A 股账户收到 `SHORT`，或 `leverage > 1` | 「A 股账户不支持做空，且杠杆只能为 1」 |
| `direction` / `positionEffect` / `side` 的组合不在 2.3 表内 | 「方向与买卖方向不一致」 |
| `direction` 不是 `LONG` / `SHORT` | 「方向必须是 LONG 或 SHORT」 |
| `positionEffect` 不是 `OPEN` / `CLOSE` | 「开平必须是 OPEN 或 CLOSE」 |
| `leverage` 不是 1 到 10 的整数 | 「杠杆必须在 1 到 10 之间」 |
| 开仓时可用保证金不足 | 「保证金不足」 |

可用保证金口径：

- 直接下单（无资金桶）：`account.cash`；
- 计划单（带 `allocationId`）：桶可用 = `allocated_amount − 桶内持仓已用名义`，与现有桶级预检同口径；
- 本单所需保证金 = `quantity × price / leverage`。

接口层预检只是提前失败并给出中文提示；撮合引擎的现金检查仍是最终把关（见设计 §6.1）。

### 2.5 响应

HTTP 201，`OrderResponse` 在现有字段之后追加：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `direction` | string | `LONG` / `SHORT` |
| `positionEffect` | string | `OPEN` / `CLOSE` |
| `leverage` | number | 订单杠杆，1 到 10 |
| `margin` | string \| null | 订单实际占用的保证金：只有 `OPEN` 成交时由引擎写入（成交前与 `CLOSE` 订单为 `null`；强平订单也是 `null`，退回金额见提醒 payload） |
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

### 3.2 持仓定位

按「账户、标的、方向、资金桶」定位持仓行：

1. 先按 `direction` 过滤（缺省 `LONG`）；
2. 传了 `allocationPublicId` 时再按桶过滤（桶必须属于该账户，否则 404）；
3. 只命中一条：使用该行；
4. 没有命中：404「该账户没有这个标的的持仓」；
5. 命中多条：409「该标的该方向存在多条持仓，请指定资金桶」——不再像现在这样按「账户加标的」取单条。

`side` 由持仓方向决定：多头平仓是 `SELL`，空头平仓是 `BUY`。

### 3.3 响应与错误

- 成功返回 HTTP 201 与 `OrderResponse`（与第 2.5 节同一结构），订单 `positionEffect = CLOSE`、`orderSource = MANUAL`；
- 数量超过持仓：400「平仓数量不能超过持仓数量」；
- A 股数量不是 100 的整数倍：400「A 股平仓数量必须是 100 股的整数倍」；
- A 股请求 `direction = SHORT`：400「A 股账户不支持做空」；
- 已有同账户、同标的、同方向、同桶的 `NEW` 平仓单：409「已有一笔平仓单在等待成交，请稍候」。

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
| `margin` | string | 当前占用保证金 |
| `liquidationPrice` | string \| null | 强平价；1 倍多头为 `null` |
| `marginReturnPct` | string \| null | 按保证金计算的浮动收益率（百分数数值，如 `12.5` 表示 12.5%）；保证金为 0 时为 `null` |

`marginReturnPct` 是本文提出的字段名——原始需求只要求「另给出按保证金计算的收益率字段」，没有指定名称；实现若采用其他名称，以代码为准并同步本文。

`side` 字段保留，取值仍为 `LONG` / `SHORT`，但改为取自持仓的 `direction` 字段，不再用数量正负推断。

现有字段保持不变：`instrumentId`、`quantity`、`avgPrice`、`instrumentName`、`markPrice`、`markPriceSource`、`marketValue`、`unrealizedPnl`、`unrealizedPnlPct`、`currency`、`stopPrice`、`targetPrice`、`sourceFillCount`、`firstFillAt`、`lastFillAt`、`source`。

### 4.3 计算口径

| 字段 | 公式 |
| --- | --- |
| `unrealizedPnl` | 多头 `(markPrice − avgPrice) × quantity`；空头 `(avgPrice − markPrice) × quantity` |
| `unrealizedPnlPct` | `unrealizedPnl / (avgPrice × quantity) × 100`（按开仓成本计的收益率，口径不变） |
| `marginReturnPct` | `unrealizedPnl / margin × 100`；`margin = 0` 时为 `null` |
| `marketValue` | `markPrice × quantity`（数量恒为正，空头市值同样为正的名义值） |
| `liquidationPrice` | 多头 `avgPrice × (1 − 1/leverage + 0.005)`；空头 `avgPrice × (1 + 1/leverage − 0.005)`；`leverage = 1` 且方向为 `LONG` 时为 `null` |

1 倍多头代入后 `unrealizedPnl`、`unrealizedPnlPct`、`marketValue` 与改动前完全一致。

## 5. 拒单原因

撮合引擎写入 `orders.reject_reason` 的值新增：

| 原因码 | 中文标签 | 触发条件 |
| --- | --- | --- |
| `insufficient margin` | 保证金不足 | 保证金路径下开仓时可用现金小于所需保证金（含 1 倍做多） |
| `position leverage mismatch` | 持仓杠杆不一致 | 同方向加仓的请求杠杆与持仓杠杆不同 |
| `short not supported` | 不支持做空 | A 股账户收到 `SHORT` 订单，或引擎侧判定该账户不允许做空 / 加杠杆 |

原有 `insufficient cash`（现金不足）保留在迁移未就绪的旧现货路径与旧现货函数中；原有 `insufficient position`（持仓不足）继续用于平仓数量超过持仓。

前端 `ORDER_REJECT_REASON_LABELS` 与后端 `AlertTexts.reasonZh` 都要补上这三条；未知原因仍原样展示，不把英文码当作解释。

## 6. 提醒事件

`GET /api/v1/alert-events` 的 `eventType` 过滤与事件列表新增两类：

| 事件类型 | 级别 | 中文 | 生产者 | 触发条件 | 去重键 |
| --- | --- | --- | --- | --- | --- |
| `POSITION_LIQUIDATED` | `CRITICAL` | 已强平 | `OrderAlertPoller` | 轮询到 `FILLED` 且 `order_source = LIQUIDATION` 的订单 | `liquidation:{orderId}` |
| `MARGIN_WARNING` | `WARN` | 逼近强平 | `PositionRiskMonitor` | PAPER 持仓（`leverage > 1` 或 `SHORT`）不利变动达到强平变动的 80% | `margin-warning:{accountId}:{instrumentId}:{direction}` |

`POSITION_LIQUIDATED` 事件：

- 标题：「已强平：{标的短码}」；
- 正文：方向、杠杆、强平价、成交价、数量、退回保证金；
- `payload`：`accountId`、`instrumentId`、`direction`、`leverage`、`liquidationPrice`、`fillPrice`、`quantity`、`returnedMargin`、`orderId`；
- 强平订单不再额外产生 `ORDER_FILLED` 事件，避免同一笔成交两条提醒。

`MARGIN_WARNING` 事件：

- 标题：「逼近强平：{标的短码}」；
- 正文：方向、杠杆、现价、强平价、剩余缓冲百分比，附「请减仓或追加保证金」；
- `payload`：`accountId`、`instrumentId`、`direction`、`leverage`、`markPrice`、`liquidationPrice`、`adversePct`、`thresholdPct`；
- 条件持续期间只报一次；条件消失或持仓清零后重新计数。

前端需要同步的位置：

- `ALERT_EVENT_TYPE_LABELS` 增加 `POSITION_LIQUIDATED: 已强平`、`MARGIN_WARNING: 逼近强平`；
- `apps/web/src/features/alerts/pages/AlertsPage.tsx` 的 `EVENT_TYPES` 常量追加这两项（用于筛选与规则清单）；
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
| `positions` | `liquidation_price` | `NUMERIC(36,18)` | 是 | 1 倍多头为 `NULL` |
| `fills` | `direction` | `VARCHAR(8)` | 是 | `NULL` 或 `IN ('LONG','SHORT')`；历史成交为 `NULL` |
| `fills` | `position_effect` | `VARCHAR(8)` | 是 | `NULL` 或 `IN ('OPEN','CLOSE')`；历史成交为 `NULL` |
| `fills` | `leverage` | `INTEGER` | 是 | `NULL` 或 `BETWEEN 1 AND 10`；历史成交为 `NULL` |

### 7.2 回填

| 表 | 回填 |
| --- | --- |
| `orders` | `direction = 'LONG'`、`leverage = 1` 由列默认值覆盖；`order_source` 默认 `'MANUAL'`，其中 `auto_executed = TRUE` 的历史自动执行单改为 `'PLAN'`；`position_effect` 与 `margin` **保持 `NULL`**，由引擎按「买入开多、卖出平多」推断，不回填（人工确认执行的历史计划单会是 `MANUAL`，只有新订单才由执行链路显式写 `PLAN`） |
| `positions` | `direction = 'LONG'`；`leverage = 1`；`margin = GREATEST(quantity, 0) × avg_price`；`liquidation_price = NULL` |
| `fills` | **不回填**，`direction` / `position_effect` / `leverage` 保持 `NULL`，表示迁移前写入的历史成交 |

### 7.3 索引

- `orders (account_id, instrument_id, direction)`；
- `positions (account_id, instrument_id, direction)`；
- `positions (allocation_id, instrument_id, direction)`。

唯一约束先不加：V49 已移除 `positions` 的 `(account_id, instrument_id)` 唯一约束，本批先建非唯一索引，按设计 §9.3 的查重 SQL 确认没有重复后，再决定是否补部分唯一索引。

## 8. 前端动作映射

下单表单的四个动作提交到同一端点：

| 界面动作 | `direction` | `positionEffect` | `side` | `leverage` |
| --- | --- | --- | --- | --- |
| 开多 | `LONG` | `OPEN` | `BUY` | 用户选择，默认 2 |
| 平多 | `LONG` | `CLOSE` | `SELL` | 1（后端忽略，取持仓杠杆） |
| 开空 | `SHORT` | `OPEN` | `SELL` | 用户选择，默认 2 |
| 平空 | `SHORT` | `CLOSE` | `BUY` | 1（后端忽略，取持仓杠杆） |

- A 股账户只显示「开多 / 平多」，杠杆固定 1，不显示开空选项；
- 杠杆下拉提供 1、2、3、5 四档（需求 §4.3），接口本身接受 1 到 10 的任意整数；
- 旧后端不返回新字段时按下表降级：

| 字段 | 缺失时的前端默认 |
| --- | --- |
| `direction` / `side` | `LONG` |
| `positionEffect` | `BUY` → `OPEN`，`SELL` → `CLOSE` |
| `leverage` | 1 |
| `margin` | `avgPrice × quantity` |
| `liquidationPrice` | 显示「—」 |
| `marginReturnPct` | 显示「—」 |
| `orderSource` | `MANUAL` |

- 同一标的多行时，持仓行的 key 与 `data-testid` 要带方向与资金桶，不能只用 `instrumentId`；
- 平仓时把该行的 `direction` 与 `allocationPublicId` 传给平仓接口。

## 9. 与现有代码的差异（核对结论）

以下事实来自对当前工作区代码的只读核对，实施时以代码为准：

1. **持仓没有独立端点。** 任务描述里的「持仓列表与详情」在当前代码中分别落在账户详情的 `positions[]` 与交易任务持仓页签；没有 `GET /api/v1/paper/accounts/{publicId}/positions` 这类端点。本文字段加在这两处共用的 `PositionResponse` 上。
2. **`ClosePositionRequest` 目前只有 `price`、`quantity` 两个字段**，且控制器用 `@RequestBody(required = false)` 接收；新增 `direction`、`allocationPublicId` 后，请求体仍必须允许整体省略。
3. **`CreateOrderRequest` 目前是 10 个字段的 record**：`accountPublicId`、`instrumentId`、`side`、`quantity`、`price`、`orderType`、`limitPrice`、`clientOrderId`、`mode`、`connectionPublicId`。新增三个字段时，`AgentToolService`、`PaperPositionService`、`PositionPlanService` 三处构造调用都要同步。
4. **`OrderResponse` 目前是一个 19 字段的 record**，末尾是 `signal`；新字段追加在末尾可避免打乱现有 JSON 字段顺序，但 record 构造器与 `withSignal` 都要同步。
5. **`PositionResponse.side` 目前由 `quantity.signum() < 0` 推断**，而当前持仓数量恒为正，所以实际恒为 `LONG`。新口径必须改为读 `direction` 列。
6. **`OrderAlertPoller` 目前对所有 `FILLED` 订单发 `ORDER_FILLED`。** 强平订单如果不做识别，会同时产生 `ORDER_FILLED` 与 `POSITION_LIQUIDATED` 两条提醒；实现时要在轮询分支里先判断 `order_source = LIQUIDATION`。
7. **强制删除持仓端点没有方向 / 资金桶参数**：`DELETE /api/v1/paper/accounts/{publicId}/positions/{instrumentId}` 只能按标的定位。同标的多空并存后该端点无法唯一定位，本批不扩展；遇到多行时建议返回 409，是否增加参数待主会话决定。
8. **默认杠杆有两个口径**：下单请求缺省 1（兼容旧调用方）；仓位计算与计划的 `SizingInput.Builder` 默认 2。两者不要混用。
9. **迁移现状**：工作区已有（未跟踪的）`V58__orders_direction_margin.sql`（orders + fills）与 `V59__positions_margin.sql`（positions）；编号与本文一致，但列的可空性与类型以这两个迁移文件为准（本文第 7.1 节已按文件对齐）。本机没有 `V55`；V58 在目标库执行前必须先确认 V55 已执行。
10. **平仓返回值**：当前平仓接口返回 HTTP 201 与 `OrderResponse`，与本文一致；没有单独的平仓结果结构。
